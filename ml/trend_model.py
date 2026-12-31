"""运行 python ml/trend_model.py 训练，接口复用同一个模型。"""
import logging
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import threading

import joblib
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

import database
from ml.features import FEATURES, add_features, compute_latest_features

MODEL_PATH = ROOT / "data" / "model" / "trend_model.joblib"
DISCLAIMER = "基于历史量价特征的统计参考，不构成任何投资建议"
_lock = threading.Lock()
_cache = {}


def split_by_date(data):
    """按唯一交易日切分，剔除训练期末标签落入测试期的记录（含停牌跨期）。"""
    dates = sorted(data.trade_date.unique())
    if len(dates) < 2:
        raise ValueError("有效交易日不足，无法切分训练集与测试集")
    boundary = dates[int(len(dates) * 0.8)]
    train = data[(data.trade_date < boundary) & (data.next_date < boundary)]
    test = data[data.trade_date >= boundary]
    if min(train.target.nunique(), test.target.nunique()) < 2:
        raise ValueError("历史样本不足或涨跌类别单一，暂无法评估 AUC")
    return train, test


def train_model(model_path=MODEL_PATH):
    with database.engine.connect() as conn:
        raw = pd.read_sql(text("SELECT symbol, trade_date, close, volume, change_pct FROM daily_quotes"), conn)
    train, test = split_by_date(add_features(raw).dropna(subset=FEATURES))
    models = {
        "多数类基线": DummyClassifier(strategy="most_frequent", random_state=42),
        "逻辑回归": make_pipeline(StandardScaler(), LogisticRegression(random_state=42, max_iter=500)),
        "随机森林": RandomForestClassifier(n_estimators=100, max_depth=5, min_samples_leaf=5, random_state=42),
        "梯度提升树": GradientBoostingClassifier(n_estimators=60, max_depth=2, random_state=42),
    }
    scores = {}
    for name, model in models.items():
        model.fit(train[FEATURES], train.target)
        pred = model.predict(test[FEATURES])
        scores[name] = {
            "accuracy": float(accuracy_score(test.target, pred)),
            "roc_auc": float(roc_auc_score(test.target, model.predict_proba(test[FEATURES])[:, 1])),
            "f1": float(f1_score(test.target, pred, zero_division=0)),
        }
    best = max((n for n in models if n != "多数类基线"), key=lambda n: scores[n]["roc_auc"])
    winner = models[best]
    estimator = winner.steps[-1][1] if hasattr(winner, "steps") else winner
    bundle = {
        "model": winner, "features": FEATURES, "model_name": best,
        "model_name_en": type(estimator).__name__, **scores[best],
        "baseline_accuracy": scores["多数类基线"]["accuracy"], "comparison": scores,
        "train_samples": len(train), "test_samples": len(test),
        "date_range": {"train": [train.trade_date.min(), train.trade_date.max()],
                       "test": [test.trade_date.min(), test.trade_date.max()]},
    }
    path = Path(model_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # 同目录原子替换，避免服务读到训练过程中尚未写完的文件。
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with temp.open("wb") as out:
            joblib.dump(bundle, out, compress=3)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return bundle


def _load(path):
    with _lock:
        if not path.exists():
            train_model(path)
        stamp = path.stat().st_mtime_ns
        if path not in _cache or _cache[path][0] != stamp:
            with path.open("rb") as src:
                bundle = joblib.load(src)
            if bundle["features"] != FEATURES:
                raise ValueError("模型特征版本已变更，请重新训练")
            _cache[path] = stamp, bundle
        return _cache[path][1]


def _factors(x):
    def percent(label, value):
        return {"label": label, "value": f"{value:+.2f}%",
                "stance": "up" if value > 0 else "down" if value < 0 else "flat"}

    bias, trend, ratio = x["ma5_bias"], x["ma_trend"], x["volume_ratio"]
    volume = "放量" if ratio >= 1.2 else "缩量" if ratio <= 0.8 else "量能平稳"
    return [
        percent("站上 MA5" if bias > 0 else "低于 MA5" if bias < 0 else "持平 MA5", bias),
        percent("MA5 > MA10" if trend > 0 else "MA5 < MA10" if trend < 0 else "均线持平", trend),
        {"label": volume, "value": f"{ratio:.2f}x", "stance": "flat"},
        percent("近 5 日", x["return_5d"]),
    ]


def predict_stock_trend(quotes, model_path=MODEL_PATH):
    x = compute_latest_features(pd.DataFrame(quotes))
    if x is None:
        return {"available": False, "message": "有效行情不足 11 个交易日，暂无法计算趋势"}
    try:
        bundle = _load(Path(model_path))
        sample = pd.DataFrame([x], columns=bundle["features"])
        probability = round(float(bundle["model"].predict_proba(sample)[0, 1]) * 100, 1)
    except Exception:
        logging.exception("趋势模型加载或推理失败")
        return {"available": False, "message": "趋势模型暂不可用，请检查历史样本或重新训练后重试"}
    keys = ("model_name", "accuracy", "roc_auc", "train_samples", "test_samples", "date_range")
    return {
        "available": True, "as_of_date": x["as_of_date"], "up_probability": probability,
        "signal": "偏强" if probability >= 55 else "偏弱" if probability <= 45 else "震荡中性",
        "factors": _factors(x), "model_meta": {k: bundle[k] for k in keys}, "disclaimer": DISCLAIMER,
    }


if __name__ == "__main__":
    result = train_model()
    print(result["date_range"], "训练", result["train_samples"], "测试", result["test_samples"])
    for name, metrics in result["comparison"].items():
        print(name, metrics)
    print("按测试集 AUC 选中", result["model_name"], "已保存至 data/model/trend_model.joblib")
