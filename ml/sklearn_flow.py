"""第 2 课时：scikit-learn 五步流程——准备数据 → 建模 → fit → predict → 评估

数据：小组项目第五天保存的 data/model/train.csv、test.csv（8 只股票、120 天口径，736 / 184 行）。
用法（在项目根目录运行）：
    python ml/sklearn_flow.py
"""
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor, export_text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from ml.features import FEATURES  # noqa: E402

MODEL_DIR = BASE_DIR / "data" / "model"

# ---------- 1) 准备数据：特征给模型看，标签是答案 ----------
train = pd.read_csv(MODEL_DIR / "train.csv", dtype={"symbol": str})
test = pd.read_csv(MODEL_DIR / "test.csv", dtype={"symbol": str})
X_train, y_train = train[FEATURES], train["target"]
X_test, y_test = test[FEATURES], test["target"]
print(f"训练集 {X_train.shape}，测试集 {X_test.shape}")

# ---------- 2) 建模：创建一个空的决策树分类模型 ----------
model = DecisionTreeClassifier(max_depth=3, random_state=42)

# ---------- 3) fit：用训练集训练 ----------
model.fit(X_train, y_train)

# ---------- 4) predict：预测 ----------
pred_train = model.predict(X_train)
pred_test = model.predict(X_test)
print("测试集前 10 个预测：", [int(p) for p in pred_test[:10]])
print("测试集前 10 个答案：", [int(p) for p in y_test[:10]])

# ---------- 5) 评估：准确率 = 预测正确的比例 ----------
print(f"训练集准确率：{accuracy_score(y_train, pred_train):.1%}")
print(f"测试集准确率：{accuracy_score(y_test, pred_test):.1%}")
print(f"测试集中实际上涨的比例：{y_test.mean():.1%}")
print("模型认为重要的特征（0 ~ 1，合计为 1）：",
      [(f, round(float(w), 3)) for f, w in zip(FEATURES, model.feature_importances_)])

# ---------- 看看模型学到了什么：决策树 = 一连串“是 / 否”的判断 ----------
print("\n模型学到的判断规则：")
print(export_text(model, feature_names=FEATURES))

# ---------- 对照：不限制树的深度会怎样 ----------
deep = DecisionTreeClassifier(random_state=42)            # 没有设置 max_depth
deep.fit(X_train, y_train)
print(f"\n不限制深度：训练集准确率 {accuracy_score(y_train, deep.predict(X_train)):.1%}，"
      f"测试集准确率 {accuracy_score(y_test, deep.predict(X_test)):.1%}")

# ---------- 回归任务的五步完全相同，只是模型和评价指标不同 ----------
reg = DecisionTreeRegressor(max_depth=3, random_state=42)     # 2) 建模
reg.fit(X_train, train["next_close"])                        # 3) fit
pred = reg.predict(X_test)                                   # 4) predict
print(f"\n回归：预测明天收盘价，测试集前 10 个预测 {[round(float(p), 2) for p in pred[:10]]}")
print(f"回归：平均绝对误差 {mean_absolute_error(test['next_close'], pred):.2f} 元")   # 5) 评估
# 对照：不建模，直接把今天的 5 日均线当作明天的价格
print(f"对照：直接用今天的 5 日均线作为预测，平均绝对误差 {mean_absolute_error(test['next_close'], test['ma5']):.2f} 元")
