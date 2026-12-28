"""第 3 课时：清洗结果入库复核——把数据库里的数据读出来，与清洗结果逐项核对"""
import pandas as pd
from sqlalchemy import text

from database import engine


def read_sql(sql, params=None):
    """执行 SELECT 并返回 DataFrame。

    本机是 pandas 3 + SQLAlchemy 1.4，pd.read_sql 不识别 1.4 的 engine，
    这里直接用 SQLAlchemy 连接执行查询再转成 DataFrame，效果与 pd.read_sql 相同。
    """
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


clean = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})
clean = clean[["symbol", "trade_date", "open", "high", "low", "close", "volume", "change_pct"]]

# ---------- 1) 从数据库读回行情表（pd.read_sql：执行查询语句，结果直接是 DataFrame） ----------
sql = """
SELECT symbol, trade_date, open, high, low, close, volume, change_pct
FROM daily_quotes
ORDER BY symbol, trade_date
"""
db = read_sql(sql)

# ---------- 2) 行数与主键 ----------
print(f"清洗结果：{len(clean)} 行，数据库：{len(db)} 行")
print(f"主键重复：{db.duplicated(subset=['symbol', 'trade_date']).sum()} 行")

# ---------- 3) 逐行核对（两张表已按相同的顺序排列） ----------
db = db.reset_index(drop=True)
clean = clean.reset_index(drop=True)
db["trade_date"] = db["trade_date"].astype(str).str[:10]  # 日期统一成“年-月-日”的文字再比较
same_rows = len(db) == len(clean)
if same_rows:
    for col in ["symbol", "trade_date"]:
        print(f"{col} 一致：{(db[col] == clean[col]).all()}")
    for col in ["open", "high", "low", "close", "change_pct"]:
        diff = (db[col].astype(float) - clean[col]).abs()
        print(f"{col} 最大差值：{diff.max():.4f}")
    print(f"volume 完全一致：{(db['volume'].astype('int64') == clean['volume']).all()}")
else:
    print("行数不一致！先运行 python import_quotes.py --offline 重新入库")

# ---------- 4) 股票表的“最新行情”是否等于行情表的最后一天 ----------
latest = db.sort_values("trade_date").groupby("symbol").tail(1).set_index("symbol").sort_index()
stocks = read_sql("SELECT symbol, name, industry, close, change_pct FROM stocks").set_index("symbol").sort_index()
print(f"\nstocks 表：{len(stocks)} 行")
print(f"最新收盘价一致：{(stocks['close'].astype(float).round(2) == latest['close'].astype(float).round(2)).all()}")
print(f"最新涨跌幅一致：{(stocks['change_pct'].astype(float).round(2) == latest['change_pct'].astype(float).round(2)).all()}")

# ---------- 5) 带参数的查询：只读一只股票 ----------
sql = "SELECT trade_date, close FROM daily_quotes WHERE symbol = :symbol ORDER BY trade_date"
one = read_sql(sql, {"symbol": "600519"})

print("\n贵州茅台最近 3 个交易日：")
print(one.tail(3).to_string(index=False))
