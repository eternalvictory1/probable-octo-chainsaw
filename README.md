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

| 姓名 | 学号 | 角色 | 主要负责 |
| :--- | :--- | :--- | :--- |
| **郭沅森** | `202542084029` | 组长 / 架构与全栈开发 | 整体架构设计、核心前后端开发、K 线与新闻情绪可视化、代码验收统筹 |
| **何东锴** | `202542084021` | 后端功能与数据工程 | 行情一键刷新、数据复核与特征数据集构建、金融词库整理与验证文档 |
| **王泽凯** | `202542084093` | 数据采集与行情缓存 | 开源行情接口接入、全市场股票名录搜索、按需同步与自选缓存管理 |
| **张国强** | `202542084044` | 数据清洗与模型工程 | 数据清洗内核、量价趋势参考模型、质量报告与联调修复 |

---

## 三、核心功能与数据口径

### 1. 已上线功能
- **全市场快捷搜索与自选/精选分栏**：首页顶部独立提供全市场 5,585 只沪深京 A 股离线毫秒联想搜索（兼容全角/半角与键盘上下选择），点击联想项自动拉取近 120 日行情入库并直达详情页，同时支持联想内一键点星加自选；行情看板按「★ 我的自选 / 🔥 热门精选 / 🕒 全部已收录」三栏标签清晰分离，临时股默认上限 30 只（环境变量 `MAX_TEMP_STOCKS`），超限按 LRU 自动淘汰，加入自选后免于淘汰。
- **行业快捷胶囊、排序与双主题看板**：行业筛选以横向胶囊呈现并与表格内行业标签双向同步，支持点击整行直达详情、涨跌幅/最近浏览排序切换、分页浏览、浅色/暗夜双主题无闪烁切换，以及首页「更新数据」一键刷新全部已收录股票最新日线与实时大盘指数。
- **大盘指数实时卡片**：首页顶部展示上证指数、深证成指、创业板指、沪深300 的实时点位、涨跌额与涨跌幅（红涨绿跌、双主题自适应），60 秒内存缓存 + 异常回退，不写入数据库；点「更新数据」成功后同步刷新。
- **个股详情、交互 K 线与实时新闻情感分析**：进页直出**利好指数、利空指数与综合情绪指数**；支持原生高分屏 **K 线图（含 MA5 / MA10 均线、成交量、十字准星与 10/30/60 日周期切换）与交易明细表一键互转与点击联动**；下方实时展示新浪财经公开个股新闻（默认精简 3 条可一键展开全部，支持按利好/中性/利空筛选，6 小时 MySQL 缓存 + 断网降级）。
- **市场统计与数据质量体系**：实时汇总市场涨跌平家数、平均/极值涨跌幅及各行业均值；配套完整 ETL 清洗流水线、8 项数据复核规则、库表/接口对账脚本与无未来泄露的 `train.csv` / `test.csv`。

- **技术趋势参考**：详情页用最近 30 条日线估算次日收盘高于当日的概率，至少需要 21 条有效日线。展示均线、量能、动量、RSI(6) 和时间回测指标。名录中的个股收录后可复用同一模型。
- **AI 智能诊股与右侧滑出助手（智谱 AI + Google Gemini）**：
  - 详情页内置紧凑的 **「✨ AI 智能诊股摘要」** 卡片，一键综合日线行情、11 项趋势模型、实时新闻情绪与大盘环境输出「技术面 / 消息面 / 风险提示」三栏速览结论；
  - 全站右下角常驻精致悬浮入口，点击从**屏幕右侧平滑滑出 AI 抽屉**（左看行情/K 线、右问 AI 互不遮挡）：首页自动聚焦大盘与自选股看板，详情页自动聚焦当前股票；
  - 纯在线 OpenAI 兼容接入（零本地模型部署），默认支持 **智谱 AI（`glm-4-flash-250414`）**，抽屉右上角点齿轮 `⚙️` 可随时切换 **Google Gemini** 或绑定自定义 API Key（仅存本机浏览器 `localStorage`，支持一键测速与恢复默认）。

### 2. 统一行情口径
- **数据源**：通过 AKShare 新浪财经公开日线接口 `stock_zh_a_hist_sina` 采集前复权（`qfq`）日线，价格单位为元，成交量单位为股（前端换算万手除以 `1,000,000`）。
- **120 日窗口规则**：8 只种子股原始 CSV（`data/*_daily.csv`）保留近 180 自然日完整交易日；Web 入库与离线 ETL 统一调用 `etl/quote_cleaner.py`，先基于全量原始数据算出真实涨跌幅，再截取每股最近 **120 个交易日**（少于 90 日拒绝入库），保证窗口首日涨跌幅真实且库表一致。

### 3. 后续完善方向
- **系统联调优化与验收答辩准备**：覆盖多股高频切换、双主题细节打磨与答辩材料整理。

---

## 四、项目目录结构

```text
.
├── README.md                           # 项目说明、分工、进度与使用手册（本文件）
├── .env.example                        # 本地环境变量模板（配置默认智谱 / Gemini API Key，不提交真实密钥）
├── database.py                         # 数据库自动建库建表与平滑升级（stocks / daily_quotes / refresh_log / stock_news）
├── main.py                             # FastAPI 后端服务（行情、自选、大盘指数、实时新闻、趋势模型与 AI 诊股/对话接口）
├── import_quotes.py                    # 新浪/腾讯行情采集、全市场名录更新、断网回退与 LRU 淘汰管理
├── agent.py                            # 在线 AI 诊股与侧边助手 Agent（智谱 AI + Google Gemini + 自定义兼容，多工具调用与降级）
├── etl/                                # 数据清洗、按月汇总与报告生成模块
│   ├── quote_cleaner.py                # Web 与离线 ETL 共用的日线清洗内核（先算涨跌幅再截最新 120 日）
│   ├── clean_pipeline.py               # 探查 / 清洗行情 / 清洗名单 / 按月汇总 / 安全写入 monthly_summary
│   └── build_report.py                 # 自动生成 docs/quality_report.md 与 docs/data_dictionary.md
├── ml/                                 # 数据复核、特征工程、建模数据集与实时情感分析模块
│   ├── quality_rules.py                # 8 条数据复核规则 + 涨跌停 / IQR 异常值检测
│   ├── review_and_check.py             # 全量复核、问题清单生成、数据库对账与接口对账
│   ├── features.py                     # 训练和推理共用的 11 项无量纲特征与次日标签
│   ├── trend_model.py                  # 时间回测、明确信号评估、模型选择与个股实时推理
│   ├── build_dataset.py                # 构建全量特征表与严格按日期无泄露切分的 train.csv / test.csv
│   └── sentiment.py                    # 新浪公开个股新闻实时抓取缓存与金融词典情感分析引擎
├── data/                               # 全市场名录 stock_catalog.csv、8 只种子股日线、raw/、clean/、model/、text/（词典与停用词）、issue_list.csv
├── docs/                               # 全部项目文档（接口契约、数据字典、质量报告、复核报告、功能验证截图）
├── static/                             # 双主题前端页面（HTML / CSS / JS + 原生高分屏 K 线组件 + AI 诊股卡与右侧滑出抽屉）
├── tests/                              # 单元测试与接口验证脚本
│   ├── test_api.py                     # 12 项自动化接口验证脚本
│   ├── test_catalog_sync.py            # 名录联想、按需同步、自选与 LRU 离线回归测试
│   ├── test_market_indices.py          # 大盘指数腾讯/新浪双源解析、容灾与缓存回归测试
│   ├── test_quote_cleaner.py           # 共用日线清洗内核单元测试
│   ├── test_trend_model.py             # 特征、时间切分、新股推理与接口回归测试
│   ├── test_sentiment.py               # 情感词典、否定/程度/疑问规则、新闻缓存与联动清理离线回归测试
│   └── test_agent.py                   # AI 诊股、侧边助手工具调用/降级、智谱/Gemini 路由与 SSRF 防护测试
└── assets/                             # README 展示图片资源
```

核心文档直达：
- 前后端接口契约：[docs/api-contract.md](./docs/api-contract.md)
- 数据库字段字典：[docs/data_dictionary.md](./docs/data_dictionary.md)
- 数据质量报告：[docs/quality_report.md](./docs/quality_report.md)
- 数据复核报告：[docs/review_report.md](./docs/review_report.md)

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
| **第二阶段** | 12.25 — 12.31 | ① 第 4–5 天：共用 120 日清洗内核、数据复核与无泄露 `train/test` 切分；<br>② **全市场股票按需扩展**（本地全量 A 股名录搜索 + 按需拉取 120 日行情落库缓存 + 临时股 LRU 淘汰与自选保护）；<br>③ **实时公开财经新闻情感分析、利好/利空指数快览与原生 K 线/明细互转可视化**；<br>④ 轻量趋势模型训练、推理接口与详情展示 | 质量/复核报告、全市场按需入库、交互 K 线、新闻情绪与技术趋势面板 | ✅ 已完成 |
| **第三阶段** | 01.04 — 01.08 | Agent 应用与股票项目整合实战（详情页 AI 诊股摘要 + 全站右侧滑出抽屉 + 智谱/Gemini 自助绑定） | 股票分析系统 + 在线 AI 诊股与侧边复盘助手 | ✅ 已完成 |
| **第四阶段** | 01.11 — 01.14 | 系统自主完善、多股场景压力联调优化与全链路测试 | 完整可运行项目与全套文档 | ⏳ 未开始 |
| **第五阶段** | 01.15 | 项目验收与现场答辩 | 答辩 PPT、现场演示与验收材料 | ⏳ 未开始 |

---

## 七、核心接口概览

核心遵循 RESTful 接口规范，详细字段定义与错误码见 [docs/api-contract.md](./docs/api-contract.md)：

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/stocks` | 获取股票列表（支持 `scope`、`sort`、`industry`、`keyword`、`only_default`、`order`、`page`、`page_size`） |
| `GET` | `/api/catalog/search` | 本地全市场 A 股名录联想检索（兼容全角/半角，标注已收录与自选状态） |
| `POST` | `/api/stocks/{symbol}/sync` | 按需从公开接口同步单只股票近 120 日行情入库（命中缓存不联网，超限自动 LRU 清理） |
| `PATCH` | `/api/stocks/{symbol}/watchlist` | 加入或取消常驻自选股（常驻股免于 LRU 淘汰） |
| `GET` | `/api/stocks/{symbol}` | 获取指定股票详情及最近 10–60 个交易日行情（含预读 `MA5` / `MA10`） |
| `GET` | `/api/stocks/{symbol}/trend` | 次日偏强概率、三档信号、量价依据与模型回测信息 |
| `GET` | `/api/stocks/{symbol}/sentiment` | 按股票代码实时拉取公开财经新闻并返回情感指数、关键词与明细（6 小时 MySQL 缓存） |
| `GET` | `/api/market/indices` | 获取上证指数、深证成指、创业板指、沪深300 实时行情（腾讯/新浪双源容灾、60 秒内存缓存） |
| `GET` | `/api/agent/config` | 获取 AI 助手支持的在线服务商（智谱 / Gemini / 自定义）与默认状态 |
| `POST` | `/api/agent/test` | 测试大模型 API Key 连通性与延迟 |
| `POST` | `/api/stocks/{symbol}/agent/diagnosis` | 生成个股结构化「AI 智能诊股」摘要卡（技术面 / 消息面 / 风险提示） |
| `POST` | `/api/agent/chat` | 全站侧边抽屉 AI 多轮对话（首页聚焦大盘自选，详情页聚焦当前个股） |
| `GET` | `/api/stats` | 获取市场整体统计数据（涨跌平家数、平均/极值涨跌幅及各行业汇总） |
| `POST` | `/api/stocks/refresh` | 一键刷新全部已收录股票最新日线（支持 `only_default=true` 仅刷自选，默认每日限成功一次） |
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
pip install pandas numpy scikit-learn joblib jieba fastapi httpx uvicorn requests beautifulsoup4 sqlalchemy pymysql akshare python-dotenv openai
```

### 3. 配置 AI 密钥（可选）与启动后端服务

如需开启服务端默认智谱 AI（免前端配置直接诊股与对话），可将根目录 `.env.example` 复制为 `.env` 并填入免费智谱 Key（也可跳过此步，启动后点击右下角「✨ AI 助手」→ 右上角齿轮 `⚙️` 绑定个人智谱或 Google Gemini 密钥）：

```bash
copy .env.example .env
# 编辑 .env，填入 ZHIPU_API_KEY=...
```

在项目根目录启动服务：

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

# 3. 数据复核、建模数据集构建与单股实时新闻情感调试
python ml/review_and_check.py --step all
python ml/build_dataset.py --demo-split
python ml/sentiment.py 600519

# 使用当前库内所有已收录股票的日线训练，服务启动后可查询个股
python ml/trend_model.py
curl.exe http://127.0.0.1:8000/api/stocks/600519/trend

# 4. 单元测试（内存 SQLite）与 12 项接口自动化验证（后者需先启动服务）
python -m unittest discover -s tests -v
python tests/test_api.py
```

训练直接读取 `daily_quotes`。11 项无量纲特征包括 5、10、20 日均线乖离率，MA5 相对 MA10 强弱，当日涨跌幅，5、10 日累计涨跌幅，5 日量比、5 日波动率、10 日收盘区间位置及 RSI(6)。特征只用当日和过去行情，次日收盘高于当日记为 1，持平或下跌记为 0。

按唯一交易日排序，前 80% 训练、后 20% 测试，剔除标签跨入测试期的训练行。在逻辑回归、随机森林和梯度提升树中，优先选择全量准确率不低于多数类基线且至少发出一次明确信号的候选，再按 AUC 择优。若均不满足，则按三者的 AUC 择优。基线可能低于 50%。测试集参与选模，指标仅用于历史比较，不能视作独立样本外验证。名录数量不代表实际训练覆盖面。

明确信号胜率只统计原始概率 ≥55% 或 ≤45% 的样本。括号中为明确信号数 / 测试总数。中性样本仍计入全量准确率和 AUC。没有明确信号时只展示全量指标。

模型与指标保存在本机 `data/model/trend_model.joblib`。首次有效查询时，若文件缺失、特征列表不匹配或缺少明确信号指标，服务会自动训练并原子替换文件。后续请求复用缓存。刷新日线只更新推理输入，重新训练请运行上述训练命令。更换 scikit-learn 版本后请重新训练。只加载可信源生成的模型。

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
