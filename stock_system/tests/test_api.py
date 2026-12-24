"""综合接口自动化验证脚本（整合 Day 1 CRUD 与 Day 2 数据库接口）

使用方式：
1. 先在 stock_system 目录下启动服务：
   uvicorn main:app --reload --host 127.0.0.1 --port 8000
2. 再新开终端运行本脚本：
   python tests/test_api.py
"""
import requests

BASE_URL = "http://127.0.0.1:8000"
TEST_SYMBOL = "100099"


def main():
    with requests.Session() as s:
        s.headers.update({"User-Agent": "StockSystemTest/1.0"})

        # 1. 查询股票列表
        r_list = s.get(f"{BASE_URL}/api/stocks", params={"page": 1, "page_size": 10}, timeout=10)
        list_items = r_list.json()["data"]["items"]
        print("1. GET 列表:", r_list.status_code, "total =", r_list.json()["data"]["total"])
        assert r_list.status_code == 200 and r_list.json()["code"] == 0

        # 2. 按行业筛选
        r_ind = s.get(f"{BASE_URL}/api/stocks", params={"industry": "信息技术"}, timeout=10)
        print("2. GET 行业筛选:", r_ind.status_code, "total =", r_ind.json()["data"]["total"])
        assert r_ind.status_code == 200 and r_ind.json()["code"] == 0

        # 3. 查询个股详情（含 MA5 / MA10），优先取列表首只股票，避免硬编码旧模拟代码
        detail_symbol = list_items[0]["symbol"] if list_items else "600519"
        r_detail = s.get(f"{BASE_URL}/api/stocks/{detail_symbol}", params={"days": 30}, timeout=10)
        assert r_detail.status_code == 200, f"查询个股 {detail_symbol} 失败: {r_detail.status_code} {r_detail.text}"
        detail_data = r_detail.json()["data"]
        print("3. GET 详情:", r_detail.status_code, detail_symbol, detail_data["stock"]["name"], "历史条数 =", len(detail_data["history"]))
        assert len(detail_data["history"]) > 0

        # 4. 查询市场统计
        r_stats = s.get(f"{BASE_URL}/api/stats", timeout=10)
        print("4. GET 统计:", r_stats.status_code, r_stats.json()["data"]["total"], "只")
        assert r_stats.status_code == 200 and r_stats.json()["code"] == 0

        # 5. 新增股票（201）
        r_create = s.post(
            f"{BASE_URL}/api/stocks",
            json={"symbol": TEST_SYMBOL, "name": "综合测试股", "industry": "消费", "close": 12.5},
            timeout=10,
        )
        print("5. POST 新增:", r_create.status_code, r_create.json())
        assert r_create.status_code == 201 and r_create.json()["code"] == 0

        # 6. 参数校验失败（422）
        r_bad = s.post(
            f"{BASE_URL}/api/stocks",
            json={"symbol": "100098", "name": "坏数据", "industry": "消费", "close": -1},
            timeout=10,
        )
        print("6. POST 校验失败:", r_bad.status_code)
        assert r_bad.status_code == 422

        # 7. 重复代码冲突（409）
        r_dup = s.post(
            f"{BASE_URL}/api/stocks",
            json={"symbol": TEST_SYMBOL, "name": "重复代码", "industry": "消费", "close": 15.0},
            timeout=10,
        )
        print("7. POST 重复代码:", r_dup.status_code, r_dup.json())
        assert r_dup.status_code == 409

        # 8. 修改股票（200）
        r_put = s.put(
            f"{BASE_URL}/api/stocks/{TEST_SYMBOL}",
            json={"name": "综合测试股(已更新)", "industry": "消费", "close": 16.8, "change_pct": 3.5},
            timeout=10,
        )
        print("8. PUT 更新:", r_put.status_code, r_put.json())
        assert r_put.status_code == 200 and r_put.json()["data"]["close"] == 16.8

        # 9. 修改不存在股票（404）
        r_put_404 = s.put(
            f"{BASE_URL}/api/stocks/999999",
            json={"name": "不存在", "industry": "消费", "close": 10.0, "change_pct": 0},
            timeout=10,
        )
        print("9. PUT 404:", r_put_404.status_code, r_put_404.json())
        assert r_put_404.status_code == 404

        # 10. 删除股票（200）
        r_del = s.delete(f"{BASE_URL}/api/stocks/{TEST_SYMBOL}", timeout=10)
        print("10. DELETE 删除:", r_del.status_code, r_del.json())
        assert r_del.status_code == 200

        # 11. 再次删除（404）
        r_del_404 = s.delete(f"{BASE_URL}/api/stocks/{TEST_SYMBOL}", timeout=10)
        print("11. DELETE 再次删除:", r_del_404.status_code, r_del_404.json())
        assert r_del_404.status_code == 404

        # 12. 查询不存在股票（404）
        r_404 = s.get(f"{BASE_URL}/api/stocks/999999", timeout=10)
        print("12. GET 404:", r_404.status_code, r_404.json())
        assert r_404.status_code == 404

        print("\n全部 12 项接口验证通过！")


if __name__ == "__main__":
    main()
