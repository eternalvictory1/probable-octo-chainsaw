# stock_system —— 股票分析综合系统

本项目整合了 **Day 1（接口契约、参数校验、异常处理与完整 CRUD）** 与 **Day 2（MySQL 数据库、日线均线计算、前后端联调页面与 CSV 导入）** 的成果，作为后续迭代数据采集、机器学习与 Agent 的正式大项目底座。

## 目录结构

```text
stock_system/
├── database.py           # 数据库连接、建表与模拟数据初始化（支持 .env / DB_URL）
├── main.py               # FastAPI 后端（完整 CRUD + 均线 + 市场统计 + 静态托管）
├── import_quotes.py      # CSV 真实日线导入脚本（示例：600519 贵州茅台）
├── data/
│   └── sh600519_daily.csv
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

## 快速运行

在 `stock_system` 目录下执行：

```powershell
cd d:\实训\stock_system

# （可选）导入贵州茅台真实日线数据
python import_quotes.py

# 启动服务（默认连接 database.py 配置的 MySQL；也可用 $env:DB_URL="sqlite:///./stock.db" 临时测试）
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

访问地址：
- 前端首页：`http://127.0.0.1:8000/`
- 接口文档：`http://127.0.0.1:8000/docs`

新开一个终端运行全量接口验证：

```powershell
cd d:\实训\stock_system
python tests/test_api.py
```
