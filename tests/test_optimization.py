"""第三阶段的时间隔离、决策冻结与评分口径，全部离线。"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

with patch.dict(os.environ, DB_URL="sqlite://"):
    from ml import optimization as opt
    from ml.optimization_report import compare, score, strategy


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        dates = pd.bdate_range("2024-01-02", periods=251).strftime("%Y-%m-%d")
        self.train = pd.DataFrame(dict(trade_date=dates[:-1], next_date=dates[1:],
                                       target=np.arange(250) % 2, x=np.cos(np.arange(250))))

    def test_reject_holdout_before_reading_samples(self):
        with TemporaryDirectory() as tmp, patch.object(opt, "ROOT", Path(tmp)):
            folder = Path(tmp) / "2026-12-30" / "ablation"
            folder.mkdir(parents=True)
            with (folder / "report.json").open("w", encoding="utf8") as out:
                json.dump({"development": {"last_label": "2026-06-05"}}, out)
            with self.assertRaises(ValueError):
                opt.development("2026-12-30")

    def test_inner_splits_and_delayed_labels(self):
        self.train.loc[10, "next_date"] = self.train.trade_date.iloc[100]
        parts = list(opt.windows(self.train).values())
        self.assertNotIn(10, parts[0].index)
        self.assertEqual(len(parts), 6)
        for before, after in zip(parts, parts[1:]):
            self.assertLess(before.next_date.max(), after.trade_date.min())
        self.train.loc[249, "next_date"] = "2026-06-05"
        with self.assertRaises(ValueError):
            opt.windows(self.train)

    def test_choices_cannot_see_outer_data(self):
        from sklearn.linear_model import LogisticRegression
        def create(name, params):
            return LogisticRegression(max_iter=500)
        with patch.object(opt, "estimator", side_effect=create):
            first, _ = opt.optimize(self.train, pd.DataFrame({"x": [0., 1.]}), ["x"], "Logistic")
            second, _ = opt.optimize(self.train, pd.DataFrame({"x": [-100., 100.]}), ["x"], "Logistic")
        self.assertEqual(first, second)
        self.assertEqual(first["calibration"], min(first["brier"], key=first["brier"].get))
        self.assertEqual(first["inner_auc"], max(g["mean_auc"] for g in first["grid_scores"]))

    def test_threshold_guard_tiny_perfect_sample_and_fallback(self):
        p = np.repeat([.7, .56, .5], [5, 195, 200])
        y = np.repeat([1, 0], [110, 290])
        best, records, fallback = opt.threshold_search(y, p)
        self.assertFalse(fallback)
        self.assertEqual(records[-1]["signal_accuracy"], 1)
        self.assertEqual(best["signal_samples"], 200)
        best, _, fallback = opt.threshold_search(y, np.full(400, .5))
        self.assertTrue(fallback)
        self.assertEqual(best["low"], 48)
        self.assertIsNone(best["signal_accuracy"])

    def test_per_fold_decisions_and_pooled_rates(self):
        p = np.array([.45, .55, .6, .48, .52])
        frame = pd.DataFrame(dict(fold=[1, 1, 1, 2, 2], target=[0, 1, 0, 0, 1],
                                  original=p, tuned=p, sigmoid=1-p, isotonic=p))
        records = [dict(fold=1, calibration="tuned", low=45, high=55),
                   dict(fold=2, calibration="isotonic", low=48, high=52)]
        results = {s["stage"]: s for s in compare(strategy(frame, records), "demo")}
        self.assertEqual(results["calibrated"]["signal_samples"], 3)
        self.assertEqual(results["optimized"]["signal_samples"], 5)
        self.assertEqual(results["optimized"]["signal_accuracy"], .8)
        self.assertEqual(results["calibrated"]["accuracy"], results["optimized"]["accuracy"])
        self.assertIsNone(score(frame.target.to_numpy(), np.full(5, .5))["signal_accuracy"])

    def test_four_sets_exclude_future_and_identifiers(self):
        features = opt.variants()
        self.assertEqual([len(features[key]) for key in opt.SETS], [11, 23, 25, 30])
        for key in opt.SETS:
            self.assertFalse(set(features[key]) & {"target", "symbol", "next_close", "trade_date", "next_date"})


if __name__ == "__main__":
    unittest.main()
