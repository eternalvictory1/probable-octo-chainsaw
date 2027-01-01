"""复用第四阶段的开发集与参数，冻结技术、新闻数量和情绪融合三组预测。"""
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

from ml.backtest import csv, save_json
from ml.collect_history import ROOT, digest, pool
from ml.horizons import CONFIDENCE, GRIDS, KEYS, LAST_DAY, MODELS, labels, predict, split
from ml.news_features import ACTIVITY, EMOTION, aggregate, align, read_archive

CASES = {"LightGBM": 1, "RF": 1, "CatBoost": 5}
ARMS = {"technical": [], "activity": ACTIVITY, "fusion": ACTIVITY + EMOTION}


def load_panel(source):
    with (source / "protocol.json").open(encoding="utf8") as src:
        protocol = json.load(src)
    market = source.parent / "ablation" / "hs300.csv"
    if (protocol["last_day"] != LAST_DAY or protocol["models"] != MODELS
            or protocol["params"] != {k: GRIDS[k][0] for k in CASES}
            or protocol["confidence"] != CONFIDENCE or digest(market) != protocol["index_sha256"]
            or any(digest(source / k) != protocol["hashes"][k] for k in ("features.csv", "closes.csv"))):
        raise ValueError("开发期输入或模型配置与第四阶段不一致")
    with market.open(encoding="utf-8-sig") as src:
        index = pd.read_csv(src)
    with (source / "features.csv").open(encoding="utf-8-sig") as src:
        panel = pd.read_csv(src, dtype={"symbol": str}, engine="python",
                            converters={c: float for c in ["close", *MODELS["RF"]]})
    with (source / "closes.csv").open(encoding="utf-8-sig") as src:
        quotes = pd.read_csv(src, dtype={"symbol": str}, converters={"close": float})
    if (any(x.trade_date.max() != LAST_DAY for x in (index, panel, quotes))
            or len(protocol["folds"]) != 4 or protocol["folds"][-1]["end"] != LAST_DAY):
        raise ValueError("开发期越界或窗口不完整")
    return panel, quotes, index, protocol


def train_case(folder, name, data, quotes, index, folds):
    horizon = CASES[name]
    frame = labels(data, quotes, index, horizon)
    outputs, audit = [], []
    for i, window in enumerate(folds, 1):
        train, valid = split(frame, index, window, horizon)
        rows = valid[KEYS + ["label_date", "offset", "news_log1", "news_log5"]].copy()
        rows["fold"] = i
        for key, extras in ARMS.items():
            result = predict(train, valid[MODELS[name] + extras], name, "direction", news_columns=extras)
            rows[key] = result["p_up"]
        rows["target"] = valid.direction
        rows["majority"] = result["majority"]
        outputs.append(rows)
        audit.append(dict(model=name, horizon=horizon, fold=i, train_rows=len(train),
                          train_last_label=train.label_date.max(), first=valid.trade_date.min(),
                          last_label=valid.label_date.max(), forecasts=len(valid)))
    out = pd.concat(outputs, ignore_index=True)
    # 只对照已完成的开发期预测，严禁使用旧独立测试期。
    with (folder.parent / "horizons" / f"{name}_direction_T{horizon}.csv").open(encoding="utf-8-sig") as src:
        ref = pd.read_csv(src, dtype={"symbol": str})
    columns = [*KEYS, "fold", "label_date", "target", "majority"]
    pd.testing.assert_frame_equal(ref[columns], out[columns])
    np.testing.assert_allclose(out.technical, ref.p_up, rtol=0, atol=1e-12)
    csv(folder, f"{name}_T{horizon}.csv", out)
    print(name, "T+", horizon, "baseline verified", len(out), flush=True)
    return audit


def run(batch):
    from ml.sentiment import TEXT_DIR, score_text

    folder = ROOT / batch / "fusion"
    source = folder.parent / "horizons"
    if (folder / "windows.csv").exists():
        raise FileExistsError("已完成本批次训练，请运行 fusion_report.py 复核")
    panel, quotes, index, settings = load_panel(source)
    events, audit = read_archive(folder / "archive")
    news = align(events, index.trade_date, score_text)
    daily = aggregate(news, index.trade_date, pool().symbol)
    data = panel.merge(daily, how="left", on=KEYS, validate="one_to_one")
    if data[ACTIVITY + EMOTION].isna().any().any():
        raise ValueError("新闻特征与技术特征未完全对齐")
    protocol = dict(batch=batch, cutoff="15:00:00+08:00 exclusive", last_day=LAST_DAY,
                    cases=CASES, arms=ARMS, confidence=CONFIDENCE, monthly=audit,
                    stage4=digest(source / "protocol.json"), versions=settings["versions"],
                    text_inputs={k: digest(TEXT_DIR / k) for k in ("sentiment_dict.json", "user_dict.txt")},
                    sentiment_code=digest(Path(__file__).with_name("sentiment.py")))
    if (folder / "protocol.json").exists():
        with (folder / "protocol.json").open(encoding="utf8") as src:
            if json.load(src) != protocol:
                raise ValueError("实验配置或原始数据已变化")
    else:
        save_json(folder, "protocol.json", protocol)
    csv(folder, "monthly.csv", pd.DataFrame(audit))
    csv(folder, "news.csv", news)
    csv(folder, "daily_news.csv", daily)
    print("headlines", news.code.nunique(), "stock links", len(news), "symbols", news.symbol.nunique(), flush=True)
    with ProcessPoolExecutor(max_workers=3) as workers:
        jobs = [workers.submit(train_case, folder, name, data, quotes, index, settings["folds"])
                for name in CASES]
        windows = [row for job in jobs for row in job.result()]
    csv(folder, "windows.csv", pd.DataFrame(windows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="历史库批次标识")
    run(parser.parse_args().end.isoformat())
