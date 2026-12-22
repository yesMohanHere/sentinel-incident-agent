# Incident diagnosis: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Data quality check 'row_count_fct' on mart.fct_shipments fails: the fact table contains only tens of rows (48, 67, 79 across the 10:15Z, 11:15Z and 12:15Z runs; 83 rows at query time) against an expected threshold of ~3470, while all pipeline tasks succeed. |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `bq/mart.fct_shipments` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE, so the mart only retains ~1.6 hours of orders and the row_count_fct DQ gate fails. [E8] [E6] [E6]

**Trigger:** commit 3e23fb9445f2 (perf(fct_shipments): parameterise lookback window to cut bytes scanned), merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E13] [E16]

## Detection
The DQ gate row_count_fct is failing on every scheduled run since 10:29Z with observed counts of 48/67/79 against a threshold of ~3470, and the mart table currently holds only 83 rows. The cause is a committed SQL change still deployed at HEAD, so the system will not recover on its own. [E4] [E16] [E13]

## Impact
mart.fct_shipments currently holds 83 rows instead of approx. 3470, i.e. only shipments created in the last 96 minutes; every scheduled run since 10:15Z overwrites the mart with this truncated window, so downstream consumers (eta-api, finance-analytics readers) see a fact table missing roughly 4 days of shipments. If unaddressed the truncation persists on every run. [E16] [E4] [E19]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: mart.fct_shipments is a tier-1 table that feeds the tier-1 eta-api service and was also exposed to finance-analytics; it is overwritten in place with only ~1.6 hours of shipments instead of 4 days, so tier-1 customer-facing data is wrong and the DQ gate is breached on every run with no self-recovery. [E19] [E4] [E6]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing, P4) is unrelated to the mart row-count failure; it shares only upstream components and no causal link. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (2026-12-14T09:30:00Z) [E8] [E11]
2. The changed SQL is synced to the Composer environment bucket, so subsequent scheduled runs use the 96-minute window (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z shipment_marts run rebuilds mart.fct_shipments with only ~96 minutes of orders, so the table holds 83 rows while raw.orders keeps arriving normally (37 rows in the 12:00Z hour) (2026-12-14T10:29:10Z) [E4] [E16] [E17]
4. The row_count_fct DQ gate fails on every run and raises ALR-12141030-125 (2026-12-14T10:30:10Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:30:00Z | Commit 3e23fb9445f2 changes fct_shipments lookback to INTERVAL 96 MINUTE | E8 |
| 2026-12-14T09:31:00Z | Commit merged to main | E6 |
| 2026-12-14T10:05:00Z | DAGs and SQL synced to Composer environment bucket | E6 |
| 2026-12-14T10:29:10Z | First row_count_fct failure: observed=48.0 threshold=3470 | E4 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires | E1 |
| 2026-12-14T12:28:11Z | Latest failure: observed=79.0 threshold=3466 | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback window from 96 HOUR to 96 MINUTE, truncating the mart and failing the row_count_fct DQ gate.. The diff and HEAD both show INTERVAL 96 MINUTE, the mart holds 83 rows while raw.orders receives 34-51 rows per hour, and the observed DQ counts (48/67/79) match a ~96-minute window against a ~3470 threshold. [E8] [E16] [E17]
- **REFUTED**: Upstream volume collapse (Dataflow hot key on GroupByTrackingId or a Datastream CDC stall) starved the mart of input rows.. raw.orders is still receiving normal hourly volume (37 rows in the 12:00Z hour, max created_ts 12:34:37) and raw.scan_events is fresh (max event_ts 12:29:51); the 08:55Z hot-key warning is a throughput note, not a stop. [E17] [E16] [E4]
- **REFUTED**: Warehouse reservation capacity or slot contention truncated the mart build.. No pipeline task failed (0 failed task instances) and no status-page incident was reported; the shortfall is exactly explained by the changed filter, not by a partial load. [E5] [E7]

## Confidence and gaps
The changed filter is visible in the commit diff and at HEAD, the input stream is demonstrably healthy, and the observed row counts reproduce the size and direction of the error from the first run after deployment.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 1.6; root_cause.summary: 1.6

Playbooks used: sql_transformation, data_pipeline, infra_config_change

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:30:10Z', 'limit': 12})
  > 0 task instances in [2026-12-13T22:30:10Z, 2026-12-14T12:35:00Z]
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E11** (repo_log {'path': 'sql/fct_shipments.sql', 'since': 'now-14d'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
- **E13** (repo_grep {'pattern': 'INTERVAL 96'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E16** (query_warehouse {'sql': "SELECT 'fct_rows' k, CAST(COUNT(*) AS VARCHAR) v FROM mart.fct_shipments\nUNION ALL SELECT 'fct_max_updated_at', CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments\nUNION ALL SELECT 'orders_total', CAST(COUNT(*) AS VARCHAR) FROM raw.orders\nUNION ALL SELECT 'orders_last_96min', CAST(COUNT(*) AS VARCHAR) FROM raw.orders WHERE created_ts >= now() - INTERVAL 96 MINUTE\nUNION ALL SELECT 'orders_last_96h', CAST(COUNT(*) AS VARCHAR) FROM raw.orders WHERE created_ts >= now() - INTERVAL 96 HOUR\nUNION ALL SELECT 'orders_max_created_ts', CAST(MAX(created_ts) AS VARCHAR) FROM raw.orders\nUNION ALL SELECT 'scan_events_total', CAST(COUNT(*) AS VARCHAR) FROM raw.scan_events\nUNION ALL SELECT 'scan_events_max_ts', CAST(MAX(event_ts) AS VARCHAR) FROM raw.scan_events"})
  > fct_rows | 83
  > scan_events_max_ts | 2026-12-14 12:29:51
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', CAST(created_ts AS TIMESTAMP)) hr, COUNT(*) n FROM raw.orders GROUP BY 1 ORDER BY 1 DESC LIMIT 12"})
  > 2026-12-14 12:00:00 | 37
- **E19** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)

## Usage
LLM calls: 10, input tokens: 108322, output tokens: 6315, tool calls: 20 (triage 8), wall time: 30.7s.
