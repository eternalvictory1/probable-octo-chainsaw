"""在线 AI 诊股与多轮复盘 Agent 模块（智谱 AI + Google Gemini + 自定义 OpenAI 兼容）。

零本地模型部署：基于标准 OpenAI 兼容接口封装本系统真实行情、11 项技术趋势模型、实时新闻情绪、
大盘指数与自选看板工具，提供：
1. 个股一键结构化「AI 智能诊股」摘要（diagnose_stock）
2. 全站通用侧边抽屉多轮 Tool-Calling 问答（chat_with_agent，自动适配首页大盘自选与详情页个股）
3. 服务端默认智谱 Key 与前端用户自带 Key 双模式解析（不落库、不记录日志）

命令行调试用法（在项目根目录运行）：
    python agent.py 600519
"""
from datetime import datetime
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlparse

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    RateLimitError,
)
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

load_dotenv(BASE_DIR / ".env")

import database
from import_quotes import fetch_market_indices
from ml.sentiment import get_stock_sentiment
from ml.trend_model import predict_stock_trend

MAX_TOOL_ROUNDS = 4
MAX_HISTORY_MESSAGES = 12
LLM_TIMEOUT_SECONDS = 35.0
DISCLAIMER = "基于本系统公开行情与实时财经资讯生成，仅供课程学习与数据分析参考，不构成投资建议。"

PROVIDERS = {
    "zhipu": {
        "name": "智谱 AI（BigModel）",
        "base_url": "https://open.bigmodel.cn/api/paas/v4/",
        "env_key": "ZHIPU_API_KEY",
        "env_model": "ZHIPU_MODEL",
        "default_model": "glm-4-flash-250414",
        "models": ["glm-4-flash-250414", "glm-4-flash", "glm-4-air"],
        "needs_base_url": False,
        "doc_url": "https://open.bigmodel.cn/",
        "note": "国内直连，Flash 系列免充值不限量，默认推荐",
    },
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "env_key": "GEMINI_API_KEY",
        "env_model": "GEMINI_MODEL",
        "default_model": "gemini-2.5-flash",
        "models": ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro"],
        "needs_base_url": False,
        "doc_url": "https://aistudio.google.com/apikey",
        "note": "Google 官方免费额度高（需当前网络可访问 Google）",
    },
    "custom": {
        "name": "自定义（OpenAI 兼容）",
        "base_url": "",
        "env_key": "",
        "env_model": "",
        "default_model": "",
        "models": [],
        "needs_base_url": True,
        "doc_url": "",
        "note": "兼容阿里云百炼、魔搭 ModelScope、DeepSeek、硅基流动等 OpenAI 格式接口",
    },
}

TOOL_LABELS = {
    "get_stock_quote_summary": "日线行情",
    "get_stock_trend_signal": "趋势模型",
    "get_stock_news_sentiment": "实时新闻",
    "get_market_indices": "大盘指数",
    "compare_peer_stocks": "同行对比",
    "get_watchlist_overview": "自选与看板概览",
    "get_stock_brief": "个股全维简报",
}

STOCK_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_stock_quote_summary",
            "description": "获取当前个股近期真实日线行情、最新价、涨跌幅、区间高低点、MA5/MA10 均线及近 5 日明细",
            "parameters": {
                "type": "object",
                "properties": {"days": {"type": "integer", "description": "统计最近交易日数（10-60），默认 20"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_trend_signal",
            "description": "获取当前个股 11 项无量纲技术趋势模型的次日偏强概率、三档信号、均线/量能/RSI(6) 因子与历史回测胜率",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_news_sentiment",
            "description": "获取当前个股近期实时新浪财经新闻、利好/利空占比、综合情绪指数（0-100）、热词及最新标题",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_indices",
            "description": "获取上证指数、深证成指、创业板指、沪深300 的最新大盘环境",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_peer_stocks",
            "description": "查询同行业已收录股票或按名称/代码查找另一只股票的最新行情用于对比",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "可选：股票代码或名称，留空查同行业"}},
            },
        },
    },
]

MARKET_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "get_market_indices",
            "description": "获取上证指数、深证成指、创业板指、沪深300 最新大盘点位与涨跌幅",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_watchlist_overview",
            "description": "获取当前系统内「我的自选股」和「全部已收录股票」的涨跌排行、平均涨跌幅与行业表现概览",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_brief",
            "description": "按股票代码或简称查询系统内某只已收录股票的日线行情、技术趋势信号和实时新闻情绪",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "股票 6 位代码或简称，如 600519 或 茅台"}},
                "required": ["query"],
            },
        },
    },
]

CHAT_SYSTEM_PROMPT = """你是一位专业、克制、表达清晰流畅的 A 股数据分析助手，内置于「股票分析系统」中。
工作要求：
1. 必须优先调用工具读取系统真实行情、技术指标、实时新闻或大盘数据后再分析，严禁编造未查到的数字或公告。
2. 回答简洁有层次（善用简短小标题、加粗关键词和要点列表），像专业投研简报，不堆砌废话和机械模板。
3. 客观呈现正反两面，不给明确买卖指令、目标价或仓位承诺，结尾简短注明“仅供学习与复盘参考，不构成投资建议”。"""

DIAGNOSIS_SYSTEM_PROMPT = """你是内置于股票看盘页的「AI 智能诊股」摘要引擎。
请严格依据提供的真实行情、11 项技术趋势模型、实时财经新闻情绪和大盘指数数据，输出精炼、客观、像专业看盘 App 诊股卡一样的 JSON 结论。
只输出纯 JSON 对象（不要额外解释或 Markdown 代码围栏），字段必须完整包含：
{
  "stance": "偏多" 或 "中性" 或 "偏空",
  "headline": "不超过 32 字的一句话核心定性结论（带关键判断，不喊口号、不给买卖指令）",
  "technical": "1-2 句技术面要点（点出均线、量能、RSI 或模型概率信号，引用真实数字）",
  "sentiment": "1-2 句消息面要点（点出利好/利空占比、情绪方向及核心热点，无新闻则如实说明）",
  "risk": "1 句具体客观的风险或不确定性提示（如高位超买、波动放大、消息面分歧或统计样本局限）"
}"""


class AgentConfigError(ValueError):
    """模型配置缺失、服务商非法或自定义地址不合规。"""


class AgentUpstreamError(RuntimeError):
    """上游大模型接口调用失败（已脱敏，绝不含密钥）。"""


def _server_key(provider_id: str) -> str:
    spec = PROVIDERS.get(provider_id)
    if not spec or not spec["env_key"]:
        return ""
    val = (os.environ.get(spec["env_key"]) or "").strip()
    if val in {"your_zhipu_api_key_here", "your_gemini_api_key_here"}:
        return ""
    return val


def _provider_default_model(provider_id: str) -> str:
    spec = PROVIDERS[provider_id]
    if spec["env_model"]:
        env_val = (os.environ.get(spec["env_model"]) or "").strip()
        if env_val:
            return env_val
    return spec["default_model"]


def get_public_config() -> dict:
    """返回前端展示所需的公开服务商清单与默认就绪状态（绝不返回真实 Key）。"""
    default_provider = (os.environ.get("LLM_DEFAULT_PROVIDER") or "zhipu").strip().lower()
    if default_provider not in ("zhipu", "gemini"):
        default_provider = "zhipu"
    providers = [
        {
            "id": pid,
            "name": spec["name"],
            "default_model": _provider_default_model(pid),
            "models": list(spec["models"]),
            "server_configured": bool(_server_key(pid)),
            "needs_base_url": spec["needs_base_url"],
            "doc_url": spec["doc_url"],
            "note": spec["note"],
        }
        for pid, spec in PROVIDERS.items()
    ]
    return {
        "default_provider": default_provider,
        "default_configured": bool(_server_key(default_provider)),
        "providers": providers,
    }


def _validate_custom_base_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AgentConfigError("自定义 API 地址必须以 https:// 开头且包含有效域名")
    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "ip6-localhost"} or host.endswith((".local", ".internal", ".localhost")):
        raise AgentConfigError("不允许使用本机或内网地址作为自定义 API 端点")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
    ):
        raise AgentConfigError("不允许使用内网、环回或保留 IP 作为自定义 API 端点")
    return cleaned + "/"


def resolve_llm_settings(llm_cfg: dict | None = None) -> dict:
    """解析本次调用的服务商、Base URL、模型名与 API Key（用户绑定优先于服务端默认）。"""
    cfg = llm_cfg or {}
    default_provider = (os.environ.get("LLM_DEFAULT_PROVIDER") or "zhipu").strip().lower()
    if default_provider not in ("zhipu", "gemini"):
        default_provider = "zhipu"

    provider = (cfg.get("provider") or default_provider).strip().lower()
    if provider not in PROVIDERS:
        raise AgentConfigError(f"不支持的模型服务商：{provider}，请选择智谱 AI、Google Gemini 或自定义接口")

    spec = PROVIDERS[provider]
    user_key = (cfg.get("api_key") or "").strip()
    using_custom_key = bool(user_key)
    api_key = user_key or _server_key(provider)
    if not api_key:
        raise AgentConfigError(
            f"尚未配置 {spec['name']} 的 API Key：请点击 AI 助手右上角齿轮「⚙️」绑定自己的智谱或 Gemini 密钥，"
            "或在服务端 .env 中配置默认智谱 Key"
        )

    if provider == "custom":
        base_url = _validate_custom_base_url(cfg.get("base_url") or "")
        model = (cfg.get("model") or "").strip()
        if not model:
            raise AgentConfigError("使用自定义接口时请填写模型名称（如 deepseek-chat、qwen-plus）")
    else:
        base_url = spec["base_url"]
        model = (cfg.get("model") or "").strip() or _provider_default_model(provider)

    return {
        "provider": provider,
        "provider_name": spec["name"],
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "using_custom_key": using_custom_key,
    }


def _friendly_llm_error(exc: Exception, provider: str) -> str:
    if isinstance(exc, AuthenticationError):
        return "API Key 无效或已过期，请在 AI 设置（⚙️）中检查后重试"
    if isinstance(exc, RateLimitError):
        return "接口触发限流或额度不足（429），请稍后再试或切换其他模型"
    if isinstance(exc, NotFoundError):
        return "指定的模型名称不可用（404），请在 AI 设置中核对模型名"
    if isinstance(exc, (APITimeoutError, APIConnectionError)):
        if provider == "gemini":
            return "连接 Google Gemini 超时或网络不可达，请确认当前网络可访问 Google，或切换智谱 AI"
        return "连接大模型服务超时或网络异常，请稍后重试"
    if isinstance(exc, BadRequestError):
        return "模型拒绝了本次请求参数，请检查所选模型是否支持对话接口"
    if isinstance(exc, APIStatusError):
        return f"模型服务返回异常状态（HTTP {exc.status_code}），请稍后重试"
    return "AI 服务暂时不可用，请稍后重试"


def _create_client(resolved: dict) -> OpenAI:
    return OpenAI(
        api_key=resolved["api_key"],
        base_url=resolved["base_url"],
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=1,
    )


# ==================== 本系统真实数据工具集 ====================

def _tool_quote_summary(symbol: str, days: int = 20) -> tuple[dict, str]:
    days = max(10, min(60, int(days or 20)))
    with database.engine.connect() as conn:
        stock = conn.execute(
            text("SELECT symbol, name, industry, close, change_pct, is_default FROM stocks WHERE symbol = :s"),
            {"s": symbol},
        ).mappings().first()
        if stock is None:
            return {"available": False, "message": "未找到该股票"}, "未找到行情"
        rows = conn.execute(
            text("""
                SELECT trade_date, open, high, low, close, volume, change_pct
                FROM daily_quotes
                WHERE symbol = :s
                ORDER BY trade_date DESC
                LIMIT :limit
            """),
            {"s": symbol, "limit": days + 9},
        ).mappings().all()[::-1]

    if not rows:
        return {"available": False, "stock": dict(stock), "message": "暂无历史日线"}, "暂无日线"

    closes = [float(r["close"]) for r in rows]
    window = rows[-days:]
    ma5 = round(sum(closes[-5:]) / 5, 2) if len(closes) >= 5 else None
    ma10 = round(sum(closes[-10:]) / 10, 2) if len(closes) >= 10 else None
    first_open = float(window[0]["open"])
    last_close = float(window[-1]["close"])
    period_pct = round((last_close - first_open) / first_open * 100, 2) if first_open > 0 else 0.0
    recent_5 = [
        {
            "date": str(r["trade_date"])[:10],
            "close": round(float(r["close"]), 2),
            "change_pct": round(float(r["change_pct"]), 2),
            "volume_wan_shou": round(float(r["volume"]) / 1_000_000, 2),
        }
        for r in window[-5:]
    ]
    payload = {
        "available": True,
        "symbol": stock["symbol"],
        "name": stock["name"],
        "industry": stock["industry"],
        "latest_date": str(window[-1]["trade_date"])[:10],
        "close": round(float(stock["close"]), 2),
        "change_pct": round(float(stock["change_pct"]), 2),
        "window_days": len(window),
        "period_change_pct": period_pct,
        "period_high": round(max(float(r["high"]) for r in window), 2),
        "period_low": round(min(float(r["low"]) for r in window), 2),
        "ma5": ma5,
        "ma10": ma10,
        "recent_5_days": recent_5,
    }
    return payload, f"{stock['name']} 近 {len(window)} 日（截至 {payload['latest_date']}）"


def _tool_trend_signal(symbol: str) -> tuple[dict, str]:
    with database.engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT trade_date, close, volume, change_pct
                FROM daily_quotes
                WHERE symbol = :s
                ORDER BY trade_date DESC
                LIMIT 30
            """),
            {"s": symbol},
        ).mappings().all()[::-1]
    result = predict_stock_trend(rows)
    if result.get("available"):
        detail = f"{result['signal']}（偏强概率 {result['up_probability']}%）"
    else:
        detail = result.get("message", "样本不足")
    return result, detail


def _tool_news_sentiment(symbol: str, stock_name: str) -> tuple[dict, str]:
    data = get_stock_sentiment(symbol, stock_name=stock_name, force_refresh=False)
    compact = {
        "score": data["score"],
        "summary": data["summary"],
        "total": data["total"],
        "counts": data["counts"],
        "keywords": [k["word"] for k in (data.get("keywords") or [])[:6]],
        "fetched_at": data.get("fetched_at"),
        "notice": data.get("notice") or "",
        "headlines": [
            {
                "time": item["pub_time"],
                "label": item["label"],
                "title": item["title"],
                "matched_words": item.get("matched_words", []),
            }
            for item in (data.get("news") or [])[:8]
        ],
    }
    return compact, f"{data['summary']}（{data['score']}/100，近 {data['total']} 条）"


def _tool_market_indices() -> tuple[dict, str]:
    data = fetch_market_indices(force=False)
    indices = data.get("indices") or []
    detail = "、".join(f"{i['name']} {i['change_pct']:+.2f}%" for i in indices[:2]) if indices else "指数暂不可用"
    return data, detail


def _tool_compare_peers(symbol: str, industry: str, query: str = "") -> tuple[dict, str]:
    q = (query or "").strip()
    with database.engine.connect() as conn:
        if q:
            rows = conn.execute(
                text("""
                    SELECT symbol, name, industry, close, change_pct
                    FROM stocks
                    WHERE symbol != :s AND (symbol LIKE :q OR name LIKE :q)
                    ORDER BY change_pct DESC
                    LIMIT 5
                """),
                {"s": symbol, "q": f"%{q}%"},
            ).mappings().all()
        else:
            rows = conn.execute(
                text("""
                    SELECT symbol, name, industry, close, change_pct
                    FROM stocks
                    WHERE symbol != :s AND industry = :ind
                    ORDER BY change_pct DESC
                    LIMIT 5
                """),
                {"s": symbol, "ind": industry},
            ).mappings().all()
            if not rows:
                rows = conn.execute(
                    text("""
                        SELECT symbol, name, industry, close, change_pct
                        FROM stocks
                        WHERE symbol != :s
                        ORDER BY is_default DESC, change_pct DESC
                        LIMIT 5
                    """),
                    {"s": symbol},
                ).mappings().all()

    peers = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "industry": r["industry"],
            "close": round(float(r["close"]), 2),
            "change_pct": round(float(r["change_pct"]), 2),
        }
        for r in rows
    ]
    note = "" if peers else "本地暂无匹配的对比股，可先在首页搜索收录该股后再对比"
    return {"query": q or industry, "peers": peers, "note": note}, f"对比 {len(peers)} 只股票"


def _tool_watchlist_overview() -> tuple[dict, str]:
    with database.engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT symbol, name, industry, close, change_pct, is_default
                FROM stocks
                ORDER BY is_default DESC, change_pct DESC, symbol ASC
            """)
        ).mappings().all()
    items = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "industry": r["industry"],
            "close": round(float(r["close"]), 2),
            "change_pct": round(float(r["change_pct"]), 2),
            "is_watchlist": bool(r["is_default"]),
        }
        for r in rows
    ]
    watchlist = [x for x in items if x["is_watchlist"]]
    avg_pct = round(sum(x["change_pct"] for x in items) / len(items), 2) if items else 0.0
    payload = {
        "total": len(items),
        "watchlist_count": len(watchlist),
        "up_count": sum(1 for x in items if x["change_pct"] > 0),
        "down_count": sum(1 for x in items if x["change_pct"] < 0),
        "avg_change_pct": avg_pct,
        "watchlist": watchlist[:12],
        "other_stocks": [x for x in items if not x["is_watchlist"]][:8],
    }
    return payload, f"自选 {len(watchlist)} 只 / 共收录 {len(items)} 只"


def _tool_stock_brief(query: str) -> tuple[dict, str]:
    q = (query or "").strip()
    if not q:
        return {"found": False, "message": "请提供股票代码或名称"}, "参数为空"
    with database.engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT symbol, name, industry, close, change_pct
                FROM stocks
                WHERE symbol = :exact OR name = :exact OR symbol LIKE :like OR name LIKE :like
                ORDER BY CASE WHEN symbol = :exact OR name = :exact THEN 0 ELSE 1 END, is_default DESC
                LIMIT 1
            """),
            {"exact": q, "like": f"%{q}%"},
        ).mappings().first()
    if row is None:
        return {"found": False, "message": f"本地尚未收录「{q}」，可先在首页顶部搜索并点击直达收录"}, f"未收录 {q}"
    quote, _ = _tool_quote_summary(row["symbol"], 20)
    trend, _ = _tool_trend_signal(row["symbol"])
    news, _ = _tool_news_sentiment(row["symbol"], row["name"])
    return {"found": True, "quote": quote, "trend": trend, "news_sentiment": news}, f"{row['name']}（{row['symbol']}）"


def _record_tool(used_tools: list[dict], tool_id: str, detail: str) -> None:
    label = TOOL_LABELS.get(tool_id, tool_id)
    for item in used_tools:
        if item["id"] == tool_id:
            item["detail"] = detail
            return
    used_tools.append({"id": tool_id, "name": label, "detail": detail})


def _execute_tool(name: str, args: dict, stock: dict | None) -> tuple[dict, str]:
    if name == "get_market_indices":
        return _tool_market_indices()
    if name == "get_watchlist_overview":
        return _tool_watchlist_overview()
    if name == "get_stock_brief":
        return _tool_stock_brief(args.get("query", ""))
    if stock is None:
        return {"error": "当前未锁定单只股票，请改用 get_stock_brief 指定代码或名称"}, "需指定股票"
    if name == "get_stock_quote_summary":
        return _tool_quote_summary(stock["symbol"], days=args.get("days", 20))
    if name == "get_stock_trend_signal":
        return _tool_trend_signal(stock["symbol"])
    if name == "get_stock_news_sentiment":
        return _tool_news_sentiment(stock["symbol"], stock["name"])
    if name == "compare_peer_stocks":
        return _tool_compare_peers(stock["symbol"], stock["industry"], query=args.get("query", ""))
    return {"error": f"未知工具：{name}"}, "跳过未知工具"


def _collect_stock_snapshot(stock: dict) -> tuple[dict, list[dict]]:
    used: list[dict] = []
    quote, qd = _tool_quote_summary(stock["symbol"], 20)
    _record_tool(used, "get_stock_quote_summary", qd)
    trend, td = _tool_trend_signal(stock["symbol"])
    _record_tool(used, "get_stock_trend_signal", td)
    news, nd = _tool_news_sentiment(stock["symbol"], stock["name"])
    _record_tool(used, "get_stock_news_sentiment", nd)
    indices, idx_d = _tool_market_indices()
    _record_tool(used, "get_market_indices", idx_d)
    return {"quote": quote, "trend": trend, "news_sentiment": news, "market_indices": indices}, used


def _collect_market_snapshot() -> tuple[dict, list[dict]]:
    used: list[dict] = []
    indices, idx_d = _tool_market_indices()
    _record_tool(used, "get_market_indices", idx_d)
    overview, ov_d = _tool_watchlist_overview()
    _record_tool(used, "get_watchlist_overview", ov_d)
    return {"market_indices": indices, "watchlist_overview": overview}, used


def _sanitize_history(history: list[dict] | None) -> list[dict]:
    clean = []
    for item in (history or [])[-MAX_HISTORY_MESSAGES:]:
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            clean.append({"role": role, "content": content[:1200]})
    return clean


def _parse_diagnosis_json(raw_text: str) -> dict:
    cleaned = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, re.S)
        if brace:
            cleaned = brace.group(0)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            stance = str(parsed.get("stance") or "中性").strip()
            if stance not in ("偏多", "中性", "偏空"):
                stance = "中性"
            headline = str(parsed.get("headline") or "").strip()
            technical = str(parsed.get("technical") or "").strip()
            sentiment = str(parsed.get("sentiment") or "").strip()
            risk = str(parsed.get("risk") or "").strip()
            if headline and (technical or sentiment):
                return {
                    "stance": stance,
                    "headline": headline[:80],
                    "technical": technical[:260] or "暂无技术面补充",
                    "sentiment": sentiment[:260] or "暂无消息面补充",
                    "risk": risk[:220] or "历史量价统计与公开资讯均存在滞后与不确定性，请注意控制风险。",
                }
    except json.JSONDecodeError:
        pass
    # 兜底：模型未严格输出 JSON 时仍返回可读结构化结论
    lines = [line.strip("-•* \t") for line in (raw_text or "").splitlines() if line.strip()]
    summary = lines[0][:80] if lines else "已综合近期行情、趋势模型与公开资讯完成复盘"
    body = " ".join(lines[1:])[:300] if len(lines) > 1 else (raw_text or "")[:300]
    return {
        "stance": "中性",
        "headline": summary,
        "technical": body or "请打开右侧 AI 助手继续查看详细技术面解读。",
        "sentiment": "已同步结合近期新浪财经公开资讯情绪，详见下方新闻列表。",
        "risk": "历史行情与统计模型仅供参考，请结合自身风险承受能力理性判断。",
    }


def diagnose_stock(stock: dict, llm_cfg: dict | None = None) -> dict:
    """为个股详情页生成一键结构化「AI 智能诊股」摘要卡片（4 维真实数据驱动）。"""
    resolved = resolve_llm_settings(llm_cfg)
    snapshot, used_tools = _collect_stock_snapshot(stock)
    client = _create_client(resolved)
    user_content = (
        f"请为 {stock['name']}（{stock['symbol']}，{stock['industry']}）生成智能诊股摘要 JSON。\n"
        f"最新真实数据快照：\n{json.dumps(snapshot, ensure_ascii=False)}"
    )
    try:
        resp = client.chat.completions.create(
            model=resolved["model"],
            messages=[
                {"role": "system", "content": DIAGNOSIS_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            temperature=0.25,
            max_tokens=500,
        )
        raw_reply = (resp.choices[0].message.content or "").strip()
    except Exception as exc:
        raise AgentUpstreamError(_friendly_llm_error(exc, resolved["provider"])) from exc

    if not raw_reply:
        raise AgentUpstreamError("模型未返回有效诊股内容，请稍后重试")

    structured = _parse_diagnosis_json(raw_reply)
    return {
        **structured,
        "symbol": stock["symbol"],
        "name": stock["name"],
        "used_tools": used_tools,
        "provider": resolved["provider"],
        "provider_name": resolved["provider_name"],
        "model": resolved["model"],
        "using_custom_key": resolved["using_custom_key"],
        "disclaimer": DISCLAIMER,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def chat_with_agent(
    message: str,
    stock: dict | None = None,
    history: list[dict] | None = None,
    llm_cfg: dict | None = None,
) -> dict:
    """全站通用多轮 AI 助手（自动识别首页看板模式 / 个股详情模式，工具调用失败自动降级）。"""
    resolved = resolve_llm_settings(llm_cfg)
    client = _create_client(resolved)
    clean_history = _sanitize_history(history)
    if stock is not None:
        scope_intro = (
            f"当前页面：个股详情页，锁定股票 {stock['name']}（代码 {stock['symbol']}，行业：{stock['industry']}，"
            f"最新收盘 {float(stock['close']):.2f} 元，涨跌幅 {float(stock['change_pct']):+.2f}%）。"
        )
        tools_schema = STOCK_TOOL_SCHEMAS
    else:
        scope_intro = "当前页面：股票行情首页看板（大盘指数 + 我的自选股 + 全部已收录股票）。"
        tools_schema = MARKET_TOOL_SCHEMAS

    messages: list[dict] = [
        {"role": "system", "content": CHAT_SYSTEM_PROMPT + "\n\n" + scope_intro},
        *clean_history,
        {"role": "user", "content": message.strip()},
    ]

    used_tools: list[dict] = []
    reply_text = ""
    fallback_used = False

    try:
        for _ in range(MAX_TOOL_ROUNDS):
            resp = client.chat.completions.create(
                model=resolved["model"],
                messages=messages,
                tools=tools_schema,
                tool_choice="auto",
                temperature=0.3,
                max_tokens=1000,
            )
            msg = resp.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None) or []
            if not tool_calls:
                reply_text = (msg.content or "").strip()
                break

            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                    }
                    for tc in tool_calls
                ],
            })
            for tc in tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except json.JSONDecodeError:
                    args = {}
                result, detail = _execute_tool(tc.function.name, args, stock)
                _record_tool(used_tools, tc.function.name, detail)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
        else:
            final_resp = client.chat.completions.create(
                model=resolved["model"],
                messages=messages,
                temperature=0.3,
                max_tokens=1000,
            )
            reply_text = (final_resp.choices[0].message.content or "").strip()
    except (AuthenticationError, RateLimitError, NotFoundError, APITimeoutError, APIConnectionError) as exc:
        raise AgentUpstreamError(_friendly_llm_error(exc, resolved["provider"])) from exc
    except Exception:
        reply_text = ""

    if not reply_text:
        fallback_used = True
        snapshot, used_tools = _collect_stock_snapshot(stock) if stock is not None else _collect_market_snapshot()
        fallback_messages = [
            {
                "role": "system",
                "content": (
                    CHAT_SYSTEM_PROMPT
                    + "\n\n"
                    + scope_intro
                    + "\n以下是系统最新真实数据快照（JSON），请直接依据这些数据简洁作答：\n"
                    + json.dumps(snapshot, ensure_ascii=False)
                ),
            },
            *clean_history,
            {"role": "user", "content": message.strip()},
        ]
        try:
            resp = client.chat.completions.create(
                model=resolved["model"],
                messages=fallback_messages,
                temperature=0.3,
                max_tokens=1000,
            )
            reply_text = (resp.choices[0].message.content or "").strip()
        except Exception as exc:
            raise AgentUpstreamError(_friendly_llm_error(exc, resolved["provider"])) from exc

    if not reply_text:
        raise AgentUpstreamError("模型未返回有效文本内容，请稍后重试或切换其他模型")

    return {
        "reply": reply_text,
        "used_tools": used_tools,
        "provider": resolved["provider"],
        "provider_name": resolved["provider_name"],
        "model": resolved["model"],
        "using_custom_key": resolved["using_custom_key"],
        "fallback_used": fallback_used,
        "disclaimer": DISCLAIMER,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def test_llm_connection(llm_cfg: dict | None = None) -> dict:
    """用极小 Token 校验所选大模型服务商与 API Key 是否连通可用。"""
    resolved = resolve_llm_settings(llm_cfg)
    client = _create_client(resolved)
    start = time.monotonic()
    try:
        resp = client.chat.completions.create(
            model=resolved["model"],
            messages=[{"role": "user", "content": "请回复 OK"}],
            max_tokens=16,
            temperature=0,
        )
        _ = (resp.choices[0].message.content or "").strip()
    except Exception as exc:
        raise AgentUpstreamError(_friendly_llm_error(exc, resolved["provider"])) from exc

    latency_ms = int((time.monotonic() - start) * 1000)
    return {
        "ok": True,
        "provider": resolved["provider"],
        "provider_name": resolved["provider_name"],
        "model": resolved["model"],
        "using_custom_key": resolved["using_custom_key"],
        "latency_ms": latency_ms,
        "message": f"连接成功（{resolved['provider_name']} · {resolved['model']}，耗时 {latency_ms} ms）",
    }


def main() -> int:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "600519"
    with database.engine.connect() as conn:
        row = conn.execute(
            text("SELECT symbol, name, industry, close, change_pct FROM stocks WHERE symbol = :s"),
            {"s": symbol},
        ).mappings().first()
    if row is None:
        print(f"未在数据库中找到股票 {symbol}")
        return 1
    result = diagnose_stock(dict(row))
    print(f"[{result['provider_name']} · {result['model']}] {result['stance']} | {result['headline']}")
    print("技术面：", result["technical"])
    print("消息面：", result["sentiment"])
    print("风险提示：", result["risk"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
