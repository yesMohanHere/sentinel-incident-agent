# Incident diagnosis: DQ gate failed: row_count_fct

*Alert ALR-12141030-736 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE, so mart.fct_shipments is rebuilt with only ~96 minutes of orders (~80 rows) instead of 96 hours (~3,460 rows), tripping the row_count_fct DQ gate. [E7] [E7] [E5]

**Trigger:** commit 3e23fb9445f2 (PR #1187, perf(fct_shipments): parameterise lookback window to cut bytes scanned), merged 2026-12-14T09:31:00Z and synced to Composer at 10:05:00Z

## Detection
The row_count_fct DQ gate failed on three consecutive hourly runs (10:29:10Z, 11:29:42Z, 12:28:11Z) with observed row counts of 48, 67 and 79 against a threshold of ~3,470, and mart.fct_shipments still holds only 83 rows while raw.orders holds 3,459 rows in the 96-hour window. The condition is ongoing and will not self-heal because the faulty SQL is on HEAD. [E19] [E12] [E16]

## Impact
mart.fct_shipments contains only 83 rows instead of ~3,460 (96-hour window), so shipment facts, delivery KPIs (mart.delivery_kpis) and ETA API responses are computed on a near-empty fact table. publish_kpis still succeeds each run, so truncated KPIs are being published. Impact continues until the SQL is corrected and the DAG is re-run.

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: Tier-1 mart.fct_shipments is broken (truncated to ~96 minutes of orders instead of 96 hours), the DQ gate is failing and SLA is breached, and the bad data flows to mart.delivery_kpis and the tier-1 cloudrun/eta-api service; impact is ongoing with limited external exposure.

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (2026-12-14T09:31:00Z) [E7]
2. DAG sync pushes the changed SQL to the Composer environment bucket (2026-12-14T10:05:00Z) [E5]
3. The 10:15 shipment_marts run rebuilds mart.fct_shipments with only ~96 minutes of orders (48 rows) (2026-12-14T10:25:53Z) [E19] [E12]
4. The row_count_fct DQ check fails against the ~3,470-row threshold and the alert fires (2026-12-14T10:30:10Z) [E3] [E1]
5. Subsequent hourly runs keep failing (67, 79 rows) and truncated data feeds mart.delivery_kpis and eta-api (2026-12-14T12:28:11Z) [E19] [E9]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged, changing fct_shipments lookback to INTERVAL 96 MINUTE | E5 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct check (observed 3465) from the 09:15 run | E19 |
| 2026-12-14T10:05:00Z | Composer DAG/SQL sync pushes the changed SQL | E5 |
| 2026-12-14T10:25:53Z | fct_shipments task completes in the 10:15 run with the new filter | E10 |
| 2026-12-14T10:29:10Z | row_count_fct FAILS with observed=48.0 threshold=3470 | E3 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-736 fires | E1 |
| 2026-12-14T11:29:42Z | row_count_fct FAILS again with observed=67.0 | E3 |
| 2026-12-14T12:28:11Z | row_count_fct FAILS again with observed=79.0; mart.fct_shipments holds 83 rows | E19 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and tripping the row_count_fct gate. The diff shows the unit change, HEAD still contains INTERVAL 96 MINUTE, the mart holds 83 rows while raw.orders has 3,459 rows in 96h and 88 in 96m, and failures begin with the first run after the sync. [E7] [E12] [E19]
- **REFUTED**: Upstream ingestion (dataflow/scan-stream hot key, datastream orders-cdc) starved raw.orders/scan_events so the mart legitimately had fewer rows. raw.orders still contains 3,459 rows in the 96-hour window; only the mart is short, and the hot-key warning at 08:55Z pre-dates the change and did not reduce raw.orders. [E12] [E3]
- **REFUTED**: Cloud provider degradation or an IAM/reservation change caused partial mart writes. No status-page incidents overlap the window, all shipment_marts tasks succeeded, and the only IAM change is a read-only dataViewer grant on dataset mart. [E6] [E5]
- **REFUTED**: False alarm or self-healed monitoring artefact. Three consecutive FAILs and the table still holds 83 rows; the faulty SQL is still on HEAD, so the system will not recover on its own. [E19] [E16]

## Confidence and gaps
The diff, the current HEAD SQL, the row-count comparison between mart and raw.orders, and the exact timing of the first failing run after the DAG sync all align on a single mechanism.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E5** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E6** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E7** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > +WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E9** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E12** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, COUNT(*) AS rows FROM mart.fct_shipments\nUNION ALL SELECT 'raw.orders_96h', COUNT(*) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 HOUR\nUNION ALL SELECT 'raw.orders_96m', COUNT(*) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 MINUTE"})
  > mart.fct_shipments | 83
  > raw.orders_96m | 88
  > raw.orders_96h | 3459
- **E16** (repo_grep {'pattern': 'INTERVAL 96'})
  > WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E19** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE check_name='row_count_fct' ORDER BY run_ts DESC LIMIT 8"})
  > 2026-12-14 12:28:11 | row_count_fct | mart.fct_shipments | FAIL | 79.0 | 3466.0
  > 2026-12-14 10:29:10 | row_count_fct | mart.fct_shipments | FAIL | 48.0 | 3470.0
  > 2026-12-14 09:30:13 | row_count_fct | mart.fct_shipments | PASS | 3465.0 | 3471.0

## Usage
LLM calls: 7, input tokens: 73163, output tokens: 5370, tool calls: 20 (triage 7), wall time: 26.5s.
