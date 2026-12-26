# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality check row_count_fct on mart.fct_shipments failed: the mart row count collapsed from ~3465 to 48 at the 10:15Z run and stayed at 67 and 79 on the following hourly runs, against a threshold of ~3470. |
| **Why** | Commit 3e23fb9445f2 changed the lookback predicate in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says hours), so the mart is rebuilt each hour from only the last 96 minutes of raw.orders and the row_count_fct gate fails. |
| **What to change** | Code change: Revert the lookback unit in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, sync the SQL to the Composer bucket, then re-run shipment_marts once and correct the KPI rows already written to mart.delivery_kpis. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 1 |
| **Failure domain** | sql_transformation |
| **Root-cause component** | `composer/shipment_marts` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Revert the lookback unit in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, sync the SQL to the Composer bucket, then re-run shipment_marts once and correct the KPI rows already written to mart.delivery_kpis. [E8] [E17] [E18]

Why this fixes it: The mart is rebuilt each hour from raw.orders with a 96-minute predicate instead of 96 hours, so it holds only the last ~96 minutes of orders (83 rows vs ~3459 available). Restoring the hour unit makes the query select the same window that produced the passing 3437-3465 row runs before the 10:05Z sync; the commit's stated purpose (cut bytes scanned) was not achieved by the change, so nothing is lost by reverting. Because fct_shipments is CREATE OR REPLACE from intact raw.orders, one re-run rebuilds the mart; the append-only mart.delivery_kpis rows written while the gate was failing need a separate correction.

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

- `sql/fct_shipments.sql`: Restore the 96-hour lookback that the query used before commit 3e23fb9445f2. The added comment is also wrong (stg_scans uses 72 HOUR, not 96), so it is removed rather than kept.

Confirm first:

- [ ] Confirm the Composer environment bucket is the source of the SQL at run time (the DAG includes sql/ from the bucket), so the revert must be synced, not just merged.
- [ ] Confirm no other change to sql/fct_shipments.sql or sql/stg_scans.sql landed after the 10:05Z sync that the revert would overwrite.

### Steps for the engineer

1. Review the one-line revert in sql/fct_shipments.sql and confirm no other file changed since the initial import of that file.
2. Merge the revert, then sync dags/ and sql/ to the Composer environment bucket the same way the 10:05Z sync did; confirm the sync event appears in the change audit before the next scheduled run.
3. Let the next hourly shipment_marts run execute, or trigger it once manually, so stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis rebuilds the mart from raw.orders. Do not trigger a second run in the same hour: agg_delivery_kpis inserts a row keyed on TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR) and a second run would duplicate that kpi_hour.
4. Check ops.dq_results: row_count_fct on mart.fct_shipments must return to PASS with observed near 3450-3470, and mart.fct_shipments must span roughly 96 hours of created_ts.
5. Correct the KPI rows already published: inspect mart.delivery_kpis for kpi_hour 10:00, 11:00 and 12:00 UTC (and any row from a manual re-run in the current hour), which hold shipment counts of ~48-83. Replace exactly those kpi_hour values with recomputed values (as-of each hour from raw.orders/raw.scan_events) or, if exact reconstruction is not possible, flag or exclude them with the dashboard owner's agreement. Do not delete rows outside those specific kpi_hour values.
6. Confirm mart.delivery_kpis_latest now shows a row with shipments near 3460 and an on_time_rate consistent with the 09:00Z row.

### Impact of the change

mart.fct_shipments returns to ~3460 rows covering 96 hours of orders, so agg_delivery_kpis and publish_kpis stop publishing wrong delivery KPIs to the On-Time Delivery dashboard and eta-api/Looker. mart.delivery_kpis rows for the affected hours are corrected. If nothing is done, every hourly run keeps rebuilding the mart from 96 minutes of orders and the wrong KPIs stay published.

Components touched: `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A second manual shipment_marts run in the same hour inserts a duplicate kpi_hour row into mart.delivery_kpis. | medium | Trigger the DAG at most once; check mart.delivery_kpis for duplicate kpi_hour values before and after the rebuild. |
| The rebuilt mart row count differs from the pre-incident baseline because raw.orders has grown since the 09:15Z run. | low | Compare against raw.orders last-96h (3459 rows at 12:35Z) and the 09:15Z observed value (3437), not against a fixed number. |
| The KPI correction touches rows that were already correct, or removes rows the dashboard still needs. | low | Restrict the correction to the specific kpi_hour values written while the gate was failing, and agree the treatment with the dashboard owner before editing. |
| The revert is merged but not synced to the Composer bucket, so the next run still uses the 96-minute SQL. | low | Confirm the composer_dags_sync event in the change audit before the next scheduled run, and check the next run's row_count_fct result. |

### How to validate it

| Check | Expected |
|---|---|
| ops.dq_results row_count_fct on mart.fct_shipments for the first run after the sync | status PASS, observed between roughly 3430 and 3500 (compare raw.orders last-96h = 3459 and the 09:15Z observed 3437) |
| SELECT COUNT(*), MIN(created_ts), MAX(created_ts) FROM mart.fct_shipments | row count near 3460 and a created_ts span of about 96 hours, not 96 minutes |
| Newest row of mart.delivery_kpis and mart.delivery_kpis_latest | shipments near 3460 and on_time_rate consistent with the 09:00Z row; no duplicate kpi_hour values |
| ops.dq_results not_null_hs_code and freshness_scans on the same run | both still PASS |

### Rollback

Revert the commit and re-sync dags/ and sql/ to the Composer bucket; the mart is rebuilt from intact raw.orders on the next run, so reverting is safe and repeatable.

Roll back when: The rebuilt mart row count falls outside roughly 3430-3500, or not_null_hs_code regresses to FAIL after the change.

### Alternatives not chosen

- Raise or relax the row_count_fct threshold so the gate passes with 83 rows.: The data is wrong, not the threshold; this would hide a truncated mart and keep publishing wrong KPIs.
- Leave the 96-minute window and backfill the mart from a separate historical query.: The next hourly run would truncate the mart again; the unit error must be fixed first.
- Only correct mart.delivery_kpis without changing the SQL.: The next run rebuilds fct_shipments from 96 minutes of orders and the wrong KPIs return.

### Later

- Code change: Make dq_checks fail the task (or gate publish_kpis) when a check returns FAIL, so a failing row_count_fct gate cannot keep publishing KPIs while the DAG reports success.
- Code change: Make agg_delivery_kpis idempotent per kpi_hour (MERGE/upsert instead of INSERT) so a re-run cannot duplicate KPI rows.
- Code change: If the bytes-scanned reduction is still wanted, implement the lookback as a real parameter or partition filter, with a test asserting the window unit; also fix the misleading 'shared with stg_scans' comment convention (96h vs 72h).

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 3460; recommendation.rollback.when: 3430; recommendation.steps[3]: 3450; recommendation.steps[4]: 10:00; recommendation.steps[4]: 12:00; recommendation.steps[5]: 09:00; recommendation.steps[5]: 3460; recommendation.validation[0].expected: 3430; recommendation.validation[0].expected: 3500; recommendation.validation[1].expected: 3460; recommendation.validation[2].expected: 09:00; recommendation.validation[2].expected: 3460

## Root cause
Commit 3e23fb9445f2 changed the lookback predicate in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says hours), so the mart is rebuilt each hour from only the last 96 minutes of raw.orders and the row_count_fct gate fails. [E8] [E8] [E6]

**Trigger:** commit 3e23fb9445f2 (perf(fct_shipments): parameterise lookback window to cut bytes scanned), synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E9] [E17] [E18]

## Detection
A tier-1 mart was silently truncated to ~96 minutes of orders by a unit error in our own SQL, the DQ gate fails on every run, and the DAG still reports success so wrong KPIs keep being published; raw data is intact so it is fixable by reverting the unit. [E9] [E18] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate has failed on every hourly run since the 10:15Z run and mart.fct_shipments still holds only 83 rows, so wrong KPIs remain published to consumers. [E4] [E15] [E18]

## Impact
mart.fct_shipments currently contains 83 rows instead of ~3470, so delivery KPIs computed from it (agg_delivery_kpis, publish_kpis) have been wrong since the 10:15Z run and remain wrong until the model is fixed and re-run; raw.orders and raw.scan_events are unaffected, so no source data is lost. [E15] [E17] [E18]

Affected components: `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 mart mart.fct_shipments is degraded to ~2.5% of expected rows and the hourly DAG still reports success, so agg_delivery_kpis and publish_kpis have published wrong delivery KPIs for three consecutive runs; raw history is intact so the mart is rebuildable, but the impact is ongoing and needs intervention. [E3] [E17] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | ETA API TLS certificate expiry notice (P4, auto-renewing, 20 days out) on cloudrun/eta-api; no causal link to the mart row-count collapse, and no provider incident was reported. |

## Causal chain
1. Commit 3e23fb9445f2 rewrites the fct_shipments lookback from 96 HOUR to 96 MINUTE while the comment still says hours. (2026-12-14T09:31:00Z) [E8] [E9]
2. The DAG sync at 10:05Z pushes the changed SQL to the Composer environment bucket, so the 10:15Z run is the first to use it. (2026-12-14T10:05:00Z) [E6] [E16]
3. fct_shipments now selects only orders created in the last 96 minutes (88 rows in raw.orders) instead of the last 96 hours (3459 rows), so the mart holds 83 rows. (2026-12-14T10:25:53Z) [E17] [E17] [E15]
4. The dq_checks task records row_count_fct FAIL (48 vs threshold 3470) and the alert fires, while the DAG still reports success and publish_kpis keeps publishing. (2026-12-14T10:29:10Z) [E18] [E1] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:31:00Z | Commit 3e23fb9445f2 merged, changing the fct_shipments lookback unit from HOUR to MINUTE | E6 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct check (3465 rows) from the 09:15Z run, before the SQL sync | E18 |
| 2026-12-14T10:05:00Z | Composer DAG/SQL sync pushes the changed fct_shipments.sql to the environment bucket | E6 |
| 2026-12-14T10:25:53Z | First fct_shipments task run using the new SQL completes successfully | E16 |
| 2026-12-14T10:29:10Z | row_count_fct fails with observed 48.0 against threshold 3470 | E18 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires on the DQ gate failure | E1 |
| 2026-12-14T12:28:11Z | Third consecutive failing DQ check (observed 79.0, threshold 3466) | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and failing row_count_fct.. The diff shows the unit change, the 96-minute slice of raw.orders (88 rows) matches the mart size (83 rows) and the observed DQ value, and the first failure is the first run after the 10:05Z sync. [E8] [E17] [E18]
- **REFUTED**: Upstream ingestion (dataflow/scan-stream, datastream orders-cdc, raw.orders) stopped delivering data, so the mart legitimately has few rows.. raw.orders is current to 12:34:37Z with 3459 rows in the last 96 hours, and the scan_events freshness check passes; the 08:55 hot-key warning is a throughput note, not a stop. [E17] [E18]
- **REFUTED**: The DQ failure is a monitoring artefact or a mis-set threshold rather than a real data problem.. The threshold is a stable 7-day-median rule (~3470) and the observed value dropped from 3465 to 48 in one run, matching the 96-minute slice of raw.orders. [E10] [E18]
- **REFUTED**: A cloud provider degradation or BigQuery capacity issue produced partial mart results.. No status-page incidents overlap the window and every shipment_marts task completed successfully; the shortfall is explained exactly by the SQL predicate. [E7] [E16]

## Confidence and gaps
The changed clause reproduces the exact size and direction of the error (88 rows in the 96-minute window vs 83 in the mart), input data is normal, and the first failure is the first run after the SQL sync.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 2.5

Playbooks used: sql_transformation, data_pipeline, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > 2026-12-14T10:05:00Z [composer_dags_sync] composer/shipment_marts
- **E7** (get_service_health {'start': '2026-12-13T10:30:10Z'})
  > No status-page incidents overlapping [2026-12-13T10:30:10Z, 2026-12-14T12:35:00Z]
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E9** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -- lookback window (hours) shared with stg_scans
- **E10** (repo_grep {'pattern': 'INTERVAL 96|lookback|row_count_fct'})
  > row_count_fct        : mart.fct_shipments row count within 30% of 7-day median
- **E15** (describe_table {'table': 'mart.fct_shipments'})
  > mart.fct_shipments: 83 rows
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T08:00:00Z', 'limit': 20})
  > shipment_marts.publish_kpis success: 5
  > start=2026-12-14T10:19:04Z | end=2026-12-14T10:25:53Z | dag_id=shipment_marts | task_id=fct_shipments
  > shipment_marts.fct_shipments success: 5
- **E17** (query_warehouse {'sql': "SELECT 'raw_orders_total' k, COUNT(*) n, MIN(created_ts) mn, MAX(created_ts) mx FROM raw.orders\nUNION ALL SELECT 'raw_orders_last96m', COUNT(*), MIN(created_ts), MAX(created_ts) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 MINUTE\nUNION ALL SELECT 'raw_orders_last96h', COUNT(*), MIN(created_ts), MAX(created_ts) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 12:35:00' - INTERVAL 96 HOUR\nUNION ALL SELECT 'mart_rows', COUNT(*), MIN(updated_at), MAX(updated_at) FROM mart.fct_shipments"})
  > raw_orders_last96m | 88 | 2026-12-14 11:00:26 | 2026-12-14 12:34:37
  > raw_orders_last96h | 3459 | 2026-12-10 12:35:06 | 2026-12-14 12:34:37
  > mart_rows | 83 | 2026-12-14 12:24:40 | 2026-12-14 12:24:40
- **E18** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-14 06:00:00' ORDER BY run_ts, check_name"})
  > row_count_fct | mart.fct_shipments | FAIL | 48.0 | 3470.0
  > row_count_fct | mart.fct_shipments | PASS | 3465.0 | 3471.0
  > freshness_scans | raw.scan_events | PASS | 9.6 | 30.0

## Usage
LLM calls: 11, input tokens: 131138, output tokens: 13721, tool calls: 24 (triage 8), wall time: 69.8s.
