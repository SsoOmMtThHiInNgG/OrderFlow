# Модели данных OrderFlow

## MongoDB `order_platform` (OLTP)

- `products`: `name`, `sku`, `category`, `price`, `description`, `stocks` (`{warehouse_id: количество}`).
- `users`: `login` (уникальный), `password`, `salt`, `role`, `name`, `phone`, `address`, `card` (`last4`, `expiry`). Клиент — это пользователь с ролью `user`.
- `warehouses`: `name`, `address`, `created_at`.
- `orders`: `checkout_id`, `customer_id`, снимок ФИО/телефона/адреса, `warehouse_id`, `warehouse_name`, `executor`, `items`, `total`, `payment`, `status`, `history`.
- `outbox`: события, ожидающие отправки в Kafka.
- `shipments`: `order_id`, `executor`, `destination`, `status`, `current_location`, `history`.

## ClickHouse `platform_analytics.order_events` (OLAP)

Журнал событий Kafka: `event_id`, `event_type`, `order_id`, `customer_id`, `customer_name`, `total`, `status`, `executor`, `items_json`, `shipment_status`, `location`, `event_time`. Таблица MergeTree упорядочена по времени и заказу. Аналитический сервис создаёт/обновляет схему при старте, поэтому существующий Docker volume тоже обновляется.

## Связи

```mermaid
erDiagram
 USERS ||--o{ ORDERS : places
 ORDERS ||--o{ SHIPMENTS : fulfilled_by
 ORDERS ||--|{ ORDER_ITEMS : contains
 PRODUCTS ||--o{ ORDER_ITEMS : referenced_by
 WAREHOUSES ||--o{ STOCK : stores
 USERS { string id PK string name string phone string email string address }
 ORDERS { string id PK string customer_id FK string status float total }
 SHIPMENTS { string id PK string order_id FK string executor string status string current_location }
 PRODUCTS { string id PK string sku string name float price int stock }
 WAREHOUSES { string id PK string name string address }
 ORDER_ITEMS { string product_id FK string name float price int quantity }
```
