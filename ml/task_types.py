"""第 1 课时：两类任务的输出有什么不同（数据用小组项目的建模数据集）

项目口径：data/model/train.csv（736 行）、test.csv（184 行），8 只股票、120 个交易日。
这里只观察输出，第 2 课时会逐步讲解每一行代码：
  分类模型的输出是类别（0 或 1）
  回归模型的输出是数值（一个具体的价格）
用法（在项目根目录运行）：
    python ml/task_types.py
"""
import sys
from pathlib import Path

import pandas as pd
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from ml.features import FEATURES  # noqa: E402

MODEL_DIR = BASE_DIR / "data" / "model"

# ---------- 读取第五天保存的训练集和测试集 ----------
train = pd.read_csv(MODEL_DIR / "train.csv", dtype={"symbol": str})
test = pd.read_csv(MODEL_DIR / "test.csv", dtype={"symbol": str})
print(f"训练集 {len(train)} 行，测试集 {len(test)} 行")
print("前 3 行的特征：")
print(train[FEATURES].head(3).to_string(index=False))
print(f"分类的标签 target：取值只有 {sorted(int(v) for v in train['target'].unique())}")
print(f"回归的标签 next_close：例如 {train['next_close'].head(5).tolist()}")

X_train, X_test = train[FEATURES], test[FEATURES]

# ---------- 分类：预测“明天是否上涨” ----------
clf = DecisionTreeClassifier(max_depth=3, random_state=42)
clf.fit(X_train, train["target"])
print("\n分类模型的预测结果（前 10 个）：", [int(p) for p in clf.predict(X_test)[:10]])

# ---------- 回归：预测“明天的收盘价” ----------
reg = DecisionTreeRegressor(max_depth=3, random_state=42)
reg.fit(X_train, train["next_close"])
pred = reg.predict(X_test)
print("回归模型的预测结果（前 10 个）：", [round(float(p), 2) for p in pred[:10]])
