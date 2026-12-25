"""第 4 课时：数据变换——解析时间、排序、计算涨跌幅、合并表、拆分出年月、按月汇总"""
import pandas as pd

df = pd.read_csv("data/clean/quotes_basic.csv", dtype={"symbol": str})
stocks = pd.read_csv("data/clean/stocks_clean.csv", dtype={"symbol": str})

# 1) 时间解析：3 种写法不同的日期，统一成日期类型
df["trade_date"] = pd.to_datetime(df["trade_date"], format="mixed")
print("日期列的类型：", df["trade_date"].dtype)

# 2) 排序：先按股票，再按日期从早到晚
df = df.sort_values(["symbol", "trade_date"]).reset_index(drop=True)

# 3) 计算涨跌幅（%）：（今收 - 昨收）/ 昨收 × 100，每只股票各自计算；第一天没有“昨收”，记为 0
change = df.groupby("symbol")["close"].pct_change() * 100
df["change_pct"] = change.round(2).fillna(0)

# 4) 合并：行情表里只有代码，从股票名单里把名称、行业“查”过来（类似 SQL 的 JOIN）
df = df.merge(stocks[["symbol", "name", "industry"]], on="symbol", how="left")
print("合并后缺少名称的行：", df["name"].isna().sum())

# 5) 字段拆分：从日期里拆出年、月、星期几（day_of_week：0 代表星期一，6 代表星期日）
df["year"] = df["trade_date"].dt.year
df["month"] = df["trade_date"].dt.month
df["weekday"] = df["trade_date"].dt.day_of_week

# 6) 按月汇总：每只股票每月的交易日数、平均收盘价、总成交量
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

# 7) 保存：日期改回“年-月-日”的文字写法，数据库和 CSV 都用这种格式
df["trade_date"] = df["trade_date"].dt.strftime("%Y-%m-%d")
df.to_csv("data/clean/quotes_clean.csv", index=False, encoding="utf-8")
monthly.to_csv("data/clean/monthly_summary.csv", index=False, encoding="utf-8")

print(f"\n已保存 data/clean/quotes_clean.csv：{len(df)} 行")
print(
    df[["symbol", "name", "trade_date", "close", "change_pct", "month", "weekday"]].tail(
        5
    )
)
print(f"\n已保存 data/clean/monthly_summary.csv：{len(monthly)} 行")
print(monthly)
