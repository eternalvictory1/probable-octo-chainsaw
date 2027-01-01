"""隔离时钟、内存库和临时模型，验证真实写入路径及时间隔离。"""

from datetime import datetime, timedelta
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
import joblib
import pandas as pd
from sklearn.dummy import DummyClassifier
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, DB_URL="sqlite://"):
    import database
    import import_quotes
    import main
    from ml import live_review as live, model_versions, sentiment
    from ml.features import FEATURES
    from ml.live_archive import live_metrics
    from ml.news_archive import SHANGHAI
    from ml.review_tools import validate


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(self.db.dispose)
        for module in (database, import_quotes, main, sentiment):
            self.enterContext(patch.object(module, "engine", self.db))
        self.path = Path(self.enterContext(TemporaryDirectory())) / "trend_model.joblib"
        self.enterContext(patch.object(live, "MODEL_PATH", self.path))
        self.clock = datetime(2025, 4, 7, 15, 20, tzinfo=SHANGHAI)
        for module in (live, model_versions, import_quotes):
            self.enterContext(patch.object(module, "now_cn", side_effect=lambda: self.clock))
        database.init_db()
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.symbol = "000333"
        self.path_api = "/api/review/" + self.symbol
        self.raw = pd.DataFrame(
            dict(
                date=pd.bdate_range(end=self.clock.date(), periods=100),
                open=100,
                high=105,
                low=95,
                close=100,
                volume=500,
            )
        )
        self.clock -= timedelta(days=3)
        self.meta = self.model()
        self.clock += timedelta(days=3)

    def model(self, end="2025-04-03", up=1):
        estimator = DummyClassifier(strategy="constant", constant=up)
        estimator.fit(pd.DataFrame([[1] * 11, [2] * 11], columns=FEATURES), [0, 1])
        bundle = dict(
            model=estimator,
            model_name="测试",
            label_through=end,
            features=FEATURES,
            train_samples=2,
            test_samples=2,
            baseline_up=0,
            trained_at=self.clock.isoformat(),
            accuracy=0.5,
            signal_accuracy=0.5,
            signal_samples=2,
            date_range={"train": ["2025-03-03", "2025-03-14"], "test": ["2025-03-17", "2025-03-31"]},
        )
        with self.path.open("wb") as f:
            joblib.dump(bundle, f)
        return model_versions.register(self.path)

    def save(self, raw=None, request=None):
        raw = self.raw if raw is None else raw
        bars = import_quotes.clean_quotes(raw, self.symbol)
        import_quotes.save_quotes(self.symbol, "美的集团", "家电", bars)
        live.on_sync(self.db, self.symbol, "美的集团", raw, bars, request or self.clock)

    def news(self, title, pub, fetched):
        item = dict(
            symbol=self.symbol,
            title=title,
            source="新浪财经",
            url="",
            sentiment_label="positive",
            sentiment_score=0.3,
            matched_words="",
            pub_time="2025-04-07 " + pub,
        )
        sentiment._save_news(self.symbol, [item], datetime.fromisoformat("2025-04-07 " + fetched))

    def rows(self, sql="SELECT * FROM stock_predictions ORDER BY trade_date"):
        with self.db.connect() as conn:
            return conn.execute(text(sql)).mappings().all()

    def test_version_selection_and_hash(self):
        newer = self.model(end="2025-04-07", up=0)
        self.assertNotEqual(self.meta["version"], newer["version"])
        self.assertEqual(len(live.model_catalog()), 2)
        selected, _ = model_versions.eligible_model(self.path, self.clock)
        self.assertEqual(selected["version"], self.meta["version"])
        artifact = self.path.parent / "archive" / (self.meta["version"] + ".joblib")
        with artifact.open("ab") as f:
            f.write(b"changed")
        with self.assertLogs(level="ERROR"):
            self.assertIsNone(model_versions.eligible_model(self.path, self.clock))

    def test_first_commit_and_outcome_do_not_change_history(self):
        self.save()
        self.assertEqual(len(self.rows()), 1)
        self.clock += timedelta(minutes=1)
        self.model(up=0)
        self.save()
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["model_version"], self.meta["version"])
        path = self.path_api + "?mode=history&as_of=2025-04-07"
        first = self.client.get(path).json()
        self.assertEqual(first["technical"]["signal"], "偏强")
        self.assertEqual(live.latest(self.symbol)["technical"], first["technical"])
        self.assertIsNone(first["history"])
        self.clock += timedelta(days=1)
        raw = self.raw.copy()
        raw.loc[len(raw)] = [pd.Timestamp("2025-04-08"), 101, 104, 98, 103, 100]
        self.save(raw, self.clock.replace(hour=14))
        self.assertIsNone(self.rows()[0]["verified_at"])
        self.save(raw)
        row, second = self.rows()
        self.assertEqual((row["is_correct"], row["target_date"]), (1, "2025-04-08"))
        self.assertAlmostEqual(row["actual_return"], 3)
        self.assertIsNone(second["verified_at"])
        self.assertEqual(first, self.client.get(path).json())
        self.assertNotIn("actual_return", str(first))
        self.clock += timedelta(days=1)
        with self.db.connect() as conn:
            stats = live_metrics(conn, self.meta["version"], self.clock)
            self.assertEqual((stats["samples"], stats["signal_accuracy"], stats["coverage"]), (1, 1, 1))
            self.assertIsNone(live_metrics(conn, self.meta["version"], self.clock - timedelta(days=1)))
            self.assertIsNone(live_metrics(conn, second["model_version"], self.clock))
        self.assertEqual(self.client.get(self.path_api + "/predictions").json()["records"][1]["is_correct"], 1)

    def test_revised_base_or_missing_next_close_stays_pending(self):
        self.save()
        self.clock += timedelta(days=1)
        raw = self.raw.copy()
        raw.loc[99, "close"] = 99
        raw.loc[len(raw)] = [pd.Timestamp("2025-04-08"), 101, 104, 98, 103, 100]
        self.save(raw)
        self.assertIsNone(self.rows()[0]["target_date"])
        raw.loc[99, "close"] = 100
        raw.loc[100, "close"] = 0
        self.clock += timedelta(days=1)
        raw.loc[len(raw)] = [pd.Timestamp("2025-04-09"), 101, 104, 98, 103, 100]
        self.save(raw)
        self.assertIsNone(self.rows()[0]["verified_at"])

    def test_no_backfill_no_intraday_no_filled_close(self):
        self.save(request=self.clock.replace(hour=14))
        self.save(self.raw.iloc[:-1])
        missing = self.raw.copy()
        missing.loc[99, "close"] = 0
        self.save(missing)
        self.assertFalse(self.rows())
        self.clock += timedelta(days=1)
        self.save()
        self.assertFalse(self.rows())
        self.assertEqual(self.client.get(self.path_api + "?mode=history&as_of=2025-04-07").status_code, 404)
        self.assertEqual(self.client.get(self.path_api + "?mode=latest&as_of=2025-04-07").status_code, 422)
        self.assertEqual(self.client.get(self.path_api + "?mode=history").status_code, 422)

    def test_news_cutoff_first_seen_and_immutable_archive(self):
        self.news("公司拟回购股份", "14:01", "14:03")
        self.news("公司拟回购股份", "14:01", "14:05")
        self.news("迟到标题", "14:10", "15:00")
        self.news("盘后公告", "15:01", "15:02")
        self.news("未来新闻", "16:00", "15:03")
        database.init_db()
        self.assertEqual(len(self.rows("SELECT * FROM stock_news_archive")), 4)
        self.save()
        path = self.path_api + "?mode=history&as_of=2025-04-07"
        first = self.client.get(path).json()
        validate(first, "history")
        self.assertEqual(first["sentiment"]["total"], 1)
        self.assertEqual(first["sentiment"]["items"][0]["topics"], ["股份回购"])
        self.assertNotIn("盘后公告", str(first))
        current = self.client.get(self.path_api + "?mode=latest").json()
        validate(current, "latest")
        self.assertEqual(current["sentiment"]["total"], 3)
        self.assertIn("盘后公告", str(current))
        self.assertNotIn("未来新闻", str(current))
        self.assertEqual(self.client.delete("/api/stocks/" + self.symbol).status_code, 200)
        self.assertEqual(first, self.client.get(path).json())
        self.assertEqual(len(self.rows("SELECT * FROM stock_news_archive")), 4)
        self.assertEqual(self.client.get("/api/options?mode=history").json()[0]["dates"], ["2025-04-07"])

    def test_online_sync_creates_record_without_csv(self):
        with patch("akshare.stock_zh_a_hist_sina", return_value=self.raw):
            import_quotes.sync_stock(
                self.symbol, "sz000333", "美的集团", "家电", save_csv=False, raise_errors=True, allow_fallback=False
            )
        self.assertEqual(self.rows()[0]["model_version"], self.meta["version"])

    def test_latest_and_history_sessions_cannot_mix(self):
        self.news("收盘前的公告", "14:10", "14:20")
        self.news("盘后公告", "15:01", "15:02")
        self.save()
        url = self.path_api + "/chat"
        body = dict(mode="latest", as_of="2025-04-07", question="盘后有哪些新闻？")
        with patch("ml.review_agent.chat") as chat:
            chat.side_effect = [
                {"tool_calls": [{"function": {"name": "events", "arguments": {}}}]},
                {"content": '{"refs":["N1"]}'},
            ]
            answer = self.client.post(url, json=body).json()
            self.assertIn("盘后公告", answer["answer"])
            self.assertNotIn("收盘前的公告", answer["answer"])
            body.update(session_id=answer["session_id"], turn=1, mode="history")
            self.assertEqual(self.client.post(url, json=body).status_code, 409)
            self.clock += timedelta(minutes=1)
            body.update(mode="latest")
            chat.side_effect = [
                {"tool_calls": [{"function": {"name": "events", "arguments": {}}}]},
                {"content": '{"refs":["N1"]}'},
            ]
            self.assertEqual(self.client.post(url, json=body).json()["turn"], 2)

    def test_scheduler_and_market_boundaries(self):
        self.save()
        for hour in (14, 15):
            base = self.clock.replace(hour=hour, minute=0)
            stop = Mock()
            stop.is_set.side_effect = [False, True]
            stop.wait.return_value = False
            with (
                patch.object(main, "now_cn", return_value=base),
                patch.object(main, "sync_stock") as sync,
                patch.object(main, "get_stock_sentiment") as collect,
            ):
                main._daily_collection(stop)
                if hour == 14:
                    collect.assert_called_once()
                    sync.assert_not_called()
                else:
                    collect.assert_not_called()
                    sync.assert_called_once()
                    self.assertFalse(sync.call_args.kwargs["save_csv"])
                    self.assertTrue(sync.call_args.kwargs["require_today"])


if __name__ == "__main__":
    unittest.main()
