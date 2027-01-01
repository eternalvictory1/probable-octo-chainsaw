"""按北京时间从东方财富上市公司快讯归档固定股票池的新闻标题。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
import time
import unicodedata
import uuid

import requests

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ml.collect_history import POOL, ROOT, digest, pool

SHANGHAI = timezone(timedelta(hours=8))
START = datetime(2024, 1, 2, tzinfo=SHANGHAI)
STOP = datetime(2026, 6, 3, 15, tzinfo=SHANGHAI)
API = "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
FORMER = {"国泰君安": "601211", "韦尔股份": "603501"}


def normalize(title):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", title)).upper()


def aliases():
    names = {normalize(s.name): s.symbol for s in pool().itertuples()}
    return {**names, **FORMER}


def microseconds(t):
    return int(t.timestamp()) * 1000000


def months():
    start = START
    while start < STOP:
        end = min((start.replace(day=1) + timedelta(days=32)).replace(day=1), STOP)
        yield start, end
        start = end


def parse_row(row, names):
    title = row.get("title") or ""
    normalized = normalize(title)
    symbols = sorted({code for name, code in names.items() if name in normalized})
    if not symbols:
        return None
    published = datetime.strptime(row["showTime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
    code = str(row["code"])
    cursor = int(row["realSort"])
    if (not START <= published < STOP or cursor // 1000000 != int(published.timestamp())
            or not re.fullmatch(r"[0-9]{18}", code)):
        raise ValueError("发布时间、排序时间或新闻编号异常")
    return dict(code=code, published_at=published.isoformat(), real_sort=str(cursor),
                title=title, symbols=symbols, url=f"https://finance.eastmoney.com/a/{code}.html")


def page(session, cursor):
    for attempt in range(5):
        try:
            params = dict(client="web", biz="web_724", fastColumn="103", sortEnd=str(cursor),
                          pageSize=200, req_trace=str(uuid.uuid4()))
            with session.get(API, params=params, timeout=20) as response:
                response.raise_for_status()
                items = response.json()["data"]["fastNewsList"]
            cursors = [int(x["realSort"]) for x in items]
            if not cursors or max(cursors) >= cursor:
                raise ValueError("新闻分页为空或时间游标未向前推进")
            return items
        except (requests.RequestException, ValueError, KeyError, TypeError):
            if attempt == 4:
                raise
            time.sleep(2 ** (attempt + 1))


def save(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
    tmp.replace(path)


def collect_month(folder, start, end, names, pool_hash):
    path = folder / (start.strftime("%Y-%m") + ".json")
    meta = dict(source=API, column=103, start=start.isoformat(), end=end.isoformat(), pool=pool_hash)
    info = dict(**meta, cursor=microseconds(end), pages=0, scanned=0, rejected=0, items=[])
    if path.exists():
        with path.open(encoding="utf8") as src:
            info = json.load(src)
        if any(info[k] != v for k, v in meta.items()):
            raise ValueError("新闻批次与配置不符")
    lower = microseconds(start)
    with requests.Session() as session:
        while info["cursor"] > lower:
            rows = page(session, info["cursor"])
            for row in rows:
                if int(row["realSort"]) < lower:
                    continue
                info["scanned"] += 1
                try:
                    event = parse_row(row, names)
                except (KeyError, ValueError, TypeError):
                    info["rejected"] += 1
                    continue
                if event:
                    info["items"].append(event)
            info["cursor"] = min(int(x["realSort"]) for x in rows)
            info["pages"] += 1
            info["collected_at"] = datetime.now(timezone.utc).isoformat()
            if info["pages"] % 8 == 0 or info["cursor"] <= lower:
                save(path, info)
            time.sleep(.35)
    print(path.stem, info["scanned"], len(info["items"]), info["rejected"], flush=True)


def collect(batch):
    folder = ROOT / batch / "fusion" / "archive"
    folder.mkdir(exist_ok=True, parents=True)
    names, pool_hash = aliases(), digest(POOL)
    with ThreadPoolExecutor(max_workers=3) as workers:
        jobs = [workers.submit(collect_month, folder, a, b, names, pool_hash) for a, b in months()]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="行情批次标识")
    collect(parser.parse_args().end.isoformat())
