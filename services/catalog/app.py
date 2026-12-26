import os
from datetime import datetime, timezone
from fastapi import Depends, FastAPI, HTTPException
from auth import current_user, admin_only
from pydantic import BaseModel, Field
from pymongo import MongoClient
from bson import ObjectId

app = FastAPI(title="Catalog and warehouse service", version="2.0")
client = MongoClient(os.getenv("MONGO_URL", "mongodb://localhost:27017"), serverSelectionTimeoutMS=3000)
db = client[os.getenv("DB_NAME", "order_platform")]
products, warehouses = db.products, db.warehouses


def serialize(doc):
    doc["id"] = str(doc.pop("_id"))
    if "stocks" in doc:
        doc["stock"] = sum(doc["stocks"].values())
    return doc


def default_warehouse() -> str:
    found = warehouses.find_one(sort=[("created_at", 1)])
    if found:
        return str(found["_id"])
    return str(warehouses.insert_one({"name": "Основной склад", "address": "г. Брест, центральный склад", "created_at": datetime.now(timezone.utc).isoformat()}).inserted_id)


def migrate():
    """Старые товары с общим остатком переносятся на основной склад."""
    for old in products.find({"stocks": {"$exists": False}}):
        products.update_one({"_id": old["_id"]}, {"$set": {"stocks": {default_warehouse(): old.get("stock", 0)}}, "$unset": {"stock": ""}})


def check_stocks(stocks: dict):
    known = {str(w["_id"]) for w in warehouses.find()}
    if any(w not in known or q < 0 for w, q in stocks.items()):
        raise HTTPException(400, "Неверный склад или отрицательный остаток")


class Product(BaseModel):
    name: str = Field(min_length=2)
    sku: str
    category: str = "Общее"
    price: float = Field(gt=0)
    stocks: dict[str, int] = {}
    description: str = ""


class Warehouse(BaseModel):
    name: str = Field(min_length=2)
    address: str = Field(min_length=4)


class StockAdjustment(BaseModel):
    product_id: str
    warehouse_id: str
    quantity_delta: int


@app.get("/health")
def health():
    client.admin.command("ping")
    return {"status": "ok", "service": "catalog"}


@app.get("/products", dependencies=[Depends(current_user)])
def list_products():
    if products.count_documents({}) == 0:
        products.insert_many([
            {"name": "Ноутбук Lenovo IdeaPad", "sku": "NB-001", "category": "Электроника", "price": 2199.0, "stock": 12, "description": "Офисный ноутбук"},
            {"name": "Беспроводная мышь Logitech", "sku": "MS-002", "category": "Периферия", "price": 79.9, "stock": 35, "description": "Оптическая мышь"},
            {"name": "Монитор 27 дюймов", "sku": "MN-003", "category": "Электроника", "price": 649.0, "stock": 8, "description": "IPS монитор"},
            {"name": "Клавиатура механическая", "sku": "KB-004", "category": "Периферия", "price": 189.0, "stock": 20, "description": "Механическая клавиатура"},
        ])
    migrate()
    return [serialize(x) for x in products.find().sort("name", 1)]


@app.post("/products", dependencies=[Depends(admin_only)])
def create_product(p: Product):
    if products.find_one({"sku": p.sku}):
        raise HTTPException(409, "SKU уже существует")
    check_stocks(p.stocks)
    doc = p.model_dump()
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    return serialize({**doc, "_id": products.insert_one(doc).inserted_id})


@app.put("/products/{product_id}", dependencies=[Depends(admin_only)])
def update_product(product_id: str, p: Product):
    if not ObjectId.is_valid(product_id):
        raise HTTPException(400, "Некорректный ID")
    check_stocks(p.stocks)
    if products.find_one({"sku": p.sku, "_id": {"$ne": ObjectId(product_id)}}):
        raise HTTPException(409, "SKU уже существует")
    result = products.find_one_and_update({"_id": ObjectId(product_id)}, {"$set": p.model_dump()}, return_document=True)
    if not result:
        raise HTTPException(404, "Товар не найден")
    return serialize(result)


@app.delete("/products/{product_id}", dependencies=[Depends(admin_only)])
def delete_product(product_id: str):
    if not ObjectId.is_valid(product_id):
        raise HTTPException(400, "Некорректный ID")
    if db.orders.count_documents({"items.product_id": product_id}):
        raise HTTPException(409, "Нельзя удалить товар, который уже входит в заказы")
    result = products.delete_one({"_id": ObjectId(product_id)})
    if not result.deleted_count:
        raise HTTPException(404, "Товар не найден")
    return {"deleted": True}


@app.post("/stock/adjust", dependencies=[Depends(admin_only)])
def adjust_stock(items: list[StockAdjustment]):
    """Знаковое изменение остатков по складам: минус - резерв, плюс - возврат. Всё или ничего."""
    changed = []
    try:
        for item in items:
            if not ObjectId.is_valid(item.product_id) or not ObjectId.is_valid(item.warehouse_id):
                raise ValueError("Некорректная корректировка остатка")
            field = f"stocks.{item.warehouse_id}"
            query = {"_id": ObjectId(item.product_id)}
            if item.quantity_delta < 0:
                query[field] = {"$gte": -item.quantity_delta}
            if products.update_one(query, {"$inc": {field: item.quantity_delta}}).matched_count != 1:
                raise ValueError("Недостаточно остатка на складе")
            changed.append((item.product_id, field, item.quantity_delta))
        return {"adjusted": True}
    except Exception as exc:
        for pid, field, delta in changed:
            products.update_one({"_id": ObjectId(pid)}, {"$inc": {field: -delta}})
        raise HTTPException(409, str(exc))


@app.get("/warehouses", dependencies=[Depends(current_user)])
def list_warehouses():
    default_warehouse()
    return [serialize(x) for x in warehouses.find().sort("name", 1)]


@app.post("/warehouses", dependencies=[Depends(admin_only)])
def create_warehouse(data: Warehouse):
    if warehouses.find_one({"name": data.name}):
        raise HTTPException(409, "Склад с таким названием уже существует")
    doc = {**data.model_dump(), "created_at": datetime.now(timezone.utc).isoformat()}
    return serialize({**doc, "_id": warehouses.insert_one(doc).inserted_id})


@app.delete("/warehouses/{warehouse_id}", dependencies=[Depends(admin_only)])
def delete_warehouse(warehouse_id: str):
    if not ObjectId.is_valid(warehouse_id):
        raise HTTPException(400, "Некорректный ID")
    migrate()
    if products.count_documents({f"stocks.{warehouse_id}": {"$gt": 0}}):
        raise HTTPException(409, "На складе есть товар: сначала обнулите или перенесите остатки")
    if db.orders.count_documents({"warehouse_id": warehouse_id, "status": {"$nin": ["Доставлен", "Отменён"]}}):
        raise HTTPException(409, "Со склада есть незавершённые заказы")
    if not warehouses.delete_one({"_id": ObjectId(warehouse_id)}).deleted_count:
        raise HTTPException(404, "Склад не найден")
    products.update_many({}, {"$unset": {f"stocks.{warehouse_id}": ""}})
    return {"deleted": True}
