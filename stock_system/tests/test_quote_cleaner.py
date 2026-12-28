"""离线清洗回归测试。在 stock_system 下运行：python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from etl.quote_cleaner import VOLUME_MAX, clean_daily, parse_volume


def quote(symbol, date, close, volume=100):
    return dict(
        symbol=symbol,
        date=date,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=volume,
    )


class QuoteCleanerTests(unittest.TestCase):
    def test_order_and_daily_key(self):
        result = clean_daily(
            pd.DataFrame([
                quote("sz000001", "2026-01-02", 50),
                quote("600519", "2026-01-01", 90),
                quote("000001", "2026-01-01", 10),
                quote("000001", "2026/01/02 15:00", 11),
                quote("600519", "2026-01-02", 81),
            ])
        )
        self.assertEqual(result.close.tolist(), [10, 11, 90, 81])
        self.assertEqual(result.change_pct.tolist(), [0, 10, 0, -10])

    def test_missing_and_invalid_values(self):
        result = clean_daily(
            pd.DataFrame([
                quote("000001", "2026-01-03", None, None),
                quote("000001", "2026-01-01", 10, "1.2万"),
                quote("000001", "2026-01-02", -9, -1),
                quote("000001", "2026-01-04", 100000000, 1.5),
                quote("600519", "2026-01-01", None),
                quote("600519", "2026-01-02", 500),
            ])
        )
        for col in ["open", "high", "low", "close"]:
            self.assertEqual(result[col].tolist(), [10, 10, 10, 10, 500])
        self.assertEqual(result.volume.tolist(), [12000, 0, 0, 0, 100])

    def test_window_keeps_prior_close(self):
        rows = [
            quote(symbol, day, index + 10)
            for symbol in ["000001", "600519"]
            for index, day in enumerate(pd.date_range("2025-01-01", periods=121))
        ]
        data = clean_daily(pd.DataFrame(rows[::-1]))
        self.assertEqual(data.groupby("symbol").size().tolist(), [120, 120])
        self.assertEqual(data.groupby("symbol").first().change_pct.tolist(), [10, 10])

    def test_range_boundaries_and_invalid_keys(self):
        data = clean_daily(
            pd.DataFrame([
                quote("bad", "2026-01-01", 10),
                quote("600519", "bad", 10),
                quote("000001", "2026-01-01", 0.01),
                quote("600519", "2026-01-01", 99999999.99),
            ])
        )
        self.assertEqual(data.close.tolist(), [0.01, 99999999.99])
        self.assertEqual(parse_volume(str(VOLUME_MAX)), VOLUME_MAX)
        self.assertIsNone(parse_volume(str(VOLUME_MAX + 1)))


if __name__ == "__main__":
    unittest.main()
