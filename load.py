"""Замер времени ответа GET /api/catalog/products. Запуск: python load.py"""
import json, statistics, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://localhost:8080/api/"
body = json.dumps({"login": "admin", "password": "admin123"}).encode()
token = json.load(urllib.request.urlopen(urllib.request.Request(BASE + "orders/auth/login", body, {"Content-Type": "application/json"})))["token"]


def one(_):
    start = time.perf_counter()
    try:
        urllib.request.urlopen(urllib.request.Request(BASE + "catalog/products", headers={"Authorization": "Bearer " + token}), timeout=10).read()
        return (time.perf_counter() - start) * 1000
    except Exception:
        return None


for users in (1, 10, 50):
    start = time.perf_counter()
    with ThreadPoolExecutor(users) as pool:
        results = list(pool.map(one, range(500)))
    total = time.perf_counter() - start
    ok = sorted(r for r in results if r is not None)
    if ok:
        print(f"потоков {users}: среднее {statistics.mean(ok):.0f} мс, p95 {ok[int(len(ok) * .95)]:.0f} мс, "
              f"{len(ok) / total:.0f} запр/с, ошибок {500 - len(ok)}")
    else:
        print(f"потоков {users}: все запросы с ошибкой")
