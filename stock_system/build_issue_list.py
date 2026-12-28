"""第 2 课时：数据质量报告与问题清单

生成两个文件：
data/issue_list.csv   问题清单：每个问题一行，记录发现方法、严重程度、处理方式和状态
data/review_report.md 复核报告：规则通过情况 + 问题清单的汇总
"""
import pandas as pd

from quality_rules import run_all_checks, find_outliers_limit, find_outliers_iqr

df = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})

# ---------- 1) 规则复核结果 ----------
result = run_all_checks(df)
failed = result[result["结论"] == "未通过"]

# ---------- 2) 问题清单：程序能发现的问题 ----------
issues = []

# 未通过的规则，每条记一个问题
for _, row in failed.iterrows():
    issues.append({
        "问题": row["规则"],
        "位置": row["检查对象"],
        "发现方法": "复核规则",
        "严重程度": "高",
        "处理方式": "返回清洗步骤修正后重新入库",
        "状态": "待处理",
    })

# 异常值：超过涨跌幅限制的（数据错误）和四分位法找出的（需要人工判断）
for symbol, date, pct in df.loc[find_outliers_limit(df), ["symbol", "trade_date", "change_pct"]].itertuples(index=False):
    issues.append({
        "问题": f"涨跌幅 {pct}% 超过涨跌幅限制",
        "位置": f"{symbol} {date}",
        "发现方法": "业务规则",
        "严重程度": "高",
        "处理方式": "与数据源核对，确认是录入错误后修正",
        "状态": "待处理",
    })

names = pd.read_csv("data/clean/stocks_clean.csv", dtype={"symbol": str}).set_index("symbol")["name"]
outliers = df.loc[find_outliers_iqr(df)]
for symbol, date, pct in outliers[["symbol", "trade_date", "change_pct"]].itertuples(index=False):
    issues.append({
        "问题": f"涨跌幅 {pct}% 明显偏离该股票的平时水平",
        "位置": f"{names[symbol]}（{symbol}）{date}",
        "发现方法": "四分位法",
        "严重程度": "低",
        "处理方式": "已与数据源核对，是真实行情，保留并标记",
        "状态": "已处理",
    })

# 成交量为 0：第四天清洗时，缺失或为负的成交量会记成 0（本数据集未出现，代码保留）
zero_volume = df[df["volume"] == 0]
for symbol, date in zero_volume[["symbol", "trade_date"]].itertuples(index=False):
    issues.append({
        "问题": "成交量为 0（原始数据缺失或为负数，清洗时记为 0）",
        "位置": f"{names[symbol]}（{symbol}）{date}",
        "发现方法": "条件筛选",
        "严重程度": "中",
        "处理方式": "建模时保留，分析成交量时剔除这些行",
        "状态": "已处理",
    })

# ---------- 3) 问题清单：程序发现不了、由人工登记的问题 ----------
issues.append({
    "问题": "价格为前复权（qfq）口径，历史价格随分红送股调整，与交易所原始成交价不同",
    "位置": "全部 8 只股票，2026-06-29 至 2026-12-25",
    "发现方法": "人工核查（docs/quality_report.md）",
    "严重程度": "低",
    "处理方式": "保留：建模统一使用前复权价格，并在报告中说明",
    "状态": "已处理",
})

# ---------- 4) 保存 ----------
issue_list = pd.DataFrame(issues)
issue_list.insert(0, "编号", range(1, len(issue_list) + 1))
issue_list.to_csv("data/issue_list.csv", index=False, encoding="utf-8-sig")

print(f"问题清单：{len(issue_list)} 条，已保存 data/issue_list.csv")
print(issue_list[["编号", "问题", "严重程度", "状态"]].to_string(index=False))

# ---------- 5) 复核报告 ----------
lines = [
    "# 数据复核报告", "",
    "- 复核对象：`daily_quotes` 表的来源文件 `data/clean/quotes_clean.csv`",
    f"- 数据范围：{df['symbol'].nunique()} 只股票，{len(df)} 行，{df['trade_date'].min()} 至 {df['trade_date'].max()}",
    f"- 复核规则：{len(result)} 条，通过 {(result['结论'] == '通过').sum()} 条，未通过 {len(failed)} 条",
    "", "## 1. 规则复核结果", "", "| 规则 | 检查对象 | 异常数 | 说明 | 结论 |", "| --- | --- | --- | --- | --- |",
]
for _, row in result.iterrows():
    lines.append(f"| {row['规则']} | {row['检查对象']} | {row['异常数']} | {row['说明']} | {row['结论']} |")

lines += ["", "## 2. 问题清单汇总", "", "| 严重程度 | 问题数 | 已处理 | 待处理 |", "| --- | --- | --- | --- |"]
for level in ["高", "中", "低"]:
    part = issue_list[issue_list["严重程度"] == level]
    lines.append(f"| {level} | {len(part)} | {(part['状态'] == '已处理').sum()} | {(part['状态'] == '待处理').sum()} |")

lines += ["", f"完整清单见 `data/issue_list.csv`，共 {len(issue_list)} 条。", ""]

with open("data/review_report.md", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"复核报告：已保存 data/review_report.md（未通过的规则 {len(failed)} 条）")
