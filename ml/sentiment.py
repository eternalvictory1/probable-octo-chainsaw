"""实时财经新闻采集、金融情感词典分析与离线模型对比评估（第七天核心模块）。

支持两种用法：
1. 在线服务调用（供 main.py）：
   get_stock_sentiment(symbol, force_refresh=False)
   按股票代码实时拉取新浪财经公开个股资讯，经金融情感词典打分并缓存至 stock_news 表（默认 6 小时有效）。
2. 命令行离线对比评估（在项目根目录运行）：
   python ml/sentiment.py --report
   基于 data/text/comments_labeled.csv 对比「金融情感词典规则法」与「TF-IDF + 朴素贝叶斯 / 逻辑回归」，
   自动生成评估报告 docs/sentiment_report.md 并保存模型 data/text/sentiment_model.joblib。
"""
import argparse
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
import joblib
import pandas as pd
import requests
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database import INSERT_NEWS_SQL, engine
from import_quotes import market_symbol_for
from ml.segment_text import load_stopwords

TEXT_DIR = BASE_DIR / "data" / "text"
DOCS_DIR = BASE_DIR / "docs"
DICT_PATH = TEXT_DIR / "sentiment_dict.json"
LABELED_PATH = TEXT_DIR / "comments_labeled.csv"
MODEL_PATH = TEXT_DIR / "sentiment_model.joblib"

SINA_NEWS_URL = "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllNewsStock.php"
NEWS_CACHE_HOURS = int(os.environ.get("NEWS_CACHE_HOURS", "6"))
NEWS_LIMIT = 15
LABELS = ("positive", "neutral", "negative")
LABEL_CN = {"positive": "利好", "neutral": "中性", "negative": "利空"}

_RESOURCES: dict | None = None
_NEWS_LOCKS: dict[str, threading.Lock] = {}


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
    for word in (*data["positive"], *data["negative"], *data["negations"]):
        jieba.add_word(word, freq=200)
    stopwords = load_stopwords()
    _RESOURCES = {
        "positive": set(data["positive"]),
        "negative": set(data["negative"]),
        "negations": set(data["negations"]),
        "entity_stopwords": set(data["entity_stopwords"]),
        "stopwords": stopwords,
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


def tokenize_for_sentiment(text_str: str, drop_entities: bool = False) -> list[str]:
    """面向情感分析的分词：保留否定词，过滤标点、空白、纯数字与无意义停用词。"""
    res = _load_resources()
    # 否定词不放进停用词，避免吞掉“不算高 / 未反转”等极性反转词
    ignored = res["stopwords"] - res["negations"]
    if drop_entities:
        ignored = ignored | res["entity_stopwords"]
    return [
        w for w in jieba.lcut(str(text_str))
        if w.strip() and any(c.isalnum() for c in w) and not w.isdigit() and w not in ignored
    ]


def score_text(text_str: str) -> dict:
    """用金融情感词典 + 否定词翻转规则给单条文本打分。

    返回：{"label": "positive|neutral|negative", "score": [-1.0, 1.0], "matched_words": [...]}
    """
    res = _load_resources()
    pos_set, neg_set, negations = res["positive"], res["negative"], res["negations"]
    tokens = tokenize_for_sentiment(text_str)

    raw_score = 0
    matched: list[str] = []
    for i, word in enumerate(tokens):
        polarity = 1 if word in pos_set else (-1 if word in neg_set else 0)
        if not polarity:
            continue
        # 检查紧邻前 1~2 个词是否存在否定词，若有则翻转极性
        window = tokens[max(0, i - 2):i]
        flipped = any(tok in negations for tok in window)
        effective = -polarity if flipped else polarity
        raw_score += effective
        prefix = "不" if flipped else ""
        tag = f"{'+' if effective > 0 else '-'}{prefix}{word}"
        if tag not in matched:
            matched.append(tag)

    if raw_score > 0:
        label = "positive"
    elif raw_score < 0:
        label = "negative"
    else:
        label = "neutral"

    # 压缩到 [-1.0, 1.0]：命中 3 个及以上净极性词记为满分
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
        lbl = item["label"]
        if lbl in counts:
            counts[lbl] += 1

    if news:
        avg_polarity = sum(item["score"] for item in news) / len(news)
        index_score = round(50.0 + 50.0 * avg_polarity, 1)
    else:
        index_score = 50.0

    if index_score >= 55.0:
        summary = "偏多"
    elif index_score <= 45.0:
        summary = "偏空"
    else:
        summary = "中性"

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
            and (datetime.now() - fetched_at) < timedelta(hours=NEWS_CACHE_HOURS)
        )
        if fresh and not force_refresh:
            return _build_sentiment_payload(symbol, stock_name, cached_news, True, fetched_at)

        try:
            raw_items = fetch_sina_news(symbol)
            now = datetime.now()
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


def evaluate_offline() -> dict:
    """离线对比「金融情感词典规则法」与「TF-IDF + 朴素贝叶斯 / 逻辑回归」，并生成报告与模型。"""
    df = pd.read_csv(LABELED_PATH, dtype={"symbol": str})
    df["tokens_clean"] = df["content"].map(lambda s: " ".join(tokenize_for_sentiment(s, drop_entities=True)))

    train_df, test_df = train_test_split(
        df, test_size=0.25, random_state=42, stratify=df["sentiment"]
    )
    y_train, y_test = train_df["sentiment"], test_df["sentiment"]

    # 方法 1：金融情感词典规则法（不看训练集，直接在测试集和全量集盲测）
    rule_test_pred = [score_text(t)["label"] for t in test_df["content"]]
    rule_all_pred = [score_text(t)["label"] for t in df["content"]]

    # 方法 2：TF-IDF + 朴素贝叶斯（剔除股票名称干扰词）
    nb_pipe = Pipeline([
        ("tfidf", TfidfVectorizer(token_pattern=r"\S+", min_df=2)),
        ("clf", MultinomialNB(alpha=0.5)),
    ])
    nb_pipe.fit(train_df["tokens_clean"], y_train)
    nb_pred = nb_pipe.predict(test_df["tokens_clean"])

    # 方法 3：TF-IDF + 逻辑回归（对照模型）
    lr_pipe = Pipeline([
        ("tfidf", TfidfVectorizer(token_pattern=r"\S+", min_df=2)),
        ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
    ])
    lr_pipe.fit(train_df["tokens_clean"], y_train)
    lr_pred = lr_pipe.predict(test_df["tokens_clean"])

    results = [
        ("金融情感词典（规则法）", accuracy_score(y_test, rule_test_pred), f1_score(y_test, rule_test_pred, average="macro")),
        ("TF-IDF + 朴素贝叶斯（MultinomialNB）", accuracy_score(y_test, nb_pred), f1_score(y_test, nb_pred, average="macro")),
        ("TF-IDF + 逻辑回归（LogisticRegression）", accuracy_score(y_test, lr_pred), f1_score(y_test, lr_pred, average="macro")),
    ]

    # 在全量 120 条标注集上重训朴素贝叶斯模型保存，供离线复用
    nb_pipe.fit(df["tokens_clean"], df["sentiment"])
    joblib.dump(nb_pipe, MODEL_PATH)

    dist = df["sentiment"].value_counts().to_dict()
    rule_all_acc = accuracy_score(df["sentiment"], rule_all_pred)
    rule_report = classification_report(y_test, rule_test_pred, labels=list(LABELS), zero_division=0)
    nb_report = classification_report(y_test, nb_pred, labels=list(LABELS), zero_division=0)

    lines = [
        "# 文本情感分析评估报告",
        "",
        f"- 离线基准数据集：`data/text/comments_labeled.csv`（共 {len(df)} 条，分层划分训练 {len(train_df)} 条 / 测试 {len(test_df)} 条）",
        f"- 标签分布：正面（`positive`）{dist.get('positive', 0)} 条、中性（`neutral`）{dist.get('neutral', 0)} 条、负面（`negative`）{dist.get('negative', 0)} 条",
        "- 特征优化：按第六天讲义提示，情感建模阶段剔除股票名称等实体干扰词，并在规则法中保留否定词以支持极性翻转",
        "",
        "## 1. 测试集方法对比（规则法 vs 机器学习模型）",
        "",
        "| 方法 | 测试集准确率（Accuracy） | 宏平均 F1（Macro-F1） | 特点与适用场景 |",
        "| :--- | :---: | :---: | :--- |",
        f"| {results[0][0]} | {results[0][1]:.1%} | {results[0][2]:.3f} | 零冷启动、全市场通用、可高亮命中关键词（全量 120 条准确率 {rule_all_acc:.1%}） |",
        f"| {results[1][0]} | {results[1][1]:.1%} | {results[1][2]:.3f} | 经典文本基线，训练极快，受限于 120 条小样本词表覆盖率 |",
        f"| {results[2][0]} | {results[2][1]:.1%} | {results[2][2]:.3f} | 线性权重可解释，配合 `class_weight='balanced'` 改善小类召回 |",
        "",
        "## 2. 详细分类指标（测试集）",
        "",
        "### 金融情感词典（规则法）",
        "```text",
        rule_report.strip(),
        "```",
        "",
        "### TF-IDF + 朴素贝叶斯（MultinomialNB）",
        "```text",
        nb_report.strip(),
        "```",
        "",
        "## 3. 在线系统选型结论",
        "",
        "1. 离线基准仅含 120 条模拟股评（6 只股票），若将小样本训练出的词表模型直接用于全市场 5,585 只 A 股的实时财经新闻，存在较高未登录词（OOV）风险；",
        "2. 因此在线接口 `GET /api/stocks/{symbol}/sentiment` 采用**实时拉取新浪财经公开个股资讯 + 金融情感词典与否定词翻转引擎 + 6 小时 MySQL 缓存**方案，兼顾全市场覆盖率、实时性与可解释性（每条新闻均可展示命中的利好/利空关键词）；",
        f"3. 朴素贝叶斯模型已保存至 `data/text/{MODEL_PATH.name}`，后续积累足够标注新闻后可无缝切换或融合预测。",
        "",
    ]
    DOCS_DIR.mkdir(exist_ok=True)
    report_path = DOCS_DIR / "sentiment_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    print(f"离线对比完成（测试集 {len(test_df)} 条）：")
    for name, acc, f1 in results:
        print(f"  {name:38s} | Accuracy={acc:.1%} | Macro-F1={f1:.3f}")
    print(f"规则法全量 120 条准确率：{rule_all_acc:.1%}")
    print(f"已保存报告 {report_path.relative_to(BASE_DIR)} 与模型 {MODEL_PATH.relative_to(BASE_DIR)}")
    return {"results": results, "rule_all_acc": rule_all_acc}


def main() -> int:
    parser = argparse.ArgumentParser(description="实时新闻情感分析与离线模型对比评估")
    parser.add_argument("--report", action="store_true", help="运行离线规则法与朴素贝叶斯对比并生成报告")
    parser.add_argument("--symbol", help="调试查看单只 6 位股票的实时新浪新闻情感分析")
    args = parser.parse_args()

    if args.report or not args.symbol:
        evaluate_offline()
    if args.symbol:
        data = get_stock_sentiment(args.symbol, force_refresh=True)
        print(f"\n[{args.symbol}] 情绪指数 {data['score']}（{data['summary']}），共 {data['total']} 条：{data['counts']}")
        if data["notice"]:
            print("提示：", data["notice"])
        print("热词：", [k["word"] for k in data["keywords"]])
        for item in data["news"][:5]:
            print(f"  [{LABEL_CN[item['label']]}] {item['pub_time']} {item['title']} {item['matched_words']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
