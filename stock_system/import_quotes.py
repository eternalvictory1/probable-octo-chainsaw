"""采集新浪前复权日线，按股票事务替换本地 MySQL 行情（支持断网回退本地 CSV）。"""
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import akshare as ak
import pandas as pd
from sqlalchemy import text

from database import INSERT_QUOTE_SQL, INSERT_STOCK_SQL, engine, init_db

DATA_DIR = Path(__file__).resolve().parent / "data"
STOCK_POOL = [
    ("600519", "sh600519", "贵州茅台", "白酒"),
    ("000858", "sz000858", "五粮液", "白酒"),
    ("300750", "sz300750", "宁德时代", "新能源"),
    ("002594", "sz002594", "比亚迪", "汽车"),
    ("600036", "sh600036", "招商银行", "银行"),
    ("601318", "sh601318", "中国平安", "保险"),
    ("600276", "sh600276", "恒瑞医药", "医药生物"),
    ("000063", "sz000063", "中兴通讯", "信息技术"),
]
PREFIX = {**dict.fromkeys("6", "sh"), **dict.fromkeys("03", "sz"),
          **dict.fromkeys("849", "bj")}
PRICES = ["open", "high", "low", "close"]


def market_symbol_for(symbol):
    """把 6 位 A 股代码补成新浪市场代码（6→sh、0/3→sz、8/4/9→bj）；不支持的代码抛 ValueError。"""
    if not re.fullmatch(r"[603849][0-9]{5}", symbol or ""):
        raise ValueError("股票代码必须是 6 位 A 股代码")
    return PREFIX[symbol[0]] + symbol


def clean_quotes(raw, symbol):
    df = raw[["date", *PRICES, "volume"]].rename(columns={"date": "trade_date"})
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="raise").dt.strftime("%Y-%m-%d")
    for column in [*PRICES, "volume"]:
        df[column] = pd.to_numeric(df[column], errors="raise")
    if df.isna().any().any() or not df["volume"].between(0, 2**63 - 1).all():
        raise ValueError("日期、价格或成交量缺失或越界")
    if (df["volume"] % 1 != 0).any():
        raise ValueError("成交股数必须为整数")
    # 保留近 180 天内的全部交易日（约 124 个），与 data/clean/quotes_clean.csv 保持一致
    df = df.drop_duplicates("trade_date", keep="last").sort_values("trade_date").copy()
    if len(df) < 90:
        raise ValueError(f"仅有 {len(df)} 个交易日，保留原有行情")
    for column in PRICES:
        df[column] = df[column].map(lambda value: round(float(value), 2))
        if not df[column].between(0.01, 99999999.99).all():
            raise ValueError(f"{column} 价格异常")
    df["volume"] = df["volume"].astype("int64")
    df["change_pct"] = (df["close"].pct_change() * 100).round(2).fillna(0)
    df["symbol"] = symbol
    return df.to_dict("records")


def save_quotes(symbol, name, industry, quotes):
    last = quotes[-1]
    snapshot = dict(symbol=symbol, name=name, industry=industry,
                    close=last["close"], change_pct=last["change_pct"])
    with engine.begin() as conn:
        key = {"symbol": symbol}
        conn.execute(text("DELETE FROM daily_quotes WHERE symbol = :symbol"), key)
        conn.execute(text(INSERT_QUOTE_SQL), quotes)
        exists = conn.execute(text("SELECT 1 FROM stocks WHERE symbol = :symbol"), key).scalar()
        if exists:
            conn.execute(text("""
                UPDATE stocks SET name=:name, industry=:industry,
                    close=:close, change_pct=:change_pct WHERE symbol=:symbol
            """), snapshot)
        else:
            conn.execute(text(INSERT_STOCK_SQL), snapshot)


def import_local_csv(symbol, market_symbol, name, industry):
    """直接从 data/ 目录已保存的本地 CSV 清洗并入库（不联网）。成功返回交易日数，失败返回 0。"""
    path = DATA_DIR / f"{market_symbol}_daily.csv"
    if not path.exists():
        return 0
    try:
        quotes = clean_quotes(pd.read_csv(path), symbol)
        save_quotes(symbol, name, industry, quotes)
    except Exception as exc:
        print(f"{market_symbol} 本地 CSV 导入失败：{type(exc).__name__} {str(exc)[:200]}", flush=True)
        return 0
    print(f"[本地CSV] {name} {symbol} 写入 {len(quotes)} 日，{quotes[0]['trade_date']} 至 "
          f"{quotes[-1]['trade_date']}，最新收盘 {quotes[-1]['close']:.2f} 元", flush=True)
    return len(quotes)


def seed_from_local_csvs():
    """批量从本地 data/*.csv 离线导入 STOCK_POOL（供空库启动或离线模式使用）。"""
    succeeded = 0
    for stock in STOCK_POOL:
        if import_local_csv(*stock):
            succeeded += 1
    return succeeded


def sync_stock(symbol, market_symbol, name, industry, allow_fallback=True, raise_errors=False):
    """同步单只股票：在线拉取新浪行情→清洗→写 CSV 并入库。成功返回交易日数，失败返回 0。

    默认行为（命令行导入）：联网失败时自动回退本地 CSV，保证离线也能用。
    接口场景（如首页「更新数据」按钮）可传 allow_fallback=False 关闭回退，
    并配合 raise_errors=True 让调用方拿到具体失败原因，避免把旧 CSV 当成功。
    """
    temp_path = None
    try:
        if not re.fullmatch(r"[603849][0-9]{5}", symbol) or PREFIX[symbol[0]] + symbol != market_symbol:
            raise ValueError("股票代码或市场前缀错误")
        if not all(0 < len(value.strip()) and len(value) <= 20 for value in (name, industry)):
            raise ValueError("名称、行业须为 1 至 20 个字符")
        end = date.today()
        start = end - timedelta(days=180)
        raw = ak.stock_zh_a_hist_sina(
            symbol=market_symbol, period="daily", start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"), adjust="qfq",
        )
        if raw is None or raw.empty:
            raise ValueError("新浪返回空行情")
        DATA_DIR.mkdir(exist_ok=True)
        path = DATA_DIR / f"{market_symbol}_daily.csv"
        # 先落盘再清洗，避免异常响应覆盖可用的 CSV。
        with NamedTemporaryFile(dir=DATA_DIR, delete=False, suffix=".tmp") as temp:
            temp_path = Path(temp.name)
        raw.to_csv(temp_path, index=False, encoding="utf-8-sig")
        quotes = clean_quotes(pd.read_csv(temp_path), symbol)
        temp_path.replace(path)
        save_quotes(symbol, name, industry, quotes)
    except Exception as exc:
        if raise_errors:
            raise
        print(f"{market_symbol} 在线拉取失败（{type(exc).__name__}：{str(exc)[:120]}），尝试回退本地 CSV…", flush=True)
        if not allow_fallback:
            print(f"{market_symbol} 跳过：已关闭本地 CSV 回退", flush=True)
            return 0
        fallback_count = import_local_csv(symbol, market_symbol, name, industry)
        if fallback_count:
            return fallback_count
        print(f"{market_symbol} 跳过：无可用本地 CSV", flush=True)
        return 0
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print(f"{name} {symbol} 写入 {len(quotes)} 日，{quotes[0]['trade_date']} 至 "
          f"{quotes[-1]['trade_date']}，最新收盘 {quotes[-1]['close']:.2f} 元", flush=True)
    return len(quotes)


def main():
    init_db()
    offline = "--offline" in sys.argv[1:]
    if offline:
        succeeded = seed_from_local_csvs()
        print(f"离线导入完成：{succeeded}/{len(STOCK_POOL)}")
        return 0 if succeeded == len(STOCK_POOL) else 1

    succeeded = 0
    for index, stock in enumerate(STOCK_POOL):
        if index:
            time.sleep(2)
        if sync_stock(*stock):
            succeeded += 1
    print(f"同步完成：{succeeded}/{len(STOCK_POOL)}")
    return 0 if succeeded == len(STOCK_POOL) else 1


if __name__ == "__main__":
    raise SystemExit(main())
