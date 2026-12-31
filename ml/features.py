"""训练与推理共用的无量纲日线特征。"""
import numpy as np
import pandas as pd

FEATURES = ["ma5_bias", "ma10_bias", "ma_trend", "change_pct",
            "return_5d", "volume_ratio", "volatility_5",
            "ma20_bias", "return_10d", "pos_10", "rsi_6"]
MIN_HISTORY = 21


def _indicators(df):
    df = df.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    for col in ("close", "volume", "change_pct"):
        df[col] = pd.to_numeric(df[col], errors="coerce").replace([np.inf, -np.inf], np.nan)
    df = df.dropna(subset=["symbol", "trade_date", "change_pct"])
    df = df[(df.close > 0) & (df.volume >= 0)].drop_duplicates(["symbol", "trade_date"], keep="last")
    df = df.sort_values(["symbol", "trade_date"]).reset_index(drop=True)
    groups = df.groupby("symbol")
    ma5 = groups.close.transform(lambda s: s.rolling(5).mean())
    ma10 = groups.close.transform(lambda s: s.rolling(10).mean())
    df["ma5_bias"] = (df.close / ma5 - 1) * 100
    df["ma10_bias"] = (df.close / ma10 - 1) * 100
    df["ma_trend"] = (ma5 / ma10 - 1) * 100
    df["return_5d"] = (df.close / groups.close.shift(5) - 1) * 100
    avg_volume = groups.volume.transform(lambda s: s.rolling(5).mean())
    df["volume_ratio"] = df.volume / avg_volume.mask(avg_volume == 0, 1)
    df["volatility_5"] = groups.change_pct.transform(lambda s: s.rolling(5).std())
    ma20 = groups.close.transform(lambda s: s.rolling(20).mean())
    df["ma20_bias"] = (df.close / ma20 - 1) * 100
    df["return_10d"] = (df.close / groups.close.shift(10) - 1) * 100
    low = groups.close.transform(lambda s: s.rolling(10).min())
    high = groups.close.transform(lambda s: s.rolling(10).max())
    span = high - low
    df["pos_10"] = ((df.close - low) / span.mask(span == 0)).mask(span == 0, 0.5)

    # 只对真实横盘窗口取中性值，窗口未满时保留缺失值。
    delta = groups.close.diff()
    gain = delta.clip(lower=0).groupby(df.symbol).transform(lambda s: s.rolling(6).mean())
    loss = (-delta).clip(lower=0).groupby(df.symbol).transform(lambda s: s.rolling(6).mean())
    total = gain + loss
    df["rsi_6"] = (gain / total.mask(total == 0) * 100).mask(total == 0, 50.0)
    return df


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """仅在训练时生成次日标签，同时记录标签日期以剔除跨分界线样本。"""
    data = _indicators(df)
    groups = data.groupby("symbol")
    data["next_close"] = groups.close.shift(-1)
    data["next_date"] = groups.trade_date.shift(-1)
    data = data.dropna(subset=["next_close"]).copy()
    data["target"] = (data.next_close > data.close).astype(int)
    return data


def compute_latest_features(df: pd.DataFrame) -> dict | None:
    """单股在线推理保留最新交易日，不依赖下一日标签。"""
    if len(df) < MIN_HISTORY or not {"trade_date", "close", "volume", "change_pct"} <= set(df):
        return None
    data = _indicators(df.assign(symbol="single"))
    if len(data) < MIN_HISTORY:
        return None
    row = data.iloc[-1]
    return {"as_of_date": row.trade_date, **{key: float(row[key]) for key in FEATURES}}
