# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality check row_count_fct on mart.fct_shipments fails: the mart is rebuilt each hour with only 48-79 rows against a threshold of ~3470, and the dq_checks task still reports success. |
| **Why** | Commit 3e23fb9445f2 changed the fct_shipments lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE while the comment still says the window is in hours, so the mart is rebuilt from only ~96 minutes of orders and the row_count_fct gate fails. |
| **What to change** | Code change: Restore the fct_shipments lookback filter to INTERVAL 96 HOUR in sql/fct_shipments.sql (the unit was changed to MINUTE by commit 3e23fb9445f2), then re-run the shipment_marts DAG so mart.fct_shipments is rebuilt from the full 96-hour window. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback filter to INTERVAL 96 HOUR in sql/fct_shipments.sql (the unit was changed to MINUTE by commit 3e23fb9445f2), then re-run the shipment_marts DAG so mart.fct_shipments is rebuilt from the full 96-hour window. [E8] [E8] [E19]

Why this fixes it: The mart is rebuilt hourly with CREATE OR REPLACE from raw.orders filtered on o.created_ts; the merged change replaced 96 HOUR with 96 MINUTE, so each run publishes only ~96 minutes of orders (48-79 rows against a ~3470 threshold). Restoring the hour unit removes the root cause; the next scheduled run (or a manual re-run) then rebuilds the table from the full window, which also repairs the truncated data already published.

Component: `composer/shipment_marts` (owner: data-eng). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/sql/fct_shipments.sql
+++ b/sql/fct_shipments.sql
@@ -26,4 +26,4 @@
 LEFT JOIN scans s USING (tracking_id)
 LEFT JOIN raw.customs_manifest m USING (tracking_id)
 -- lookback window (hours) shared with stg_scans
-WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
+WHERE o.created_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
````

- `sql/fct_shipments.sql`: Restore the lookback unit to hours so the mart is built from the intended 96-hour window; the comment on the line above already states the window is in hours.

Confirm first:

- [ ] Confirm the Composer bucket sync has picked up the new commit before the next scheduled run, or trigger the run manually after the sync.

### Steps for the engineer

1. Review the one-line change in sql/fct_shipments.sql and confirm the comment above it still reads '-- lookback window (hours) shared with stg_scans'.
2. Merge the change to main and let the Composer bucket sync pick up sql/ (the DAG includes sql/fct_shipments.sql at run time).
3. Trigger a manual run of the shipment_marts DAG (or wait for the next hourly scheduled run) so fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all execute in order.
4. Confirm the new ops.dq_results row for row_count_fct is PASS with observed near the ~3470 threshold, and that mart.fct_shipments row count is back to roughly 3400-3500.
5. Confirm mart.delivery_kpis_latest now reflects the full shipment count, since the truncated fct_shipments fed the KPI insert during the failed hours.

### Impact of the change

mart.fct_shipments returns to ~3470 rows instead of 83, restoring the tier-1 fact table for finance-analytics and the On-Time Delivery dashboard; the row_count_fct gate stops failing. Without the change, every hourly run keeps republishing a ~98% truncated table.

Components touched: `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The next scheduled run may still use the old SQL if the Composer bucket sync has not completed before it fires. | medium | Confirm the sync event for the new commit before triggering or waiting for the run; trigger a manual run after the sync. |
| The 96-hour window may not match the 72-hour window in stg_scans, so scans for older orders are absent and on_time/delivered fields are NULL for those rows. | low | This was already the case before the incident (the previous version used 96 HOUR); verify row count and on_time_rate against the pre-incident values after the re-run. |
| Re-running agg_delivery_kpis inserts another row for the current hour into mart.delivery_kpis. | low | The view takes the latest kpi_hour, so a duplicate hour is harmless; check the dashboard after the run. |

### How to validate it

| Check | Expected |
|---|---|
| ops.dq_results latest row for check_name='row_count_fct' | status PASS with observed close to the ~3470 threshold |
| SELECT COUNT(*) FROM mart.fct_shipments | roughly 3400-3500 rows, not 48-83 |
| shipment_marts DAG run for the next hour | all tasks succeed and dq_checks logs no row_count_fct FAILED warning |

### Rollback

Revert the one-line change in sql/fct_shipments.sql back to INTERVAL 96 MINUTE and let the next run rebuild the mart.

Roll back when: The re-run produces a row_count_fct result that is still FAIL or a row count far from the ~3470 threshold, indicating the interval was not the cause.

### Alternatives not chosen

- Leave the 96 MINUTE window and lower the row_count_fct threshold: That would accept a mart missing ~98% of shipments; the threshold is a symptom check, not the cause.
- Revert the whole commit 3e23fb9445f2: The commit's only functional change is the interval unit; restoring HOUR keeps the intended parameterisation comment and is the minimal edit.

### Later

- Code change: Add a check or test that the fct_shipments lookback interval is expressed in HOUR (or a shared parameter) so a unit change cannot silently shrink the mart again.
- Code change: Make the dq_checks task fail (or gate publish_kpis) when row_count_fct fails, instead of reporting success while the truncated table is republished.
- Data correction: Review mart.delivery_kpis rows written during the failed hours (10:15Z onward) and, if the dashboard consumed them, re-run agg_delivery_kpis for those hours after the fix.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 98; recommendation.steps[3]: 3400; recommendation.validation[1].expected: 3400; recommendation.alternatives[0].why_not: 98

## Root cause
Commit 3e23fb9445f2 changed the fct_shipments lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE while the comment still says the window is in hours, so the mart is rebuilt from only ~96 minutes of orders and the row_count_fct gate fails. [E8] [E6] [E15]

**Trigger:** commit 3e23fb9445f2 merged 2026-12-14T09:31:00Z and synced to the Composer bucket at 2026-12-14T10:05:00Z

**Failure observed directly:** [E8] [E9] [E19]

## Detection
A merged SQL change truncated the tier-1 mart's lookback window from 96 hours to 96 minutes; the row_count_fct gate has failed on three consecutive hourly runs and the table is still ~98% short, so impact is ongoing and someone must revert and re-run. [E8] [E19] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since 10:29Z and the mart still holds only 83 rows, so consumers are being served a truncated fct_shipments with no self-recovery. [E19] [E16] [E4]

## Impact
mart.fct_shipments currently holds 83 rows instead of approx. 3470, so roughly 98% of shipments are missing from the tier-1 fact table and from anything reading it (finance-analytics was granted dataViewer on dataset mart). Raw data is intact, so a re-run of the mart after reverting the interval restores it; until then every hourly run republishes the truncated table. [E16] [E19] [E6]

Affected components: `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: A tier-1 mart (shipment_marts, tier 1) is being published truncated on every hourly run since 10:29Z, breaching its row-count DQ gate; the table is still wrong at the investigation clock, so impact is ongoing, though the source data is intact and a re-run after the fix restores it. [E3] [E19] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | eta-api managed certificate has 20 days to expiry and renews automatically; it is a P4 notice with no dependency on mart.fct_shipments and no link to the row-count drop. |

## Causal chain
1. Commit 3e23fb9445f2 replaces the 96 HOUR lookback with 96 MINUTE in sql/fct_shipments.sql, contradicting the 'lookback window (hours)' comment. (2026-12-14T09:31:00Z) [E8] [E8]
2. The changed dags/ and sql/ are synced to the Composer environment bucket, so the next scheduled run uses the new filter. (2026-12-14T10:05:00Z) [E6]
3. The 10:15 run rebuilds mart.fct_shipments from only ~96 minutes of orders: 48 rows instead of approx. 3470. (2026-12-14T10:29:10Z) [E19] [E4]
4. The row_count_fct DQ gate fails and the alert fires; the dq_checks task still reports success, so the truncated table keeps being republished each hour (67, then 79 rows). (2026-12-14T10:30:10Z) [E1] [E12] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 (96 HOUR -> 96 MINUTE lookback) merged to main. | E6 |
| 2026-12-14T09:30:13Z | Last healthy DQ run: row_count_fct PASS with 3465 rows. | E19 |
| 2026-12-14T10:05:00Z | dags/ and sql/ synced to the Composer environment bucket. | E6 |
| 2026-12-14T10:29:10Z | First failing DQ run: row_count_fct observed 48 rows vs threshold 3470. | E19 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires on the DQ gate failure. | E1 |
| 2026-12-14T12:28:11Z | Third consecutive failing run: 79 rows vs threshold 3466; mart still truncated. | E19 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, so the mart is rebuilt from ~96 minutes of orders and the row-count gate fails.. The diff shows the unit change against a comment still saying hours; the DQ series drops discontinuously from 3465 rows (09:15 run, before the 10:05 sync) to 48 rows (10:15 run) and then climbs 67, 79 as a 96-minute window refills, and the table holds 83 rows. [E8] [E19] [E16]
- **REFUTED**: Upstream source volume collapse (raw.orders, scan-stream or orders-cdc stopped delivering) reduced fct_shipments rows.. raw.orders is still ingesting (max created_ts 2026-12-14 12:34:37) and the DQ observed value fell in one step between the 09:15 and 10:15 runs rather than declining gradually; the scan-stream hot-key warning at 08:55Z precedes onset and reports no throughput failure. [E18] [E4]
- **REFUTED**: BigQuery or reservation capacity problem (prod-batch slots) caused partial query results.. No provider status incidents in the window, and every dq_checks task completed successfully with normal 74-97s durations and no query errors. [E7] [E12]
- **REFUTED**: The eta-api TLS expiry notice or the scan-stream hot-key warning belongs to this incident.. The certificate has 20 days left and renews automatically (P4, no dependency on mart), and the hot-key warning at 08:55Z precedes the onset with no throughput failure. [E2] [E4]

## Confidence and gaps
The diff, the sync event, the discontinuous DQ series (3465 -> 48 -> 67 -> 79) and the current 83-row table all point to the same mechanism, and competing source, provider and capacity explanations are refuted by evidence.

Missing evidence:
- Could not independently recompute the 96-hour vs 96-minute row counts in the warehouse: the warehouse CURRENT_TIMESTAMP does not match the investigation clock, so windowed counts on raw.orders returned 0 and were unusable; the row-count evidence rests on ops.dq_results and the current table size.
- No evidence of whether stg_scans shares the same lookback window as the code comment claims; a repo grep found the 96-unit interval only in sql/fct_shipments.sql.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 98; impact: 98

Playbooks used: application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
  > 2026-12-14T08:55:00Z WARNING dataflow/scan-stream: Hot key detected
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'task_id': 'dq_checks', 'start': '2026-12-14T00:00:00Z', 'limit': 20})
  > shipment_marts.dq_checks success: 13
- **E15** (repo_grep {'pattern': 'INTERVAL 96|INTERVAL 4 DAY|lookback'})
  > HEAD:sql/fct_shipments.sql:29:WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
- **E16** (describe_table {'table': 'mart.fct_shipments'})
  > mart.fct_shipments: 83 rows
- **E18** (query_warehouse {'sql': 'SELECT COUNT(*) AS orders_total,\n  COUNT(*) FILTER (WHERE created_ts >= CAST(CURRENT_TIMESTAMP AS TIMESTAMP) - INTERVAL 96 HOUR) AS orders_last_96h,\n  COUNT(*) FILTER (WHERE created_ts >= CAST(CURRENT_TIMESTAMP AS TIMESTAMP) - INTERVAL 96 MINUTE) AS orders_last_96min,\n  MIN(created_ts) AS min_created, MAX(created_ts) AS max_created\nFROM raw.orders'})
  > 6889 | 0 | 0 | 2026-12-06 12:37:32 | 2026-12-14 12:34:37
- **E19** (query_warehouse {'sql': "SELECT run_ts, dag_run_id, status, observed, threshold\nFROM ops.dq_results\nWHERE check_name = 'row_count_fct' AND run_ts >= TIMESTAMP '2026-12-13 20:00:00'\nORDER BY run_ts"})
  > 2026-12-14 10:29:10 | scheduled__2026-12-14T10:15:00Z | FAIL | 48.0 | 3470.0
  > 2026-12-14 12:28:11 | scheduled__2026-12-14T12:15:00Z | FAIL | 79.0 | 3466.0
  > 2026-12-14 09:30:13 | scheduled__2026-12-14T09:15:00Z | PASS | 3465.0 | 3471.0

## Usage
LLM calls: 10, input tokens: 109547, output tokens: 10662, tool calls: 25 (triage 8), wall time: 52.9s.
