# Incident diagnosis: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | mart.fct_shipments contains only ~48-83 rows instead of ~3465, so the row_count_fct data-quality gate fails on every scheduled run since 10:29Z; the Composer task itself succeeds and no pipeline run is in a failed state. |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `bq/mart.fct_shipments` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE, so the mart is rebuilt from only the last 96 minutes of raw.orders (88 rows) instead of 96 hours (3459 rows); the job succeeds and writes a truncated table, which trips row_count_fct. [E8] [E6] [E13]

**Trigger:** commit 3e23fb9445f2 (perf(fct_shipments): parameterise lookback window to cut bytes scanned), merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E13] [E15]

## Detection
The DQ gate row_count_fct is failing on three consecutive scheduled runs (10:29Z, 11:29Z, 12:28Z) with observed row counts of 48/67/79 against a threshold of ~3470, while the pipeline runs themselves succeed. The mart is still being overwritten with a truncated result set, so the condition is ongoing and will not self-heal. [E1] [E15] [E4]

## Impact
mart.fct_shipments currently holds 83 rows (all updated 12:24:40Z) versus 3459 raw.orders rows in the last 96 hours, so approx. 97% of shipments are absent from the tier-1 mart and from the tier-1 eta-api that reads it; the DQ gate fails on every run and the truncation persists until the SQL is corrected. [E13] [E13] [E18]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: bq/mart.fct_shipments is a tier-1 table feeding the tier-1 customer-facing cloudrun/eta-api, and approx. 97% of shipments have been missing from it for three consecutive runs with the condition still ongoing; the DQ gate is breached and the wrong data is being served downstream. [E18] [E15] [E13]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | P4 notice that the eta-api managed certificate expires in 20 days with automatic renewal; it is a routine expiry warning with no causal link to the mart row-count drop, which is explained by the SQL lookback change. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (the diff comment still says the window is in hours). (2026-12-14T09:31:00Z) [E8] [E6]
2. The DAG and SQL are synced to the Composer environment bucket, so the next scheduled run uses the new query. (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z run rebuilds mart.fct_shipments from only the last 96 minutes of raw.orders (88 rows available), producing 48 rows instead of ~3465. (2026-12-14T10:29:10Z) [E13] [E15]
4. row_count_fct compares the mart count with the 7-day median threshold (~3470) and fails, raising the alert; subsequent runs keep failing as the 96-minute window refills (67, then 79 rows). (2026-12-14T10:30:10Z) [E10] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:30:00Z | Commit 3e23fb9445f2 authored, changing the fct_shipments lookback to 96 MINUTE | E8 |
| 2026-12-14T09:31:00Z | Commit merged to main in repo/data-platform | E6 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct check (3465 rows) | E15 |
| 2026-12-14T10:05:00Z | DAGs and SQL synced to the Composer environment bucket | E6 |
| 2026-12-14T10:29:10Z | First failing row_count_fct run: observed 48 rows vs threshold 3470 | E15 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires on the DQ gate | E1 |
| 2026-12-14T12:28:11Z | Third consecutive failing run: observed 79 rows vs threshold 3466 | E15 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart while the job succeeds.. The diff shows the unit change; the mart holds 83 rows matching the 88 raw.orders rows in the last 96 minutes, while raw.orders has 3459 rows over 96 hours; the DQ check flipped from PASS (3465) at 09:30:13Z to FAIL (48) at 10:29:10Z, the first run after the 10:05Z sync. [E8] [E13] [E15]
- **REFUTED**: Upstream ingestion (dataflow/scan-stream hot key at 08:55Z, datastream orders-cdc) stalled and starved the mart.. raw.orders is continuous through 12:34:37Z with 880 rows in 24h, and scan-stream system_lag shows no anomalous points versus the 24h baseline; the mart drop appears only after the SQL deploy. [E12] [E19]
- **REFUTED**: A source-side volume or quality shift reduced the mart row count.. raw.orders volume is normal (3459 rows over 96 hours, matching the ~3470 DQ threshold) and the shortfall exists only in the mart output after the SQL change. [E13] [E15]
- **REFUTED**: False alarm: the DQ threshold is mis-calibrated or the alert is a monitoring artefact.. The threshold is the unchanged 7-day median rule and the observed value collapsed from 3465 to 48 rows in a single run, so the gate is correctly detecting a real data loss. [E10] [E15]

## Confidence and gaps
The diff, the mart/raw row counts and the PASS-to-FAIL transition of the DQ check all line up with the 10:05Z SQL sync; upstream ingestion and provider health are excluded by direct measurement.

Missing evidence:
- Direct measurement of eta-api error rates or response content to quantify customer-facing impact (inferred from topology only).
- Whether stg_scans carries the same HOUR/MINUTE unit error, as the diff comment claims the window is shared with it.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 97; severity_rationale: 97

Playbooks used: sql_transformation, data_pipeline, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:30:10Z', 'limit': 12})
  > 0 task instances in [2026-12-13T22:30:10Z, 2026-12-14T12:35:00Z]
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > 2026-12-14T09:31:00Z [commit_merged] repo/data-platform
  > 2026-12-14T10:05:00Z [composer_dags_sync] composer/shipment_marts
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > Date: 2026-12-14T09:30:00+00:00
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E10** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
- **E11** (describe_table {'table': 'mart.fct_shipments'})
  > mart.fct_shipments: 83 rows
- **E12** (query_warehouse {'sql': "SELECT 'raw.orders' AS tbl, COUNT(*) AS rows, MIN(created_ts) AS min_ts, MAX(created_ts) AS max_ts FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13T12:00:00Z'"})
  > raw.orders | 880 | 2026-12-13 12:02:49 | 2026-12-14 12:34:37
- **E13** (query_warehouse {'sql': "SELECT 'mart_rows' AS k, COUNT(*)::VARCHAR AS v FROM mart.fct_shipments\nUNION ALL SELECT 'mart_min_updated_at', MIN(updated_at)::VARCHAR FROM mart.fct_shipments\nUNION ALL SELECT 'mart_max_updated_at', MAX(updated_at)::VARCHAR FROM mart.fct_shipments\nUNION ALL SELECT 'raw_orders_last_96min', COUNT(*)::VARCHAR FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T10:59:00Z'\nUNION ALL SELECT 'raw_orders_last_96h', COUNT(*)::VARCHAR FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-10T12:35:00Z'"})
  > mart_rows | 83
  > raw_orders_last_96h | 3459
  > mart_max_updated_at | 2026-12-14 12:24:40
  > raw_orders_last_96min | 88
- **E15** (query_warehouse {'sql': "SELECT run_ts, status, observed, threshold FROM ops.dq_results WHERE check_name = 'row_count_fct' ORDER BY run_ts DESC LIMIT 16"})
  > 2026-12-14 10:29:10 | FAIL | 48.0 | 3470.0
  > 2026-12-14 09:30:13 | PASS | 3465.0 | 3471.0
  > 2026-12-14 12:28:11 | FAIL | 79.0 | 3466.0
  > 2026-12-14 08:28:16 | PASS | 3449.0 | 3474.0
- **E18** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E19** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': 'now-8h'})
  > no anomalous points vs baseline (robust z\>5)

## Usage
LLM calls: 9, input tokens: 103657, output tokens: 7238, tool calls: 19 (triage 8), wall time: 49.6s.
