# 股票分析系统接口契约（API Contract）

> 适用于股票分析系统综合项目（覆盖行情列表、全市场按需搜索与自选管理、详情均线与完整 CRUD）  
> **基础地址**：`http://127.0.0.1:8000`  
> **成功响应统一格式**：
> ```json
> {
>   "code": 0,
>   "message": "success",
>   "data": {}
> }
> ```
> **错误响应格式**：HTTP 状态码 `404 / 409 / 422 / 429 / 502` + `{"detail": "..."}`，FastAPI 参数校验错误的 `detail` 为数组。

---

## 1. 获取股票列表

- **请求方法**：`GET`
- **请求路径**：`/api/stocks`
- **请求参数（Query）**：

| 参数名 | 类型 | 是否必填 | 说明 | 示例 |
| :--- | :--- | :--- | :--- | :--- |
| `industry` | 字符串 | 否 | 按行业精确筛选，不传表示全部 | `信息技术` |
| `keyword` | 字符串 | 否 | 按股票名称或代码模糊搜索 | `科技` |
| `only_default` | 布尔 | 否 | 兼容旧参数：默认 `false`，当未传 `scope` 且为 `true` 时等同 `scope=watchlist` | `true` |
| `scope` | 字符串 | 否 | 分组视图：`watchlist`（我的自选）/ `featured`（热门精选 8 股）/ `recent`（全部已收录）/ `all`（默认全部） | `featured` |
| `sort` | 字符串 | 否 | 排序方式：`change_pct`（按涨跌幅，默认）或 `recent`（按最近浏览时间倒序） | `recent` |
| `order` | 字符串 | 否 | 按涨跌幅排序方向：`desc`（从高到低，默认）或 `asc`（从低到高） | `asc` |
| `page` | 整数 | 否 | 页码，从 `1` 开始，默认 `1` | `1` |
| `page_size` | 整数 | 否 | 每页条数，默认 `10`，范围 `1–100` | `10` |

- **响应字段（`200 OK`，位于 `data` 内）**：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `total` | 整数 | 符合条件的股票总数 |
| `page` | 整数 | 当前页码 |
| `page_size` | 整数 | 每页条数 |
| `items` | 数组 | 股票列表，按 `change_pct` 降序或升序排列（同涨跌幅按 `symbol` 升序稳定排序） |
| `items[].symbol` | 字符串 | 6 位股票代码（保留前导零） |
| `items[].name` | 字符串 | 股票名称 |
| `items[].industry` | 字符串 | 所属行业 |
| `items[].close` | 数字 | 最新收盘价 |
| `items[].change_pct` | 数字 | 涨跌幅（%） |
| `items[].is_default` | 布尔 | 是否为常驻自选股 |
| `items[].last_viewed_at` | 字符串或 `null` | 最近访问时间，格式为 `YYYY-MM-DD HH:MM:SS` |

- **错误响应**：`422` 参数校验失败（如 `page=0`）

---

## 2. 获取个股详情与历史行情

- **请求方法**：`GET`
- **请求路径**：`/api/stocks/{symbol}`
- **路径与查询参数**：

| 参数名 | 位置 | 类型 | 是否必填 | 说明 | 示例 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `symbol` | Path | 字符串 | 是 | 6 位股票代码 | `600519` |
| `days` | Query | 整数 | 否 | 返回最近交易日数，默认 `30`，范围 `10–60` | `30` |

- **响应字段（`200 OK`，位于 `data` 内）**：
  - `stock` 与列表单项字段相同。详情查询成功时更新 `last_viewed_at`。
  - `history`：按交易日**从旧到新**排列的日线数组，每项包含 `trade_date`、`open`、`high`、`low`、`close`、`volume`、`change_pct`、`ma5`、`ma10`（后端会额外预读最多 9 个前置交易日计算均线，仅在库内总历史不足 5/10 日时返回 `null`）
- **错误响应**：
  - `404` `{"detail": "股票不存在"}`
  - `422` 参数不合法（如代码非 6 位或 `days` 超出范围）

---

## 3. 获取市场统计

- **请求方法**：`GET`
- **请求路径**：`/api/stats`
- **响应字段（`200 OK`，位于 `data` 内）**：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `total` | 整数 | 股票总数 |
| `watchlist_count` | 整数 | 常驻自选股总数（`is_default = 1`） |
| `featured_count` | 整数 | 热门精选种子股当前已收录数量 |
| `up_count` | 整数 | 上涨家数（`change_pct > 0`） |
| `down_count` | 整数 | 下跌家数（`change_pct < 0`） |
| `flat_count` | 整数 | 平盘家数（`change_pct == 0`） |
| `avg_change_pct` | 数字 | 平均涨跌幅（%） |
| `max_change_pct` | 数字 | 最大涨跌幅（%） |
| `min_change_pct` | 数字 | 最小涨跌幅（%） |
| `by_industry` | 数组 | 各行业分组统计（`industry`、`count`、`avg_change_pct`） |

---

## 4. 新增股票（Create）

- **请求方法**：`POST`
- **请求路径**：`/api/stocks`
- **请求体（JSON）**：

| 字段 | 类型 | 是否必填 | 校验规则 |
| :--- | :--- | :--- | :--- |
| `symbol` | 字符串 | 是 | 长度必须为 6 |
| `name` | 字符串 | 是 | 长度 `1–20` |
| `industry` | 字符串 | 是 | 非空字符串 |
| `close` | 数字 | 是 | 必须 `> 0` |
| `change_pct` | 数字 | 否 | 默认 `0`，范围 `-20` 到 `20` |

- **成功响应**：`201 Created`，`{"code": 0, "message": "创建成功", "data": {...}}`
- **错误响应**：`409` `{"detail": "股票代码已存在"}`；`422` 参数校验失败

---

## 5. 修改股票（Update）

- **请求方法**：`PUT`
- **请求路径**：`/api/stocks/{symbol}`
- **请求体（JSON）**：`name`、`industry`、`close`、`change_pct`（校验规则同新增）
- **成功响应**：`200 OK`，`{"code": 0, "message": "更新成功", "data": {...}}`
- **错误响应**：`404` `{"detail": "股票不存在"}`；`422` 参数校验失败

---

## 6. 删除股票（Delete）

- **请求方法**：`DELETE`
- **请求路径**：`/api/stocks/{symbol}`
- **说明**：同步删除 `stocks` 表记录及 `daily_quotes` 中关联日线行情。
- **成功响应**：`200 OK`，`{"code": 0, "message": "删除成功", "data": {...}}`
- **错误响应**：`404` `{"detail": "股票不存在"}`；`422` 代码长度非 6 位

---

## 7. 更新自选行情（首页「更新数据」按钮）

- **请求方法**：`POST`
- **请求路径**：`/api/stocks/refresh`
- **请求体**：无
- **查询参数（Query）**：

| 参数名 | 类型 | 是否必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `force` | 布尔 | 否 | 默认 `false`；传 `true` 可忽略“今天已更新过”的限制强制重跑，仅接口调试 / 验收演示用 |
| `only_default` | 布尔 | 否 | 默认 `false` 刷新全部已收录股票；传 `true` 时仅刷新常驻自选股 |

- **行为说明**：
  - 默认刷新全部已收录股票（自选股优先，不修改每只股的自选状态与 `last_viewed_at` 浏览顺序）。仅原始 8 只种子股保存日线 CSV。
  - 逐只调用新浪日线接口（与 `import_quotes.py` 共用 `etl/quote_cleaner.py` 清洗内核，先计算真实涨跌幅再截取每股最近 120 个交易日），每次请求间隔 1 秒；
  - 单只失败不会中断整批，失败原因见 `results[].error`，只使用在线最新行情（不把旧 CSV 回退当成功）。
- **成功响应（`200 OK`，位于 `data` 内）**：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `total` | 整数 | 本次参与更新的股票总数 |
| `success` | 整数 | 成功只数 |
| `failed` | 整数 | 失败只数 |
| `results` | 数组 | 每只股票的明细：`symbol`、`name`、`ok`（`true`/`false`）、成功时 `days`（入库交易日数）、失败时 `error`（原因） |
| `latest_date` | 字符串 | 更新后 `daily_quotes` 表中最新的交易日（`YYYY-MM-DD`） |
| `refreshed_at` | 字符串 | 本次更新完成时间（`YYYY-MM-DD HH:MM:SS`） |

- **错误响应**：
  - `409` `{"detail": "正在更新中，请勿重复点击"}`（上一次更新尚未结束）
  - `429` `{"detail": "今日已更新过（HH:MM），请勿重复点击，明天再试"}`（当天已全部成功更新过一次，且未传 `force=true`）
  - `404` `{"detail": "暂无已收录股票可更新"}`（传 `only_default=true` 且无自选股时为 `{"detail": "暂无自选股可更新"}`）

---

## 8. 查询更新状态

- **请求方法**：`GET`
- **请求路径**：`/api/stocks/refresh/status`
- **响应字段（`200 OK`，位于 `data` 内）**：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `last` | 对象 / `null` | 最近一次更新记录：`refreshed_at`、`total`、`success`、`failed`；从未更新过为 `null` |
| `last_updated_today` | 布尔 | 今天是否已有一次全部成功的更新 |
| `last_updated_at` | 字符串 / `null` | 今天那次成功更新的完成时间 |
| `data_latest_date` | 字符串 / `null` | 当前数据库里最新行情的交易日（`daily_quotes` 的 `MAX(trade_date)`，如 `2026-12-25`）；从未导入数据时为 `null` |
| `running` | 布尔 | 当前是否有更新任务正在进行 |
| `can_refresh` | 布尔 | 现在能否点击「更新数据」（今天没成功过且不在更新中） |

## 9. 本地全市场联想

`GET /api/catalog/search?q=平安&limit=8`

`q` 默认为空，去掉首尾空白后为空或名录文件缺失时返回空数组。`limit` 默认为 8，范围 1–20。只读取本地名录并批量查询数据库，兼容全角/半角字符并忽略大小写。依次优先匹配完整代码、代码前缀、完整名称、名称前缀、名称包含和代码包含，同级按代码升序。

`data` 为候选数组，每项包含六位字符串 `symbol`、`name`、`industry`、是否已收录 `in_db` 和是否自选 `is_default`。后两项为布尔值，行业优先显示已入库的已知值。

## 10. 按需获取单股行情

`POST /api/stocks/{symbol}/sync?force=false`，无需请求体。`symbol` 为六位 A 股代码，`force` 默认为 `false`。同一进程按股票代码串行同步。

| 场景 | `data.stock` | `data.synced` | `data.days` | `data.evicted` |
| --- | --- | --- | --- | --- |
| 已收录且未强制刷新 | 更新访问时间后的股票对象 | `false` | `null` | `[]` |
| 首次获取或强制刷新 | 入库后的股票对象 | `true` | 实际写入的交易日数，90–120 | 本次按 LRU 淘汰的代码数组 |

命中缓存时不联网。首次获取或 `force=true` 时拉取近 180 个自然日的新浪前复权日线，不回退到旧 CSV。新股初始为临时股，刷新保留已有自选状态。超出临时容量（默认 30 只）时连同日线清理最久未访问的临时股。

代码非法、行情为空或不足 90 个交易日返回 `422`。名录和数据库均未收录时返回 `404`，提示「名录中未找到该股票代码」。网络或限流错误返回 `502`。同步后该股已被移出缓存时返回 `409`。

## 11. 加入或取消自选

`PATCH /api/stocks/{symbol}/watchlist`，JSON 请求体为 `{"is_default": true}` 或 `{"is_default": false}`。

成功返回 `200`，`data` 为更新自选状态和访问时间后的股票对象。加入自选后免于淘汰，取消后立即检查临时缓存容量。股票不存在返回 `404`，参数错误返回 `422`。

---

## 12. 实时财经新闻与情感分析

- **请求方法**：`GET`
- **请求路径**：`/api/stocks/{symbol}/sentiment`
- **路径与查询参数**：

| 参数名 | 位置 | 类型 | 是否必填 | 说明 | 示例 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `symbol` | Path | 字符串 | 是 | 已收录的 6 位股票代码 | `600519` |
| `refresh` | Query | 布尔 | 否 | 默认 `false`；传 `true` 忽略 6 小时本地缓存强制重新拉取 | `true` |

- **行为说明**：
  - 按 6 位代码实时拉取新浪财经公开个股资讯（最新最多 15 条），基于金融情感词典、否定词翻转、程度副词加权与疑问子句过滤规则计算单条情绪极性、命中关键词、整体情绪指数（`0–100`）与高频热词；
  - 结果写入 `stock_news` 表缓存（默认 6 小时有效，可通过环境变量 `NEWS_CACHE_HOURS` 调整）；断网或资讯源超时优先回退返回旧缓存并附带 `notice` 提示；临时股被 LRU 淘汰或股票被删除时联动清理对应新闻记录。
- **响应字段（`200 OK`，位于 `data` 内）**：
  - `symbol`：6 位代码
  - `score`：数字，新闻情绪指数（`0–100`，`>= 55` 为偏多、`<= 45` 为偏空、其余中性）
  - `summary`：字符串，`偏多` / `中性` / `偏空`
  - `total`：整数，分析新闻条数
  - `counts`：对象，`{"positive": 8, "neutral": 6, "negative": 1}`
  - `keywords`：数组，高频热词 `[{"word": "...", "count": 3}]`
  - `news`：数组，新闻明细（`title`、`pub_time`、`source`、`url`、`label`、`score`、`matched_words`）
  - `cached`：布尔，本次是否命中本地缓存
  - `fetched_at`：字符串或 `null`，抓取时间（`YYYY-MM-DD HH:MM:SS`）
  - `notice`：字符串，正常为空，降级或无新闻时返回提示语
- **错误响应**：`404` `{"detail": "股票不存在"}`；`422` 代码长度非 6 位

---

## 13. 技术趋势参考

`GET /api/stocks/{symbol}/trend` 接收已收录的 6 位数字代码，无查询参数。按日期升序使用最近 30 条日线，返回最新有效交易日的量价信号。切换 K 线周期不影响该窗口。刷新日线成功后重新查询。

`up_probability` 为次日收盘高于当日的模型概率，按百分比保留一位小数。后端以舍入前概率判档，≥55% 为偏强，≤45% 为偏弱，其余为震荡中性。临界值请直接使用 `signal`。`factors` 展示均线位置、均线排列、量比、5 日动量和 RSI(6)，`stance` 取 `up`、`down` 或 `flat`。量比使用含当日在内的 5 日平均成交量，均量为零时取 0。RSI ≥70 标记超买，≤30 标记超卖，其余为中性。

至少需要 21 条有效日线。`model_meta` 为整个模型的时间回测指标，适用于所有查询股票。

- `signal_samples` 为偏强或偏弱的测试样本数。除以 `test_samples` 可得信号覆盖率。
- `reference_only=true` 表示行情较旧、尚未收盘或无法证明模型标签时点，只能解读为现在计算的模型评分，不得视为历史预测。
- `signal_accuracy` 为上述样本中方向判断正确的比例，范围为 0 到 1。偏强对应次日上涨，偏弱对应持平或下跌。没有明确信号时返回 `null`。
- `accuracy` 和 `roc_auc` 使用全部测试样本，包括震荡中性。测试集参与选模。

示例请求为 `GET /api/stocks/600519/trend`。以下为一次实测结果，行情更新或重新训练后会变化。

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "available": true,
    "as_of_date": "2026-12-25",
    "up_probability": 55.3,
    "signal": "偏强",
    "factors": [
      {"label": "站上 MA5", "value": "+0.43%", "stance": "up"},
      {"label": "MA5 > MA10", "value": "+0.80%", "stance": "up"},
      {"label": "缩量", "value": "0.75x", "stance": "flat"},
      {"label": "近 5 日", "value": "+0.99%", "stance": "up"},
      {"label": "RSI 超买", "value": "73.9", "stance": "up"}
    ],
    "model_meta": {
      "model_name": "随机森林",
      "accuracy": 0.4774774774774775,
      "roc_auc": 0.5267973856209152,
      "signal_samples": 68,
      "signal_accuracy": 0.5147058823529411,
      "train_samples": 483,
      "test_samples": 111,
      "date_range": {
        "train": ["2026-07-30", "2026-11-27"],
        "test": ["2026-12-01", "2026-12-29"]
      }
    },
    "disclaimer": "基于历史量价特征的统计参考，不构成任何投资建议"
  }
}
```

- `200` 且 `data.available=false` 时展示 `data.message`，不生成趋势判断。例如 `{"available":false,"message":"有效行情不足 21 个交易日，暂无法计算趋势"}`。模型不可用也按此格式降级。
- `404` 返回 `{"detail":"股票不存在"}`。代码格式错误返回 `422`。

---

## 14. 大盘指数实时行情

- **请求方法**：`GET`
- **请求路径**：`/api/market/indices`
- **查询参数**：

| 参数名 | 位置 | 类型 | 是否必填 | 说明 | 示例 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `refresh` | Query | 布尔 | 否 | 默认 `false`；传 `true` 忽略 60 秒内存缓存强制重新拉取 | `true` |

- **行为说明**：
  - 实时拉取公开指数行情（主源腾讯财经 `qt.gtimg.cn`、备源新浪财经 `hq.sinajs.cn`，主源 403 或超时时自动无缝切换备源），返回上证指数（`sh000001`）、深证成指（`sz399001`）、创业板指（`sz399006`）、沪深300（`sh000300`）的最新点位、涨跌额与涨跌幅；
  - 结果只做 60 秒进程内内存缓存，不写入 MySQL，不影响 `stocks` / `daily_quotes` 与自选股统计；非交易时段接口自然返回最近一个交易日的收盘数据；
  - 指数源超时或异常时优先回退上一次成功获取的数据并在 `notice` 提示；无缓存时返回空列表与提示，接口本身仍返回 `200`。
- **响应字段（`200 OK`，位于 `data` 内）**：
  - `indices`：数组，元素为 `{code, name, price, change, change_pct}`（`price` 为最新点位、`change` 为涨跌额、`change_pct` 为涨跌幅百分比，均保留两位小数）
  - `fetched_at`：字符串或 `null`，本次/缓存数据的抓取时间（`YYYY-MM-DD HH:MM:SS`）
  - `cached`：布尔，本次是否命中 60 秒缓存或回退缓存
  - `notice`：字符串，正常为空，降级时返回提示语

## 15. AI 复盘与多轮问答

主站 `/review/` 与个股详情页共用以下本机接口。为兼容原复盘客户端，成功响应直接返回 JSON 数组或对象，无 `code` 和 `data` 外层。行情接口保持原有格式。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/options?mode=latest` | 最新可分析股票。使用 `mode=history` 只列出有真实线上快照的股票和日期，空列表表示暂无预测。 |
| `GET /api/review/{symbol}?mode=latest` | 最近收盘日 `as_of` 和资讯截止时间 `analysis_at` 分开。近七天按真实采集、发布时间过滤，可含盘后资讯。 |
| `GET /api/review/{symbol}?mode=history&as_of=YYYY-MM-DD` | 返回该股当日首次生成的快照。含 `technical.generated_at`、`model_version`、同版本股票池 `history` 与本股 `stock_history`。无留档返回 404。 |
| `GET /api/review/{symbol}?mode=replay&as_of=YYYY-MM-DD` | 仅允许已有开发期滚动预测的日期，不加载线上核验结果。 |
| `GET /api/review/{symbol}/predictions` | 仅用于最新分析。返回最近 30 条 `records` 与 `versions`。每版本含登记、训练、选模信息及已核验的 `overall`、`stock`、`periods`（按预测日期滚动 30/60/90 个自然日）。待核验记录的目标日、实际涨跌幅、命中标志和验证时间均为空。 |
| `GET /api/options?mode=current` | 返回 `symbol`、`name` 和 `dates`。本地模式的日期列表为空，`mode=replay`（接口默认值）仅列出可回放的开发期交易日。 |
| `GET /api/review/{symbol}` | 只读最近已收盘日的本地快照。带 `?as_of=YYYY-MM-DD` 时仅查开发期历史。返回股票、基准日、行情、技术面、新闻、事件、历史表现和可用性说明。 |
| `POST /api/review/{symbol}/chat` | 基于同一股票、来源与快照问答。严格使用所属模式的证据。历史复盘不读盘后信息，最新分析不回填旧快照。 |

本地收盘行情足够计算指标时，即使 `technical.available=false`，也可读取 `market` 和 `technical.factors` 展示量价事实。此时不提供次日概率，`technical.message` 说明原因。`history=null` 表示没有可核验的模型表现，`sentiment.score=null` 表示没有符合时间条件的新闻。两者均不得按零值显示。

股票代码必须是 6 位数字。先读取快照，再将返回的 `as_of` 原样传入首轮问题。例如历史回放请求 `POST /api/review/300308/chat` 的正文为

```json
{"mode":"replay","as_of":"2026-04-17","question":"生成完整复盘报告"}
```

最新分析用 `mode=latest`，线上留档用 `mode=history`，开发期用 `mode=replay`。兼容旧接口 `mode=current`。所有问答都必须传入快照日期，切换模式须重开会话。问题长度为 1 至 400 字符。响应包含 `answer`、`tools`、`evidence`、`symbol`、`as_of`、`session_id` 和 `turn` 等字段。追问时保留股票、来源和日期，替换问题并附上上一轮返回的 `session_id` 与 `turn`。会话保存在当前进程内，保留最近 4 轮上下文，闲置 30 分钟后过期。

非本机主机名返回 400，找不到股票或快照返回 404，参数不合法返回 422。会话过期、快照或轮次不匹配返回 409，需重读快照并开始新会话。数据源或本地推理服务不可用时相应请求返回 503，错误说明位于 `detail`。
