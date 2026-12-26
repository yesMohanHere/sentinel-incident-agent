# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality gate 'row_count_fct' on mart.fct_shipments fails every hourly run (observed 48/67/79 rows vs threshold ~3470), while all Airflow tasks report success; the mart table contains only 83 rows. |
| **Why** | Commit 3e23fb9445f2 in sql/fct_shipments.sql changed the mart's lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (a unit error; the comment claims the window is shared with stg_scans, which still uses 72 HOUR). The hourly CREATE OR REPLACE rebuild therefore keeps only ~96 minutes of orders, so the mart shrinks to ~83 rows and the row_count_fct gate fails. |
| **What to change** | Code change: Restore the fct_shipments lookback filter from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR (and drop the misleading 'shared with stg_scans' comment), then rebuild mart.fct_shipments and correct the three KPI rows written from the truncated mart. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback filter from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR (and drop the misleading 'shared with stg_scans' comment), then rebuild mart.fct_shipments and correct the three KPI rows written from the truncated mart. [E8] [E13] [E13]

Why this fixes it: The merged commit changed only the unit of the lookback window, so the hourly CREATE OR REPLACE rebuild keeps ~96 minutes of orders (88 in raw.orders) instead of 96 hours (3,459), shrinking mart.fct_shipments to 83 rows and failing row_count_fct. Restoring the 96 HOUR clause removes the root cause; the rebuild and KPI correction repair the rows already written, which a corrected query alone does not.

Component: `composer/shipment_marts` (owner: data-eng). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/sql/fct_shipments.sql
+++ b/sql/fct_shipments.sql
@@ -25,5 +25,4 @@
 FROM raw.orders o
 LEFT JOIN scans s USING (tracking_id)
 LEFT JOIN raw.customs_manifest m USING (tracking_id)
--- lookback window (hours) shared with stg_scans
-WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
+WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
````

- `sql/fct_shipments.sql`: Restore the 96 HOUR lookback that was in place before the merged change, and remove the comment claiming the window is shared with stg_scans (stg_scans.sql uses INTERVAL 72 HOUR, so the comment is false and made the unit error look intentional).

Confirm first:

- [ ] Confirm the Composer bucket sync after the merge actually picked up the corrected sql/fct_shipments.sql before expecting the next run to be correct.
- [ ] Confirm with the data owners whether the 10:00-12:00 KPI hours should be deleted or backfilled with an explicit kpi_hour.

### Steps for the engineer

1. Review the edit to sql/fct_shipments.sql: the filter must read INTERVAL 96 HOUR and the 'shared with stg_scans' comment must be gone.
2. Merge to main and sync dags/ and sql/ to the Composer environment bucket (the DAG includes the SQL at run time, so the sync is what makes the fix live).
3. Re-run the shipment_marts DAG (or at least fct_shipments) so CREATE OR REPLACE rebuilds mart.fct_shipments with the 96h window; expect ~3,459 rows instead of 83.
4. Confirm the row_count_fct gate in ops.dq_results passes (observed ~3.4k against threshold ~3,470).
5. Re-run agg_delivery_kpis so a correct KPI row is written for the current hour, then correct the three rows already published on the truncated mart: mart.delivery_kpis kpi_hour 2026-12-14 10:00, 11:00 and 12:00 (shipments 48/65/78, on_time_rate 0.0, avg_transit_hours 0.0). A plain re-run cannot regenerate them because agg_delivery_kpis stamps CURRENT_TIMESTAMP() as kpi_hour; approve a scoped DELETE of those three kpi_hour values (not a truncate) so mart.delivery_kpis_latest falls back to the last good snapshot (09:00: 3,464 shipments, 0.887 on-time, 27.69h), or backfill them with an explicit kpi_hour.
6. Verify mart.delivery_kpis_latest returns ~3.4k shipments rather than 78, and that the On-Time Delivery dashboard and eta-api read the corrected snapshot.

### Impact of the change

mart.fct_shipments returns to ~3,459 rows for the 96h window, row_count_fct passes again, and mart.delivery_kpis / mart.delivery_kpis_latest stop publishing shipment counts, on-time rate and transit hours computed on ~2% of the population. Without the change, every hourly KPI row stays wrong and the missing 4 days of shipment history must be rebuilt later.

Components touched: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The Composer sync is not done, so the next hourly run keeps using the 96 MINUTE SQL and the mart stays at ~83 rows. | medium | Confirm the sync event for the Composer bucket after the merge, then check mart.fct_shipments row count after the next run. |
| The scoped DELETE on mart.delivery_kpis removes the wrong rows or more than the three affected kpi_hour values. | low | Filter explicitly on kpi_hour IN ('2026-12-14 10:00:00','2026-12-14 11:00:00','2026-12-14 12:00:00') and review the SELECT of matching rows before deleting; never truncate the table. |
| The rebuilt mart still differs from the last known-good period because of an unrelated upstream change (e.g. stg_scans 72h window). | low | Compare the rebuilt mart row count and KPI values against the 09:00 snapshot (3,464 shipments, 0.887 on-time, 27.69h) before declaring the incident closed. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments after the rebuild | ~3,459 rows (matching raw.orders in the last 96h), not 83 |
| row_count_fct result in ops.dq_results for the next hourly run | PASS, observed ~3.4k against threshold ~3,470 |
| SELECT shipments, on_time_rate, avg_transit_hours FROM mart.delivery_kpis_latest | ~3.4k shipments, on-time rate near 0.887 and avg transit near 27.7h, not 78 / 0.0 / 0.0 |
| SELECT kpi_hour, shipments FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-14 10:00:00' | the 10:00, 11:00 and 12:00 rows are either removed or backfilled with correct values |

### Rollback

Revert the sql/fct_shipments.sql edit to the previous clause and re-sync dags/ and sql/ to the Composer bucket; do not touch the row_count_fct threshold.

Roll back when: The rebuilt mart is not ~3.4k rows, or row_count_fct still fails after the revert and the next hourly run.

### Alternatives not chosen

- Raise or relax the row_count_fct threshold so the gate stops failing.: The gate is correct; the mart really is missing ~98% of its rows. Relaxing it hides wrong data instead of fixing it.
- Leave the 96 MINUTE window and backfill the mart from history.: The hourly CREATE OR REPLACE would truncate the mart again on the next run; the unit error must be fixed first.
- Wait for the next scheduled run to recover on its own.: Nothing has recovered: the DQ gate has failed on every hourly run since the change and the mart still holds 83 rows.

### Later

- Code change: Make dq_checks fail the Airflow task and run it before agg_delivery_kpis (currently stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis, and the gate only writes to ops.dq_results), so a wrong mart is never published with all tasks green. Do not relax the row_count_fct threshold.
- Code change: If the bytes-scanned reduction is still wanted, implement the lookback window as a real parameter with a unit test or DQ assertion on the window length, rather than a one-line unit edit.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.rollback.when: 3.4; recommendation.steps[3]: 3.4; recommendation.steps[5]: 3.4; recommendation.validation[1].expected: 3.4; recommendation.validation[2].expected: 3.4; recommendation.alternatives[0].why_not: 98

## Root cause
Commit 3e23fb9445f2 in sql/fct_shipments.sql changed the mart's lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (a unit error; the comment claims the window is shared with stg_scans, which still uses 72 HOUR). The hourly CREATE OR REPLACE rebuild therefore keeps only ~96 minutes of orders, so the mart shrinks to ~83 rows and the row_count_fct gate fails. [E8] [E9] [E10]

**Trigger:** commit 3e23fb9445f2 (PR #1187, perf(fct_shipments): parameterise lookback window to cut bytes scanned), synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E13] [E13]

## Detection
A merged SQL change truncated the tier-1 shipment mart to a 96-minute window; the DQ gate fails hourly, the mart was overwritten with ~2% of the expected rows, and downstream delivery KPIs are computed on that truncated population. Nothing has recovered and someone must revert and backfill. [E8] [E4] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since 10:29Z and mart.fct_shipments still holds only 83 rows (all written by the 12:15 run) against 3,459 orders in the last 96h, so the tier-1 mart and the KPIs built from it remain wrong. [E4] [E13] [E13]

## Impact
mart.fct_shipments currently holds 83 rows covering only the last ~96 minutes of orders instead of ~3,459 orders for 96 hours; the hourly INSERT into mart.delivery_kpis therefore publishes shipment counts, delivered counts, on-time rate and average transit hours computed on ~2% of the expected population, and the overwritten mart no longer contains the prior 4 days of shipments. If unaddressed, every hourly KPI row stays wrong and the missing history must be rebuilt. [E13] [E13] [E20]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: mart.fct_shipments is a tier-1 table and its hourly rebuild now contains ~83 rows instead of ~3,459, so the On-Time Delivery dashboard KPIs (shipments, delivered, on_time_rate, avg_transit_hours) published since the 10:15Z run are wrong for a tier-1 customer-facing report, and the previously correct 96h history was overwritten by CREATE OR REPLACE. Impact is ongoing and requires a revert plus backfill. [E18] [E20] [E13]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | Cloud Run ETA API managed-certificate expiry notice (20 days, auto-renewal) is a routine P4 notice with no causal link to the SQL lookback bug; the ETA API is only a downstream consumer of the mart. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (2026-12-14T09:31:00Z) [E8] [E6]
2. DAG and SQL are synced to the Composer bucket, so the next scheduled run uses the new SQL (2026-12-14T10:05:00Z) [E6]
3. The 10:15 run's fct_shipments task succeeds but CREATE OR REPLACE rebuilds the mart with only ~96 minutes of orders (83 rows vs 3,459 in 96h) (2026-12-14T10:25:53Z) [E17] [E13]
4. dq_checks records row_count_fct FAIL (observed 48 vs threshold 3470) and the alert fires; the failure repeats hourly (2026-12-14T10:29:10Z) [E4] [E1]
5. agg_delivery_kpis inserts hourly KPI rows computed from the truncated mart, so the On-Time Delivery dashboard is wrong (2026-12-14T10:27:39Z) [E20] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged: fct_shipments lookback changed from 96 HOUR to 96 MINUTE | E6 |
| 2026-12-14T10:05:00Z | DAG/SQL synced to Composer bucket, deploying the new SQL | E6 |
| 2026-12-14T10:25:53Z | First fct_shipments task using the new SQL completes successfully, rebuilding the mart with ~96 minutes of orders | E17 |
| 2026-12-14T10:29:10Z | dq_checks logs row_count_fct FAILED: observed=48.0 threshold=3470 | E4 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires on dq_check_status{check_name=row_count_fct} | E1 |
| 2026-12-14T12:28:11Z | Third consecutive hourly DQ failure: observed=79.0 threshold=3466 | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and failing the row_count_fct gate. The diff shows the unit change, raw.orders has 3,459 rows in 96h but only 88 in 96 minutes, the mart holds 83 rows, and the first failing run is the first run after the SQL sync. [E8] [E13] [E4]
- **REFUTED**: Upstream ingestion (datastream/orders-cdc or dataflow/scan-stream hot key) stopped delivering orders, starving the mart. raw.orders is fresh to 12:34:37Z and CDC to 12:35:13Z, scan_events ingest to 12:34:13Z, and all shipment_marts tasks succeeded; the source is healthy. [E15] [E15] [E17]
- **REFUTED**: The DQ check itself is mis-thresholded and the mart data is fine. The 7-day-median threshold (~3,470) matches the 3,459 orders actually present in the last 96h, while the mart holds only 83 rows, so the gate is correctly reporting a real data loss. [E14] [E13] [E13]
- **REFUTED**: GCP/BigQuery degradation or reservation contention truncated the mart build. No status-page incidents overlap the window and every BigQuery job in the DAG succeeded; the truncation is explained by the SQL filter. [E7] [E17]

## Confidence and gaps
The changed clause reproduces the exact size and direction of the error (88 orders in 96 minutes vs 3,459 in 96h; mart at 83 rows), the first failing run follows the SQL sync, and all alternative layers (ingestion, DQ calibration, provider) are refuted by direct measurements.

Playbooks used: application_code_defect, data_pipeline, sql_transformation, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E9** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > -- lookback window (hours) shared with stg_scans
- **E10** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > WHERE event_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 72 HOUR)
- **E11** (describe_table {'table': 'mart.fct_shipments'})
  > mart.fct_shipments: 83 rows
- **E13** (query_warehouse {'sql': "SELECT 'raw_orders_96h' AS metric, COUNT(*) AS n FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T12:35:00Z' - INTERVAL 96 HOUR\nUNION ALL SELECT 'raw_orders_96min', COUNT(*) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T12:35:00Z' - INTERVAL 96 MINUTE\nUNION ALL SELECT 'raw_orders_total', COUNT(*) FROM raw.orders\nUNION ALL SELECT 'mart_rows', COUNT(*) FROM mart.fct_shipments\nUNION ALL SELECT 'mart_distinct_orders', COUNT(DISTINCT order_id) FROM mart.fct_shipments"})
  > raw_orders_96h | 3459
  > mart_rows | 83
  > raw_orders_96min | 88
- **E14** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
- **E15** (query_warehouse {'sql': "SELECT 'raw_orders_max_created' AS metric, CAST(MAX(created_ts) AS VARCHAR) AS v FROM raw.orders\nUNION ALL SELECT 'raw_orders_max_cdc', CAST(MAX(_cdc_ts) AS VARCHAR) FROM raw.orders\nUNION ALL SELECT 'scan_events_max_ingest', CAST(MAX(ingest_ts) AS VARCHAR) FROM raw.scan_events\nUNION ALL SELECT 'mart_min_updated_at', CAST(MIN(updated_at) AS VARCHAR) FROM mart.fct_shipments\nUNION ALL SELECT 'mart_max_updated_at', CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments\nUNION ALL SELECT 'mart_orders_older_than_96min', CAST(COUNT(*) AS VARCHAR) FROM mart.fct_shipments f JOIN raw.orders o USING (order_id) WHERE o.created_ts < TIMESTAMP '2026-12-14T12:35:00Z' - INTERVAL 96 MINUTE"})
  > raw_orders_max_created | 2026-12-14 12:34:37
  > raw_orders_max_cdc | 2026-12-14 12:35:13
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T08:00:00Z', 'limit': 20})
  > task_id=fct_shipments | run_id=scheduled__2026-12-14T10:15:00Z | try_number=1 | state=success
  > shipment_marts.fct_shipments success: 5
- **E18** (get_topology {'component': 'bq/mart.fct_shipments'})
  > bq/mart.fct_shipments
  type: bigquery_table
  tier: 1
- **E20** (repo_read_file {'path': 'sql/agg_delivery_kpis.sql'})
  > FROM mart.fct_shipments;
  > INSERT INTO mart.delivery_kpis
  > -- Hourly delivery KPIs consumed by the On-Time Delivery dashboard

## Usage
LLM calls: 13, input tokens: 145398, output tokens: 13726, tool calls: 24 (triage 8), wall time: 74.5s.
