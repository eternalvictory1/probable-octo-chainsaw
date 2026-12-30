"""数据复核规则与异常值判断（供复核报告、数据集构建共用）。

每条规则接收日线 DataFrame，返回标准化的检查结果字典。
"""
import pandas as pd


def check_missing(df: pd.DataFrame) -> dict:
    """规则 1：不能有空值"""
    n = int(df.isna().sum().sum())
    return {"规则": "没有空值", "检查对象": "全部列", "异常数": n, "说明": f"{n} 个空值"}


def check_duplicate_rows(df: pd.DataFrame) -> dict:
    """规则 2：不能有完全相同的行"""
    n = int(df.duplicated().sum())
    return {"规则": "没有完全相同的行", "检查对象": "全部列", "异常数": n, "说明": f"{n} 行重复"}


def check_duplicate_key(df: pd.DataFrame) -> dict:
    """规则 3：主键不能重复（一只股票一个交易日只能有一行）"""
    n = int(df.duplicated(subset=["symbol", "trade_date"]).sum())
    return {"规则": "主键不重复", "检查对象": "symbol + trade_date", "异常数": n, "说明": f"{n} 行主键重复"}


def check_price_logic(df: pd.DataFrame) -> dict:
    """规则 4：最高价不低于开盘价和收盘价，最低价不高于它们"""
    prices = df[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    bad_high = prices["high"] < prices[["open", "close"]].max(axis=1)
    bad_low = prices["low"] > prices[["open", "close"]].min(axis=1)
    n = int((bad_high | bad_low).sum())
    return {
        "规则": "最高价不低于开盘价和收盘价，最低价不高于它们",
        "检查对象": "open、high、low、close",
        "异常数": n,
        "说明": f"{n} 行价格关系不合理",
    }


def check_positive(df: pd.DataFrame) -> dict:
    """规则 5：价格大于 0，成交量不小于 0"""
    prices = df[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    volume = pd.to_numeric(df["volume"], errors="coerce")
    bad_price = (prices <= 0).any(axis=1)
    bad_volume = volume < 0
    n = int((bad_price | bad_volume).sum())
    return {
        "规则": "价格大于 0，成交量不小于 0",
        "检查对象": "open、high、low、close、volume",
        "异常数": n,
        "说明": f"{n} 行数值不合理",
    }


def check_change_pct(df: pd.DataFrame) -> dict:
    """规则 6：涨跌幅与收盘价一致（允许 0.02 个百分点的四舍五入误差）。

    说明：每股窗口第 1 天的 change_pct 来自截窗前一日的真实收盘价（由 quote_cleaner 预先计算），
    在当前 120 日窗口内无前置收盘价可供反算，因此仅对每股第 2 日及以后的记录做一致性核对。
    """
    ordered = df.sort_values(["symbol", "trade_date"])
    close = pd.to_numeric(ordered["close"], errors="coerce")
    pct = pd.to_numeric(ordered["change_pct"], errors="coerce")
    calc = (close.groupby(ordered["symbol"]).pct_change() * 100).round(2)
    has_prev = calc.notna()
    n = int(((calc[has_prev] - pct[has_prev]).abs() > 0.02).sum())
    return {"规则": "涨跌幅与收盘价一致", "检查对象": "change_pct、close", "异常数": n, "说明": f"{n} 行对不上"}


def check_weekday(df: pd.DataFrame) -> dict:
    """规则 7：交易日不应该是周末"""
    weekday = pd.to_datetime(df["trade_date"]).dt.day_of_week
    n = int((weekday >= 5).sum())
    return {"规则": "交易日不是周末", "检查对象": "trade_date", "异常数": n, "说明": f"{n} 行是周末"}


def check_same_dates(df: pd.DataFrame) -> dict:
    """规则 8：每只股票的交易日数量一致"""
    counts = df.groupby("symbol")["trade_date"].nunique()
    n = int((counts != counts.max()).sum())
    return {
        "规则": "每只股票的交易日数一致",
        "检查对象": "symbol、trade_date",
        "异常数": n,
        "说明": f"交易日数：{counts.min()} ~ {counts.max()} 天，{n} 只股票偏少",
    }


RULES = [
    check_missing,
    check_duplicate_rows,
    check_duplicate_key,
    check_price_logic,
    check_positive,
    check_change_pct,
    check_weekday,
    check_same_dates,
]


def run_all_checks(df: pd.DataFrame) -> pd.DataFrame:
    """依次执行全部规则，返回复核结果表（异常数为 0 记为「通过」）。"""
    rows = [rule(df) for rule in RULES]
    result = pd.DataFrame(rows)
    result["结论"] = result["异常数"].map(lambda n: "通过" if n == 0 else "未通过")
    return result


def find_outliers_limit(df: pd.DataFrame) -> pd.Series:
    """异常值方法一（业务规则）：涨跌幅超过主板 10% / 创业板科创板 20% 限制。"""
    limit = df["symbol"].astype(str).str[:2].isin(["30", "68"]).map({True: 20, False: 10})
    return df["change_pct"].astype(float).abs() > limit


def find_outliers_iqr(df: pd.DataFrame) -> pd.Series:
    """异常值方法二（统计四分位法）：相对同一股票其他交易日超出 [Q1 - 1.5*IQR, Q3 + 1.5*IQR]。"""
    pct = df["change_pct"].astype(float)
    q1 = pct.groupby(df["symbol"]).transform(lambda s: s.quantile(0.25))
    q3 = pct.groupby(df["symbol"]).transform(lambda s: s.quantile(0.75))
    iqr = q3 - q1
    return (pct < q1 - 1.5 * iqr) | (pct > q3 + 1.5 * iqr)
