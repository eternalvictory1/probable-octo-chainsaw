import os
import random
import re
from datetime import date, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
# CREATE DATABASE IF NOT EXISTS stock DEFAULT CHARSET utf8mb4 先创建库
# 默认连接 MySQL；也可通过 .env 或环境变量 DB_URL 覆盖（如 sqlite:///./stock.db）
DB_URL = os.environ.get(
    "DB_URL",
    "mysql+pymysql://root:123456@localhost:3306/stock?charset=utf8mb4",
)
# echo=True 会打印每次执行的 SQL，调试时可按需开启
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

#给多只股票生成连续 30 个交易日模拟 K 线
def make_quotes():
    """用固定随机种子生成 30 个交易日的模拟行情（跳过周末）"""
    random.seed(42)
    quotes = []
    for symbol, name, industry, base_price in STOCKS:
        day = date(2026, 11, 2)
        price = base_price
        for _ in range(30):
            #跳转到工作日
            while day.weekday() >= 5:          # 5、6 代表周六、周日
                day += timedelta(days=1)
            #price上一天的收盘价格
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


def ensure_database_exists():
    """如果连接的是 MySQL 且目标数据库不存在，则自动新建该数据库"""
    if not IS_MYSQL:
        return
    url = make_url(DB_URL)
    db_name = url.database
    if not db_name:
        return
    if not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
        raise ValueError(f"非法的数据库名称：{db_name}")

    # 去掉连接串里的数据库名，先连到 MySQL 服务本身再建库（SQLAlchemy 中 set(database="") 才会清空库名）
    server_url = url.set(database="")
    server_engine = create_engine(server_url, pool_pre_ping=True)
    try:
        with server_engine.begin() as conn:
            conn.execute(
                text(f"CREATE DATABASE IF NOT EXISTS `{db_name}` DEFAULT CHARSET utf8mb4")
            )
    finally:
        server_engine.dispose()


def init_db():
    """自动确保数据库和表存在；表里没有数据时插入模拟数据"""
    ensure_database_exists()
    with engine.begin() as conn:
        #1.执行建表 SQL
        #这是 SQLAlchemy 原生执行 DDL（建表语句）的写法，告诉 SQLAlchemy，里面是一段原生 SQL 字符串，不要当成 ORM 表达式解析，执行建表
        conn.execute(text(CREATE_STOCKS_SQL))
        conn.execute(text(CREATE_QUOTES_SQL))

        #2. 查询 stocks 表行数
        count = conn.execute(text("SELECT COUNT(*) FROM stocks")).scalar()
        #3.如果 stocks 是空的，才一次性灌入模拟行情 + 股票基础信息
        if count == 0:
            quotes = make_quotes()
            conn.execute(text(INSERT_QUOTE_SQL), quotes)
            #遍历股票列表，取该股票最后一根行情，写入 stocks 表
            for symbol, name, industry, _ in STOCKS:
                #列表推导式：遍历全部行情 `quotes`，筛选出和当前 `symbol` 相同的所有行情记录，得到该股票的所有 K 线列表，[-1]取列表最后一个元素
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
    print("✅ 建表 + 初始化模拟数据完成")