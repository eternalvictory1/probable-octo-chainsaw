import csv
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
import json
import os
import threading
import time
import unicodedata

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import bindparam, text

from agent import (
    AgentConfigError, AgentUpstreamError, chat_with_agent,
    diagnose_stock, get_public_config, test_llm_connection,
)
from database import INSERT_STOCK_SQL, engine, init_db
from import_quotes import (
    CATALOG_PATH, SEED_SYMBOLS, evict_temp_stocks, fetch_market_indices, market_symbol_for,
    seed_from_local_csvs, sync_stock,
)
from ml.sentiment import get_stock_sentiment
from ml.trend_model import predict_stock_trend

REFRESH_SLEEP_SECONDS = 1          # 两次新浪请求之间的间隔，防止触发限流
_refresh_lock = threading.Lock()   # 进程内互斥锁：同一时间仅允许一个刷新任务
_symbol_locks = {}


@asynccontextmanager
async def lifespan(app):
    """启动时自动建库建表；若股票表为空，从本地 data/*.csv 离线导入初始股票池。"""
    init_db()
    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM stocks")).scalar()
    if count == 0:
        seed_from_local_csvs()
    yield


app = FastAPI(title="股票分析系统接口", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500"],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


class StockIn(BaseModel):
    """新增股票时提交的数据。"""
    symbol: str = Field(..., min_length=6, max_length=6, description="6 位股票代码")
    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field(..., min_length=1, max_length=20, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")


class StockUpdate(BaseModel):
    """修改股票时提交的数据。"""
    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field("其他", min_length=1, max_length=20, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")


class WatchlistUpdate(BaseModel):
    is_default: bool


class AgentLLMConfig(BaseModel):
    """可选的用户自带模型配置（仅用于本次内存请求，不落库、不记录日志）。"""
    provider: str | None = Field(None, max_length=20, description="服务商：zhipu / gemini / custom")
    api_key: str | None = Field(None, max_length=300, description="用户自定义 API Key")
    base_url: str | None = Field(None, max_length=300, description="自定义 OpenAI 兼容端点（仅 custom 生效）")
    model: str | None = Field(None, max_length=100, description="模型名称")


class AgentDiagnosisIn(BaseModel):
    llm: AgentLLMConfig | None = Field(None, description="可选自定义模型配置，省略则走服务端默认智谱")


class AgentHistoryItem(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1, max_length=2000)


class AgentChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=500, description="用户提问内容")
    symbol: str | None = Field(None, pattern=r"^[0-9]{6}$", description="可选：个股详情页传入 6 位股票代码")
    history: list[AgentHistoryItem] = Field(default_factory=list, max_length=12, description="最近多轮对话历史")
    llm: AgentLLMConfig | None = Field(None, description="可选自定义模型配置，不传则使用服务端默认智谱配置")


def ok(data=None, message="success"):
    """统一的成功响应格式（code=0）。"""
    return {"code": 0, "message": message, "data": data}


def row_to_dict(row):
    """将数据库行转为字典，并将价格与涨跌幅字段统一转为 float。"""
    item = dict(row._mapping)
    for key in ("open", "high", "low", "close", "change_pct"):
        if key in item:
            item[key] = float(item[key])
    if "is_default" in item:
        item["is_default"] = bool(item["is_default"])
    if "last_viewed_at" in item:
        item["last_viewed_at"] = _format_dt(item["last_viewed_at"])
    return item


def _format_dt(value, fmt="%Y-%m-%d %H:%M:%S"):
    """兼容 MySQL datetime 与 SQLite 字符串时间格式。"""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    return value.strftime(fmt)


def _today_success_record(conn):
    """查询今天是否已有一次全部成功的刷新记录（用于每日一次限制）。"""
    sql = """
        SELECT refreshed_at, total, success, failed
        FROM refresh_log
        WHERE DATE(refreshed_at) = :today
        ORDER BY id DESC
    """
    rows = conn.execute(text(sql), {"today": date.today().isoformat()}).fetchall()
    return next((r for r in rows if r.total > 0 and r.failed == 0), None)


def _refresh_error_text(exc):
    """将单只股票刷新异常转成面向前端的简短说明。"""
    if isinstance(exc, OSError):
        return "网络请求失败，可能被行情源限流或网络不可用"
    if isinstance(exc, (KeyError, IndexError)):
        return "行情源返回的数据格式异常"
    message = str(exc).strip()
    return message[:120] if message else type(exc).__name__


def _compact_refresh_detail(results, max_len=2000):
    """序列化刷新明细；超出列长度时退化为合法的精简汇总 JSON，避免硬截断破坏 JSON。"""
    payload = json.dumps(results, ensure_ascii=False)
    if len(payload) <= max_len:
        return payload
    failed_items = [item for item in results if not item["ok"]]
    summary = {
        "truncated": True,
        "total": len(results),
        "failed_count": len(failed_items),
        "failed_items": failed_items[:15],
    }
    compact = json.dumps(summary, ensure_ascii=False)
    if len(compact) <= max_len:
        return compact
    return json.dumps({"truncated": True, "total": len(results), "failed_count": len(failed_items)})


@lru_cache(maxsize=1)
def _read_catalog(path, mtime):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {item["symbol"]: item for item in csv.DictReader(file)}


def _catalog():
    try:
        return _read_catalog(CATALOG_PATH, CATALOG_PATH.stat().st_mtime_ns)
    except FileNotFoundError:
        return {}


@app.get("/api/catalog/search")
def search_catalog(q: str = "", limit: int = Query(8, ge=1, le=20)):
    """本地联想，候选截断后一次性查询收录状态（兼容全角/半角字符与大小写）。"""
    q = unicodedata.normalize("NFKC", q).strip().casefold()
    if not q:
        return ok([])
    matches = []
    catalog = _catalog()
    for symbol, item in catalog.items():
        name = unicodedata.normalize("NFKC", item["name"]).casefold()
        if symbol == q:
            rank = 0
        elif symbol.startswith(q):
            rank = 1
        elif name == q:
            rank = 2
        elif name.startswith(q):
            rank = 3
        elif q in name:
            rank = 4
        elif q in symbol:
            rank = 5
        else:
            continue
        matches.append((rank, symbol))
    symbols = [symbol for _, symbol in sorted(matches)[:limit]]
    if not symbols:
        return ok([])
    sql = text("SELECT symbol, industry, is_default FROM stocks WHERE symbol IN :symbols")
    sql = sql.bindparams(bindparam("symbols", expanding=True))
    with engine.connect() as conn:
        stocks = {row.symbol: row for row in conn.execute(sql, {"symbols": symbols})}
    items = []
    for symbol in symbols:
        row = stocks.get(symbol)
        item = dict(catalog[symbol], in_db=row is not None, is_default=bool(row and row.is_default))
        if row and row.industry != "其他":
            item["industry"] = row.industry
        items.append(item)
    return ok(items)


@app.get("/api/stocks")
def list_stocks(
    industry: str | None = None,
    keyword: str | None = None,
    order: str = Query("desc", pattern="^(asc|desc)$", description="涨跌幅排序：desc 从高到低 / asc 从低到高"),
    sort: str = Query("change_pct", pattern="^(change_pct|recent)$", description="排序方式：change_pct 涨跌幅 / recent 最近浏览"),
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(10, ge=1, le=100, description="每页条数"),
    only_default: bool = False,
    scope: str | None = Query(
        None,
        pattern="^(watchlist|featured|recent|all)$",
        description="分组视图：watchlist 我的自选 / featured 热门精选 / recent 最近浏览 / all 全部已收录",
    ),
):
    """分页查询股票列表，支持分组视图、按行业精确筛选、模糊搜索及涨跌幅/最近浏览排序。"""
    conditions, params = [], {}
    effective_scope = scope or ("watchlist" if only_default else "all")
    use_seed_filter = False
    if effective_scope == "watchlist":
        conditions.append("is_default = 1")
    elif effective_scope == "featured":
        conditions.append("symbol IN :seed_symbols")
        params["seed_symbols"] = sorted(SEED_SYMBOLS)
        use_seed_filter = True
    if industry:
        conditions.append("industry = :industry")
        params["industry"] = industry
    if keyword:
        conditions.append("(name LIKE :keyword OR symbol LIKE :keyword)")
        params["keyword"] = f"%{keyword}%"

    where_sql = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    order_sql = "ASC" if order == "asc" else "DESC"
    if sort == "recent":
        order_clause = "ORDER BY (last_viewed_at IS NULL) ASC, last_viewed_at DESC, symbol ASC"
    else:
        order_clause = f"ORDER BY change_pct {order_sql}, symbol ASC"

    sql_count = text(f"SELECT COUNT(*) FROM stocks{where_sql}")
    sql_items = text(f"SELECT * FROM stocks{where_sql} {order_clause} LIMIT :limit OFFSET :offset")
    if use_seed_filter:
        sql_count = sql_count.bindparams(bindparam("seed_symbols", expanding=True))
        sql_items = sql_items.bindparams(bindparam("seed_symbols", expanding=True))
    query_params = {**params, "limit": page_size, "offset": (page - 1) * page_size}

    with engine.connect() as conn:
        total = conn.execute(sql_count, params).scalar()
        rows = conn.execute(sql_items, query_params).fetchall()

    return ok({
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [row_to_dict(r) for r in rows],
    })


@app.get("/api/stocks/refresh/status")
def refresh_status():
    """查询自选行情刷新状态、数据库最新交易日与当前是否可刷新。"""
    with engine.connect() as conn:
        last = conn.execute(text("""
            SELECT refreshed_at, total, success, failed
            FROM refresh_log ORDER BY id DESC LIMIT 1
        """)).fetchone()
        done = _today_success_record(conn)
        latest_trade_date = conn.execute(text("SELECT MAX(trade_date) FROM daily_quotes")).scalar()

    running = _refresh_lock.locked()
    last_data = None if last is None else {
        "refreshed_at": _format_dt(last.refreshed_at),
        "total": last.total,
        "success": last.success,
        "failed": last.failed,
    }
    return ok({
        "last": last_data,
        "last_updated_today": done is not None,
        "last_updated_at": _format_dt(done.refreshed_at) if done is not None else None,
        "data_latest_date": str(latest_trade_date)[:10] if latest_trade_date is not None else None,
        "running": running,
        "can_refresh": done is None and not running,
    })


@app.post("/api/stocks/refresh")
def refresh_all_stocks(
    force: bool = Query(False, description="忽略“今天已更新过”的限制强制重跑（仅调试/验收用）"),
    only_default: bool = Query(False, description="是否仅刷新常驻自选股；默认 false 刷新全部已收录股票"),
):
    """逐只在线拉取已收录股票的最新日线（每只间隔 1 秒，默认每日限成功一次，不改变自选与最近浏览顺序）。"""
    if not _refresh_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="正在更新中，请勿重复点击")

    try:
        with engine.connect() as conn:
            done = _today_success_record(conn)
            where_sql = " WHERE is_default = 1" if only_default else ""
            rows = conn.execute(text(
                f"SELECT symbol, name, industry FROM stocks{where_sql} ORDER BY is_default DESC, symbol ASC"
            )).fetchall()

        if not force and done is not None:
            at = _format_dt(done.refreshed_at, "%H:%M")
            raise HTTPException(status_code=429, detail=f"今日已更新过（{at}），请勿重复点击，明天再试")
        if not rows:
            raise HTTPException(status_code=404, detail="暂无自选股可更新" if only_default else "暂无已收录股票可更新")

        results = []
        for index, row in enumerate(rows):
            if index:
                time.sleep(REFRESH_SLEEP_SECONDS)
            try:
                market_symbol = market_symbol_for(row.symbol)
                with _symbol_locks.setdefault(row.symbol, threading.Lock()):
                    count = sync_stock(
                        row.symbol, market_symbol, row.name, row.industry,
                        allow_fallback=False, raise_errors=True,
                        save_csv=row.symbol in SEED_SYMBOLS,
                        is_default=None, touch_viewed=False,
                    )
                if not count:
                    raise ValueError("未获取到有效行情")
                results.append({"symbol": row.symbol, "name": row.name, "ok": True, "days": count})
            except Exception as exc:
                results.append({
                    "symbol": row.symbol,
                    "name": row.name,
                    "ok": False,
                    "error": _refresh_error_text(exc),
                })

        success = sum(1 for item in results if item["ok"])
        failed = len(results) - success
        refreshed_at = datetime.now()
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO refresh_log (refreshed_at, total, success, failed, detail)
                VALUES (:refreshed_at, :total, :success, :failed, :detail)
            """), {
                "refreshed_at": refreshed_at,
                "total": len(results),
                "success": success,
                "failed": failed,
                "detail": _compact_refresh_detail(results),
            })
        with engine.connect() as conn:
            latest_date = conn.execute(text("SELECT MAX(trade_date) FROM daily_quotes")).scalar()
    finally:
        _refresh_lock.release()

    return ok({
        "total": len(results),
        "success": success,
        "failed": failed,
        "results": results,
        "latest_date": str(latest_date)[:10] if latest_date is not None else None,
        "refreshed_at": refreshed_at.strftime("%Y-%m-%d %H:%M:%S"),
    }, message=f"更新完成：成功 {success} 只，失败 {failed} 只")


def _touch_stock(conn, symbol):
    conn.execute(text("UPDATE stocks SET last_viewed_at=:now WHERE symbol=:symbol"),
                 {"symbol": symbol, "now": datetime.now().isoformat(" ")})
    return conn.execute(text("SELECT * FROM stocks WHERE symbol=:symbol"), {"symbol": symbol}).first()


@app.post("/api/stocks/{symbol}/sync")
def sync_one(symbol: str = Path(..., min_length=6, max_length=6), force: bool = False):
    """按需同步单只股票近 120 日行情入库（命中本地缓存不联网，超限自动按 LRU 清理临时股）。"""
    try:
        market_symbol = market_symbol_for(symbol)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc

    with _symbol_locks.setdefault(symbol, threading.Lock()):
        key = {"symbol": symbol}
        sql = text("SELECT * FROM stocks WHERE symbol=:symbol")
        with engine.begin() as conn:
            row = conn.execute(sql, key).first() if force else _touch_stock(conn, symbol)
        if row and not force:
            return ok({"stock": row_to_dict(row), "synced": False, "days": None, "evicted": []},
                      message="已命中本地缓存")

        item = row._mapping if row else _catalog().get(symbol)
        if not item:
            raise HTTPException(404, detail="名录中未找到该股票代码")
        try:
            count = sync_stock(
                symbol, market_symbol, item["name"], item["industry"],
                allow_fallback=False, raise_errors=True, save_csv=symbol in SEED_SYMBOLS,
                is_default=None,
            )
        except OSError as exc:
            raise HTTPException(502, detail=_refresh_error_text(exc)) from exc
        except (ValueError, KeyError, IndexError) as exc:
            raise HTTPException(422, detail=_refresh_error_text(exc)) from exc

        evicted = evict_temp_stocks()
        with engine.connect() as conn:
            row = conn.execute(sql, key).first()
        if row is None:
            raise HTTPException(409, detail="该股票已被移出缓存，请检查缓存容量后重试")
        return ok({"stock": row_to_dict(row), "synced": True, "days": count, "evicted": evicted},
                  message="已获取近 120 日行情并入库")


@app.patch("/api/stocks/{symbol}/watchlist")
def update_watchlist(update: WatchlistUpdate, symbol: str = Path(..., min_length=6, max_length=6)):
    """加入或取消常驻自选股（常驻股免于 LRU 淘汰，取消后触发临时容量检查）。"""
    with engine.begin() as conn:
        conn.execute(text("UPDATE stocks SET is_default=:flag, last_viewed_at=:now WHERE symbol=:symbol"),
                     {"flag": int(update.is_default), "now": datetime.now().isoformat(" "), "symbol": symbol})
        row = conn.execute(text("SELECT * FROM stocks WHERE symbol=:symbol"), {"symbol": symbol}).first()
        if row is None:
            raise HTTPException(404, detail="股票不存在")
    if not update.is_default:
        evict_temp_stocks()
    return ok(row_to_dict(row), message="已加入自选" if update.is_default else "已取消自选")


@app.get("/api/stocks/{symbol}/trend", summary="个股技术趋势参考")
def stock_trend(symbol: str = Path(..., pattern=r"^[0-9]{6}$", description="6 位股票代码")):
    """按最近 30 条日线估算次日偏强概率，返回量价信号和历史回测指标。

    股票未收录时返回 404，有效行情不足 21 日或模型不可用时返回 available=false。
    """
    with engine.connect() as conn:
        params = {"symbol": symbol}
        if not conn.execute(text("SELECT 1 FROM stocks WHERE symbol=:symbol"), params).scalar():
            raise HTTPException(404, detail="股票不存在")
        rows = conn.execute(text("""
            SELECT trade_date, close, volume, change_pct FROM daily_quotes
            WHERE symbol=:symbol ORDER BY trade_date DESC LIMIT 30
        """), params).mappings().all()
    return ok(predict_stock_trend(rows[::-1]), message="ok")


@app.get("/api/stocks/{symbol}/sentiment")
def stock_sentiment(
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
    refresh: bool = Query(False, description="是否忽略本地缓存强制拉取最新公开财经新闻"),
):
    """按股票代码实时拉取公开财经新闻并返回情感分析结果（默认 6 小时 MySQL 缓存）。"""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT symbol, name FROM stocks WHERE symbol = :symbol"), {"symbol": symbol}
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="股票不存在")
    return ok(get_stock_sentiment(symbol, stock_name=row.name, force_refresh=refresh))


@app.get("/api/stocks/{symbol}")
def get_stock(
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
    days: int = Query(30, ge=10, le=60, description="返回最近几个交易日"),
):
    """查询个股基本信息及最近 days 个交易日行情（预读最多 9 日计算 MA5 / MA10）。"""
    sql_history = """
        SELECT trade_date, open, high, low, close, volume, change_pct
        FROM daily_quotes
        WHERE symbol = :symbol
        ORDER BY trade_date DESC
        LIMIT :days
    """
    with engine.begin() as conn:
        stock = _touch_stock(conn, symbol)
        if stock is None:
            raise HTTPException(status_code=404, detail="股票不存在")
        rows = conn.execute(text(sql_history), {"symbol": symbol, "days": days + 9}).fetchall()[::-1]

    history = [row_to_dict(r) for r in rows]
    closes = [h["close"] for h in history]
    for i, h in enumerate(history):
        h["ma5"] = round(sum(closes[i - 4:i + 1]) / 5, 2) if i >= 4 else None
        h["ma10"] = round(sum(closes[i - 9:i + 1]) / 10, 2) if i >= 9 else None

    return ok({"stock": row_to_dict(stock), "history": history[-days:]})


@app.get("/api/agent/config", summary="获取 AI 助手支持的在线服务商与默认状态")
def agent_config():
    """返回智谱 AI、Google Gemini、自定义服务商清单及默认配置状态，不返回真实密钥。"""
    return ok(get_public_config())


@app.post("/api/agent/test", summary="测试大模型 API 连通性")
def agent_test(cfg: AgentLLMConfig | None = None):
    """发送极小 Token 测试请求验证当前选择的服务商与密钥是否可用。"""
    try:
        return ok(test_llm_connection(cfg.model_dump() if cfg else None))
    except AgentConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentUpstreamError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/stocks/{symbol}/agent/diagnosis", summary="生成个股 AI 智能诊股摘要")
def stock_agent_diagnosis(
    symbol: str = Path(..., pattern=r"^[0-9]{6}$", description="6 位股票代码"),
    body: AgentDiagnosisIn | None = None,
):
    """基于个股真实日线、11 项技术趋势模型、实时新闻情绪与大盘指数生成结构化诊股摘要。"""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT symbol, name, industry, close, change_pct FROM stocks WHERE symbol = :symbol"),
            {"symbol": symbol},
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="股票不存在")
    try:
        llm_cfg = body.llm.model_dump() if (body and body.llm) else None
        return ok(diagnose_stock(row_to_dict(row), llm_cfg=llm_cfg))
    except AgentConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentUpstreamError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/agent/chat", summary="全站通用 AI 侧边助手多轮问答")
def agent_chat(body: AgentChatIn):
    """首页模式自动调用大盘与自选看板工具，详情页传入 symbol 自动锁定个股工具链。"""
    stock = None
    if body.symbol:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT symbol, name, industry, close, change_pct FROM stocks WHERE symbol = :symbol"),
                {"symbol": body.symbol},
            ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="股票不存在")
        stock = row_to_dict(row)
    try:
        result = chat_with_agent(
            message=body.message,
            stock=stock,
            history=[item.model_dump() for item in body.history],
            llm_cfg=body.llm.model_dump() if body.llm else None,
        )
    except AgentConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AgentUpstreamError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ok(result)


@app.get("/api/market/indices")
def market_indices(refresh: bool = Query(False, description="是否忽略 60 秒缓存强制刷新")):
    """获取大盘指数实时行情（上证指数、深证成指、创业板指、沪深300；60 秒内存缓存，异常自动回退）。"""
    return ok(fetch_market_indices(force=refresh))


@app.get("/api/stats")
def stats():
    """汇总市场股票总数、涨跌平家数、平均/极值涨跌幅及各行业分组统计。"""
    sql_total = """
        SELECT COUNT(*) AS total,
               IFNULL(AVG(change_pct), 0) AS avg_change_pct,
               IFNULL(MAX(change_pct), 0) AS max_change_pct,
               IFNULL(MIN(change_pct), 0) AS min_change_pct
        FROM stocks
    """
    sql_by_industry = """
        SELECT industry, COUNT(*) AS count, IFNULL(AVG(change_pct), 0) AS avg_change_pct
        FROM stocks
        GROUP BY industry
        ORDER BY avg_change_pct DESC
    """
    sql_featured = text("SELECT COUNT(*) FROM stocks WHERE symbol IN :seed_symbols").bindparams(
        bindparam("seed_symbols", expanding=True)
    )
    with engine.connect() as conn:
        total = dict(conn.execute(text(sql_total)).fetchone()._mapping)
        pcts = [float(r[0]) for r in conn.execute(text("SELECT change_pct FROM stocks")).fetchall()]
        by_industry = [dict(r._mapping) for r in conn.execute(text(sql_by_industry)).fetchall()]
        watchlist_count = conn.execute(text("SELECT COUNT(*) FROM stocks WHERE is_default = 1")).scalar() or 0
        featured_count = conn.execute(sql_featured, {"seed_symbols": sorted(SEED_SYMBOLS)}).scalar() or 0

    total["up_count"] = sum(1 for p in pcts if p > 0)
    total["down_count"] = sum(1 for p in pcts if p < 0)
    total["flat_count"] = sum(1 for p in pcts if p == 0)
    total["watchlist_count"] = int(watchlist_count)
    total["featured_count"] = int(featured_count)

    for item in [total, *by_industry]:
        for key, value in list(item.items()):
            if isinstance(value, (float, Decimal)):
                item[key] = round(float(value), 2)
    return ok({**total, "by_industry": by_industry})


@app.post("/api/stocks", status_code=201)
def create_stock(stock: StockIn):
    """新增单只股票基本信息（重复代码返回 409）。"""
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM stocks WHERE symbol = :symbol"), {"symbol": stock.symbol}
        ).scalar()
        if exists:
            raise HTTPException(status_code=409, detail="股票代码已存在")
        conn.execute(text(INSERT_STOCK_SQL), stock.model_dump())

    return ok(stock.model_dump(), message="创建成功")


@app.put("/api/stocks/{symbol}")
def update_stock(
    stock: StockUpdate,
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
):
    """更新指定股票基本信息与最新行情快照（不存在返回 404）。"""
    sql_update = """
        UPDATE stocks
        SET name = :name, industry = :industry, close = :close, change_pct = :change_pct
        WHERE symbol = :symbol
    """
    params = {"symbol": symbol, **stock.model_dump()}
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM stocks WHERE symbol = :symbol"), {"symbol": symbol}
        ).scalar()
        if not exists:
            raise HTTPException(status_code=404, detail="股票不存在")
        conn.execute(text(sql_update), params)

    return ok(params, message="更新成功")


@app.delete("/api/stocks/{symbol}")
def delete_stock(
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
):
    """删除指定股票及关联的全部日线历史行情（不存在返回 404）。"""
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT * FROM stocks WHERE symbol = :symbol"), {"symbol": symbol}
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="股票不存在")
        deleted = row_to_dict(row)
        conn.execute(text("DELETE FROM stock_news WHERE symbol = :symbol"), {"symbol": symbol})
        conn.execute(text("DELETE FROM daily_quotes WHERE symbol = :symbol"), {"symbol": symbol})
        conn.execute(text("DELETE FROM stocks WHERE symbol = :symbol"), {"symbol": symbol})

    return ok(deleted, message="删除成功")


# 前端静态页面（必须挂载在所有 /api 路由之后）
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
