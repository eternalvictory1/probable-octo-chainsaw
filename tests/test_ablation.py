"""开发期消融的时间边界、同期对齐、行业成分和组间公平性检查。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

with patch.dict(os.environ, DB_URL="sqlite://"):
    from ml import ablation
    from ml.backtest import period, samples
    from ml.context_features import EXTRA, GROUPS, context_features
    from ml.features import FEATURES


class AblationTests(unittest.TestCase):
    def setUp(self):
        dates = pd.bdate_range("2024-01-02", periods=65).strftime("%Y-%m-%d")
        self.market = pd.DataFrame(dict(trade_date=dates, close=100 + np.arange(65)))
        frames = []
        for i in range(5):
            close = 100 + (i + 1) * np.arange(65)
            frames.append(pd.DataFrame(dict(symbol=str(i), industry="A", trade_date=dates,
                                            open=close - 1, close=close, high=close + 1, low=close - 2,
                                            volume=100, amount=close * 100,
                                            change_pct=pd.Series(close).pct_change() * 100)))
        self.raw = pd.concat(frames, ignore_index=True)
        self.dates = dates
        self.selection = dict(train=period(samples(self.raw)), features=FEATURES, thresholds=[.45, .55])

    def test_forbid_holdout_before_opening_database(self):
        self.selection["train"]["last_label"] = "2026-06-05"
        with self.assertRaises(ValueError):
            ablation.bounds(self.selection)
        with patch.object(ablation, "history_engine") as engine, self.assertRaises(ValueError):
            ablation.read_development("2026-12-30", "2026-06-05")
        engine.assert_not_called()

    def test_same_day_market_and_exclude_self(self):
        data = context_features(self.raw, self.market)
        row = data[data.symbol == "0"].iloc[-1]
        self.assertAlmostEqual(row.hs300_5d, 500 / 159)
        self.assertAlmostEqual(row.excess_10d, 0)
        peer = np.mean([500 * i / (100 + 59 * i) for i in range(2, 6)])
        self.assertAlmostEqual(row.peer_excess_5d, peer - 500 / 159)
        self.assertAlmostEqual(row.vs_peer_5d, 500 / 159 - peer)
        self.assertAlmostEqual(row.close_location, 2 / 3)
        self.assertAlmostEqual(row.amount_ratio5, 164 / 162)
        self.assertAlmostEqual(row.amplitude, 300 / 163)

    def test_no_future_price_or_next_day_membership(self):
        cutoff = self.dates[50]
        first = ablation.prepare(self.raw, self.market.iloc[:-1], self.selection)
        altered = self.raw[~((self.raw.symbol == "1") & (self.raw.trade_date == self.dates[51]))].copy()
        altered.loc[altered.trade_date > cutoff, ["open", "high", "low", "close", "amount"]] *= 2
        market = self.market.copy()
        market.loc[market.trade_date > cutoff, "close"] *= 3
        selection = dict(self.selection, train=period(samples(altered)))
        second = ablation.prepare(altered, market.iloc[:-1], selection)
        cols = ["trade_date", *FEATURES, *EXTRA]
        def prior(df):
            return df.loc[(df.symbol == "0") & (df.trade_date <= cutoff), cols].reset_index(drop=True)
        pd.testing.assert_frame_equal(prior(first), prior(second))

    def test_scale_invariance_zero_range_and_gaps(self):
        a = context_features(self.raw, self.market)
        scaled = self.raw.copy()
        scaled[["close", "open", "high", "low"]] *= 7
        scaled["amount"] *= 9
        b = context_features(scaled, self.market.assign(close=self.market.close * 4))
        np.testing.assert_allclose(a[EXTRA], b[EXTRA], atol=1e-10, equal_nan=True)
        scaled.loc[64, ["open", "low", "high"]] = scaled.loc[64, "close"]
        c = context_features(scaled.drop(index=59), self.market)
        row = c[c.symbol == "0"].iloc[-1]
        self.assertTrue(pd.isna(row.excess_5d))
        self.assertEqual(row.close_location, .5)
        with self.assertRaises(ValueError):
            context_features(self.raw, self.market.drop(index=40))

    def test_common_sample_and_input_whitelist(self):
        data = ablation.prepare(self.raw, self.market.iloc[:-1], self.selection)
        self.assertFalse(data[EXTRA].isna().any().any())
        self.assertEqual(len(ablation.variants()), 10)
        for name, columns in ablation.variants().items():
            self.assertEqual(len(set(columns)), len(columns))
            self.assertFalse({"next_close", "next_date", "target", "trade_date", "symbol"} & set(columns))
            self.assertEqual(columns[:len(FEATURES)], FEATURES)
        for name, group in GROUPS.items():
            self.assertEqual(set(ablation.variants()["full"]) - set(ablation.variants()["without_" + name]),
                             set(group))

    def test_paired_comparison_requires_identical_samples(self):
        frame = pd.DataFrame(dict(fold=1, trade_date=self.dates[:20], next_date=self.dates[1:21],
                                  symbol="000001", target=[0, 1] * 10, prediction=[0, 1] * 10,
                                  probability=[.45, .55] * 10))
        with TemporaryDirectory() as tmp, patch.object(ablation, "variants", return_value=["base", "full"]):
            folder = Path(tmp)
            ablation.csv(folder, "base_predictions.csv", frame)
            ablation.csv(folder, "full_predictions.csv", frame.assign(prediction=1 - frame.target))
            ablation.paired_intervals(folder)
            with (folder / "paired_intervals.csv").open(encoding="utf-8-sig") as src:
                result = pd.read_csv(src)
            full = result[result.variant == "full"]
            self.assertEqual(full.low_pp.tolist(), [-100, -100, 0])
            self.assertEqual(full.high_pp.tolist(), [-100, -100, 0])
            ablation.csv(folder, "full_predictions.csv", frame.iloc[1:])
            with self.assertRaises(ValueError):
                ablation.paired_intervals(folder)


if __name__ == "__main__":
    unittest.main()
