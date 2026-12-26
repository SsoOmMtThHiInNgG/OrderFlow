import hashlib, hmac, json, os, re, threading, time, uuid
from datetime import datetime, timezone
import requests
from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException
from kafka import KafkaProducer
from pydantic import BaseModel, Field
from pymongo import MongoClient
from allocation import allocate
from auth import admin_only, current_user, make_token

app = FastAPI(title="Orders, users and delivery service", version="3.0")
client = MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=3000)
db = client[os.getenv("DB_NAME", "order_platform")]
orders, users, shipments, outbox = db.orders, db.users, db.shipments, db.outbox
CATALOG = os.getenv("CATALOG_URL", "http://catalog:8000")
EDITABLE = ["Новый", "Подтверждён", "Комплектуется"]


def now(): return datetime.now(timezone.utc).isoformat()


def serialize(doc):
    doc["id"] = str(doc.pop("_id"))
    return doc


def find(collection, value: str):
    doc = collection.find_one({"_id": ObjectId(value)}) if ObjectId.is_valid(value) else None
    if not doc:
        raise HTTPException(404, "Запись не найдена")
    return doc


# --- События: сначала в outbox (MongoDB), затем в Kafka. Недоступность Kafka не мешает заказам. ---
def emit(event_type, order, extra=None):
    event = {"event_id": str(uuid.uuid4()), "event_type": event_type, "order_id": str(order["_id"]), "event_time": now(),
             "total": float(order.get("total", 0)), "items": order.get("items", [])}
    for key in ("customer_id", "customer_name", "status", "executor"):
        event[key] = order.get(key, "")
    outbox.insert_one({**event, **(extra or {})})


def relay():
    producer = None
    while True:
        try:
            producer = producer or KafkaProducer(bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP", "localhost:9092"), value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode())
            for event in outbox.find().sort("event_time", 1):
                key = event.pop("_id")
                producer.send("order-events", event).get(timeout=10)
                outbox.delete_one({"_id": key})
        except Exception as exc:
            print("Kafka relay waiting:", exc)
            producer = None
            time.sleep(3)
        time.sleep(1)


# --- Пользователи ---
def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()


def new_user(login, password, role, **profile):
    salt = uuid.uuid4().hex
    return {"login": login, "salt": salt, "password": hash_password(password, salt), "role": role, "name": "", "phone": "", "address": "", "card": None, "created_at": now(), **profile}


@app.on_event("startup")
def start():
    def seed():
        while True:
            try:
                users.create_index("login", unique=True)
                login = os.getenv("ADMIN_LOGIN", "admin")
                if not users.find_one({"login": login}):
                    users.insert_one(new_user(login, os.getenv("ADMIN_PASSWORD", "admin123"), "admin", name="Администратор"))
                return
            except Exception as exc:
                print("MongoDB waiting:", exc)
                time.sleep(3)
    threading.Thread(target=seed, daemon=True).start()
    threading.Thread(target=relay, daemon=True).start()


def public(user):
    return {k: user.get(k) for k in ("login", "role", "name", "phone", "address", "card")}


def session(user):
    return {"token": make_token(str(user["_id"]), user["role"]), "user": public(user)}


class Login(BaseModel):
    login: str = Field(min_length=3)
    password: str = Field(min_length=6)

class Register(Login):
    name: str = Field(min_length=2)
    phone: str = Field(min_length=5)
    address: str = Field(min_length=4)

class Profile(BaseModel):
    name: str = Field(min_length=2)
    phone: str = ""
    address: str = ""
    card_number: str = ""
    card_expiry: str = ""


@app.get("/health")
def health():
    client.admin.command("ping")
    return {"status": "ok", "service": "orders"}

@app.post("/auth/register")
def register(data: Register):
    if users.find_one({"login": data.login}):
        raise HTTPException(409, "Такой логин уже занят")
    doc = new_user(data.login, data.password, "user", name=data.name, phone=data.phone, address=data.address)
    doc["_id"] = users.insert_one(doc).inserted_id
    return session(doc)

@app.post("/auth/login")
def login(data: Login):
    user = users.find_one({"login": data.login})
    if not user or not hmac.compare_digest(user["password"], hash_password(data.password, user["salt"])):
        raise HTTPException(401, "Неверный логин или пароль")
    return session(user)

@app.get("/me")
def me(who=Depends(current_user)):
    return public(find(users, who["uid"]))

@app.put("/me")
def update_me(data: Profile, who=Depends(current_user)):
    changes = {"name": data.name, "phone": data.phone, "address": data.address}
    number = re.sub(r"\s", "", data.card_number)
    if number:
        if not re.fullmatch(r"\d{16}", number) or not re.fullmatch(r"(0[1-9]|1[0-2])/\d\d", data.card_expiry):
            raise HTTPException(400, "Карта: 16 цифр и срок в формате ММ/ГГ")
        # Полный номер не хранится: только последние 4 цифры.
        changes["card"] = {"last4": number[-4:], "expiry": data.card_expiry}
    users.update_one({"_id": ObjectId(who["uid"])}, {"$set": changes})
    return me(who)


# --- Каталог ---
def catalog(method, path, **kwargs):
    try:
        response = requests.request(method, CATALOG + path, headers={"Authorization": "Bearer " + make_token("orders", "admin")}, timeout=5, **kwargs)
    except requests.RequestException:
        raise HTTPException(503, "Сервис каталога недоступен")
    if response.status_code >= 400:
        raise HTTPException(response.status_code, response.json().get("detail", "Ошибка склада"))
    return response.json()


def adjust(warehouse_id, deltas: dict):
    body = [{"product_id": p, "warehouse_id": warehouse_id, "quantity_delta": d} for p, d in deltas.items() if d]
    if body:
        if not warehouse_id:  # заказы, созданные прежней версией
            first = catalog("GET", "/warehouses")[0]["id"]
            body = [{**x, "warehouse_id": first} for x in body]
        catalog("POST", "/stock/adjust", json=body)


def lines_for(quantities: dict, products: dict):
    lines = [{"product_id": p, "name": products[p]["name"], "price": products[p]["price"], "quantity": q} for p, q in quantities.items()]
    return lines, round(sum(x["price"] * x["quantity"] for x in lines), 2)


# --- Заказы ---
class Item(BaseModel):
    product_id: str
    quantity: int = Field(ge=1)


def merged(items, products):
    need = {}
    for item in items:
        if item.product_id not in products:
            raise HTTPException(404, "Товар из корзины больше не продаётся")
        need[item.product_id] = need.get(item.product_id, 0) + item.quantity
    return need


@app.get("/orders")
def list_orders(who=Depends(current_user)):
    query = {} if who["role"] == "admin" else {"customer_id": who["uid"]}
    return [serialize(x) for x in orders.find(query).sort("created_at", -1)]


@app.post("/checkout")
def checkout(items: list[Item], who=Depends(current_user)):
    """Оплата корзины (имитация) и создание заказов: по одному на каждый склад."""
    user = find(users, who["uid"])
    if user["role"] != "user":
        raise HTTPException(403, "Заказ оформляет пользователь")
    if not items:
        raise HTTPException(400, "Корзина пуста")
    if not (user["phone"] and user["address"] and user["card"]):
        raise HTTPException(400, "Заполните в профиле телефон, адрес и карту")
    month, year = user["card"]["expiry"].split("/")
    today = datetime.now(timezone.utc)
    if (2000 + int(year), int(month)) < (today.year, today.month):
        raise HTTPException(400, "Срок действия карты истёк")
    products = {p["id"]: p for p in catalog("GET", "/products")}
    names = {w["id"]: w["name"] for w in catalog("GET", "/warehouses")}
    try:
        plan = allocate(merged(items, products), {p: v["stocks"] for p, v in products.items()})
    except ValueError as exc:
        raise HTTPException(409, f"Недостаточно товара: {products[str(exc)]['name']}")
    checkout_id, reserved, docs = uuid.uuid4().hex, [], []
    try:
        for warehouse_id, quantities in plan.items():
            adjust(warehouse_id, {p: -q for p, q in quantities.items()})
            reserved.append((warehouse_id, quantities))
            lines, total = lines_for(quantities, products)
            stamp = now()
            docs.append({"checkout_id": checkout_id, "customer_id": who["uid"], "customer_name": user["name"], "customer_phone": user["phone"], "address": user["address"],
                         "warehouse_id": warehouse_id, "warehouse_name": names.get(warehouse_id, ""), "executor": "Не назначен", "items": lines, "total": total,
                         "payment": {"card_last4": user["card"]["last4"], "status": "Оплачен"}, "status": "Новый", "created_at": stamp, "updated_at": stamp, "history": [{"status": "Новый", "at": stamp}]})
        orders.insert_many(docs)
    except Exception:
        orders.delete_many({"checkout_id": checkout_id})
        for warehouse_id, quantities in reserved:
            adjust(warehouse_id, quantities)
        raise
    for doc in docs:
        emit("order_created", doc)
    return [serialize(d) for d in docs]


def save(order, changes, note, extra_history=()):
    stamp = now()
    entries = [{"status": s, "at": stamp} for s in extra_history]
    entries.append({"status": changes.get("status", order["status"]), "at": stamp, "note": note})
    return orders.find_one_and_update({"_id": order["_id"]}, {"$set": {**changes, "updated_at": stamp}, "$push": {"history": {"$each": entries}}}, return_document=True)


@app.put("/orders/{order_id}/items", dependencies=[Depends(admin_only)])
def update_items(order_id: str, items: list[Item]):
    order = find(orders, order_id)
    if order["status"] not in EDITABLE:
        raise HTTPException(409, "Состав этого заказа уже нельзя менять")
    if not items:
        raise HTTPException(400, "Чтобы убрать все товары, отмените заказ")
    products = {p["id"]: p for p in catalog("GET", "/products")}
    new = merged(items, products)
    old = {x["product_id"]: x["quantity"] for x in order["items"]}
    adjust(order.get("warehouse_id"), {p: old.get(p, 0) - new.get(p, 0) for p in old.keys() | new.keys()})
    lines, total = lines_for(new, products)
    doc = save(order, {"items": lines, "total": total}, "Изменён состав")
    emit("order_items_changed", doc)
    return serialize(doc)


@app.patch("/orders/{order_id}/status", dependencies=[Depends(admin_only)])
def change_status(order_id: str, status: str):
    order = find(orders, order_id)
    transitions = {"Новый": ["Подтверждён", "Отменён"], "Подтверждён": ["Комплектуется", "Отменён"], "Комплектуется": ["Отменён"], "Передан в доставку": ["Отменён"]}
    if status not in transitions.get(order["status"], []):
        raise HTTPException(409, f"Переход {order['status']} → {status} запрещён")
    changes, extra = {"status": status}, {}
    if status == "Отменён":
        adjust(order.get("warehouse_id"), {i["product_id"]: i["quantity"] for i in order["items"]})
        changes["payment.status"] = "Возврат"
        if shipments.update_one({"order_id": order_id}, {"$set": {"status": "Отменено", "updated_at": now()}}).matched_count:
            extra = {"shipment_status": "Отменено"}
    doc = save(order, changes, "Статус изменён")
    emit("order_status_changed", doc, extra)
    return serialize(doc)


@app.patch("/orders/{order_id}/executor", dependencies=[Depends(admin_only)])
def assign_executor(order_id: str, executor: str):
    doc = save(find(orders, order_id), {"executor": executor.strip() or "Не назначен"}, "Назначен исполнитель")
    shipments.update_one({"order_id": order_id}, {"$set": {"executor": doc["executor"]}})
    emit("executor_assigned", doc)
    return serialize(doc)


@app.post("/orders/{order_id}/ship", dependencies=[Depends(admin_only)])
def ship(order_id: str):
    order = find(orders, order_id)
    if order["status"] not in EDITABLE:
        raise HTTPException(409, "Заказ уже отправлен или закрыт")
    if order["executor"] == "Не назначен":
        raise HTTPException(400, "Сначала назначьте исполнителя")
    stamp, place = now(), order.get("warehouse_name") or "Склад отправления"
    shipment = {"order_id": order_id, "executor": order["executor"], "destination": order["address"], "status": "Создано", "current_location": place,
                "created_at": stamp, "updated_at": stamp, "history": [{"status": "Создано", "location": place, "at": stamp, "note": ""}]}
    shipments.insert_one(shipment)
    skipped = EDITABLE[EDITABLE.index(order["status"]) + 1:]
    doc = save(order, {"status": "Передан в доставку"}, "Отправлен", skipped)
    emit("shipment_created", doc, {"shipment_id": str(shipment["_id"]), "shipment_status": "Создано", "location": place})
    return serialize(doc)


@app.get("/shipments", dependencies=[Depends(admin_only)])
def list_shipments():
    return [serialize(x) for x in shipments.find().sort("created_at", -1)]


class ShipmentUpdate(BaseModel):
    status: str
    location: str = ""
    note: str = ""


@app.patch("/shipments/{shipment_id}", dependencies=[Depends(admin_only)])
def update_shipment(shipment_id: str, data: ShipmentUpdate):
    shipment = find(shipments, shipment_id)
    if data.status not in ["Принято на складе", "В пути", "В сортировочном центре", "Передано курьеру", "Доставлено", "Проблема доставки"]:
        raise HTTPException(400, "Недопустимый статус доставки")
    if shipment["status"] in ("Доставлено", "Отменено"):
        raise HTTPException(409, "Доставка уже завершена")
    stamp = now()
    shipments.update_one({"_id": shipment["_id"]}, {"$set": {"status": data.status, "current_location": data.location, "updated_at": stamp},
                         "$push": {"history": {**data.model_dump(), "at": stamp}}})
    order = find(orders, shipment["order_id"])
    if data.status == "Доставлено":
        order = save(order, {"status": "Доставлен"}, "Доставлен получателю")
        emit("order_status_changed", order)
    emit("shipment_status_changed", order, {"shipment_id": shipment_id, "shipment_status": data.status, "location": data.location})
    return {"updated": True}
