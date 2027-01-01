"""多周期目标、停牌端点、外层边界与方向信号测试，全程离线。"""
import os
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

with patch.dict(os.environ, DB_URL="sqlite://"):
    from ml import horizons as h
    from ml.horizon_report import intervals, score


class HorizonTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2024-01-02", periods=90).strftime("%Y-%m-%d")
        self.index = pd.DataFrame(dict(trade_date=self.dates, close=100.0))
        self.quotes = pd.DataFrame(dict(trade_date=self.dates, symbol="000001", close=100.0))
        self.window = dict(start=self.dates[45], end=self.dates[-1], days=45)

    def test_band_boundaries_and_returns_relative_to_same_dates(self):
        self.quotes.loc[[1, 3, 5, 10], "close"] = [102, 98, 101.99, 100]
        self.index.loc[[1, 3, 5, 10], "close"] = [103, 97, 101.99, 100]
        cases = {1: (1, 1, -1), 3: (-1, -1, 1), 5: (1, 0, -1), 10: (-1, 0, -1)}
        for days, targets in cases.items():
            data = h.labels(self.quotes, self.quotes, self.index, days)
            self.assertEqual(tuple(data.loc[0, list(h.TASKS)]), targets)
            self.assertEqual(data.label_date.iloc[0], self.dates[days])
            self.assertTrue(data[list(h.TASKS)].tail(days).isna().all().all())

    def test_missing_endpoint_does_not_shift_or_borrow_another_stock(self):
        two = pd.concat([self.quotes.drop(index=3), self.quotes.assign(symbol="000002", close=300)])
        data = h.labels(self.quotes, two, self.index, 3)
        self.assertEqual(data.label_date.iloc[0], self.dates[3])
        self.assertTrue(data.loc[0, list(h.TASKS)].isna().all())
        longer = h.labels(self.quotes, two, self.index, 5)
        self.assertEqual(longer.stock_return.iloc[0], 0)

    def test_all_horizons_purged_and_non_overlapping(self):
        for days in h.HORIZONS:
            data = h.labels(self.quotes, self.quotes, self.index, days)
            train, valid = h.split(data, self.index, self.window, days)
            self.assertEqual(train.trade_date.max(), self.dates[44 - days])
            self.assertLess(train.label_date.max(), valid.trade_date.min())
            self.assertEqual(valid.trade_date.tolist(), self.dates[45:-10].tolist())
            self.assertLessEqual(valid.label_date.max(), self.window["end"])
            self.assertEqual(valid.offset.nunique(), days)
            for _, block in valid.groupby("offset"):
                self.assertTrue((block.label_date.to_numpy()[:-1] <= block.trade_date.to_numpy()[1:]).all())

    def test_no_holdout_and_whitelisted_inputs(self):
        polluted = self.index.copy()
        polluted.loc[89, "trade_date"] = "2026-06-05"
        with self.assertRaises(ValueError):
            h.labels(self.quotes, self.quotes, polluted, 1)
        with self.assertRaises(ValueError):
            h.panel(self.quotes, polluted)
        self.assertEqual([len(c) for c in h.MODELS.values()], [23, 11, 11])
        for cols in h.MODELS.values():
            self.assertFalse(set(cols) & {*h.TASKS, "label_date", "market_return", "stock_return", "symbol"})

    def test_future_mutation_cannot_change_train_or_features(self):
        frames = []
        for i in range(5):
            frames.append(self.quotes.assign(symbol=str(i), industry="A", close=100. + i + np.arange(90),
                                             volume=100, change_pct=.5, amount=10000,
                                             open=100, high=200, low=99))
        raw = pd.concat(frames, ignore_index=True)
        altered = raw.copy()
        altered.loc[altered.trade_date > self.dates[45], "close"] += 1
        altered = altered[~((altered.trade_date == self.dates[46]) & (altered.symbol == "1"))]
        changed_index = self.index.copy()
        changed_index.loc[46:, "close"] *= 2
        original = h.panel(raw, self.index)
        revised = h.panel(altered, changed_index)
        pd.testing.assert_frame_equal(original[original.trade_date <= self.dates[45]],
                                      revised[revised.trade_date <= self.dates[45]])
        for days in h.HORIZONS:
            old, _ = h.split(h.labels(original, raw, self.index, days), self.index, self.window, days)
            new, _ = h.split(h.labels(revised, altered, changed_index, days), changed_index, self.window, days)
            pd.testing.assert_frame_equal(old, new)

    def test_neutral_prediction_is_not_a_signal_and_neutral_truth_is_a_miss(self):
        frame = pd.DataFrame(dict(fold=1, trade_date=self.dates[:4], target=[0, 0, -1, 1],
                                  prediction=[0, 1, -1, 1], majority=0,
                                  p_down=[.05, .1, .55, .3], p_up=[.05, .55, .2, .54]))
        scores = score(frame)
        self.assertEqual(scores["accuracy"], .75)
        self.assertEqual(scores["coverage"], .5)
        self.assertEqual(scores["signal_accuracy"], .5)
        self.assertEqual(scores["signal_samples"], 2)
        self.assertEqual(scores["direction_only_coverage"], .75)
        neutral = frame.iloc[:1]
        self.assertIsNone(score(neutral)["signal_accuracy"])
        bands = {row["metric"]: row for row in intervals(neutral)}
        self.assertEqual(bands["signal_accuracy"]["draws"], 0)
        self.assertIsNone(bands["signal_accuracy"]["lower"])


if __name__ == "__main__":
    unittest.main()
