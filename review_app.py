"""主站共享的复盘路由。问答与行情查询在同一 Web 进程内完成。"""
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path as ApiPath, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

import database
from ml.collect_history import pool
from ml.live_review import latest, prediction_log, recorded
from ml.model_versions import now_cn
from ml.review_agent import AgentUnavailable, Conversations, SessionChanged
from ml.review_sources import archive, current, replay

conversations = Conversations()
ASSETS = Path(__file__).parent / "review"


async def review_scope(request: Request):
    """仅对复盘应用本机访问限制和异常转换，保留主站原有错误处理。"""
    if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
        raise HTTPException(400, "仅支持本机复盘")
    try:
        yield
    except SQLAlchemyError as exc:
        raise HTTPException(503, "无法读取本地 Web 库，仍可选择开发期回放") from exc
    except FileNotFoundError as exc:
        raise HTTPException(503, "缺少本地开发期快照，可切换到本地行情") from exc
    except ValueError as exc:
        raise HTTPException(503, "数据或日期未通过校验，已停止复盘") from exc


router = APIRouter(tags=["AI 复盘"], dependencies=[Depends(review_scope)])


@router.get("/review", include_in_schema=False)
@router.get("/review/", include_in_schema=False)
def index():
    return FileResponse(ASSETS / "index.html")


@router.get("/review/agent.js", include_in_schema=False)
def agent_script():
    return FileResponse(ASSETS / "agent.js", media_type="text/javascript")


@router.get("/review/agent.css", include_in_schema=False)
def agent_styles():
    return FileResponse(ASSETS / "agent.css", media_type="text/css")


Mode = Literal["latest", "history", "replay", "current"]


@router.get("/api/options", summary="可复盘的股票及交易日")
def options(mode: Mode = "replay"):
    """按来源列出股票，历史日期只包含已有滚动预测的交易日。"""
    if mode == "history":
        with database.engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT symbol, name, trade_date FROM stock_predictions
                WHERE generated_at<=:stamp ORDER BY symbol, trade_date DESC
            """), {"stamp": now_cn().strftime("%Y-%m-%d %H:%M:%S")}).mappings()
            stocks = {}
            for row in rows:
                item = stocks.setdefault(row.symbol, dict(symbol=row.symbol, name=row.name, dates=[]))
                item["dates"].append(str(row.trade_date))
            return list(stocks.values())
    if mode in ("latest", "current"):
        with database.engine.connect() as conn:
            rows = conn.execute(text("SELECT symbol, name FROM stocks ORDER BY symbol")).mappings().all()
        return [dict(r, dates=[]) for r in rows]
    forecasts = archive()[0]
    names = pool().set_index("symbol").name
    return [dict(symbol=k, name=names[k], dates=sorted(rows.trade_date, reverse=True))
            for k, rows in forecasts.groupby("symbol")]


@router.get("/api/review/{symbol}/predictions", summary="当前可见的版本、线上预测与核验记录")
def predictions(symbol: str = ApiPath(pattern=r"^[0-9]{6}$")):
    """仅用于最新分析。历史复盘不会调用此接口。"""
    return prediction_log(symbol)


@router.get("/api/review/{symbol}", summary="查询最新分析或历史复盘")
def stock_review(symbol: str = ApiPath(pattern=r"^[0-9]{6}$"), as_of: date | None = None, mode: Mode | None = None):
    """latest 查看最新行情及资讯，history 只读线上留档，replay 只读开发期。保留旧版默认行为。"""
    mode = mode or ("replay" if as_of else "current")
    if (mode in ("history", "replay")) != (as_of is not None):
        raise HTTPException(422, "历史复盘必须指定日期，最新分析不可指定历史日期")
    try:
        if mode == "latest":
            return latest(symbol)
        if mode == "history":
            with database.engine.connect() as conn:
                return recorded(conn, symbol, as_of)
        return replay(symbol, as_of) if mode == "replay" else current(symbol)
    except LookupError as exc:
        raise HTTPException(404, detail=str(exc)) from exc


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Mode
    as_of: date
    question: str = Field(min_length=1, max_length=400)
    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{40}$")
    turn: int = Field(default=0, ge=0)


@router.post("/api/review/{symbol}/chat", summary="基于收盘快照多轮问答")
def ask(body: Question, symbol: str = ApiPath(pattern=r"^[0-9]{6}$")):
    """首轮只传来源、复盘日期和问题。追问带上上一轮返回的 session_id 和 turn。

    同一会话固定股票、日期和可用证据。历史回放和本地行情不能互相补数。
    """
    try:
        data = stock_review(symbol, body.as_of if body.mode in ("replay", "history") else None, body.mode)
        if data["as_of"] != body.as_of.isoformat():
            raise SessionChanged()
        result = conversations.ask(data, body.mode, body.question, body.session_id, body.turn)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except SessionChanged as exc:
        raise HTTPException(409, "会话已过期或快照、轮次有变化，请重新复盘后再提问。") from exc
    except AgentUnavailable as exc:
        raise HTTPException(503, "本地模型繁忙、未启动或没有返回有效证据。请检查 Ollama 和 qwen2.5:3b 后重试。") from exc


# 兼容已有直接导入 review_app.app 的客户端和测试，不启动额外监听端口。
app = FastAPI(title="个股复盘助手")
app.include_router(router)
app.get("/", include_in_schema=False, dependencies=[Depends(review_scope)])(index)
