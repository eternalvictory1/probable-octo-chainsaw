"""固定第一阶段开发窗口和随机森林，仅比较特征，禁止访问已评估测试期。"""
import argparse
from datetime import date
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import sklearn
from sqlalchemy import text

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.backtest import csv, metrics, period, predict, rolling, samples, save_json
from ml.collect_history import ROOT, digest
from ml.context_features import EXTRA, GROUPS, context_features
from ml.features import FEATURES
from ml.history_store import history_engine
from ml.trend_model import STRONG, WEAK, candidates

# 既有实验已查看过 2026-06-05 起的留出期。即使换用其他批次也不能越过上限。
LAST_LABEL = "2026-06-04"
MODEL = "随机森林"


def bounds(selection):
    train = selection["train"]
    end, label = train["end"], train["last_label"]
    if not date.fromisoformat(end) < date.fromisoformat(label) <= date.fromisoformat(LAST_LABEL):
        raise ValueError("开发期日期越界，禁止使用已评估的独立测试集")
    if selection["features"] != FEATURES or selection["thresholds"] != [WEAK, STRONG]:
        raise ValueError("原始特征或信号阈值已变化")
    return end, label


def read_development(batch, label):
    if date.fromisoformat(label) > date.fromisoformat(LAST_LABEL):
        raise ValueError("仅允许读取开发期")
    with history_engine().connect() as db:
        quotes = pd.read_sql(text("""
            SELECT q.symbol, p.industry, q.trade_date, q.open, q.high, q.low, q.close,
                   q.amount, q.volume, q.change_pct
            FROM ml_daily_quotes q JOIN ml_stock_pool p
              ON q.as_of=p.as_of AND q.symbol=p.symbol
            WHERE q.as_of=:batch AND q.trade_date <= :label
            ORDER BY q.symbol, q.trade_date
        """), db, params={"batch": batch, "label": label})
    quotes["trade_date"] = quotes.trade_date.astype(str)
    if quotes.symbol.nunique() != 100 or quotes.trade_date.max() != label or quotes.industry.isna().any():
        raise ValueError("开发期行情或行业数据不完整")
    return quotes


def benchmark(folder, start, end):
    path = folder / "hs300.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig") as src:
            return pd.read_csv(src)
    import requests

    with requests.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                      params={"param": f"sh000300,day,{start},{end},640,"}, timeout=20) as response:
        response.raise_for_status()
        rows = response.json()["data"]["sh000300"]["day"]
    index = pd.DataFrame([(row[0], float(row[2])) for row in rows], columns=["trade_date", "close"])
    if index.empty or index.trade_date.min() != start or index.trade_date.max() != end:
        raise ValueError("沪深300日期范围异常")
    csv(folder, path.name, index)
    return index


def prepare(raw, index, selection):
    end, label = bounds(selection)
    if raw.trade_date.max() != label or index.trade_date.max() != end:
        raise ValueError("输入日期超出开发期或有缺失")
    # 不能先筛选有次日标签的股票，否则行业均值会提前获知次日停牌。
    context = context_features(raw[raw.trade_date <= end], index)
    base = samples(raw[["symbol", "trade_date", "close", "volume", "change_pct"]])
    if period(base) != selection["train"]:
        raise ValueError("开发集与第一阶段不一致")
    data = base.merge(context, on=["symbol", "trade_date"], validate="one_to_one", how="left")
    common = data.dropna(subset=EXTRA).reset_index(drop=True)
    if common.trade_date.nunique() != base.trade_date.nunique():
        raise ValueError("存在整日特征缺失，禁止移动原验证窗口")
    return common


def variants():
    return {
        "base": FEATURES,
        **{f"add_{key}": FEATURES + group for key, group in GROUPS.items()},
        "full": FEATURES + EXTRA,
        **{f"without_{key}": FEATURES + [x for x in EXTRA if x not in group]
           for key, group in GROUPS.items()},
    }


def paired_intervals(folder):
    """各折内按连续十个交易日配对重采样，同一天的所有股票整体保留。"""
    rng = np.random.default_rng(42)
    reference, intervals = None, []
    for name in variants():
        with (folder / f"{name}_predictions.csv").open(encoding="utf-8-sig") as src:
            frame = pd.read_csv(src, dtype={"symbol": str})
        keys = frame[["fold", "trade_date", "symbol", "next_date", "target"]]
        if keys.next_date.max() > LAST_LABEL or keys.duplicated(["symbol", "trade_date"]).any():
            raise ValueError("预测记录日期越界或样本重复")
        hit = frame.prediction == frame.target
        signal = (frame.probability >= STRONG) | (frame.probability <= WEAK)
        daily = pd.DataFrame(dict(n=1, hit=hit, signals=signal, correct=signal & hit)).groupby(
            [frame.fold, frame.trade_date]).sum().reset_index()
        if reference is None:
            base_keys, draws = keys, []
            for _, block in daily.groupby("fold"):
                n = len(block)
                start = rng.integers(n, size=(2000, (n + 9) // 10))
                offsets = (start[:, :, None] + np.arange(10)) % n
                draws.append(block.index.to_numpy()[offsets.reshape(2000, -1)[:, :n]])
            indices = np.concatenate(draws, axis=1)
        elif not keys.equals(base_keys):
            raise ValueError("各组预测未使用相同的样本和标签")
        counts = daily[["n", "hit", "signals", "correct"]].to_numpy(dtype=float)
        total, hits, signals, correct = counts[indices].sum(axis=1).T
        rates = np.array([hits / total, correct / np.where(signals > 0, signals, np.nan), signals / total])
        if reference is None:
            reference = rates
        for metric, delta in zip(("accuracy", "signal_accuracy", "coverage"), rates - reference):
            finite = delta[np.isfinite(delta)]
            low, high = np.quantile(finite * 100, [.025, .975]) if len(finite) else (None, None)
            intervals.append(dict(variant=name, metric=metric, low_pp=low, high_pp=high, draws=len(finite)))
    csv(folder, "paired_intervals.csv", pd.DataFrame(intervals))


def experiment(data, selection, folder):
    folds = list(rolling(data))
    windows = []
    for i, (train, valid) in enumerate(folds):
        window = dict(train=period(train), validation=period(valid))
        for part in window:
            expected = selection["folds"][i][part]
            if any(window[part][k] != expected[k] for k in ("start", "end", "last_label", "days")):
                raise ValueError("与第一阶段滚动窗口不一致")
        if valid.next_date.max() > LAST_LABEL:
            raise ValueError("标签进入留出期")
        windows.append(window)

    detail, summary = [], []
    for name, columns in variants().items():
        frames = []
        for i, (train, valid) in enumerate(folds, 1):
            model = candidates()[MODEL].set_params(n_jobs=4)
            model.fit(train[columns], train.target)
            frame = predict(model, valid, columns)
            detail.append(dict(variant=name, fold=i, **metrics(frame)))
            frames.append(frame.assign(fold=i))
        oof = pd.concat(frames, ignore_index=True)
        scores = metrics(oof)
        summary.append(dict(variant=name, features=len(columns), **scores))
        csv(folder, f"{name}_predictions.csv", oof)
        print(name, scores["accuracy"], scores["signal_accuracy"], scores["coverage"], flush=True)
    table = pd.DataFrame(summary)
    for key in ("accuracy", "signal_accuracy", "coverage"):
        table[f"{key}_delta_pp"] = (table[key] - table.loc[0, key]) * 100
    csv(folder, "summary.csv", table)
    csv(folder, "fold_metrics.csv", pd.DataFrame(detail))
    paired_intervals(folder)
    return windows, summary


def run(batch):
    source = ROOT / batch
    with (source / "selection.json").open(encoding="utf8") as src:
        selection = json.load(src)
    end, label = bounds(selection)
    folder = source / "ablation"
    folder.mkdir(exist_ok=True)
    if (folder / "report.json").exists():
        raise FileExistsError("本批次消融已完成，请查看 ablation/summary.csv")
    raw = read_development(batch, label)
    index = benchmark(folder, raw.trade_date.min(), end)
    data = prepare(raw, index, selection)
    csv(folder, "development.csv", data)
    windows, summary = experiment(data, selection, folder)
    save_json(folder, "report.json", dict(
        batch=batch, source="Tencent sh000300 day", index_sha256=digest(folder / "hs300.csv"),
        selection_sha256=digest(source / "selection.json"), data_sha256=digest(folder / "development.csv"),
        development=period(data), excluded=selection["train"]["rows"] - len(data), folds=windows,
        model=MODEL, params=candidates()[MODEL].set_params(n_jobs=4).get_params(),
        sklearn=sklearn.__version__, thresholds=[WEAK, STRONG], variants=variants(), results=summary,
    ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="第一阶段批次标识，非训练截止日")
    run(parser.parse_args().end.isoformat())
