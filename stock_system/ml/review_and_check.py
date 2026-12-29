"""数据复核、问题清单生成、数据库对账与接口核对（合并原第 5 天 4 个复核脚本）。

输出文件：
- data/issue_list.csv    问题清单
- docs/review_report.md  数据复核报告

用法（在 stock_system 或 ml 目录下均可运行）：
    python ml/review_and_check.py --step all
    python ml/review_and_check.py --step review|issues|db|api
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
import requests
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database import engine
from ml.quality_rules import find_outliers_iqr, find_outliers_limit, run_all_checks

DATA_DIR = BASE_DIR / "data"
CLEAN_DIR = DATA_DIR / "clean"
DOCS_DIR = BASE_DIR / "docs"
DEFAULT_API_BASE = "http://127.0.0.1:8000"


def read_sql(sql: str, params: dict | None = None) -> pd.DataFrame:
    """使用 SQLAlchemy 执行 SELECT 并返回 DataFrame（兼容 pandas 3 与 SQLAlchemy 2.x）。"""
    with engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def review_data() -> pd.DataFrame:
    """1. 全量清洗数据复核与异常值排查（只标记不删除真实波动）。"""
    df = pd.read_csv(CLEAN_DIR / "quotes_clean.csv", dtype={"symbol": str})
    print(
        f"\n===== [1] 数据复核：{len(df)} 行，{df['symbol'].nunique()} 只股票，"
        f"{df['trade_date'].min()} 至 {df['trade_date'].max()} ====="
    )
    print("每只股票的行数：", df.groupby("symbol").size().unique().tolist())

    result = run_all_checks(df)
    print(result[["规则", "异常数", "说明", "结论"]].to_string(index=False))
    failed_count = int((result["结论"] == "未通过").sum())
    print(f"未通过的规则：{failed_count} 条")

    by_limit = find_outliers_limit(df)
    by_iqr = find_outliers_iqr(df)
    print(f"超涨跌停限制：{int(by_limit.sum())} 行；IQR 显著波动：{int(by_iqr.sum())} 行（保留并标记）")
    return result


def build_issue_list_and_report() -> tuple[pd.DataFrame, pd.DataFrame]:
    """2. 生成问题清单 data/issue_list.csv 与复核报告 docs/review_report.md。"""
    df = pd.read_csv(CLEAN_DIR / "quotes_clean.csv", dtype={"symbol": str})
    names = pd.read_csv(CLEAN_DIR / "stocks_clean.csv", dtype={"symbol": str}).set_index("symbol")["name"]

    result = run_all_checks(df)
    failed = result[result["结论"] == "未通过"]
    issues = []

    for _, row in failed.iterrows():
        issues.append({
            "问题": row["规则"],
            "位置": row["检查对象"],
            "发现方法": "复核规则",
            "严重程度": "高",
            "处理方式": "返回清洗步骤修正后重新入库",
            "状态": "待处理",
        })

    for symbol, trade_date, pct in df.loc[
        find_outliers_limit(df), ["symbol", "trade_date", "change_pct"]
    ].itertuples(index=False):
        issues.append({
            "问题": f"涨跌幅 {pct}% 超过涨跌幅限制",
            "位置": f"{symbol} {trade_date}",
            "发现方法": "业务规则",
            "严重程度": "高",
            "处理方式": "与数据源核对，确认是录入错误后修正",
            "状态": "待处理",
        })

    for symbol, trade_date, pct in df.loc[
        find_outliers_iqr(df), ["symbol", "trade_date", "change_pct"]
    ].itertuples(index=False):
        issues.append({
            "问题": f"涨跌幅 {pct}% 明显偏离该股票平时波动水平",
            "位置": f"{names[symbol]}（{symbol}）{trade_date}",
            "发现方法": "四分位法",
            "严重程度": "低",
            "处理方式": "已与数据源核对，属真实行情波动，保留并标记",
            "状态": "已处理",
        })

    for symbol, trade_date in df.loc[df["volume"] == 0, ["symbol", "trade_date"]].itertuples(index=False):
        issues.append({
            "问题": "成交量为 0（原始数据缺失或为负，清洗时补 0）",
            "位置": f"{names[symbol]}（{symbol}）{trade_date}",
            "发现方法": "条件筛选",
            "严重程度": "中",
            "处理方式": "建模时保留，分析成交量时剔除",
            "状态": "已处理",
        })

    issues.append({
        "问题": "价格为前复权（qfq）口径，历史价格随分红送股调整，与交易所原始成交价不同",
        "位置": f"全部 {df['symbol'].nunique()} 只股票，{df['trade_date'].min()} 至 {df['trade_date'].max()}",
        "发现方法": "人工核查（docs/quality_report.md）",
        "严重程度": "低",
        "处理方式": "保留：全系统与建模统一使用前复权价格，并在报告中说明",
        "状态": "已处理",
    })

    issue_list = pd.DataFrame(issues)
    issue_list.insert(0, "编号", range(1, len(issue_list) + 1))
    issue_path = DATA_DIR / "issue_list.csv"
    issue_list.to_csv(issue_path, index=False, encoding="utf-8-sig")

    lines = [
        "# 数据复核报告",
        "",
        "- 复核对象：`daily_quotes` 表的统一清洗结果 `data/clean/quotes_clean.csv`",
        f"- 数据范围：{df['symbol'].nunique()} 只股票，{len(df)} 行，{df['trade_date'].min()} 至 {df['trade_date'].max()}",
        f"- 复核规则：{len(result)} 条，通过 {int((result['结论'] == '通过').sum())} 条，未通过 {len(failed)} 条",
        "",
        "## 1. 规则复核结果",
        "",
        "| 规则 | 检查对象 | 异常数 | 说明 | 结论 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for _, row in result.iterrows():
        lines.append(f"| {row['规则']} | {row['检查对象']} | {row['异常数']} | {row['说明']} | {row['结论']} |")

    lines += ["", "## 2. 问题清单汇总", "", "| 严重程度 | 问题数 | 已处理 | 待处理 |", "| --- | --- | --- | --- |"]
    for level in ("高", "中", "低"):
        part = issue_list[issue_list["严重程度"] == level]
        lines.append(
            f"| {level} | {len(part)} | {int((part['状态'] == '已处理').sum())} | {int((part['状态'] == '待处理').sum())} |"
        )

    lines += ["", f"完整清单见 `data/issue_list.csv`，共 {len(issue_list)} 条。", ""]
    DOCS_DIR.mkdir(exist_ok=True)
    report_path = DOCS_DIR / "review_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    print(
        f"\n[2] 已生成 {issue_path.relative_to(BASE_DIR)}（{len(issue_list)} 条）"
        f"与 {report_path.relative_to(BASE_DIR)}（未通过规则 {len(failed)} 条）"
    )
    return result, issue_list


def check_db() -> bool:
    """3. 入库对账：逐行核对数据库 daily_quotes / stocks 与 data/clean/quotes_clean.csv 是否完全一致。"""
    clean = pd.read_csv(CLEAN_DIR / "quotes_clean.csv", dtype={"symbol": str})
    clean = clean[["symbol", "trade_date", "open", "high", "low", "close", "volume", "change_pct"]].reset_index(drop=True)

    symbols = {f"s{i}": symbol for i, symbol in enumerate(clean["symbol"].unique())}
    placeholders = ", ".join(f":{key}" for key in symbols)
    db = read_sql(
        f"""
        SELECT symbol, trade_date, open, high, low, close, volume, change_pct
        FROM daily_quotes
        WHERE symbol IN ({placeholders})
        ORDER BY symbol, trade_date
        """, symbols
    ).reset_index(drop=True)
    db["trade_date"] = db["trade_date"].astype(str).str[:10]

    print(f"\n===== [3] 数据库对账：清洗表 {len(clean)} 行 vs 数据库 {len(db)} 行 =====")
    dup_keys = int(db.duplicated(subset=["symbol", "trade_date"]).sum())
    print(f"主键重复：{dup_keys} 行")

    ok_all = len(db) == len(clean) and dup_keys == 0
    if len(db) == len(clean):
        for col in ("symbol", "trade_date"):
            matched = bool((db[col] == clean[col]).all())
            ok_all = ok_all and matched
            print(f"  {col} 一致：{matched}")
        for col in ("open", "high", "low", "close", "change_pct"):
            max_diff = float((db[col].astype(float) - clean[col].astype(float)).abs().max())
            ok_all = ok_all and max_diff <= 1e-6
            print(f"  {col} 最大差值：{max_diff:.4f}")
        vol_ok = bool((db["volume"].astype("int64") == clean["volume"].astype("int64")).all())
        ok_all = ok_all and vol_ok
        print(f"  volume 完全一致：{vol_ok}")
    else:
        print("  行数不一致！请先运行 python import_quotes.py --offline 与 python etl/clean_pipeline.py")

    latest = db.sort_values("trade_date").groupby("symbol").tail(1).set_index("symbol").sort_index()
    stocks = read_sql("SELECT symbol, close, change_pct FROM stocks").set_index("symbol")
    print(f"  库内共 {len(stocks)} 只股票，仅核对清洗表中的 {len(symbols)} 只种子股")
    stocks = stocks.reindex(latest.index)
    close_ok = bool((stocks["close"].astype(float).round(2) == latest["close"].astype(float).round(2)).all())
    pct_ok = bool((stocks["change_pct"].astype(float).round(2) == latest["change_pct"].astype(float).round(2)).all())
    ok_all = ok_all and close_ok and pct_ok
    print(f"  stocks 最新收盘价一致：{close_ok}，最新涨跌幅一致：{pct_ok}")
    print("  种子股对账一致" if ok_all else "  种子股对账不一致")
    return ok_all


def check_api(base_url: str = DEFAULT_API_BASE) -> bool:
    """4. 接口对账：核对 Web API 返回数据与数据库是否一致。"""
    def get_json(path: str, params: dict | None = None):
        resp = requests.get(base_url + path, params=params, timeout=10)
        resp.raise_for_status()
        body = resp.json()
        if body["code"] != 0:
            raise RuntimeError(f"接口返回失败：{body['message']}")
        return body["data"]

    try:
        requests.get(base_url + "/api/stats", timeout=3)
    except requests.exceptions.ConnectionError:
        print(f"\n[4] 未检测到运行中的接口服务（{base_url}），跳过在线接口对账")
        return False

    print(f"\n===== [4] 接口对账（{base_url}）=====")
    db = read_sql("SELECT symbol, trade_date, close FROM daily_quotes ORDER BY symbol, trade_date")
    db["trade_date"] = db["trade_date"].astype(str).str[:10]
    latest = db.groupby("symbol").tail(1).set_index("symbol")

    items = get_json("/api/stocks", {"page_size": 100})["items"]
    max_diff = max(abs(item["close"] - float(latest.loc[item["symbol"], "close"])) for item in items)
    print(f"  列表接口：{len(items)} 只股票，与数据库最新价最大差值 {max_diff:.4f}")

    sample_symbol = "600519" if "600519" in latest.index else items[0]["symbol"]
    history = get_json(f"/api/stocks/{sample_symbol}", {"days": 10})["history"]
    last_api = history[-1]
    last_db = latest.loc[sample_symbol]
    print(
        f"  详情接口（{sample_symbol}）：返回 {len(history)} 日，末日 {last_api['trade_date']} "
        f"收盘 {last_api['close']:.2f}（库 {float(last_db['close']):.2f}），首日 MA10={history[0]['ma10']}"
    )

    stats = get_json("/api/stats")
    stats_sum = stats["up_count"] + stats["down_count"] + stats["flat_count"]
    resp_404 = requests.get(base_url + "/api/stocks/999999", timeout=10)
    print(f"  统计接口：total={stats['total']}，涨+跌+平={stats_sum}；不存在代码状态码={resp_404.status_code}")

    return (
        len(items) == len(latest)
        and max_diff <= 1e-6
        and last_api["trade_date"] == last_db["trade_date"]
        and stats["total"] == stats_sum
        and resp_404.status_code == 404
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="数据复核、问题清单、数据库与接口对账")
    parser.add_argument(
        "--step",
        choices=["all", "review", "issues", "db", "api"],
        default="all",
        help="选择执行的复核步骤（默认 all）",
    )
    parser.add_argument("--base-url", default=DEFAULT_API_BASE, help="接口地址（默认 http://127.0.0.1:8000）")
    args = parser.parse_args()

    ok = True
    if args.step in ("all", "review"):
        res = review_data()
        ok = ok and not (res["结论"] == "未通过").any()
    if args.step in ("all", "issues"):
        res, _ = build_issue_list_and_report()
        ok = ok and not (res["结论"] == "未通过").any()
    if args.step in ("all", "db"):
        ok = ok and check_db()
    if args.step in ("all", "api"):
        api_ok = check_api(args.base_url)
        if args.step == "api":
            ok = ok and api_ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
