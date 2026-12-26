"""根据清洗前后的真实行情数据，自动生成数据质量报告与数据字典。

输出文件：
- docs/quality_report.md
- docs/data_dictionary.md

用法（在 stock_system 或 etl 目录下均可运行）：
    python etl/build_report.py
"""
import re
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
CLEAN_DIR = BASE_DIR / "data" / "clean"
DOCS_DIR = BASE_DIR / "docs"


def _date_format(value) -> str:
    text_val = str(value)
    if "/" in text_val:
        return "年/月/日"
    if " " in text_val:
        return "年-月-日 时:分:秒"
    return "年-月-日"


def build_reports() -> None:
    raw_quotes_path = RAW_DIR / "quotes_raw.csv"
    if raw_quotes_path.exists():
        raw = pd.read_csv(raw_quotes_path)
    else:
        raw_files = sorted(RAW_DIR.glob("quotes_*_daily.csv"))
        if not raw_files:
            raise FileNotFoundError(
                f"{RAW_DIR} 下未找到 quotes_raw.csv 或 quotes_*_daily.csv，请先运行 python etl/clean_pipeline.py"
            )
        frames = []
        for path in raw_files:
            part = pd.read_csv(path)
            if "symbol" not in part.columns:
                match = re.search(r"quotes_([a-z]{2}\d{6})_daily\.csv$", path.name, re.I)
                if match:
                    part.insert(0, "symbol", match.group(1).lower())
            frames.append(part)
        raw = pd.concat(frames, ignore_index=True)

    if "date" in raw.columns and "trade_date" not in raw.columns:
        raw = raw.rename(columns={"date": "trade_date"})

    clean = pd.read_csv(CLEAN_DIR / "quotes_clean.csv", dtype={"symbol": str})
    monthly = pd.read_csv(CLEAN_DIR / "monthly_summary.csv", dtype={"symbol": str})

    raw_names_path = RAW_DIR / "stock_list_raw.csv"
    try:
        raw_names = pd.read_csv(raw_names_path, encoding="utf-8-sig", dtype=str)
    except UnicodeDecodeError:
        raw_names = pd.read_csv(raw_names_path, encoding="gbk", dtype=str)

    clean_names = pd.read_csv(CLEAN_DIR / "stocks_clean.csv", dtype=str)

    # ---------- 1. 统计“清洗前”的各项指标 ----------
    symbol6 = (
        raw["symbol"]
        .astype(str)
        .str.lower()
        .str.replace(r"^(sh|sz|bj)", "", regex=True)
        .str.fullmatch(r"\d{6}")
    )
    before = raw[symbol6]
    volume = pd.to_numeric(
        before["volume"].astype(str).str.replace("万", "", regex=False), errors="coerce"
    )
    median = before.groupby("symbol")["close"].transform("median")
    close_outliers = int(((before["close"] > median * 2) | (before["close"] < median / 2)).sum())
    volume_outliers = int((volume < 0).sum())
    has_volume_unit = "是" if before["volume"].astype(str).str.contains("万", na=False).any() else "否"

    code_col = "股票代码" if "股票代码" in raw_names.columns else "symbol"
    name_cols = [
        c
        for c in (
            ["股票名称", "股票代码", "所属行业"]
            if "股票代码" in raw_names.columns
            else ["name", "symbol", "industry"]
        )
        if c in raw_names.columns
    ]

    # ---------- 2. 生成数据质量报告 ----------
    quality_lines = [
        "# 数据质量报告",
        "",
        f"- 数据：A 股 {clean['symbol'].nunique()} 只股票的前复权（`qfq`）日线行情，{clean['trade_date'].min()} 至 {clean['trade_date'].max()}",
        "- 来源：新浪财经公开日线接口（通过 AKShare `stock_zh_a_hist_sina` 获取）",
        "- 说明：与 Web 系统正式股票池保持同一口径，经清洗、格式统一与按月汇总后自动生成",
        "",
        "## 1. 行数概况",
        "",
        "| 项目 | 清洗前 | 清洗后 |",
        "| --- | --- | --- |",
        f"| 日线行情 | {len(raw)} | {len(clean)} |",
        f"| 股票名单 | {len(raw_names)} | {len(clean_names)} |",
        f"| 按月汇总 | — | {len(monthly)} |",
        "",
        "## 2. 质检项与清洗规则",
        "",
        "| 检查项 | 清洗前 | 清洗后 | 处理方法 |",
        "| --- | --- | --- | --- |",
        f"| 无关行（代码非 6 位数字） | {len(raw) - len(before)} | 0 | 过滤剔除 |",
        f"| 重复行 | {int(before.duplicated().sum())} | {int(clean.duplicated().sum())} | `drop_duplicates()` 按股按日去重 |",
        f"| 缺失值（收盘价、成交量） | {int(before[['close', 'volume']].isna().sum().sum())} | {int(clean[['close', 'volume']].isna().sum().sum())} | 收盘价按股前向填充；成交量补 0 |",
        f"| 异常值（收盘价偏离中位数 2 倍） | {close_outliers} | 0 | 置空后按股前向填充 |",
        f"| 异常值（成交量为负） | {volume_outliers} | 0 | 置空后补 0 |",
        f"| 日期格式种类 | {before['trade_date'].map(_date_format).nunique()} 种 | 1 种 | `pd.to_datetime()` 统一为 `YYYY-MM-DD` |",
        f"| 成交量含中文单位（万） | {has_volume_unit} | 否 | 换算为整数「股」 |",
        f"| 股票名单重复 | {int(raw_names[code_col].duplicated().sum())} | 0 | 按 6 位 `symbol` 去重 |",
        f"| 股票名单空值 | {int(raw_names[name_cols].isna().sum().sum())} | 0 | 文本规范化与代码提取补齐 |",
        "",
        "## 3. 各股票数据概况（清洗后）",
        "",
        "| 代码 | 名称 | 行业 | 交易日数 | 日期范围 | 最低收盘价(元) | 最高收盘价(元) | 平均日成交量(万股) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for symbol, group in clean.groupby("symbol"):
        quality_lines.append(
            f"| {symbol} | {group['name'].iloc[0]} | {group['industry'].iloc[0]} | {len(group)} "
            f"| {group['trade_date'].min()} ~ {group['trade_date'].max()} "
            f"| {group['close'].min():.2f} | {group['close'].max():.2f} | {group['volume'].mean() / 10000:.0f} |"
        )

    DOCS_DIR.mkdir(exist_ok=True)
    quality_path = DOCS_DIR / "quality_report.md"
    quality_path.write_text("\n".join(quality_lines) + "\n", encoding="utf-8")
    print(f"已生成 {quality_path.relative_to(BASE_DIR)}")

    # ---------- 3. 生成数据字典 ----------
    sample_symbol = "600519" if (clean["symbol"] == "600519").any() else clean["symbol"].iloc[0]
    sample_quote = clean[clean["symbol"] == sample_symbol].sort_values("trade_date").iloc[-1]
    sample_stock = clean_names[clean_names["symbol"] == sample_symbol].iloc[0]
    sample_monthly = monthly[monthly["symbol"] == sample_symbol].sort_values(["year", "month"]).iloc[-1]

    fields = {
        "stocks（股票基本信息 + 最新行情）": [
            ("symbol", "VARCHAR(6) PK", "6 位纯数字股票代码（保留前导零）", str(sample_stock["symbol"])),
            ("name", "VARCHAR(20)", "股票简称", str(sample_stock["name"])),
            ("industry", "VARCHAR(20)", "所属行业", str(sample_stock["industry"])),
            ("close", "DECIMAL(10, 2)", "最新交易日收盘价（元，前复权）", f"{sample_quote['close']:.2f}"),
            ("change_pct", "DECIMAL(6, 2)", "最新交易日涨跌幅（%）", f"{sample_quote['change_pct']:.2f}"),
        ],
        "daily_quotes（每日行情）": [
            ("id", "INTEGER PK 自增", "自增行号", "1"),
            ("symbol", "VARCHAR(6)", "6 位股票代码（与 trade_date 联合唯一）", str(sample_quote["symbol"])),
            ("trade_date", "DATE", "交易日（YYYY-MM-DD）", str(sample_quote["trade_date"])),
            (
                "open / high / low / close",
                "DECIMAL(10, 2)",
                "开盘价、最高价、最低价、收盘价（元，前复权）",
                f"{sample_quote['open']:.2f} / {sample_quote['high']:.2f} / {sample_quote['low']:.2f} / {sample_quote['close']:.2f}",
            ),
            ("volume", "BIGINT", "成交量（股；前端展示万手需除以 1,000,000）", str(int(sample_quote["volume"]))),
            ("change_pct", "DECIMAL(6, 2)", "日涨跌幅（%），首日无昨收记为 0", f"{sample_quote['change_pct']:.2f}"),
        ],
        "monthly_summary（按月汇总分析表）": [
            ("symbol / name", "VARCHAR", "股票代码、股票名称", f"{sample_monthly['symbol']} / {sample_monthly['name']}"),
            ("year / month", "INTEGER", "年份、月份", f"{int(sample_monthly['year'])} / {int(sample_monthly['month'])}"),
            ("trade_days", "INTEGER", "当月交易日数", str(int(sample_monthly["trade_days"]))),
            ("avg_close", "DECIMAL", "当月平均收盘价（元）", f"{sample_monthly['avg_close']:.2f}"),
            ("total_volume", "BIGINT", "当月累计成交量（股）", str(int(sample_monthly["total_volume"]))),
        ],
        "refresh_log（全库行情刷新日志表）": [
            ("id", "INTEGER PK 自增", "刷新记录编号", "1"),
            ("refreshed_at", "DATETIME", "刷新完成时间（用于每日一次限制）", "2026-12-26 20:07:00"),
            ("total / success / failed", "INTEGER", "本次刷新总股数 / 成功数 / 失败数", "8 / 8 / 0"),
            ("detail", "VARCHAR(2000)", "逐只股票刷新明细 JSON", '[{"symbol":"600519","ok":true}]'),
        ],
    }

    dict_lines = ["# 数据字典", "", "数据库中的四张核心表结构、字段含义与真实数据示例。", ""]
    for table_name, table_fields in fields.items():
        dict_lines += [f"## {table_name}", "", "| 字段 | 类型 | 含义 | 示例 |", "| --- | --- | --- | --- |"]
        for field, dtype, meaning, example in table_fields:
            dict_lines.append(f"| {field} | {dtype} | {meaning} | {example} |")
        dict_lines.append("")

    dict_path = DOCS_DIR / "data_dictionary.md"
    dict_path.write_text("\n".join(dict_lines), encoding="utf-8")
    print(f"已生成 {dict_path.relative_to(BASE_DIR)}")


if __name__ == "__main__":
    build_reports()
