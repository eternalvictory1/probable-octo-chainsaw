"""特征工程与建模标签计算模块（纯函数，无副作用，供训练脚本与后续预测接口共用）。"""
import pandas as pd

# 特征清单：预测明天的涨跌时，今天收盘时就已经知道的指标
FEATURES = ["ma5", "change_pct", "volume_ratio", "volatility_5"]


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """输入日线行情，按股票计算技术特征与次日预测标签（next_close / target）。"""
    df = df.sort_values(["symbol", "trade_date"]).copy()
    for col in ("open", "high", "low", "close", "volume", "change_pct"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    close = df.groupby("symbol")["close"]
    volume = df.groupby("symbol")["volume"]
    change = df.groupby("symbol")["change_pct"]

    # ---------- 特征（严格仅使用当日及历史数据，杜绝未来信息泄露） ----------
    df["ma5"] = close.transform(lambda s: s.rolling(5).mean()).round(2)
    df["volume_ratio"] = (df["volume"] / volume.transform(lambda s: s.rolling(5).mean())).round(2)
    df["volatility_5"] = change.transform(lambda s: s.rolling(5).std()).round(2)

    # ---------- 标签（仅作监督信号，绝不作为输入特征） ----------
    df["next_close"] = close.shift(-1)
    df = df[df["next_close"].notna()].copy()
    df["target"] = (df["next_close"] > df["close"]).astype(int)  # 1=明天上涨，0=下跌或持平

    return df
