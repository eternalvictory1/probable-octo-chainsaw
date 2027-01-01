"""固定股票池三年日线，按截止日保存可续采的原始快照。"""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import time

import pandas as pd

ROOT = Path(__file__).resolve().parents[1] / "data" / "ml"
POOL = ROOT / "stock_pool.csv"


def digest(path):
    with path.open("rb") as src:
        return hashlib.sha256(src.read()).hexdigest()


def pool():
    with POOL.open(encoding="utf-8-sig") as src:
        stocks = pd.read_csv(src, dtype=str)
    if (len(stocks) != 100 or stocks.symbol.nunique() != 100
            or not stocks.symbol.str.fullmatch("[036][0-9]{5}").all()
            or not stocks.groupby("industry").size().eq(5).all() or stocks.industry.nunique() != 20):
        raise ValueError("固定股票池应含 20 组，每组 5 只不同股票")
    return stocks


def collect(end):
    import akshare as ak

    if end >= date.today():
        raise ValueError("仅允许采集已结束的日期")
    start = (pd.Timestamp(end) - pd.DateOffset(years=3)).date() + timedelta(days=1)
    raw = ROOT / end.isoformat() / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    manifest = raw.parent / "manifest.json"
    info = dict(start=str(start), end=str(end), pool=digest(POOL), source="sina", adjust="", files={})
    if manifest.exists():
        with manifest.open(encoding="utf8") as src:
            previous = json.load(src)
        if any(previous[k] != info[k] for k in ("start", "end", "pool", "source", "adjust")):
            raise ValueError("快照配置已变化，不能混用")
        info = previous
    pending = list(pool().symbol)
    for attempt in range(3):
        failed = []
        for symbol in pending:
            path = raw / f"{symbol}.csv"
            if symbol in info["files"]:
                if digest(path) != info["files"][symbol]["sha256"]:
                    raise ValueError(f"{symbol} 原始文件校验失败")
                continue
            ticker = ("sh" if symbol.startswith("6") else "sz") + symbol
            try:
                df = ak.stock_zh_a_hist_sina(symbol=ticker, period="daily", adjust="",
                                             start_date=start.strftime("%Y%m%d"), end_date=end.strftime("%Y%m%d"))
                dates = pd.to_datetime(df["date"])
                if df.empty or dates.min().date() > start + timedelta(days=30) or dates.max().date() < end - timedelta(days=30):
                    raise ValueError("返回区间不完整，需检查停牌或数据源")
                with path.open("w", encoding="utf-8-sig", newline="") as out:
                    df.to_csv(out, index=False)
                info["files"][symbol] = dict(rows=len(df), sha256=digest(path),
                                             collected_at=datetime.now(timezone.utc).isoformat())
                tmp = manifest.with_suffix(".tmp")
                with tmp.open("w", encoding="utf8") as out:
                    json.dump(info, out, indent=2)
                tmp.replace(manifest)
                print(len(info["files"]), symbol, len(df), flush=True)
            except Exception as exc:
                print(symbol, type(exc).__name__, str(exc)[:120], flush=True)
                failed.append(symbol)
            time.sleep(2 * (attempt + 1))
        if not failed:
            return
        pending = failed
    raise RuntimeError(f"采集未完成，重跑相同命令可续采：{pending}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    collect(parser.parse_args().end)
