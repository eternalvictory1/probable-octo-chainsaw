"""第五阶段离线测试，覆盖时间源、可见性、空值和配对评价。"""
from datetime import datetime
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

with patch.dict(os.environ, DB_URL="sqlite://"):
    from ml import news_archive as archive
    from ml.fusion_report import paired, scored
    from ml.horizons import predict
    from ml.news_features import ACTIVITY, EMOTION, aggregate, align, read_archive


def score(title):
    return dict(score=-1 if "下跌" in title else 1, label="negative" if "下跌" in title else "positive")


def event(code, time, title="上涨", symbols=("000001",)):
    return dict(code=code, published_at=time + "+08:00", title=title, url="https://example.org", symbols=symbols)


class NewsFusionTests(unittest.TestCase):
    def setUp(self):
        self.dates = pd.bdate_range("2024-01-05", periods=8).strftime("%Y-%m-%d").tolist()

    def test_publication_source_validation(self):
        stamp = datetime.fromisoformat("2024-01-05T14:59:59+08:00")
        row = dict(code="202401050000000001", title="平安银行上涨", showTime="2024-01-05 14:59:59",
                   realSort=archive.microseconds(stamp) + 123)
        names = {"平安银行": "000001"}
        self.assertEqual(archive.parse_row(row, names)["published_at"], stamp.isoformat())
        self.assertIsNone(archive.parse_row(row, {"中信证券": "600030"}))
        for changes in [dict(showTime="2024-01-05"), dict(realSort=0), dict(code="bad")]:
            with self.assertRaises(ValueError):
                archive.parse_row({**row, **changes}, names)

    def test_close_second_and_weekend(self):
        rows = [event("1", "2024-01-05T14:59:59"), event("2", "2024-01-05T15:00:00"),
                event("3", "2024-01-05T21:30:45", "下跌"), event("4", "2024-01-06T10:00:00", "周末上涨")]
        data = align(rows, self.dates, score)
        self.assertEqual(data.trade_date.tolist(), ["2024-01-05"] + ["2024-01-08"] * 3)
        data.loc[1, "trade_date"] = "2024-01-05"
        with self.assertRaises(ValueError):
            aggregate(data, self.dates, ["000001"])

    def test_holiday_and_first_publication_wins(self):
        days = ["2024-02-08", "2024-02-19"]
        rows = [event("1", "2024-02-08T18:00:00"), event("2", "2024-02-10T12:00:00", " 上涨 "),
                event("1", "2024-02-11T12:00:00", "下跌")]
        data = align(rows[::-1], days, score)
        self.assertEqual(data.trade_date.tolist(), ["2024-02-19"])
        self.assertEqual(data.score.tolist(), [1])
        self.assertEqual(data.published_at.iloc[0], rows[0]["published_at"])

    def test_trailing_window_and_stock_isolation(self):
        rows = [event("1", "2024-01-05T09:30:00"), event("2", "2024-01-05T14:00:00", "下跌")]
        daily = aggregate(align(rows, self.dates, score), self.dates, ["000001", "000002"])
        a = daily[daily.symbol == "000001"]
        self.assertEqual(a.iloc[0].positive_share, .5)
        self.assertEqual(a.iloc[0].negative_share, .5)
        self.assertEqual(a.iloc[0].sentiment_1, 0)
        self.assertAlmostEqual(a.iloc[4].news_log5, np.log1p(2))
        self.assertEqual(a.iloc[5].news_log5, 0)
        self.assertTrue(daily[daily.symbol == "000002"][ACTIVITY + EMOTION].eq(0).all().all())

    def test_future_news_cannot_rewrite_features(self):
        early = event("a", "2024-01-05T14:00:00")
        late = event("b", "2024-01-10T15:00:00", "下跌")
        before = aggregate(align([early], self.dates, score), self.dates, ["000001"])
        after = aggregate(align([late, early], self.dates, score), self.dates, ["000001"])
        pd.testing.assert_frame_equal(before.iloc[:4], after.iloc[:4])
        self.assertEqual(after.iloc[4].sentiment_1, -1)

    def test_reject_unfinished_archive_holdout_and_non_features(self):
        with TemporaryDirectory() as temp, self.assertRaises(FileNotFoundError):
            read_archive(Path(temp))
        for time in ("2026-06-03T15:00:00", "2026-06-05T09:00:00"):
            with self.assertRaises(ValueError):
                align([event("1", time)], self.dates, score)
        with self.assertRaises(ValueError):
            predict(None, None, "RF", "direction", news_columns=["label_date", "direction"])

    def test_paired_resampling_and_zero_signals(self):
        data = pd.DataFrame(dict(fold=1, trade_date=self.dates, target=[1,-1]*4, majority=-1,
                                 technical=[.55,.45]*4, activity=[.45,.55]*4, fusion=.5))
        self.assertEqual(scored(data, "technical")["signal_accuracy"], 1)
        self.assertIsNone(scored(data, "fusion")["signal_accuracy"])
        result = {(r["before"], r["after"], r["metric"]): r for r in paired(data)}
        self.assertEqual(result["technical", "activity", "accuracy"]["upper_pp"], -100)
        self.assertEqual(result["technical", "fusion", "signal_accuracy"]["draws"], 0)


if __name__ == "__main__":
    unittest.main()
