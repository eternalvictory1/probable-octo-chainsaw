"""只读种子日线，训练文件与数据库均隔离。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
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
        self.assertEqual(len(FEATURES), 7)
        self.assertAlmostEqual(x["ma5_bias"], (data.close.iloc[-1] / data.close.tail(5).mean() - 1) * 100)
        self.assertAlmostEqual(x["return_5d"], (data.close.iloc[-1] / data.close.iloc[-6] - 1) * 100)
        self.assertEqual(row.target, int(self.df.close.iloc[30] > self.df.close.iloc[29]))
        self.assertEqual(compute_latest_features(data.assign(volume=0))["volume_ratio"], 0)

    def test_split_and_unseen_stock(self):
        data = add_features(self.df).dropna(subset=FEATURES)
        train, test = trend.split_by_date(data)
        self.assertLess(train.next_date.max(), test.trade_date.min())
        self.assertEqual(test.trade_date.min(), sorted(data.trade_date.unique())[int(len(data) * .8)])
        bundle = trend.train_model(self.path)
        self.assertTrue(self.path.is_file())
        self.assertEqual(len(bundle["comparison"]), 4)
        stock = history("sz000858").tail(11)
        with patch.object(trend, "train_model", side_effect=AssertionError):
            result = trend.predict_stock_trend(stock.to_dict("records"), self.path)
        self.assertTrue(result["available"])
        self.assertEqual(result["as_of_date"], stock.trade_date.iloc[-1])
        self.assertTrue(0 <= result["up_probability"] <= 100)
        self.assertEqual(len(result["factors"]), 4)

    def test_insufficient_history(self):
        stock = self.df.tail(11).copy()
        stock.loc[stock.index[0], "close"] = None
        for rows in ([], stock.to_dict("records"), self.df.head(10).to_dict("records")):
            result = trend.predict_stock_trend(rows, self.path)
            self.assertFalse(result["available"])
            self.assertIn("11", result["message"])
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
