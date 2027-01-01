"""从第三阶段的冻结预测与内层选择记录核算外层验证成绩，不重训模型。"""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.ablation import variants
from ml.backtest import csv, rolling
from ml.collect_history import ROOT
from ml.optimization import GRIDS, SETS, THRESHOLDS, development, signals

KEYS = ["symbol", "trade_date", "next_date", "target", "fold"]
PROBS = ["original", "tuned", "sigmoid", "isotonic"]


def score(y, p, low=.45, high=.55):
    stats = signals(y, p, low, high)
    pred = p > .5
    up, down = p >= high, p <= low
    active = up | down
    stats.update(samples=len(y), accuracy=float((pred == y).mean()),
                 roc_auc=float(roc_auc_score(y, p)), brier=float(np.mean((p - y) ** 2)),
                 non_up_on_signals=float((y[active] == 0).mean()) if active.any() else None,
                 up_accuracy=float(y[up].mean()) if up.any() else None,
                 down_accuracy=float(1 - y[down].mean()) if down.any() else None)
    return stats


def strategy(frame, decisions):
    """校准与阈值均按折读取，不根据外层预测结果选择。"""
    frame = frame.copy()
    for d in decisions:
        mask = frame.fold == d["fold"]
        frame.loc[mask, "calibrated"] = frame.loc[mask, d["calibration"]]
        frame.loc[mask, "low"] = d["low"] / 100
        frame.loc[mask, "high"] = d["high"] / 100
    if frame[["calibrated", "low", "high"]].isna().any().any():
        raise ValueError("决策记录不完整")
    return frame


def compare(frame, tag):
    y = frame.target.to_numpy()
    for stage in [*PROBS, "calibrated", "optimized"]:
        if stage == "optimized":
            stats = score(y, frame.calibrated.to_numpy(), frame.low.to_numpy(), frame.high.to_numpy())
        else:
            stats = score(y, frame[stage].to_numpy())
        yield dict(model=tag, stage=stage, **stats)


def reliability(frame, tag):
    for stage in ("tuned", "sigmoid", "isotonic", "calibrated"):
        groups = np.minimum((frame[stage] * 20).astype(int), 19)
        for bucket, block in frame.groupby(groups):
            yield dict(model=tag, stage=stage, lower=bucket / 20, upper=(bucket + 1) / 20,
                       samples=len(block), probability=block[stage].mean(), actual=block.target.mean())


def comparison(summary):
    """每个组合一行，按实验顺序并列显示百分比，空白表示没有信号。"""
    rows = []
    for tag, block in summary.groupby("model", sort=False):
        if tag == "training_prior":
            continue
        name, count = tag.rsplit("_", 1)
        row = {"模型": name if tag != "inner_selection" else "每折内层选模",
               "特征数": count if tag != "inner_selection" else "按折变化"}
        results = block.set_index("stage")
        for stage, label in [("original", "初始"), ("tuned", "调参"),
                             ("calibrated", "校准选择"), ("optimized", "阈值选择")]:
            for key, metric in [("accuracy", "准确率"), ("signal_accuracy", "明确信号胜率"),
                                ("coverage", "覆盖率")]:
                row[f"{label}{metric}(%)"] = round(results.loc[stage, key] * 100, 2)
        final = results.loc["optimized"]
        row["信号数"] = final.signal_samples
        row["命中数"] = final.signal_hits
        row["同批信号全部判不涨的命中率(%)"] = round(final.non_up_on_signals * 100, 2)
        rows.append(row)
    return pd.DataFrame(rows)


def report(batch):
    folder = ROOT / batch / "optimization"
    data, checksum = development(batch)
    with (folder / "protocol.json").open(encoding="utf8") as src:
        protocol = json.load(src)
    if checksum != protocol["data_sha256"]:
        raise ValueError("开发数据不匹配")
    folds = list(rolling(data))
    expected = pd.concat([v.assign(fold=i)[KEYS] for i, (_, v) in enumerate(folds, 1)], ignore_index=True)
    frames, choices, decisions = {}, {}, []
    for name in GRIDS:
        for key in SETS:
            tag = f"{name}_{len(variants()[key])}"
            with (folder / f"{tag}.json").open(encoding="utf8") as src:
                records = json.load(src)
            if [d["fold"] for d in records] != [1, 2, 3, 4]:
                raise ValueError(f"{tag} 折次不完整")
            with (folder / f"{tag}.csv").open(encoding="utf-8-sig") as src:
                frame = pd.read_csv(src, dtype={"symbol": str}, converters={k: float for k in PROBS})
            pd.testing.assert_frame_equal(frame[KEYS], expected)
            if not ((frame[PROBS] >= 0) & (frame[PROBS] <= 1)).all().all():
                raise ValueError(f"{tag} 概率越界")
            frames[tag] = strategy(frame, records)
            for d in records:
                i = d["fold"]
                if i not in choices or d["inner_auc"] > choices[i][0]:
                    choices[i] = d["inner_auc"], tag
                decisions.append(dict(model=tag, fold=i, inner_auc=d["inner_auc"], grid=d["selected"],
                                      calibration=d["calibration"], low=d["low"], high=d["high"],
                                      fallback=d["fallback"]))
    # 跨模型策略只比较每折选参窗口的两段平均 AUC。不得按外层成绩挑选。
    frames["inner_selection"] = pd.concat([
        frames[tag].loc[frames[tag].fold == fold].assign(selected_model=tag)
        for fold, (_, tag) in choices.items()], ignore_index=True)
    csv(folder, "selected_predictions.csv", frames["inner_selection"])
    for row in decisions:
        row["selected"] = choices[row["fold"]][1] == row["model"]
    csv(folder, "decisions.csv", pd.DataFrame(decisions))

    summary, by_fold, bins, fixed = [], [], [], []
    for tag, frame in frames.items():
        summary.extend(compare(frame, tag))
        bins.extend(reliability(frame, tag))
        for i, block in frame.groupby("fold"):
            by_fold.extend(dict(fold=i, **s) for s in compare(block, tag))
        for lo, hi in THRESHOLDS:
            stats = signals(frame.target.to_numpy(), frame.calibrated.to_numpy(), lo / 100, hi / 100)
            fixed.append(dict(model=tag, low=lo, high=hi, **stats))

    base = pd.concat([valid.assign(p=float(train.target.mean())) for train, valid in folds])
    summary.append(dict(model="training_prior", stage="reference",
                        **score(base.target.to_numpy(), base.p.to_numpy())))
    for filename, rows in [("summary", summary), ("fold_metrics", by_fold),
                           ("reliability", bins), ("thresholds", fixed)]:
        csv(folder, f"{filename}.csv", pd.DataFrame(rows))
    csv(folder, "comparison.csv", comparison(pd.DataFrame(summary)))
    print(pd.DataFrame(summary).query("stage == 'optimized' or model == 'RF_11'")[
        ["model", "stage", "accuracy", "signal_accuracy", "coverage", "signal_samples", "brier"]
    ].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="第一阶段批次标识")
    report(parser.parse_args().end.isoformat())
