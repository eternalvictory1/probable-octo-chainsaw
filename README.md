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

本项目以**股票分析系统**为实践主线，围绕「**前后端交互 → 数据采集 → 清洗入库 → 机器学习 → Agent 应用**」完整技术链条，构建集行情查询、技术指标可视化、新闻情绪分析、趋势预测与智能复盘问答于一体的数据分析应用。

- **所属院校**：集美大学诚毅学院
- **小组名称**：老实挣钱很枯燥吧
- **选题方向**：股票 —— 基于日线行情与财经新闻的个股分析

---

## 二、组员与分工

> **组名**：老实挣钱很枯燥吧

| 姓名 | 学号 | 角色 | 负责部分 | 关键产出 |
| :--- | :--- | :--- | :--- | :--- |
| **郭沅森** | `202542084029` | 组长 / 架构与全栈核心开发 | 整体架构与目录规范统筹、数据库底座与自动建库、FastAPI 核心接口、双主题前端视觉界面、分支整合与回归验收 | `stock_system/` 核心底座（`main.py`、`database.py`、`static/`）、接口契约 `docs/api-contract.md`、自动化测试与团队统筹方案 |
| **何东锴** | `202542084021` | 后端功能与建模数据工程 | 首页全库行情一键刷新前后端功能、第 5 天数据质量复核与特征工程、训练/测试集时间切分、功能验证文档 | `/api/stocks/refresh` 全库刷新与 `refresh_log`、`ml/` 复核与特征数据集（`train.csv`/`test.csv`/`review_report.md`）、《功能验证运行截图.docx》 |
| **王泽凯** | `202542084093` | 开源行情接入与全市场扩股 | AKShare 新浪公开日线接口接入、8 只真实 A 股前复权采集入库、全市场 5,585 只 A 股名录按需搜索、行情缓存与自选股 LRU 保护 | `import_quotes.py`、`data/stock_catalog.csv`、8 只种子股 `data/*_daily.csv`、`/api/catalog/search` + `/sync` + `/watchlist` 与 `tests/test_catalog_sync.py` |
| **张国强** | `202542084044` | 数据清洗内核与质量加固 | 第 4 天数据清洗流水线与质量报告、共用日线清洗内核与单元测试、联调 Bug 修复（成交量单位/行业筛选/唯一约束/前端防并发重试） | `etl/quote_cleaner.py`、`etl/clean_pipeline.py`、`etl/build_report.py`、`tests/test_quote_cleaner.py`、`quality_report.md`、`data_dictionary.md` |

> 注：以上为当前已完成与在研分工，后续进入机器学习建模、可视化与 Agent 阶段将继续同步更新。

---

## 三、计划功能

1. **股票列表与全市场按需收录**：默认展示多行业精选自选股，支持按行业筛选、关键词搜索、涨跌幅排序与分页；已接入**本地 5,585 只 A 股全量名录毫秒联想 + 按需调公开 API 拉取近 120 日行情入库缓存 + 临时股 LRU 自动淘汰与一键自选保护**（同花顺/东方财富模式），突破初始 8 只股票限制，为后续数据分析与复盘提供任意标的。
2. **个股详情**：展示个股基本信息、最近 30 个交易日日线行情，以及 `MA5` / `MA10` 均线（预读补齐首日均线）与走势图表。
3. **市场统计**：汇总市场股票总数、上涨/下跌/平盘家数、平均涨跌幅及各行业分组统计，并驱动首页行业筛选动态更新。
4. **数据分析与建模**：
   - 基于公开财经新闻的中文分词（`jieba`）与情感分析，构建个股情绪指数；
   - 基于历史行情与技术指标的回归/分类趋势预测模型及评估报告（支持对任意已收录个股进行分析）。
5. **个股复盘问答助手（Agent）**：结合个股历史行情、新闻情绪与模型预测结果，以自然语言形式回答用户复盘提问并给出依据。

---

## 四、技术栈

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

## 五、项目进度安排

| 阶段 | 时间 | 主要内容 | 阶段交付物 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| **第一阶段** | 12.21 — 12.24 | 立项分工、环境搭建、前后端交互、8 只真实 A 股采集入库与一键刷新 | `README.md`、接口契约、可运行页面 + 接口 + MySQL 真实行情 | ✅ 已完成 |
| **第二阶段** | 12.25 — 12.31 | ① 第 4–5 天：共用 120 日清洗内核、数据复核与无泄露 `train/test` 切分；<br>② **全市场股票按需扩展**（本地全量 A 股名录搜索 + 按需拉取 120 日行情落库缓存 + 临时股 LRU 淘汰与自选保护，突破 8 只股限制）；<br>③ 机器学习趋势预测、财经新闻情感分析与可视化 | 质量/复核报告、全市场按需入库能力、情感分析模型 + 趋势预测模型 + 评估报告 | 🔄 进行中（已完成①②，待推进③） |
| **第三阶段** | 01.04 — 01.08 | Agent 应用与股票项目整合实战（支持对任意已收录个股进行行情+情绪+预测复盘） | 股票分析系统 + 个股复盘 Agent 助手 | ⏳ 未开始 |
| **第四阶段** | 01.11 — 01.14 | 系统自主完善、多股场景压力联调优化与全链路测试 | 完整可运行项目与全套文档 | ⏳ 未开始 |
| **第五阶段** | 01.15 | 项目验收与现场答辩 | 答辩 PPT、现场演示与验收材料 | ⏳ 未开始 |

---

## 六、核心接口概览

核心遵循 RESTful 接口规范，详细字段定义见 `docs/api-contract.md`：

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/stocks` | 获取股票列表（支持 `industry`、`keyword`、`only_default`、`order`、`page`、`page_size`） |
| `GET` | `/api/catalog/search` | 本地全市场 A 股名录联想检索（标注已收录与自选状态） |
| `POST` | `/api/stocks/{symbol}/sync` | 按需从公开接口同步单只股票近 120 日行情入库（命中缓存不联网，超限自动 LRU 清理） |
| `PATCH` | `/api/stocks/{symbol}/watchlist` | 加入或取消常驻自选股（常驻股免于 LRU 淘汰） |
| `GET` | `/api/stocks/{symbol}` | 获取指定股票详情及历史行情数据（6 位字符串代码） |
| `GET` | `/api/stats` | 获取市场整体统计数据（上涨/下跌家数、平均涨跌幅等） |
| `POST` | `/api/stocks` | 新增股票记录（Pydantic 参数校验与重复代码冲突处理） |

---

## 七、快速开始

### 1. 环境准备

- 安装 **Python 3.10 以上**及 **MySQL 8.0**
- 克隆本仓库并进入项目目录：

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
# 或使用依赖清单安装
# pip install -r requirements.txt
```

### 3. 启动后端服务

```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

启动成功后可在浏览器访问：
- 交互式接口文档（Swagger UI）：`http://127.0.0.1:8000/docs`
- 股票列表接口：`http://127.0.0.1:8000/api/stocks`
- 市场统计接口：`http://127.0.0.1:8000/api/stats`

---

## 八、数据来源与合规说明

1. **数据来源**：本项目真实行情与资讯数据来源于 **AKShare**（及 **BaoStock / Tushare** 等开源公开财经接口）所提供的公开日线行情与公开财经新闻。
2. **模拟数据说明**：第一阶段（接口设计与页面联调初期）采用教学编造的模拟数据，不对应任何真实上市公司或真实交易行情。
3. **合规承诺**：
   - 仅采集公开、合法的数据，严格遵守目标站点 `robots.txt` 协议并控制请求频率；
   - 不采集、不存储任何个人隐私或敏感信息，所有对外展示内容严格脱敏；
   - 本项目所有数据、预测模型及 Agent 回答仅用于**高校课程实训与学习研究**，不构成任何投资建议；
   - 引用第三方开源库均注明来源，核心业务代码由小组成员独立完成。

---

## 九、团队协作规范

- **每日站会**：每天 5 分钟同步进度（昨天完成了什么、今天做什么、卡点在哪里）。
- **契约先行**：前后端对齐 `docs/api-contract.md` 后并行开发，减少联调返工。
- **Git 提交**：每日至少提交一次代码，Commit 信息清晰描述改动内容。
