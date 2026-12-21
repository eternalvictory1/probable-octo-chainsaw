from fastapi import FastAPI

app = FastAPI(title="股票分析系统接口", version="1.0.0")

stocks = [
    {"symbol": "100001", "name": "星河科技", "industry": "信息技术", "close": 25.80, "change_pct": 2.35},
    {"symbol": "100002", "name": "云海数据", "industry": "信息技术", "close": 63.40, "change_pct": -1.12},
    {"symbol": "100003", "name": "曜石新能", "industry": "新能源", "close": 18.75, "change_pct": 5.20},
    {"symbol": "100004", "name": "青岚医药", "industry": "医药生物", "close": 42.10, "change_pct": 0.65},
    {"symbol": "100005", "name": "麦禾食品", "industry": "消费", "close": 33.25, "change_pct": -0.84},
    {"symbol": "100006", "name": "恒信银行", "industry": "金融", "close": 11.60, "change_pct": 0.35},
]


@app.get("/api/stocks")
def list_stocks(industry: str = None):
    if industry:
        return [s for s in stocks if s["industry"] == industry]
    return stocks


@app.get("/api/stocks/{symbol}")
def get_stock(symbol: str):
    for s in stocks:
        if s["symbol"] == symbol:
            return s
    return {"detail": "股票不存在"}


@app.get("/api/stats")
def stats():
    pcts = [s["change_pct"] for s in stocks]
    return {
        "total": len(stocks),
        "up_count": sum(1 for p in pcts if p > 0),
        "down_count": sum(1 for p in pcts if p < 0),
        "avg_change_pct": round(sum(pcts) / len(pcts), 2),
    }
fxzcxc
cxzczx
#这是一个测试