"""大盘指数实时行情回归测试（模拟腾讯/新浪双源响应，不联网、不写数据库）。"""
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

with patch.dict(os.environ, DB_URL="sqlite://"):
    import import_quotes as quotes
    import main

SAMPLE_TENCENT = """v_s_sh000001="1~上证指数~000001~3580.1198~-3.4487~-0.10~1523773~18198878~~635042.50~ZS~";
v_s_sz399001="51~深证成指~399001~10385.04~60.859~0.59~188158900~24124937~~352114.31~ZS~";
v_s_sz399006="51~创业板指~399006~2199.76~4.426~0.20~7420614~3559688~~136492.65~ZS~";
v_s_sh000300="1~沪深300~000300~3947.6026~-2.9175~-0.07~512981~10213523~~527109.75~ZS~";
"""

SAMPLE = """var hq_str_s_sh000001="上证指数,3580.1198,-3.4487,-0.10,1523773,18198878";
var hq_str_s_sz399001="深证成指,10385.04,60.859,0.59,188158900,24124937";
var hq_str_s_sz399006="创业板指,2199.76,4.426,0.20,7420614,3559688";
var hq_str_s_sh000300="沪深300,3947.6026,-2.9175,-0.07,512981,10213523";
"""


def mock_response(text=SAMPLE_TENCENT):
    resp = MagicMock()
    resp.text = text
    resp.raise_for_status.return_value = None
    return resp


class MarketIndexTests(unittest.TestCase):
    def setUp(self):
        quotes._index_cache.update({"indices": None, "fetched_at": None, "monotonic": 0.0})

    def test_parse_rounding(self):
        with patch.object(quotes.requests, "get", return_value=mock_response()) as mocked:
            data = quotes.fetch_market_indices(force=True)
        self.assertEqual(
            [item["name"] for item in data["indices"]],
            ["上证指数", "深证成指", "创业板指", "沪深300"],
        )
        self.assertEqual(
            data["indices"][0],
            {"code": "sh000001", "name": "上证指数", "price": 3580.12, "change": -3.45, "change_pct": -0.1},
        )
        self.assertEqual(data["indices"][1]["change_pct"], 0.59)
        self.assertFalse(data["cached"])
        self.assertEqual(data["notice"], "")
        self.assertRegex(data["fetched_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        mocked.assert_called_once()
        self.assertIn("s_sh000001", mocked.call_args.args[0])
        self.assertIn("Referer", mocked.call_args.kwargs["headers"])

    def test_cache_hit_and_force_refresh(self):
        with patch.object(quotes.requests, "get", return_value=mock_response()) as mocked:
            first = quotes.fetch_market_indices()
            second = quotes.fetch_market_indices()
            third = quotes.fetch_market_indices(force=True)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertFalse(third["cached"])
        self.assertEqual(mocked.call_count, 2)

    def test_fallback_to_cache_on_failure(self):
        with patch.object(quotes.requests, "get", return_value=mock_response()):
            quotes.fetch_market_indices(force=True)
        with patch.object(quotes.requests, "get", side_effect=quotes.requests.RequestException("timeout")):
            data = quotes.fetch_market_indices(force=True)
        self.assertTrue(data["cached"])
        self.assertEqual(len(data["indices"]), 4)
        self.assertIn("上次获取", data["notice"])

    def test_failure_without_cache_returns_empty_and_notice(self):
        with patch.object(quotes.requests, "get", side_effect=quotes.requests.RequestException("timeout")):
            data = quotes.fetch_market_indices()
        self.assertEqual(data["indices"], [])
        self.assertIsNone(data["fetched_at"])
        self.assertFalse(data["cached"])
        self.assertIn("暂不可用", data["notice"])

    def test_primary_failure_falls_back_to_sina_source(self):
        with patch.object(
            quotes.requests,
            "get",
            side_effect=[quotes.requests.HTTPError("403"), mock_response(SAMPLE)],
        ) as mocked:
            data = quotes.fetch_market_indices(force=True)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(len(data["indices"]), 4)
        self.assertEqual(data["indices"][0]["price"], 3580.12)
        self.assertFalse(data["cached"])
        self.assertEqual(data["notice"], "")

    def test_invalid_rows_are_filtered(self):
        bad = (
            'var hq_str_s_sh000001="上证指数,0,0,0,0,0";\n'
            'var hq_str_s_sz399001="深证成指,10385.04,60.859,0.59,1,2";\n'
            'var hq_str_s_sz399006="创业板指,abc,def,ghi,1,2";\n'
            'var hq_str_s_sh000300="沪深300,nan,inf,-inf,1,2";\n'
        )
        with patch.object(quotes.requests, "get", return_value=mock_response(bad)):
            data = quotes.fetch_market_indices(force=True)
        self.assertEqual([item["code"] for item in data["indices"]], ["sz399001"])

    def test_api_endpoint_and_refresh_param(self):
        client = TestClient(main.app)
        with patch.object(quotes.requests, "get", return_value=mock_response()) as mocked:
            r1 = client.get("/api/market/indices")
            r2 = client.get("/api/market/indices")
            r3 = client.get("/api/market/indices", params={"refresh": "true"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["code"], 0)
        self.assertEqual(len(r1.json()["data"]["indices"]), 4)
        self.assertFalse(r1.json()["data"]["cached"])
        self.assertTrue(r2.json()["data"]["cached"])
        self.assertFalse(r3.json()["data"]["cached"])
        self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main()
