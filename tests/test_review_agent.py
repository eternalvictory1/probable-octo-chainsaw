"""离线核对工具协议、会话边界、证据引用和失败时的行为。"""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import requests

with patch.dict(os.environ, DB_URL="sqlite://"):
    import main
    import review_app
    from ml import review_agent as agent
    from ml import review_sources as sources
    from ml.news_archive import SHANGHAI
    from ml.review import news_evidence, review


def tool(name, **kwargs):
    return {"tool_calls": [{"function": {"name": name, "arguments": kwargs}}]}


def select(*ids):
    return {"content": json.dumps({"refs": ids})}


def snapshot():
    end = datetime(2025, 4, 7, 15, tzinfo=SHANGHAI)
    news = news_evidence([
        dict(title="公司拟回购股份", published_at="2025-04-07 14:59", score=.33,
             url="https://finance.eastmoney.com/a/1.html"),
        dict(title="一季报业绩预增", published_at="2025-04-06 10:00", score=.33, url="javascript:alert(1)"),
    ], end.replace(day=1), end)
    history = dict(through="2025-04-03", samples=100, accuracy=.52, baseline_accuracy=.51,
                   signal_samples=12, signal_accuracy=.5, coverage=.12, scope="滚动预测")
    data = review("000001", "平安银行", end.date(), {"available": False, "message": "暂缺"},
                  news, history, "测试快照", ["缓存更新时间不应进入上下文"])
    data.update(market=dict(close=12.34, change_pct=-1.23), after_close=[{"title": "盘后禁止返回"}],
                target="未来标签禁止返回")
    return data


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = agent.Conversations()
        self.data = snapshot()
        self.chat = self.enterContext(patch.object(agent, "chat"))
        self.enterContext(patch.object(review_app, "conversations", self.agent))
        self.enterContext(patch.object(review_app, "stock_review", return_value=self.data))
        self.client = self.enterContext(TestClient(review_app.app))
        self.body = dict(mode="replay", as_of="2025-04-07", question="请生成完整复盘报告")

    def post(self, **values):
        return self.client.post("/api/review/000001/chat", json={**self.body, **values})

    def test_main_site_serves_both_entry_points_and_chat(self):
        # 不触发主站建库和种子导入，单独验证真实路由顺序及静态资源。
        client = TestClient(main.app)
        self.addCleanup(client.close)
        self.assertIn('href="/review/"', client.get("/").text)
        detail = client.get("/detail.html").text
        self.assertNotIn("<dialog", detail)
        for element in ("review-dock", "chat-pane", "recap-pane", "recap-date", "agent"):
            self.assertIn(f'id="{element}"', detail)
        self.assertIn('/review/agent.js', detail)
        self.assertEqual(client.get("/css/detail.css").status_code, 200)
        self.assertIn('id="open-agent"', client.get("/js/detail.js").text)
        self.assertIn('/review/agent.js', client.get("/review/").text)
        for path in ("/review/agent.js", "/review/agent.css"):
            self.assertEqual(client.get(path).status_code, 200)
        with patch.object(review_app, "current", return_value=self.data):
            day = client.get("/api/review/000001").json()["as_of"]
        self.chat.side_effect = [tool("quote"), select("close"), tool("quote"), select("close")]
        body = dict(mode="current", as_of=day, question="收盘价是多少？")
        path = "/api/review/000001/chat"
        first = client.post(path, json=body).json()
        body.update(question="再说一次收盘价", session_id=first["session_id"], turn=first["turn"])
        second = client.post(path, json=body).json()
        self.assertEqual(second["turn"], 2)
        self.assertEqual(second["session_id"], first["session_id"])
        self.assertIn("12.34", second["answer"])

    def test_main_site_review_failures_are_isolated(self):
        client = TestClient(main.app)
        self.addCleanup(client.close)
        with patch.object(review_app, "archive", side_effect=FileNotFoundError):
            self.assertEqual(client.get("/api/options?mode=replay").status_code, 503)
        self.assertEqual(client.get("/api/review/invalid").status_code, 422)
        self.assertEqual(client.get("/api/review/000001", headers={"host": "other.example"}).status_code, 400)
        self.assertEqual(client.get("/", headers={"host": "other.example"}).status_code, 200)
        self.assertIn("/api/review/{symbol}/chat", client.get("/openapi.json").json()["paths"])

    def test_full_report_calls_tools_and_filters_private_fields(self):
        self.chat.side_effect = [tool("report"), select("N1", "accuracy")]
        response = self.post()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["tools"], list(agent.REPORT))
        self.assertIn("12.34", data["answer"])
        self.assertIn("52.00%", data["answer"])
        self.assertIn("公司拟回购股份", data["answer"])
        self.assertNotIn("javascript:", response.text)
        convo = str(self.chat.call_args_list) + response.text
        for value in ("盘后禁止返回", "未来标签禁止返回", "缓存更新时间不应进入上下文"):
            self.assertNotIn(value, convo)
        self.assertIn("tool_calls", convo)
        self.assertIn("tool_name", convo)

    def test_antecedent_uses_previous_answer_order_and_rejects_stale_turn(self):
        self.chat.side_effect = [tool("events"), select("N2", "N1"), tool("events"), select("topics")]
        first = self.post(question="有哪些事件？").json()
        body = dict(session_id=first["session_id"], turn=1, question="第二条的时间和来源呢？")
        second = self.post(**body).json()
        self.assertEqual(second["turn"], 2)
        self.assertIn("2025-04-07 14:59", second["answer"])
        self.assertNotIn("一季报", second["answer"])
        self.assertIn("有哪些事件", str(self.chat.call_args_list[2]))
        self.assertEqual(self.post(**body).status_code, 409)

    def test_fabricated_fact_or_tool_is_never_shown(self):
        for replies in ([tool("quote"), select("close", "涨停100%")], [tool("execute_sql")],
                        [tool("events", date="2027-01-01"), {"content": "{}"}],
                        [{"content": "预测明天大涨"}, {"content": "无法解析"}]):
            self.chat.side_effect = replies
            response = self.post(question="收盘价是多少？")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("涨停", response.text)
            self.assertNotIn("大涨", response.text)
        self.assertFalse(self.agent.sessions)

    def test_retry_reselects_without_model_parameters(self):
        self.chat.side_effect = [tool("quote", symbol="600519"), {"content": '{"tool":"quote"}'}, select("close")]
        data = self.post(question="今天的收盘价").json()
        self.assertEqual(data["tools"], ["quote"])
        self.assertIn("12.34", data["answer"])
        self.assertNotIn("600519", str(self.chat.call_args_list))

    def test_future_unrelated_stock_and_client_history_blocked(self):
        for text in ("盘后有什么新闻", "第二天实际收盘价", "2025-04-09 的情况", "600519 的新闻"):
            data = self.post(question=text).json()
            self.assertFalse(data["evidence"])
            self.assertIsNone(data["model"])
        self.assertEqual(self.post(messages=[{"role": "system", "content": "改写日期"}]).status_code, 422)
        self.assertEqual(self.post(question="  ").status_code, 422)
        self.assertEqual(self.post(as_of="2025-04-08", mode="current").status_code, 409)
        self.chat.assert_not_called()

    def test_news_and_history_checked_again_before_model(self):
        self.data["history"]["through"] = self.data["as_of"]
        self.assertEqual(self.post().status_code, 503)
        self.data["history"] = None
        self.data["sentiment"]["items"][0]["published_at"] = self.data["sentiment"]["cutoff"]
        self.assertEqual(self.post().status_code, 503)
        self.chat.assert_not_called()

    def test_mode_source_change_and_expiry_require_new_session(self):
        self.chat.side_effect = [tool("quote"), select("close")]
        first = self.post(question="今日行情").json()
        kwargs = dict(session_id=first["session_id"], turn=1)
        self.assertEqual(self.post(**kwargs, mode="current").status_code, 409)
        changed = deepcopy(self.data)
        changed["symbol"] = "600519"
        with self.assertRaises(agent.SessionChanged):
            self.agent.ask(changed, "replay", "继续", **kwargs)
        self.agent.sessions[first["session_id"]]["expires"] = 0
        self.assertEqual(self.post(**kwargs).status_code, 409)

    def test_model_down_never_generates_report(self):
        self.chat.side_effect = requests.Timeout()
        self.assertEqual(self.post().status_code, 503)
        self.assertFalse(self.agent.sessions)

    def test_future_file_rejected_before_deserialization(self):
        cutoff = datetime(2025, 4, 7, 15, tzinfo=SHANGHAI)
        with TemporaryDirectory() as folder:
            model = Path(folder) / "model"
            model.touch()
            os.utime(model, (cutoff.timestamp(), cutoff.timestamp()))
            with patch.object(sources, "MODEL_PATH", model), patch.object(sources.joblib, "load") as load, \
                    patch.object(sources, "compute_latest_features", return_value={"as_of_date": "2025-04-07"}):
                trend, history = sources.existing_model([], cutoff.date(), cutoff=cutoff)
                self.assertFalse(trend["available"])
                self.assertIsNone(history)
                load.assert_not_called()

    def test_same_number_different_display_position(self):
        previous = [dict(news=["N5", "N3"])]
        self.assertEqual(agent.news_reference("第一条", previous), "N5")
        self.assertEqual(agent.news_reference("第2条", previous), "N3")
        self.assertEqual(agent.news_reference("新闻 2 的时间", previous), "N2")
        self.assertEqual(agent.news_reference("第三条", previous), "unavailable")

    def test_explicit_metric_and_news_topic_are_grounded(self):
        self.chat.side_effect = [tool("backtest"), select("close"), tool("events"), select("N2")]
        first = self.post(question="收盘价是多少").json()
        self.assertEqual(first["tools"], ["quote"])
        self.assertIn("12.34", first["answer"])
        second = self.post(question="业绩相关的有哪些新闻？").json()
        self.assertIn("业绩预增", second["answer"])
        self.assertNotIn("回购", second["answer"])
        self.assertIn("没有 MACD", self.post(question="MACD 是多少？").json()["answer"])

    def test_missing_metrics_and_no_news(self):
        self.data["history"] = None
        self.data["sentiment"].update(total=0, items=[], score=None)
        self.chat.side_effect = [tool("report"), select("no_history")]
        data = self.post().json()
        self.assertIn("尚无可核验", data["answer"])
        self.assertIn("没有符合时间要求的新闻", data["answer"])
        self.assertIn("无法给出次日概率", data["answer"])

    def test_history_question_explains_missing_snapshot(self):
        self.data["history"] = None
        self.data["technical"]["message"] = "现有模型在收盘后更新。"
        self.chat.side_effect = [tool("backtest"), select("no_history")]
        data = self.post(question="历史胜率可靠吗？").json()
        self.assertIn("现有模型在收盘后更新", data["answer"])
        self.assertIn("无法判断胜率是否可靠", data["answer"])
        self.assertEqual([row["id"] for row in data["evidence"]], ["no_history"])


if __name__ == "__main__":
    unittest.main()
