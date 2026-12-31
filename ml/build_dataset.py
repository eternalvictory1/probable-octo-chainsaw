"""特征计算与建模训练集/测试集构建（合并原第 5 天特征构建、划分演示与数据集切分脚本）。

输出文件（位于 data/model/）：
- quotes_features.csv  全量特征与标签表
- train.csv            训练集（较早交易日，80%）
- test.csv             测试集（较晚交易日，20%，严格按日期切分无未来数据泄露）

用法（在项目根目录或 ml 目录下均可运行）：
    python ml/build_dataset.py
    python ml/build_dataset.py --demo-split
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from ml.features import FEATURES, add_features
from ml.quality_rules import run_all_checks
from ml.review_and_check import read_sql

DATA_DIR = BASE_DIR / "data"
CLEAN_DIR = DATA_DIR / "clean"
MODEL_DIR = DATA_DIR / "model"


def build_features_file() -> pd.DataFrame:
    """1. 基于 data/clean/quotes_clean.csv 生成全量特征表 data/model/quotes_features.csv。"""
    df = pd.read_csv(CLEAN_DIR / "quotes_clean.csv", dtype={"symbol": str})
    data = add_features(df)

    cols = ["symbol", "trade_date", "close"] + FEATURES + ["next_close", "target"]
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MODEL_DIR / "quotes_features.csv"
    data[cols].to_csv(out_path, index=False, encoding="utf-8-sig")

    corr = data[FEATURES + ["target"]].corr()["target"].drop("target").round(3).to_dict()
    print(f"[1] 已保存 {out_path.relative_to(BASE_DIR)}（{len(data)} 行），特征与次日涨跌相关系数：{corr}")
    return data


def demo_split_leakage() -> None:
    """可选：演示随机划分、按股票排序划分与按日期排序划分的未来信息泄露差异。"""
    df = pd.read_csv(MODEL_DIR / "quotes_features.csv", dtype={"symbol": str})
    df["prev_date"] = df.groupby("symbol")["trade_date"].shift(1)

    def describe(name: str, train: pd.DataFrame, test: pd.DataFrame) -> None:
        train_keys = set(zip(train["symbol"], train["trade_date"]))
        leak = sum((s, d) in train_keys for s, d in zip(test["symbol"], test["prev_date"]))
        print(
            f"  【{name}】训练 {len(train)} 行({train['trade_date'].min()}~{train['trade_date'].max()}) / "
            f"测试 {len(test)} 行({test['trade_date'].min()}~{test['trade_date'].max()}) / "
            f"泄露样本 {leak}/{len(test)}"
        )

    print("\n===== 划分方式防泄露对比演示 =====")
    describe("随机划分", *train_test_split(df, test_size=0.2, random_state=42))
    describe("按股票排序后划分", *train_test_split(df.sort_values(["symbol", "trade_date"]), test_size=0.2, shuffle=False))
    describe("按日期排序后划分", *train_test_split(df.sort_values(["trade_date", "symbol"]), test_size=0.2, shuffle=False))


def build_train_test() -> tuple[pd.DataFrame, pd.DataFrame]:
    """2. 读数据库 → 8 条规则复核 → 算特征 → 按唯一交易日切分 80/20 训练集与测试集。"""
    df = read_sql(
        """
        SELECT symbol, trade_date, open, high, low, close, volume, change_pct
        FROM daily_quotes
        WHERE symbol IN (SELECT symbol FROM stocks WHERE is_default = 1)
        ORDER BY symbol, trade_date
        """
    )
    df["trade_date"] = df["trade_date"].astype(str).str[:10]
    print(f"\n[2] 从数据库读取 daily_quotes：{len(df)} 行，{df['symbol'].nunique()} 只股票")

    result = run_all_checks(df)
    if (result["结论"] == "未通过").any():
        print(result[result["结论"] == "未通过"].to_string(index=False))
        raise SystemExit("复核未通过：请先运行 python ml/review_and_check.py 排查并修正后重新入库")
    print(f"  质量复核：{len(result)} 条规则全部通过")

    data = add_features(df).dropna(subset=FEATURES)
    data = data.sort_values(["trade_date", "symbol"]).reset_index(drop=True)

    # 先按交易日列表顺序切分（shuffle=False），再按日期取行，确保同一交易日不会横跨训练/测试集
    dates = sorted(data["trade_date"].unique())
    train_dates, test_dates = train_test_split(dates, test_size=0.2, shuffle=False)
    # 最后一个训练日的次日标签可能已跨入测试期，停牌股亦然。
    train = data[data["trade_date"].isin(train_dates) & (data["next_date"] < test_dates[0])]
    test = data[data["trade_date"].isin(test_dates)]

    cols = ["symbol", "trade_date"] + FEATURES + ["next_close", "target"]
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    train_path = MODEL_DIR / "train.csv"
    test_path = MODEL_DIR / "test.csv"
    train[cols].to_csv(train_path, index=False, encoding="utf-8-sig")
    test[cols].to_csv(test_path, index=False, encoding="utf-8-sig")

    print(
        f"  划分完成：训练集 {len(train)} 行（{train['trade_date'].min()} ~ {train['trade_date'].max()}，"
        f"上涨占比 {(train['target'] == 1).mean():.1%}）"
    )
    print(
        f"           测试集 {len(test)} 行（{test['trade_date'].min()} ~ {test['trade_date'].max()}，"
        f"上涨占比 {(test['target'] == 1).mean():.1%}）"
    )
    print(f"  已保存 {train_path.relative_to(BASE_DIR)} 与 {test_path.relative_to(BASE_DIR)}")
    return train, test


def main() -> int:
    parser = argparse.ArgumentParser(description="构建特征表与时间序列训练/测试集")
    parser.add_argument("--demo-split", action="store_true", help="附加演示三种划分方式的数据泄露对比")
    args = parser.parse_args()

    build_features_file()
    if args.demo_split:
        demo_split_leakage()
    build_train_test()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
