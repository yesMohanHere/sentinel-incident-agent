# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data quality check row_count_fct on mart.fct_shipments failed: the mart's row count collapsed from ~3465 to 48/67/79 against a threshold of ~3470 (7-day median +/-30%), while the hourly shipment_marts runs themselves all report success. |
| **Why** | Commit 3e23fb9445f2 in sql/fct_shipments.sql changed the shipment lookback from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says 'lookback window (hours)'), so every hourly rebuild of mart.fct_shipments now keeps only ~96 minutes of orders, collapsing the row count and failing the row_count_fct gate. |
| **What to change** | Code change: Revert commit 3e23fb9445f2 in sql/fct_shipments.sql: restore the shipment lookback from INTERVAL 96 MINUTE to INTERVAL 96 HOUR (and drop the incorrect comment), then re-sync to Composer and rebuild mart.fct_shipments. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.86) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Revert commit 3e23fb9445f2 in sql/fct_shipments.sql: restore the shipment lookback from INTERVAL 96 MINUTE to INTERVAL 96 HOUR (and drop the incorrect comment), then re-sync to Composer and rebuild mart.fct_shipments. [E8] [E8] [E21]

Why this fixes it: The only change to sql/fct_shipments.sql since the initial import replaced INTERVAL 96 HOUR with INTERVAL 96 MINUTE, so every hourly CREATE OR REPLACE rebuild of mart.fct_shipments now keeps ~96 minutes of orders instead of 96 hours. That is exactly why the row count fell from 3465 (PASS at 09:30Z) to 48/67/79 (FAIL) immediately after the 10:05Z sync, while raw.orders still holds the full history. Restoring the hour unit removes the cause; the commit's stated purpose (cutting bytes scanned) was never implemented — nothing was parameterised — so there is no purpose to preserve.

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

- `sql/fct_shipments.sql`: Restore the 96-hour lookback that was in place before commit 3e23fb9445f2, and remove the comment added by that commit: it describes a window in hours while the code used minutes, and it claims the window is shared with stg_scans, which actually uses INTERVAL 72 HOUR.

Confirm first:

- [ ] Confirm the Composer bucket copy of sql/fct_shipments.sql is the only place the 96-minute window is applied (repo_grep found no other INTERVAL 96 or lookback reference).
- [ ] Confirm no other consumer depends on the 96-minute window introduced by commit 3e23fb9445f2; the commit message describes a bytes-scanned optimisation that was never implemented.

### Steps for the engineer

1. Review the one-hunk revert of sql/fct_shipments.sql and merge it; confirm the file now contains only the INTERVAL 96 HOUR line with no lookback comment.
2. Run the same dags/ and sql/ sync to the Composer environment bucket that build 4471 performed, and confirm the bucket copy of sql/fct_shipments.sql shows INTERVAL 96 HOUR before the next scheduled shipment_marts run.
3. Trigger exactly one shipment_marts run (or let the next scheduled 15-minute-past-the-hour run go). It rebuilds mart.fct_shipments via CREATE OR REPLACE, appends one mart.delivery_kpis row, re-runs dq_checks and refreshes mart.delivery_kpis_latest. Do not run it twice in the same hour: agg_delivery_kpis is an INSERT INTO, so a second run appends a duplicate kpi_hour row.
4. Repair the three KPI rows already written from the truncated mart (mart.delivery_kpis for the 10:00, 11:00 and 12:00 UTC hours on 2026-12-14, computed from 48/67/79-row marts). They cannot be recomputed from mart.fct_shipments because it is overwritten hourly: recompute those three hours from raw.orders joined to staging.stg_scans with the 96-hour lookback, compare the results with the existing rows, and only then replace them; if you choose not to backfill, mark those three rows as known-wrong so the dashboard series is annotated.
5. Confirm the next ops.dq_results row for row_count_fct on mart.fct_shipments is PASS with observed close to the threshold, and that mart.delivery_kpis_latest shows a shipments count in the thousands.

### Impact of the change

mart.fct_shipments returns to ~3460 rows covering 96 hours instead of 83 rows covering ~96 minutes, so the tier-1 eta-api and other consumers stop seeing missing shipments older than ~96 minutes, and the row_count_fct gate passes again. mart.delivery_kpis gets a correct new hourly row and the three bad rows are repaired. The cost of not acting is a permanently truncated tier-1 mart, since each hourly CREATE OR REPLACE re-applies the 96-minute window.

Components touched: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The fix is merged but the Composer bucket is not re-synced, so the next hourly run still applies INTERVAL 96 MINUTE and the mart stays truncated. | medium | Check the bucket copy of sql/fct_shipments.sql for INTERVAL 96 HOUR before the next scheduled run, and confirm the run's dq_results row is PASS. |
| A second shipment_marts run in the same hour appends a duplicate mart.delivery_kpis row because agg_delivery_kpis uses INSERT INTO. | medium | Run the DAG once per hour only; if a duplicate kpi_hour appears, remove the extra row before publishing. |
| The three KPI rows for the 10:00, 11:00 and 12:00 UTC hours remain wrong in mart.delivery_kpis and keep skewing the On-Time Delivery dashboard history. | high | Recompute them from raw.orders and staging.stg_scans with the 96-hour lookback and replace them after comparing, or annotate them as known-wrong. |
| The post-fix row count is still far from ~3460, meaning the lookback was not the whole cause. | low | Stop after one run and escalate rather than re-running in a loop. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments after the first post-fix run | ~3460 rows (was 83), with MAX(updated_at) from the new run |
| Latest ops.dq_results row for check_name = 'row_count_fct' on mart.fct_shipments | status PASS with observed within 30% of the ~3470 threshold |
| SELECT shipments FROM mart.delivery_kpis_latest | a count in the thousands, not ~80 |
| Composer bucket copy of sql/fct_shipments.sql | contains INTERVAL 96 HOUR and no lookback comment |

### Rollback

Re-apply the one-line change back to INTERVAL 96 MINUTE in sql/fct_shipments.sql and re-sync to the Composer bucket; no data is lost either way because raw.orders retains the full history.

Roll back when: The first post-fix shipment_marts run still leaves mart.fct_shipments far from ~3460 rows or row_count_fct still FAILs, indicating the lookback was not the whole cause.

### Alternatives not chosen

- Raise or disable the row_count_fct threshold so the gate stops failing: That hides the symptom: the mart would still hold only ~96 minutes of shipments and downstream consumers would still see missing data.
- Keep INTERVAL 96 MINUTE and add a separate backfill job to repopulate the mart: The hourly rebuild would truncate the table again on the next run; the unit in the model is the defect.
- Re-run the DAG repeatedly until the count recovers: Each run re-applies the 96-minute window and appends another KPI row, so the count cannot recover and the KPI history gets worse.

### Later

- Code change: Make the dq_checks task fail (and block publish_kpis) when a gate such as row_count_fct fails; today the task reports success and the truncated mart was published for three consecutive hours.
- Code change: If cutting bytes scanned is a real goal, implement it properly (partition/cluster raw.orders on created_ts, or a lookback parameter whose name carries its unit) and add a test asserting the rendered SQL contains the intended interval unit.
- Code change: Fix the lookback comment convention: stg_scans uses 72 hours and fct_shipments 96 hours, so they are not shared; document each window where it is defined.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 3460; recommendation.rollback.when: 3460; recommendation.risks[3].risk: 3460; recommendation.validation[0].expected: 3460; recommendation.validation[2].expected: 80

## Root cause
Commit 3e23fb9445f2 in sql/fct_shipments.sql changed the shipment lookback from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says 'lookback window (hours)'), so every hourly rebuild of mart.fct_shipments now keeps only ~96 minutes of orders, collapsing the row count and failing the row_count_fct gate. [E8] [E8] [E10]

**Trigger:** commit 3e23fb9445f2 (perf(fct_shipments): parameterise lookback window to cut bytes scanned), synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E9] [E11] [E21]

## Detection
The DQ gate failure is not a blip or a monitoring artefact: the mart row count dropped from 3465 to 48 at the first run after the 10:05Z DAG sync and has stayed at ~1-2% of the 7-day median for three runs, with no recovery and no one acting. The truncated tier-1 table is what downstream consumers read. [E21] [E21] [E15]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The row_count_fct gate has failed on three consecutive hourly runs (10:29Z, 11:29Z, 12:28Z) and mart.fct_shipments still holds only 83 rows, all rebuilt at 12:24:40Z, so the tier-1 mart remains truncated for its downstream consumer. [E21] [E11] [E4]

## Impact
mart.fct_shipments has contained only ~96 minutes of shipments since the 10:15Z run (83 rows vs ~3460 expected), so any consumer — including the tier-1 eta-api — sees missing shipments for everything older than ~96 minutes. Because the model is CREATE OR REPLACE TABLE, each hourly run overwrites the table and the truncation persists; raw.orders still retains the full history (min created_ts 2026-12-06, 3459 orders in the last 96h), so the data is recoverable by reverting the unit and re-running. [E11] [E20] [E13]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: A tier-1 mart (mart.fct_shipments) is broken: it has held only ~96 minutes of shipments instead of 96 hours since the 10:15Z run, and the DQ gate has failed three runs in a row with no recovery. The table is consumed by the tier-1, customer-facing cloudrun/eta-api, so external impact is limited but real; the SLA is breached for the mart and at risk for the API. [E13] [E21] [E11]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | Cloud Run eta-api managed certificate expiry notice (20 days, auto-renew, P4) is a routine lifecycle warning with no causal link to the mart row-count collapse; it only shares upstream components. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE while the comment still describes a window in hours. (2026-12-14T09:31:00Z) [E8] [E9]
2. The DAG/SQL sync pushes the changed model to the Composer environment bucket. (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z shipment_marts run rebuilds mart.fct_shipments with only ~96 minutes of orders; the table drops to 48 rows. (2026-12-14T10:29:10Z) [E21] [E11]
4. The row_count_fct DQ gate (row count within 30% of 7-day median) fails and the alert fires; the dq_checks task still reports success so the truncated mart is published. (2026-12-14T10:30:10Z) [E1] [E14] [E15]
5. The failure repeats on the 11:15Z and 12:15Z runs (67 and 79 rows) because each CREATE OR REPLACE rebuild re-applies the 96-minute window. (2026-12-14T12:28:11Z) [E21] [E21]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged: fct_shipments lookback changed from 96 HOUR to 96 MINUTE | E6 |
| 2026-12-14T10:05:00Z | DAG and SQL synced to the Composer environment bucket, deploying the changed model | E6 |
| 2026-12-14T10:29:10Z | First failing DQ check: row_count_fct observed 48 vs threshold 3470 | E21 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fired on dq_check_status{check_name=row_count_fct} | E1 |
| 2026-12-14T11:29:42Z | Second consecutive failure: observed 67 vs threshold 3469 | E21 |
| 2026-12-14T12:28:11Z | Third consecutive failure: observed 79 vs threshold 3466; mart still holds 83 rows rebuilt at 12:24:40Z | E21 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, so the mart now holds only ~96 minutes of shipments and the row_count_fct gate fails.. The diff shows the unit change, HEAD still contains INTERVAL 96 MINUTE, the DQ gate passed at 3465 rows at 09:30Z and failed at 48 rows on the first run after the 10:05Z sync, and the mart now holds 83 rows matching the ~88 raw orders in the last 96 minutes. [E8] [E21] [E11]
- **REFUTED**: Upstream ingestion (scan-stream hot key, orders CDC) slowed or stopped, so fewer shipments legitimately arrived.. raw.orders receives 15-51 orders every hour through the window with no gap, and 3459 orders exist in the last 96 hours, so supply is healthy; the hot-key warning is a throughput note, not a stop. [E12] [E20] [E4]
- **REFUTED**: The DQ check or its threshold was mis-set, making the failure a monitoring artefact.. The check definition is unchanged (row count within 30% of 7-day median) and the threshold stayed ~3470 while the observed value fell from 3465 to 48; the mart really is truncated. [E14] [E21]
- **REFUTED**: A GCP/BigQuery platform or capacity problem produced partial mart builds.. No status-page incidents overlap the window, all shipment_marts tasks including dq_checks report success, and the row count matches exactly the 96-minute window in the SQL, not a partial load. [E7] [E15]

## Confidence and gaps
The diff, the HEAD file, the DQ history (PASS 3465 at 09:30Z then FAIL 48 at 10:29Z right after the 10:05Z sync), the 83-row mart and the 88 raw orders in the last 96 minutes all agree on the mechanism and timing; upstream volume and provider status rule out the alternatives.

Missing evidence:
- No eta-api logs were returned for the window, so the exact customer-facing effect of the truncated mart is inferred from topology rather than measured.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 3460

Playbooks used: application_code_defect, data_pipeline, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E9** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > -- lookback window (hours) shared with stg_scans
- **E10** (repo_grep {'pattern': 'INTERVAL 96|lookback'})
  > HEAD:sql/fct_shipments.sql:29:WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E11** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, COUNT(*) AS rows, MIN(updated_at) AS min_upd, MAX(updated_at) AS max_upd FROM mart.fct_shipments\nUNION ALL SELECT 'raw.orders_24h', COUNT(*), NULL, NULL FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13 12:35:00'\nUNION ALL SELECT 'raw.orders_96min', COUNT(*), NULL, NULL FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 10:59:00'"})
  > mart.fct_shipments | 83 | 2026-12-14 12:24:40 | 2026-12-14 12:24:40
  > raw.orders_96min | 88 | None | None
- **E12** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', created_ts) AS hr, COUNT(*) AS orders FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 51
- **E13** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E14** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'task_id': 'dq_checks', 'start': '2026-12-14T00:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 13
- **E20** (query_warehouse {'sql': "SELECT MIN(created_ts) AS min_order_ts, MAX(created_ts) AS max_order_ts, COUNT(*) AS total_orders,\n       COUNT(*) FILTER (WHERE created_ts >= TIMESTAMP '2026-12-10 12:35:00') AS orders_in_96h\nFROM raw.orders"})
  > 2026-12-06 12:37:32 | 2026-12-14 12:34:37 | 6889 | 3459
- **E21** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id\nFROM ops.dq_results\nWHERE check_name = 'row_count_fct' AND run_ts >= TIMESTAMP '2026-12-14 06:00:00'\nORDER BY run_ts"})
  > 2026-12-14 10:29:10 | row_count_fct | mart.fct_shipments | FAIL | 48.0 | 3470.0
  > 2026-12-14 09:30:13 | row_count_fct | mart.fct_shipments | PASS | 3465.0 | 3471.0
  > 2026-12-14 12:28:11 | row_count_fct | mart.fct_shipments | FAIL | 79.0 | 3466.0
  > 2026-12-14 11:29:42 | row_count_fct | mart.fct_shipments | FAIL | 67.0 | 3469.0
  > 2026-12-14 08:28:16 | row_count_fct | mart.fct_shipments | PASS | 3449.0 | 3474.0

## Usage
LLM calls: 13, input tokens: 154199, output tokens: 14485, tool calls: 26 (triage 8), wall time: 75.9s.
