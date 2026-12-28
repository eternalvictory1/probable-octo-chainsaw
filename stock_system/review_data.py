"""第 1 课时：全量数据复核与异常值处理——检查清洗结果能不能放心使用"""
import pandas as pd

from quality_rules import run_all_checks, find_outliers_limit, find_outliers_iqr

df = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})

# ---------- 1) 先看整体情况 ----------
print(f"行数：{len(df)}，股票数：{df['symbol'].nunique()}，"
      f"日期范围：{df['trade_date'].min()} 至 {df['trade_date'].max()}")
print("每只股票的行数：", df.groupby("symbol").size().unique().tolist())

# ---------- 2) 逐条规则复核 ----------
result = run_all_checks(df)
print("\n复核结果：")
print(result[["规则", "异常数", "说明", "结论"]].to_string(index=False))
print(f"未通过的规则：{(result['结论'] == '未通过').sum()} 条")

# ---------- 3) 异常值：两种判断方法 ----------
# 方法一：业务规则——涨跌幅超过涨跌幅限制
by_limit = find_outliers_limit(df)
print(f"\n方法一（超过涨跌幅限制）：{by_limit.sum()} 行")

# 方法二：四分位法——与同一只股票自己的其他交易日比较
by_iqr = find_outliers_iqr(df)
print(f"方法二（四分位法）：{by_iqr.sum()} 行")
cols = ["symbol", "trade_date", "close", "change_pct"]
print(df.loc[by_iqr, cols].sort_values("change_pct").to_string(index=False))

# ---------- 4) 处理决定：只做标记，不删除 ----------
# 这些大涨大跌是真实发生过的行情（可以在数据源上查证），不是录入错误，
# 所以保留，并加一列标记，供后面分析时参考。
df["is_outlier"] = by_limit | by_iqr
print(f"\n标记为异常值的行：{df['is_outlier'].sum()} 行（已保留，写入 is_outlier 列）")
print(df["is_outlier"].value_counts())
