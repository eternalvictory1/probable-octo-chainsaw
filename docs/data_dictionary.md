# 数据字典

数据库中的四张核心表结构、字段含义与真实数据示例。

## stocks（股票基本信息 + 最新行情）

| 字段 | 类型 | 含义 | 示例 |
| --- | --- | --- | --- |
| symbol | VARCHAR(6) PK | 6 位纯数字股票代码（保留前导零） | 600519 |
| name | VARCHAR(20) | 股票简称 | 贵州茅台 |
| industry | VARCHAR(20) | 所属行业 | 白酒 |
| close | DECIMAL(10, 2) | 最新交易日收盘价（元，前复权） | 1531.49 |
| change_pct | DECIMAL(6, 2) | 最新交易日涨跌幅（%） | 0.31 |
| is_default | INTEGER | 是否为常驻自选股（1=常驻免于淘汰，0=临时缓存股） | 1 |
| last_viewed_at | DATETIME | 最近搜索或访问时间（用于临时股 LRU 淘汰） | 2026-12-29 23:45:00 |

## daily_quotes（每日行情）

| 字段 | 类型 | 含义 | 示例 |
| --- | --- | --- | --- |
| id | INTEGER PK 自增 | 自增行号 | 1 |
| symbol | VARCHAR(6) | 6 位股票代码（与 trade_date 联合唯一） | 600519 |
| trade_date | DATE | 交易日（YYYY-MM-DD） | 2026-12-25 |
| open / high / low / close | DECIMAL(10, 2) | 开盘价、最高价、最低价、收盘价（元，前复权） | 1518.75 / 1537.70 / 1518.00 / 1531.49 |
| volume | BIGINT | 成交量（股；前端展示万手需除以 1,000,000） | 2068055 |
| change_pct | DECIMAL(6, 2) | 日涨跌幅（%），先基于全量原数据计算再截最新 120 日 | 0.31 |

## monthly_summary（按月汇总分析表）

| 字段 | 类型 | 含义 | 示例 |
| --- | --- | --- | --- |
| symbol / name | VARCHAR | 股票代码、股票名称 | 600519 / 贵州茅台 |
| year / month | INTEGER | 年份、月份 | 2026 / 12 |
| trade_days | INTEGER | 当月交易日数 | 19 |
| avg_close | DECIMAL | 当月平均收盘价（元） | 1499.23 |
| total_volume | BIGINT | 当月累计成交量（股） | 64760944 |

## refresh_log（自选行情刷新日志表）

| 字段 | 类型 | 含义 | 示例 |
| --- | --- | --- | --- |
| id | INTEGER PK 自增 | 刷新记录编号 | 1 |
| refreshed_at | DATETIME | 刷新完成时间（用于每日一次限制） | 2026-12-26 20:07:00 |
| total / success / failed | INTEGER | 本次刷新总股数 / 成功数 / 失败数 | 8 / 8 / 0 |
| detail | VARCHAR(2000) | 逐只股票刷新明细 JSON | [{"symbol":"600519","ok":true}] |
