"""离线接口回归：内存 SQLite、临时名录和模拟行情，不触碰项目数据。"""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, DB_URL="sqlite://"):
    import database
    import import_quotes as quotes
    import main


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.db = create_engine("sqlite://", poolclass=StaticPool,
                                connect_args={"check_same_thread": False})
        self.addCleanup(self.db.dispose)
        for module in (database, quotes, main):
            self.enterContext(patch.object(module, "engine", self.db))
        database.init_db()
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.catalog = directory / "stock_catalog.csv"
        self.catalog.write_text(
            "symbol,name,industry\n000001,平安银行,其他\n000002,银行A,银行\n"
            "000003,银行,银行\n600519,贵州茅台,白酒\n", encoding="utf-8-sig")
        self.enterContext(patch.object(main, "CATALOG_PATH", self.catalog))
        self.enterContext(patch.object(quotes, "CATALOG_PATH", self.catalog))
        self.enterContext(patch.object(quotes, "DATA_DIR", directory))
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.raw = pd.DataFrame({
            "date": pd.bdate_range("2025-01-01", periods=121),
            "open": 10, "high": 11, "low": 10, "close": [10] + [11] * 120,
            "volume": 2**53 + 1,
        })
        self.sina = self.enterContext(patch("akshare.stock_zh_a_hist_sina", return_value=self.raw))
        self.industry = self.enterContext(patch("import_quotes.requests.get", side_effect=quotes.requests.Timeout))

    def rows(self, sql):
        with self.db.connect() as conn:
            return conn.execute(text(sql)).all()

    def add(self, symbol, default=False, viewed=None):
        with self.db.begin() as conn:
            conn.execute(text("INSERT INTO stocks VALUES (:s,'测试','其他',10,0,:d,:v)"),
                         {"s": symbol, "d": default, "v": viewed})
            conn.execute(text("INSERT INTO daily_quotes VALUES (NULL,:s,'2025-01-01',10,10,10,10,1,0)"),
                         {"s": symbol})

    def test_upgrade_old_table_and_preserve_watchlist(self):
        with self.db.begin() as conn:
            conn.exec_driver_sql("DROP TABLE stocks")
            conn.exec_driver_sql("CREATE TABLE stocks (symbol TEXT PRIMARY KEY, name TEXT, "
                                 "industry TEXT, close REAL, change_pct REAL)")
            conn.exec_driver_sql("INSERT INTO stocks VALUES ('600519','贵州茅台','白酒',10,0)")
        database.init_db()
        self.assertEqual(self.rows("SELECT is_default,last_viewed_at FROM stocks"), [(1, None)])
        self.add("000001", True)
        self.client.patch("/api/stocks/600519/watchlist", json={"is_default": False})
        database.init_db()
        self.assertEqual(self.rows("SELECT symbol FROM stocks WHERE is_default=1"), [("000001",)])

    def test_incomplete_catalog_preserves_existing_file(self):
        before = self.catalog.read_bytes()
        partial = pd.DataFrame({"code": [1], "name": ["平安银行"]})
        with patch("akshare.stock_info_a_code_name", return_value=partial):
            with self.assertRaisesRegex(ValueError, "名录不完整"):
                quotes.update_catalog()
        self.assertEqual(self.catalog.read_bytes(), before)
        self.industry.assert_not_called()

    def test_local_search_ranking_flags_and_reload(self):
        self.add("000001")
        self.add("000002", True)

        def search(q, limit=8):
            return self.client.get("/api/catalog/search", params={"q": q, "limit": limit}).json()["data"]

        self.assertEqual(search("  "), [])
        items = search(" 银行 ")
        self.assertEqual([i["symbol"] for i in items], ["000003", "000002", "000001"])
        self.assertEqual([(i["in_db"], i["is_default"]) for i in items],
                         [(False, False), (True, True), (True, False)])
        self.assertEqual(search("a")[0]["symbol"], "000002")
        self.assertEqual(search("银行Ａ")[0]["symbol"], "000002")
        self.assertEqual(search("000", 1)[0]["symbol"], "000001")
        self.assertEqual(search("000001"), items[-1:])
        self.assertEqual(self.client.get("/api/catalog/search?limit=21").status_code, 422)
        stamp = self.catalog.stat().st_mtime + 5
        self.catalog.write_text(
            "symbol,name,industry\n000001,新名称,银行\n000002,万科Ａ,其他\n",
            encoding="utf-8-sig",
        )
        os.utime(self.catalog, (stamp, stamp))
        self.assertEqual(search("000001")[0]["name"], "新名称")
        self.assertEqual(search("万科a")[0]["symbol"], "000002")
        self.catalog.unlink()
        self.assertEqual(search("000001"), [])
        self.sina.assert_not_called()
        self.industry.assert_not_called()

    def test_sync_once_concurrent_cache_and_no_csv(self):
        url = "/api/stocks/000001/sync"
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.client.post(url).json()["data"], range(2)))
        results.sort(key=lambda r: r["synced"])
        self.assertEqual([(r["synced"], r["days"]) for r in results], [(False, None), (True, 120)])
        self.assertFalse(results[1]["stock"]["is_default"])
        self.assertEqual(results[1]["stock"]["industry"], "其他")
        self.sina.assert_called_once()
        self.assertEqual(self.sina.call_args.kwargs["symbol"], "sz000001")
        self.industry.assert_called_once()
        self.assertEqual(list(quotes.DATA_DIR.iterdir()), [self.catalog])
        rows = self.rows("SELECT volume,change_pct FROM daily_quotes ORDER BY trade_date")
        self.assertEqual(len(rows), 120)
        self.assertEqual(rows[0], (2**53 + 1, 10))

    def test_watchlist_force_refresh_and_detail_touch(self):
        self.add("000001")
        url = "/api/stocks/000001"
        stock = self.client.get(url).json()["data"]["stock"]
        self.assertIsInstance(stock["last_viewed_at"], str)
        for flag in (True, False):
            result = self.client.patch(url + "/watchlist", json={"is_default": flag})
            self.assertIs(result.json()["data"]["is_default"], flag)
            data = self.client.get("/api/stocks?only_default=true").json()["data"]
            self.assertEqual(data["total"], int(flag))
            result = self.client.post(url + "/sync?force=true").json()["data"]
            self.assertIs(result["stock"]["is_default"], flag)
        self.assertEqual(self.client.patch("/api/stocks/000002/watchlist",
                                           json={"is_default": True}).status_code, 404)
        self.assertEqual(self.client.get("/api/stocks").json()["data"]["total"], 1)

    def test_save_preserves_view_time_and_known_industry(self):
        self.add("000001", True, "2025-01-01")
        daily = quotes.clean_quotes(self.raw, "000001")
        quotes.save_quotes("000001", "平安银行", "银行", daily, touch_viewed=False)
        self.assertEqual(self.rows("SELECT last_viewed_at,is_default FROM stocks"), [("2025-01-01", 1)])
        match = self.client.get("/api/catalog/search?q=000001").json()["data"][0]
        self.assertEqual(match["industry"], "银行")
        self.assertTrue(match["is_default"])
        self.client.post("/api/stocks/000001/sync")
        self.assertNotEqual(self.rows("SELECT last_viewed_at FROM stocks"), [("2025-01-01",)])
        self.sina.assert_not_called()

    def test_lru_removes_both_tables_and_protects_defaults(self):
        self.add("600519", True)
        self.add("000001", viewed="2025-03-01")
        self.add("000002", viewed="2025-01-01")
        self.add("000003", viewed="2025-02-01")
        self.assertEqual(quotes.evict_temp_stocks(max_temp=2), ["000002"])
        for table in ("stocks", "daily_quotes"):
            self.assertEqual(self.rows(f"SELECT symbol FROM {table} ORDER BY symbol"),
                             [("000001",), ("000003",), ("600519",)])
        self.assertEqual(quotes.evict_temp_stocks(max_temp=0), ["000003", "000001"])
        self.assertEqual(self.rows("SELECT symbol FROM daily_quotes"), [("600519",)])

    def test_sync_evicts_oldest_and_refresh_updates_all_preserving_state(self):
        self.add("000003")
        self.add("000002", True, "2025-01-01")
        with patch.object(quotes, "DEFAULT_MAX_TEMP_STOCKS", 1):
            result = self.client.post("/api/stocks/000001/sync").json()["data"]
        self.assertEqual(result["evicted"], ["000003"])
        before_views = dict(self.rows("SELECT symbol, last_viewed_at FROM stocks"))

        # 默认更新全部已收录股票（自选 + 临时收录），不改变自选状态与最近浏览时间
        response = self.client.post("/api/stocks/refresh").json()["data"]
        self.assertEqual((response["total"], response["success"]), (2, 2))
        self.assertEqual([item["symbol"] for item in response["results"]], ["000002", "000001"])
        self.assertEqual(dict(self.rows("SELECT symbol, is_default FROM stocks")), {"000001": 0, "000002": 1})
        self.assertEqual(dict(self.rows("SELECT symbol, last_viewed_at FROM stocks")), before_views)
        self.assertEqual(list(quotes.DATA_DIR.iterdir()), [self.catalog])
        self.assertTrue(self.client.get("/api/stocks/refresh/status").json()["data"]["last_updated_today"])

        # 显式传 only_default=true 时仅更新自选股
        watch_only = self.client.post("/api/stocks/refresh", params={"force": "true", "only_default": "true"}).json()["data"]
        self.assertEqual((watch_only["total"], watch_only["success"]), (1, 1))
        self.assertEqual(watch_only["results"][0]["symbol"], "000002")

    def test_invalid_unknown_short_empty_and_network_errors(self):
        for symbol, status in (("100099", 422), ("00000", 422), ("000009", 404)):
            self.assertEqual(self.client.post(f"/api/stocks/{symbol}/sync").status_code, status)
        self.sina.assert_not_called()
        self.sina.side_effect = [self.raw.head(89), pd.DataFrame(), OSError("offline")]
        for status in (422, 422, 502):
            self.assertEqual(self.client.post("/api/stocks/000001/sync").status_code, status)
        self.assertFalse(self.rows("SELECT * FROM stocks"))

    def test_scope_tabs_sort_and_stats_counts(self):
        with self.db.begin() as conn:
            conn.execute(text("INSERT INTO stocks VALUES ('600519','贵州茅台','白酒',1500,1.2,0,'2025-01-01 09:00:00')"))
            conn.execute(text("INSERT INTO stocks VALUES ('300750','宁德时代','新能源',200,3.5,1,'2025-01-01 10:00:00')"))
            conn.execute(text("INSERT INTO stocks VALUES ('000001','平安银行','银行',11,5.0,0,'2025-01-02 11:00:00')"))

        stats = self.client.get("/api/stats").json()["data"]
        self.assertEqual((stats["total"], stats["watchlist_count"], stats["featured_count"]), (3, 1, 2))

        watchlist = [s["symbol"] for s in self.client.get("/api/stocks", params={"scope": "watchlist"}).json()["data"]["items"]]
        featured = [s["symbol"] for s in self.client.get("/api/stocks", params={"scope": "featured"}).json()["data"]["items"]]
        recent = [s["symbol"] for s in self.client.get("/api/stocks", params={"scope": "recent", "sort": "recent"}).json()["data"]["items"]]
        self.assertEqual(watchlist, ["300750"])
        self.assertEqual(featured, ["300750", "600519"])
        self.assertEqual(recent, ["000001", "300750", "600519"])
        self.assertEqual(self.client.get("/api/stocks", params={"scope": "invalid"}).status_code, 422)
