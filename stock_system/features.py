"""第 4、6 课时共用：从日线行情计算特征（模型的输入）和标签（要预测的答案）"""
import pandas as pd

# 特征清单：预测明天的涨跌时，今天收盘时就已经知道的数字
FEATURES = ["ma5", "change_pct", "volume_ratio", "volatility_5"]


def add_features(df):
    """输入日线行情，返回添加了特征和标签的新表（每只股票各自计算）"""
    df = df.sort_values(["symbol", "trade_date"]).copy()
    close = df.groupby("symbol")["close"]
    volume = df.groupby("symbol")["volume"]
    change = df.groupby("symbol")["change_pct"]

    # ---------- 特征：只用到今天及以前的数据 ----------
    # 5 日均线：最近 5 个交易日（含今天）收盘价的平均值
    df["ma5"] = close.transform(lambda s: s.rolling(5).mean()).round(2)
    # 量比：今天的成交量 ÷ 最近 5 个交易日的平均成交量。大于 1 表示今天放量
    df["volume_ratio"] = (df["volume"] / volume.transform(lambda s: s.rolling(5).mean())).round(2)
    # 5 日波动率：最近 5 个交易日涨跌幅的标准差，越大表示最近股价越不稳定
    df["volatility_5"] = change.transform(lambda s: s.rolling(5).std()).round(2)
    # change_pct（今天的涨跌幅）行情表里已经有，直接当特征使用

    # ---------- 标签：用到明天的数据，只能当答案，不能当特征 ----------
    df["next_close"] = close.shift(-1)  # shift(-1)：把“下一行”的值拿上来，即明天的收盘价
    df = df[df["next_close"].notna()].copy()  # 每只股票的最后一天没有“明天”，不能作为样本
    df["target"] = (df["next_close"] > df["close"]).astype(int)  # 1 = 明天上涨，0 = 明天下跌或持平

    return df
