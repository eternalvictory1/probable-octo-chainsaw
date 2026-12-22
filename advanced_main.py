from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

app = FastAPI(title="股票分析系统接口（进阶）", version="1.0.0")


class StockIn(BaseModel):
    """规定新增股票时，对方发过来的 JSON 必须长什么样"""

    symbol: str = Field(..., min_length=6, max_length=6, description="6 位股票代码")
    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field("其他", min_length=1, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")

class StockUpdate(BaseModel):
    """修改股票时提交的数据模型：带校验规则"""

    name: str = Field(..., min_length=1, max_length=20, description="股票名称")
    industry: str = Field("其他", min_length=1, description="所属行业")
    close: float = Field(..., gt=0, description="最新价，必须大于 0")
    change_pct: float = Field(0, ge=-20, le=20, description="涨跌幅（%）")

# 模拟数据
stocks = [
    {"symbol": "100001", "name": "星河科技", "industry": "信息技术", "close": 25.80, "change_pct": 2.35},
    {"symbol": "100002", "name": "云海数据", "industry": "信息技术", "close": 63.40, "change_pct": -1.12},
    {"symbol": "100003", "name": "曜石新能", "industry": "新能源", "close": 18.75, "change_pct": 5.20},
]

# 查询接口
@app.get("/api/stocks")
def list_stocks(
    industry: str = None,   # 不传默认返回所有企业
    min_change_pct: float = Query(0, ge=-20, le=20, description="最低涨跌幅"),  # 查询参数设置合法范围
):
    result = [s for s in stocks if s["change_pct"] >= min_change_pct]  # 查看是否满足
    if industry:
        result = [s for s in result if s["industry"] == industry]
    return {"total": len(result), "items": result}

# 查单只股票窗口
@app.get("/api/stocks/{symbol}")
def get_stock(symbol: str):
    for s in stocks:
        if s["symbol"] == symbol:
            return s
    raise HTTPException(status_code=404, detail="股票不存在")


# 新建股票窗口
@app.post("/api/stocks", status_code=201)
def create_stock(stock: StockIn):
    if any(s["symbol"] == stock.symbol for s in stocks):
        raise HTTPException(status_code=409, detail="股票代码已存在")
    stocks.append(stock.model_dump())
    return stock.model_dump()

# 查找市场统计
@app.get("/api/stats")
def stats():
    if not stocks:
        return {"total": 0, "up_count": 0, "down_count": 0, "avg_change_pct": 0.0}
    pcts = [s["change_pct"] for s in stocks]
    return {
        "total": len(stocks),
        "up_count": sum(1 for p in pcts if p > 0),
        "down_count": sum(1 for p in pcts if p < 0),
        "avg_change_pct": round(sum(pcts) / len(pcts), 2),
    }


# 修改一只股票
@app.put("/api/stocks/{symbol}")
def update_stock(symbol: str, stock: StockUpdate):
    for s in stocks:
        if s["symbol"] == symbol:
            s.update(stock.model_dump())
            return s
    raise HTTPException(status_code=404, detail="股票不存在")


# 删除一只股票
@app.delete("/api/stocks/{symbol}")
def delete_stock(symbol: str):
    for i, s in enumerate(stocks):
        if s["symbol"] == symbol:
            deleted = stocks.pop(i)
            return {"detail": "删除成功", "deleted": deleted}
    raise HTTPException(status_code=404, detail="股票不存在")