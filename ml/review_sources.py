"""两套只读证据源。回放只允许开发期，当前行情只用已有模型和新闻缓存。"""
from datetime import date, datetime, time, timedelta
from functools import lru_cache
import json
import logging
import os
import pickle

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import text

import database
from ml.collect_history import ROOT, digest, pool
from ml.features import FEATURES, compute_latest_features
from ml.news_archive import SHANGHAI, STOP
from ml.news_features import calendar_closes
from ml.review import news_evidence, review
from ml.trend_model import MODEL_PATH, STRONG, WEAK, _factors

BATCH = ROOT / "2026-12-30"
# 第五阶段未把产物哈希写回协议，固定回放批次时额外锁定标题分数与预测。
FROZEN = {
    "news.csv": "f85f63a67066eb901172d323ad1f693642d2c266a9e0ca1fd0f9a9cdb6e10d60",
    "RF_T1.csv": "c2b88f3176d4e672e76712374335acbfdaedbcd870338f04f3c5383b49fd8aab",
}


def technical(model, probability, x):
    if not 0 <= probability <= 1:
        raise ValueError("技术模型输出越界")
    signal = "偏强" if probability >= STRONG else "偏弱" if probability <= WEAK else "震荡中性"
    return dict(available=True, model=model, signal=signal, up_probability=round(probability * 100, 1),
                factors=_factors(x))


def market_snapshot(close, change_pct, x):
    """明确列出可供问答使用的当日字段，禁止传递整行特征或真实标签。"""
    values = {"close": float(close), "change_pct": float(change_pct)}
    if x is not None:
        for k in (*FEATURES, "hs300_5d", "excess_5d", "vs_peer_5d"):
            if k in x:
                values[k] = float(x[k])
    if not all(np.isfinite(v) for v in values.values()) or values["close"] <= 0:
        raise ValueError("无有效收盘价或指标")
    return values


def prior_metrics(forecasts, day):
    # 仅统计此前已兑现的 T+1 滚动预测，不按其他周期未来是否有价格做筛选。
    valid = forecasts.loc[(forecasts.label_date < day) & forecasts.target.notna()]
    if valid.empty:
        return None
    hit = np.where(valid.technical > .5, 1, -1) == valid.target
    mask = (valid.technical >= STRONG) | (valid.technical <= WEAK)
    return dict(scope="股票池此前已兑现的 T+1 滚动预测", through=valid.label_date.max(),
                samples=len(valid), accuracy=float(hit.mean()),
                baseline_accuracy=float((valid.majority == valid.target).mean()),
                signal_samples=int(mask.sum()), coverage=float(mask.mean()),
                signal_accuracy=float(hit[mask].mean()) if mask.any() else None)


def read_csv(path, **kwargs):
    with path.open(encoding="utf-8-sig") as src:
        return pd.read_csv(src, dtype={"symbol": str, "code": str}, **kwargs)


@lru_cache(maxsize=1)
def archive():
    """核对两个阶段的技术预测和新闻归档。只读指定文件，禁止任意目录或测试期输入。"""
    source, previous = BATCH / "fusion", BATCH / "horizons"
    with (source / "protocol.json").open(encoding="utf8") as src:
        protocol = json.load(src)
    with (previous / "protocol.json").open(encoding="utf8") as src:
        old = json.load(src)
    index = BATCH / "ablation" / "hs300.csv"
    last = STOP.date().isoformat()
    if (any(digest(source / k) != v for k, v in FROZEN.items())
            or protocol["stage4"] != digest(previous / "protocol.json")
            or protocol["last_day"] != last or old["last_day"] != last
            or protocol["confidence"] != STRONG or old["confidence"] != STRONG
            or digest(previous / "features.csv") != old["hashes"]["features.csv"]
            or digest(index) != old["index_sha256"]):
        raise ValueError("开发期快照校验失败")
    days = read_csv(index).trade_date.tolist()
    features = read_csv(previous / "features.csv").set_index(["trade_date", "symbol"])
    keys = ["trade_date", "symbol", "label_date", "fold", "majority", "target"]
    rf = read_csv(source / "RF_T1.csv", usecols=keys + ["technical"], converters={"technical": float})
    original = read_csv(previous / "RF_direction_T1.csv", usecols=keys + ["p_up"])
    if (not rf[keys].equals(original[keys]) or not np.allclose(rf.technical, original.p_up, rtol=0, atol=1e-12)
            or not rf.technical.between(0, 1).all() or rf.duplicated(keys[:2]).any()
            or days[-1] != last or not (rf.label_date > rf.trade_date).all()
            or rf.label_date.max() > last or set(rf.fold) != {1, 2, 3, 4}):
        raise ValueError("开发期技术预测不一致或日期越界")
    windows = read_csv(source / "windows.csv")
    windows = windows[windows.model == "RF"]
    if sorted(windows.fold) != [1, 2, 3, 4]:
        raise ValueError("滚动窗口缺失")
    for w in windows.itertuples():
        part = rf[rf.fold == w.fold]
        if not (w.train_last_label < w.first == part.trade_date.min()
                and len(part) == w.forecasts and part.label_date.max() == w.last_label):
            raise ValueError("滚动训练或验证边界异常")
    news = read_csv(source / "news.csv")
    closes = calendar_closes(days)
    pos = closes.searchsorted(pd.to_datetime(news.published_at, utc=True), side="right")
    if ((pos >= len(days)).any() or not np.array_equal(closes.strftime("%Y-%m-%d")[pos], news.trade_date)
            or not news.score.between(-1, 1).all()):
        raise ValueError("新闻发布时间或标题不一致")
    return rf, features, news, days


def replay(symbol, day):
    key = day.isoformat()
    if day > STOP.date():
        raise LookupError("历史回放仅开放开发期，禁止访问已评估的独立测试期")
    forecasts, features, news, days = archive()
    row = forecasts[(forecasts.trade_date == key) & (forecasts.symbol == symbol)]
    if row.empty:
        raise LookupError("该股当天没有冻结的滚动预测，请从可用日期中选择")
    name = pool().set_index("symbol").at[symbol, "name"]
    x = features.loc[(key, symbol)]
    trend = technical("随机森林 · 23 项特征 · T+1", float(row.technical.iloc[0]), x)
    start = datetime.combine(date.fromisoformat(days[days.index(key) - 5]), time(15), SHANGHAI)
    items = news[(news.symbol == symbol) & (news.trade_date <= key)].to_dict("records")
    sentiment = news_evidence(items, start, datetime.combine(day, time(15), SHANGHAI))
    history = prior_metrics(forecasts, key)
    result = review(symbol, name, day, trend, sentiment, history, "开发期回放 · 东方财富",
                    ["开发期数据已用于模型比较，仅供复盘。归档无法核实首发延迟或标题修订。"])
    if "close" in x and "change_pct" in x:
        result["market"] = market_snapshot(x.close, x.change_pct, x)
    return result


def existing_model(quotes, day, *, cutoff=None, features=None):
    """不用会自动训练的在线加载函数，且拒绝在选模评估结束前套用模型。"""
    x = compute_latest_features(pd.DataFrame(quotes)) if features is None else features
    if not x or x["as_of_date"] != day.isoformat():
        return dict(available=False, message="日线不足 21 条或最新日线无效。"), None
    try:
        with MODEL_PATH.open("rb") as src:
            if cutoff is not None:
                if os.fstat(src.fileno()).st_mtime >= cutoff.timestamp():
                    return dict(available=False, message="现有模型在收盘时或之后更新，无法核验当时的预测。"), None
            bundle = joblib.load(src)
        end = date.fromisoformat(str(bundle.get("label_through") or bundle["date_range"]["test"][-1]))
        if end >= day:
            return dict(available=False, message="模型选用的评估期未早于该复盘日，不能引用其预测或胜率。"), None
        if bundle["features"] != FEATURES:
            return dict(available=False, message="已有模型特征版本不匹配。"), None
        p = float(bundle["model"].predict_proba(pd.DataFrame([x], columns=FEATURES))[0, 1])
        trend = technical(bundle["model_name"] + " · 11 项特征 · T+1", p, x)
        metrics = {k: bundle[k] for k in ("accuracy", "baseline_accuracy", "signal_samples", "signal_accuracy")}
        n = bundle["test_samples"]
        metrics.update(samples=n, coverage=metrics["signal_samples"] / n, through=str(end),
                       scope="Web 模型选模评估区间，非独立验证")
        return trend, metrics
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError, ImportError,
            IndexError, pickle.UnpicklingError, ZeroDivisionError):
        logging.warning("无法读取已有技术模型", exc_info=True)
        return dict(available=False, message="本地模型缺失或不兼容，复盘不会自动训练。"), None


def current(symbol):
    now = datetime.now(SHANGHAI)
    last = now.date() if now.hour >= 15 else now.date() - timedelta(days=1)
    with database.engine.connect() as conn:
        name = conn.scalar(text("SELECT name FROM stocks WHERE symbol=:symbol"), {"symbol": symbol})
        if not name:
            raise LookupError("本地 Web 库未收录该股票")
        quotes = conn.execute(text("""
            SELECT trade_date, close, volume, change_pct FROM daily_quotes
            WHERE symbol=:symbol AND trade_date<=:last ORDER BY trade_date DESC LIMIT 30
        """), {"symbol": symbol, "last": last.isoformat()}).mappings().all()
        items = conn.execute(text("""
            SELECT title, url, pub_time AS published_at, sentiment_score AS score, fetched_at
            FROM stock_news WHERE symbol=:symbol ORDER BY id DESC
        """), {"symbol": symbol}).mappings().all()
    if not quotes:
        raise LookupError("没有已收盘的日线")
    day = date.fromisoformat(str(quotes[0]["trade_date"]))
    start = datetime.combine(date.fromisoformat(str(quotes[min(5, len(quotes)-1)]["trade_date"])),
                             time(15) if len(quotes) > 5 else time(0), SHANGHAI)
    cutoff = datetime.combine(day, time(15), SHANGHAI)
    x = compute_latest_features(pd.DataFrame(quotes[::-1]))
    trend, metrics = existing_model(quotes[::-1], day, cutoff=cutoff, features=x)
    if not trend["available"] and x and x["as_of_date"] == day.isoformat():
        # 缺少当时的预测不会影响从当日及此前收盘行情直接计算的指标。
        trend["factors"] = _factors(x)
    visible = [item for item in items if datetime.fromisoformat(
        str(item["fetched_at"])).replace(tzinfo=SHANGHAI) < cutoff]
    sentiment = news_evidence(visible, start, cutoff)
    warnings = ["只读本地缓存，最近 5 根日线对应的新闻可能不完整。"]
    if day < now.date():
        warnings.append(f"最近收盘记录距今天 {(now.date()-day).days} 个自然日，请核对行情日期。")
    if items:
        warnings.append(f"缓存更新于 {items[0]['fetched_at']}。仅收盘前已发布且已缓存的标题参与对照。")
    else:
        warnings.append("本地没有该股新闻缓存。现在刷新得到的新闻不能补入过去的收盘快照。")
    result = review(symbol, name, day, trend, sentiment, metrics, "本地快照 · 新浪财经", warnings)
    result["market"] = market_snapshot(quotes[0]["close"], quotes[0]["change_pct"],
                                       x if x and x["as_of_date"] == str(day) else None)
    result["after_close"] = news_evidence(items, cutoff, now)["items"]
    return result
