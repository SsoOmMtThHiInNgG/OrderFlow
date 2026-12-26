# Архитектура распределённой системы

## Логическая схема

```mermaid
flowchart TB
  U[Пользователь] --> FE[Frontend / Nginx]
  FE -->|HTTP REST| CAT[Catalog service]
  FE -->|HTTP REST| ORD[Order service]
  FE -->|HTTP REST| ANA[Analytics service]
  CAT -->|CRUD / резервирование| MDB[(MongoDB OLTP)]
  ORD -->|заказы / история| MDB
  ORD -->|order_created / status_changed| K[(Apache Kafka<br/>order-events)]
  K --> CON[Analytics consumer]
  CON -->|INSERT событий| CH[(ClickHouse OLAP)]
  ANA -->|SELECT агрегатов| CH
```

## Назначение компонентов

| Компонент | Ответственность | Интерфейс |
|---|---|---|
| Frontend | Работа пользователя с заказами, каталогом и аналитикой | HTTP через Nginx |
| Catalog service | Товары, цены, SKU, складские остатки | REST, MongoDB |
| Order service | Заказы, клиенты, исполнители, статусы и история | REST, MongoDB, Kafka producer |
| Kafka | Буферизация и доставка событий между оперативной и аналитической подсистемами | Topic `order-events` |
| Analytics service | Чтение событий, запись и запрос агрегатов | Kafka consumer, ClickHouse, REST |
| MongoDB | Операционные документы | BSON / запросы PyMongo |
| ClickHouse | Аналитические события и агрегаты | SQL over HTTP |

## Сценарий оформления заказа

```mermaid
sequenceDiagram
  actor U as Пользователь
  participant UI as Frontend
  participant O as Order service
  participant C as Catalog service
  participant M as MongoDB
  participant K as Kafka
  participant H as Analytics / ClickHouse
  U->>UI: Корзина и оплата
  UI->>O: POST /checkout (токен)
  O->>C: GET /products, /warehouses
  O->>O: Распределение по складам
  O->>C: POST /stock/adjust (на каждый склад)
  O->>M: Заказы (по одному на склад) и outbox
  O-->>UI: Созданные заказы
  O->>K: order_created (фоновый relay из outbox)
  K-->>H: Событие
```

## Роли и безопасность

Две роли: `user` и `admin`. Сервис заказов выдаёт подписанный HMAC-токен, каждый backend-сервис проверяет его самостоятельно по общему `AUTH_SECRET`. Пароли хранятся как PBKDF2-хеши; от карты сохраняются только последние 4 цифры и срок. Оплата имитируется.

События сначала записываются в коллекцию `outbox`, поэтому недоступность Kafka не блокирует работу с заказами.

## Масштабирование и отказоустойчивость

Каждый backend-сервис собирается в отдельный Docker-образ и может запускаться несколькими экземплярами за балансировщиком. Catalog и Order масштабируются независимо по HTTP-нагрузке. Kafka отделяет скорость записи операционных изменений от скорости аналитической обработки: consumer может временно отставать, не блокируя создание заказов. Для увеличения пропускной способности Kafka topic можно разделить на partitions и запускать consumer group. ClickHouse допускает увеличение ресурсов и переход к кластерной конфигурации. MongoDB может быть развёрнута как replica set.

Текущая учебная конфигурация использует по одному экземпляру инфраструктурных компонентов. Это упрощает запуск на персональном компьютере, но не является production HA-конфигурацией.

## Расширенные доменные функции

Orders service также управляет пользователями и отправлениями. Catalog service содержит справочник складов и остатки по складам. События `order_created`, `order_items_changed`, `order_status_changed`, `executor_assigned`, `shipment_created` и `shipment_status_changed` передаются в Kafka. Analytics service формирует динамику заказов, среднее время выполнения, рейтинг товарных позиций и показатели доставки.
