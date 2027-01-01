"""收盘后可见的市场、行业和量价特征，仅供开发期消融实验。"""
import numpy as np
import pandas as pd

GROUPS = {
    "market": ["hs300_1d", "hs300_5d", "hs300_10d", "hs300_vol10", "hs300_bias20"],
    "relative": ["excess_1d", "excess_5d", "excess_10d"],
    "industry": ["peer_excess_5d", "vs_peer_5d", "peer_excess_10d", "vs_peer_10d"],
    "structure": ["amplitude", "gap", "intraday", "upper_shadow", "lower_shadow",
                  "close_location", "amount_ratio5"],
}
EXTRA = [key for group in GROUPS.values() for key in group]


def context_features(quotes, index):
    """先在当日所有可交易股票上构建特征，再由调用方关联标签。"""
    df = quotes[["symbol", "industry", "trade_date", "open", "high", "low", "close", "amount"]].copy()
    df = df.sort_values(["symbol", "trade_date"]).reset_index(drop=True)
    market = index.set_index("trade_date").close.sort_index()
    prices = df.pivot(index="trade_date", columns="symbol", values="close").sort_index()
    if not prices.index.equals(market.index) or not (np.isfinite(market) & (market > 0)).all():
        raise ValueError("沪深300行情无效或与股票交易日不一致")

    # 固定交易日端点，停牌不填价。行业基准剔除自身，至少需要两只有效同组股票。
    keys = pd.MultiIndex.from_frame(df[["trade_date", "symbol"]])
    for days in (1, 5, 10):
        benchmark = market.pct_change(days, fill_method=None) * 100
        df[f"hs300_{days}d"] = df.trade_date.map(benchmark)
        changes = prices.pct_change(days, fill_method=None) * 100
        stock = changes.stack().reindex(keys).reset_index(drop=True)
        excess = stock - df[f"hs300_{days}d"]
        df[f"excess_{days}d"] = excess
        if days > 1:
            groups = excess.groupby([df.trade_date, df.industry])
            count = groups.transform("count") - 1
            peers = (groups.transform("sum") - excess) / count.where(count >= 2)
            df[f"peer_excess_{days}d"] = peers
            df[f"vs_peer_{days}d"] = excess - peers

    df["hs300_vol10"] = df.trade_date.map((market.pct_change(fill_method=None) * 100).rolling(10).std())
    df["hs300_bias20"] = df.trade_date.map((market / market.rolling(20).mean() - 1) * 100)
    stocks = df.groupby("symbol")
    previous = stocks.close.shift()
    spread = df.high - df.low
    df["amplitude"] = spread / previous * 100
    df["gap"] = (df.open / previous - 1) * 100
    df["intraday"] = (df.close / df.open - 1) * 100
    df["upper_shadow"] = (df.high - np.maximum(df.open, df.close)) / previous * 100
    df["lower_shadow"] = (np.minimum(df.open, df.close) - df.low) / previous * 100
    df["close_location"] = ((df.close - df.low) / spread.where(spread > 0)).mask(spread == 0, 0.5)
    amount = df.amount.where(df.amount >= 0)
    mean = amount.groupby(df.symbol).transform(lambda s: s.rolling(5).mean())
    df["amount_ratio5"] = amount / mean.where(mean > 0)
    return df[["symbol", "trade_date", *EXTRA]].replace([np.inf, -np.inf], np.nan)
