# API OrderFlow

Все запросы, кроме `/auth/*` и `/health`, требуют `Authorization: Bearer <token>`. Пометка [A] — только администратор.

## Catalog :8001
- `GET /products`, [A] `POST /products`, `PUT/DELETE /products/{id}`
- `GET /warehouses`, [A] `POST /warehouses`, `DELETE /warehouses/{id}`
- [A] `POST /stock/adjust` — изменение остатка на складе

## Orders :8002
- `POST /auth/register`, `POST /auth/login`, `GET/PUT /me`
- `POST /checkout` — корзина `[{product_id, quantity}]`, оплата и создание заказов
- `GET /orders` — пользователь видит свои, администратор все
- [A] `PUT /orders/{id}/items`, `PATCH /orders/{id}/status`, `PATCH /orders/{id}/executor`, `POST /orders/{id}/ship`
- [A] `GET /shipments`, `PATCH /shipments/{id}`

## Analytics :8003
- [A] `GET /summary`, `/events`, `/metrics`
