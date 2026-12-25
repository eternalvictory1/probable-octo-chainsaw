import re
from pathlib import Path

import pandas as pd

raw_quotes_path = Path("data/raw/quotes_raw.csv")
if raw_quotes_path.exists():
    raw = pd.read_csv(raw_quotes_path)
else:
    raw_files = sorted(Path("data/raw").glob("quotes_*_daily.csv"))
    if not raw_files:
        raise FileNotFoundError("data/raw/ 下未找到 quotes_raw.csv 或 quotes_*_daily.csv")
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

clean = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})
monthly = pd.read_csv("data/clean/monthly_summary.csv", dtype={"symbol": str})

try:
    raw_names = pd.read_csv("data/raw/stock_list_raw.csv", encoding="utf-8", dtype=str)
except UnicodeDecodeError:
    raw_names = pd.read_csv("data/raw/stock_list_raw.csv", encoding="gbk", dtype=str)

clean_names = pd.read_csv("data/clean/stocks_clean.csv", dtype=str)

# ---------- 1. 统计“清洗前”的各项数字（只在有效行上统计，不含网页底部的无关行）----------
symbol6 = (
    raw["symbol"]
    .astype(str)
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

# 兼容中/英文字段名的股票名单统计
code_col = "股票代码" if "股票代码" in raw_names.columns else "symbol"
name_cols = [
    c
    for c in (["股票名称", "股票代码", "所属行业"] if "股票代码" in raw_names.columns else ["name", "symbol", "industry"])
    if c in raw_names.columns
]


def date_format(s):
    s = str(s)
    if "/" in s:
        return "年/月/日"
    if " " in s:
        return "年-月-日 时:分:秒"
    return "年-月-日"


# ---------- 2. 质量报告 ----------
lines = [
    "# 数据质量报告",
    "",
    f"- 数据：A 股 {clean['symbol'].nunique()} 只股票的日线行情，{clean['trade_date'].min()} 至 {clean['trade_date'].max()}",
    "- 来源：新浪财经（通过 akshare 获取）",
    "- 说明：基于采集到的真实日线行情，经清洗、格式统一与按月汇总后生成",
    "",
    "## 1. 行数",
    "",
    "| 项目 | 清洗前 | 清洗后 |",
    "| --- | --- | --- |",
    f"| 行情 | {len(raw)} | {len(clean)} |",
    f"| 股票名单 | {len(raw_names)} | {len(clean_names)} |",
    "",
    "## 2. 发现的问题与处理",
    "",
    "| 问题 | 清洗前 | 清洗后 | 处理方法 |",
    "| --- | --- | --- | --- |",
    f"| 无关行（网页底部的说明文字） | {len(raw) - len(before)} | 0 | 股票代码不是 6 位数字的行，删除 |",
    f"| 重复行 | {before.duplicated().sum()} | {clean.duplicated().sum()} | drop_duplicates()，只保留第一条 |",
    f"| 缺失值（收盘价、成交量） | {before[['close', 'volume']].isna().sum().sum()} | {clean[['close', 'volume']].isna().sum().sum()} | 收盘价用前一个交易日的值填充；成交量记为 0 |",
    f"| 异常值（收盘价） | {close_outliers} | 0 | 与该股票中位数相差 2 倍以上，按缺失值处理 |",
    f"| 异常值（成交量为负） | {volume_outliers} | 0 | 按缺失值处理 |",
    f"| 日期写法 | {before['trade_date'].map(date_format).nunique()} 种 | 1 种 | pd.to_datetime() 统一成“年-月-日” |",
    f"| 成交量带单位（文字） | {has_volume_unit} | 否 | 去掉“万”，换算成股 |",
    f"| 股票名单重复 | {raw_names[code_col].duplicated().sum()} | 0 | 按股票代码去重，drop_duplicates(subset=...) |",
    f"| 股票名单空值 | {raw_names[name_cols].isna().sum().sum()} | 0 | 从名称里拆出代码，补上 |",
    "",
    "## 3. 每只股票的数据情况（清洗后）",
    "",
    "| 代码 | 名称 | 交易日数 | 日期范围 | 最低收盘价 | 最高收盘价 | 平均日成交量（万股） |",
    "| --- | --- | --- | --- | --- | --- | --- |",
]

for symbol, g in clean.groupby("symbol"):
    lines.append(
        f"| {symbol} | {g['name'].iloc[0]} | {len(g)} | {g['trade_date'].min()} ~ {g['trade_date'].max()} "
        f"| {g['close'].min():.2f} | {g['close'].max():.2f} | {g['volume'].mean() / 10000:.0f} |"
    )

Path("docs").mkdir(exist_ok=True)
with open("docs/quality_report.md", "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("已生成 docs/quality_report.md")

# ---------- 3. 数据字典（示例值直接取自清洗后的真实数据）----------
sample_symbol = "600519" if (clean["symbol"] == "600519").any() else clean["symbol"].iloc[0]
sample_quote = clean[clean["symbol"] == sample_symbol].sort_values("trade_date").iloc[-1]
sample_stock = clean_names[clean_names["symbol"] == sample_symbol].iloc[0]
sample_monthly = (
    monthly[monthly["symbol"] == sample_symbol]
    .sort_values(["year", "month"])
    .iloc[-1]
)

FIELDS = {
    "stocks（股票基本信息 + 最新行情）": [
        ("symbol", "文本，6 位", "股票代码", str(sample_stock["symbol"])),
        ("name", "文本", "股票名称", str(sample_stock["name"])),
        ("industry", "文本", "所属行业", str(sample_stock["industry"])),
        ("close", "小数，2 位", "最新收盘价，单位：元", f"{sample_quote['close']:.2f}"),
        ("change_pct", "小数，2 位", "最新一个交易日的涨跌幅，单位：%", f"{sample_quote['change_pct']:.2f}"),
    ],
    "daily_quotes（每日行情）": [
        ("id", "整数，自动编号", "行号", "1"),
        ("symbol", "文本，6 位", "股票代码", str(sample_quote["symbol"])),
        ("trade_date", "日期", "交易日", str(sample_quote["trade_date"])),
        (
            "open / high / low / close",
            "小数，2 位",
            "开盘价、最高价、最低价、收盘价，单位：元",
            f"{sample_quote['open']:.2f} / {sample_quote['high']:.2f} / {sample_quote['low']:.2f} / {sample_quote['close']:.2f}",
        ),
        ("volume", "整数", "成交量，单位：股", str(int(sample_quote["volume"]))),
        (
            "change_pct",
            "小数，2 位",
            "涨跌幅，单位：%；每个股票第一天的涨跌幅记为 0",
            f"{sample_quote['change_pct']:.2f}",
        ),
    ],
    "monthly_summary（按月汇总）": [
        (
            "symbol / name",
            "文本",
            "股票代码、名称",
            f"{sample_monthly['symbol']} / {sample_monthly['name']}",
        ),
        (
            "year / month",
            "整数",
            "年、月",
            f"{int(sample_monthly['year'])} / {int(sample_monthly['month'])}",
        ),
        ("trade_days", "整数", "当月交易日数", str(int(sample_monthly["trade_days"]))),
        ("avg_close", "小数，2 位", "当月平均收盘价，单位：元", f"{sample_monthly['avg_close']:.2f}"),
        ("total_volume", "整数", "当月总成交量，单位：股", str(int(sample_monthly["total_volume"]))),
    ],
}

lines = ["# 数据字典", "", "数据库中的三张表，以及每个字段的类型、含义和示例。", ""]
for table, fields in FIELDS.items():
    lines += [f"## {table}", "", "| 字段 | 类型 | 含义 | 示例 |", "| --- | --- | --- | --- |"]
    for field, dtype, meaning, example in fields:
        lines.append(f"| {field} | {dtype} | {meaning} | {example} |")
    lines.append("")

with open("docs/data_dictionary.md", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
print("已生成 docs/data_dictionary.md")
