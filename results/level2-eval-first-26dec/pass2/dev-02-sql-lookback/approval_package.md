# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data quality gate 'row_count_fct' on mart.fct_shipments failed at 10:30:10Z and on every subsequent run: the mart row count collapsed from the expected ~3470 to 48, then 67, then 79, while all other DQ checks (freshness_scans, unique_event_id, not_null_hs_code, no_future_event_ts) keep passing. |
| **Why** | Commit 3e23fb9445f2 changed the lookback predicate in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (a unit error, despite the comment claiming the window is shared with stg_scans, which still uses 72 HOUR). After the DAG/sql sync the mart was rebuilt with CREATE OR REPLACE TABLE, so only ~96 minutes of orders survived and the row_count_fct gate failed. |
| **What to change** | Code change: Restore the fct_shipments lookback predicate from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR in sql/fct_shipments.sql, then re-run the shipment_marts DAG so mart.fct_shipments is rebuilt over the full 96h window, and correct the three bad hourly rows the truncated mart wrote into mart.delivery_kpis. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `bq/mart.fct_shipments` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback predicate from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR in sql/fct_shipments.sql, then re-run the shipment_marts DAG so mart.fct_shipments is rebuilt over the full 96h window, and correct the three bad hourly rows the truncated mart wrote into mart.delivery_kpis. [E8] [E8] [E14]

Why this fixes it: Commit 3e23fb9445f2 changed only the unit of the lookback predicate (96 HOUR -> 96 MINUTE) while claiming to parameterise the window; the predicate shape is unchanged, so the commit delivered none of its stated purpose and the previous line is the last known-good value. Because fct_shipments is a full CREATE OR REPLACE TABLE ... AS SELECT from raw.orders, restoring the unit and re-running the DAG rebuilds the whole 96h window from source, which removes the root cause rather than the failing row_count_fct symptom. The comment claiming the window is shared with stg_scans is false (stg_scans uses 72 HOUR) and is removed with the faulty line.

Component: `bq/mart.fct_shipments` (owner: data-eng). Urgency: today.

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

- `sql/fct_shipments.sql`: Restore the 96 HOUR lookback that the previous version used; the MINUTE unit was a typo and the comment about sharing the window with stg_scans is wrong (stg_scans uses 72 HOUR).

Confirm first:

- [ ] Confirm the sql/ sync to the Composer environment bucket has completed after the merge before re-running the DAG.
- [ ] Confirm the three mart.delivery_kpis rows to correct are exactly the 10:00, 11:00 and 12:00 UTC rows with shipments 48, 67 and 79 before replacing them.

### Steps for the engineer

1. Review the one-line change in sql/fct_shipments.sql and merge it to main.
2. Wait for the dags/ and sql/ sync to the Composer environment bucket to complete (as the build 4471 sync did at 10:05Z); the DAG includes the SQL at run time, so the fix is inert until synced.
3. Re-run the shipment_marts DAG once (or clear the most recent scheduled run) so stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis execute in order; fct_shipments rebuilds the full 96h window from raw.orders.
4. Confirm mart.fct_shipments row count is back to about 3459 (matching raw.orders over the last 96h) and that the next dq_checks run logs row_count_fct PASS.
5. Correct the rows already damaged in mart.delivery_kpis: first SELECT kpi_hour, shipments, delivered, on_time_rate, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-14 10:00:00' AND computed_at >= TIMESTAMP '2026-12-14 10:29:00' and expect exactly three rows (10:00, 11:00, 12:00 UTC) with shipments 48, 67 and 79; then replace only those three kpi_hour rows with values recomputed from the rebuilt mart.fct_shipments (MERGE on kpi_hour, or delete exactly those three kpi_hour rows and insert the recomputed ones). Do not truncate the table or touch any other hour.
6. Confirm mart.delivery_kpis_latest (the view read by eta-api and Looker) now returns the current hour with shipments near 3459.

### Impact of the change

mart.fct_shipments returns to the full 96h shipment window (about 3459 rows instead of 83), the row_count_fct DQ gate passes again, and eta-api and the On-Time Delivery dashboard read complete shipment facts and a corrected latest KPI row. If nothing is done, the mart stays truncated to a rolling 96-minute window and the DQ gate keeps failing on every hourly run.

Components touched: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The rebuilt mart row count differs materially from the raw.orders 96h count because the scans/customs_manifest joins fan out rows. | low | Compare COUNT(*) of mart.fct_shipments against raw.orders over the last 96h (3459 at 12:34Z) before publishing; if they diverge, stop and investigate as a separate defect. |
| The three bad mart.delivery_kpis rows are not corrected, leaving wrong hourly history for the On-Time Delivery dashboard. | medium | Run the check query first, then replace exactly the three kpi_hour rows (10:00, 11:00, 12:00 UTC) with recomputed values; verify the corrected rows afterwards. |
| The fix is merged but the sql/ sync to the Composer bucket has not run, so the DAG keeps rebuilding with the 96 MINUTE window. | medium | Confirm the sync event completed before re-running the DAG, and check the DQ log for row_count_fct PASS after the run. |
| The data correction touches more rows than intended in mart.delivery_kpis. | low | Scope the MERGE/delete strictly to the three kpi_hour values and the computed_at window of the failed runs; never truncate the table. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments after the DAG re-run | about 3459, matching raw.orders over the last 96h (3459 at 12:34Z) |
| Next dq_checks run in composer/shipment_marts and ops.dq_results for row_count_fct | row_count_fct PASS instead of FAIL with observed 48/67/79 |
| SELECT kpi_hour, shipments FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-14 10:00:00' | the 10:00, 11:00 and 12:00 UTC rows show recomputed shipments near 3459, not 48/67/79 |
| SELECT * FROM mart.delivery_kpis_latest | one row for the current hour with shipments near 3459 |

### Rollback

Revert the commit that restored INTERVAL 96 HOUR (git revert) and let the sql/ sync run; do not raise the row_count_fct threshold.

Roll back when: The rebuilt mart row count diverges materially from the raw.orders 96h count, or row_count_fct still fails after the re-run.

### Alternatives not chosen

- Raise or lower the row_count_fct threshold so the gate passes with 83 rows.: That hides wrong data; the mart is missing about 97% of the 96h of orders and the threshold is not the defect.
- Manually backfill mart.fct_shipments with an INSERT of the missing rows.: The table is rebuilt by CREATE OR REPLACE TABLE from raw.orders, so a re-run after the unit fix rebuilds it correctly from source; a manual insert would be overwritten and is not needed.
- Revert commit 3e23fb9445f2 entirely.: The commit's stated purpose (parameterising the lookback to cut bytes scanned) was not achieved by the diff, so restoring the previous line is equivalent and smaller; a full revert is acceptable but no better.

### Later

- Code change: Add a test or assertion that the lookback interval in sql/fct_shipments.sql is expressed in HOURS and matches the documented 96h window, so a unit typo fails before the mart is overwritten.
- Code change: If cutting bytes scanned is still wanted, do it by filtering/partitioning raw.orders on created_ts or by making the window a DAG parameter, not by shrinking the window.
- Code change: Make sql/agg_delivery_kpis.sql idempotent per kpi_hour (MERGE instead of blind INSERT) so a bad hour can be recomputed in place.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.steps[4]: 12:00; recommendation.preconditions[1]: 12:00; recommendation.risks[1].mitigation: 12:00; recommendation.validation[2].expected: 12:00; recommendation.alternatives[0].why_not: 97

## Root cause
Commit 3e23fb9445f2 changed the lookback predicate in sql/fct_shipments.sql from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (a unit error, despite the comment claiming the window is shared with stg_scans, which still uses 72 HOUR). After the DAG/sql sync the mart was rebuilt with CREATE OR REPLACE TABLE, so only ~96 minutes of orders survived and the row_count_fct gate failed. [E8] [E8] [E6]

**Trigger:** commit 3e23fb9445f2 (perf(fct_shipments): parameterise lookback window to cut bytes scanned), merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E9] [E12] [E18]

## Detection
The metric really crossed its threshold and the underlying data is still wrong: the mart was rebuilt with a 96-minute lookback, so approx. 97% of the 96h of orders (3459 rows in raw.orders) is absent from mart.fct_shipments, the DQ gate keeps failing, and no one has acted to restore it. [E15] [E12] [E9]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate row_count_fct is still failing on every run (10:29:10Z, 11:29:42Z, 12:28:11Z) and mart.fct_shipments still holds only 83 rows, of which 77 are from the last 96 minutes, so tier-1 shipment history is missing where consumers read it. [E4] [E12] [E18]

## Impact
mart.fct_shipments, a tier-1 table, now contains only shipments created in the last ~96 minutes (83 rows, 77 of them from the last 96 minutes) instead of the 96-hour window (3459 orders in raw.orders); the previous history was overwritten by CREATE OR REPLACE TABLE. Downstream cloudrun/eta-api and any report reading the mart are served a truncated shipment fact table, and the DQ gate keeps failing. If unaddressed the mart stays permanently truncated to a rolling 96-minute window. [E18] [E12] [E9]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: Tier-1 mart mart.fct_shipments is broken: approx. 97% of its rows (77 of 83 rows are from the last 96 minutes vs 3459 orders in raw.orders over 96h) are missing, the DQ gate has failed on three consecutive runs, and the tier-1 downstream cloudrun/eta-api reads this table. External customer impact is plausible but not directly observed (no eta-api errors logged), so SEV2 rather than SEV1. [E16] [E12] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days left, automatic renewal, P4) is a routine lifecycle notice with no causal link to the mart row-count collapse; the only shared element is the upstream composer/shipment_marts dependency. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (2026-12-14T09:30:00Z) [E8]
2. Commit merged and sql/ synced to the Composer environment bucket (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z shipment_marts run rebuilds mart.fct_shipments with CREATE OR REPLACE TABLE using the 96-minute window, overwriting the prior 96h of rows (2026-12-14T10:29:10Z) [E9] [E4]
4. row_count_fct DQ gate fails and keeps failing on every run while the mart holds only ~96 minutes of orders (2026-12-14T12:28:11Z) [E15] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:30:00Z | Commit 3e23fb9445f2 authored: fct_shipments lookback changed from 96 HOUR to 96 MINUTE | E8 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct DQ result before the change took effect | E15 |
| 2026-12-14T09:31:00Z | Commit merged to main | E6 |
| 2026-12-14T10:05:00Z | dags/ and sql/ synced to Composer environment bucket | E6 |
| 2026-12-14T10:29:10Z | First row_count_fct failure: observed=48.0 vs threshold=3470 | E4 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fired | E1 |
| 2026-12-14T12:28:11Z | Third consecutive row_count_fct failure: observed=79.0 vs threshold=3466 | E4 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, so the rebuilt mart holds only ~96 minutes of orders and row_count_fct fails. The diff shows the unit change, the mart now has 83 rows all updated at 12:24:40Z with 77 from the last 96 minutes, and the DQ gate passed 34 runs until 09:30:13Z then failed from 10:29:10Z, right after the 10:05Z sync. [E8] [E18] [E15]
- **REFUTED**: Upstream ingestion (orders-cdc / dataflow scan-stream hot key) stopped delivering rows, so the mart legitimately has few rows. raw.orders is current to 12:34:37Z with 3459 rows in the last 96h, and freshness_scans, unique_event_id and not_null_hs_code all PASS; the scan-stream hot-key warning at 08:55Z did not stop the flow. [E12] [E15]
- **REFUTED**: The DQ check or its threshold is misconfigured (monitoring artefact) rather than the data being wrong. row_count_fct passed 34 consecutive runs through 09:30:13Z and the mart row count really did collapse to 83 rows, so the check is reporting a genuine data loss. [E15] [E12]

## Confidence and gaps
The diff, the mart contents, the DQ history and the timing all line up: the unit change in the lookback predicate directly explains the observed row count and the first failure after the sync. Residual uncertainty is only about downstream customer impact, which was not directly observed.

Missing evidence:
- No eta-api error or latency logs in the window, so external customer impact of the truncated mart is inferred from topology rather than measured.
- No direct measurement of the pre-change mart row count (only the DQ threshold ~3470 and raw.orders 96h count 3459).

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 97; severity_rationale: 97

Playbooks used: application_code_defect, data_pipeline, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=79.0 threshold=3466
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
- **E9** (repo_read_file {'path': 'sql/fct_shipments.sql'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > CREATE OR REPLACE TABLE mart.fct_shipments AS
- **E12** (query_warehouse {'sql': "SELECT 'mart' AS src, COUNT(*) AS rows, MIN(updated_at) AS min_ts, MAX(updated_at) AS max_ts FROM mart.fct_shipments\nUNION ALL\nSELECT 'raw_orders_96h', COUNT(*), MIN(created_ts), MAX(created_ts) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-10 12:35:00'\nUNION ALL\nSELECT 'raw_orders_last96min', COUNT(*), MIN(created_ts), MAX(created_ts) FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14 10:59:00'"})
  > raw_orders_96h | 3459 | 2026-12-10 12:35:06 | 2026-12-14 12:34:37
  > mart | 83 | 2026-12-14 12:24:40 | 2026-12-14 12:24:40
- **E14** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > WHERE event_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 72 HOUR)
- **E15** (query_warehouse {'sql': "SELECT check_name, status, COUNT(*) AS n, MIN(run_ts) AS first_ts, MAX(run_ts) AS last_ts\nFROM ops.dq_results\nWHERE run_ts >= TIMESTAMP '2026-12-13 00:00:00'\nGROUP BY 1,2 ORDER BY 1, 4"})
  > row_count_fct | FAIL | 3 | 2026-12-14 10:29:10 | 2026-12-14 12:28:11
  > row_count_fct | PASS | 34 | 2026-12-13 00:29:13 | 2026-12-14 09:30:13
  > freshness_scans | PASS | 37 | 2026-12-13 00:29:13 | 2026-12-14 12:28:11
- **E16** (get_topology {'component': 'bq/mart.fct_shipments', 'depth': 2})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E18** (query_warehouse {'sql': "SELECT CASE WHEN o.created_ts >= TIMESTAMP '2026-12-14 10:59:00' THEN 'last_96min' ELSE 'older_than_96min' END AS bucket,\n       COUNT(*) AS mart_rows\nFROM mart.fct_shipments f JOIN raw.orders o USING (tracking_id)\nGROUP BY 1"})
  > last_96min | 77
  > older_than_96min | 6

## Usage
LLM calls: 11, input tokens: 113464, output tokens: 13294, tool calls: 22 (triage 8), wall time: 55.6s.
