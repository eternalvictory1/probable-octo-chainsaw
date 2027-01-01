"""只在既有开发集内按时间调参、校准并选择信号阈值。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import date
import json
import os
from pathlib import Path
import sys

if __name__ in ("__main__", "__mp_main__"):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "data/ml/.stage3-libs"))
    for variable in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[variable] = "2"

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml.ablation import LAST_LABEL, variants
from ml.backtest import csv, period, rolling, save_json
from ml.collect_history import ROOT, digest

SETS = ("base", "without_structure", "without_market", "full")
GRIDS = {
    "RF": [dict(n_estimators=100, max_depth=d, min_samples_leaf=n)
           for d, n in [(5, 5), (3, 50), (7, 30)]],
    "Logistic": [dict(alpha=a) for a in (1.0, 0.1, 10.0)],
    "HistGB": [dict(max_iter=n, max_leaf_nodes=l, learning_rate=r, l2_regularization=reg)
               for n, l, r, reg in [(60, 7, .05, 1), (40, 4, .04, 5), (80, 12, .03, 10)]],
    "LightGBM": [dict(n_estimators=n, num_leaves=l, learning_rate=r, reg_lambda=reg)
                 for n, l, r, reg in [(60, 7, .05, 1), (40, 4, .04, 5), (80, 12, .03, 10)]],
    "CatBoost": [dict(iterations=n, depth=d, learning_rate=r, l2_leaf_reg=reg)
                 for n, d, r, reg in [(60, 4, .05, 3), (40, 3, .04, 5), (80, 5, .03, 10)]],
}
THRESHOLDS = [(48, 52), (45, 55), (43, 57), (40, 60), (35, 65)]


def estimator(name, params):
    if name == "Logistic":
        return make_pipeline(StandardScaler(), LogisticRegression(random_state=42, max_iter=500, **params))
    if name == "RF":
        return RandomForestClassifier(random_state=42, n_jobs=3, **params)
    if name == "HistGB":
        return HistGradientBoostingClassifier(random_state=42, early_stopping=False, **params)
    if name == "LightGBM":
        from lightgbm import LGBMClassifier
        return LGBMClassifier(random_state=42, n_jobs=2, verbosity=-1, deterministic=True,
                              force_col_wise=True, **params)
    if name == "CatBoost":
        from catboost import CatBoostClassifier
        return CatBoostClassifier(random_seed=42, thread_count=2, verbose=False,
                                  allow_writing_files=False, has_time=True, **params)
    raise ValueError(name)


def development(batch):
    folder = ROOT / batch / "ablation"
    with (folder / "report.json").open(encoding="utf8") as src:
        report = json.load(src)
    path = folder / "development.csv"
    if report["development"]["last_label"] > LAST_LABEL or digest(path) != report["data_sha256"]:
        raise ValueError("开发期越界或校验失败")
    cols = variants()["full"]
    with path.open(encoding="utf-8-sig") as src:
        data = pd.read_csv(src, dtype={"symbol": str}, engine="python",
                           usecols=["symbol", "trade_date", "next_date", "target", *cols],
                           converters={name: float for name in cols})
    data = data.sort_values(["trade_date", "symbol"]).reset_index(drop=True)
    if (not data.trade_date.lt(data.next_date).all() or data.next_date.max() > LAST_LABEL
            or data.duplicated(["trade_date", "symbol"]).any() or period(data) != report["development"]
            or any(variants()[k] != report["variants"][k] for k in SETS)):
        raise ValueError("开发样本与第二阶段不一致")
    if [dict(train=period(t), validation=period(v)) for t, v in rolling(data)] != report["folds"]:
        raise ValueError("外层滚动窗口变化")
    return data, report["data_sha256"]


def windows(train):
    """两个内层滚动调参段，之后三个独立时段分别拟合、选校准器、选阈值。"""
    dates = sorted(train.trade_date.unique())
    if len(dates) < 220 or train.next_date.max() > LAST_LABEL:
        raise ValueError("内层窗口过短或标签越界")
    cuts = [dates[-n] for n in (165, 135, 105, 65, 35)]
    blocks = {}
    for key, start, stop in zip(("fit", "tune1", "tune2", "cal_fit", "cal_pick", "threshold"),
                                [dates[0], *cuts], [*cuts, None]):
        block = train[train.trade_date >= start]
        if stop:
            block = block[(block.trade_date < stop) & (block.next_date < stop)]
        if block.target.nunique() != 2:
            raise ValueError(f"{key} 无法评价两类标签")
        blocks[key] = block
    return blocks


def signals(y, p, low, high):
    up, down = p >= high, p <= low
    mask = up | down
    count = int(mask.sum())
    hits = int(((up & (y == 1)) | (down & (y == 0))).sum())
    return dict(signal_samples=count, signal_hits=hits, signal_accuracy=hits / count if count else None,
                coverage=count / len(y), up_samples=int(up.sum()), down_samples=int(down.sum()))


def threshold_search(y, p):
    scores = [dict(low=lo, high=hi, **signals(y, p, lo / 100, hi / 100)) for lo, hi in THRESHOLDS]
    valid = [s for s in scores if s["coverage"] >= .05 and s["signal_samples"] >= 100]
    best = max(valid, key=lambda s: (s["signal_accuracy"], s["coverage"])) if valid else scores[0]
    return best, scores, not valid


def calibrators(p, y):
    # 缩放输入至百分点，避免对很窄的概率区间过度正则化。
    def scale(x):
        return ((x - .5) * 100).reshape(-1, 1)
    sigmoid = LogisticRegression(random_state=42, max_iter=500).fit(scale(p), y)
    iso = IsotonicRegression(out_of_bounds="clip").fit(p, y)
    return {"tuned": lambda x: x, "sigmoid": lambda x: sigmoid.predict_proba(scale(x))[:, 1],
            "isotonic": iso.predict}


def optimize(train, future_x, cols, name):
    """外层只传入特征，不接受验证标签。每个决策只依赖此前日期。"""
    parts = windows(train)
    grid = GRIDS[name]

    def fit(i, data):
        return estimator(name, grid[i]).fit(data[cols], data.target)

    scores = []
    for i in range(len(grid)):
        auc = []
        for key in ("tune1", "tune2"):
            valid = parts[key]
            prior = train[train.next_date < valid.trade_date.min()]
            pred = fit(i, prior).predict_proba(valid[cols])[:, 1]
            auc.append(float(roc_auc_score(valid.target, pred)))
        scores.append(dict(index=i, auc=auc, mean_auc=float(np.mean(auc))))
    best = max(scores, key=lambda x: x["mean_auc"])
    chosen = best["index"]

    # 冻结调参后的模型，用后续三个互不重叠的窗口产生真正的样本外概率。
    cal, pick, threshold = (parts[k] for k in ("cal_fit", "cal_pick", "threshold"))
    frozen = fit(chosen, train[train.next_date < cal.trade_date.min()])
    p_fit, p_pick, p_threshold = [frozen.predict_proba(df[cols])[:, 1] for df in (cal, pick, threshold)]
    maps = calibrators(p_fit, cal.target.to_numpy())
    brier = {key: float(np.mean((transform(p_pick) - pick.target.to_numpy()) ** 2))
             for key, transform in maps.items()}
    method = min(brier, key=brier.get)
    limits, tests, fallback = threshold_search(threshold.target.to_numpy(), maps[method](p_threshold))
    decision = dict(grid_scores=scores, selected=chosen, inner_auc=best["mean_auc"],
                    brier=brier, calibration=method, threshold_scores=tests,
                    low=limits["low"], high=limits["high"], fallback=fallback)
    # 决策已固定。按外层可见历史重训基模型，校准映射和阈值保持冻结。
    original = fit(0, train).predict_proba(future_x)[:, 1]
    tuned = original if chosen == 0 else fit(chosen, train).predict_proba(future_x)[:, 1]
    predictions = {"original": original, **{key: transform(tuned) for key, transform in maps.items()}}
    return decision, predictions


def run_set(batch, key):
    folder = ROOT / batch / "optimization"
    cols = variants()[key]
    data, _ = development(batch)
    for name in GRIDS:
        tag = f"{name}_{len(cols)}"
        if (folder / f"{tag}.json").exists():
            continue
        frames, decisions = [], []
        for i, (train, valid) in enumerate(rolling(data), 1):
            decision, predictions = optimize(train, valid[cols], cols, name)
            frames.append(valid[["symbol", "trade_date", "next_date", "target"]].assign(
                fold=i, **predictions))
            decisions.append(dict(fold=i, **decision))
        csv(folder, f"{tag}.csv", pd.concat(frames, ignore_index=True))
        save_json(folder, f"{tag}.json", decisions)
        print(tag, "finished", flush=True)


def run(batch):
    import lightgbm
    import catboost

    data, checksum = development(batch)
    folder = ROOT / batch / "optimization"
    folder.mkdir(exist_ok=True)
    protocol = dict(data_sha256=checksum, features={k: variants()[k] for k in SETS}, grids=GRIDS,
                    thresholds=[list(pair) for pair in THRESHOLDS], min_coverage=.05, min_signals=100,
                    versions=dict(sklearn=sklearn.__version__, catboost=catboost.__version__,
                                  lightgbm=lightgbm.__version__, pandas=pd.__version__, numpy=np.__version__),
                    folds=[dict(train=period(t), validation=period(v),
                                inner={k: period(x) for k, x in windows(t).items()}) for t, v in rolling(data)])
    if (folder / "protocol.json").exists():
        with (folder / "protocol.json").open(encoding="utf8") as src:
            if json.load(src) != protocol:
                raise ValueError("实验设置已改变，不能混用历史结果")
    else:
        save_json(folder, "protocol.json", protocol)
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(run_set, [batch] * len(SETS), SETS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="第一阶段批次标识")
    run(parser.parse_args().end.isoformat())
