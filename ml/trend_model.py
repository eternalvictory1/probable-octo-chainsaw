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
from ml.features import FEATURES, MIN_HISTORY, add_features, compute_latest_features
from ml.model_versions import now_cn, register, register_existing

MODEL_PATH = ROOT / "data" / "model" / "trend_model.joblib"
DISCLAIMER = "基于历史量价特征的统计参考，不构成任何投资建议"
_lock = threading.Lock()
_cache = {}
WEAK, STRONG = 0.45, 0.55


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


def _evaluate(target, pred, probabilities):
    """使用原始概率判断明确信号，中性样本仅参与全量指标。"""
    mask = (probabilities >= STRONG) | (probabilities <= WEAK)
    count = int(mask.sum())
    return {
        "accuracy": float(accuracy_score(target, pred)),
        "roc_auc": float(roc_auc_score(target, probabilities)),
        "f1": float(f1_score(target, pred, zero_division=0)),
        "signal_samples": count,
        "signal_accuracy": float(accuracy_score(target[mask], probabilities[mask] >= STRONG)) if count else None,
    }


def _select_model(scores):
    baseline = scores["多数类基线"]["accuracy"]
    candidates = [name for name in scores if name != "多数类基线"]
    eligible = [name for name in candidates
                if scores[name]["accuracy"] >= baseline and scores[name]["signal_samples"] > 0]
    return max(eligible or candidates, key=lambda name: scores[name]["roc_auc"])


def candidates():
    """每轮返回全新模型，避免复用已拟合的标准化器和分类器。"""
    return {
        "多数类基线": DummyClassifier(strategy="most_frequent", random_state=42),
        "逻辑回归": make_pipeline(StandardScaler(), LogisticRegression(random_state=42, max_iter=500)),
        "随机森林": RandomForestClassifier(n_estimators=100, max_depth=5, min_samples_leaf=5, random_state=42),
        "梯度提升树": GradientBoostingClassifier(n_estimators=60, max_depth=2, random_state=42),
    }


def train_model(model_path=MODEL_PATH):
    # 排除当日尚未收盘或可能为盘中缓存的日线，记录实际使用到的最晚标签日。
    with database.engine.connect() as conn:
        raw = pd.read_sql(text("SELECT symbol, trade_date, close, volume, change_pct FROM daily_quotes "
                               "WHERE trade_date < :today"), conn, params={"today": now_cn().date().isoformat()})
    train, test = split_by_date(add_features(raw).dropna(subset=FEATURES))
    models = candidates()
    scores = {}
    for name, model in models.items():
        model.fit(train[FEATURES], train.target)
        pred = model.predict(test[FEATURES])
        scores[name] = _evaluate(test.target.to_numpy(), pred, model.predict_proba(test[FEATURES])[:, 1])
    best = _select_model(scores)
    winner = models[best]
    estimator = winner.steps[-1][1] if hasattr(winner, "steps") else winner
    bundle = {
        "trained_at": now_cn().isoformat(), "label_through": str(test.next_date.max()),
        "baseline_up": int(train.target.mean() > .5),
        "model": winner, "features": FEATURES, "model_name": best,
        "model_name_en": type(estimator).__name__, **scores[best],
        "baseline_accuracy": scores["多数类基线"]["accuracy"], "comparison": scores,
        "train_samples": len(train), "test_samples": len(test),
        "date_range": {"train": [train.trade_date.min(), train.trade_date.max()],
                       "test": [test.trade_date.min(), test.trade_date.max()]},
    }
    path = Path(model_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    register_existing(path)
    # 同目录原子替换，避免服务读到训练过程中尚未写完的文件。
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with temp.open("wb") as out:
            joblib.dump(bundle, out, compress=3)
        register(temp, bundle)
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
            if bundle.get("features") != FEATURES or not {"signal_accuracy", "signal_samples"} <= bundle.keys():
                bundle = train_model(path)
                stamp = path.stat().st_mtime_ns
            _cache[path] = stamp, bundle
        return _cache[path][1]


def _factors(x):
    def percent(label, value):
        return {"label": label, "value": f"{value:+.2f}%",
                "stance": "up" if value > 0 else "down" if value < 0 else "flat"}

    bias, trend, ratio = x["ma5_bias"], x["ma_trend"], x["volume_ratio"]
    volume = "放量" if ratio >= 1.2 else "缩量" if ratio <= 0.8 else "量能平稳"
    rsi = x["rsi_6"]
    label = "RSI 超买" if rsi >= 70 else "RSI 超卖" if rsi <= 30 else "RSI 中性"
    return [
        percent("站上 MA5" if bias > 0 else "低于 MA5" if bias < 0 else "持平 MA5", bias),
        percent("MA5 > MA10" if trend > 0 else "MA5 < MA10" if trend < 0 else "均线持平", trend),
        {"label": volume, "value": f"{ratio:.2f}x", "stance": "flat"},
        percent("近 5 日", x["return_5d"]),
        {"label": label, "value": f"{rsi:.1f}", "stance": "up" if rsi >= 70 else "down" if rsi <= 30 else "flat"},
    ]


def predict_stock_trend(quotes, model_path=MODEL_PATH):
    x = compute_latest_features(pd.DataFrame(quotes))
    if x is None:
        return {"available": False, "message": f"有效行情不足 {MIN_HISTORY} 个交易日，暂无法计算趋势"}
    try:
        bundle = _load(Path(model_path))
        sample = pd.DataFrame([x], columns=bundle["features"])
        probability = float(bundle["model"].predict_proba(sample)[0, 1])
    except Exception:
        logging.exception("趋势模型加载或推理失败")
        return {"available": False, "message": "趋势模型暂不可用，请检查历史样本或重新训练后重试"}
    keys = ("model_name", "accuracy", "roc_auc", "signal_accuracy", "signal_samples",
            "train_samples", "test_samples", "date_range")
    now = now_cn()
    reference_only = (x["as_of_date"] != now.date().isoformat() or now.hour < 15
                      or (bundle.get("label_through") or x["as_of_date"]) >= x["as_of_date"])
    return {
        "reference_only": reference_only,
        "available": True, "as_of_date": x["as_of_date"], "up_probability": round(probability * 100, 1),
        "signal": "偏强" if probability >= STRONG else "偏弱" if probability <= WEAK else "震荡中性",
        "factors": _factors(x), "model_meta": {k: bundle[k] for k in keys}, "disclaimer": DISCLAIMER,
    }


if __name__ == "__main__":
    result = train_model()
    print(result["date_range"], "训练", result["train_samples"], "测试", result["test_samples"])
    for name, metrics in result["comparison"].items():
        print(name, metrics)
    print("选中", result["model_name"], "已保存至 data/model/trend_model.joblib")
