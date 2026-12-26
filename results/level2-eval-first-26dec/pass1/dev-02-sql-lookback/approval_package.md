# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality check row_count_fct on mart.fct_shipments fails: the mart row count collapsed from ~3465 to 48, then 67, then 79 rows, far below the ~3470 threshold, on the 10:15Z, 11:15Z and 12:15Z scheduled runs. |
| **Why** | Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE, so the full-refresh mart now keeps only the last 96 minutes of shipments and the row_count_fct gate fails. |
| **What to change** | Code change: Restore the fct_shipments lookback filter in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR (and drop the now-wrong comment), then run the shipment_marts DAG once after the Composer sync so the mart and its downstream tables are rebuilt from the intact raw data. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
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

Restore the fct_shipments lookback filter in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR (and drop the now-wrong comment), then run the shipment_marts DAG once after the Composer sync so the mart and its downstream tables are rebuilt from the intact raw data. [E9] [E16] [E17]

Why this fixes it: The mart is a CREATE OR REPLACE full refresh, so the changed unit in the WHERE clause is the only thing that truncated it: every hourly run since the 10:05Z sync has rebuilt mart.fct_shipments from just the last 96 minutes of raw.orders, which is why row_count_fct observed 48, 67 and 79 rows against a ~3470 threshold while raw.orders is intact. The commit's stated purpose (parameterising the window) was never implemented, so restoring the last value known to work removes the cause without losing any intended change. A corrected query does not repair rows already written, so one full DAG run after the sync rebuilds fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis in dependency order.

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

- `sql/fct_shipments.sql`: Restore the 96-hour lookback that was in place before commit 3e23fb9445f2. The comment is removed because it is wrong on both counts: the clause was minutes, and stg_scans.sql uses INTERVAL 72 HOUR, not a shared window.

Confirm first:

- [ ] Confirm the Composer DAG sync for the fix commit has completed before triggering the re-run, so the DAG includes the corrected sql/fct_shipments.sql.
- [ ] Confirm no other file in the repo sets a 96-minute lookback (repo_grep for INTERVAL 96 returns only sql/fct_shipments.sql).

### Steps for the engineer

1. Review the one-line change to sql/fct_shipments.sql and confirm no other file in the repo references the 96-minute window (repo_grep for INTERVAL 96 returns only this file).
2. Merge the fix to main and let the Composer DAG sync (cloudbuild, as in build 4471) push sql/ to the environment bucket; confirm the sync completed before re-running, because the DAG includes sql/ from the bucket.
3. Trigger one run of the shipment_marts DAG (manual run, or clear and re-run the latest scheduled run). Do not re-run before the sync: the old file would rebuild the truncated mart again.
4. Let the run proceed through stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis; all are CREATE OR REPLACE full refreshes, so this single run rebuilds the mart and the downstream KPI tables and view that were also overwritten with truncated data.
5. Verify the rebuilt mart and the DQ result (see validation), and confirm no consumer outside this DAG (Looker extracts, exports) copied mart.fct_shipments or mart.delivery_kpis between the first failing run and the rebuild; if one did, have it re-read the rebuilt tables.

### Impact of the change

mart.fct_shipments returns to ~3465 rows spanning ~96 hours instead of 83 rows over ~96 minutes, and mart.delivery_kpis / mart.delivery_kpis_latest (read by eta-api and Looker) are recomputed from complete data on the same run. Until this lands, every hourly run keeps overwriting the tier-1 mart with a truncated window and the row_count_fct gate keeps failing.

Components touched: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The re-run is triggered before the Composer sync lands, so the DAG still includes the 96-minute SQL and rebuilds the truncated mart again. | medium | Confirm the cloudbuild sync of sql/ to the Composer bucket completed for the fix commit before triggering the run; check the run's bq_job_id and the resulting row count. |
| The rebuilt mart differs from the last good run for reasons other than the lookback (e.g. late-arriving raw.orders), making the row count hard to judge. | low | Compare against the 09:15Z run (3465 rows, threshold 3471) and the 7-day median rather than an exact number; investigate only if the span is not ~96 hours or the count is far outside that band. |
| A consumer outside this DAG copied mart.fct_shipments or mart.delivery_kpis while it held 48-83 rows and keeps serving that copy. | low | Check Looker extracts and any exports for snapshots taken between the first failing run and the rebuild, and have them re-read the rebuilt tables. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT run_ts, status, observed, threshold FROM ops.dq_results WHERE check_name='row_count_fct' ORDER BY run_ts DESC LIMIT 3 | Newest row is PASS with observed near 3465 and threshold near 3470, replacing the FAIL rows at 48, 67 and 79. |
| SELECT COUNT(*), MIN(first_scan_ts), MAX(first_scan_ts) FROM mart.fct_shipments | Count ~3465 (within a few percent of the 09:15Z run) and a span of roughly 96 hours, not ~96 minutes. |
| SELECT * FROM mart.delivery_kpis_latest | kpi_hour advances past the last good run and volumes return to pre-incident magnitude. |
| Compare rebuilt mart.fct_shipments row count against raw.orders for the same 96-hour window | Counts agree within the join fan-out expected from scans and customs_manifest. |

### Rollback

Revert the sql/fct_shipments.sql change on main and let the Composer sync push it, then re-run the shipment_marts DAG once to restore the previous state; escalate to data-eng rather than re-running repeatedly.

Roll back when: The re-run still fails row_count_fct, or the rebuilt count is not within a few percent of the 09:15Z value / 7-day median, or the mart span is not ~96 hours.

### Alternatives not chosen

- Revert commit 3e23fb9445f2 wholesale via git revert: It touches only this one clause, so reverting the commit is equivalent to the single-line edit; the edit is smaller and keeps the review focused on the lookback unit.
- Raise or lower the row_count_fct threshold so the gate passes: The gate is correctly detecting that ~96 hours of shipment history is missing; changing the threshold hides wrong data instead of restoring it.
- Manually insert the missing rows into mart.fct_shipments: The mart is a full refresh from raw.orders and raw.scan_events; a re-run rebuilds it correctly and repeatably, and manual row edits would be overwritten by the next hourly run.

### Later

- Code change: Make the DQ gate fail the task (or make publish_kpis conditional on it): dq_checks currently reports success even when row_count_fct returns FAIL, so publish_kpis published KPIs computed from 48-83 rows.
- Code change: If the bytes-scanned reduction is still wanted, implement the lookback as a real parameter with a test asserting the window unit, instead of editing the literal.
- Code change: Add a DQ check on the mart's MIN(first_scan_ts) span (expected ~96 hours) so a truncated lookback is caught even when row count happens to pass.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Commit 3e23fb9445f2 changed the lookback filter in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE, so the full-refresh mart now keeps only the last 96 minutes of shipments and the row_count_fct gate fails. [E8] [E18] [E6]

**Trigger:** commit 3e23fb9445f2 merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E9] [E17] [E16]

## Detection
The row_count_fct gate is still failing at the investigation clock, the tier-1 mart is being rewritten each hour with only ~96 minutes of shipments, and raw data is intact so a corrected re-run is needed to restore the missing history. [E16] [E17] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since 10:29Z and the mart currently holds only 83 rows covering roughly 96 minutes, so tier-1 shipment data is still missing where consumers read it. [E16] [E17] [E4]

## Impact
mart.fct_shipments currently contains 83 rows spanning only 2026-12-14 11:45:25 to 12:14:22 instead of ~3465 rows over a 96-hour window; every hourly run overwrites the mart with the same truncated window, so ~96 hours of shipment history is absent for consumers including the tier-1 ETA API. Raw orders and scans are intact (6889 rows in raw.orders with normal hourly volume), so a corrected re-run restores the mart. [E17] [E14] [E15]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: Tier-1 mart.fct_shipments is wrong (only ~96 minutes of shipments instead of ~96 hours) and its tier-1 downstream consumer cloudrun/eta-api reads it, so the DQ gate is breached and external impact is limited but real; raw data is intact so recovery is a re-run, not data loss. [E19] [E16] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days left, renewal automatic) is a routine P4 notice with no causal link to the fct_shipments row-count collapse. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (comment still says hours). (2026-12-14T09:31:00Z) [E9] [E6]
2. The DAG sync at 10:05Z pushes the changed sql/ to the Composer environment bucket, so the next scheduled run uses the new filter. (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z run rebuilds mart.fct_shipments with only ~96 minutes of orders: 48 rows instead of ~3465. (2026-12-14T10:29:10Z) [E16] [E4]
4. The row_count_fct DQ gate fails and the alert fires; subsequent hourly runs repeat the failure (67, 79 rows) and the mart still holds only 83 rows. (2026-12-14T10:30:10Z) [E1] [E16] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:30:13Z | Last passing row_count_fct check: 3465 rows in mart.fct_shipments (09:15Z run). | E16 |
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged, changing the lookback to INTERVAL 96 MINUTE. | E6 |
| 2026-12-14T10:05:00Z | Composer DAG/sql sync deploys the changed model. | E6 |
| 2026-12-14T10:29:10Z | First failing run: row_count_fct observed 48 rows vs threshold 3470. | E4 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires. | E1 |
| 2026-12-14T12:28:11Z | Third consecutive failure: 79 rows vs threshold 3466; mart still holds 83 rows covering 11:45:25-12:14:22. | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and failing the row_count_fct gate.. The diff shows the unit change, the first failure is the first run after the 10:05Z sync, and the mart's 83 rows span only ~96 minutes while raw.orders volume is normal. [E9] [E16] [E17]
- **REFUTED**: Upstream ingestion (datastream CDC / dataflow scan-stream) stopped delivering, so the mart legitimately has few rows.. raw.orders holds 6889 rows with normal hourly volume (35-51 per hour) across the onset, and no pipeline runs failed. [E14] [E15] [E5]
- **REFUTED**: The DQ check definition or threshold is wrong / monitoring artefact while the mart is fine.. The check definition is unchanged and the mart itself contains only 83 rows spanning ~96 minutes, so the low count is real. [E10] [E17]
- **REFUTED**: Cloud provider or vendor degradation (BigQuery/Dataflow/Datastream) caused the low row count.. No status-page incidents overlap the window and the failure begins exactly with our own deployed SQL change. [E7] [E6]

## Confidence and gaps
The diff, the deployment time, the first failing run and the mart's 96-minute span all line up, and upstream volume, DQ definition and provider status were checked and excluded.

Missing evidence:
- No direct measurement of cloudrun/eta-api responses or user-facing ETA errors, so the external blast radius is inferred from topology rather than observed.

Playbooks used: application_code_defect, data_pipeline, sql_transformation, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Investigation clock (now): 2026-12-14T12:35:00Z
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:30:10Z', 'limit': 12})
  > 0 task instances in [2026-12-13T22:30:10Z, 2026-12-14T12:35:00Z]
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > 2026-12-14T09:31:00Z [commit_merged] repo/data-platform
  > 2026-12-14T10:05:00Z [composer_dags_sync] composer/shipment_marts
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E9** (repo_show {'commit': '3e23fb9445f2', 'path': 'sql/'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E10** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
- **E14** (describe_table {'table': 'raw.orders'})
  > raw.orders: 6889 rows
- **E15** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', created_ts) AS hr, COUNT(*) AS n FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13 12:00:00' GROUP BY 1 ORDER BY 1 DESC LIMIT 30", 'max_rows': 40})
  > 2026-12-14 10:00:00 | 40
- **E16** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE check_name = 'row_count_fct' ORDER BY 1 DESC LIMIT 20", 'max_rows': 25})
  > 2026-12-14 10:29:10 | row_count_fct | mart.fct_shipments | FAIL | 48.0 | 3470.0
  > 2026-12-14 12:28:11 | row_count_fct | mart.fct_shipments | FAIL | 79.0 | 3466.0
  > 2026-12-14 09:30:13 | row_count_fct | mart.fct_shipments | PASS | 3465.0 | 3471.0
- **E17** (query_warehouse {'sql': 'SELECT COUNT(*) n, MIN(first_scan_ts) min_scan, MAX(first_scan_ts) max_scan, MIN(updated_at) min_upd, MAX(updated_at) max_upd FROM mart.fct_shipments', 'max_rows': 5})
  > 83 | 2026-12-14 11:45:25 | 2026-12-14 12:14:22
  > 2026-12-14 12:24:40 | 2026-12-14 12:24:40
- **E18** (repo_grep {'pattern': 'INTERVAL 96|lookback'})
  > -- lookback window (hours) shared with stg_scans
- **E19** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)

## Usage
LLM calls: 13, input tokens: 142333, output tokens: 12785, tool calls: 25 (triage 8), wall time: 55.1s.
