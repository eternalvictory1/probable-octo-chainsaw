"""数据清洗、变换与按月汇总流水线（统一对接正式 8 只真实 A 股前复权数据）。

整合原分散在根目录的 6 个离线脚本功能：
1. prepare_raw_data：同步正式 data/*_daily.csv 到 data/raw/ 并生成 stock_list_raw.csv
2. inspect_raw_data：查看原始行情规模、类型、缺失值、重复行与统计分布
3. clean_quotes：统一 6 位代码、去重、成交量单位清洗、异常值识别与缺失值填充 → data/clean/quotes_basic.csv
4. clean_stock_list：全角转半角、代码提取清洗、行业规范化与去重 → data/clean/stocks_clean.csv
5. transform_and_summarize：日期统一解析、排序、按股计算涨跌幅、合并基础信息、按月汇总
   → data/clean/quotes_clean.csv & data/clean/monthly_summary.csv
6. load_monthly_summary：安全写入 MySQL monthly_summary 汇总表（绝不清空 stocks / daily_quotes）

用法（在 stock_system 或 etl 目录下均可运行）：
    python etl/clean_pipeline.py              # 执行完整离线清洗 + 汇总入库
    python etl/clean_pipeline.py --fetch      # 先在线拉取最新行情，再执行清洗入库
    python etl/clean_pipeline.py --step inspect
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

import pandas as pd
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database import engine, init_db
from import_quotes import DATA_DIR, STOCK_POOL, sync_stock

RAW_DIR = DATA_DIR / "raw"
CLEAN_DIR = DATA_DIR / "clean"


def to_halfwidth(text_value: str) -> str:
    """全角字符转半角：同一字符全角 Unicode 编号比半角大 65248。"""
    return "".join(
        chr(ord(ch) - 65248) if 0xFF01 <= ord(ch) <= 0xFF5E else ch
        for ch in text_value
    )


def prepare_raw_data(fetch_online: bool = False) -> None:
    """1. 准备原始数据：可选先在线同步，再将正式股票池 CSV 镜像到 data/raw/ 并导出股票名单。"""
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    if fetch_online:
        init_db()
        for idx, stock in enumerate(STOCK_POOL):
            if idx:
                time.sleep(2)
            sync_stock(*stock)

    # 清理不再属于当前正式股票池的旧 raw 文件，避免混合两套口径
    valid_raw_names = {f"quotes_{market_symbol}_daily.csv" for _, market_symbol, _, _ in STOCK_POOL}
    for old_file in RAW_DIR.glob("quotes_*_daily.csv"):
        if old_file.name not in valid_raw_names:
            old_file.unlink()

    stock_list_df = pd.DataFrame(
        [(symbol, name, industry) for symbol, _, name, industry in STOCK_POOL],
        columns=["symbol", "name", "industry"],
    )
    stock_list_path = RAW_DIR / "stock_list_raw.csv"
    stock_list_df.to_csv(stock_list_path, index=False, encoding="utf-8-sig")

    copied = 0
    for symbol, market_symbol, name, _ in STOCK_POOL:
        src = DATA_DIR / f"{market_symbol}_daily.csv"
        dst = RAW_DIR / f"quotes_{market_symbol}_daily.csv"
        if not src.exists():
            print(f"[警告] 缺少正式行情文件：{src.name}（{name} {symbol}）")
            continue
        shutil.copy2(src, dst)
        copied += 1

    print(f"[Step 1] 原始数据就绪：股票名单 {len(stock_list_df)} 只，日线文件 {copied} 份 → {RAW_DIR}")


def inspect_raw_data() -> None:
    """2. 原始数据探查：抽查首只股票日线及股票名单的质量概况。"""
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)

    raw_files = sorted(RAW_DIR.glob("quotes_*_daily.csv"))
    if not raw_files:
        raise FileNotFoundError(f"{RAW_DIR} 下未找到 quotes_*_daily.csv，请先执行 prepare 步骤")

    sample_path = RAW_DIR / "quotes_sh600519_daily.csv"
    if not sample_path.exists():
        sample_path = raw_files[0]

    df = pd.read_csv(sample_path)
    print(f"\n===== [Step 2] 原始数据探查（示例：{sample_path.name}，共 {len(raw_files)} 份）=====")
    print("规模（行数、列数）：", df.shape)
    print("缺失值统计：\n", df.isna().sum().to_dict())
    print("完全重复行：", int(df.duplicated().sum()))
    print("价格统计分布：\n", df[["open", "high", "low", "close"]].describe().round(2))
    print("成交量数据类型：", df["volume"].dtype)
    print("前 5 个日期样本：", df["date"].head(5).tolist())

    names = pd.read_csv(RAW_DIR / "stock_list_raw.csv", encoding="utf-8-sig", dtype=str)
    print(f"股票名单（共 {len(names)} 只）：\n", names)


def clean_quotes() -> pd.DataFrame:
    """3. 行情基础清洗：代码标准化、去重、成交量换算、异常值识别与缺失值填充。"""
    raw_files = sorted(RAW_DIR.glob("quotes_*_daily.csv"))
    if not raw_files:
        raise FileNotFoundError(f"{RAW_DIR} 下未找到 quotes_*_daily.csv 文件")

    frames = []
    for path in raw_files:
        part = pd.read_csv(path)
        if "symbol" not in part.columns:
            match = re.search(r"quotes_([a-z]{2}\d{6})_daily\.csv$", path.name, re.I)
            if match:
                part.insert(0, "symbol", match.group(1).lower())
        frames.append(part)

    df = pd.concat(frames, ignore_index=True)
    if "date" in df.columns and "trade_date" not in df.columns:
        df = df.rename(columns={"date": "trade_date"})
    print(f"\n[Step 3] 合并读取 {len(raw_files)} 份行情，共 {len(df)} 行")

    # 1) 股票代码：去前缀保留 6 位数字，过滤无效行
    df["symbol"] = df["symbol"].astype(str).str.lower().str.replace(r"^(sh|sz|bj)", "", regex=True)
    df = df[df["symbol"].str.fullmatch(r"\d{6}")].copy()

    # 2) 去重
    before = len(df)
    df = df.drop_duplicates()
    print(f"  删除重复行：{before - len(df)} 行，剩余 {len(df)} 行")

    # 3) 成交量类型与单位清洗（支持“万”后缀换算成股）
    vol_str = df["volume"].astype(str)
    has_wan = vol_str.str.contains("万", na=False)
    vol_num = pd.to_numeric(vol_str.str.replace("万", "", regex=False), errors="coerce")
    df["volume"] = vol_num.where(~has_wan, vol_num * 10000)

    # 4) 异常值处理：收盘价偏离个股中位数 2 倍以上、成交量为负均置空
    median = df.groupby("symbol")["close"].transform("median")
    is_outlier = (df["close"] > median * 2) | (df["close"] < median / 2)
    bad_volume = df["volume"] < 0
    print(f"  收盘价异常：{int(is_outlier.sum())} 行，成交量异常：{int(bad_volume.sum())} 行")
    df.loc[is_outlier, "close"] = None
    df.loc[bad_volume, "volume"] = None

    # 5) 按股前向填充收盘价，成交量缺失填 0 并转为整数（股）
    df["close"] = df.groupby("symbol")["close"].ffill()
    df["volume"] = df["volume"].fillna(0).round().astype("int64")

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    out_path = CLEAN_DIR / "quotes_basic.csv"
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"  已保存 {out_path.relative_to(BASE_DIR)}（{len(df)} 行）")
    return df


def clean_stock_list() -> pd.DataFrame:
    """4. 股票名单文本清洗：全角转半角、去空白、代码提取与标准化、行业清洗去重。"""
    src_path = RAW_DIR / "stock_list_raw.csv"
    try:
        df = pd.read_csv(src_path, encoding="utf-8-sig", dtype=str)
    except UnicodeDecodeError:
        df = pd.read_csv(src_path, encoding="gbk", dtype=str)

    df = df.rename(columns={"股票名称": "name", "股票代码": "symbol", "所属行业": "industry"})
    df = df.drop(columns=["序号"], errors="ignore")

    for col in ["name", "symbol", "industry"]:
        df[col] = df[col].map(lambda x: to_halfwidth(x).strip() if isinstance(x, str) else x)

    code_in_name = df["name"].str.extract(r"\((\d{6})\)")[0]
    df["symbol"] = df["symbol"].fillna(code_in_name)
    df["name"] = df["name"].str.replace(r"\(\d{6}\)", "", regex=True).str.strip()
    df["symbol"] = df["symbol"].str.lower().str.replace(r"^(sh|sz|bj)", "", regex=True)
    df["industry"] = df["industry"].str.split(r"[、，,/;；]", regex=True).str[0].str.strip()
    df = df.drop_duplicates(subset=["symbol"]).reset_index(drop=True)

    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    out_path = CLEAN_DIR / "stocks_clean.csv"
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"[Step 4] 已保存 {out_path.relative_to(BASE_DIR)}（{len(df)} 只）")
    return df


def transform_and_summarize() -> tuple[pd.DataFrame, pd.DataFrame]:
    """5. 数据变换与按月汇总：日期解析、排序、算涨跌幅、合并名称行业、输出按月指标。"""
    df = pd.read_csv(CLEAN_DIR / "quotes_basic.csv", dtype={"symbol": str})
    stocks = pd.read_csv(CLEAN_DIR / "stocks_clean.csv", dtype={"symbol": str})

    df["trade_date"] = pd.to_datetime(df["trade_date"], format="mixed")
    df = df.drop_duplicates(subset=["symbol", "trade_date"], keep="last")
    df = df.sort_values(["symbol", "trade_date"]).reset_index(drop=True)

    df["change_pct"] = (df.groupby("symbol")["close"].pct_change() * 100).round(2).fillna(0)
    df = df.merge(stocks[["symbol", "name", "industry"]], on="symbol", how="left")

    df["year"] = df["trade_date"].dt.year
    df["month"] = df["trade_date"].dt.month
    df["weekday"] = df["trade_date"].dt.day_of_week

    monthly = (
        df.groupby(["symbol", "name", "year", "month"])
        .agg(
            trade_days=("trade_date", "count"),
            avg_close=("close", "mean"),
            total_volume=("volume", "sum"),
        )
        .reset_index()
    )
    monthly["avg_close"] = monthly["avg_close"].round(2)

    df["trade_date"] = df["trade_date"].dt.strftime("%Y-%m-%d")
    quotes_path = CLEAN_DIR / "quotes_clean.csv"
    monthly_path = CLEAN_DIR / "monthly_summary.csv"
    df.to_csv(quotes_path, index=False, encoding="utf-8-sig")
    monthly.to_csv(monthly_path, index=False, encoding="utf-8-sig")

    print(
        f"[Step 5] 已保存 {quotes_path.relative_to(BASE_DIR)}（{len(df)} 行）"
        f"与 {monthly_path.relative_to(BASE_DIR)}（{len(monthly)} 行）"
    )
    return df, monthly


def load_monthly_summary() -> None:
    """6. 安全入库：仅更新 monthly_summary 汇总表，绝不清空 Web 系统正在使用的 stocks / daily_quotes。"""
    init_db()
    monthly = pd.read_csv(CLEAN_DIR / "monthly_summary.csv", dtype={"symbol": str})
    monthly.to_sql("monthly_summary", engine, if_exists="replace", index=False)

    with engine.connect() as conn:
        counts = {
            table: conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
            for table in ("stocks", "daily_quotes", "monthly_summary")
        }
    print(
        f"[Step 6] monthly_summary 已安全写入 {counts['monthly_summary']} 行"
        f"（stocks={counts['stocks']} 行、daily_quotes={counts['daily_quotes']} 行保持完好）"
    )


def run_all(fetch_online: bool = False) -> None:
    prepare_raw_data(fetch_online=fetch_online)
    inspect_raw_data()
    clean_quotes()
    clean_stock_list()
    transform_and_summarize()
    load_monthly_summary()


def main() -> int:
    parser = argparse.ArgumentParser(description="股票分析系统数据清洗与按月汇总流水线")
    parser.add_argument(
        "--step",
        choices=["all", "prepare", "inspect", "clean", "transform", "load"],
        default="all",
        help="执行全部流程或单独执行指定阶段（默认 all）",
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="在 prepare 阶段先联网通过 AKShare 更新正式行情 CSV（默认离线读取 data/*.csv）",
    )
    args = parser.parse_args()

    if args.step == "all":
        run_all(fetch_online=args.fetch)
    elif args.step == "prepare":
        prepare_raw_data(fetch_online=args.fetch)
    elif args.step == "inspect":
        inspect_raw_data()
    elif args.step == "clean":
        clean_quotes()
        clean_stock_list()
    elif args.step == "transform":
        transform_and_summarize()
    elif args.step == "load":
        load_monthly_summary()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
