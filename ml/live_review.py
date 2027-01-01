"""Web 真实收盘留档与最新分析。历史只读第一次生成的快照，不根据现在的数据重建。"""

from datetime import date, datetime, time, timedelta
import json
import logging

import pandas as pd
from sqlalchemy import text

import database
from etl.quote_cleaner import normalize_keys, valid_prices
from ml.features import FEATURES, compute_latest_features
from ml.live_archive import archived_news, live_metrics, save_prediction, verify_predictions
from ml.model_versions import eligible_model, now_cn, register_existing, versions
from ml.news_archive import SHANGHAI
from ml.review import news_evidence, review
from ml.review_sources import market_snapshot, technical
from ml.trend_model import MODEL_PATH, _factors


def model_catalog():
    current = register_existing(MODEL_PATH)
    return [dict(m, active=bool(current and m["version"] == current["version"])) for m in versions(MODEL_PATH)]


def recorded(conn, symbol, day):
    # 不读取实际结果或验证时间，即使后续修订行情、切换模型、删除缓存也不会改变该次复盘。
    raw = conn.scalar(
        text("""
        SELECT snapshot FROM stock_predictions WHERE symbol=:symbol AND trade_date=:day AND generated_at<=:at
    """),
        dict(symbol=symbol, day=day.isoformat(), at=now_cn().strftime("%Y-%m-%d %H:%M:%S")),
    )
    if not raw:
        raise LookupError("该股票当天没有线上留档，不使用现有模型回填。")
    return json.loads(raw)


def _freeze(conn, symbol, name, quotes, now, model_path):
    day = now.date()
    key = day.isoformat()
    if not quotes or quotes[-1]["trade_date"] != key or now.hour < 15:
        return
    if conn.scalar(
        text("SELECT 1 FROM stock_predictions WHERE symbol=:s AND trade_date=:d"), dict(s=symbol, d=key)
    ):
        return
    # 与最新分析使用相同长度的输入，避免浮点滚动累计差异被误判为事后修订。
    x = compute_latest_features(pd.DataFrame(quotes[-30:]))
    if not x or x["as_of_date"] != key:
        return
    chosen = eligible_model(model_path, now)
    if chosen is None:
        logging.info("%s 暂无符合截止日的模型，跳过 %s 预测", symbol, key)
        return
    meta, model = chosen
    p = float(model.predict_proba(pd.DataFrame([x], columns=FEATURES))[0, 1])
    trend = technical(meta["model_name"] + " · T+1", p, x)
    close = datetime.combine(day, time(15), SHANGHAI)
    start = datetime.combine(date.fromisoformat(quotes[-6]["trade_date"]), time(15), SHANGHAI)
    news = news_evidence(archived_news(conn, symbol, start, close), start, close)
    history = live_metrics(conn, meta["version"], close)
    generated = now_cn()
    if generated.date() != day or generated < now:
        return
    stamp = generated.strftime("%Y-%m-%d %H:%M:%S")
    trend.update(model_version=meta["version"], generated_at=stamp)
    data = review(
        symbol,
        name,
        day,
        trend,
        news,
        history,
        "线上留档 · 新浪财经",
        ["预测于北京时间 " + stamp + " 生成。新闻只含当日 15:00 前已发布且已采集的标题。"],
    )
    market = market_snapshot(quotes[-1]["close"], quotes[-1]["change_pct"], x)
    data.update(
        market=market,
        mode="history",
        model_version=meta["version"],
        stock_history=live_metrics(conn, meta["version"], close, symbol),
    )
    save_prediction(
        conn,
        dict(
            symbol=symbol,
            trade_date=key,
            name=name,
            generated_at=stamp,
            model_version=meta["version"],
            model_name=meta["model_name"],
            base_close=market["close"],
            up_probability=p * 100,
            signal=trend["signal"],
            baseline_up=meta["baseline_up"],
            snapshot=json.dumps(data, ensure_ascii=False, allow_nan=False),
        ),
    )


def on_sync(engine, symbol, name, raw, quotes, requested_at):
    """仅处理真实网络同步。不能把盘中价格、前值填充的收盘价或旧 CSV 当作成交证据。"""
    try:
        now = now_cn()
        if requested_at > now:
            return
        closed = requested_at.date() - timedelta(days=int(requested_at.hour < 15))
        bars = [q for q in quotes if q["trade_date"] <= closed.isoformat()]
        if not bars:
            return
        source = normalize_keys(raw.assign(symbol=symbol)).drop_duplicates("trade_date", keep="last")
        valid = valid_prices(source.set_index("trade_date").close)
        # 遇到缺失或不匹配就截断，不能跨缺口把更晚一根当作 T+1。
        for i in range(len(bars) - 1, -1, -1):
            q = bars[i]
            if valid.get(q["trade_date"]) != q["close"] or q["volume"] <= 0:
                bars = bars[i + 1 :]
                break
        with engine.begin() as conn:
            verify_predictions(conn, symbol, bars, now)
        if len(bars) >= 21:
            with engine.begin() as conn:
                _freeze(conn, symbol, name, bars, now, MODEL_PATH)
    except Exception:
        logging.exception("已保留行情同步结果，%s 的线上预测或核验未完成", symbol)


def latest(symbol):
    """截至当前北京时间的已知行情和资讯。晚到的消息只用于最新分析。"""
    now = now_cn()
    last = now.date() - timedelta(days=int(now.hour < 15))
    start = now - timedelta(days=7)
    with database.engine.connect() as conn:
        name = conn.scalar(text("SELECT name FROM stocks WHERE symbol=:s"), {"s": symbol})
        if not name:
            raise LookupError("本地 Web 库未收录该股票")
        quotes = (
            conn.execute(
                text("""
            SELECT trade_date, close, volume, change_pct FROM daily_quotes
            WHERE symbol=:s AND trade_date<=:d ORDER BY trade_date DESC LIMIT 30
        """),
                dict(s=symbol, d=last.isoformat()),
            )
            .mappings()
            .all()
        )
        if not quotes:
            raise LookupError("没有已收盘的日线")
        day = date.fromisoformat(str(quotes[0]["trade_date"]))
        x = compute_latest_features(pd.DataFrame(quotes[::-1]))
        if x and x["as_of_date"] != day.isoformat():
            x = None
        market = market_snapshot(quotes[0]["close"], quotes[0]["change_pct"], x)
        news = news_evidence(archived_news(conn, symbol, start, now), start, now)
        notes = ["近 7 个自然日已采集的标题可含盘后信息，不能用于还原过去的预测。"]
        trend = dict(available=False, message="尚无本交易日的真实收盘预测。")
        if x:
            trend["factors"] = _factors(x)
        if day < now.date():
            trend["message"] = "最新日线早于今天，仅展示已知指标，不从旧行情生成新的次日预测。"
            notes.append("行情基准日与资讯截止时间不同，注意数据时效。")
        else:
            try:
                frozen = recorded(conn, symbol, day)
                if frozen["market"] == market:
                    trend = frozen["technical"]
                else:
                    notes.append("行情已经修订，原预测仅保留在历史复盘中。")
            except LookupError:
                notes.append("请在收盘后同步当天日线。缺少可用模型时不会生成记录。")
        model = register_existing(MODEL_PATH)
        version = trend.get("model_version") or (model and model["version"])
        history = live_metrics(conn, version, now, latest=True) if version else None
        personal = live_metrics(conn, version, now, symbol, latest=True) if version else None
    data = review(symbol, name, day, trend, news, history, "最新分析 · 新浪财经", notes)
    data.update(
        market=market, mode="latest", analysis_at=now.isoformat(), model_version=version, stock_history=personal
    )
    return data


def prediction_log(symbol):
    """仅在最新模式单独查询已核验结果和近期分段表现，历史 Agent 无权调用。"""
    now = now_cn()
    with database.engine.connect() as conn:
        rows = (
            conn.execute(
                text("""
            SELECT trade_date, generated_at, model_version, model_name, up_probability, `signal`,
                   target_date, actual_return, is_correct, verified_at
            FROM stock_predictions WHERE symbol=:s AND generated_at<=:stamp
            ORDER BY trade_date DESC LIMIT 30
        """),
                dict(s=symbol, stamp=now.strftime("%Y-%m-%d %H:%M:%S")),
            )
            .mappings()
            .all()
        )
        records = []
        for row in rows:
            item = dict(row)
            if (
                not row["verified_at"]
                or str(row["verified_at"]) > str(now)
                or str(row["target_date"]) > str(now.date())
            ):
                for field in ("target_date", "actual_return", "is_correct", "verified_at"):
                    item[field] = None
            records.append(item)
        by_version = []
        for meta in model_catalog():
            version = meta["version"]
            periods = {
                str(n): live_metrics(
                    conn, version, now, symbol, (now.date() - timedelta(days=n - 1)).isoformat(), latest=True
                )
                for n in (30, 60, 90)
            }
            by_version.append(
                dict(
                    **meta,
                    periods=periods,
                    overall=live_metrics(conn, version, now, latest=True),
                    stock=live_metrics(conn, version, now, symbol, latest=True),
                )
            )
    return dict(records=records, versions=by_version)
