# 📈 股票分析系统（Stock Analysis System）

> 集美大学诚毅学院 2026–2027 学年数据科学与应用综合实训项目  
> **小组名称**：老实挣钱很枯燥吧 ｜ **实训周期**：`2026.12.21 — 2027.01.15`（共 19 个工作日）

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)
![scikit-learn](https://img.shields.io/badge/scikit--learn-ML-F7931E?logo=scikitlearn&logoColor=white)

<p align="center">
  <img src="./assets/kurumi-meme.jpg" alt="老实赚钱，很枯燥吧 - 福贺久留美" width="480" />
  <br />
  <sub><em>“老实赚钱，很枯燥吧” —— 出自《FX战士久留美》｜数据驱动，理性复盘，切忌上头 📈</em></sub>
</p>

## 一、项目简介

本项目以**股票分析系统**为实践主线，围绕「**前后端交互 → 数据采集 → 清洗入库 → 机器学习 → Agent 应用**」完整技术链条，构建集行情查询、全市场按需收录、技术指标可视化、新闻情绪分析、趋势预测与智能复盘问答于一体的数据分析应用。

- **所属院校**：集美大学诚毅学院
- **小组名称**：老实挣钱很枯燥吧
- **选题方向**：股票 —— 基于日线行情与财经新闻的个股分析

---

## 二、组员与分工

> **组名**：老实挣钱很枯燥吧

| 姓名 | 学号 | 角色 | 负责部分 | 关键产出 |
| :--- | :--- | :--- | :--- | :--- |
| **郭沅森** | `202542084029` | 组长 / 架构与全栈核心开发 | 整体架构与目录规范统筹、数据库底座与自动建库、FastAPI 核心接口、双主题前端视觉界面、实时财经新闻情感分析接入与全链路验收 | 核心底座（`main.py`、`database.py`、`static/`）、`ml/sentiment.py`、`docs/sentiment_report.md`、`docs/api-contract.md`、自动化测试与团队统筹 |
| **何东锴** | `202542084021` | 后端功能与建模数据工程 | 首页行情一键刷新前后端功能、第 5 天数据质量复核与特征工程、第 6 天中文分词与 TF-IDF 文本特征构建、功能验证文档 | `/api/stocks/refresh` 行情刷新与 `refresh_log`、`ml/` 复核与建模数据集（`train.csv`/`test.csv`）、文本特征（`segment_text.py`/`build_tfidf.py`/`data/text/`）、《功能验证运行截图.docx》 |
| **王泽凯** | `202542084093` | 开源行情接入与全市场扩股 | AKShare 新浪公开日线接口接入、8 只真实 A 股前复权采集入库、全市场 5,585 只 A 股名录按需搜索、行情缓存与自选股 LRU 保护 | `import_quotes.py`、`data/stock_catalog.csv`、8 只种子股 `data/*_daily.csv`、`/api/catalog/search` + `/sync` + `/watchlist` 与 `tests/test_catalog_sync.py` |
| **张国强** | `202542084044` | 数据清洗内核与质量加固 | 第 4 天数据清洗流水线与质量报告、共用日线清洗内核与单元测试、联调 Bug 修复（成交量单位/行业筛选/唯一约束/前端防并发重试） | `etl/quote_cleaner.py`、`etl/clean_pipeline.py`、`etl/build_report.py`、`tests/test_quote_cleaner.py`、`quality_report.md`、`data_dictionary.md` |

> 注：以上为当前已完成与在研分工，后续进入机器学习建模、可视化与 Agent 阶段将继续同步更新。

---

## 三、核心功能与数据口径

### 1. 已上线功能
- **全市场按需搜索与自选管理**：首页默认展示常驻自选股（初始 8 只多行业种子股），可切换「全部已收录」查看临时缓存股；搜索框基于本地 5,585 只沪深京 A 股名录 `data/stock_catalog.csv` 离线毫秒联想（兼容全角/半角与大小写），首次选中未收录个股时自动调用公开接口拉取近 120 日行情写入 MySQL（不写临时 CSV），再次查询秒级命中缓存；临时股默认上限 30 只（可通过环境变量 `MAX_TEMP_STOCKS` 调整），超限按最近最少使用（LRU）顺序自动清理，点选 ☆ 加入常驻自选后免于淘汰。
- **列表筛选、排序与双主题看板**：支持按行业筛选（动态同步库内行业，支持直接点击列表行业标签快捷筛选与取消）、关键词搜索、涨跌幅升降序点击切换、分页浏览、浅色/暗夜双主题无闪烁切换，以及首页「更新数据」一键刷新自选股最新日线。
- **个股详情、均线与实时新闻情感分析**：展示个股基本信息、最近 30 个交易日行情、预读补齐首日的 `MA5` / `MA10` 均线，支持详情页加入/取消自选与单股刷新；同时按股票代码实时拉取新浪财经公开个股新闻（6 小时 MySQL 缓存 + 断网降级旧缓存），经金融情感词典与否定词翻转引擎计算 0–100 情绪指数、利好/中性/利空占比、高频热词与单条关键词依据，直接可视化呈现。
- **市场统计与数据质量体系**：实时汇总市场涨跌平家数、平均/极值涨跌幅及各行业均值；配套完整 ETL 清洗流水线、8 项数据复核规则、库表/接口对账脚本与无未来泄露的 `train.csv` / `test.csv`。

### 2. 统一行情口径
- **数据源**：通过 AKShare 新浪财经公开日线接口 `stock_zh_a_hist_sina` 采集前复权（`qfq`）日线，价格单位为元，成交量单位为股（前端换算万手除以 `1,000,000`）。
- **120 日窗口规则**：8 只种子股原始 CSV（`data/*_daily.csv`）保留近 180 自然日完整交易日；Web 入库与离线 ETL 统一调用 `etl/quote_cleaner.py`，先基于全量原始数据算出真实涨跌幅，再截取每股最近 **120 个交易日**（少于 90 日拒绝入库），保证窗口首日涨跌幅真实且库表一致。

### 3. 后续计划功能
- **走势图表与技术趋势参考**：详情页接入 ECharts K 线/均线/成交量交互图表，并补充无量纲技术趋势参考模型与评估报告。
- **个股复盘问答助手（Agent）**：结合个股历史行情、实时新闻情绪与技术信号，以自然语言回答用户复盘提问并给出数据依据。

---

## 四、项目目录结构

```text
.
├── README.md                           # 项目说明、分工、进度与使用手册（本文件）
├── database.py                         # 数据库自动建库建表与平滑升级（stocks / daily_quotes / refresh_log / stock_news）
├── main.py                             # FastAPI 后端服务（CRUD、全市场联想、按需同步、自选、实时新闻情绪、均线与静态托管）
├── import_quotes.py                    # 新浪前复权日线采集、全市场名录更新、断网回退与 LRU 淘汰管理
├── etl/                                # 数据清洗、按月汇总与报告生成模块
│   ├── quote_cleaner.py                # Web 与离线 ETL 共用的日线清洗内核（先算涨跌幅再截最新 120 日）
│   ├── clean_pipeline.py               # 探查 / 清洗行情 / 清洗名单 / 按月汇总 / 安全写入 monthly_summary
│   └── build_report.py                 # 自动生成 docs/quality_report.md 与 docs/data_dictionary.md
├── ml/                                 # 数据复核、特征工程、建模数据集与实时情感分析模块
│   ├── quality_rules.py                # 8 条数据复核规则 + 涨跌停 / IQR 异常值检测
│   ├── review_and_check.py             # 全量复核、问题清单生成、数据库对账与接口对账
│   ├── features.py                     # 技术特征（ma5 / change_pct / volume_ratio / volatility_5）与次日标签
│   ├── build_dataset.py                # 构建全量特征表与严格按日期无泄露切分的 train.csv / test.csv
│   ├── segment_text.py                 # jieba 分词、自定义金融词库加载与去停用词（支持安全导入复用）
│   ├── build_tfidf.py                  # 构建评论 TF-IDF 稀疏特征矩阵、词表与向量化转换器
│   └── sentiment.py                    # 新浪公开个股新闻实时抓取缓存、金融词典情感打分与离线模型对比评估
├── data/                               # 全市场名录 stock_catalog.csv、8 只种子股日线、raw/、clean/、model/、text/、issue_list.csv
├── docs/                               # 全部项目文档（接口契约、数据字典、质量/复核/情感评估报告、功能验证截图）
├── static/                             # 双主题前端页面（HTML / CSS / JS + GET 重试与竞态锁）
├── tests/                              # 单元测试与接口验证脚本
│   ├── test_api.py                     # 12 项自动化接口验证脚本
│   ├── test_catalog_sync.py            # 名录联想、按需同步、自选与 LRU 离线回归测试
│   ├── test_quote_cleaner.py           # 共用日线清洗内核单元测试
│   └── test_sentiment.py               # 情感词典、否定翻转、新闻缓存与联动清理离线回归测试
└── assets/                             # README 展示图片资源
```

核心文档直达：
- 前后端接口契约：[docs/api-contract.md](./docs/api-contract.md)
- 数据库字段字典：[docs/data_dictionary.md](./docs/data_dictionary.md)
- 数据质量报告：[docs/quality_report.md](./docs/quality_report.md)
- 数据复核报告：[docs/review_report.md](./docs/review_report.md)
- 情感分析评估报告：[docs/sentiment_report.md](./docs/sentiment_report.md)

---

## 五、技术栈

| 模块 | 主要技术 / 工具 |
| :--- | :--- |
| **后端服务** | Python 3.10 以上、FastAPI、Uvicorn、Pydantic、SQLAlchemy |
| **前端页面** | HTML5、CSS3、JavaScript（`fetch` 前后端分离联调） |
| **数据采集与处理** | Requests、BeautifulSoup4、AKShare（/ BaoStock）、Pandas、NumPy |
| **数据存储** | MySQL 8.0、PyMySQL、Navicat |
| **机器学习与 NLP** | scikit-learn、jieba |
| **智能应用** | LLM Agent（个股复盘助手） |
| **协同与版本控制** | Git、GitHub |

---

## 六、项目进度安排

| 阶段 | 时间 | 主要内容 | 阶段交付物 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| **第一阶段** | 12.21 — 12.24 | 立项分工、环境搭建、前后端交互、8 只真实 A 股采集入库与一键刷新 | `README.md`、接口契约、可运行页面 + 接口 + MySQL 真实行情 | ✅ 已完成 |
| **第二阶段** | 12.25 — 12.31 | ① 第 4–5 天：共用 120 日清洗内核、数据复核与无泄露 `train/test` 切分；<br>② **全市场股票按需扩展**（本地全量 A 股名录搜索 + 按需拉取 120 日行情落库缓存 + 临时股 LRU 淘汰与自选保护）；<br>③ **第 6–7 天：中文分词、TF-IDF、情感分析模型对比与实时公开财经新闻情绪接入详情页**；<br>④ 前端 K 线/均线图表与技术趋势参考补充 | 质量/复核/情感评估报告、全市场按需入库与实时新闻情绪分析界面 | 🔄 进行中（已完成①②③，待补充④） |
| **第三阶段** | 01.04 — 01.08 | Agent 应用与股票项目整合实战（支持对任意已收录个股进行行情+情绪+预测复盘） | 股票分析系统 + 个股复盘 Agent 助手 | ⏳ 未开始 |
| **第四阶段** | 01.11 — 01.14 | 系统自主完善、多股场景压力联调优化与全链路测试 | 完整可运行项目与全套文档 | ⏳ 未开始 |
| **第五阶段** | 01.15 | 项目验收与现场答辩 | 答辩 PPT、现场演示与验收材料 | ⏳ 未开始 |

---

## 七、核心接口概览

核心遵循 RESTful 接口规范，详细字段定义与错误码见 [docs/api-contract.md](./docs/api-contract.md)：

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/stocks` | 获取股票列表（支持 `industry`、`keyword`、`only_default`、`order`、`page`、`page_size`） |
| `GET` | `/api/catalog/search` | 本地全市场 A 股名录联想检索（兼容全角/半角，标注已收录与自选状态） |
| `POST` | `/api/stocks/{symbol}/sync` | 按需从公开接口同步单只股票近 120 日行情入库（命中缓存不联网，超限自动 LRU 清理） |
| `PATCH` | `/api/stocks/{symbol}/watchlist` | 加入或取消常驻自选股（常驻股免于 LRU 淘汰） |
| `GET` | `/api/stocks/{symbol}` | 获取指定股票详情及最近 10–60 个交易日行情（含预读 `MA5` / `MA10`） |
| `GET` | `/api/stocks/{symbol}/sentiment` | 按股票代码实时拉取公开财经新闻并返回情感指数、关键词与明细（6 小时 MySQL 缓存） |
| `GET` | `/api/stats` | 获取市场整体统计数据（涨跌平家数、平均/极值涨跌幅及各行业汇总） |
| `POST` | `/api/stocks/refresh` | 一键刷新常驻自选股最新日线（默认每日限成功一次） |
| `POST` / `PUT` / `DELETE` | `/api/stocks` | 股票记录完整增删改接口（Pydantic 参数校验与冲突处理） |

---

## 八、快速开始与常用命令

### 1. 环境准备

- 安装 **Python 3.10 以上**及 **MySQL 8.0**
- 克隆本仓库并进入项目根目录：

```bash
git clone https://github.com/eternalvictory1/probable-octo-chainsaw.git
cd probable-octo-chainsaw
```

### 2. 创建虚拟环境并安装依赖

```bash
# 创建并激活虚拟环境（Windows）
python -m venv .venv
.venv\Scripts\activate

# 安装依赖
pip install pandas numpy scikit-learn jieba fastapi uvicorn requests beautifulsoup4 sqlalchemy pymysql akshare python-dotenv openai
```

### 3. 启动后端服务

在项目根目录直接运行：

```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

> 服务启动时会自动检测并创建 `stock` 数据库及核心表（老表自动补列平滑升级）；若股票表为空会自动从本地 `data/*_daily.csv` 离线导入 8 只种子股。

启动成功后访问：
- 前端行情看板：`http://127.0.0.1:8000/`
- 交互式接口文档（Swagger UI）：`http://127.0.0.1:8000/docs`

### 4. 常用脚本与测试命令

以下命令均在项目根目录执行：

```bash
# 1. 同步 8 只种子股日线（断网自动回退本地 CSV；加 --offline 纯离线导入；加 --update-catalog 更新全市场名录）
python import_quotes.py
python import_quotes.py --offline
python import_quotes.py --update-catalog

# 2. 数据清洗、按月汇总（仅更新 monthly_summary，不清空正式行情表）与报告生成
python etl/clean_pipeline.py
python etl/build_report.py

# 3. 第五至七天数据复核、建模数据集、TF-IDF 与情感分析对比评估
python ml/review_and_check.py --step all
python ml/build_dataset.py --demo-split
python ml/segment_text.py
python ml/build_tfidf.py
python ml/sentiment.py --report

# 4. 单元测试（内存 SQLite）与 12 项接口自动化验证（后者需先启动服务）
python -m unittest discover -s tests -v
python tests/test_api.py
```

---

## 九、数据来源与合规说明

1. **数据来源**：本项目真实行情与资讯数据来源于 **AKShare**（及 **BaoStock / Tushare** 等开源公开财经接口）所提供的公开日线行情与公开财经新闻。
2. **合规承诺**：
   - 仅采集公开、合法的数据，严格遵守目标站点 `robots.txt` 协议并控制请求频率；
   - 不采集、不存储任何个人隐私或敏感信息，所有对外展示内容严格脱敏；
   - 本项目所有数据、预测模型及 Agent 回答仅用于**高校课程实训与学习研究**，不构成任何投资建议；
   - 引用第三方开源库均注明来源，核心业务代码由小组成员独立完成。

---

## 十、团队协作规范

- **每日站会**：每天 5 分钟同步进度（昨天完成了什么、今天做什么、卡点在哪里）。
- **契约先行**：前后端对齐 [docs/api-contract.md](./docs/api-contract.md) 后并行开发，减少联调返工。
- **Git 提交**：每日至少提交一次代码，Commit 信息清晰描述改动内容。
