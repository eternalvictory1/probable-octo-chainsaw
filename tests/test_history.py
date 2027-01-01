"""历史实验使用离线小样本，不连接 Web 库或行情源。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

with patch.dict(os.environ, DB_URL="sqlite://"):
    from ml import backtest, history_store
    from ml.collect_history import pool


class HistoryTests(unittest.TestCase):
    def test_locked_batch_cannot_reuse_test_set(self):
        with TemporaryDirectory() as tmp, patch.object(backtest, "ROOT", Path(tmp)):
            folder = Path(tmp) / "2026-12-30"
            folder.mkdir()
            (folder / "selection.json").touch()
            with patch.object(backtest, "read_history") as load, self.assertRaises(FileExistsError):
                backtest.run(folder.name)
            load.assert_not_called()

    def test_fixed_pool_and_database_guard(self):
        stocks = pool()
        self.assertEqual(stocks.symbol.nunique(), 100)
        self.assertEqual(stocks.industry.nunique(), 20)
        for url in ("mysql+pymysql://localhost/stock", "sqlite:///stock_ml_history"):
            with patch.dict(os.environ, ML_DB_URL=url), self.assertRaises(ValueError):
                history_store.history_engine(create=True)

    def test_clean_keeps_only_valid_sessions_and_no_backfill(self):
        df = pd.DataFrame(dict(date=["2024-01-04", "2024-01-02", "2024-01-03", "2024-01-02"],
                               close=[11, 10, 20, 10], open=10, high=12, low=9,
                               volume=100, amount=1000, outstanding_share=1000, turnover=0.1))
        clean = history_store.clean(df, "2024-01-01", "2024-01-04")
        self.assertEqual(clean.trade_date.tolist(), ["2024-01-02", "2024-01-04"])
        self.assertTrue(pd.isna(clean.change_pct.iloc[0]))
        self.assertAlmostEqual(clean.change_pct.iloc[1], 10)
        df.loc[3, "close"] = 11
        with self.assertRaises(ValueError):
            history_store.clean(df, "2024-01-01", "2024-01-04")

    def test_skip_gap_and_keep_past_features_unchanged(self):
        dates = pd.date_range("2024-01-01", periods=45).strftime("%Y-%m-%d")
        a = pd.DataFrame(dict(symbol="000001", trade_date=dates, volume=100,
                              change_pct=0, close=10))
        raw = pd.concat([a.drop(index=30), a.assign(symbol="000002")], ignore_index=True)
        data = backtest.samples(raw)
        self.assertFalse(((data.symbol == "000001") & (data.trade_date == dates[29])).any())
        raw.loc[raw.trade_date >= dates[35], "close"] = 15
        other = backtest.samples(raw)
        past = data.trade_date < dates[35]
        pd.testing.assert_frame_equal(data.loc[past, backtest.FEATURES], other.loc[past, backtest.FEATURES])

    def test_purge_holdout_and_every_fold_by_label_date(self):
        dates = pd.bdate_range("2024-01-01", periods=101).strftime("%Y-%m-%d")
        data = pd.DataFrame(dict(trade_date=dates[:-1], next_date=dates[1:]))
        data.loc[65, "next_date"] = dates[85]
        data.loc[12, "next_date"] = dates[45]
        dev, test = backtest.split(data)
        self.assertEqual(len(test), 20)
        self.assertNotIn(65, dev.index)
        self.assertLess(dev.next_date.max(), test.trade_date.min())
        folds = list(backtest.rolling(dev))
        self.assertEqual(len(folds), 4)
        seen = set()
        for train, valid in folds:
            self.assertLess(train.next_date.max(), valid.trade_date.min())
            self.assertLess(valid.next_date.max(), test.trade_date.min())
            self.assertFalse(seen.intersection(valid.index))
            seen.update(valid.index)
        self.assertNotIn(12, folds[0][0].index)

    def test_explicit_signals_use_original_probabilities(self):
        frame = pd.DataFrame(dict(probability=[.45, .55, .5499, .4501], prediction=[0, 1, 1, 0],
                                  target=[1, 1, 1, 0]))
        scores = backtest.metrics(frame)
        self.assertEqual(scores["signal_samples"], 2)
        self.assertEqual(scores["signal_accuracy"], .5)
        self.assertEqual(scores["coverage"], .5)
        self.assertEqual(scores["up_accuracy"], 1)
        self.assertEqual(scores["down_accuracy"], 0)
        self.assertIsNone(backtest.metrics(frame.iloc[2:])["signal_accuracy"])


if __name__ == "__main__":
    unittest.main()
