CREATE DATABASE IF NOT EXISTS platform_analytics;
CREATE TABLE IF NOT EXISTS platform_analytics.order_events
(
 event_id String,
 event_type String,
 order_id String,
 customer_id String DEFAULT '',
 customer_name String,
 total Float64,
 status String,
 executor String DEFAULT '',
 items_json String DEFAULT '[]',
 shipment_status String DEFAULT '',
 location String DEFAULT '',
 event_time DateTime DEFAULT now()
) ENGINE = MergeTree ORDER BY (event_time, order_id);
