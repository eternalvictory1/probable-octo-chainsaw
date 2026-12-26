import os
import re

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
    change_pct DECIMAL(6, 2) NOT NULL,
    UNIQUE (symbol, trade_date)
) {TABLE_OPTIONS}
"""

# 表 3：全库行情更新记录（首页「更新数据」按钮使用：记录每次刷新结果，用于“每天一次”限制）
CREATE_REFRESH_LOG_SQL = f"""
CREATE TABLE IF NOT EXISTS refresh_log (
    id INTEGER PRIMARY KEY {AUTO_INCREMENT},
    refreshed_at DATETIME NOT NULL,
    total INTEGER NOT NULL,
    success INTEGER NOT NULL,
    failed INTEGER NOT NULL,
    detail VARCHAR(2000) NOT NULL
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
    """自动确保数据库和表存在"""
    ensure_database_exists()
    with engine.begin() as conn:
        #1.执行建表 SQL
        #这是 SQLAlchemy 原生执行 DDL（建表语句）的写法，告诉 SQLAlchemy，里面是一段原生 SQL 字符串，不要当成 ORM 表达式解析，执行建表
        conn.execute(text(CREATE_STOCKS_SQL))
        conn.execute(text(CREATE_QUOTES_SQL))
        conn.execute(text(CREATE_REFRESH_LOG_SQL))


if __name__ == "__main__":
    init_db()
    print("数据库与表初始化完成")
