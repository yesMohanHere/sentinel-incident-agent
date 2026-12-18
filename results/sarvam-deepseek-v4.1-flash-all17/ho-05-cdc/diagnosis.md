# Incident diagnosis: orders CDC freshness

*Alert ALR-12150545-173 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The planned Cloud SQL minor-version maintenance restart of orders-db at 05:04Z briefly refused connections ('the database system is starting up'); Datastream orders-cdc exhausted its 5 reconnect attempts during that window, paused backfill and now requires a manual resume, so no CDC events have been delivered since 05:09:02Z. [E6] [E4] [E10]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db (POSTGRES_15_8 -> POSTGRES_15_10) at 2026-12-15T05:04:00Z, ticket CHG-5540

## Detection
The alert is genuine and the impact is ongoing: Datastream orders-cdc freshness rose monotonically to 5802s at 06:45 and the stream reports 'Backfill paused after 5 failed reconnect attempts; manual resume required', so it will not self-recover. raw.orders has received no CDC rows since 05:09:02Z while the hourly marts keep rebuilding from stale data. [E3] [E4] [E16]

## Impact
No order changes have been replicated from orders-db since 05:09:02Z (about 1h40m at 06:50Z). raw.orders is frozen, and the hourly shipment_marts DAG continues to succeed, rebuilding mart.fct_shipments and mart.delivery_kpis from stale raw data; dq_checks pass and the table freshness metric resets to 0 each run, so the staleness is silent to downstream consumers. If unaddressed, shipment and delivery KPIs stay stale indefinitely because the stream requires manual resume.

Affected components: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 CDC stream (datastream/orders-cdc) is broken and paused, so tier-1 raw.orders and the tier-1 marts mart.fct_shipments / mart.delivery_kpis are stale beyond SLA with ongoing impact; no evidence of wrong values or broad external customer-facing corruption, and recovery requires a manual resume.

## Causal chain
1. Planned Cloud SQL maintenance restarts orders-db for a minor version upgrade at 05:04Z (expected downtime <2 min). (2026-12-15T05:04:00Z) [E6] [E10]
2. During the restart the source refuses Datastream connections with 'FATAL: the database system is starting up'. (2026-12-15T05:09:00Z) [E4] [E16]
3. orders-cdc fails 5 reconnect attempts, pauses backfill and enters 'RUNNING with errors' requiring manual resume; no events are read from source. (2026-12-15T05:15:00Z) [E4] [E8]
4. Stream freshness climbs monotonically from the 30s baseline to 5802s and crosses the 1800s threshold for 10 minutes, firing the alert. (2026-12-15T05:46:00Z) [E1] [E3]
5. Downstream shipment_marts keeps succeeding on stale raw.orders, so mart.fct_shipments and mart.delivery_kpis are silently stale with no DQ failure. (2026-12-15T06:23:59Z) [E11] [E19] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db (POSTGRES_15_8 -> POSTGRES_15_10), expected downtime <2 min. | E6 |
| 2026-12-15T05:09:02Z | Last CDC event lands in raw.orders; no rows arrive after this. | E16 |
| 2026-12-15T05:15:00Z | First orders-cdc ERROR: connection to source refused, database system starting up; backfill paused after 5 failed reconnect attempts, manual resume required. | E8 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-173 fires: freshness 2202.4s > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:23:59Z | shipment_marts run completes successfully on stale raw.orders; mart.fct_shipments freshness metric shows no anomaly. | E19 |
| 2026-12-15T06:45:00Z | orders-cdc freshness reaches 5802.37s and is still rising; stream still paused. | E3 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream CDC connection; the stream exhausted reconnect attempts, paused backfill and requires manual resume, leaving raw.orders and downstream marts stale.. The maintenance event at 05:04Z is followed by source-refused errors at 05:15Z, a paused backfill requiring manual resume, no raw.orders rows after 05:09:02Z, and a monotonically rising freshness metric; the runbook explicitly notes the stream may need resume after a DB restart. [E6] [E4] [E10]
- **REFUTED**: A Datastream/CDC machinery defect or a credential/permission change (secret rotation 12-14 09:02, mart IAM grant 12-14 19:50) is blocking replication.. The errors are explicitly source-connection failures during the DB restart, with no auth or permission errors; the secret rotation is for looker-db-password and the IAM change is a dataViewer grant on the mart dataset, neither touching orders-cdc or orders-db. [E4] [E6] [E6]
- **REFUTED**: False alarm: announced maintenance behaviour that self-recovers with no lasting impact.. Freshness never returned to the 30s baseline and rose monotonically to 5802s at 06:45Z; raw.orders has no rows after 05:09:02Z and the stream states manual resume required, so it will not recover on its own. [E3] [E4] [E16]
- **REFUTED**: Cloud provider degradation or a vendor status-page incident affecting Datastream or Cloud SQL.. No status-page incidents overlap the window, and the only provider event is the scheduled, announced maintenance on orders-db; the failure is the stream's paused state after that restart, not an ongoing provider outage. [E7] [E10]

## Confidence and gaps
The causal chain is directly evidenced: a scheduled DB restart at 05:04Z, source-refused 'database system is starting up' errors from 05:15Z, a paused backfill requiring manual resume, no raw.orders rows after 05:09:02Z, and a monotonically rising freshness metric still at 5802s. Competing causes (credentials, IAM, provider outage, self-recovery) are refuted by the change log, status page and metric shape.

Missing evidence:
- Cloud SQL instance health/metrics after 05:04Z were not retrievable (no Cloud SQL time series exposed), so DB recovery time is inferred from the stream error text rather than measured.
- No direct confirmation of whether the stream's paused state has been resumed since 06:45Z; the latest metric point still shows 5802s.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2202.4
- **E3** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Connection to source refused: FATAL: the database system is starting up
- **E6** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -> POSTGRES_15_10)
  > Rotated secret looker-db-password
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E7** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E8** (search_logs {'component': 'datastream', 'start': '2026-12-14T20:00:00Z', 'end': '2026-12-15T05:20:00Z', 'order': 'oldest', 'limit': 20})
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
- **E10** (search_tickets {'query': 'orders-db maintenance datastream resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime < 2 min.
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 4
- **E16** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, count(*) AS n, max(_cdc_ts) AS max_cdc FROM raw.orders WHERE _cdc_ts >= '2026-12-14T20:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:09:02
- **E19** (query_warehouse {'sql': 'SELECT max(last_scan_ts) AS max_scan, max(updated_at) AS max_updated, count(*) AS n FROM mart.fct_shipments'})
  > 2026-12-15 06:14:49 | 2026-12-15 06:23:59 | 3450
- **E20** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.fct_shipments', 'start': '2026-12-15T03:00:00Z'})
  > no anomalous points vs baseline (robust z>5)

## Usage
LLM calls: 9, input tokens: 110314, output tokens: 6438, tool calls: 20 (triage 7), wall time: 35.2s.
