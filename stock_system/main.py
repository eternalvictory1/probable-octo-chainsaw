from contextlib import asynccontextmanager
from decimal import Decimal
import os

from fastapi import FastAPI, HTTPException, Path, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import text

from database import engine, init_db
from import_quotes import seed_from_local_csvs

# `lifespan` 生命周期钩子：
# - 服务刚启动：调用 `init_db()`，确保数据库及 `stocks`、`daily_quotes` 表已创建；
#   如果表为空，则自动从本地 `data/*.csv` 离线导入真实行情（不联网，防限流）
# - `yield`：这里之后服务正常运行，处理请求
@asynccontextmanager
async def lifespan(app):
    init_db()
    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM stocks")).scalar()
    if count == 0:
        seed_from_local_csvs()
    yield


#创建 FastAPI 实例，设置文档标题、版本、生命周期函数
app = FastAPI(title="股票分析系统接口", version="1.0.0", lifespan=lifespan)

# 允许指定来源的前端页面跨域访问（例如 VS Code Live Server 的 5500 端口）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

#Pydantic 模型，给 `POST /api/stocks` 新增股票用
class StockIn(BaseModel):
    """新增股票时提交的数据"""
    symbol: str = Field(..., min_length=6, max_length=6, description="6 位股票代码")
    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field(..., min_length=1, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")


# Pydantic 模型，给 `PUT /api/stocks/{symbol}` 修改股票用（整合自 day1）
class StockUpdate(BaseModel):
    """修改股票时提交的数据"""
    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field("其他", min_length=1, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")

#和前端 `api.js` 约定好的统一返回体：
#code=0 代表业务成功，前端直接拿 `data`
def ok(data=None, message="success"):
    """统一的成功响应格式"""
    return {"code": 0, "message": message, "data": data}

#数据库取出的行对象转为字典；部分字段转 float，防止前端拿到字符串数字
def row_to_dict(row):
    """把查询结果的一行转成字典，并把小数转成 float"""
    item = dict(row._mapping)
    for key in ("open", "high", "low", "close", "change_pct"):
        if key in item:
            item[key] = float(item[key])
    return item

'''`GET /api/stocks`：股票列表 + 筛选 + 分页接口，对应 `app.js` 的 `loadStocks`。

- 动态拼接 `WHERE`：有行业就加行业条件，有关键词就模糊匹配名称 / 代码
- 先查总数（用来前端感知一共多少数据），再分页查询列表
- `LIMIT + OFFSET` 实现分页，按涨跌幅降序排序
- `with engine.connect()`：普通查询，事务自动提交'''
@app.get("/api/stocks")
def list_stocks(
    industry: str | None = None,
    keyword: str | None = None,
    order: str = Query("desc", pattern="^(asc|desc)$", description="涨跌幅排序：desc 从高到低 / asc 从低到高"),
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(10, ge=1, le=100, description="每页条数"),
):
    conditions = []   # WHERE 条件
    params = {}       # 条件对应的值

    if industry:
        conditions.append("industry = :industry")
        params["industry"] = industry
    if keyword:
        conditions.append("(name LIKE :keyword OR symbol LIKE :keyword)")
        params["keyword"] = f"%{keyword}%"

    where_sql = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    order_sql = "ASC" if order == "asc" else "DESC"

    sql_count = f"SELECT COUNT(*) FROM stocks{where_sql}"
    sql_items = f"SELECT * FROM stocks{where_sql} ORDER BY change_pct {order_sql} LIMIT :limit OFFSET :offset"
    query_params = {**params, "limit": page_size, "offset": (page - 1) * page_size}

    with engine.connect() as conn:
        total = conn.execute(text(sql_count), params).scalar()
        rows = conn.execute(text(sql_items), query_params).fetchall()

    return ok({
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [row_to_dict(r) for r in rows],
    })

'''`GET /api/stocks/{symbol}`：个股详情 + 历史行情，对应 `detail.js`。

- `symbol` 路径参数，校验 6 位；`days` 查询参数限制范围
- 先查股票基础信息，不存在抛出 404
- 历史行情先倒序取最新 `days` 条，再 `[::-1]` 反转，变成时间从早到晚，方便计算均线
- 循环计算 MA5、MA10：前面天数不够时赋值 `None`，前端展示 `-`'''
@app.get("/api/stocks/{symbol}")
def get_stock(
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
    days: int = Query(30, ge=10, le=60, description="返回最近几个交易日"),
):
    sql_stock = "SELECT * FROM stocks WHERE symbol = :symbol"
    # 先按日期从新到旧取出最近 days 天，再用 [::-1] 反转成从旧到新（算均线要用这个顺序）
    sql_history = """
        SELECT trade_date, open, high, low, close, volume, change_pct
        FROM daily_quotes
        WHERE symbol = :symbol
        ORDER BY trade_date DESC
        LIMIT :days
    """
    with engine.connect() as conn:
        stock = conn.execute(text(sql_stock), {"symbol": symbol}).fetchone()
        if stock is None:
            raise HTTPException(status_code=404, detail="股票不存在")
        rows = conn.execute(text(sql_history), {"symbol": symbol, "days": days}).fetchall()[::-1]

    # 计算移动平均线：MA5 = 最近 5 天收盘价的平均值，MA10 同理
    history = [row_to_dict(r) for r in rows]
    closes = [h["close"] for h in history]
    for i, h in enumerate(history):
        h["ma5"] = round(sum(closes[i - 4:i + 1]) / 5, 2) if i >= 4 else None
        h["ma10"] = round(sum(closes[i - 9:i + 1]) / 10, 2) if i >= 9 else None

    return ok({"stock": row_to_dict(stock), "history": history})

'''`GET /api/stats` 统计接口，对应 `app.js` 的 `loadStats`：

- 总数量、平均涨跌幅、最大最小涨跌幅
- 按行业分组统计
- 遍历全部涨跌幅，统计上涨、下跌、平盘数量
- 所有浮点数保留两位小数，返回给前端统计卡片'''
@app.get("/api/stats")
def stats():
    sql_total = """
        SELECT COUNT(*) AS total,
               IFNULL(AVG(change_pct), 0) AS avg_change_pct,
               IFNULL(MAX(change_pct), 0) AS max_change_pct,
               IFNULL(MIN(change_pct), 0) AS min_change_pct
        FROM stocks
    """
    sql_by_industry = """
        SELECT industry, COUNT(*) AS count, IFNULL(AVG(change_pct), 0) AS avg_change_pct
        FROM stocks
        GROUP BY industry
        ORDER BY avg_change_pct DESC
    """
    with engine.connect() as conn:
        total = dict(conn.execute(text(sql_total)).fetchone()._mapping)
        pcts = [float(r[0]) for r in conn.execute(text("SELECT change_pct FROM stocks")).fetchall()]
        by_industry = [dict(r._mapping) for r in conn.execute(text(sql_by_industry)).fetchall()]

    # 上涨 / 下跌 / 平盘家数
    total["up_count"] = sum(1 for p in pcts if p > 0)
    total["down_count"] = sum(1 for p in pcts if p < 0)
    total["flat_count"] = sum(1 for p in pcts if p == 0)

    for item in [total, *by_industry]:
        for key, value in list(item.items()):
            if isinstance(value, (float, Decimal)):
                item[key] = round(float(value), 2)
    return ok({**total, "by_industry": by_industry})

'''新增股票接口，`POST`：

- `engine.begin()`：开启事务，保证校验 + 插入原子性
- 先查重，存在就返回 409 冲突
- `stock.model_dump()`：把 Pydantic 对象转为字典，作为 SQL 参数'''
@app.post("/api/stocks", status_code=201)
def create_stock(stock: StockIn):
    sql_check = "SELECT COUNT(*) FROM stocks WHERE symbol = :symbol"
    sql_insert = """
        INSERT INTO stocks (symbol, name, industry, close, change_pct)
        VALUES (:symbol, :name, :industry, :close, :change_pct)
    """
    with engine.begin() as conn:
        count = conn.execute(text(sql_check), {"symbol": stock.symbol}).scalar()
        if count > 0:
            raise HTTPException(status_code=409, detail="股票代码已存在")
        conn.execute(text(sql_insert), stock.model_dump())

    return ok(stock.model_dump(), message="创建成功")


'''修改股票接口，`PUT`（整合自 day1 CRUD）：

- 路径参数校验 6 位股票代码，请求体使用 `StockUpdate` 校验
- 先检查股票是否存在，不存在返回 404
- 更新 `stocks` 表并返回更新后的股票信息'''
@app.put("/api/stocks/{symbol}")
def update_stock(
    stock: StockUpdate,
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
):
    sql_check = "SELECT COUNT(*) FROM stocks WHERE symbol = :symbol"
    sql_update = """
        UPDATE stocks
        SET name = :name, industry = :industry, close = :close, change_pct = :change_pct
        WHERE symbol = :symbol
    """
    with engine.begin() as conn:
        count = conn.execute(text(sql_check), {"symbol": symbol}).scalar()
        if count == 0:
            raise HTTPException(status_code=404, detail="股票不存在")
        params = {"symbol": symbol, **stock.model_dump()}
        conn.execute(text(sql_update), params)

    return ok(params, message="更新成功")


'''删除股票接口，`DELETE`（整合自 day1 CRUD）：

- 先查出原记录，不存在返回 404
- 在同一事务中删除 `daily_quotes` 中的关联行情及 `stocks` 记录'''
@app.delete("/api/stocks/{symbol}")
def delete_stock(
    symbol: str = Path(..., min_length=6, max_length=6, description="6 位股票代码"),
):
    sql_stock = "SELECT * FROM stocks WHERE symbol = :symbol"
    with engine.begin() as conn:
        row = conn.execute(text(sql_stock), {"symbol": symbol}).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="股票不存在")
        deleted = row_to_dict(row)
        conn.execute(text("DELETE FROM daily_quotes WHERE symbol = :symbol"), {"symbol": symbol})
        conn.execute(text("DELETE FROM stocks WHERE symbol = :symbol"), {"symbol": symbol})

    return ok(deleted, message="删除成功")


# 前端静态页面：必须写在所有 /api 路由之后，使用相对当前文件的路径更稳妥
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


#流程：启动服务 → `lifespan` 初始化数据库建表 → 访问 `http://127.0.0.1:8000` → 返回 `index.html` → `app.js` 调用 `/api/stats`、`/api/stocks` 渲染页面
# → 点详情跳转 `detail.html?symbol=xxx` → `detail.js` 请求 `/api/stocks/{symbol}` 拿到个股 + 历史行情、计算均线渲染表格。