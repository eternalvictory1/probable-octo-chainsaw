import requests

base = "http://127.0.0.1:8000"

with requests.Session() as s:
    s.headers.update({"User-Agent": "TrainingApp/1.0"})

    # 查找涨跌幅大于等于2%
    r1 = s.get(f"{base}/api/stocks", params={"min_change_pct": 2}, timeout=10)
    print("GET 列表:", r1.status_code, r1.json())

    # 新增测试股票
    r2 = s.post(
        f"{base}/api/stocks",
        json={"symbol": "100007", "name": "测试股票", "industry": "消费", "close": 10.5},
        timeout=10,
    )
    print("POST 新增:", r2.status_code, r2.json())

    # 增加错误的测试股票
    r3 = s.post(
        f"{base}/api/stocks",
        json={"symbol": "100008", "name": "坏数据", "industry": "消费", "close": -1},
        timeout=10,
    )
    print("校验失败:", r3.status_code)

    # 增加重复股票
    r4 = s.post(
        f"{base}/api/stocks",
        json={"symbol": "100007", "name": "重复代码", "industry": "消费", "close": 12.0},
        timeout=10,
    )
    print("重复代码:", r4.status_code, r4.json())

    # 查询不存在股票
    r5 = s.get(f"{base}/api/stocks/999999", timeout=10)
    print("404:", r5.status_code, r5.json())

    # 修改新增股票代码的股票信息
    r6 = s.put(
        f"{base}/api/stocks/100007",
        json={"name": "测试股票(已更新)", "industry": "消费", "close": 15.8, "change_pct": 3.2},
        timeout=10,
    )
    print("PUT 更新:", r6.status_code, r6.json())

    # 修饰修改失败
    r7 = s.put(
        f"{base}/api/stocks/999999",
        json={"name": "不存在", "industry": "消费", "close": 10.0, "change_pct": 0},
        timeout=10,
    )
    print("PUT 404:", r7.status_code, r7.json())

    # 测试删除
    r8 = s.delete (f"{base}/api/stocks/100007", timeout=10)
    print("DELETE 删除:", r8.status_code, r8.json())

    # 测试重复删除
    r9 = s.delete(f"{base}/api/stocks/100007", timeout=10)
    print("DELETE 再次删除(404):", r9.status_code, r9.json())

    # 统计总数
    r10 = s.get(f"{base}/api/stats", timeout=10)
    print("GET 统计:", r10.status_code, r10.json())