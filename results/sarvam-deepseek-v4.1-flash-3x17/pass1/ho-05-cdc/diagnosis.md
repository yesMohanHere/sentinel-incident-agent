# Incident diagnosis: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Datastream stream orders-cdc reports RUNNING with errors and has read no events from the source since the Cloud SQL restart; freshness_seconds rose from a 30s baseline to 5802s at 06:45Z, crossing the 1800s threshold and firing ALR-12150545-740 at 05:46Z. The last CDC event observed in raw.orders is at 05:09:02Z, and the 15-minute bucket 05:00-05:15 holds only 2 rows. |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The Google-scheduled Cloud SQL maintenance restart of cloudsql/orders-db at 05:04Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) broke the Datastream orders-cdc source connection. The stream exhausted its 5 reconnect attempts, paused backfill and now requires manual resume, so no CDC events reach raw.orders and freshness grows linearly. [E7] [E13] [E19]

**Trigger:** Cloud SQL planned maintenance restart of orders-db at 2026-12-15T05:04:00Z (POSTGRES_15_8 -> POSTGRES_15_10), announced in CHG-5540

**Failure observed directly:** [E10] [E7]

## Detection
Genuine, still-ongoing incident: the Datastream stream orders-cdc has been unable to read from its source since the Cloud SQL maintenance restart, its backfill is paused and requires manual resume, and freshness is still climbing at the latest metric point (5802s at 06:45Z). It will not self-recover. [E1] [E10] [E4]

## Impact
No order CDC events have been replicated into raw.orders since 05:09:02Z (approx. 100 minutes at investigation time). The hourly shipment_marts DAG continues to succeed, so mart.fct_shipments and mart.delivery_kpis are refreshed from stale raw data and dq_checks pass, meaning the staleness is silent downstream. If the stream is not resumed, the gap grows and all shipment/delivery KPIs remain stale. [E20] [E16] [E14]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion path (orders-db -> raw.orders -> shipment_marts -> mart.fct_shipments / mart.delivery_kpis) is broken with ongoing impact: no CDC events for approx. 100 minutes, freshness far beyond the 1800s threshold, and the stream is paused pending manual resume. Downstream marts keep succeeding, so stale data is published silently; no evidence of external customer-facing wrong data yet, hence SEV2 rather than SEV1. [E3] [E4] [E10]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | P4 notice that the eta-api managed certificate expires in 20 days with automatic renewal; a routine expiry warning on an unrelated component, not explained by the CDC source restart. |

## Causal chain
1. Google-scheduled maintenance restarts cloudsql/orders-db for a minor version upgrade (POSTGRES_15_8 -> POSTGRES_15_10), with 95s recorded downtime. (2026-12-15T05:04:00Z) [E7]
2. Datastream orders-cdc loses its source connection and receives 'Connection to source refused: FATAL: the database system is starting up'; the last CDC event observed in raw.orders is at 05:09:02Z. (2026-12-15T05:09:02Z) [E20] [E10]
3. After 5 failed reconnect attempts the stream pauses backfill and requires manual resume; the same error repeats every 15 minutes through 06:45Z, so no further events are read. (2026-12-15T05:15:00Z) [E10] [E22]
4. Freshness_seconds climbs linearly from the 30s baseline (702.37s at 05:20Z to 5802.37s at 06:45Z), crossing the 1800s threshold and firing ALR-12150545-740 at 05:46Z. (2026-12-15T05:46:00Z) [E4] [E1]
5. Downstream shipment_marts runs continue to succeed against stale raw.orders, so mart.fct_shipments and mart.delivery_kpis are published stale without any DQ failure. (2026-12-15T06:15:10Z) [E16] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Cloud SQL planned maintenance restarts orders-db for minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10 (95s downtime). | E7 |
| 2026-12-15T05:09:02Z | Last CDC event observed in raw.orders (_cdc_ts); no rows arrive after this point. | E20 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, database starting up; backfill paused after 5 failed reconnects, manual resume required. | E10 |
| 2026-12-15T05:20:00Z | Freshness_seconds begins its linear climb (702.37s). | E4 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires: freshness 2202.4s > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:45:00Z | Latest metric point: freshness 5802.37s, still climbing; the stream is still logging the paused-backfill error at this time. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream source connection; the stream paused backfill and requires manual resume, leaving raw.orders stale.. Maintenance restart at 05:04Z, source-connection-refused errors starting 05:15Z, last CDC event at 05:09:02Z, paused backfill requiring manual resume, and freshness climbing linearly afterwards; the runbook explicitly anticipates resume after a DB restart. [E7] [E10] [E19]
- **REFUTED**: Datastream streaming machinery itself stalled (lost position, stuck worker) independently of the source database.. Every error is a source connection refusal ('the database system is starting up'), not a stream-internal failure, and the stall begins immediately after the source DB restart. [E10] [E18]
- **REFUTED**: Our own change (eta-api deploy at 01:50Z or mart IAM grant at 19:50Z) caused the freshness alert.. Both changes predate the onset by hours and touch nothing on the CDC path; the eta-api alert is an unrelated P4 certificate expiry notice with automatic renewal. [E7] [E2]
- **REFUTED**: A Google Cloud / Datastream platform incident degraded the stream.. No status-page incidents overlap the window, and the only errors are source-side connection refusals tied to the announced maintenance restart. [E8] [E10]

## Confidence and gaps
The causal chain is well supported: announced maintenance restart at 05:04Z, source-connection-refused errors from 05:15Z repeating through 06:45Z, last CDC event 05:09:02Z, paused backfill requiring manual resume, and freshness climbing linearly. Confidence stays at medium because no Cloud SQL logs or metrics exist in this environment (search_logs returns 0 entries for the component and list_metrics has no cloudsql series), so it cannot be confirmed from telemetry whether orders-db is fully back up now or whether the repeated 'database system is starting up' text reflects a still-degraded source. The paused-backfill state alone explains the continued staleness.

Missing evidence:
- Cloud SQL logs and metrics for cloudsql/orders-db: search_logs returned 0 entries for the component and list_metrics returned no cloudsql time series, so the restart completion and current instance health cannot be confirmed.
- Datastream stream state / resume history for orders-cdc: the stream still logs the paused-backfill error at 06:45Z, but no resume attempt or stream-state record is available to confirm it has not been resumed.
- A direct connectivity check from the Datastream region to orders-db, to distinguish a still-starting database from a paused stream that simply is not retrying.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 100; severity_rationale: 100

Returned to investigation:
- Loop 1: confidence is only medium (0.72). Diagnosis revised with the new evidence. New evidence: E21, E22, E23, E24, E25.

Playbooks used: infra_config_change, data_pipeline, application_code_defect, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "fired_at": "2026-12-15T05:46:00Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
  > anomalous points (robust z\>5): 35; first at 2026-12-14T23:55:00Z value=163.27
  > 2026-12-15T05:20:00Z 702.37
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > 2026-12-15T05:04:00Z [cloudsql_maintenance] cloudsql/orders-db
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E10** (search_logs {'component': 'datastream/orders-cdc', 'start': '2026-12-15T04:50:00Z', 'limit': 30, 'order': 'oldest'})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > no events read from source in the last 15 min: Connection to source refused
  > Connection to source refused: FATAL: the database system is starting up
- **E13** (search_tickets {'query': 'orders-db maintenance datastream resume', 'limit': 8})
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E14** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '15 minutes', _cdc_ts) AS bucket, COUNT(*) AS n FROM raw.orders WHERE _cdc_ts > TIMESTAMP '2026-12-15 03:30:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 4
  > start=2026-12-15T06:15:10Z | end=2026-12-15T06:18:30Z | dag_id=shipment_marts | task_id=stg_scans
- **E18** (search_logs {'contains': 'connection refused|starting up|orders-db|database', 'start': '2026-12-15T05:00:00Z', 'limit': 15, 'order': 'oldest'})
  > x7    datastream/orders-cdc ERROR: Stream orders-cdc is RUNNING with errors
- **E19** (search_tickets {'query': 'RB-103 orders CDC Datastream lag runbook', 'limit': 5})
  > Stream may need resume after DB restart.
- **E20** (query_warehouse {'sql': 'SELECT MAX(_cdc_ts) AS last_cdc_event, MAX(created_ts) AS last_created_ts, COUNT(*) AS total_rows FROM raw.orders'})
  > 2026-12-15 05:09:02 | 2026-12-15 05:08:17 | 6775
- **E22** (search_logs {'contains': 'resume|paused|backfill|stream state|orders-cdc', 'start': '2026-12-15T05:00:00Z', 'limit': 20, 'order': 'oldest'})
  > first 2026-12-15T05:15:00Z, last 2026-12-15T06:45:00Z

## Usage
LLM calls: 11, input tokens: 183443, output tokens: 13578, tool calls: 25 (triage 8), wall time: 47.1s.
