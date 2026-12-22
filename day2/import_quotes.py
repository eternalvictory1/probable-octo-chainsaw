"""把采集到的日线行情（CSV）写入数据库，供第二天的接口和页面使用

本文件放在第二天的项目目录里（与 database.py 同级），
CSV 文件放在该目录的 data/ 文件夹下。
"""
import pandas as pd
from sqlalchemy import text

from database import engine, init_db

SYMBOL = "600519"                        # 写入数据库用的 6 位股票代码
NAME, INDUSTRY = "贵州茅台", "白酒"       # 这个数据源不提供名称和行业，由我们自己填写
CSV_PATH = "data/sh600519_daily.csv"     # fetch_stocks_akshare.py 保存的文件

init_db()      # 建表（表已存在时不会重复建）；表里没有数据时会写入第二天的模拟数据

df = pd.read_csv(CSV_PATH)

# 1) 换成自己数据库里的字段名（数据源的列名是英文）
df = df.rename(columns={"date": "trade_date"})

# 2) 数据源没有"涨跌幅"，自己算：涨跌幅 =（今收 - 昨收）/ 昨收 × 100
df["change_pct"] = (df["close"].pct_change() * 100).round(2)
df["change_pct"] = df["change_pct"].fillna(0)      # 第一天没有"昨收"，记为 0

# 3) 整理成与表字段一致的记录
df["symbol"] = SYMBOL
columns = ["symbol", "trade_date", "open", "high", "low", "close", "volume", "change_pct"]
quotes = df[columns].to_dict("records")
for q in quotes:
    q["volume"] = int(q["volume"])

last = quotes[-1]
with engine.begin() as conn:
    # 先删掉这只股票原有的行情，保证重复运行不会产生重复数据
    conn.execute(text("DELETE FROM daily_quotes WHERE symbol = :symbol"), {"symbol": SYMBOL})
    conn.execute(text("""
        INSERT INTO daily_quotes (symbol, trade_date, open, high, low, close, volume, change_pct)
        VALUES (:symbol, :trade_date, :open, :high, :low, :close, :volume, :change_pct)
    """), quotes)

    # 股票基本信息：已存在就更新，不存在就新增
    params = {"symbol": SYMBOL, "name": NAME, "industry": INDUSTRY,
              "close": float(last["close"]), "change_pct": float(last["change_pct"])}
    exists = conn.execute(text("SELECT COUNT(*) FROM stocks WHERE symbol = :symbol"),
                          {"symbol": SYMBOL}).scalar()
    if exists:
        conn.execute(text("""
            UPDATE stocks SET name = :name, industry = :industry, close = :close, change_pct = :change_pct
            WHERE symbol = :symbol
        """), params)
    else:
        conn.execute(text("""
            INSERT INTO stocks (symbol, name, industry, close, change_pct)
            VALUES (:symbol, :name, :industry, :close, :change_pct)
        """), params)

print(f"已写入 {len(quotes)} 个交易日的行情：{NAME}（{SYMBOL}），最新价 {last['close']}")