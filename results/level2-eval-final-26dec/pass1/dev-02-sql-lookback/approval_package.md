# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality check row_count_fct on mart.fct_shipments fails every hourly run from 10:29:10Z onward, with observed row counts of 48, 67 and 79 against a threshold of ~3470, while the Composer job itself succeeds. |
| **Why** | Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment claims the window is shared with stg_scans, but stg_scans still uses 72 HOUR), so the mart is rebuilt with only ~96 minutes of raw.orders and the row_count_fct gate fails. |
| **What to change** | Code change: Restore the fct_shipments lookback filter from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR in sql/fct_shipments.sql, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and the downstream KPI rows. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback filter from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR in sql/fct_shipments.sql, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and the downstream KPI rows. [E8] [E12] [E15]

Why this fixes it: The mart is rebuilt from raw.orders with a 96-minute window, so only ~80 of the ~3459 orders in the last 96 hours reach the fact table and the row_count_fct gate fails every hour. Restoring the 96 HOUR window removes the truncation at its source; the perf intent of the commit (a shared window with stg_scans) was never achieved because stg_scans still uses 72 HOUR, so nothing is lost by reverting the clause. A corrected query does not repair rows already written, so the DAG must be re-run once afterwards.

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

- `sql/fct_shipments.sql`: Restore the 96-hour lookback that was in place before commit 3e23fb9445f2, and drop the comment that wrongly claims the window is shared with stg_scans (stg_scans uses 72 HOUR).

Confirm first:

- [ ] Confirm the Composer bucket copy of sql/fct_shipments.sql is the only place the 96 MINUTE filter is deployed (the repo HEAD matches the synced build 4471).
- [ ] Confirm with the dashboard owner that the three mart.delivery_kpis rows from the incident hours will be handled separately, since the DAG only appends.

### Steps for the engineer

1. Review the one-line revert in sql/fct_shipments.sql and merge it to main.
2. Wait for the dags/ and sql/ sync to the Composer environment bucket (the same sync step that carried the breaking change), and confirm the bucket copy of sql/fct_shipments.sql now contains INTERVAL 96 HOUR.
3. Trigger the shipment_marts DAG once (do not backfill the missed 10:15Z, 11:15Z and 12:15Z runs: the DAG is catchup=False and each run rebuilds the whole mart from raw.orders, so one run restores the full 96-hour window).
4. Confirm mart.fct_shipments row count is back near the pre-incident level (~3400-3500) and that the next scheduled row_count_fct check in ops.dq_results returns PASS.
5. Decide with the dashboard owner whether the three KPI rows already inserted into mart.delivery_kpis for the 10:00, 11:00 and 12:00 hours (shipments 48/65/78, on_time_rate 0.0) should be recomputed or annotated; the DAG only appends, so a re-run will not overwrite them.

### Impact of the change

mart.fct_shipments returns to holding the full 96-hour order window (~3459 rows instead of 83), the row_count_fct gate passes again, and eta-api and the On-Time Delivery dashboard read complete shipment data. Without the change the mart stays truncated and every hourly run keeps failing the gate.

Components touched: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 96-hour window scans more bytes than the 96-minute version, which was the stated reason for the change. | medium | This is the pre-incident behaviour and the cost the mart was designed around; if cost matters, do the parameterisation as a follow-up with the window value reviewed, not as part of this repair. |
| Re-running the DAG appends another mart.delivery_kpis row for the current hour and leaves the three bad rows from 10:00-12:00 in place. | high | Run the DAG exactly once, and have the dashboard owner decide whether the three incident-hour rows are recomputed or annotated. |
| The fix is merged but the Composer bucket sync does not pick it up, so the next hourly run still uses the 96-minute filter. | low | Verify the synced sql/fct_shipments.sql in the Composer bucket contains INTERVAL 96 HOUR before triggering the run. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments after the re-run | ~3400-3500 rows, in line with the 3459 orders in raw.orders over the last 96 hours, and updated_at equal to the re-run time |
| Latest row_count_fct entry in ops.dq_results | status PASS with observed close to the threshold (~3470), not 48/67/79 |
| SELECT COUNT(*) FROM mart.fct_shipments WHERE delivered_ts IS NOT NULL | non-zero, comparable to the 2380 delivered shipments seen in the 09:00 KPI row |
| Next scheduled shipment_marts run after release | completes with row_count_fct PASS and no new FAIL rows in ops.dq_results |

### Rollback

Revert the commit that restores INTERVAL 96 HOUR in sql/fct_shipments.sql and let the next sync and hourly run rebuild the mart; no data is destroyed by either version since the table is CREATE OR REPLACE.

Roll back when: The re-run produces a row_count_fct FAIL, or mart.fct_shipments row count stays below ~3000, or the job fails on bytes-scanned/quota limits after the wider window.

### Alternatives not chosen

- Keep the 96-minute window and lower the row_count_fct threshold: That hides the symptom: the mart would still be missing ~3400 shipments, which is wrong data for eta-api and the dashboard.
- Parameterise the window and set it to 72 HOUR to match stg_scans: It changes the mart's coverage beyond the incident and needs a product decision on how far back shipments must be visible; the smallest fix is to restore the value known to work.

### Later

- Code change: Make the lookback window a single parameterised value shared by sql/fct_shipments.sql and sql/stg_scans.sql (they currently use 96 HOUR and 72 HOUR), so a future perf change cannot silently desynchronise them.
- Code change: Add a check that fails the DAG when mart.delivery_kpis is written with a shipment count far below the 7-day median, since the row_count_fct gate only records a FAIL and does not stop the publish step.
- Data correction: Recompute or annotate the three mart.delivery_kpis rows written during the incident (10:00, 11:00, 12:00 hours) so the On-Time Delivery dashboard does not show a 0.0 on-time rate for those hours.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.rationale: 80; recommendation.rollback.when: 3000; recommendation.steps[3]: 3400; recommendation.validation[0].expected: 3400; recommendation.alternatives[0].why_not: 3400

## Root cause
Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment claims the window is shared with stg_scans, but stg_scans still uses 72 HOUR), so the mart is rebuilt with only ~96 minutes of raw.orders and the row_count_fct gate fails. [E8] [E6] [E12]

**Trigger:** commit 3e23fb9445f2 (PR #1187) merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E10] [E15]

## Detection
The alert reflects a genuine, still-active data defect: the tier-1 mart.fct_shipments is rebuilt each hour with only ~96 minutes of orders, the DQ gate fails on every run, and nobody has acted, so the wrong data persists and needs a code fix plus backfill. [E19] [E10] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since 10:29:10Z and the mart still holds only 83 rows against 3459 orders in the last 96 hours, so the truncated fact table is still what consumers read. [E19] [E15] [E15]

## Impact
mart.fct_shipments currently contains 83 rows instead of the ~3459 orders created in the last 96 hours, so every shipment older than 96 minutes is missing from the fact table; the DQ gate fails on each hourly run (10:15Z, 11:15Z, 12:15Z) and the tier-1 eta-api that reads the mart is exposed to incomplete shipment data. If unaddressed the truncation repeats every hour and the missing history is never restored without a backfill. [E15] [E15] [E13]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: mart.fct_shipments is a tier-1 table that feeds the tier-1 customer-facing cloudrun/eta-api, and it has been rebuilt with only ~96 minutes of orders on every hourly run since 10:29:10Z, so tier-1 data is wrong and stale beyond SLA with ongoing impact and no recovery in sight. [E13] [E19] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | A P4 notice that the eta-api managed certificate expires in 20 days with automatic renewal; it shares upstream components but has no causal link to the mart row-count collapse, which is explained by the SQL lookback change. |

## Causal chain
1. PR #1187 (commit 3e23fb9445f2) changes the fct_shipments lookback from 96 HOUR to 96 MINUTE while stg_scans keeps 72 HOUR, so the window is not actually shared. (2026-12-14T09:31:00Z) [E8] [E12]
2. The changed sql/ is synced to the Composer environment bucket, so the next scheduled run uses the 96-minute filter. (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z run rebuilds mart.fct_shipments with only ~96 minutes of raw.orders (48 rows) instead of ~3470, and the row_count_fct DQ check fails. (2026-12-14T10:29:10Z) [E19] [E4]
4. The failure repeats on every subsequent hourly run (67 then 79 rows) while raw.orders keeps receiving normal volume, so the mart stays truncated. (2026-12-14T12:28:11Z) [E19] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 (PR #1187) merged, changing the fct_shipments lookback unit from HOUR to MINUTE. | E6 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct check: 3465 rows observed against threshold 3471. | E19 |
| 2026-12-14T10:05:00Z | dags/ and sql/ synced to the Composer environment bucket, deploying the changed query. | E6 |
| 2026-12-14T10:29:10Z | First failing row_count_fct check: 48 rows observed against threshold 3470. | E19 |
| 2026-12-14T11:29:42Z | Second consecutive failure: 67 rows observed. | E4 |
| 2026-12-14T12:28:11Z | Third consecutive failure: 79 rows observed; mart.fct_shipments holds 83 rows while raw.orders has 3459 in 96h. | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and failing the row_count_fct gate.. The diff and HEAD file show INTERVAL 96 MINUTE, the first failure follows the 10:05Z sync, and the mart row count (83) matches the 96-minute input volume (88) rather than the 96-hour volume (3459). [E8] [E15] [E19]
- **REFUTED**: Upstream ingestion (datastream/orders-cdc, dataflow/scan-stream, raw.orders) stopped or slowed, so the mart legitimately has few rows.. raw.orders holds 3459 rows in the last 96 hours and 880 in the last 24 hours, and no pipeline run failed; the input is normal, so the shortfall is produced by the query. [E15] [E5]
- **REFUTED**: The DQ threshold or check logic was misconfigured, producing a false failure while the mart is fine.. The threshold stayed near 3470 throughout and the observed value collapsed from 3465 to 48 in one run, matching the mart's actual 83 rows, so the check is reporting a real shortfall. [E19] [E15]
- **REFUTED**: A BigQuery/platform outage or reservation capacity problem truncated the mart build.. No provider status incidents overlap the window, no pipeline run failed, and the shortfall is exactly explained by the 96-minute filter in the deployed SQL. [E7] [E10]

## Confidence and gaps
The changed clause, the deployment time, the first failing run and the measured row counts all line up and reproduce the size and direction of the error; the only unverified element is the extent of downstream customer impact on eta-api, which is inferred from topology because no eta-api logs were available.

Missing evidence:
- eta-api request/error logs for the window were empty (0 entries for the component), so customer-facing impact is inferred from topology rather than observed; querying eta-api access logs or its BigQuery reads would confirm it.
- No direct measurement of how long mart.fct_shipments has been truncated for downstream readers beyond the hourly DQ rows; a consumer-side freshness check would quantify SLA breach.

Playbooks used: application_code_defect, data_pipeline, other, gcp_service, sql_transformation

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=67.0 threshold=3469
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:30:10Z', 'limit': 12})
  > 0 task instances in [2026-12-13T22:30:10Z, 2026-12-14T12:35:00Z]
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E10** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E12** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > WHERE event_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 72 HOUR)
- **E13** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E15** (query_warehouse {'sql': "SELECT 'fct_shipments' AS tbl, COUNT(*) AS rows, CAST(MIN(updated_at) AS VARCHAR) AS min_upd, CAST(MAX(updated_at) AS VARCHAR) AS max_upd FROM mart.fct_shipments\nUNION ALL SELECT 'raw_orders_24h', COUNT(*), NULL, NULL FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13 12:00:00'\nUNION ALL SELECT 'raw_orders_last96min', COUNT(*), NULL, NULL FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 MINUTE\nUNION ALL SELECT 'raw_orders_last96h', COUNT(*), NULL, NULL FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 HOUR"})
  > raw_orders_last96h | 3459 | None | None
  > fct_shipments | 83 | 2026-12-14 12:24:40 | 2026-12-14 12:24:40
  > raw_orders_last96min | 88 | None | None
- **E19** (query_warehouse {'sql': "SELECT CAST(run_ts AS VARCHAR) AS run_ts, status, observed, threshold, dag_run_id\nFROM ops.dq_results\nWHERE check_name = 'row_count_fct' AND run_ts >= TIMESTAMP '2026-12-13 12:00:00'\nORDER BY run_ts", 'max_rows': 40})
  > 2026-12-14 10:29:10 | FAIL | 48.0 | 3470.0 | scheduled__2026-12-14T10:15:00Z
  > 2026-12-14 12:28:11 | FAIL | 79.0 | 3466.0 | scheduled__2026-12-14T12:15:00Z
  > 2026-12-14 09:30:13 | PASS | 3465.0 | 3471.0 | scheduled__2026-12-14T09:15:00Z

## Usage
LLM calls: 11, input tokens: 125189, output tokens: 11351, tool calls: 26 (triage 8), wall time: 49.7s.
