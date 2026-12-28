"""第 4 课时：计算特征和标签，保存为 data/model/quotes_features.csv"""
import os

import pandas as pd

from features import FEATURES, add_features

df = pd.read_csv("data/clean/quotes_clean.csv", dtype={"symbol": str})

data = add_features(df)

# ---------- 1) 看一看结果 ----------
cols = ["symbol", "trade_date", "close"] + FEATURES + ["next_close", "target"]
print(f"行情 {len(df)} 行，去掉每只股票没有“明天”的最后一天后：{len(data)} 行")
print("\n贵州茅台最后 5 行（每只股票各有前 4 行算不出 5 日均线，是空值）：")
print(data[data["symbol"] == "600519"][cols].tail(5).to_string(index=False))

# ---------- 2) 特征与标签的关系 ----------
# 相关系数：-1 ~ 1，绝对值越大表示关系越强，接近 0 表示几乎没有线性关系
print("\n各特征与标签的相关系数：")
print(data[FEATURES + ["target"]].corr()["target"].drop("target").round(3).to_string())

# ---------- 3) 保存 ----------
# os.makedirs：新建文件夹；exist_ok=True 表示文件夹已存在时不报错
os.makedirs("data/model", exist_ok=True)
data[cols].to_csv("data/model/quotes_features.csv", index=False, encoding="utf-8-sig")

print(f"\n已保存 data/model/quotes_features.csv：{len(data)} 行，特征 {len(FEATURES)} 个")
