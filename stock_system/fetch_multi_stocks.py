import os
import time

import akshare as ak
import pandas as pd

# 股票代码（带市场标识）、名称、行业。数据源不提供名称和行业，由我们自己整理
STOCKS = [
    ("sh600519", "贵州茅台", "白酒"),
    ("sz000858", "五粮液", "食品饮料"),
    ("sh600036", "招商银行", "银行"),
    ("sh601318", "中国平安", "保险"),
    ("sz300750", "宁德时代", "电池"),
    ("sz000333", "美的集团", "家电"),
]
START_DATE, END_DATE = "20261101", "20261216"
os.makedirs("data/raw", exist_ok=True)

# 同步导出股票名单到 data/raw/stock_list_raw.csv（6 位股票代码）
stock_list_df = pd.DataFrame(
    [(symbol[-6:], name, industry) for symbol, name, industry in STOCKS],
    columns=["symbol", "name", "industry"],
)
stock_list_df.to_csv("data/raw/stock_list_raw.csv", index=False, encoding="utf-8-sig")
print(f"股票名单（{len(stock_list_df)} 只）已保存到 data/raw/stock_list_raw.csv")

for symbol, name, industry in STOCKS:
    df = ak.stock_zh_a_hist_sina(
        symbol=symbol,
        period="daily",
        start_date=START_DATE,
        end_date=END_DATE,
        adjust="",
    )
    path = f"data/raw/quotes_{symbol}_daily.csv"
    df.to_csv(path, index=False, encoding="utf-8-sig")
    print(f"{name}（{symbol}）：{len(df)}个交易日，已保存到{path}")
    time.sleep(1)  # 两次请求之间间隔 1 秒，不要连续快速请求