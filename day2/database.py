import os
import random
from datetime import date, timedelta

from sqlalchemy import create_engine, text


DB_URL = os.environ.get(
    "DB_URL",
    "mysql+pymysql://root:123456@localhost:3306/stock?charset=utf8mb4",
)

# echo=True 会打印每次执行的 SQL，调试时很有用
engine = create_engine(DB_URL, echo=False, pool_pre_ping=True)

IS_MYSQL = DB_URL.startswith("mysql")
TABLE_OPTIONS = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" if IS_MYSQL else ""
AUTO_INCREMENT = "AUTO_INCREMENT" if IS_MYSQL else "AUTOINCREMENT"

# 表 1：股票基本信息 + 最新行情
CREATE_STOCKS_SQL = f"""
CREATE TABLE IF NOT EXISTS stocks (
    symbol VARCHAR(6) PRIMARY KEY,
    name VARCHAR(20) NOT NULL,
    industry VARCHAR(20) NOT NULL,
    close DECIMAL(10, 2) NOT NULL,
    change_pct DECIMAL(6, 2) NOT NULL
) {TABLE_OPTIONS}
"""

# 表 2：每日行情（每个交易日一行）
CREATE_QUOTES_SQL = f"""
CREATE TABLE IF NOT EXISTS daily_quotes (
    id INTEGER PRIMARY KEY {AUTO_INCREMENT},
    symbol VARCHAR(6) NOT NULL,
    trade_date DATE NOT NULL,
    open DECIMAL(10, 2) NOT NULL,
    high DECIMAL(10, 2) NOT NULL,
    low DECIMAL(10, 2) NOT NULL,
    close DECIMAL(10, 2) NOT NULL,
    volume BIGINT NOT NULL,
    change_pct DECIMAL(6, 2) NOT NULL
) {TABLE_OPTIONS}
"""

INSERT_STOCK_SQL = """
INSERT INTO stocks (symbol, name, industry, close, change_pct)
VALUES (:symbol, :name, :industry, :close, :change_pct)
"""

INSERT_QUOTE_SQL = """
INSERT INTO daily_quotes
    (symbol, trade_date, open, high, low, close, volume, change_pct)
VALUES
    (:symbol, :trade_date, :open, :high, :low, :close, :volume, :change_pct)
"""

# 教学用模拟数据：代码、名称、价格均为虚构，不是真实行情
STOCKS = [
    ("100001", "星河科技", "信息技术", 25.00),
    ("100002", "云海数据", "信息技术", 63.00),
    ("100003", "曜石新能", "新能源", 18.00),
    ("100004", "青岚医药", "医药生物", 42.00),
    ("100005", "麦禾食品", "消费", 33.00),
    ("100006", "恒信银行", "金融", 11.50),
]


def make_quotes():
    """用固定随机种子生成 30 个交易日的模拟行情（跳过周末）"""
    random.seed(42)
    quotes = []
    for symbol, name, industry, base_price in STOCKS:
        day = date(2026, 11, 2)
        price = base_price
        for _ in range(30):
            while day.weekday() >= 5:  # 5、6 代表周六、周日
                day += timedelta(days=1)
            open_price = round(price, 2)
            change_pct = round(random.uniform(-4, 4), 2)
            close = round(open_price * (1 + change_pct / 100), 2)
            high = round(max(open_price, close) * (1 + random.uniform(0, 0.01)), 2)
            low = round(min(open_price, close) * (1 - random.uniform(0, 0.01)), 2)

            quotes.append({
                "symbol": symbol,
                "trade_date": day.isoformat(),
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
                "volume": random.randint(1_000_000, 50_000_000),
                "change_pct": change_pct,
            })
            price = close
            day += timedelta(days=1)
    return quotes


def init_db():
    """建表；表里没有数据时插入模拟数据"""
    with engine.begin() as conn:
        conn.execute(text(CREATE_STOCKS_SQL))
        conn.execute(text(CREATE_QUOTES_SQL))

        count = conn.execute(text("SELECT COUNT(*) FROM stocks")).scalar()
        if count == 0:
            quotes = make_quotes()
            conn.execute(text(INSERT_QUOTE_SQL), quotes)
            for symbol, name, industry, _ in STOCKS:
                last = [q for q in quotes if q["symbol"] == symbol][-1]
                conn.execute(text(INSERT_STOCK_SQL), {
                    "symbol": symbol,
                    "name": name,
                    "industry": industry,
                    "close": last["close"],
                    "change_pct": last["change_pct"],
                })
if __name__ == "__main__":
    init_db()
    print("建表并写入模拟数据成功！")