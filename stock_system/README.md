# stock_system —— 股票分析综合系统

本项目整合了 **Day 1（接口契约、参数校验与完整 CRUD）**、**Day 2（MySQL 数据库、日线均线计算与双主题前端页面）**、**Day 3（AKShare 真实行情采集与全库刷新）** 与 **Day 4（数据清洗流水线、按月汇总、质量报告与数据字典）** 的成果，作为后续迭代机器学习与 Agent 的正式项目底座。

## 目录结构

```text
stock_system/
├── database.py           # 数据库自动建库建表（stocks / daily_quotes / refresh_log）
├── main.py               # FastAPI 后端（完整 CRUD + 均线 + 市场统计 + 全库刷新 + 静态托管）
├── import_quotes.py      # 新浪前复权日线采集、CSV 保存、断网回退与幂等入库
├── etl/                  # 离线数据清洗、按月汇总与质量报告模块
│   ├── clean_pipeline.py # 探查 / 清洗行情 / 清洗名单 / 变换按月汇总 / 安全写入 monthly_summary
│   └── build_report.py   # 自动生成 docs/quality_report.md 与 docs/data_dictionary.md
├── data/                 # 正式 8 只真实股票日线 CSV + raw/ + clean/
├── docs/                 # 项目文档（接口契约、数据字典、质量报告、功能验证截图）
├── static/               # 前端页面（HTML / CSS / JS，浅色与暗夜看盘双主题）
└── tests/
    └── test_api.py       # 12 项自动化接口验证脚本
```

## 行情来源

通过 AKShare 的新浪财经公开日线接口 `stock_zh_a_hist_sina` 采集 8 只多行业 A 股（贵州茅台、五粮液、宁德时代、比亚迪、招商银行、中国平安、恒瑞医药、中兴通讯）。价格为前复权（`qfq`），单位为元，成交量单位为股（前端换算万手除以 `1,000,000`）。原始 CSV 以 `utf-8-sig` 保存在 `data/`，取近 180 天内的全部交易日（约 120 个）写入 `daily_quotes`，与 `data/clean/quotes_clean.csv` 的 8 只 × 124 个交易日保持一致。

## 快速运行

在 `stock_system` 目录下执行：

```powershell
cd stock_system

# 启动服务（自动建库建表；若表为空会自动从 data/*.csv 离线导入 8 只真实股票）
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

访问地址：
- 前端首页：`http://127.0.0.1:8000/`（右上角支持「更新数据」全库刷新与浅色/暗夜主题切换）
- 接口文档：`http://127.0.0.1:8000/docs`

常用脚本命令（均在 `stock_system` 目录下执行）：

```powershell
# 手动从新浪接口同步最新日线（断网时自动回退本地 CSV；加 --offline 可纯离线导入）
python import_quotes.py

# 运行数据清洗、按月汇总（仅更新 monthly_summary，不清空正式行情表）并重新生成报告
python etl/clean_pipeline.py
python etl/build_report.py

# 新开终端运行全量 12 项接口自动化验证
python tests/test_api.py
```
