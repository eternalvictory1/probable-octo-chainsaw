"""只读种子日线，训练文件与数据库均隔离。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import joblib
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from etl.quote_cleaner import clean_daily
from ml.features import FEATURES, add_features, compute_latest_features

with patch.dict(os.environ, DB_URL="sqlite://"):
    import database
    import main
    from ml import trend_model as trend


def history(code):
    path = Path(__file__).resolve().parents[1] / "data" / f"{code}_daily.csv"
    with path.open(encoding="utf-8-sig") as f:
        return clean_daily(pd.read_csv(f).assign(symbol=code[2:]))


class TrendTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(self.db.dispose)
        for module in (main, database):
            self.enterContext(patch.object(module, "engine", self.db))
        self.enterContext(patch.object(trend, "_cache", {}))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "model.joblib"
        database.init_db()
        self.df = history("sh600519")
        with self.db.begin() as conn:
            latest = self.df.iloc[-1]
            conn.execute(text(database.INSERT_STOCK_SQL),
                         dict(symbol="600519", name="贵州茅台", industry="白酒",
                              close=latest.close, change_pct=latest.change_pct))
            conn.execute(text(database.INSERT_QUOTE_SQL), self.df.to_dict("records"))

    def test_relative_features_and_time_direction(self):
        data = self.df.iloc[:30]
        x = compute_latest_features(data)
        scaled = compute_latest_features(data.assign(close=data.close * 100, volume=data.volume * 3))
        row = add_features(self.df).iloc[29]
        for name in FEATURES:
            self.assertAlmostEqual(x[name], scaled[name])
            self.assertAlmostEqual(x[name], row[name])
        self.assertEqual(len(FEATURES), 11)
        close = data.close
        self.assertAlmostEqual(x["ma20_bias"], (close.iloc[-1] / close.tail(20).mean() - 1) * 100)
        self.assertAlmostEqual(x["return_10d"], (close.iloc[-1] / close.iloc[-11] - 1) * 100)
        window = close.tail(10)
        self.assertAlmostEqual(x["pos_10"], (window.iloc[-1] - window.min()) / (window.max() - window.min()))
        delta = close.diff().tail(6)
        self.assertAlmostEqual(x["rsi_6"], 100 * delta.clip(lower=0).sum() / delta.abs().sum())
        self.assertAlmostEqual(x["ma5_bias"], (data.close.iloc[-1] / data.close.tail(5).mean() - 1) * 100)
        self.assertAlmostEqual(x["return_5d"], (data.close.iloc[-1] / data.close.iloc[-6] - 1) * 100)
        self.assertEqual(row.target, int(self.df.close.iloc[30] > self.df.close.iloc[29]))
        self.assertEqual(compute_latest_features(data.assign(volume=0))["volume_ratio"], 0)

    def test_flat_and_one_way_windows(self):
        data = self.df.tail(21)
        flat = compute_latest_features(data.assign(close=10, volume=0, change_pct=0))
        self.assertTrue(all(np.isfinite(flat[name]) for name in FEATURES))
        self.assertEqual((flat["pos_10"], flat["rsi_6"], flat["volatility_5"]), (0.5, 50, 0))
        for prices, position, rsi in [(range(1, 22), 1, 100), (range(21, 0, -1), 0, 0)]:
            x = compute_latest_features(data.assign(close=prices))
            self.assertEqual((x["pos_10"], x["rsi_6"]), (position, rsi))

    def test_signal_boundaries_and_empty_interval(self):
        actual = np.array([0, 1, 0, 1])
        probabilities = np.array([0.45, 0.4501, 0.5499, 0.55])
        metrics = trend._evaluate(actual, probabilities >= 0.5, probabilities)
        self.assertEqual(metrics["accuracy"], 0.5)
        self.assertEqual(metrics["signal_samples"], 2)
        self.assertEqual(metrics["signal_accuracy"], 1.0)
        neutral = trend._evaluate(actual, actual, np.full(4, 0.5))
        self.assertEqual(neutral["signal_samples"], 0)
        self.assertIsNone(neutral["signal_accuracy"])

    def test_selection_priority_and_fallback(self):
        scores = {
            "多数类基线": {"accuracy": 0.52, "roc_auc": 0.5},
            "低准确率": {"accuracy": 0.51, "roc_auc": 0.64, "signal_samples": 10},
            "全中性": {"accuracy": 0.55, "roc_auc": 0.62, "signal_samples": 0},
            "达标": {"accuracy": 0.52, "roc_auc": 0.59, "signal_samples": 8},
        }
        self.assertEqual(trend._select_model(scores), "达标")
        del scores["达标"]
        self.assertEqual(trend._select_model(scores), "低准确率")

    def test_auto_upgrade_only_once(self):
        for old in ({"features": FEATURES[:7], "signal_accuracy": None, "signal_samples": 0},
                    {"features": FEATURES, "signal_samples": 3}):
            with self.subTest(old=old), patch.object(trend, "train_model", wraps=trend.train_model) as train:
                trend._cache.clear()
                with self.path.open("wb") as out:
                    joblib.dump(old, out)
                bundle = trend._load(self.path)
                self.assertIs(trend._load(self.path), bundle)
                train.assert_called_once_with(self.path)
                with self.path.open("rb") as src:
                    saved = joblib.load(src)
                self.assertEqual(saved["features"], FEATURES)
                self.assertIn("signal_accuracy", saved)
                self.assertIn("signal_samples", saved)

    def test_split_and_unseen_stock(self):
        data = add_features(self.df).dropna(subset=FEATURES)
        train, test = trend.split_by_date(data)
        self.assertLess(train.next_date.max(), test.trade_date.min())
        self.assertEqual(test.trade_date.min(), sorted(data.trade_date.unique())[int(len(data) * .8)])
        bundle = trend.train_model(self.path)
        self.assertTrue(self.path.is_file())
        self.assertEqual(len(bundle["comparison"]), 4)
        stock = history("sz000858").tail(21)
        with patch.object(trend, "train_model", side_effect=AssertionError):
            result = trend.predict_stock_trend(stock.to_dict("records"), self.path)
        self.assertTrue(result["available"])
        self.assertEqual(result["as_of_date"], stock.trade_date.iloc[-1])
        self.assertTrue(0 <= result["up_probability"] <= 100)
        self.assertEqual(len(result["factors"]), 5)
        self.assertIn("RSI", result["factors"][-1]["label"])
        for key in ("signal_accuracy", "signal_samples"):
            self.assertEqual(result["model_meta"][key], bundle["comparison"][bundle["model_name"]][key])

    def test_insufficient_history(self):
        stock = self.df.tail(21).copy()
        stock.loc[stock.index[0], "close"] = None
        for rows in ([], stock.to_dict("records"), self.df.head(20).to_dict("records")):
            result = trend.predict_stock_trend(rows, self.path)
            self.assertFalse(result["available"])
            self.assertEqual(result["message"], "有效行情不足 21 个交易日，暂无法计算趋势")
        self.assertFalse(self.path.exists())

    def test_api_and_lazy_training(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        with patch.object(main, "predict_stock_trend", side_effect=lambda q: trend.predict_stock_trend(q, self.path)) as predict:
            response = client.get("/api/stocks/600519/trend")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["data"]["available"])
            self.assertEqual(len(predict.call_args.args[0]), 30)
            self.assertTrue(self.path.exists())
            missing = client.get("/api/stocks/999999/trend")
            self.assertEqual(missing.status_code, 404)
            self.assertEqual(missing.json()["detail"], "股票不存在")
            self.assertEqual(client.get("/api/stocks/abcdef/trend").status_code, 422)


if __name__ == "__main__":
    unittest.main()
