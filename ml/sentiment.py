"""实时公开财经新闻采集与金融情感词典分析模块。

按 6 位股票代码实时拉取新浪财经公开个股资讯，结合自定义金融词库、否定词翻转、
程度副词加权与疑问句过滤规则计算单条情感极性与个股综合情绪指数（0–100），
结果缓存于 stock_news 表（默认 6 小时有效）。

命令行调试用法（在项目根目录运行）：
    python ml/sentiment.py 600519
"""
from collections import Counter
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
import threading
import time

from bs4 import BeautifulSoup
import jieba
import requests
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database import INSERT_NEWS_SQL, engine
from import_quotes import market_symbol_for
from ml.live_archive import archive_news
from ml.news_archive import SHANGHAI

TEXT_DIR = BASE_DIR / "data" / "text"
DICT_PATH = TEXT_DIR / "sentiment_dict.json"
SINA_NEWS_URL = "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllNewsStock.php"
NEWS_CACHE_HOURS = int(os.environ.get("NEWS_CACHE_HOURS", "6"))
NEWS_LIMIT = 15
LABELS = ("positive", "neutral", "negative")
LABEL_CN = {"positive": "利好", "neutral": "中性", "negative": "利空"}

_RESOURCES: dict | None = None
_NEWS_LOCKS: dict[str, threading.Lock] = {}
_SENTENCE_SPLIT_RE = re.compile(r"[^。！？?!；;]+[。！？?!；;]*")
_QUESTION_END_RE = re.compile(r"[?？]\s*$")


def _load_stopwords(path: Path) -> set[str]:
    """读取停用词表（跳过空行与 # 注释行）。"""
    if not path.exists():
        return set()
    with open(path, encoding="utf-8") as file:
        return {line.strip() for line in file if line.strip() and not line.startswith("#")}


def _load_resources() -> dict:
    """惰性加载金融情感词典、停用词并向 jieba 注册领域词汇，导入时不产生副作用。"""
    global _RESOURCES
    if _RESOURCES is not None:
        return _RESOURCES
    with open(DICT_PATH, encoding="utf-8") as file:
        data = json.load(file)
    user_dict = TEXT_DIR / "user_dict.txt"
    if user_dict.exists():
        with open(user_dict, "rb") as dict_file:
            jieba.load_userdict(dict_file)
    degrees = data.get("degrees", [])
    question_words = data.get("question_words", [])
    for word in (*data["positive"], *data["negative"], *data["negations"], *degrees):
        if len(word) >= 2:
            jieba.add_word(word, freq=200)
    for word in question_words:
        jieba.add_word(word, freq=500)
    _RESOURCES = {
        "positive": set(data["positive"]),
        "negative": set(data["negative"]),
        "negations": set(data["negations"]),
        "degrees": set(degrees),
        "entity_stopwords": set(data["entity_stopwords"]),
        "stopwords": _load_stopwords(TEXT_DIR / "stopwords.txt"),
    }
    return _RESOURCES


def _format_dt(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _parse_dt(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _is_word(token: str) -> bool:
    """判断分词结果是否为有效词（剔除空白与纯标点符号）。"""
    return bool(token.strip()) and any(ch.isalnum() for ch in token)


def score_text(text_str: str) -> dict:
    """用金融情感词典 + 否定词/程度词状态机给单条文本打分。

    规则要点：
    - 保留原始标点作为作用域边界，遇到标点或命中情感词后否定/程度状态立即归零；
    - 否定词覆盖后 2 个有效词，程度词覆盖后 2 个有效词并将情感分值加倍；
    - 忽略以问号结尾的纯提问子句，避免“会不会被淘汰？”类疑问句误判极性。

    返回：{"label": "positive|neutral|negative", "score": [-1.0, 1.0], "matched_words": [...]}
    """
    res = _load_resources()
    pos_set, neg_set = res["positive"], res["negative"]
    negations, degrees = res["negations"], res["degrees"]

    raw_score = 0
    matched: list[str] = []
    sentences = _SENTENCE_SPLIT_RE.findall(str(text_str or ""))

    for sentence in sentences:
        if _QUESTION_END_RE.search(sentence):
            continue
        negate_ttl = 0
        degree_ttl = 0
        for token in jieba.lcut(sentence):
            if not _is_word(token):
                negate_ttl = 0
                degree_ttl = 0
                continue
            if token in negations:
                negate_ttl = 2
                continue
            if token in degrees:
                degree_ttl = 2
                continue

            polarity = 1 if token in pos_set else (-1 if token in neg_set else 0)
            if polarity:
                flipped = negate_ttl > 0
                amplified = degree_ttl > 0
                effective = -polarity if flipped else polarity
                if amplified:
                    effective *= 2
                raw_score += effective
                prefix = "不" if flipped else ""
                suffix = "×2" if amplified else ""
                tag = f"{'+' if effective > 0 else '-'}{prefix}{token}{suffix}"
                if tag not in matched:
                    matched.append(tag)
                negate_ttl = 0
                degree_ttl = 0
            else:
                if negate_ttl > 0:
                    negate_ttl -= 1
                if degree_ttl > 0:
                    degree_ttl -= 1

    label = "positive" if raw_score > 0 else ("negative" if raw_score < 0 else "neutral")
    score = round(max(-1.0, min(1.0, raw_score / 3.0)), 2)
    return {"label": label, "score": score, "matched_words": matched[:5]}


def fetch_sina_news(symbol: str, limit: int = NEWS_LIMIT) -> list[dict]:
    """按 6 位股票代码实时拉取新浪财经公开个股新闻（不写本地临时 CSV，含单次短暂重试）。"""
    market_symbol = market_symbol_for(symbol)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
    }
    last_exc = None
    for attempt in range(2):
        try:
            resp = requests.get(
                SINA_NEWS_URL,
                params={"symbol": market_symbol, "Page": 1},
                headers=headers,
                timeout=8,
            )
            resp.raise_for_status()
            break
        except requests.RequestException as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.6)
    else:
        raise last_exc
    resp.encoding = "gbk"

    soup = BeautifulSoup(resp.text, "html.parser")
    box = soup.select_one(".datelist")
    if box is None:
        return []

    items: list[dict] = []
    seen_titles: set[str] = set()
    for anchor in box.find_all("a"):
        title = re.sub(r"\s+", " ", anchor.get_text(strip=True))
        href = (anchor.get("href") or "").strip()
        if not title or not href.startswith(("http://", "https://")):
            continue
        title = title[:250]
        if title in seen_titles:
            continue
        seen_titles.add(title)

        pub_time = ""
        prev = anchor.previous_sibling
        if isinstance(prev, str):
            match = re.search(r"\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?", prev)
            if match:
                pub_time = re.sub(r"\s+", " ", match.group(0)).strip()

        source = "新浪研报" if "vReport_Show" in href else "新浪财经"
        scored = score_text(title)
        items.append({
            "symbol": symbol,
            "title": title,
            "pub_time": pub_time,
            "source": source,
            "url": href[:500],
            "sentiment_label": scored["label"],
            "sentiment_score": scored["score"],
            "matched_words": ",".join(scored["matched_words"])[:250],
        })
        if len(items) >= limit:
            break
    return items


def _read_cached_news(symbol: str) -> tuple[list[dict], datetime | None]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT title, pub_time, source, url,
                       sentiment_label, sentiment_score, matched_words, fetched_at
                FROM stock_news
                WHERE symbol = :symbol
                ORDER BY id ASC
            """),
            {"symbol": symbol},
        ).fetchall()
    if not rows:
        return [], None
    fetched_at = _parse_dt(rows[0].fetched_at)
    items = [
        {
            "title": r.title,
            "pub_time": r.pub_time,
            "source": r.source,
            "url": r.url,
            "label": r.sentiment_label,
            "score": float(r.sentiment_score),
            "matched_words": [w for w in (r.matched_words or "").split(",") if w],
        }
        for r in rows
    ]
    return items, fetched_at


def _save_news(symbol: str, items: list[dict], fetched_at: datetime) -> None:
    stamp = fetched_at.strftime("%Y-%m-%d %H:%M:%S")
    records = [{**item, "fetched_at": stamp} for item in items]
    with engine.begin() as conn:
        archive_news(conn, records)
        conn.execute(text("DELETE FROM stock_news WHERE symbol = :symbol"), {"symbol": symbol})
        if records:
            conn.execute(text(INSERT_NEWS_SQL), records)


def _extract_keywords(titles: list[str], extra_ignore: set[str] | None = None, top_n: int = 8) -> list[dict]:
    """从新闻标题提取高频热词（剔除停用词、单字与股票名噪音）。"""
    res = _load_resources()
    ignored = res["stopwords"] | res["entity_stopwords"] | (extra_ignore or set())
    counter: Counter[str] = Counter()
    for title in titles:
        for word in jieba.lcut(title):
            w = word.strip()
            if len(w) < 2 or w in ignored or w.isdigit() or not any(c.isalnum() for c in w):
                continue
            counter[w] += 1
    return [{"word": w, "count": c} for w, c in counter.most_common(top_n)]


def _build_sentiment_payload(
    symbol: str,
    stock_name: str,
    news: list[dict],
    cached: bool,
    fetched_at: datetime | None,
    notice: str = "",
) -> dict:
    counts = {label: 0 for label in LABELS}
    for item in news:
        if item["label"] in counts:
            counts[item["label"]] += 1

    avg_polarity = (sum(item["score"] for item in news) / len(news)) if news else 0.0
    index_score = round(50.0 + 50.0 * avg_polarity, 1)
    summary = "偏多" if index_score >= 55.0 else ("偏空" if index_score <= 45.0 else "中性")

    ignore_names = {stock_name, stock_name.replace(" ", ""), symbol}
    keywords = _extract_keywords([item["title"] for item in news], extra_ignore=ignore_names)
    return {
        "symbol": symbol,
        "score": index_score,
        "summary": summary,
        "total": len(news),
        "counts": counts,
        "keywords": keywords,
        "news": news,
        "cached": cached,
        "fetched_at": _format_dt(fetched_at),
        "notice": notice,
    }


def get_stock_sentiment(symbol: str, stock_name: str = "", force_refresh: bool = False) -> dict:
    """获取个股实时财经新闻情感分析（默认 6 小时 MySQL 缓存，断网自动回退旧缓存）。"""
    with _NEWS_LOCKS.setdefault(symbol, threading.Lock()):
        cached_news, fetched_at = _read_cached_news(symbol)
        fresh = (
            bool(cached_news)
            and fetched_at is not None
            and (datetime.now(SHANGHAI).replace(tzinfo=None) - fetched_at) < timedelta(hours=NEWS_CACHE_HOURS)
        )
        if fresh and not force_refresh:
            return _build_sentiment_payload(symbol, stock_name, cached_news, True, fetched_at)

        try:
            raw_items = fetch_sina_news(symbol)
            now = datetime.now(SHANGHAI).replace(tzinfo=None)
            if raw_items:
                _save_news(symbol, raw_items, now)
            elif cached_news:
                return _build_sentiment_payload(
                    symbol, stock_name, cached_news, True, fetched_at,
                    notice="实时新闻源暂未返回新内容，已保留本地缓存资讯",
                )
            formatted = [
                {
                    "title": item["title"],
                    "pub_time": item["pub_time"],
                    "source": item["source"],
                    "url": item["url"],
                    "label": item["sentiment_label"],
                    "score": float(item["sentiment_score"]),
                    "matched_words": [w for w in item["matched_words"].split(",") if w],
                }
                for item in raw_items
            ]
            notice = "" if formatted else "公开资讯源暂未返回该股近期新闻"
            return _build_sentiment_payload(symbol, stock_name, formatted, False, now, notice)
        except Exception:
            if cached_news:
                return _build_sentiment_payload(
                    symbol, stock_name, cached_news, True, fetched_at,
                    notice="实时新闻源暂不可用，已展示本地缓存资讯",
                )
            return _build_sentiment_payload(
                symbol, stock_name, [], False, None,
                notice="实时新闻源暂不可用，请稍后点击刷新重试",
            )


def main() -> int:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "600519"
    data = get_stock_sentiment(symbol, force_refresh=True)
    print(f"[{symbol}] 情绪指数 {data['score']}（{data['summary']}），共 {data['total']} 条：{data['counts']}")
    if data["notice"]:
        print("提示：", data["notice"])
    print("热词：", [k["word"] for k in data["keywords"]])
    for item in data["news"][:5]:
        print(f"  [{LABEL_CN[item['label']]}] {item['pub_time']} {item['title']} {item['matched_words']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
