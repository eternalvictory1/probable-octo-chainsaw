"""离线 AI 诊股摘要与全站侧边助手回归测试（内存 SQLite + Mock OpenAI 客户端，不联网扣费）。"""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, DB_URL="sqlite://"):
    import agent
    import database
    import main


def _make_response(content="", tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def _make_tool_call(call_id, name, arguments="{}"):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        self.addCleanup(self.db.dispose)
        for module in (database, main):
            self.enterContext(patch.object(module, "engine", self.db))
        database.init_db()
        with self.db.begin() as conn:
            conn.execute(
                text("INSERT INTO stocks VALUES ('600519','贵州茅台','白酒',1532.0,0.26,1,'2026-12-30 09:00:00')")
            )
            conn.execute(
                text("INSERT INTO stocks VALUES ('000858','五粮液','白酒',75.52,0.73,1,'2026-12-30 09:00:00')")
            )
            for day in range(1, 26):
                price = 1500.0 + day
                conn.execute(
                    text(database.INSERT_QUOTE_SQL),
                    {
                        "symbol": "600519",
                        "trade_date": f"2026-12-{day:02d}",
                        "open": price - 2,
                        "high": price + 5,
                        "low": price - 5,
                        "close": price,
                        "volume": 2000000 + day * 10000,
                        "change_pct": 0.5,
                    },
                )
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def _mock_data_sources(self):
        fake_sentiment = {
            "score": 62.0, "summary": "偏多", "total": 2,
            "counts": {"positive": 2, "neutral": 0, "negative": 0},
            "keywords": [{"word": "分红", "count": 2}],
            "news": [{"pub_time": "2026-12-30", "label": "positive", "title": "分红预案超预期", "matched_words": ["+分红"]}],
            "fetched_at": "2026-12-30 10:00:00", "notice": "",
        }
        fake_indices = {"indices": [{"name": "上证指数", "price": 3610.97, "change": 27.4, "change_pct": 0.76}]}
        return (
            patch.object(agent, "get_stock_sentiment", return_value=fake_sentiment),
            patch.object(agent, "fetch_market_indices", return_value=fake_indices),
            patch.object(agent, "predict_stock_trend", return_value={"available": False, "message": "样本不足"}),
        )

    def test_public_config_hides_secret_keys(self):
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "secret-zhipu-key", "GEMINI_API_KEY": ""}, clear=False):
            r = self.client.get("/api/agent/config")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("secret-zhipu-key", r.text)
        data = r.json()["data"]
        self.assertEqual(data["default_provider"], "zhipu")
        self.assertTrue(data["default_configured"])
        by_id = {p["id"]: p for p in data["providers"]}
        self.assertTrue(by_id["zhipu"]["server_configured"])
        self.assertFalse(by_id["gemini"]["server_configured"])
        self.assertTrue(by_id["custom"]["needs_base_url"])

    def test_diagnosis_structured_card_and_gemini_override(self):
        raw_json = """```json
        {
          "stance": "偏多",
          "headline": "量价温和上行，消息面偏暖",
          "technical": "股价站上 MA5，近 20 日震荡走高。",
          "sentiment": "近 2 条资讯均偏利好，情绪指数 62.0。",
          "risk": "短期连续上行后需防范获利回吐波动。"
        }
        ```"""
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = _make_response(content=raw_json)
        p_sent, p_idx, p_tr = self._mock_data_sources()
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "server-zhipu-key"}, clear=False):
            with patch.object(agent, "_create_client", return_value=fake_client) as factory, p_sent, p_idx, p_tr:
                resp = self.client.post(
                    "/api/stocks/600519/agent/diagnosis",
                    json={"llm": {"provider": "gemini", "api_key": "user-gemini-key", "model": "gemini-2.5-flash"}},
                )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["stance"], "偏多")
        self.assertIn("温和上行", data["headline"])
        self.assertEqual(len(data["used_tools"]), 4)
        self.assertEqual(data["provider"], "gemini")
        self.assertTrue(data["using_custom_key"])
        resolved = factory.call_args.args[0]
        self.assertEqual(resolved["api_key"], "user-gemini-key")
        self.assertIn("generativelanguage.googleapis.com", resolved["base_url"])

    def test_drawer_chat_stock_and_home_modes(self):
        # 1) 详情页模式：调用个股行情 + 同行对比工具
        stock_client = MagicMock()
        stock_client.chat.completions.create.side_effect = [
            _make_response(tool_calls=[
                _make_tool_call("c1", "get_stock_quote_summary", '{"days": 15}'),
                _make_tool_call("c2", "compare_peer_stocks", "{}"),
            ]),
            _make_response(content="贵州茅台与五粮液今日同步走强。"),
        ]
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "server-zhipu-key"}, clear=False):
            with patch.object(agent, "_create_client", return_value=stock_client):
                r_stock = self.client.post(
                    "/api/agent/chat",
                    json={"symbol": "600519", "message": "对比一下同行业表现"},
                )
        self.assertEqual(r_stock.status_code, 200)
        d_stock = r_stock.json()["data"]
        self.assertFalse(d_stock["fallback_used"])
        self.assertEqual([t["id"] for t in d_stock["used_tools"]], ["get_stock_quote_summary", "compare_peer_stocks"])

        # 2) 首页模式（不传 symbol）：调用自选与看板概览工具
        home_client = MagicMock()
        home_client.chat.completions.create.side_effect = [
            _make_response(tool_calls=[_make_tool_call("c3", "get_watchlist_overview", "{}")]),
            _make_response(content="当前自选共 2 只，五粮液领涨 +0.73%。"),
        ]
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "server-zhipu-key"}, clear=False):
            with patch.object(agent, "_create_client", return_value=home_client):
                r_home = self.client.post("/api/agent/chat", json={"message": "我的自选股今天谁最强？"})
        self.assertEqual(r_home.status_code, 200)
        d_home = r_home.json()["data"]
        self.assertEqual([t["id"] for t in d_home["used_tools"]], ["get_watchlist_overview"])
        self.assertIn("五粮液", d_home["reply"])

    def test_chat_fallback_when_tools_unsupported(self):
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = [
            RuntimeError("tools unsupported"),
            _make_response(content="基于快照数据，贵州茅台走势平稳。"),
        ]
        p_sent, p_idx, p_tr = self._mock_data_sources()
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "server-zhipu-key"}, clear=False):
            with patch.object(agent, "_create_client", return_value=fake_client), p_sent, p_idx, p_tr:
                resp = self.client.post("/api/agent/chat", json={"symbol": "600519", "message": "帮我复盘"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertTrue(data["fallback_used"])
        self.assertEqual(len(data["used_tools"]), 4)

    def test_missing_key_ssrf_guard_and_errors(self):
        with patch.dict(os.environ, {"ZHIPU_API_KEY": "", "GEMINI_API_KEY": ""}, clear=False):
            r_no_key = self.client.post("/api/stocks/600519/agent/diagnosis", json={})
        self.assertEqual(r_no_key.status_code, 400)
        self.assertIn("API Key", r_no_key.json()["detail"])

        for bad_url in (
            "http://open.bigmodel.cn/api/paas/v4",
            "https://127.0.0.1:11434/v1",
            "https://169.254.169.254/latest/meta-data",
            "https://localhost/v1",
            "https://192.168.1.10/v1",
        ):
            r_ssrf = self.client.post(
                "/api/agent/test",
                json={"provider": "custom", "api_key": "k", "base_url": bad_url, "model": "demo"},
            )
            self.assertEqual(r_ssrf.status_code, 400, f"should reject {bad_url}")

        self.assertEqual(self.client.post("/api/stocks/999999/agent/diagnosis", json={}).status_code, 404)
        self.assertEqual(self.client.post("/api/agent/chat", json={"symbol": "999999", "message": "查一下"}).status_code, 404)
        self.assertEqual(self.client.post("/api/agent/chat", json={"symbol": "abcdef", "message": "查一下"}).status_code, 422)

    def test_connection_test_endpoint(self):
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = _make_response(content="OK")
        with patch.object(agent, "_create_client", return_value=fake_client):
            resp = self.client.post(
                "/api/agent/test",
                json={"provider": "zhipu", "api_key": "my-zhipu-key", "model": "glm-4-flash-250414"},
            )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertTrue(data["ok"])
        self.assertEqual(data["provider"], "zhipu")
        self.assertTrue(data["using_custom_key"])


if __name__ == "__main__":
    unittest.main()
