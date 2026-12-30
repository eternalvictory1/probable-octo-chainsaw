"""采集新浪前复权日线，按股票事务替换本地 MySQL 行情（支持断网回退本地 CSV）。

与离线 ETL 共用 etl/quote_cleaner.py 的日线清洗规则：
先用全量原始日线算出真实涨跌幅，再截取每股最近 120 个交易日写入数据库。
"""
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
import requests
from sqlalchemy import bindparam, text

from database import INSERT_QUOTE_SQL, STOCK_POOL, engine, init_db
from etl.quote_cleaner import clean_daily

DATA_DIR = Path(__file__).resolve().parent / "data"
CATALOG_PATH = DATA_DIR / "stock_catalog.csv"
SEED_SYMBOLS = {item[0] for item in STOCK_POOL}
DEFAULT_MAX_TEMP_STOCKS = int(os.environ.get("MAX_TEMP_STOCKS", "30"))
PREFIX = {
    **dict.fromkeys("6", "sh"),
    **dict.fromkeys("03", "sz"),
    **dict.fromkeys("849", "bj"),
}
QUOTE_COLUMNS = ["symbol", "trade_date", "open", "high", "low", "close", "volume", "change_pct"]


def market_symbol_for(symbol):
    """把 6 位 A 股代码补成新浪市场代码（6→sh、0/3→sz、8/4/9→bj）；不支持的代码抛 ValueError。"""
    if not re.fullmatch(r"[603849][0-9]{5}", symbol or ""):
        raise ValueError("股票代码必须是 6 位 A 股代码")
    return PREFIX[symbol[0]] + symbol


def update_catalog():
    """仅调用批量接口，完整名录写好后再替换旧文件。"""
    import akshare as ak

    try:
        raw = ak.stock_info_a_code_name().rename(columns={"code": "symbol"})
    except Exception as exc:
        print(f"交易所名录获取失败（{exc}），尝试东方财富全市场行情", flush=True)
        raw = ak.stock_zh_a_spot_em().rename(columns={"代码": "symbol", "名称": "name"})
    catalog = raw[["symbol", "name"]].dropna().astype(str)
    catalog["symbol"] = catalog["symbol"].str.strip().str.zfill(6)
    catalog["name"] = catalog["name"].str.replace(r"\s+", "", regex=True)
    valid = catalog.symbol.str.fullmatch(r"[603849][0-9]{5}") & catalog.name.ne("")
    catalog = catalog[valid].drop_duplicates("symbol").sort_values("symbol")
    industries = {item[0]: item[3] for item in STOCK_POOL}
    catalog["industry"] = catalog.symbol.map(industries).fillna("其他")
    if len(catalog) < 5000 or not SEED_SYMBOLS.issubset(catalog.symbol):
        raise ValueError(f"名录不完整（{len(catalog)} 只），保留原文件")

    DATA_DIR.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=DATA_DIR, delete=False, suffix=".tmp") as temp:
        path = Path(temp.name)
    try:
        catalog.to_csv(path, index=False, encoding="utf-8-sig")
        path.replace(CATALOG_PATH)
    finally:
        path.unlink(missing_ok=True)
    print(f"已更新 {CATALOG_PATH}，共 {len(catalog)} 只 A 股")


def clean_quotes(raw, symbol):
    """使用共用清洗内核整理单只股票日线，至少需 90 个有效交易日，保留最新 120 日。"""
    frame = clean_daily(raw.assign(symbol=symbol))
    if len(frame) < 90:
        raise ValueError(f"仅有 {len(frame)} 个交易日，保留原有行情")
    return frame[QUOTE_COLUMNS].to_dict("records")


def save_quotes(symbol, name, industry, quotes, is_default=None, touch_viewed=True):
    last = quotes[-1]
    snapshot = dict(
        symbol=symbol,
        name=name,
        industry=industry,
        close=float(last["close"]),
        change_pct=float(last["change_pct"]),
        is_default=None if is_default is None else int(bool(is_default)),
        viewed=datetime.now().isoformat(" "),
    )
    with engine.begin() as conn:
        key = {"symbol": symbol}
        result = conn.execute(text("""
            UPDATE stocks SET name=:name, industry=:industry,
                close=:close, change_pct=:change_pct,
                is_default=COALESCE(:is_default, is_default),
                last_viewed_at=COALESCE(:viewed, last_viewed_at)
            WHERE symbol=:symbol
        """), snapshot if touch_viewed else {**snapshot, "viewed": None})
        if not result.rowcount:
            conn.execute(text("""
                INSERT INTO stocks (symbol, name, industry, close, change_pct, is_default, last_viewed_at)
                VALUES (:symbol, :name, :industry, :close, :change_pct, COALESCE(:is_default, 0), :viewed)
            """), snapshot)
        conn.execute(text("DELETE FROM daily_quotes WHERE symbol = :symbol"), key)
        conn.execute(text(INSERT_QUOTE_SQL), quotes)


def evict_temp_stocks(max_temp=None):
    """选取与删除在同一事务内完成，避免并发收藏时误删日线。"""
    limit = DEFAULT_MAX_TEMP_STOCKS if max_temp is None else max_temp
    with engine.begin() as conn:
        sql = """SELECT symbol FROM stocks WHERE is_default = 0
                 ORDER BY COALESCE(last_viewed_at, '1970-01-01') ASC, symbol ASC"""
        if conn.dialect.name == "mysql":
            sql += " FOR UPDATE"
        elif conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        symbols = conn.execute(text(sql)).scalars().all()
        if len(symbols) <= limit:
            return []
        removed = symbols[:len(symbols) - max(0, limit)]
        for statement in (
            "DELETE FROM stock_news WHERE symbol IN :symbols",
            "DELETE FROM daily_quotes WHERE symbol IN :symbols",
            "DELETE FROM stocks WHERE is_default = 0 AND symbol IN :symbols",
        ):
            conn.execute(text(statement).bindparams(bindparam("symbols", expanding=True)),
                         {"symbols": removed})
        return removed


def import_local_csv(symbol, market_symbol, name, industry, is_default=None):
    """直接从 data/ 目录已保存的本地 CSV 清洗并入库（不联网）。成功返回交易日数，失败返回 0。"""
    path = DATA_DIR / f"{market_symbol}_daily.csv"
    if not path.exists():
        return 0
    try:
        raw = pd.read_csv(path, dtype={"volume": str})
        quotes = clean_quotes(raw, symbol)
        save_quotes(symbol, name, industry, quotes, is_default=is_default)
    except Exception as exc:
        print(f"{market_symbol} 本地 CSV 导入失败：{type(exc).__name__} {str(exc)[:200]}", flush=True)
        return 0
    print(
        f"[本地CSV] {name} {symbol} 写入 {len(quotes)} 日，{quotes[0]['trade_date']} 至 "
        f"{quotes[-1]['trade_date']}，最新收盘 {quotes[-1]['close']:.2f} 元",
        flush=True,
    )
    return len(quotes)


def seed_from_local_csvs():
    """批量从本地 data/*.csv 离线导入 STOCK_POOL（供空库启动或离线模式使用）。"""
    succeeded = 0
    for stock in STOCK_POOL:
        if import_local_csv(*stock, is_default=1):
            succeeded += 1
    return succeeded


def sync_stock(symbol, market_symbol, name, industry, allow_fallback=True, raise_errors=False,
               save_csv=True, is_default=None):
    """同步单只股票，按需保存 CSV。成功返回交易日数，失败返回 0。

    默认行为（命令行导入）：联网失败时自动回退本地 CSV，保证离线也能用。
    接口场景（如首页「更新数据」按钮）可传 allow_fallback=False 关闭回退，
    并配合 raise_errors=True 让调用方拿到具体失败原因，避免把旧 CSV 当成功。
    """
    temp_path = None
    try:
        if market_symbol_for(symbol) != market_symbol:
            raise ValueError("股票代码或市场前缀错误")
        if not all(0 < len(value.strip()) <= 20 for value in (name, industry)):
            raise ValueError("名称、行业须为 1 至 20 个字符")
        import akshare as ak  # 仅在线拉取时延迟加载，离线运行更快

        end = date.today()
        start = end - timedelta(days=180)
        raw = ak.stock_zh_a_hist_sina(
            symbol=market_symbol,
            period="daily",
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            adjust="qfq",
        )
        if raw is None or raw.empty:
            raise ValueError("新浪返回空行情")
        if save_csv:
            DATA_DIR.mkdir(exist_ok=True)
            with NamedTemporaryFile(dir=DATA_DIR, delete=False, suffix=".tmp") as temp:
                temp_path = Path(temp.name)
            raw.to_csv(temp_path, index=False, encoding="utf-8-sig")
            raw = pd.read_csv(temp_path, dtype={"volume": str})
        else:
            raw = raw.astype({"volume": str})
        quotes = clean_quotes(raw, symbol)
        if save_csv:
            temp_path.replace(DATA_DIR / f"{market_symbol}_daily.csv")
        if industry == "其他":
            # AKShare 当前版本的个股资料接口不支持 timeout，直接索取同源行业字段。
            try:
                response = requests.get(
                    "https://push2.eastmoney.com/api/qt/stock/get",
                    params={"secid": f"{int(symbol.startswith('6'))}.{symbol}", "fields": "f127"},
                    timeout=2,
                )
                value = response.json()["data"]["f127"].strip()
                if value and value != "-" and len(value) <= 20:
                    industry = value
            except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
                pass
        save_quotes(symbol, name, industry, quotes, is_default=is_default)
    except Exception as exc:
        if raise_errors:
            raise
        print(
            f"{market_symbol} 在线拉取失败（{type(exc).__name__}：{str(exc)[:120]}），尝试回退本地 CSV…",
            flush=True,
        )
        if not allow_fallback:
            print(f"{market_symbol} 跳过：已关闭本地 CSV 回退", flush=True)
            return 0
        fallback_count = import_local_csv(symbol, market_symbol, name, industry, is_default)
        if fallback_count:
            return fallback_count
        print(f"{market_symbol} 跳过：无可用本地 CSV", flush=True)
        return 0
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print(
        f"{name} {symbol} 写入 {len(quotes)} 日，{quotes[0]['trade_date']} 至 "
        f"{quotes[-1]['trade_date']}，最新收盘 {quotes[-1]['close']:.2f} 元",
        flush=True,
    )
    return len(quotes)


def main():
    if "--update-catalog" in sys.argv[1:]:
        update_catalog()
        return 0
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
        if sync_stock(*stock, is_default=1):
            succeeded += 1
    print(f"同步完成：{succeeded}/{len(STOCK_POOL)}")
    return 0 if succeeded == len(STOCK_POOL) else 1


if __name__ == "__main__":
    raise SystemExit(main())
