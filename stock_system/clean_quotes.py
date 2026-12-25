import os
import re
from pathlib import Path

import pandas as pd

# 合并读取 data/raw/ 下所有单股日线 CSV，并从文件名提取带市场前缀的 symbol
raw_files = sorted(Path("data/raw").glob("quotes_*_daily.csv"))
if not raw_files:
    raise FileNotFoundError("data/raw/ 下未找到 quotes_*_daily.csv 文件")

frames = []
for path in raw_files:
    part = pd.read_csv(path)
    if "symbol" not in part.columns:
        match = re.search(r"quotes_([a-z]{2}\d{6})_daily\.csv$", path.name, re.I)
        if match:
            part.insert(0, "symbol", match.group(1).lower())
    frames.append(part)

df = pd.concat(frames, ignore_index=True)
if "date" in df.columns and "trade_date" not in df.columns:
    df = df.rename(columns={"date": "trade_date"})
print(f"读取 {len(raw_files)} 个文件，共 {len(df)} 行")

# 1) 股票代码：去掉市场前缀，只保留 6 位数字；不是 6 位数字的行（如网页底部的“合计”）删掉
df["symbol"] = df["symbol"].astype(str).str.replace(r"^(sh|sz|bj)", "", regex=True)
df = df[df["symbol"].str.fullmatch(r"\d{6}")].copy()
print(f"删除无效行后：{len(df)} 行")

# 2) 去重：内容完全相同的行只保留第一条
before = len(df)
df = df.drop_duplicates()
print(f"删除重复行：{before - len(df)} 行，剩余 {len(df)} 行")

# 3) 类型转换：仅对带“万”的文字换算成“股”，新浪原始纯数字（已是股）保持原值
vol_str = df["volume"].astype(str)
has_wan = vol_str.str.contains("万", na=False)
vol_num = pd.to_numeric(vol_str.str.replace("万", "", regex=False), errors="coerce")
df["volume"] = vol_num.where(~has_wan, vol_num * 10000)
print("成交量一列的类型：", df["volume"].dtype)

# 4) 异常值：
#    收盘价：与这只股票收盘价的中位数相差 2 倍以上，认为不合理，先置为空值
median = df.groupby("symbol")["close"].transform("median")
is_outlier = (df["close"] > median * 2) | (df["close"] < median / 2)
print(f"收盘价异常：{is_outlier.sum()} 行")
df.loc[is_outlier, "close"] = None

#    成交量：不可能为负，先置为空值
bad_volume = df["volume"] < 0
print(f"成交量异常：{bad_volume.sum()} 行")
df.loc[bad_volume, "volume"] = None

# 5) 填充缺失值（原始数据按股票、按日期排列，所以可以用“前一行”的值来填）
print("填充前的空值：\n", df.isna().sum())
df["close"] = df.groupby("symbol")["close"].ffill()  # 收盘价：用这只股票前一个交易日的收盘价
df["volume"] = df["volume"].fillna(0)  # 成交量：没有记录，记为 0
print("填充后的空值：\n", df.isna().sum())

# 6) 成交量是整数（股），去掉小数
df["volume"] = df["volume"].round().astype("int64")

os.makedirs("data/clean", exist_ok=True)
df.to_csv("data/clean/quotes_basic.csv", index=False, encoding="utf-8-sig")
print(f"\n已保存 data/clean/quotes_basic.csv：{len(df)} 行")
print(df.tail(3))
