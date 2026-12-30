"""离线情感分析与实时新闻缓存回归测试（内存 SQLite + 模拟新浪页面，不联网）。"""
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, DB_URL="sqlite://"):
    import database
    import import_quotes as quotes
    import main
    from ml import sentiment


SAMPLE_HTML = """
<div class="datelist">
  <ul>
    2026-12-30\xa019:51 <a href="https://finance.sina.com.cn/a.shtml"></a><br>
    2026-12-30\xa019:30 <a href="https://finance.sina.com.cn/1.shtml">公司三季报超出预期，回购股份用于注销</a><br>
    2026-12-30\xa018:10 <a href="http://stock.finance.sina.com.cn/stock/go.php/vReport_Show/1.phtml">行业竞争激烈导致毛利率下滑承压</a><br>
    2026-12-30\xa017:00 <a href="javascript:alert(1)">恶意链接应被过滤</a><br>
    2026-12-30\xa016:20 <a href="https://finance.sina.com.cn/2.shtml">公司发布年度股东大会召开通知</a><br>
  </ul>
</div>
"""


class SentimentTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        self.addCleanup(self.db.dispose)
        for module in (database, quotes, main, sentiment):
            self.enterContext(patch.object(module, "engine", self.db))
        database.init_db()
        with self.db.begin() as conn:
            conn.execute(
                text("INSERT INTO stocks VALUES ('600519','贵州茅台','白酒',1532.0,0.26,1,'2026-12-30 08:00:00')")
            )
            conn.execute(
                text("INSERT INTO stocks VALUES ('002396','星网锐捷','通信设备',26.29,10.0,0,'2026-12-30 08:00:00')")
            )
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def _mock_response(self, html=SAMPLE_HTML):
        resp = MagicMock()
        resp.text = html
        resp.raise_for_status.return_value = None
        return resp

    def test_score_text_polarity_and_negation(self):
        pos = sentiment.score_text("三季报超出预期，营收增长且回购注销")
        neg = sentiment.score_text("业绩下滑且面临减持压力，风险加大")
        flipped = sentiment.score_text("估值不算偏高，没有下跌风险")
        neu = sentiment.score_text("公司将于下周召开年度股东大会")
        self.assertEqual(pos["label"], "positive")
        self.assertGreater(pos["score"], 0)
        self.assertEqual(neg["label"], "negative")
        self.assertLess(neg["score"], 0)
        self.assertEqual(flipped["label"], "positive")
        self.assertEqual(neu["label"], "neutral")

    def test_sentiment_endpoint_parse_cache_refresh_and_fallback(self):
        self.assertEqual(self.client.get("/api/stocks/999999/sentiment").status_code, 404)

        with patch("ml.sentiment.requests.get", return_value=self._mock_response()) as mock_get:
            r1 = self.client.get("/api/stocks/600519/sentiment")
            self.assertEqual(r1.status_code, 200)
            d1 = r1.json()["data"]
            self.assertFalse(d1["cached"])
            self.assertEqual(d1["total"], 3)
            self.assertEqual(d1["counts"], {"positive": 1, "neutral": 1, "negative": 1})
            self.assertEqual(d1["news"][0]["pub_time"], "2026-12-30 19:30")
            self.assertEqual(d1["news"][1]["source"], "新浪研报")
            self.assertEqual(mock_get.call_count, 1)

            # 第二次命中 6 小时本地缓存，不再请求外网
            r2 = self.client.get("/api/stocks/600519/sentiment")
            d2 = r2.json()["data"]
            self.assertTrue(d2["cached"])
            self.assertEqual(mock_get.call_count, 1)

        # 断网强制刷新时保留并降级返回旧缓存
        with patch("ml.sentiment.requests.get", side_effect=sentiment.requests.Timeout):
            with patch("ml.sentiment.time.sleep"):
                r3 = self.client.get("/api/stocks/600519/sentiment", params={"refresh": "true"})
        self.assertEqual(r3.status_code, 200)
        d3 = r3.json()["data"]
        self.assertTrue(d3["cached"])
        self.assertEqual(d3["total"], 3)
        self.assertIn("本地缓存", d3["notice"])

    def test_lru_and_delete_cleanup_stock_news(self):
        with patch("ml.sentiment.requests.get", return_value=self._mock_response()):
            self.assertEqual(self.client.get("/api/stocks/002396/sentiment").status_code, 200)
            self.assertEqual(self.client.get("/api/stocks/600519/sentiment").status_code, 200)

        with self.db.connect() as conn:
            cnt = conn.execute(text("SELECT COUNT(*) FROM stock_news WHERE symbol='002396'")).scalar()
        self.assertEqual(cnt, 3)

        # LRU 淘汰临时股 002396 时联动删除其新闻缓存
        evicted = quotes.evict_temp_stocks(max_temp=0)
        self.assertEqual(evicted, ["002396"])
        with self.db.connect() as conn:
            rem_temp = conn.execute(text("SELECT COUNT(*) FROM stock_news WHERE symbol='002396'")).scalar()
            rem_seed = conn.execute(text("SELECT COUNT(*) FROM stock_news WHERE symbol='600519'")).scalar()
        self.assertEqual((rem_temp, rem_seed), (0, 3))

        # DELETE 接口删除股票时同样清理其新闻缓存
        self.assertEqual(self.client.delete("/api/stocks/600519").status_code, 200)
        with self.db.connect() as conn:
            rem_after_del = conn.execute(text("SELECT COUNT(*) FROM stock_news WHERE symbol='600519'")).scalar()
        self.assertEqual(rem_after_del, 0)


if __name__ == "__main__":
    unittest.main()
