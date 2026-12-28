"""第 1、2 课时共用：数据复核规则和异常值判断

每条规则是一个函数：传入 DataFrame，返回一行检查结果（字典）。
review_data.py 用它打印复核结果，build_issue_list.py 用它生成问题清单。
"""
import pandas as pd


def check_missing(df):
    """规则 1：不能有空值"""
    n = int(df.isna().sum().sum())
    return {"规则": "没有空值", "检查对象": "全部列", "异常数": n, "说明": f"{n} 个空值"}


def check_duplicate_rows(df):
    """规则 2：不能有完全相同的行"""
    n = int(df.duplicated().sum())
    return {"规则": "没有完全相同的行", "检查对象": "全部列", "异常数": n, "说明": f"{n} 行重复"}


def check_duplicate_key(df):
    """规则 3：主键不能重复（一只股票一个交易日只能有一行）"""
    n = int(df.duplicated(subset=["symbol", "trade_date"]).sum())
    return {"规则": "主键不重复", "检查对象": "symbol + trade_date", "异常数": n, "说明": f"{n} 行主键重复"}


def check_price_logic(df):
    """规则 4：最高价、最低价与开盘价、收盘价的关系要合理"""
    bad_high = df["high"] < df[["open", "close"]].max(axis=1)
    bad_low = df["low"] > df[["open", "close"]].min(axis=1)
    n = int((bad_high | bad_low).sum())
    return {"规则": "最高价不低于开盘价和收盘价，最低价不高于它们", "检查对象": "open、high、low、close", "异常数": n,
            "说明": f"{n} 行价格关系不合理"}


def check_positive(df):
    """规则 5：价格大于 0，成交量不小于 0"""
    bad_price = (df[["open", "high", "low", "close"]] <= 0).any(axis=1)
    bad_volume = df["volume"] < 0
    n = int((bad_price | bad_volume).sum())
    return {"规则": "价格大于 0，成交量不小于 0", "检查对象": "open、high、low、close、volume", "异常数": n,
            "说明": f"{n} 行数值不合理"}


def check_change_pct(df):
    """规则 6：涨跌幅与收盘价对得上（相差不超过 0.02 个百分点，允许四舍五入的误差）"""
    calc = (df.groupby("symbol")["close"].pct_change() * 100).round(2).fillna(0)
    n = int(((calc - df["change_pct"]).abs() > 0.02).sum())
    return {"规则": "涨跌幅与收盘价一致", "检查对象": "change_pct、close", "异常数": n, "说明": f"{n} 行对不上"}


def check_weekday(df):
    """规则 7：交易日不应该是周末"""
    weekday = pd.to_datetime(df["trade_date"]).dt.day_of_week
    n = int((weekday >= 5).sum())
    return {"规则": "交易日不是周末", "检查对象": "trade_date", "异常数": n, "说明": f"{n} 行是周末"}


def check_same_dates(df):
    """规则 8：每只股票的交易日数量相同，日期范围一致（某只股票少采集了几天时要发现）"""
    counts = df.groupby("symbol")["trade_date"].nunique()
    n = int((counts != counts.max()).sum())
    return {"规则": "每只股票的交易日数一致", "检查对象": "symbol、trade_date", "异常数": n,
            "说明": f"交易日数：{counts.min()} ~ {counts.max()} 天，{n} 只股票偏少"}


# 规则清单：函数和数字、文字一样，也可以放进列表，再用 rule(df) 调用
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


def run_all_checks(df):
    """依次执行全部规则，返回一张表：每条规则一行，异常数为 0 记为“通过”"""
    rows = [rule(df) for rule in RULES]
    result = pd.DataFrame(rows)
    result["结论"] = result["异常数"].map(lambda n: "通过" if n == 0 else "未通过")
    return result


def find_outliers_limit(df):
    """异常值方法一（业务规则）：涨跌幅超过当天的涨跌幅限制

    A 股主板股票一天的涨跌幅不超过 10%，创业板（300 开头）和科创板（688 开头）不超过 20%。
    超过说明数据有错（多写了一个数字、小数点错位等）。
    返回一列 True / False，True 表示这一行是异常值。
    """
    limit = df["symbol"].str[:2].isin(["30", "68"]).map({True: 20, False: 10})
    return df["change_pct"].abs() > limit


def find_outliers_iqr(df):
    """异常值方法二（统计方法）：四分位法，与同一只股票自己的其他交易日比较

    Q1、Q3 是涨跌幅的第 25%、第 75% 分位数，IQR = Q3 - Q1。
    正常范围是 [Q1 - 1.5 × IQR, Q3 + 1.5 × IQR]，范围之外的记为异常值。
    """
    q1 = df.groupby("symbol")["change_pct"].transform(lambda s: s.quantile(0.25))
    q3 = df.groupby("symbol")["change_pct"].transform(lambda s: s.quantile(0.75))
    iqr = q3 - q1
    return (df["change_pct"] < q1 - 1.5 * iqr) | (df["change_pct"] > q3 + 1.5 * iqr)
