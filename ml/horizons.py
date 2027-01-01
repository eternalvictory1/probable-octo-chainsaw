"""第四阶段：按沪深300交易日历构造多周期标签，仅在开发期滚动验证。"""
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

from ml.ablation import read_development, variants
from ml.backtest import csv, save_json
from ml.collect_history import ROOT, digest
from ml.context_features import context_features
from ml.features import FEATURES, _indicators
from ml.optimization import GRIDS, estimator

LAST_DAY = "2026-06-03"
HORIZONS = (1, 3, 5, 10)
BAND, CONFIDENCE = 2.0, .55
TASKS = ("direction", "ternary", "relative")
MODELS = {"RF": variants()["without_structure"], "LightGBM": FEATURES, "CatBoost": FEATURES}
KEYS = ["trade_date", "symbol"]


def inputs(batch):
    source = ROOT / batch / "ablation"
    with (source / "report.json").open(encoding="utf8") as src:
        report = json.load(src)
    path = source / "hs300.csv"
    if digest(path) != report["index_sha256"]:
        raise ValueError("开发期指数文件校验失败")
    with path.open(encoding="utf-8-sig") as src:
        index = pd.read_csv(src)
    folds = [f["validation"] for f in report["folds"]]
    if (len(folds) != 4 or folds[-1]["end"] != LAST_DAY or index.trade_date.max() != LAST_DAY
            or any(a["end"] >= b["start"] for a, b in zip(folds, folds[1:]))):
        raise ValueError("开发区间异常")
    return read_development(batch, LAST_DAY), index, folds


def panel(raw, index):
    """只在当前及过去的可见行情中构造共同特征，不靠未来是否停牌筛选股票。"""
    if raw.trade_date.max() > LAST_DAY or index.trade_date.max() > LAST_DAY:
        raise ValueError("输入越过开发期")
    context = context_features(raw, index)
    basic = _indicators(raw[KEYS + ["close", "volume", "change_pct"]])
    fields = MODELS["RF"]
    data = basic.merge(context, on=KEYS, how="inner", validate="one_to_one")
    data = data[KEYS + ["close", *fields]].dropna(subset=fields)
    return data.sort_values(KEYS).reset_index(drop=True)


def labels(data, quotes, index, horizon):
    """按统一市场日历的第 N 个交易日精确匹配终点。停牌缺价不延长周期。"""
    market = index.set_index("trade_date").close.sort_index()
    if (horizon not in HORIZONS or market.index.max() > LAST_DAY
            or quotes.trade_date.max() > LAST_DAY or data.trade_date.max() > LAST_DAY):
        raise ValueError("周期或开发日期越界")
    dates = market.index.to_series()
    ends = data.trade_date.map(dates.shift(-horizon))
    keys = pd.MultiIndex.from_arrays([ends, data.symbol], names=KEYS)
    future = quotes.set_index(KEYS).close.reindex(keys).to_numpy()
    ret = np.round((future / data.close.to_numpy() - 1) * 100, 10)
    bench = (data.trade_date.map(market.shift(-horizon) / market) - 1) * 100
    relative = np.round(ret - bench, 10)
    result = data.assign(label_date=ends, stock_return=ret, market_return=bench)
    result["direction"] = np.where(ret > 0, 1, -1)
    result["ternary"] = np.select([ret >= BAND, ret <= -BAND], [1, -1], default=0)
    result["relative"] = np.where(relative > 0, 1, -1)
    result.loc[~np.isfinite(relative), list(TASKS)] = np.nan
    return result


def split(frame, index, window, horizon):
    """训练仅用已兑现的标签；四种周期的预测起点一致，终点不得跨折。"""
    start, end = window["start"], window["end"]
    days = sorted(index.loc[index.trade_date.between(start, end), "trade_date"])
    if (end > LAST_DAY or len(days) <= max(HORIZONS) or days[0] != start or days[-1] != end
            or len(days) != window["days"]):
        raise ValueError("验证窗口和交易日历不一致")
    # 保留最后十个交易日用于标签，不能根据下一折行情挑选本折起点。
    origins = days[:-max(HORIZONS)]
    train = frame[(frame.trade_date < start) & (frame.label_date < start)].dropna(subset=list(TASKS))
    valid = frame[frame.trade_date.isin(origins)].copy()
    if (train.empty or valid.empty or train.label_date.max() >= start
            or not valid.label_date.between(start, end).all()
            or not (valid.trade_date < valid.label_date).all()):
        raise ValueError("标签日期越过时间边界")
    valid["offset"] = valid.trade_date.map({day: i % horizon for i, day in enumerate(origins)})
    return train, valid


def predict(train, x, name, task, *, news_columns=()):
    """验证端仅传入白名单特征。方向编码为 -1、0、1，二分类没有中性类。"""
    if news_columns:
        from ml.news_features import ACTIVITY, EMOTION
        if list(news_columns) not in (ACTIVITY, ACTIVITY + EMOTION):
            raise ValueError("只允许加入已对齐的新闻特征")
    cols = MODELS[name] + list(news_columns)
    y = train[task].astype(int)
    required = [-1, 0, 1] if task == "ternary" else [-1, 1]
    if sorted(y.unique()) != required:
        raise ValueError("训练期类别不完整")
    model = estimator(name, GRIDS[name][0])
    model.fit(train[cols], y)
    probabilities = model.predict_proba(x[cols])
    if not np.isfinite(probabilities).all() or not np.allclose(probabilities.sum(axis=1), 1):
        raise ValueError("模型概率异常")
    classes = np.asarray(model.classes_, dtype=int)
    p = dict(zip(classes, probabilities.T))
    return dict(prediction=classes[probabilities.argmax(axis=1)], p_down=p[-1],
                p_flat=p.get(0, 0.), p_up=p[1], majority=int(y.mode().iloc[0]))


def run_horizon(folder, horizon, data, quotes, index, folds):
    frame = labels(data, quotes, index, horizon)
    windows = [split(frame, index, window, horizon) for window in folds]
    audit = []
    for i, (train, valid) in enumerate(windows, 1):
        audit.append(dict(horizon=horizon, fold=i, train_rows=len(train), last_train=train.trade_date.max(),
                          last_train_label=train.label_date.max(), first=valid.trade_date.min(),
                          last=valid.trade_date.max(), last_label=valid.label_date.max(),
                          days=valid.trade_date.nunique(), forecasts=len(valid),
                          missing_labels=int(valid.direction.isna().sum())))
    for name, cols in MODELS.items():
        for task in TASKS:
            frames = []
            for i, (train, valid) in enumerate(windows, 1):
                forecast = predict(train, valid[cols], name, task)
                rows = valid[KEYS + ["label_date", "stock_return", "market_return", "offset"]].copy()
                frames.append(rows.assign(fold=i, target=valid[task], **forecast))
            csv(folder, f"{name}_{task}_T{horizon}.csv", pd.concat(frames, ignore_index=True))
            print("T+", horizon, name, task, flush=True)
    return audit


def run(batch):
    import catboost
    import lightgbm

    folder = ROOT / batch / "horizons"
    raw, index, folds = inputs(batch)
    data = panel(raw, index)
    quotes = raw[KEYS + ["close"]]
    folder.mkdir(exist_ok=True)
    if (folder / "windows.csv").exists():
        raise FileExistsError("已完成本批次训练，请用 horizon_report.py 查看成绩")
    csv(folder, "features.csv", data)
    csv(folder, "closes.csv", quotes)
    protocol = dict(batch=batch, last_day=LAST_DAY, horizons=list(HORIZONS), tasks=list(TASKS),
                    models=MODELS, params={k: GRIDS[k][0] for k in MODELS}, seed=42,
                    band=BAND, confidence=CONFIDENCE, folds=[{k: f[k] for k in ("start", "end", "days")}
                                                           for f in folds],
                    versions=dict(lightgbm=lightgbm.__version__, catboost=catboost.__version__,
                                  sklearn=sklearn.__version__, pandas=pd.__version__),
                    hashes={k: digest(folder / k) for k in ("features.csv", "closes.csv")},
                    index_sha256=digest(folder.parent / "ablation" / "hs300.csv"))
    if (folder / "protocol.json").exists():
        with (folder / "protocol.json").open(encoding="utf8") as src:
            if json.load(src) != protocol:
                raise ValueError("实验输入或设置变化，不能混用结果")
    else:
        save_json(folder, "protocol.json", protocol)
    with ProcessPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(run_horizon, folder, h, data, quotes, index, folds) for h in HORIZONS]
        audit = [row for job in jobs for row in job.result()]
    csv(folder, "windows.csv", pd.DataFrame(audit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="第一阶段批次标识")
    run(parser.parse_args().end.isoformat())
