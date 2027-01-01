import os
import re

from sqlalchemy import bindparam, create_engine, inspect, text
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

STOCK_POOL = [
    ("600519", "sh600519", "贵州茅台", "白酒"),
    ("000858", "sz000858", "五粮液", "白酒"),
    ("300750", "sz300750", "宁德时代", "新能源"),
    ("002594", "sz002594", "比亚迪", "汽车"),
    ("600036", "sh600036", "招商银行", "银行"),
    ("601318", "sh601318", "中国平安", "保险"),
    ("600276", "sh600276", "恒瑞医药", "医药生物"),
    ("000063", "sz000063", "中兴通讯", "信息技术"),
]

# 表 1：股票基本信息 + 最新行情
CREATE_STOCKS_SQL = f"""
CREATE TABLE IF NOT EXISTS stocks (
    symbol VARCHAR(6) PRIMARY KEY,
    name VARCHAR(20) NOT NULL,
    industry VARCHAR(20) NOT NULL,
    close DECIMAL(10, 2) NOT NULL,
    change_pct DECIMAL(6, 2) NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    last_viewed_at DATETIME NULL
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

# 表 3：自选行情更新记录（首页「更新数据」按钮使用：记录每次刷新结果，用于“每天一次”限制）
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

# 表 4：个股实时新闻与情感分析缓存表（按股票代码 6 小时有效，淘汰临时股时联动清理）
CREATE_NEWS_SQL = f"""
CREATE TABLE IF NOT EXISTS stock_news (
    id INTEGER PRIMARY KEY {AUTO_INCREMENT},
    symbol VARCHAR(6) NOT NULL,
    title VARCHAR(255) NOT NULL,
    pub_time VARCHAR(32) NOT NULL,
    source VARCHAR(40) NOT NULL,
    url VARCHAR(500) NOT NULL,
    sentiment_label VARCHAR(10) NOT NULL,
    sentiment_score DECIMAL(5, 2) NOT NULL,
    matched_words VARCHAR(255) NOT NULL DEFAULT '',
    fetched_at DATETIME NOT NULL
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

INSERT_NEWS_SQL = """
INSERT INTO stock_news
    (symbol, title, pub_time, source, url, sentiment_label, sentiment_score, matched_words, fetched_at)
VALUES
    (:symbol, :title, :pub_time, :source, :url, :sentiment_label, :sentiment_score, :matched_words, :fetched_at)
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
    from ml.live_archive import init_archive

    ensure_database_exists()
    with engine.begin() as conn:
        conn.execute(text(CREATE_STOCKS_SQL))
        columns = {col["name"] for col in inspect(conn).get_columns("stocks")}
        if "is_default" not in columns:
            conn.execute(text("ALTER TABLE stocks ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0"))
        if "last_viewed_at" not in columns:
            conn.execute(text("ALTER TABLE stocks ADD COLUMN last_viewed_at DATETIME NULL"))
        if not conn.execute(text("SELECT 1 FROM stocks WHERE is_default = 1 LIMIT 1")).scalar():
            conn.execute(
                text("UPDATE stocks SET is_default = 1 WHERE symbol IN :seeds")
                .bindparams(bindparam("seeds", expanding=True)),
                {"seeds": [item[0] for item in STOCK_POOL]},
            )
        conn.execute(text(CREATE_QUOTES_SQL))
        conn.execute(text(CREATE_REFRESH_LOG_SQL))
        conn.execute(text(CREATE_NEWS_SQL))
        init_archive(conn)


if __name__ == "__main__":
    init_db()
    print("数据库与表初始化完成")
