# Approval package: DQ gate failed: row_count_fct

*Alert ALR-12141030-125 fired 2026-12-14T10:30:10Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality gate 'row_count_fct' on mart.fct_shipments fails: the mart row count collapsed from ~3465 to 48/67/79 on the 10:15, 11:15 and 12:15Z runs while all shipment_marts tasks still report success. |
| **Why** | Commit 3e23fb9445f2 changed the fct_shipments lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says 'lookback window (hours)'), so the mart is rebuilt each hour with only ~96 minutes of orders and the row_count_fct gate fails. |
| **What to change** | Code change: Restore the fct_shipments lookback filter in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, then let one scheduled shipment_marts run rebuild the mart and repair the three truncated mart.delivery_kpis rows. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `bq/mart.fct_shipments` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `bq/mart.fct_shipments` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore the fct_shipments lookback filter in sql/fct_shipments.sql from INTERVAL 96 MINUTE back to INTERVAL 96 HOUR, then let one scheduled shipment_marts run rebuild the mart and repair the three truncated mart.delivery_kpis rows. [E8] [E8] [E20]

Why this fixes it: Commit 3e23fb9445f2 changed only the unit of the lookback clause (HOUR to MINUTE) and added a comment claiming the window is shared with stg_scans, which is false: sql/stg_scans.sql uses INTERVAL 72 HOUR. Nothing depends on the new value, so restoring the last known-good line removes the root cause. mart.fct_shipments is CREATE OR REPLACE from raw.orders with no incremental state, so the first run after the sync rebuilds the full ~96-hour mart (raw.orders holds 1694 orders in the last 96h) and the row_count_fct gate returns to ~3465 rows.

Component: `bq/mart.fct_shipments` (owner: data-eng). Urgency: now.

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

- `sql/fct_shipments.sql`: Restore the pre-commit lookback unit so the mart is rebuilt with 96 hours of orders instead of 96 minutes; the comment is removed because stg_scans uses a 72-hour window, not this one.

Confirm first:

- [ ] Confirm the Composer bucket currently holds the 96 MINUTE version of sql/fct_shipments.sql (the 10:05Z sync), so the revert plus a fresh sync is what changes behaviour.
- [ ] Confirm with the dashboard/data-eng owner whether the three wrong mart.delivery_kpis rows for 10:00-12:00 should be recomputed or marked invalid.

### Steps for the engineer

1. Review the one-line revert in sql/fct_shipments.sql and merge it to main.
2. Sync dags/ and sql/ to the Composer environment bucket (the same sync that made the break live at 10:05Z) so the corrected SQL is what the DAG runs; a merge without the sync changes nothing.
3. Let the next scheduled shipment_marts run (the hourly run at :15) rebuild mart.fct_shipments from raw.orders; do not trigger extra manual runs, because agg_delivery_kpis appends a row per run keyed on the current hour and a manual run plus the scheduled run would leave two rows for the same kpi_hour.
4. If the sync cannot land before the next scheduled run, trigger the DAG once manually instead of waiting, and expect a duplicate kpi_hour row to clean up.
5. After the run, repair the three wrong mart.delivery_kpis rows for kpi_hour 10:00, 11:00 and 12:00 (computed from 48, 67 and 79 shipments) by replacing them with values recomputed from raw.orders for the matching 96-hour windows, or mark those hours invalid if the dashboard owner prefers not to rewrite history; this is the dashboard/data-eng owner's decision.
6. Leave the FAIL rows in ops.dq_results as the incident record.

### Impact of the change

mart.fct_shipments returns to ~3465 rows and the row_count_fct gate passes again; agg_delivery_kpis and publish_kpis then serve complete shipment data to the On-Time Delivery dashboard and eta-api. Until the fix lands, the mart holds only ~96 minutes of orders (83 rows) and the three KPI rows for 10:00-12:00 remain wrong.

Components touched: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The merge lands but the dags/ and sql/ sync does not, so the next scheduled run still executes the 96 MINUTE SQL and the mart stays truncated. | medium | Confirm the SQL in the Composer bucket contains INTERVAL 96 HOUR before the next scheduled run, and check the run's BigQuery job text. |
| A manual DAG run in addition to the scheduled run appends a second mart.delivery_kpis row for the same kpi_hour, and delivery_kpis_latest picks between them arbitrarily. | medium | Run the DAG at most once; if a manual run was needed, delete the duplicate kpi_hour row as part of the data correction. |
| Recomputed KPI rows for 10:00-12:00 are approximate because the mart is rebuilt from raw.orders as of now and late-arriving orders cannot be excluded exactly. | medium | Have the dashboard owner approve the recomputation or choose to mark those hours invalid instead. |
| eta-api may cache the KPI snapshot and keep serving the truncated values after the mart is fixed. | low | Check eta-api responses after the next scheduled run; no eta-api logs were available to confirm caching behaviour. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments after the next scheduled shipment_marts run | ~3465 rows, back near the 3470 threshold and the 3441-3465 range of the 07:15-09:15Z runs |
| ops.dq_results for check_name='row_count_fct' on the first scheduled shipment_marts run after the sync | status PASS with observed near 3465 |
| SELECT * FROM mart.delivery_kpis_latest | the latest kpi_hour with shipments near 3465, not 48/67/79 |
| SQL text of the fct_shipments task in the Composer bucket | contains INTERVAL 96 HOUR |

### Rollback

Revert the one-line change in sql/fct_shipments.sql and re-sync dags/ and sql/ to the Composer bucket.

Roll back when: The first scheduled run after the sync still fails row_count_fct or mart.fct_shipments row count is not restored to ~3465.

### Alternatives not chosen

- Raise or lower the row_count_fct threshold to match the smaller mart.: The mart genuinely holds only ~96 minutes of orders; relaxing the gate would hide wrong data rather than fix it.
- Backfill mart.fct_shipments manually with a one-off query.: The table is CREATE OR REPLACE from raw.orders, so the next scheduled run after the code fix rebuilds it; a manual backfill would be overwritten and would add a duplicate kpi_hour row.
- Wait for the next scheduled run without changing the SQL.: The 96 MINUTE filter is still in HEAD and in the Composer bucket, so every run keeps rebuilding a truncated mart.

### Later

- Code change: Make the dq_checks task fail the DAG run when row_count_fct fails so publish_kpis does not publish a truncated mart; today the gate fails in ops.dq_results while shipment_marts tasks report success.
- Code change: Add a CI check or test on the lookback unit / resulting row count in sql/fct_shipments.sql so a HOUR-to-MINUTE change cannot merge again.
- Code change: If cutting bytes scanned is still wanted, do it with partition pruning or clustering while keeping the 96-hour window, and correct the comment claiming the window is shared with stg_scans (which uses 72 hours).

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
Commit 3e23fb9445f2 changed the fct_shipments lookback filter from INTERVAL 96 HOUR to INTERVAL 96 MINUTE (the comment still says 'lookback window (hours)'), so the mart is rebuilt each hour with only ~96 minutes of orders and the row_count_fct gate fails. [E8] [E15] [E6]

**Trigger:** commit 3e23fb9445f2 merged 2026-12-14T09:31:00Z and synced to Composer at 2026-12-14T10:05:00Z

**Failure observed directly:** [E15] [E13] [E13]

## Detection
The row_count_fct failure is not a monitoring artefact: mart.fct_shipments genuinely holds 83 rows instead of ~3465 because the lookback window was changed from 96 HOUR to 96 MINUTE, and the truncated mart is still being published to downstream consumers. [E20] [E20] [E8]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The mart is still being rebuilt with only a ~96-minute slice of orders and the DQ gate has failed on every hourly run since 10:29Z, with no fix applied. [E20] [E13] [E15]

## Impact
mart.fct_shipments has contained only the last ~96 minutes of orders since the 10:15Z run (83 rows vs 3465 at 09:30Z), so agg_delivery_kpis/publish_kpis and the downstream tier-1 eta-api have been serving incomplete shipment data for roughly two hours; the full history is still in raw.orders (1694 orders in the last 96 hours) so it is recoverable, but until the interval is fixed and the mart backfilled the truncation persists. [E13] [E20] [E19]

Affected components: `bq/mart.fct_shipments`, `composer/shipment_marts`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: A tier-1 mart (mart.fct_shipments) that feeds the tier-1 cloudrun/eta-api has been rebuilt with only ~2% of its rows for three consecutive hourly runs, so downstream KPIs and the ETA API are served incomplete shipment data; the DQ gate is failing and the condition is ongoing, though no customer-facing outage is evidenced. [E19] [E20] [E13]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141019-713 | separate | Cloud Run ETA API TLS certificate expiry notice (20 days, auto-renewing, P4) is a routine certificate lifecycle warning with no causal link to the mart lookback change; no eta-api warnings were logged in the window. |

## Causal chain
1. Commit 3e23fb9445f2 changes the fct_shipments lookback from 96 HOUR to 96 MINUTE (2026-12-14T09:31:00Z) [E8] [E8]
2. dags/ and sql/ are synced to the Composer environment bucket, making the new SQL live (2026-12-14T10:05:00Z) [E6]
3. The 10:15Z shipment_marts run rebuilds mart.fct_shipments with only ~96 minutes of orders (48 rows vs 3465 at 09:30Z) (2026-12-14T10:29:10Z) [E20] [E13]
4. The row_count_fct DQ gate fails and the alert fires; the truncated mart is published downstream to eta-api (2026-12-14T10:30:10Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T09:30:00Z | Commit 3e23fb9445f2 authored, changing the lookback interval to 96 MINUTE | E8 |
| 2026-12-14T09:31:00Z | Commit merged to data-platform main | E6 |
| 2026-12-14T09:30:13Z | Last passing row_count_fct check (3465 rows) from the 09:15Z run | E20 |
| 2026-12-14T10:05:00Z | dags/ and sql/ synced to Composer, deploying the changed SQL | E6 |
| 2026-12-14T10:29:10Z | First failing row_count_fct check: 48 rows vs threshold 3470 | E20 |
| 2026-12-14T10:30:10Z | Alert ALR-12141030-125 fires on the DQ gate | E1 |
| 2026-12-14T12:28:11Z | Third consecutive failing check (79 rows); mart still truncated | E20 |

## Hypotheses considered
- **SUPPORTED**: Commit 3e23fb9445f2 changed the fct_shipments lookback from 96 HOUR to 96 MINUTE, truncating the mart and failing the row_count_fct gate. The diff shows the unit change, the mart holds 83 rows matching the 91 orders in the last 96 minutes, and the first failing run is the first run after the 10:05Z DAG sync while all tasks report success. [E8] [E13] [E20]
- **REFUTED**: Upstream ingestion stopped delivering orders (dataflow hot key at 08:55Z), starving fct_shipments. raw.orders volume is normal and rising through the day (18-51 orders per hour, 337 today, 1694 in the last 96 hours), so the source did not stop sending. [E14] [E13]
- **REFUTED**: The DQ check is a monitoring artefact or mis-specified threshold rather than a genuinely truncated mart. The mart itself contains only 83 rows, all updated at 12:24:40Z, versus 3465 rows at the last passing check, so the data really is missing. [E13] [E20]

## Confidence and gaps
The diff, the mart row count, the raw.orders volume and the DQ history all line up: the unit change in the lookback clause exactly reproduces the observed ~96-minute slice, and the first failure follows the DAG sync.

Missing evidence:
- No eta-api request/error logs were available (0 entries) to quantify external customer impact of the truncated mart.

Playbooks used: application_code_defect, data_pipeline, sql_transformation

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'row_count_fct' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-14T10:30:10Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:30:10Z', 'limit': 25})
  > DQ check row_count_fct on mart.fct_shipments FAILED: observed=48.0 threshold=3470
- **E6** (list_changes {'start': '2026-12-12T22:30:10Z'})
  > perf(fct_shipments): parameterise lookback window to cut bytes scanned
  > 2026-12-14T09:31:00Z [commit_merged] repo/data-platform
  > 2026-12-14T10:05:00Z [composer_dags_sync] composer/shipment_marts
  > Synced dags/ and sql/ to Composer environment bucket (build 4471, commit HEAD of main)
- **E8** (repo_show {'commit': '3e23fb9445f2'})
  > -WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 HOUR);
  > +WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > Date: 2026-12-14T09:30:00+00:00
- **E13** (query_warehouse {'sql': "SELECT 'mart_rows' k, COUNT(*)::VARCHAR v FROM mart.fct_shipments\nUNION ALL SELECT 'mart_min_updated', MIN(updated_at)::VARCHAR FROM mart.fct_shipments\nUNION ALL SELECT 'mart_max_updated', MAX(updated_at)::VARCHAR FROM mart.fct_shipments\nUNION ALL SELECT 'raw_orders_last_96min', COUNT(*)::VARCHAR FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T10:54:00Z'\nUNION ALL SELECT 'raw_orders_last_96h', COUNT(*)::VARCHAR FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-12T12:35:00Z'\nUNION ALL SELECT 'raw_orders_today', COUNT(*)::VARCHAR FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T00:00:00Z'"})
  > mart_rows | 83
  > raw_orders_last_96h | 1694
  > raw_orders_last_96min | 91
- **E14** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', created_ts) hr, COUNT(*) n FROM raw.orders WHERE created_ts >= TIMESTAMP '2026-12-14T04:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 51
- **E15** (repo_grep {'pattern': 'INTERVAL 96|lookback'})
  > WHERE o.created_ts \>= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 96 MINUTE);
  > -- lookback window (hours) shared with stg_scans
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T06:00:00Z', 'limit': 30})
  > shipment_marts.fct_shipments success: 7
- **E19** (get_topology {'component': 'bq/mart.fct_shipments'})
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E20** (query_warehouse {'sql': "SELECT run_ts, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE check_name='row_count_fct' AND run_ts >= TIMESTAMP '2026-12-14T07:00:00Z' ORDER BY run_ts"})
  > 2026-12-14 10:29:10 | FAIL | 48.0 | 3470.0 | scheduled__2026-12-14T10:15:00Z
  > 2026-12-14 09:30:13 | PASS | 3465.0 | 3471.0 | scheduled__2026-12-14T09:15:00Z
  > 2026-12-14 12:28:11 | FAIL | 79.0 | 3466.0 | scheduled__2026-12-14T12:15:00Z
  > 2026-12-14 11:29:42 | FAIL | 67.0 | 3469.0 | scheduled__2026-12-14T11:15:00Z

## Usage
LLM calls: 13, input tokens: 143840, output tokens: 15235, tool calls: 25 (triage 8), wall time: 60.8s.
