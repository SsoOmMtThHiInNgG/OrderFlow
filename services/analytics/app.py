import os, time, threading, json
from datetime import datetime
from fastapi import Depends, FastAPI, HTTPException
from auth import admin_only
from kafka import KafkaConsumer
import requests

app = FastAPI(title="Analytics service", version="2.0")
CH = os.getenv("CLICKHOUSE_URL", "http://localhost:8123")
BOOT = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
# Без пароля ClickHouse в Docker может отклонять подключения из других контейнеров.
CH_AUTH = {"X-ClickHouse-User": os.getenv("CLICKHOUSE_USER", "analytics"), "X-ClickHouse-Key": os.getenv("CLICKHOUSE_PASSWORD", "analytics123")}


def ch_query(sql):
    response = requests.post(CH, params={"query": sql}, headers=CH_AUTH, timeout=10)
    if not response.ok:
        raise RuntimeError(f"ClickHouse {response.status_code}: {response.text[:300]}")
    return response


def init_schema():
    ch_query("CREATE DATABASE IF NOT EXISTS platform_analytics")
    ch_query("""CREATE TABLE IF NOT EXISTS platform_analytics.order_events (
        event_id String, event_type String, order_id String, customer_id String,
        customer_name String, total Float64, status String, executor String,
        items_json String, shipment_status String, location String, event_time DateTime
    ) ENGINE=MergeTree ORDER BY (event_time, order_id)""")
    # Upgrade an existing named volume created by the earlier project version.
    for column, kind in [("customer_id", "String DEFAULT ''"), ("executor", "String DEFAULT ''"), ("items_json", "String DEFAULT '[]'"), ("shipment_status", "String DEFAULT ''"), ("location", "String DEFAULT ''")]:
        ch_query(f"ALTER TABLE platform_analytics.order_events ADD COLUMN IF NOT EXISTS {column} {kind}")


def insert(event):
    stamp = event.get("event_time", datetime.utcnow().isoformat())[:19].replace("T", " ")
    row = {"event_id": event.get("event_id", ""), "event_type": event.get("event_type", ""), "order_id": event.get("order_id", ""), "customer_id": event.get("customer_id", ""), "customer_name": event.get("customer_name", ""), "total": float(event.get("total", 0)), "status": event.get("status", ""), "executor": event.get("executor", ""), "items_json": json.dumps(event.get("items", []), ensure_ascii=False), "shipment_status": event.get("shipment_status", ""), "location": event.get("location", ""), "event_time": stamp}
    ch_query("INSERT INTO platform_analytics.order_events FORMAT JSONEachRow\n" + json.dumps(row, ensure_ascii=False))


def consume():
    consumer = None
    while True:
        try:
            if consumer is None:
                consumer = KafkaConsumer("order-events", bootstrap_servers=BOOT, auto_offset_reset="earliest", enable_auto_commit=False, group_id="analytics-consumer-v2", value_deserializer=lambda x: json.loads(x.decode()))
            for message in consumer:
                insert(message.value)
                consumer.commit()
        except Exception as exc:
            print("Kafka consumer waiting:", exc, flush=True)
            if consumer is not None:
                consumer.close(autocommit=False)
            consumer = None; time.sleep(5)


@app.on_event("startup")
def start():
    def initialize_and_consume():
        while True:
            try:
                init_schema(); consume(); break
            except Exception as exc:
                print("Analytics initialization waiting:", exc); time.sleep(5)
    threading.Thread(target=initialize_and_consume, daemon=True).start()


@app.get("/health")
def health():
    try:
        requests.get(CH + "/ping", timeout=2).raise_for_status()
        return {"status": "ok", "service": "analytics"}
    except Exception: return {"status": "degraded", "service": "analytics"}

def unavailable(exc):
    print("Analytics query failed:", exc, flush=True)
    return HTTPException(503, f"Аналитика недоступна: {exc}")


@app.get("/summary", dependencies=[Depends(admin_only)])
def summary():
    try:
        sql = "SELECT count() AS orders, round(sumIf(t, s!='Отменён'),2) AS revenue, countIf(s='Доставлен') AS delivered FROM (SELECT order_id, argMax(total,event_time) AS t, argMax(status,event_time) AS s FROM platform_analytics.order_events GROUP BY order_id) FORMAT JSON"
        data = ch_query(sql).json().get("data", [])
        return data[0] if data else {"orders": 0, "revenue": 0, "delivered": 0}
    except Exception as exc: raise unavailable(exc)

@app.get("/events", dependencies=[Depends(admin_only)])
def events():
    try:
        sql = "SELECT event_type, order_id, customer_name, total, status, shipment_status, location, event_time FROM platform_analytics.order_events ORDER BY event_time DESC LIMIT 100 FORMAT JSON"
        return ch_query(sql).json().get("data", [])
    except Exception as exc: raise unavailable(exc)

@app.get("/metrics", dependencies=[Depends(admin_only)])
def metrics():
    try:
        queries = {
            "orders_by_day": "SELECT toDate(event_time) AS day, count() AS orders FROM platform_analytics.order_events WHERE event_type='order_created' GROUP BY day ORDER BY day FORMAT JSON",
            "average_completion_hours": "SELECT round(avg(dateDiff('second', created_at, delivered_at))/3600,2) AS hours FROM (SELECT order_id, minIf(event_time,event_type='order_created') AS created_at, minIf(event_time,status='Доставлен') AS delivered_at FROM platform_analytics.order_events GROUP BY order_id HAVING created_at > toDateTime(0) AND delivered_at > created_at) FORMAT JSON",
            "popular_products": "SELECT JSONExtractString(item,'name') AS product, sum(JSONExtractInt(item,'quantity')) AS quantity FROM (SELECT order_id, argMax(items_json,event_time) AS j, argMax(status,event_time) AS s FROM platform_analytics.order_events GROUP BY order_id HAVING s!='Отменён') ARRAY JOIN JSONExtractArrayRaw(j) AS item GROUP BY product ORDER BY quantity DESC LIMIT 10 FORMAT JSON",
            "delivery_efficiency": "SELECT countIf(s='Доставлено') AS delivered_shipments, countIf(s NOT IN ('Доставлено','Отменено')) AS active_shipments, countIf(s='Проблема доставки') AS delivery_problems FROM (SELECT order_id, argMax(shipment_status,event_time) AS s FROM platform_analytics.order_events WHERE shipment_status!='' GROUP BY order_id) FORMAT JSON"
        }
        result = {}
        for key, sql in queries.items():
            data = ch_query(sql).json().get("data", [])
            result[key] = data if key in ("orders_by_day", "popular_products") else (data[0] if data else {})
        return result
    except Exception as exc: raise unavailable(exc)
