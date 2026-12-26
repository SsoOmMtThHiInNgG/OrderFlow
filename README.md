# OrderFlow — распределённая платформа управления заказами

Учебный проект по теме «Разработка платформы для управления заказами, товарами, клиентами и доставкой».

## Архитектура

- Frontend: HTML/CSS/JavaScript, Nginx (`http://localhost:8080`).
- Catalog service: FastAPI, товары, остатки и справочник складов (`:8001`).
- Orders service: FastAPI, пользователи, заказы, исполнители и отправления (`:8002`).
- Analytics service: Kafka consumer и аналитические запросы ClickHouse (`:8003`).
- OLTP: MongoDB 7.
- Брокер событий: Apache Kafka 4.4, topic `order-events`.
- OLAP: ClickHouse 24.8.
- Развёртывание: Docker Compose.

## Запуск в Windows PowerShell

```powershell
cd D:\order-platform
docker compose up -d --build
docker compose ps
```

Открой http://localhost:8080. API-документация: `http://localhost:8001/docs`, `http://localhost:8002/docs`, `http://localhost:8003/docs`.

Остановка: `docker compose down`. Данные сохраняются в Docker volumes. Не используй `docker compose down -v`, если не хочешь удалить данные БД.

## Профили

- Пользователь: «Товары» (с корзиной и оплатой), «Заказы», «Профиль». Регистрируется сам.
- Администратор (`admin` / `admin123`, меняется через `.env`): «Заказы», «Склады», «Доставка», «Аналитика», «Профиль».

Товары с разных складов оформляются отдельными заказами.

При переходе с прежней версии выполните `docker compose down -v` (старые данные удалятся).

## Структура проекта

```text
frontend/                 веб-интерфейс
services/catalog/         товары, склады и остатки
services/orders/          клиенты, заказы, отправления
services/analytics/       Kafka consumer и OLAP API
infra/clickhouse/         схема аналитической БД
infra/nginx.conf          маршрутизация API
 docs/                    архитектура, модели, API, тестирование
```

Подробные API и приёмочные сценарии находятся в `docs/`.
