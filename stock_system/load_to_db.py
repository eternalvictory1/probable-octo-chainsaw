import pandas as pd
from sqlalchemy import text

from database import engine, init_db

init_db()  # 建表（表已存在时不会重复建）；表里没有数据时会写入第二天的模拟数据

stocks = pd.read_csv("data/clean/stocks_clean.csv", dtype={"symbol": str})
quotes = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})
monthly = pd.read_csv("data/clean/monthly_summary.csv", dtype={"symbol": str})

# 只保留与表字段一致的列，顺序也保持一致
quotes = quotes[
    ["symbol", "trade_date", "open", "high", "low", "close", "volume", "change_pct"]
]

# 股票表需要“最新行情”：取每只股票最后一个交易日的收盘价和涨跌幅
latest = quotes.sort_values("trade_date").groupby("symbol").tail(1)
stocks = stocks.merge(latest[["symbol", "close", "change_pct"]], on="symbol")

# ---------- 1) to_sql 自动建表：monthly_summary 表不存在时，按 DataFrame 的列和类型创建 ----------
#     if_exists="replace"：表已存在就删掉重建。适合这种可以随时重新生成的汇总表
monthly.to_sql("monthly_summary", engine, if_exists="replace", index=False)
print(f"monthly_summary：写入 {len(monthly)} 行")

# ---------- 2) 写入已有的表：stocks、daily_quotes ----------
#     这两张表在第二天用 CREATE TABLE 建好了，有主键和合适的字段类型。
#     如果对它们用 if_exists="replace"，表会被删掉重建，主键等设置都会丢失，
#     所以这里先删除旧数据，再用 if_exists="append" 追加。
with engine.begin() as conn:  # begin()：下面的操作要么全部成功，要么全部撤销
    old_stocks = conn.execute(text("SELECT COUNT(*) FROM stocks")).scalar()
    old_quotes = conn.execute(text("SELECT COUNT(*) FROM daily_quotes")).scalar()
    conn.execute(text("DELETE FROM daily_quotes"))  # 先删子表（行情），再删主表（股票）
    conn.execute(text("DELETE FROM stocks"))
    print(f"删除旧数据：stocks {old_stocks} 行，daily_quotes {old_quotes} 行")

    stocks.to_sql("stocks", conn, if_exists="append", index=False)
    quotes.to_sql(
        "daily_quotes",
        conn,
        if_exists="append",
        index=False,
        chunksize=100,
        method="multi",
    )

# ---------- 3) 检查结果 ----------
with engine.connect() as conn:
    for table in ["stocks", "daily_quotes", "monthly_summary"]:
        n = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
        print(f"{table}：现在有 {n} 行")
