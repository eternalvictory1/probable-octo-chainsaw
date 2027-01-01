"""复用金融词典为历史标题打分，按北京时间首次可见收盘日聚合。"""
from datetime import datetime
import json

import numpy as np
import pandas as pd

from ml.collect_history import POOL, digest
from ml.news_archive import API, START, STOP, SHANGHAI, aliases, microseconds, months, normalize, parse_row

ACTIVITY = ["news_log1", "news_log5"]
EMOTION = ["sentiment_1", "positive_share", "negative_share", "sentiment_5"]


def read_archive(folder):
    events, audit = [], []
    names, pool_hash = aliases(), digest(POOL)
    for start, end in months():
        path = folder / (start.strftime("%Y-%m") + ".json")
        with path.open(encoding="utf8") as src:
            part = json.load(src)
        if (part["source"] != API or part["column"] != 103 or part["start"] != start.isoformat()
                or part["end"] != end.isoformat() or part["pool"] != pool_hash
                or part["cursor"] > microseconds(start) or part["scanned"] <= 0):
            raise ValueError(f"{path.name} 采集不完整或配置不一致")
        for item in part["items"]:
            stamp = datetime.fromisoformat(item["published_at"])
            raw = dict(title=item["title"], code=item["code"], realSort=item["real_sort"],
                       showTime=stamp.strftime("%Y-%m-%d %H:%M:%S"))
            if not start <= stamp < end or item != parse_row(raw, names):
                raise ValueError("归档时间或关联股票校验失败")
            events.append(item)
        audit.append(dict(month=path.stem, scanned=part["scanned"], rejected=part["rejected"],
                          matched=len(part["items"]), pages=part["pages"], sha256=digest(path)))
    return events, audit


def calendar_closes(dates):
    times = pd.DatetimeIndex(pd.to_datetime(dates, errors="raise")).tz_localize(SHANGHAI)
    closes = times.normalize() + pd.Timedelta(hours=15)
    if (not len(closes) or not closes.is_monotonic_increasing or closes.has_duplicates
            or closes.hasnans or closes.max() > STOP):
        raise ValueError("交易日历无效或超过开发期")
    return closes


def align(events, dates, scorer):
    closes = calendar_closes(dates)
    rows, seen_ids, seen_titles = [], set(), set()
    for item in sorted(events, key=lambda x: (x["published_at"], x["code"])):
        stamp = datetime.fromisoformat(item["published_at"])
        if stamp.tzinfo != SHANGHAI or not START <= stamp < STOP:
            raise ValueError("缺少北京时间或新闻越过开发期")
        # 恰好 15:00:00 也顺延，收盘后与非交易日快讯使用下一个可见收盘点。
        pos = closes.searchsorted(stamp, side="right")
        if pos >= len(closes) or item["code"] in seen_ids:
            continue
        seen_ids.add(item["code"])
        day = closes[pos].strftime("%Y-%m-%d")
        result = scorer(item["title"])
        for symbol in item["symbols"]:
            key = (day, symbol, normalize(item["title"]))
            if key in seen_titles:
                continue
            seen_titles.add(key)
            rows.append(dict(symbol=symbol, trade_date=day, published_at=item["published_at"],
                             code=item["code"], url=item["url"], title=item["title"],
                             label=result["label"], score=result["score"]))
    if not rows:
        raise ValueError("未取得有效历史新闻")
    return pd.DataFrame(rows)


def aggregate(news, dates, symbols):
    """按完整市场日历计算尾随窗口，停牌不断开，缺新闻时条数与情绪贡献均为零。"""
    closes = calendar_closes(dates)
    days = closes.strftime("%Y-%m-%d")
    published = pd.to_datetime(news.published_at, utc=True)
    pos = closes.searchsorted(published, side="right")
    if ((pos >= len(days)).any() or not np.array_equal(days[pos], news.trade_date)
            or not news.symbol.isin(symbols).all() or not news.score.between(-1, 1).all()):
        raise ValueError("新闻日期、股票或分数异常")
    daily = news.assign(pos=news.score.gt(0), neg=news.score.lt(0)).groupby(["symbol", "trade_date"])
    counts = daily.agg(count=("code", "size"), total=("score", "sum"),
                       positive=("pos", "sum"), negative=("neg", "sum"))
    keys = pd.MultiIndex.from_product([symbols, days], names=["symbol", "trade_date"])
    frame = counts.reindex(keys, fill_value=0).reset_index()
    by_stock = frame.groupby("symbol")
    count5 = by_stock["count"].transform(lambda s: s.rolling(5, min_periods=1).sum())
    sum5 = by_stock.total.transform(lambda s: s.rolling(5, min_periods=1).sum())
    denom = frame["count"].clip(lower=1)
    frame["news_log1"] = np.log1p(frame["count"])
    frame["news_log5"] = np.log1p(count5)
    frame["sentiment_1"] = frame.total / denom
    frame["positive_share"] = frame.positive / denom
    frame["negative_share"] = frame.negative / denom
    frame["sentiment_5"] = sum5 / count5.clip(lower=1)
    return frame[["symbol", "trade_date", *ACTIVITY, *EMOTION]]
