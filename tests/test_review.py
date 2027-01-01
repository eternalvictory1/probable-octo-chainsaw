"""复盘只读、事件分类和时点隔离。无需联网或本地实验快照。"""
from datetime import date, datetime
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, DB_URL="sqlite://"):
    import database
    from ml import review_sources as sources
    from ml.news_archive import SHANGHAI
    from ml.review import news_evidence, review, safe_link, topics
    from review_app import app

DAY = date(2025, 4, 7)
START = datetime(2025, 4, 3, 15, tzinfo=SHANGHAI)
END = datetime(2025, 4, 7, 15, tzinfo=SHANGHAI)
FACTORS = dict(ma5_bias=1, ma_trend=1, volume_ratio=1, rsi_6=40, return_5d=2)


def item(stamp, title="拟回购股份", score=.33):
    return dict(published_at=stamp, title=title, score=score, url="javascript:alert(1)")


class ReviewTests(unittest.TestCase):
    def test_cutoff_qualified_and_duplicate(self):
        items = [item("2025-04-03 14:59", "预增"), item("2025-04-03 15:00"),
                 item("2025-04-03 15:01"), item("2025-04-07T14:59:59+08:00", "被立案调查", -.33),
                 item("2025-04-07 15:00", "产品获批上市"), item("2025-04-07", "未精确到分钟")]
        block = news_evidence(items, START, END)
        self.assertEqual((block["total"], block["missing_time"], block["score"]), (2, 1, 50))
        self.assertEqual(block["items"][0]["topics"], ["监管与处罚"])
        self.assertTrue(block["items"][1]["qualified"])
        self.assertIsNone(block["items"][1]["url"])
        self.assertIsNone(safe_link("https://finance.eastmoney.com.evil.test/x"))
        self.assertTrue(safe_link("https://finance.sina.com.cn/x"))

    def test_topics(self):
        self.assertEqual(topics("券商维持“增持”评级"), [])
        self.assertEqual(topics("净利润预增 股东拟增持并回购"), ["业绩与预告", "股东增持", "股份回购"])
        self.assertEqual(topics("减持后中标并购项目"), ["股东减持", "合同与订单", "并购重组"])
        self.assertEqual(topics("新品量产后遭遇债务违约"), ["产品与技术", "经营风险"])

    def test_cross_check_keeps_technical_probability(self):
        for probability, score, verdict in [
            (.55, .33, "方向一致"), (.45, .33, "方向冲突"), (.5, -.33, "方向不明确"),
            (.45, -.33, "方向一致"), (.55, 0, "方向不明确"), (.55, None, "证据不足"),
        ]:
            t = sources.technical("模型", probability, FACTORS)
            items = [] if score is None else [item("2025-04-04 13:00", score=score)]
            result = review("000001", "平安银行", DAY, t, news_evidence(items, START, END), None, "", [])
            self.assertEqual(result["verdict"], verdict)
            self.assertAlmostEqual(result["technical"]["up_probability"], probability * 100)
            self.assertNotIn("fusion", result)
            if score is None:
                self.assertIsNone(result["sentiment"]["score"])

    def test_only_earlier_realized_outcomes(self):
        forecasts = pd.DataFrame(dict(
            label_date=["2025-04-01", "2025-04-02", "2025-04-03", "2025-04-07", "2025-04-08"],
            technical=[.55, .51, .9, .9, .99], target=[1, -1, None, 1, 1], majority=[-1]*5))
        history = sources.prior_metrics(forecasts, DAY.isoformat())
        self.assertEqual(history["samples"], 2)
        self.assertEqual(history["accuracy"], .5)
        self.assertEqual(history["signal_accuracy"], 1)
        self.assertEqual(history["coverage"], .5)
        self.assertIsNone(sources.prior_metrics(forecasts, "2025-04-01"))
        self.assertIsNone(sources.prior_metrics(forecasts.assign(technical=.5), "2025-04-07")["signal_accuracy"])

    def test_reject_test_period_before_opening_files(self):
        with patch.object(sources, "archive") as files, TestClient(app) as client:
            self.assertEqual(client.get("/api/review/000001?as_of=2026-06-05").status_code, 404)
            self.assertEqual(client.get("/api/review/apple").status_code, 422)
            self.assertEqual(client.get("/api/review/000001?as_of=bad").status_code, 422)
            files.assert_not_called()

    def test_replay_does_not_expose_target_or_future(self):
        dates = ["2025-03-28", "2025-03-31", "2025-04-01", "2025-04-02", "2025-04-03", "2025-04-07"]
        rf = pd.DataFrame([dict(symbol="000001", trade_date=dates[-1], technical=.61,
                                label_date="2025-04-08", target=-1, majority=-1)])
        features = pd.DataFrame([dict(symbol="000001", trade_date=dates[-1], **FACTORS)])
        news = pd.DataFrame([dict(symbol="000001", trade_date=dates[-1], **item("2025-04-07 14:59")),
                             dict(symbol="000001", trade_date=dates[-1], **item("2025-04-07 15:00", "减持"))])
        saved = (rf, features.set_index(["trade_date", "symbol"]), news, dates)
        with patch.object(sources, "archive", return_value=saved), TestClient(app) as client:
            response = client.get("/api/review/000001?as_of=2025-04-07")
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertNotIn("target", response.text)
            self.assertNotIn("减持", response.text)
            self.assertIsNone(result["history"])
            self.assertEqual(result["verdict"], "方向一致")

    def test_web_snapshot_read_only_and_post_close_isolated(self):
        db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(db.dispose)
        with db.begin() as conn:
            conn.execute(text("CREATE TABLE stocks(symbol TEXT, name TEXT)"))
            conn.execute(text("CREATE TABLE daily_quotes(symbol TEXT, trade_date TEXT, close REAL, volume REAL, change_pct REAL)"))
            conn.execute(text("CREATE TABLE stock_news(id INTEGER, symbol TEXT, title TEXT, url TEXT, pub_time TEXT, sentiment_score REAL, fetched_at TEXT)"))
            conn.execute(text("INSERT INTO stocks VALUES('000001','平安银行')"))
            conn.execute(text("INSERT INTO daily_quotes VALUES('000001','2025-04-07',10,100,1)"))
            for i, (pub, fetched) in enumerate([("14:10","14:20"), ("14:20","15:20"), ("15:00","15:21")]):
                conn.execute(text("INSERT INTO stock_news VALUES(:i,'000001',:title,'',:pub,1,:fetched)"),
                             dict(i=i, title=f"业绩{i}", pub=f"2025-04-07 {pub}", fetched=f"2025-04-07 {fetched}"))
            conn.execute(text("PRAGMA query_only=ON"))
        with patch.object(database, "engine", db), TestClient(app) as client:
            result = client.get("/api/review/000001").json()
            self.assertFalse(result["technical"]["available"])
            self.assertEqual([x["title"] for x in result["sentiment"]["items"]], ["业绩0"])
            self.assertEqual([x["title"] for x in result["after_close"]], ["业绩2"])
            self.assertEqual(client.get("/api/review/999999").status_code, 404)
            self.assertEqual(client.get("/api/options?mode=current").json()[0]["symbol"], "000001")

    def test_future_model_never_predicts(self):
        with patch.object(sources, "compute_latest_features", return_value={"as_of_date": str(DAY)}), \
                patch.object(sources, "MODEL_PATH"), patch.object(sources.joblib, "load") as load:
            load.return_value = {"date_range": {"test": ["2025-04-01", "2025-04-08"]}}
            trend, history = sources.existing_model([], DAY)
            self.assertFalse(trend["available"])
            self.assertIsNone(history)
            self.assertIn("评估期", trend["message"])

    def test_unavailable_model_still_shows_observed_indicators(self):
        db = create_engine("sqlite://")
        self.addCleanup(db.dispose)
        with db.begin() as conn:
            conn.execute(text("CREATE TABLE stocks(symbol TEXT, name TEXT)"))
            conn.execute(text("CREATE TABLE daily_quotes(symbol TEXT, trade_date TEXT, close REAL, volume REAL, change_pct REAL)"))
            conn.execute(text("CREATE TABLE stock_news(id INTEGER, symbol TEXT, title TEXT, url TEXT, pub_time TEXT, sentiment_score REAL, fetched_at TEXT)"))
            conn.execute(text("INSERT INTO stocks VALUES('000333','美的集团')"))
            dates = pd.bdate_range(end=DAY, periods=21)
            conn.execute(text("INSERT INTO daily_quotes VALUES('000333',:day,:price,100,1)"),
                         [dict(day=str(day.date()), price=100+i) for i, day in enumerate(dates)])
        with patch.object(database, "engine", db), patch.object(sources, "MODEL_PATH") as model:
            model.open.side_effect = FileNotFoundError
            with self.assertLogs(level="WARNING"):
                data = sources.current("000333")
        self.assertFalse(data["technical"]["available"])
        self.assertNotIn("up_probability", data["technical"])
        self.assertEqual(data["technical"]["factors"][-1]["value"], "100.0")
        self.assertEqual(data["market"]["close"], 120)
        self.assertIsNone(data["history"])
        self.assertIsNone(data["sentiment"]["score"])


if __name__ == "__main__":
    unittest.main()
