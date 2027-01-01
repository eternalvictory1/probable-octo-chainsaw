"""独立历史库的四折扩展窗口验证与一次留出测试。"""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import balanced_accuracy_score, brier_score_loss

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.collect_history import ROOT, digest
from ml.features import FEATURES, add_features
from ml.history_store import read_history, snapshot
from ml.trend_model import STRONG, WEAK, _evaluate, _select_model, candidates

BASELINE = "多数类基线"


def samples(raw):
    """只预测股票池下一交易日，排除停牌跨日标签。"""
    dates = sorted(pd.to_datetime(raw.trade_date).dt.strftime("%Y-%m-%d").unique())
    next_session = dict(zip(dates, dates[1:]))
    data = add_features(raw).dropna(subset=FEATURES)
    data = data[data.next_date == data.trade_date.map(next_session)]
    return data.sort_values(["trade_date", "symbol"]).reset_index(drop=True)


def split(data):
    dates = sorted(data.trade_date.unique())
    if len(dates) < 30:
        raise ValueError("可用交易日过少")
    boundary = dates[int(len(dates) * 0.8)]
    dev = data[(data.trade_date < boundary) & (data.next_date < boundary)]
    test = data[data.trade_date >= boundary]
    return dev, test


def rolling(dev):
    dates = sorted(dev.trade_date.unique())
    for block in np.array_split(dates[len(dates) // 2:], 4):
        train = dev[(dev.trade_date < block[0]) & (dev.next_date < block[0])]
        valid = dev[dev.trade_date.isin(block)]
        if train.empty or valid.empty or train.next_date.max() >= valid.trade_date.min():
            raise ValueError("滚动窗口为空或标签越界")
        yield train, valid


def predict(model, data, features=FEATURES):
    frame = data[["symbol", "trade_date", "next_date", "target"]].copy()
    frame["probability"] = model.predict_proba(data[features])[:, 1]
    frame["prediction"] = model.predict(data[features])
    return frame


def metrics(frame):
    y = frame.target.to_numpy()
    p = frame.probability.to_numpy()
    pred = frame.prediction.to_numpy()
    result = _evaluate(y, pred, p)
    result.update(samples=len(y), coverage=result["signal_samples"] / len(y),
                  balanced_accuracy=float(balanced_accuracy_score(y, pred)),
                  brier=float(brier_score_loss(y, p)))
    for key, mask, label in [("up", p >= STRONG, 1), ("down", p <= WEAK, 0)]:
        result[key + "_samples"] = int(mask.sum())
        result[key + "_accuracy"] = float((y[mask] == label).mean()) if mask.any() else None
    return result


def period(data):
    return dict(start=data.trade_date.min(), end=data.trade_date.max(),
                last_label=data.next_date.max(), days=data.trade_date.nunique(), rows=len(data))


def validate(dev):
    predictions, folds = [], []
    for i, (train, valid) in enumerate(rolling(dev), 1):
        scores = {}
        for name, model in candidates().items():
            model.fit(train[FEATURES], train.target)
            frame = predict(model, valid)
            scores[name] = metrics(frame)
            predictions.append(frame.assign(fold=i, model=name))
        folds.append(dict(fold=i, train=period(train), validation=period(valid), scores=scores))
        print("完成滚动验证", i, period(valid), flush=True)
    oof = pd.concat(predictions, ignore_index=True)
    pooled = {name: metrics(frame) for name, frame in oof.groupby("model", sort=False)}
    return _select_model(pooled), pooled, folds, oof


def csv(folder, name, frame):
    with (folder / name).open("w", encoding="utf-8-sig", newline="") as out:
        frame.to_csv(out, index=False)


def save_json(folder, name, obj):
    with (folder / name).open("x", encoding="utf8") as out:
        json.dump(obj, out, indent=2, ensure_ascii=False, allow_nan=False)


def run(end):
    folder = ROOT / end
    if (folder / "selection.json").exists():
        raise FileExistsError("该批次已锁定选模结果，请查看现有记录，勿重复使用留出集")
    raw = read_history(end)
    _, expected = snapshot(end)
    raw["trade_date"] = raw.trade_date.astype(str)
    expected = expected.sort_values(["symbol", "trade_date"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(raw, expected[raw.columns], check_dtype=False, rtol=1e-12, atol=1e-12)
    data = samples(raw)
    dev, test = split(data)
    if dev.next_date.max() >= test.trade_date.min():
        raise ValueError("训练标签进入测试期")
    winner, scores, folds, oof = validate(dev)
    report = dict(as_of=end, manifest_sha256=digest(folder / "manifest.json"),
                  sklearn=sklearn.__version__, features=FEATURES, thresholds=[WEAK, STRONG],
                  train=period(dev), purged_rows=len(data) - len(dev) - len(test),
                  folds=folds, validation=scores, winner=winner)
    csv(folder, "features.csv", data)
    csv(folder, "train.csv", dev)
    csv(folder, "validation_predictions.csv", oof)
    models = candidates()
    for name in (winner, BASELINE):
        models[name].fit(dev[FEATURES], dev.target)
    with (folder / "model.joblib").open("wb") as out:
        joblib.dump(dict(model=models[winner], model_name=winner, features=FEATURES), out, compress=3)
    report["model_sha256"] = digest(folder / "model.joblib")
    save_json(folder, "selection.json", report)
    # 模型、标准化器和阈值均已固定，留出期只评估最终模型与预定基线。
    results, rows = {}, []
    for name in (winner, BASELINE):
        frame = predict(models[name], test)
        results[name] = metrics(frame)
        rows.append(frame.assign(model=name))
    csv(folder, "test.csv", test)
    csv(folder, "test_predictions.csv", pd.concat(rows, ignore_index=True))
    report.update(test=period(test), results=results)
    save_json(folder, "evaluation.json", report)
    print(winner, report["test"], results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    run(parser.parse_args().end.isoformat())
