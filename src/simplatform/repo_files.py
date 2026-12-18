"""Initial contents of the simulated platform's git repository."""

STG_SCANS_SQL = """-- Staging: deduplicated scan events for the last 72h
CREATE OR REPLACE TABLE staging.stg_scans AS
SELECT
  event_id,
  tracking_id,
  event_type,
  event_ts,
  facility
FROM raw.scan_events
WHERE event_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 72 HOUR)
QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
"""

FCT_SHIPMENTS_SQL = """-- Fact table: one row per shipment
CREATE OR REPLACE TABLE mart.fct_shipments AS
WITH scans AS (
  SELECT
    tracking_id,
    MIN(event_ts) AS first_scan_ts,
    MAX(event_ts) AS last_scan_ts,
    ARRAY_AGG(event_type ORDER BY event_ts DESC LIMIT 1)[OFFSET(0)] AS last_event_type,
    MAX(IF(event_type = 'DELIVERED', event_ts, NULL)) AS delivered_ts
  FROM staging.stg_scans
  GROUP BY tracking_id
)
SELECT
  o.tracking_id,
  o.order_id,
  o.service_level,
  s.first_scan_ts,
  s.last_scan_ts,
  s.last_event_type,
  s.delivered_ts,
  o.promised_delivery_ts,
  s.delivered_ts IS NOT NULL AND s.delivered_ts <= o.promised_delivery_ts AS on_time,
  m.hs_code,
  CURRENT_TIMESTAMP() AS updated_at
FROM raw.orders o
LEFT JOIN scans s USING (tracking_id)
LEFT JOIN raw.customs_manifest m USING (tracking_id)
WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
"""

AGG_KPIS_SQL = """-- Hourly delivery KPIs consumed by the On-Time Delivery dashboard
INSERT INTO mart.delivery_kpis
SELECT
  TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR) AS kpi_hour,
  COUNT(*) AS shipments,
  COUNTIF(delivered_ts IS NOT NULL) AS delivered,
  SAFE_DIVIDE(COUNTIF(on_time), COUNTIF(delivered_ts IS NOT NULL)) AS on_time_rate,
  AVG(TIMESTAMP_DIFF(delivered_ts, first_scan_ts, MINUTE)) / 60 AS avg_transit_hours,
  CURRENT_TIMESTAMP() AS computed_at
FROM mart.fct_shipments;
"""

DQ_CHECKS_SQL = """-- Data quality gates for the shipment marts. Results land in ops.dq_results.
-- unique_event_id      : raw.scan_events must not contain duplicate event_id in the last 24h
-- not_null_hs_code     : <= 2% of international shipments may have a NULL hs_code
-- row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
-- freshness_scans      : newest raw.scan_events.ingest_ts younger than 30 minutes
"""

SHIPMENT_MARTS_DAG = '''"""Hourly shipment marts DAG (Cloud Composer / Airflow 2)."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.google.cloud.operators.bigquery import BigQueryInsertJobOperator

default_args = {"retries": 2, "retry_delay": timedelta(minutes=2), "owner": "data-eng"}

with DAG(
    dag_id="shipment_marts",
    schedule="15 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    default_args=default_args,
    sla_miss_callback=None,
) as dag:
    def bq(task_id, sql_file):
        return BigQueryInsertJobOperator(
            task_id=task_id,
            gcp_conn_id="google_cloud_default",  # runs as sa-composer
            configuration={"query": {"query": "{% include '" + sql_file + "' %}", "useLegacySql": False}},
            location="us-central1",
        )

    stg_scans = bq("stg_scans", "sql/stg_scans.sql")
    fct = bq("fct_shipments", "sql/fct_shipments.sql")
    kpis = bq("agg_delivery_kpis", "sql/agg_delivery_kpis.sql")
    dq = bq("dq_checks", "sql/dq_checks.sql")
    publish = bq("publish_kpis", "sql/publish_kpis.sql")

    stg_scans >> fct >> kpis >> dq >> publish
'''

MANIFEST_DAG = '''"""Daily partner customs-manifest load (Cloud Composer / Airflow 2)."""
from datetime import datetime

from airflow import DAG
from airflow.providers.google.cloud.sensors.gcs import GCSObjectExistenceSensor
from airflow.providers.google.cloud.transfers.gcs_to_bigquery import GCSToBigQueryOperator

with DAG(
    dag_id="partner_manifest_load",
    schedule="0 2 * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
) as dag:
    wait = GCSObjectExistenceSensor(
        task_id="wait_for_manifest",
        bucket="nw-partner-drops",
        object="customs/manifest_{{ ds_nodash }}.csv",
        timeout=3 * 3600,
    )
    load = GCSToBigQueryOperator(
        task_id="load_manifest",
        bucket="nw-partner-drops",
        source_objects=["customs/manifest_{{ ds_nodash }}.csv"],
        destination_project_dataset_table="raw.customs_manifest",
        schema_object="contracts/customs_manifest.schema.json",
        skip_leading_rows=1,
        write_disposition="WRITE_APPEND",
        autodetect=False,
    )
    wait >> load
'''

CUSTOMS_CONTRACT = """# Data contract: partner customs manifest (owner: partner-integrations)
dataset: raw
table: customs_manifest
producer: GlobalCustoms Partner SFTP -> gs://nw-partner-drops/customs/
version: 2.0
columns:
  - {name: manifest_date, type: DATE, required: true}
  - {name: tracking_id, type: STRING, required: true}
  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
  - {name: declared_value_usd, type: FLOAT64, required: true}
  - {name: origin_country, type: STRING, required: true}
  - {name: dest_country, type: STRING, required: true}
change_policy: "Producer must give 14 days notice for breaking changes (rename/remove/type change)."
"""

SCAN_CONTRACT = """# Data contract: carrier scan events (owner: ingestion)
dataset: raw
table: scan_events
producer: TrackHub carrier tracking API v3 via scan-ingestor
columns:
  - {name: event_id, type: STRING, required: true, unique: true}
  - {name: tracking_id, type: STRING, required: true}
  - {name: event_type, type: STRING, enum: [PICKED_UP, IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERED, EXCEPTION]}
  - {name: event_ts, type: TIMESTAMP, required: true, description: "UTC"}
  - {name: facility, type: STRING}
  - {name: ingest_ts, type: TIMESTAMP, required: true}
  - {name: payload_version, type: STRING}
"""

INGESTOR_MAIN = '''"""scan-ingestor: polls the TrackHub carrier API and publishes scan events to Pub/Sub."""
import concurrent.futures
import os
import time

import requests
import yaml
from google.cloud import pubsub_v1, secretmanager

from parser import parse_event

CFG = yaml.safe_load(open(os.environ.get("INGESTOR_CONFIG", "config/ingestor.yaml")))


def api_key() -> str:
    sm = secretmanager.SecretManagerServiceClient()
    name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
    return sm.access_secret_version(name=name).payload.data.decode()


def poll_page(session, cursor):
    r = session.get(CFG["api"]["base_url"] + "/v3/events", params={"cursor": cursor, "limit": CFG["api"]["page_size"]},
                    timeout=CFG["api"]["timeout_s"])
    r.raise_for_status()
    return r.json()


def run_once(publisher, topic):
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {api_key()}"
    with concurrent.futures.ThreadPoolExecutor(max_workers=CFG["api"]["poll_concurrency"]) as pool:
        pages = list(pool.map(lambda c: poll_page(session, c), range(CFG["api"]["poll_concurrency"])))
    for page in pages:
        for raw in page["events"]:
            publisher.publish(topic, parse_event(raw))


if __name__ == "__main__":
    pub = pubsub_v1.PublisherClient()
    topic = pub.topic_path("nw-data-prod", CFG["pubsub"]["topic"])
    while True:
        run_once(pub, topic)
        time.sleep(CFG["poll_interval_s"])
'''

INGESTOR_PARSER = '''"""Parse TrackHub v3 event payloads into the scan_events contract."""
import json
from datetime import datetime, timezone


def parse_ts(value: str) -> str:
    # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()


def parse_event(raw: dict) -> bytes:
    event = {
        "event_id": raw["id"],
        "tracking_id": raw["tracking_number"],
        "event_type": raw["status"].upper(),
        "event_ts": parse_ts(raw["occurred_at"]),
        "facility": raw.get("facility", {}).get("code"),
        "payload_version": raw.get("schema", "3.0"),
    }
    return json.dumps(event).encode()
'''

INGESTOR_CFG = """# scan-ingestor runtime configuration (deployed to Cloud Run service scan-ingestor)
api:
  base_url: https://api.trackhub.example.com
  secret_name: trackhub-api-key
  secret_version: "6"
  page_size: 500
  timeout_s: 20
  poll_concurrency: 4
poll_interval_s: 300
pubsub:
  topic: scan-events
"""

DATAFLOW_CFG = """# Dataflow streaming job: scan-stream (Pub/Sub -> BigQuery)
job_name: scan-stream
template: gs://nw-dataflow-templates/pubsub_to_bq_v4
input_subscription: projects/nw-data-prod/subscriptions/scan-events-dataflow
output_table: nw-data-prod:raw.scan_events
dead_letter_table: nw-data-prod:raw.scan_events_dlq
autoscaling:
  algorithm: THROUGHPUT_BASED
  min_num_workers: 2
  max_num_workers: 10
machine_type: n2-standard-4
"""

TF_IAM = """# IAM bindings for data platform service accounts (managed by platform-infra)
resource "google_bigquery_dataset_iam_member" "composer_mart_editor" {
  dataset_id = "mart"
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com"
}

resource "google_bigquery_dataset_iam_member" "composer_staging_editor" {
  dataset_id = "staging"
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com"
}

resource "google_bigquery_dataset_iam_member" "composer_raw_viewer" {
  dataset_id = "raw"
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com"
}

resource "google_project_iam_member" "composer_job_user" {
  project = "nw-data-prod"
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com"
}

resource "google_secret_manager_secret_iam_member" "ingestor_trackhub" {
  secret_id = "trackhub-api-key"
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:sa-ingestor@nw-data-prod.iam.gserviceaccount.com"
}

resource "google_bigquery_dataset_iam_member" "analysts_mart_viewer" {
  dataset_id = "mart"
  role       = "roles/bigquery.dataViewer"
  member     = "group:analytics@northwind.example.com"
}
"""

TF_BIGQUERY = """# BigQuery datasets and reservations
resource "google_bigquery_reservation" "prod_batch" {
  name              = "prod-batch"
  location          = "us-central1"
  slot_capacity     = 500
  ignore_idle_slots = false
}

resource "google_bigquery_dataset" "raw"     { dataset_id = "raw"     location = "us-central1" }
resource "google_bigquery_dataset" "staging" { dataset_id = "staging" location = "us-central1" }
resource "google_bigquery_dataset" "mart"    { dataset_id = "mart"    location = "us-central1" }
"""

TF_STORAGE = """# GCS buckets
resource "google_storage_bucket" "partner_drops" {
  name     = "nw-partner-drops"
  location = "US-CENTRAL1"
  lifecycle_rule {
    condition { age = 30 }
    action    { type = "Delete" }
  }
}

resource "google_storage_bucket" "logs_archive" {
  name     = "nw-logs-archive"
  location = "US"
  lifecycle_rule {
    condition { age = 365 }
    action    { type = "Delete" }
  }
}
"""

TF_PUBSUB = """# Pub/Sub
resource "google_pubsub_topic" "scan_events" { name = "scan-events" }

resource "google_pubsub_subscription" "scan_events_dataflow" {
  name                 = "scan-events-dataflow"
  topic                = google_pubsub_topic.scan_events.name
  ack_deadline_seconds = 60
  message_retention_duration = "604800s"
}
"""

README = """# northwind data-platform

Monorepo for the Northwind Logistics shipment data platform (project `nw-data-prod`).

- `ingestion/scan_ingestor` – Cloud Run service polling the TrackHub carrier API
- `dataflow/` – streaming Pub/Sub -> BigQuery job config
- `dags/` – Cloud Composer DAGs
- `sql/` – BigQuery transformations
- `contracts/` – data contracts for inbound sources
- `terraform/` – infrastructure (applied by platform-infra CI)
- `config/` – runtime configuration
"""

PUBLISH_KPIS_SQL = """-- Publish latest KPI snapshot for the eta-api and Looker
CREATE OR REPLACE VIEW mart.delivery_kpis_latest AS
SELECT * FROM mart.delivery_kpis QUALIFY ROW_NUMBER() OVER (ORDER BY kpi_hour DESC) = 1;
"""

INITIAL_FILES = {
    "README.md": README,
    "sql/stg_scans.sql": STG_SCANS_SQL,
    "sql/fct_shipments.sql": FCT_SHIPMENTS_SQL,
    "sql/agg_delivery_kpis.sql": AGG_KPIS_SQL,
    "sql/dq_checks.sql": DQ_CHECKS_SQL,
    "sql/publish_kpis.sql": PUBLISH_KPIS_SQL,
    "dags/shipment_marts.py": SHIPMENT_MARTS_DAG,
    "dags/partner_manifest_load.py": MANIFEST_DAG,
    "contracts/customs_manifest.yaml": CUSTOMS_CONTRACT,
    "contracts/scan_events.yaml": SCAN_CONTRACT,
    "ingestion/scan_ingestor/main.py": INGESTOR_MAIN,
    "ingestion/scan_ingestor/parser.py": INGESTOR_PARSER,
    "config/ingestor.yaml": INGESTOR_CFG,
    "dataflow/scan_stream.yaml": DATAFLOW_CFG,
    "terraform/iam.tf": TF_IAM,
    "terraform/bigquery.tf": TF_BIGQUERY,
    "terraform/storage.tf": TF_STORAGE,
    "terraform/pubsub.tf": TF_PUBSUB,
}
