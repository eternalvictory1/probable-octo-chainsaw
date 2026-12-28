"""第 5 课时：演示三种划分方式——随机划分、按股票排序后划分、按日期排序后划分"""
import pandas as pd
from sklearn.model_selection import train_test_split

df = pd.read_csv("data/model/quotes_features.csv", dtype={"symbol": str})

# prev_date：同一只股票上一个交易日的日期（用于检查“测试样本的前一天”是否在训练集里）
df["prev_date"] = df.groupby("symbol")["trade_date"].shift(1)


def describe(name, train, test):
    """打印一种划分方式的关键信息"""
    # 测试集的每一行，它的“前一天”（同一只股票）是否出现在训练集中
    train_keys = set(zip(train["symbol"], train["trade_date"]))
    leak = sum((s, d) in train_keys for s, d in zip(test["symbol"], test["prev_date"]))
    print(f"\n【{name}】")
    print(f" 训练集 {len(train)} 行，日期 {train['trade_date'].min()} ~ {train['trade_date'].max()}，"
          f"股票 {train['symbol'].nunique()} 只")
    print(f" 测试集 {len(test)} 行，日期 {test['trade_date'].min()} ~ {test['trade_date'].max()}，"
          f"股票 {test['symbol'].nunique()} 只")
    print(f" 测试集中“前一天在训练集里”的样本：{leak} / {len(test)}")


# ---------- 1) 随机划分：train_test_split 默认打乱顺序 ----------
train, test = train_test_split(df, test_size=0.2, random_state=42)
describe("随机划分", train, test)

# ---------- 2) 先按股票、再按日期排序，然后不打乱 ----------
wrong = df.sort_values(["symbol", "trade_date"])
train, test = train_test_split(wrong, test_size=0.2, shuffle=False)
describe("按股票排序后划分", train, test)

# ---------- 3) 先按日期排序，然后不打乱：用过去的数据训练，用未来的数据测试 ----------
right = df.sort_values(["trade_date", "symbol"])
train, test = train_test_split(right, test_size=0.2, shuffle=False)
describe("按日期排序后划分", train, test)
print(f" 划分点：训练集最后一天 {train['trade_date'].max()}，测试集第一天 {test['trade_date'].min()}")
