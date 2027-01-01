"""核对多周期预测，比较共同样本、所有可评分样本与无重叠交易日起点。"""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.backtest import csv
from ml.collect_history import ROOT, digest
from ml.horizons import BAND, CONFIDENCE, HORIZONS, KEYS, LAST_DAY, MODELS, TASKS

NAMES = {"direction": "涨跌", "ternary": "涨跌与中性", "relative": "相对沪深300"}


def score(frame):
    y = frame.target.to_numpy()
    pred = frame.prediction.to_numpy()
    if not len(y) or pd.isna(y).any():
        raise ValueError("评分要求有效标签")
    hits = pred == y
    up = frame.p_up.to_numpy() >= CONFIDENCE
    down = frame.p_down.to_numpy() >= CONFIDENCE
    signal = up | down
    prior = frame.majority.to_numpy() == y

    def rate(correct, mask):
        return float(correct[mask].mean()) if mask.any() else None

    return dict(samples=len(frame), dates=frame.trade_date.nunique(),
                accuracy=float(hits.mean()), baseline_accuracy=float(prior.mean()),
                balanced_accuracy=float(np.mean([hits[y == c].mean() for c in np.unique(y)])),
                neutral_share=float((y == 0).mean()), predicted_neutral=float((pred == 0).mean()),
                signal_samples=int(signal.sum()), signal_hits=int(hits[signal].sum()),
                signal_accuracy=rate(hits, signal), coverage=float(signal.mean()),
                signal_baseline=rate(prior, signal), up_count=int(up.sum()), down_count=int(down.sum()),
                up_accuracy=rate(hits, up), down_accuracy=rate(hits, down),
                direction_only_accuracy=rate(hits, pred != 0), direction_only_coverage=float((pred != 0).mean()))


def intervals(frame):
    """各折内以连续 20 日为循环块，同期股票一起抽取；固定预测下的描述性区间。"""
    rng = np.random.default_rng(42)
    signal = ((frame.p_up >= CONFIDENCE) | (frame.p_down >= CONFIDENCE)).astype(int)
    hit = (frame.target == frame.prediction).astype(int)
    prior = (frame.target == frame.majority).astype(int)
    daily = pd.DataFrame(dict(n=1, hits=hit, gain=hit - prior, signals=signal, correct=hit * signal,
                              signal_gain=(hit - prior) * signal))
    daily = daily.groupby([frame.fold, frame.trade_date]).sum()
    draws = np.zeros((2000, 6))
    for _, block in daily.groupby(level=0):
        n = len(block)
        starts = rng.integers(n, size=(len(draws), (n + 19) // 20))
        days = (starts[:, :, None] + np.arange(20)) % n
        draws += block.to_numpy()[days.reshape(len(draws), -1)[:, :n]].sum(axis=1)
    n, hits, gain, signals, correct, signal_gain = draws.T
    active = signals > 0
    for key, values in [("accuracy", hits / n), ("gain_vs_majority", gain / n),
                        ("coverage", signals / n), ("signal_accuracy", correct[active] / signals[active]),
                        ("signal_gain_vs_majority", signal_gain[active] / signals[active])]:
        lo, hi = np.quantile(values, [.025, .975]) if len(values) else (None, None)
        yield dict(metric=key, lower=lo, upper=hi, draws=len(values))


def read_predictions(folder, name, task, horizon):
    with (folder / f"{name}_{task}_T{horizon}.csv").open(encoding="utf-8-sig") as src:
        frame = pd.read_csv(src, dtype={"symbol": str}, converters={k: float for k in ("p_up", "p_down", "p_flat")})
    p = frame[["p_down", "p_flat", "p_up"]].to_numpy()
    if (not np.isfinite(p).all() or (p < 0).any() or not np.allclose(p.sum(axis=1), 1)
            or not np.array_equal(frame.prediction, p.argmax(axis=1) - 1)
            or frame.duplicated(KEYS).any() or not frame.trade_date.lt(frame.label_date).all()
            or frame.label_date.max() > LAST_DAY):
        raise ValueError("预测文件存在重复、概率异常或日期越界")
    return frame


def chinese_table(summary):
    display = summary.copy()
    display["task"] = display.task.map(NAMES)
    display["horizon"] = "T+" + display.horizon.astype(str)
    labels = dict(task="任务", horizon="周期", model="模型", features="特征数", samples="样本数",
                  accuracy="准确率", baseline_accuracy="训练多数类准确率", balanced_accuracy="平衡准确率",
                  signal_accuracy="明确信号胜率", signal_baseline="相同信号的训练多数类胜率",
                  coverage="覆盖率", signal_samples="信号数", signal_hits="命中数",
                  up_count="强信号数", up_accuracy="强信号胜率", down_count="弱信号数", down_accuracy="弱信号胜率",
                  neutral_share="中性真实占比", predicted_neutral="中性预测占比")
    for key in labels:
        if key.endswith("accuracy") or key in ("coverage", "signal_baseline", "neutral_share", "predicted_neutral"):
            display[key] = (display[key] * 100).round(2)
            labels[key] += "(%)"
    return display[list(labels)].rename(columns=labels)


def report(batch):
    folder = ROOT / batch / "horizons"
    with (folder / "protocol.json").open(encoding="utf8") as src:
        spec = json.load(src)
    path = folder.parent / "ablation" / "hs300.csv"
    if (spec["band"] != BAND or spec["confidence"] != CONFIDENCE or spec["models"] != MODELS
            or any(digest(folder / k) != spec["hashes"][k] for k in ("features.csv", "closes.csv"))
            or spec["last_day"] != LAST_DAY or digest(path) != spec["index_sha256"]):
        raise ValueError("实验协议或交易日历不一致")
    with path.open(encoding="utf-8-sig") as src:
        market = pd.read_csv(src).set_index("trade_date").close.sort_index()
    calendar = market.index.to_series()
    with (folder / "closes.csv").open(encoding="utf-8-sig") as src:
        prices = pd.read_csv(src, dtype={"symbol": str}).set_index(KEYS).close
    with (folder / "windows.csv").open(encoding="utf-8-sig") as src:
        audit = pd.read_csv(src)
    if (len(audit) != 16 or not audit.last_train_label.lt(audit["first"]).all()
            or audit.last_label.max() > LAST_DAY):
        raise ValueError("训练标签越界或窗口不完整")
    # 先冻结全部预测，再取四个周期都能观测到终点的样本交集，仅供配对评分。
    references, targets, common = {}, {}, None
    for h in HORIZONS:
        ref = read_predictions(folder, "RF", "direction", h)
        expected = ref.trade_date.map(calendar.shift(-h))
        if not expected.equals(ref.label_date):
            raise ValueError("标签未按交易日历对齐")
        # 独立复核保存的收盘价及指数端点，不使用模型文件中的收益计算真实类别。
        before = prices.reindex(pd.MultiIndex.from_frame(ref[KEYS])).to_numpy()
        after = prices.reindex(pd.MultiIndex.from_arrays([expected, ref.symbol], names=KEYS)).to_numpy()
        stock = np.round((after / before - 1) * 100, 10)
        bench = (expected.map(market) / ref.trade_date.map(market) - 1) * 100
        np.testing.assert_allclose(stock, ref.stock_return, atol=1e-9)
        np.testing.assert_allclose(bench, ref.market_return, atol=1e-9)
        targets[h] = pd.DataFrame(dict(direction=np.where(after > before, 1, -1),
                                       ternary=(stock >= BAND).astype(int) - (stock <= -BAND).astype(int),
                                       relative=np.where(np.round(stock - bench, 10) > 0, 1, -1)))
        targets[h].loc[np.isnan(stock), :] = np.nan
        for i, window in enumerate(spec["folds"], 1):
            block = ref[ref.fold == i]
            if block.trade_date.min() != window["start"] or block.label_date.max() > window["end"]:
                raise ValueError("验证期越界")
        if common is None:
            common = ref.target.notna()
        else:
            pd.testing.assert_frame_equal(ref[KEYS + ["fold"]], references[1][KEYS + ["fold"]])
            common &= ref.target.notna()
        references[h] = ref

    pooled, full, folds, offsets, bands = [], [], [], [], []
    for task in TASKS:
        for h in HORIZONS:
            ref = references[h]
            for name, cols in MODELS.items():
                frame = read_predictions(folder, name, task, h)
                checks = KEYS + ["label_date", "stock_return", "market_return", "fold", "offset"]
                pd.testing.assert_frame_equal(frame[checks], ref[checks])
                np.testing.assert_equal(frame.target.to_numpy(), targets[h][task].to_numpy())
                valid = frame.loc[common]
                tag = dict(task=task, horizon=h, model=name, features=len(cols))
                pooled.append(dict(**tag, **score(valid)))
                full.append(dict(**tag, **score(frame.dropna(subset=["target"]))))
                for i, block in valid.groupby("fold"):
                    folds.append(dict(**tag, fold=i, **score(block)))
                for i, block in valid.groupby("offset"):
                    offsets.append(dict(**tag, offset=i, **score(block)))
                bands.extend(dict(**tag, **row) for row in intervals(valid))
    summary = pd.DataFrame(pooled)
    csv(folder, "comparison.csv", chinese_table(summary))
    for filename, rows in [("summary", pooled), ("all_available", full), ("fold_metrics", folds),
                           ("nonoverlap", offsets), ("intervals", bands)]:
        csv(folder, f"{filename}.csv", pd.DataFrame(rows))
    print(summary[["task", "horizon", "model", "accuracy", "signal_accuracy", "coverage"]].round(5).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="第一阶段批次标识")
    report(parser.parse_args().end.isoformat())
