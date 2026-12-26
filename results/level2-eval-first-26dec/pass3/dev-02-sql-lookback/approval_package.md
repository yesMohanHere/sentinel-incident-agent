# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data quality check row_count_fct on mart.fct_shipments fails (observed 48-79 rows against a threshold of ~3,470), and mart.delivery_kpis shows shipments collapsing from ~3,464 to 48 with delivered=0 and on_time_rate=0.0 from the 10:00Z hour onward, while all DAG tasks still report success. |
| **Why** | Commit 3e23fb9445f2 in sql/fct_shipments.sql replaced the 96 HOUR lookback with INTERVAL 96 MINUTE (the comment still says 'hours'), so the fact table only keeps shipments created in the last 96 minutes; the DAG was synced to Composer at 10:05Z and the 10:15Z run produced the truncated mart. |
| **What to change** | Code change: Restore the fct_shipments lookback in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, then re-run shipment_marts and replace the truncated mart.delivery_kpis rows for the affected hours. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, then re-run shipment_marts and replace the truncated mart.delivery_kpis rows for the affected hours. [E8] [E8] [E4]

Why this fixes it: Commit 3e23fb9445f2 changed the filter to INTERVAL 96 MINUTE while the comment still says hours and no parameter was actually introduced, so the only effect was to shrink the window to 96 minutes. Restoring the previous 96 HOUR value removes the root cause; the next run rebuilds mart.fct_shipments (CREATE OR REPLACE) and the DQ gate row_count_fct passes again. Because agg_delivery_kpis is INSERT INTO keyed by kpi_hour, the already-written bad KPI rows must be replaced separately.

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

- `sql/fct_shipments.sql`: Restore the 96 HOUR lookback that was in place before commit 3e23fb9445f2. The commit's stated purpose (parameterising the window) was never implemented and stg_scans.sql still uses 72 HOUR, so the comment is also removed rather than left inaccurate.

Confirm first:

- [ ] Confirm the Composer environment is running the SQL from commit 3e23fb9445f2 (the 10:05Z sync) and that no other change touched sql/fct_shipments.sql or sql/stg_scans.sql since.
- [ ] Confirm the affected kpi_hour values in mart.delivery_kpis are only those written after the 10:05Z sync before replacing them.

### Steps for the engineer

1. Review the one-line change in sql/fct_shipments.sql and merge it to main.
2. Let the normal dags/ and sql/ sync to the Composer environment bucket publish the fixed SQL (no DAG edit is needed; dags/shipment_marts.py includes sql/ from the repo).
3. Re-run the shipment_marts DAG (or wait for the next hourly run) so stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks execute with the 96 HOUR window; confirm mart.fct_shipments is back to roughly 3,400 rows and row_count_fct passes.
4. Before replacing anything, recompute the KPI aggregate over the rebuilt mart.fct_shipments for kpi_hour 10:00, 11:00 and 12:00 and check the figures are in line with the 09:00 baseline (3464 shipments, 2380 delivered, on_time_rate 0.887).
5. Replace the affected rows in mart.delivery_kpis: delete the rows for those kpi_hour values and re-insert the same aggregate query as sql/agg_delivery_kpis.sql evaluated over the rebuilt mart.fct_shipments, labelled with each affected kpi_hour. mart.delivery_kpis_latest is a view and needs no rebuild.
6. Confirm eta-api and the On-Time Delivery dashboard serve the corrected values on their next read, and that ops.dq_results records a passing row_count_fct on the next run.

### Impact of the change

mart.fct_shipments returns to the 96-hour window (~3,400 rows instead of 83) and mart.delivery_kpis for 10:00-12:00Z is corrected from 48/65/78 shipments with delivered=0 and on_time_rate=0.0 back to roughly the 09:00 baseline. eta-api and the On-Time Delivery dashboard stop serving wrong KPIs and the row_count_fct DQ gate passes again. Without the fix every hourly run keeps overwriting the marts with the same truncated data.

Components touched: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The recomputed 10:00-12:00 KPI rows are a reconstruction from the rebuilt fact table, not the exact state at those hours, because fct_shipments only holds 96 hours of orders. | medium | Compare the recomputed figures against the 09:00 baseline (3464 shipments, 2380 delivered, 0.887 on_time_rate) before replacing, and tell the dashboard consumers the hours were backfilled. |
| Re-running shipment_marts while the old SQL is still synced to Composer would overwrite the marts with truncated data again. | low | Confirm the sync of the fixed sql/fct_shipments.sql has completed before triggering the run. |
| The delete-and-reinsert on mart.delivery_kpis could remove rows for hours that were correct if the kpi_hour range is chosen too wide. | low | Restrict the replacement to the kpi_hour values written after the 10:05Z sync (10:00, 11:00, 12:00 and any later hour up to the fix) and check the row count before and after. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT count(*) FROM mart.fct_shipments after the re-run | roughly 3,400 rows, within 30% of the 7-day median, instead of 83 |
| row_count_fct result in ops.dq_results and the shipment_marts dq_checks log line on the next run | PASS, no 'DQ check row_count_fct on mart.fct_shipments FAILED' warning |
| SELECT kpi_hour, shipments, delivered, on_time_rate FROM mart.delivery_kpis WHERE kpi_hour >= 2026-12-14 10:00:00 | shipments around 3,400, delivered around 2,380, on_time_rate around 0.88, matching the 09:00 baseline rather than 48/0/0.0 |
| mart.delivery_kpis_latest and the eta-api / On-Time Delivery dashboard response | latest snapshot reflects the corrected shipment counts and on_time_rate |

### Rollback

Revert the one-line change in sql/fct_shipments.sql to the previous text and let the normal sync republish it; the KPI rows replaced in mart.delivery_kpis can be restored from the values captured before the replacement.

Roll back when: The re-run still leaves mart.fct_shipments far below the 7-day median or row_count_fct still fails, or the recomputed KPI rows diverge sharply from the 09:00 baseline.

### Alternatives not chosen

- Raise or lower the row_count_fct threshold so the DQ gate stops failing: The data is wrong, not the threshold; the marts would still hold only 96 minutes of shipments.
- Only re-run the DAG without changing the SQL: The 96 MINUTE filter is still in the synced SQL, so every run reproduces the truncated fact table.
- Implement the intended parameterised lookback now: That is a larger change than the incident needs; the commit never implemented a parameter and nothing depends on it, so restoring the known-good 96 HOUR value is the smallest fix.

### Later

- Code change: Make the DQ gate actually fail the task or block publish_kpis: today dq_checks only logs a WARNING and every task reports success, which is why wrong KPIs were published for three hours.
- Code change: Add a CI test asserting the lookback unit in sql/fct_shipments.sql and that it is consistent with sql/stg_scans.sql, so a HOUR/MINUTE slip cannot merge again.
- Code change: Make agg_delivery_kpis idempotent per kpi_hour (MERGE or delete-then-insert) so a re-run repairs an hour instead of appending a duplicate, and implement the intended bytes-scanned reduction properly (partition/cluster raw.orders on created_ts) rather than by shrinking the window.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 3,400; recommendation.steps[2]: 3,400; recommendation.validation[0].expected: 3,400; recommendation.validation[2].expected: 3,400; recommendation.validation[2].expected: 0.88

## Root cause
Commit 3e23fb9445f2 in sql/fct_shipments.sql replaced the 96 HOUR lookback with INTERVAL 96 MINUTE (the comment still says 'hours'), so the fact table only keeps shipments created in the last 96 minutes; the DAG was synced to Composer at 10:05Z and the 10:15Z run produced the truncated mart. [E8] [E9] [E6]

**Trigger:** commit 3e23fb9445f2 (PR #1187) merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E8] [E12]

## Detection
A code change merged at 09:31Z and synced to Composer at 10:05Z shrank the fct_shipments lookback from 96 hours to 96 minutes; from the 10:15Z run onward the fact table and the published delivery KPIs contain only a tiny fraction of shipments, and the DQ gate keeps failing with no sign of self-recovery. [E8] [E6] [E21]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since 10:29Z and mart.fct_shipments still holds only 83 rows (vs ~3,400 before), so the marts and published KPIs remain wrong and truncated at the investigation clock. [E4] [E12] [E21]

## Impact
Since the 10:15Z run, mart.fct_shipments contains only shipments created in the last 96 minutes (83 rows at 12:24Z) instead of the 96-hour window (~3,400 rows), so mart.delivery_kpis reports 48/65/78 shipments with delivered=0 and on_time_rate=0.0 for the 10:00-12:00Z hours. Downstream tier-1 consumers (eta-api, ontime-dashboard) are served wrong KPIs, and the DQ gate keeps failing; without a fix every subsequent hourly run overwrites the marts with the same truncated data. [E12] [E21] [E4]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.fct_shipments and mart.delivery_kpis are wrong and truncated (shipments ~48-78 instead of ~3,400, on_time_rate 0.0) and feed tier-1 consumers cloudrun/eta-api and looker/ontime-dashboard; the DQ gate has failed for three consecutive hourly runs with no automatic recovery, so the SLA is breached and external dashboards/API are served wrong data. [E15] [E15] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is an unrelated lifecycle warning with no causal link to the fct_shipments lookback change. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (2026-12-14T09:31:00Z) [E8] [E6]
2. The DAG and SQL are synced to the Composer environment bucket, so the next hourly run uses the new SQL (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z run rebuilds mart.fct_shipments with only ~96 minutes of orders, so the table holds 48 rows instead of ~3,470 (2026-12-14T10:29:10Z) [E4] [E12]
4. agg_delivery_kpis and publish_kpis propagate the truncated fact table, so mart.delivery_kpis shows 48 shipments, delivered=0 and on_time_rate=0.0 for 10:00Z (2026-12-14T10:27:39Z) [E21]
5. The row_count_fct DQ gate fails and keeps failing on each subsequent hourly run, raising ALR-12141030-125 (2026-12-14T10:30:10Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged: fct_shipments lookback changed from 96 HOUR to 96 MINUTE | E6 |
| 2026-12-14T10:05:00Z | dags/ and sql/ synced to the Composer environment bucket | E6 |
| 2026-12-14T10:27:39Z | mart.delivery_kpis computed for 10:00Z with 48 shipments, delivered=0, on_time_rate=0.0 | E21 |
| 2026-12-14T10:29:10Z | First row_count_fct DQ failure logged (observed=48.0, threshold=3470) | E4 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fired | E1 |
| 2026-12-14T12:28:11Z | Third consecutive DQ failure logged (observed=79.0, threshold=3466) | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the fact table and failing the row_count_fct gate. The diff shows the unit change, the DAG sync at 10:05Z precedes the first failure at 10:29Z, and the mart now holds 83 rows with updated_at 12:24Z while raw.orders still receives 35-51 orders per hour. [E8] [E12] [E13]
- **REFUTED**: Upstream ingestion (dataflow/scan-stream hot key, datastream orders-cdc) or a source volume drop reduced raw.orders/raw.scan_events so the mart legitimately has few rows. raw.orders still receives 35-51 orders per hour through 12:00Z, and the hot-key warning at 08:55Z is a throughput warning, not a stop; the mart collapse starts only after the 10:05Z DAG sync. [E13] [E4]
- **REFUTED**: A BigQuery platform or reservation problem caused the mart build to write partial results. No status-page incidents overlap the window, and all shipment_marts tasks report success with normal durations; the failure is a deterministic row-count truncation matching the SQL change. [E7] [E16]

## Confidence and gaps
The diff directly shows the HOUR->MINUTE unit change, the DAG sync and first DQ failure line up in time, the mart row count matches a ~96-minute window, and raw.orders volume is unchanged, ruling out upstream and platform causes.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 3,400; impact: 3,400; severity_rationale: 3,400

Playbooks used: application_code_defect, data_pipeline, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=67.0 threshold=3469
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
- **E9** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E12** (query_warehouse {'sql': 'SELECT count(*) AS mart_rows, min(updated_at) AS min_updated, max(updated_at) AS max_updated, min(promised_delivery_ts) AS min_promised, max(promised_delivery_ts) AS max_promised FROM mart.fct_shipments'})
  > mart_rows | min_updated | max_updated | min_promised | max_promised
  > 83 | 2026-12-14 12:24:40 | 2026-12-14 12:24:40
- **E13** (query_warehouse {'sql': "SELECT date_trunc('hour', created_ts) AS hr, count(*) AS orders FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-13 12:00:00' GROUP BY 1 ORDER BY 1 DESC LIMIT 30"})
  > 2026-12-14 12:00:00 | 37
  > 2026-12-14 11:00:00 | 51
- **E15** (get_topology {'component': 'composer/shipment_marts', 'depth': 2})
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T08:00:00Z', 'limit': 30})
  > shipment_marts.fct_shipments success: 5
- **E21** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-14 06:00:00' ORDER BY kpi_hour"})
  > 2026-12-14 10:00:00 | 48 | 0 | 0.0 | 0.0 | 2026-12-14 10:27:39
  > 2026-12-14 12:00:00 | 78 | 0 | 0.0 | 0.0 | 2026-12-14 12:26:42
  > 2026-12-14 09:00:00 | 3464 | 2380 | 0.887 | 27.69 | 2026-12-14 09:28:45
  > 2026-12-14 11:00:00 | 65 | 0 | 0.0 | 0.0 | 2026-12-14 11:28:09

## Usage
LLM calls: 10, input tokens: 108577, output tokens: 11895, tool calls: 26 (triage 8), wall time: 50.5s.
