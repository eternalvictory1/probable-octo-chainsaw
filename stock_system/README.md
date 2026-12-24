# stock_system —— 股票分析综合系统

本项目整合了 **Day 1（接口契约、参数校验、异常处理与完整 CRUD）** 与 **Day 2（MySQL 数据库、日线均线计算、前后端联调页面与 CSV 导入）** 的成果，作为后续迭代数据采集、机器学习与 Agent 的正式大项目底座。

## 目录结构

```text
stock_system/
├── database.py           # 数据库连接与建表（支持 .env / DB_URL）
├── main.py               # FastAPI 后端（完整 CRUD + 均线 + 市场统计 + 静态托管）
├── import_quotes.py      # 新浪日线采集、CSV 保存与入库
├── data/
│   └── *_daily.csv
├── docs/
│   └── api-contract.md   # 完整接口契约文档
├── static/               # 前端页面（HTML / CSS / JS）
│   ├── index.html
│   ├── detail.html
│   ├── css/style.css
│   └── js/{api.js, app.js, detail.js}
└── tests/
    └── test_api.py       # 12 项自动化接口验证脚本
```

## 行情来源

2026-12-24 通过 AKShare 1.20.94 的新浪财经公开日线接口 stock_zh_a_hist_sina 采集 8 只 A 股。价格为前复权（qfq），单位为元，成交量单位为股。每次请求最近 180 个自然日，原始 CSV 以 UTF-8 BOM 保存到 data/，按日期去重后取最近 120 个交易日入库。本次入库范围为 2026-07-01 至 2026-12-23，首日涨跌幅记为 0。

## 快速运行

在 `stock_system` 目录下执行：

```powershell
cd D:\probable-octo-chainsaw\stock_system

# 首次运行先安装依赖并导入日线
python -m pip install akshare pandas sqlalchemy pymysql fastapi uvicorn requests
python import_quotes.py

# 启动服务（默认连接 database.py 配置的 MySQL；也可用 $env:DB_URL="sqlite:///./stock.db" 临时测试）
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

访问地址：
- 前端首页：`http://127.0.0.1:8000/`
- 接口文档：`http://127.0.0.1:8000/docs`

原测试第 3 项固定查询模拟股 100001。纯真实行情库会在此项返回 404，验证真实行情时应改用 600519。原测试命令如下：

```powershell
cd D:\probable-octo-chainsaw\stock_system
python tests/test_api.py
```
