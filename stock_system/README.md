# stock_system —— 股票分析综合系统

本项目整合了 **Day 1（接口契约、参数校验与完整 CRUD）**、**Day 2（MySQL 数据库、日线均线计算与双主题前端页面）**、**Day 3（AKShare 真实行情采集与全库刷新）**、**Day 4（共用日线清洗内核、按月汇总、质量报告与数据字典）** 与 **Day 5（8 项数据复核规则、问题清单、特征工程与无泄露训练/测试集划分）** 的全部成果，作为后续迭代机器学习建模与 Agent 的正式项目底座。

## 目录结构

```text
stock_system/
├── database.py           # 数据库自动建库建表（stocks / daily_quotes / refresh_log）
├── main.py               # FastAPI 后端（CRUD、搜索、自选、均线、统计与静态托管）
├── import_quotes.py      # 新浪前复权日线采集、CSV 保存、断网回退与幂等入库
├── etl/                  # 数据清洗、按月汇总与质量报告模块
│   ├── quote_cleaner.py  # Web 与离线 ETL 共用的日线清洗内核（先算涨跌幅再截每股最新 120 日）
│   ├── clean_pipeline.py # 探查 / 清洗行情 / 清洗名单 / 变换按月汇总 / 安全写入 monthly_summary
│   └── build_report.py   # 自动生成 docs/quality_report.md 与 docs/data_dictionary.md
├── ml/                   # 数据复核、特征工程与建模数据集模块
│   ├── quality_rules.py  # 8 条数据复核规则 + 涨跌停/IQR 异常值检测
│   ├── review_and_check.py # 全量复核、问题清单生成、数据库对账与接口对账
│   ├── features.py       # 技术特征（ma5 / change_pct / volume_ratio / volatility_5）与次日标签
│   └── build_dataset.py  # 构建全量特征表与严格按日期无泄露切分的 train.csv / test.csv
├── data/                 # stock_catalog.csv、8 只种子股日线、raw/、clean/、model/、issue_list.csv
├── docs/                 # 全部项目文档（接口契约、数据字典、质量报告、复核报告、功能验证截图）
├── static/               # 前端页面（HTML / CSS / JS，浅色与暗夜双主题 + GET 重试防并发）
└── tests/
    ├── test_api.py           # 12 项自动化接口验证脚本
    ├── test_catalog_sync.py  # 名录、同步、自选与 LRU 离线回归测试
    └── test_quote_cleaner.py # 共用日线清洗内核单元测试（无需数据库）
```

## 行情来源与统一口径

1. **数据源**：通过 AKShare 的新浪财经公开日线接口 `stock_zh_a_hist_sina` 采集 8 只多行业 A 股（贵州茅台、五粮液、宁德时代、比亚迪、招商银行、中国平安、恒瑞医药、中兴通讯），前复权（`qfq`），价格单位为元，成交量单位为股（前端换算万手除以 `1,000,000`）。
2. **统一 120 日窗口规则**：`data/*_daily.csv` 保留近 180 自然日内的完整原始交易日（不截断）；Web 入库与离线 ETL 统一调用 `etl/quote_cleaner.py`，先基于全量原始数据计算每股真实涨跌幅，再截取每股最近 **120 个交易日** 写入 `daily_quotes` 与 `data/clean/quotes_clean.csv`，确保窗口首日涨跌幅真实且库表 100% 对齐。

## 全市场搜索与自选

首页默认只列出自选股，初始为 8 只种子股。切换到「全部已收录」可查看临时缓存股。顶部统计始终覆盖全部已收录股票。

1. 输入名称或代码片段，候选来自本地 `data/stock_catalog.csv`。名录可离线使用，输入时不会请求外部行情源。点击候选，或在列表没有结果时按回车精确匹配代码或唯一候选。
2. 首次获取时，系统调用一次 AKShare 新浪日线接口拉取近 180 个自然日的前复权行情。共用清洗内核先算涨跌幅，再保留最近 120 个交易日，少于 90 日则拒绝入库。非种子股直接写入数据库，不生成日线 CSV。未知行业仅尝试一次短超时查询，失败时保留「其他」。
3. 再次选中或进入详情会更新访问时间。临时股默认最多保留 30 只，超限按最近最少使用（LRU）顺序删除股票及其日线。启动服务前可设置环境变量 `MAX_TEMP_STOCKS` 调整容量。
4. 点击 ☆ 加入自选，常驻股不参与淘汰。点击 ★ 取消自选后重新计入临时容量。首页「更新数据」只刷新自选，详情页「刷新最新日线」可单独更新临时股。

仓库附带全市场名录。需要更新时，在 `stock_system` 目录运行 `python import_quotes.py --update-catalog`。命令批量获取沪深京 A 股代码和简称，回填 8 只种子股的行业，并原子替换 UTF-8-SIG 文件。服务按文件修改时间自动重载。如果文件缺失，仍可查询库内行情。

数据库对账按 `data/clean/quotes_clean.csv` 中的种子代码核对。基准训练集只使用当前自选股，临时搜索不会改变训练范围。

## 快速运行

在 `stock_system` 目录下执行：

```powershell
cd stock_system

# 启动服务（自动建库建表；若表为空会自动从 data/*.csv 离线导入 8 只真实股票）
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

访问地址：
- 前端首页：`http://127.0.0.1:8000/`（支持全市场搜索、自选刷新、涨跌幅排序与浅色/暗夜双主题）
- 接口文档：`http://127.0.0.1:8000/docs`

常用脚本与测试命令（均在 `stock_system` 目录下执行）：

```powershell
# 1. 手动同步日线（在线拉取，断网自动回退本地 CSV；加 --offline 纯离线导入）
python import_quotes.py
python import_quotes.py --offline

# 2. 数据清洗、按月汇总（仅更新 monthly_summary，不清空正式行情表）与报告生成
python etl/clean_pipeline.py
python etl/build_report.py

# 3. 第五天数据复核、数据库/接口对账与建模数据集构建
python ml/review_and_check.py --step all
python ml/build_dataset.py --demo-split

# 4. 单元测试（内存 SQLite）与 12 项接口自动化验证（需先启动服务）
python -m unittest discover -s tests -v
python tests/test_api.py
```
