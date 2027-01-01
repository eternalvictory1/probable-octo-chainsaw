"""校验原始快照并写入独立的 MySQL 历史库，禁止覆盖已有批次。"""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import database
from ml.collect_history import POOL, ROOT, digest, pool

DB_NAME = "stock_ml_history"
FIELDS = ["open", "high", "low", "close", "volume", "amount", "outstanding_share", "turnover"]


def history_engine(create=False):
    web = database.engine.url
    url = make_url(os.environ["ML_DB_URL"]) if os.getenv("ML_DB_URL") else web.set(database=DB_NAME)
    if url.get_backend_name() != "mysql" or url.database != DB_NAME or web.database == DB_NAME:
        raise ValueError("请使用独立的 MySQL 库 stock_ml_history，并检查 Web 库配置")
    if create:
        server = create_engine(url.set(database=""))
        with server.begin() as conn:
            conn.execute(text("CREATE DATABASE IF NOT EXISTS stock_ml_history DEFAULT CHARSET utf8mb4"))
        server.dispose()
    return create_engine(url, pool_pre_ping=True)


def clean(frame, start, end):
    df = frame[["date", *FIELDS]].copy()
    df["date"] = pd.to_datetime(df.date, errors="coerce").dt.strftime("%Y-%m-%d")
    df[FIELDS] = df[FIELDS].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    valid = (df.date.between(start, end) & (df.volume > 0) & (df.low > 0)
             & df.close.between(df.low, df.high) & df.open.between(df.low, df.high))
    df = df.loc[valid].drop_duplicates()
    if df.empty or df.date.duplicated().any():
        raise ValueError("行情为空或同一日期存在冲突记录")
    df = df.sort_values("date").rename(columns={"date": "trade_date"})
    df["change_pct"] = df.close.pct_change(fill_method=None) * 100
    return df


def snapshot(end):
    folder = ROOT / end
    with (folder / "manifest.json").open(encoding="utf8") as src:
        info = json.load(src)
    stocks = pool()
    if (info["end"] != end or info["pool"] != digest(POOL) or info["adjust"] != ""
            or set(info["files"]) != set(stocks.symbol)):
        raise ValueError("股票池、日期或行情快照不完整")
    frames, audit = [], []
    for symbol in stocks.symbol:
        path = folder / "raw" / f"{symbol}.csv"
        meta = info["files"][symbol]
        with path.open(encoding="utf-8-sig") as src:
            frame = pd.read_csv(src)
        if digest(path) != meta["sha256"] or len(frame) != meta["rows"]:
            raise ValueError(f"{symbol} 原始文件校验失败")
        df = clean(frame, info["start"], end)
        frames.append(df.assign(symbol=symbol, as_of=end))
        audit.append(dict(symbol=symbol, raw_rows=len(frame), clean_rows=len(df),
                          first=df.trade_date.min(), last=df.trade_date.max(), **meta))
    quotes = pd.concat(frames, ignore_index=True)
    audit = stocks.merge(pd.DataFrame(audit), on="symbol").drop(columns="rows")
    audit["missing_sessions"] = quotes.trade_date.nunique() - audit.clean_rows
    audit["as_of"] = end
    return audit, quotes


def store(end):
    audit, quotes = snapshot(end)
    engine = history_engine(create=True)
    with engine.begin() as conn:
        if conn.scalar(text("SELECT DATABASE()")) != DB_NAME:
            raise ValueError("拒绝向非历史库写入")
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS ml_stock_pool (
                as_of DATE NOT NULL, symbol CHAR(6) NOT NULL, name VARCHAR(64), industry VARCHAR(64),
                sha256 CHAR(64), collected_at VARCHAR(40), raw_rows INT, clean_rows INT,
                first DATE, last DATE, missing_sessions INT, PRIMARY KEY (as_of, symbol)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS ml_daily_quotes (
                as_of DATE NOT NULL, symbol CHAR(6) NOT NULL, trade_date DATE NOT NULL,
                open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume DOUBLE, amount DOUBLE,
                outstanding_share DOUBLE, turnover DOUBLE, change_pct DOUBLE,
                PRIMARY KEY (as_of, symbol, trade_date), INDEX by_date (as_of, trade_date, symbol)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """))
        saved = conn.execute(text("SELECT symbol, sha256 FROM ml_stock_pool WHERE as_of=:end"),
                             {"end": end}).all()
        count = conn.scalar(text("SELECT COUNT(*) FROM ml_daily_quotes WHERE as_of=:end"), {"end": end})
        if saved or count:
            if dict(saved) != dict(zip(audit.symbol, audit.sha256)) or count != len(quotes):
                raise ValueError("该日期的历史批次已存在且不一致，拒绝覆盖")
        else:
            for table, frame in [("ml_stock_pool", audit), ("ml_daily_quotes", quotes)]:
                frame.to_sql(table, conn, index=False, if_exists="append", chunksize=1000)
    for filename, frame in [("quality.csv", audit), ("clean.csv", quotes)]:
        with (ROOT / end / filename).open("w", encoding="utf-8-sig", newline="") as out:
            frame.to_csv(out, index=False)
    print(DB_NAME, end, len(audit), len(quotes), quotes.trade_date.nunique())


def read_history(end):
    with history_engine().connect() as conn:
        return pd.read_sql(text("""
            SELECT symbol, trade_date, close, volume, change_pct FROM ml_daily_quotes
            WHERE as_of=:end ORDER BY symbol, trade_date
        """), conn, params={"end": end})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    store(parser.parse_args().end.isoformat())
