"""第 3 课时：接口查询复核——通过第二天的接口读取数据，与数据库核对

运行前先在 stock_system 目录启动系统：
    uvicorn main:app --reload --host 127.0.0.1 --port 8000
地址是 http://127.0.0.1:8000
"""
import pandas as pd
import requests
from sqlalchemy import text

from database import engine

BASE_URL = "http://127.0.0.1:8000"


def read_sql(sql, params=None):
    """执行 SELECT 并返回 DataFrame（兼容本机的 pandas 3 + SQLAlchemy 1.4，效果与 pd.read_sql 相同）"""
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def get_json(path, params=None):
    """调用接口，返回 JSON 里的 data 部分；接口不通或出错时直接报错"""
    resp = requests.get(BASE_URL + path, params=params, timeout=10)
    resp.raise_for_status()  # 状态码不是 2xx 时抛出异常
    body = resp.json()
    if body["code"] != 0:
        raise RuntimeError(f"接口返回失败：{body['message']}")
    return body["data"]


# ---------- 0) 先确认系统已启动 ----------
try:
    requests.get(BASE_URL + "/api/stats", timeout=3)
except requests.exceptions.ConnectionError:
    raise SystemExit("连接不上系统，请先在 stock_system 目录运行 uvicorn main:app --reload --host 127.0.0.1 --port 8000")

# ---------- 1) 数据库里的标准答案：每只股票最后一个交易日 ----------
sql = "SELECT symbol, trade_date, close FROM daily_quotes ORDER BY symbol, trade_date"
db = read_sql(sql)
latest = db.groupby("symbol").tail(1).set_index("symbol")

# ---------- 2) 列表接口：股票数量、每只股票的最新价 ----------
items = get_json("/api/stocks")["items"]
print(f"列表接口：{len(items)} 只股票；数据库：{len(latest)} 只")
for item in items:
    diff = abs(item["close"] - float(latest.loc[item["symbol"], "close"]))
    print(f" {item['symbol']} {item['name']} 最新价 {item['close']:.2f} 与数据库 相差 {diff:.2f}")

# ---------- 3) 详情接口：返回最近 10 个交易日，最后一天与数据库一致 ----------
history = get_json("/api/stocks/600519", params={"days": 10})["history"]
print(f"\n详情接口：贵州茅台最近 {len(history)} 个交易日")
print(f" 最后一天 {history[-1]['trade_date']} 收盘价 {history[-1]['close']:.2f}；"
      f"数据库最后一天 {latest.loc['600519', 'trade_date']} 收盘价 {float(latest.loc['600519', 'close']):.2f}")
print(f" 最后一天的 MA5：{history[-1]['ma5']}（接口算出）")

# ---------- 4) 统计接口：总数等于数据库里的股票数 ----------
stats = get_json("/api/stats")
print(f"\n统计接口：总数 {stats['total']}，上涨 {stats['up_count']}，下跌 {stats['down_count']}，平盘 {stats['flat_count']}")
print(f" 上涨 + 下跌 + 平盘 = {stats['up_count'] + stats['down_count'] + stats['flat_count']}")

# ---------- 5) 不存在的股票：应该返回 404 ----------
resp = requests.get(BASE_URL + "/api/stocks/999999", timeout=10)
print(f"\n查询不存在的股票 999999：状态码 {resp.status_code}")
