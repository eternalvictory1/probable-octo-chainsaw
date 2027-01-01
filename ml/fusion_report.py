"""对完全相同的开发期股票与交易日比较新闻融合效果，只核算已冻结预测。"""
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
from ml.horizon_report import score
from ml.horizons import CONFIDENCE, HORIZONS, KEYS, LAST_DAY
from ml.news_fusion import ARMS, CASES

ARM_NAMES = {"technical": "仅技术", "activity": "技术+条数", "fusion": "技术+条数+情绪"}
SCOPES = {"all": "全部", "recent": "近5日有新闻", "today": "当日有新闻", "silent": "近5日无新闻"}
METRICS = ("accuracy", "signal_accuracy", "coverage")


def scored(frame, arm):
    p = frame[arm]
    return score(frame.assign(prediction=np.where(p > .5, 1, -1), p_up=p, p_down=1-p))


def paired(frame):
    """按折做 20 个交易日循环分块，三组预测共享日期抽样，信号分母分别重算。"""
    rng = np.random.default_rng(42)
    cols = {"n": np.ones(len(frame), dtype=int)}
    for key in ARMS:
        p = frame[key]
        correct = (np.where(p > .5, 1, -1) == frame.target).astype(int)
        signal = ((p >= CONFIDENCE) | ((1-p) >= CONFIDENCE)).astype(int)
        cols.update({key: correct, key + "_n": signal, key + "_hit": signal * correct})
    daily = pd.DataFrame(cols).groupby([frame.fold, frame.trade_date]).sum()
    draws = np.zeros((2000, len(cols)))
    for _, block in daily.groupby(level=0):
        n = len(block)
        starts = rng.integers(n, size=(len(draws), (n + 19) // 20))
        positions = (starts[:, :, None] + np.arange(20)) % n
        draws += block.to_numpy()[positions.reshape(len(draws), -1)[:, :n]].sum(axis=1)
    counts = pd.DataFrame(draws, columns=daily.columns)
    rates = {}
    for arm in ARMS:
        signals = counts[arm + "_n"]
        rates[arm] = dict(accuracy=counts[arm] / counts.n,
                          signal_accuracy=counts[arm + "_hit"] / signals.where(signals > 0),
                          coverage=signals / counts.n)
    for left, right in [("technical", "fusion"), ("technical", "activity"), ("activity", "fusion")]:
        for key in METRICS:
            delta = (rates[right][key] - rates[left][key]).dropna() * 100
            yield dict(before=left, after=right, metric=key, lower_pp=delta.quantile(.025),
                       upper_pp=delta.quantile(.975), draws=len(delta))


def comparison(summary):
    table = summary.copy()
    table["scope"] = table.scope.map(SCOPES)
    table["arm"] = table.arm.map(ARM_NAMES)
    table["horizon"] = "T+" + table.horizon.astype(str)
    labels = dict(scope="范围", model="模型", horizon="周期", arm="输入", samples="样本数",
                  accuracy="准确率(%)", signal_accuracy="明确信号胜率(%)", coverage="覆盖率(%)",
                  signal_samples="信号数", signal_hits="命中数", signal_baseline="同信号多数类胜率(%)",
                  accuracy_pp="较仅技术准确率变化(百分点)", signal_accuracy_pp="胜率变化(百分点)",
                  coverage_pp="覆盖率变化(百分点)")
    for col in (*METRICS, "signal_baseline"):
        table[col] *= 100
    return table[list(labels)].rename(columns=labels).round(3)


def report(batch):
    folder = ROOT / batch / "fusion"
    source = folder.parent / "horizons"
    with (folder / "protocol.json").open(encoding="utf8") as src:
        protocol = json.load(src)
    if (protocol["stage4"] != digest(source / "protocol.json") or protocol["cases"] != CASES
            or protocol["last_day"] != LAST_DAY or protocol["confidence"] != CONFIDENCE
            or protocol["arms"] != ARMS):
        raise ValueError("实验设置不一致")
    with (folder / "windows.csv").open(encoding="utf-8-sig") as src:
        windows = pd.read_csv(src)
    if (len(windows) != 12 or not windows.train_last_label.lt(windows["first"]).all()
            or windows.last_label.max() > LAST_DAY):
        raise ValueError("窗口越界或训练未完成")
    # 匹配第四阶段评分交集。此处不参与任何拟合或选参。
    keys = KEYS + ["fold"]
    references = {}
    for h in HORIZONS:
        with (source / f"RF_direction_T{h}.csv").open(encoding="utf-8-sig") as src:
            ref = pd.read_csv(src, dtype={"symbol": str})
        if not references:
            common = ref.target.notna()
        else:
            pd.testing.assert_frame_equal(ref[keys], references[1][keys])
            common &= ref.target.notna()
        references[h] = ref
    summary, details, intervals, offsets = [], [], [], []
    for name, horizon in CASES.items():
        with (folder / f"{name}_T{horizon}.csv").open(encoding="utf-8-sig") as src:
            df = pd.read_csv(src, dtype={"symbol": str}, converters={k: float for k in ARMS})
        check = keys + ["target", "label_date", "offset", "majority"]
        pd.testing.assert_frame_equal(df[check], references[horizon][check])
        if df.label_date.max() > LAST_DAY or not ((df[list(ARMS)] >= 0) & (df[list(ARMS)] <= 1)).all().all():
            raise ValueError("开发期日期或模型概率异常")
        valid = df[common]
        tags = dict(model=name, horizon=horizon)
        for scope, block in (("all", valid), ("recent", valid[valid.news_log5 > 0]),
                             ("today", valid[valid.news_log1 > 0]), ("silent", valid[valid.news_log5 == 0])):
            results = {arm: scored(block, arm) for arm in ARMS}
            for arm, values in results.items():
                row = dict(**tags, scope=scope, arm=arm, **values)
                for k in METRICS:
                    base = results["technical"][k]
                    row[k + "_pp"] = (values[k] - base) * 100 if None not in (values[k], base) else None
                summary.append(row)
                for i, part in block.groupby("fold"):
                    details.append(dict(**tags, fold=i, scope=scope, arm=arm, **scored(part, arm)))
        intervals.extend(dict(**tags, **r) for r in paired(valid))
        for i, block in valid.groupby("offset"):
            offsets.extend(dict(**tags, offset=i, arm=arm, **scored(block, arm)) for arm in ARMS)
    summary = pd.DataFrame(summary).sort_values("scope", kind="stable")
    csv(folder, "comparison.csv", comparison(summary))
    for key, table in [("summary", summary), ("fold_metrics", details), ("intervals", intervals),
                       ("nonoverlap", offsets)]:
        csv(folder, f"{key}.csv", pd.DataFrame(table))
    print(summary[summary.scope == "all"][["model", "horizon", "arm", *METRICS, "signal_samples"]].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="行情批次标识")
    report(parser.parse_args().end.isoformat())
