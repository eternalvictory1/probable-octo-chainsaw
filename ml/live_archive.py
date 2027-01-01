"""Web 增量留档。表不依赖临时股票的外键，行情轮换或新闻刷新不会删除证据。"""

from datetime import timedelta
from hashlib import sha256
import json

from sqlalchemy import text

from ml.news_archive import normalize
from ml.review import topics


def init_archive(conn):
    conn.execute(
        text("""
        CREATE TABLE IF NOT EXISTS stock_news_archive (
            symbol VARCHAR(6) NOT NULL, fingerprint CHAR(64) NOT NULL,
            title VARCHAR(255) NOT NULL, pub_time VARCHAR(32) NOT NULL,
            first_seen_at DATETIME NOT NULL, source VARCHAR(40) NOT NULL, url VARCHAR(500) NOT NULL,
            sentiment_label VARCHAR(10) NOT NULL, sentiment_score DECIMAL(5,2) NOT NULL,
            event_topics TEXT NOT NULL, PRIMARY KEY (symbol, fingerprint)
        )
    """)
    )
    conn.execute(
        text("""
        CREATE TABLE IF NOT EXISTS stock_predictions (
            symbol VARCHAR(6) NOT NULL, trade_date DATE NOT NULL, name VARCHAR(20) NOT NULL,
            generated_at DATETIME NOT NULL, model_version CHAR(64) NOT NULL, model_name VARCHAR(64) NOT NULL,
            base_close DECIMAL(12,2) NOT NULL, up_probability DOUBLE NOT NULL, `signal` VARCHAR(12) NOT NULL,
            baseline_up INTEGER, snapshot MEDIUMTEXT NOT NULL, target_date DATE, actual_return DOUBLE,
            is_correct INTEGER, verified_at DATETIME, PRIMARY KEY (symbol, trade_date)
        )
    """)
    )
    # 旧缓存仅沿用实际记录的采集时间，不将发布时间当作系统首次见到它的时间。
    rows = conn.execute(text("SELECT * FROM stock_news ORDER BY fetched_at, id")).mappings().all()
    archive_news(conn, rows)


def _insert_once(conn, table, rows, key):
    if not rows:
        return
    fields = list(rows[0])
    columns = ",".join(f"`{key_name}`" for key_name in fields)
    sql = f"INSERT INTO {table} ({columns}) VALUES ({','.join(':' + k for k in fields)})"
    if conn.dialect.name == "mysql":
        sql += f" ON DUPLICATE KEY UPDATE {key}={key}"
    else:
        sql += " ON CONFLICT DO NOTHING"
    conn.execute(text(sql), rows)


def archive_news(conn, records):
    rows = []
    for item in records:
        stamp = item["fetched_at"]
        if not stamp:
            continue
        row = {
            k: item[k]
            for k in ("symbol", "title", "pub_time", "source", "url", "sentiment_label", "sentiment_score")
        }
        identity = [row["source"], row["pub_time"], normalize(row["title"])]
        row.update(
            first_seen_at=stamp,
            fingerprint=sha256(json.dumps(identity).encode()).hexdigest(),
            event_topics=json.dumps(topics(row["title"]), ensure_ascii=False),
        )
        rows.append(row)
    _insert_once(conn, "stock_news_archive", rows, "fingerprint")


def archived_news(conn, symbol, start, end):
    # 发布窗口另由 news_evidence 严格校验，收集时间也必须早于截止点。
    rows = conn.execute(
        text("""
        SELECT title, url, pub_time AS published_at, sentiment_score AS score, first_seen_at, event_topics
        FROM stock_news_archive WHERE symbol=:symbol AND first_seen_at < :cutoff
          AND pub_time >= :start ORDER BY first_seen_at, fingerprint
    """),
        dict(symbol=symbol, cutoff=end.replace(tzinfo=None).isoformat(" "), start=start.date().isoformat()),
    ).mappings()
    return [dict(r, topics=json.loads(r["event_topics"])) for r in rows]


def save_prediction(conn, row):
    _insert_once(conn, "stock_predictions", [row], "symbol")


def verify_predictions(conn, symbol, quotes, now):
    """只核对与预测基准日相邻的下一根已收盘日线，拒绝基准日已滚出或价格被修订的记录。"""
    prices = {str(q["trade_date"])[:10]: float(q["close"]) for q in quotes}
    days = sorted(
        d for d in prices if d < now.date().isoformat() or (d == now.date().isoformat() and now.hour >= 15)
    )
    following = dict(zip(days, days[1:]))
    rows = (
        conn.execute(
            text("""
        SELECT trade_date, base_close, up_probability, generated_at FROM stock_predictions
        WHERE symbol=:symbol AND verified_at IS NULL
    """),
            {"symbol": symbol},
        )
        .mappings()
        .all()
    )
    for row in rows:
        day = str(row["trade_date"])
        target = following.get(day)
        if (
            not target
            or float(row["base_close"]) != prices[day]
            or prices[day] <= 0
            or prices[target] <= 0
            or str(row["generated_at"])[:10] != day
        ):
            continue
        conn.execute(
            text("""
            UPDATE stock_predictions SET target_date=:target, actual_return=:change,
                is_correct=:hit, verified_at=:stamp
            WHERE symbol=:symbol AND trade_date=:day AND verified_at IS NULL
        """),
            dict(
                symbol=symbol,
                day=day,
                target=target,
                change=(prices[target] / prices[day] - 1) * 100,
                hit=int((row["up_probability"] > 50) == (prices[target] > prices[day])),
                stamp=now.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )


def live_metrics(conn, version, cutoff, symbol=None, since=None, *, latest=False):
    """线上命中率按同版本聚合。必须已经看到结果，验证时钟和目标日期都不能越界。"""
    clause = " AND symbol=:symbol" if symbol else ""
    if since:
        clause += " AND trade_date>=:since"
    row = (
        conn.execute(
            text(
                """
        SELECT COUNT(*) AS n, MAX(target_date) AS last_day, AVG(is_correct) AS accuracy,
            AVG(CASE WHEN baseline_up IS NOT NULL THEN
                CASE WHEN (actual_return>0 AND baseline_up=1) OR (actual_return<=0 AND baseline_up=0)
                THEN 1 ELSE 0 END END) AS baseline,
            SUM(CASE WHEN `signal` IN ('偏强','偏弱') THEN 1 ELSE 0 END) AS signals,
            AVG(CASE WHEN `signal` IN ('偏强','偏弱') THEN is_correct END) AS win
        FROM stock_predictions WHERE model_version=:version AND verified_at<:cutoff
            AND target_date<:day AND trade_date<target_date AND generated_at<verified_at
            AND verified_at>=target_date
            AND is_correct IS NOT NULL AND actual_return IS NOT NULL
    """
                + clause
            ),
            dict(
                version=version,
                cutoff=cutoff.replace(tzinfo=None).isoformat(" "),
                day=(cutoff.date() + timedelta(days=int(latest and cutoff.hour >= 15))).isoformat(),
                symbol=symbol,
                since=since,
            ),
        )
        .mappings()
        .one()
    )
    if not row["n"]:
        return None
    return dict(
        scope=("本股" if symbol else "全股票池") + " · 同版本线上已核验预测",
        online=True,
        through=str(row["last_day"]),
        samples=row["n"],
        accuracy=float(row["accuracy"]),
        baseline_accuracy=float(row["baseline"]) if row["baseline"] is not None else None,
        signal_samples=int(row["signals"]),
        coverage=float(row["signals"]) / row["n"],
        signal_accuracy=float(row["win"]) if row["win"] is not None else None,
    )
