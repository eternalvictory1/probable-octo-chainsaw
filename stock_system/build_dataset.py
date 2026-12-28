"""第 6 课时：整理建模数据集——读数据库 → 复核 → 计算特征和标签 → 划分训练集 / 测试集 → 保存

生成两个文件（明天直接使用）：
data/model/train.csv 训练集（较早的交易日）
data/model/test.csv  测试集（较晚的交易日）
"""
import os

import pandas as pd
from sklearn.model_selection import train_test_split
from sqlalchemy import text

from database import engine
from features import FEATURES, add_features
from quality_rules import run_all_checks


def read_sql(sql, params=None):
    """执行 SELECT 并返回 DataFrame（兼容本机的 pandas 3 + SQLAlchemy 1.4，效果与 pd.read_sql 相同）"""
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))

# ---------- 1) 从数据库读取入库后的行情 ----------
sql = """
SELECT symbol, trade_date, open, high, low, close, volume, change_pct
FROM daily_quotes
ORDER BY symbol, trade_date
"""
df = read_sql(sql)
df["trade_date"] = df["trade_date"].astype(str).str[:10]

print(f"从数据库读取：{len(df)} 行，{df['symbol'].nunique()} 只股票")

# ---------- 2) 复核：有规则未通过就停止，先解决问题 ----------
result = run_all_checks(df)
if (result["结论"] == "未通过").any():
    print(result[result["结论"] == "未通过"].to_string(index=False))
    raise SystemExit("复核未通过：先运行 review_data.py 查看问题，修正后重新入库")
print(f"复核：{len(result)} 条规则全部通过")

# ---------- 3) 特征和标签 ----------
data = add_features(df)
data = data.dropna(subset=FEATURES)  # 每只股票的前 4 个交易日算不出 5 日均线，去掉

print(f"计算特征和标签：{len(data)} 行，特征 {len(FEATURES)} 个")

# ---------- 4) 划分：较早的交易日做训练集，较晚的做测试集 ----------
# 先把日期列表按先后顺序切开（shuffle=False：不打乱），再按日期挑选行，保证同一天的数据不会
# 一半在训练集、一半在测试集
data = data.sort_values(["trade_date", "symbol"]).reset_index(drop=True)
dates = sorted(data["trade_date"].unique())
train_dates, test_dates = train_test_split(dates, test_size=0.2, shuffle=False)
train = data[data["trade_date"].isin(train_dates)]
test = data[data["trade_date"].isin(test_dates)]

print(f"划分：{train['trade_date'].min()} ~ {train['trade_date'].max()} 为训练集，"
      f"{test['trade_date'].min()} ~ {test['trade_date'].max()} 为测试集")
print(f"训练集：{len(train)} 行，明天上涨的比例 {(train['target'] == 1).mean():.1%}")
print(f"测试集：{len(test)} 行，明天上涨的比例 {(test['target'] == 1).mean():.1%}")

# ---------- 5) 保存：只保留建模要用的列 ----------
cols = ["symbol", "trade_date"] + FEATURES + ["next_close", "target"]

os.makedirs("data/model", exist_ok=True)
train[cols].to_csv("data/model/train.csv", index=False, encoding="utf-8-sig")
test[cols].to_csv("data/model/test.csv", index=False, encoding="utf-8-sig")

print(f"\n已保存 data/model/train.csv（{len(train)} 行）和 data/model/test.csv（{len(test)} 行）")
print(f"特征：{FEATURES}")
print("标签：next_close（明天的收盘价，回归用）、target（明天是否上涨，分类用）")
