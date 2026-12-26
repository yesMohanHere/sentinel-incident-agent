# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis (and mart.fct_shipments) freshness crossed the 90-minute SLA at 14:06Z and kept climbing to 182 minutes by 15:30Z; the hourly shipment_marts DAG's fct_shipments task fails with 403 Access Denied on mart.fct_shipments, leaving agg_delivery_kpis, dq_checks and publish_kpis upstream_failed and both tables frozen at 12:25-12:27Z. |
| **Why** | A terraform apply at 13:02Z (commit 04c6b87, SEC-482 least-privilege) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG can no longer write mart.fct_shipments (403 bigquery.tables.updateData) and the mart refresh has failed every hour since. |
| **What to change** | Permission change: Restore sa-composer's write access on dataset mart by reverting the terraform binding composer_mart_editor from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and append the missing KPI hour. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `iam/sa-composer` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Permission change

**PROPOSED, NOT APPLIED**

Restore sa-composer's write access on dataset mart by reverting the terraform binding composer_mart_editor from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and append the missing KPI hour. [E7] [E9] [E11]

Why this fixes it: The 403 bigquery.tables.updateData on mart.fct_shipments began two minutes after the terraform apply that downgraded sa-composer on dataset mart to dataViewer, and the same principal's other jobs (stg_scans into staging) still succeed. The refused operation is a write to mart, so the narrowest role that grants it for that identity and dataset only is the dataEditor binding that was there before; restoring it removes the cause rather than retrying around it. The SEC-482 intent (no broader access than needed) is preserved because the binding stays scoped to dataset mart and the single service account.

Component: `iam/sa-composer` (owner: platform-infra). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/terraform/iam.tf
+++ b/terraform/iam.tf
@@ -1,7 +1,7 @@
 # IAM bindings for data platform service accounts (managed by platform-infra)
 resource "google_bigquery_dataset_iam_member" "composer_mart_editor" {
   dataset_id = "mart"
-  role       = "roles/bigquery.dataViewer"
+  role       = "roles/bigquery.dataEditor"
   member     = "serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com"
 }
 
````

- `terraform/iam.tf`: Reverts the SEC-482 downgrade for this one binding so sa-composer can again write mart.fct_shipments and mart.delivery_kpis; the binding remains scoped to dataset mart and this single service account.

Confirm first:

- [ ] Confirm with the SEC-482 owner (platform-infra / commit author) that sa-composer still needs write access to dataset mart, since the downgrade was deliberate.
- [ ] Confirm no other change is in flight on terraform/iam.tf that would conflict with the revert.

### Steps for the engineer

1. Confirm with the SEC-482 owner (platform-infra / the commit author) that the mart write is still required by the shipment_marts DAG, so the revert is agreed rather than unilateral; note that the ticket search for SEC-482 returned no ticket, so the intent must be confirmed with a person.
2. Edit terraform/iam.tf as above, run terraform plan and confirm it shows exactly one change: composer_mart_editor role dataViewer -> dataEditor on dataset mart, with no other IAM diff.
3. Apply the plan (or have platform-infra-ci apply it) and verify in the audit log that SetIamPolicy on dataset mart re-adds roles/bigquery.dataEditor for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com.
4. Re-run the shipment_marts DAG once for the current hour (a single manual run, not a backfill of 13:15/14:15/15:15Z): fct_shipments is CREATE OR REPLACE so it is safe to repeat, and agg_delivery_kpis inserts one row stamped with the current hour, so repeating several missed runs would write several rows for the current hour and none for the missed hours.
5. Treat the missed KPI hours (13:15Z, 14:15Z, 15:15Z runs) as a known gap in mart.delivery_kpis and hand the decision on whether to rebuild them to the dashboard owner / data-eng, since agg_delivery_kpis.sql stamps CURRENT_TIMESTAMP() and cannot be re-run for a past hour without a code change.
6. Confirm the dashboard's freshness metric drops back under the 90-minute SLA after the run completes.

### Impact of the change

sa-composer regains write access to dataset mart, so the hourly shipment_marts DAG can refresh mart.fct_shipments and mart.delivery_kpis again and the tier-1 on-time delivery dashboard stops serving ~3-hour-stale KPIs. Without this, every hourly run keeps failing with 403 and the SLA breach keeps growing.

Components touched: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring dataEditor on dataset mart also lets sa-composer delete or overwrite any table in mart, which is broader than the single fct_shipments write. | low | The binding is limited to dataset mart and this one service account, and it is the exact role that was in place and working before the SEC-482 change; if SEC-482 requires tighter scope, follow up with a table-level binding instead of widening further. |
| Re-running the DAG more than once (or backfilling the missed hours) inserts duplicate rows into mart.delivery_kpis, because agg_delivery_kpis.sql appends with CURRENT_TIMESTAMP(). | medium | Run the DAG exactly once for the current hour; leave the missed hours as a documented gap for the dashboard owner to decide on, and do not trigger a backfill until the SQL is made idempotent. |
| The terraform apply is reverted by another pipeline run or the SEC-482 change is re-applied, bringing the 403 back. | low | Confirm with the SEC-482 owner before applying and record the decision on the change; watch the next hourly run for a repeat 403. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan output for terraform/iam.tf | Exactly one change: google_bigquery_dataset_iam_member.composer_mart_editor role dataViewer -> dataEditor; 0 to add, 0 to destroy. |
| Audit log / IAM policy on dataset mart after apply | roles/bigquery.dataEditor present for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com. |
| Manual shipment_marts run: task states and BigQuery job error_result | fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed; no 403 bigquery.tables.updateData in the job error_result. |
| MAX(updated_at) on mart.fct_shipments and MAX(kpi_hour) on mart.delivery_kpis | Both advance past the frozen 12:25-12:27Z values to the current hour. |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | Falls back below the 90-minute SLA after the run. |

### Rollback

Revert the terraform/iam.tf edit back to roles/bigquery.dataViewer and re-apply, restoring the SEC-482 state; no data is destroyed by the revert itself.

Roll back when: If the SEC-482 owner objects to the restored write access, or if the apply produces any IAM diff beyond the single composer_mart_editor role change.

### Alternatives not chosen

- Grant a narrower table-level role on mart.fct_shipments and mart.delivery_kpis only.: It is a larger terraform change than restoring the binding known to work, and the DAG also writes mart.delivery_kpis; the dataset-scoped dataEditor binding is the smallest change that restores the prior working state.
- Wait for the next scheduled run to self-heal.: The 403 has repeated on every hourly run since the apply with no self-recovery, and freshness is already past the 90-minute SLA by hours.
- Backfill the 13:15, 14:15 and 15:15Z runs after the fix.: agg_delivery_kpis.sql stamps CURRENT_TIMESTAMP(), so three backfilled runs would write three rows for the current hour and none for the missed hours; the missed hours must be a gap until the SQL is made idempotent.

### Later

- Code change: Make agg_delivery_kpis.sql idempotent per hour (e.g. MERGE or DELETE+INSERT keyed on kpi_hour, or derive kpi_hour from the run's logical date) so a re-run or backfill cannot duplicate rows and missed hours can be rebuilt.
- Configuration change: Add a freshness/SLA check on mart.delivery_kpis that alerts on the first missed hourly refresh instead of hours later, and wire sla_miss_callback in dags/shipment_marts.py (currently None).
- Code change: Add a terraform plan review or CI check that flags removal of a BigQuery dataEditor binding used by a DAG's write tasks, so least-privilege changes are validated against actual job principals before apply.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
A terraform apply at 13:02Z (commit 04c6b87, SEC-482 least-privilege) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG can no longer write mart.fct_shipments (403 bigquery.tables.updateData) and the mart refresh has failed every hour since. [E7] [E15] [E9]

**Trigger:** terraform apply of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 (SEC-482) at 2026-12-13T13:02:00Z, removing roles/bigquery.dataEditor from sa-composer on dataset mart

**Failure observed directly:** [E9] [E11] [E7]

## Detection
A real permission regression broke the hourly mart refresh: the write task fails with 403 on every run since 13:15Z, downstream tasks are upstream_failed, and the tier-1 delivery KPI table has been stale past its 90-minute SLA for hours with no self-recovery. [E1] [E6] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 403 write denials recur on every hourly run through 15:26Z, freshness is still rising (182 min at 15:30Z), and both mart tables still hold data only up to 12:25-12:27Z, so the tier-1 dashboard is serving ~3-hour-stale KPIs. [E4] [E17] [E9]

## Impact
mart.fct_shipments and mart.delivery_kpis have received no new data since 12:25-12:27Z, so the tier-1 on-time delivery dashboard shows stale KPIs and the 90-minute SLA is breached by hours; three hourly runs (13:15, 14:15, 15:15Z) failed and will keep failing until the write permission is restored, and the missed hours must be backfilled. [E17] [E6] [E3]

Affected components: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis, SLA fresh within 90 min) is stale by roughly 3 hours and still worsening, and its tier-1 consumer looker/ontime-dashboard is serving frozen KPIs; the hourly runs are failing and nothing has recovered on its own. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the same 403 write denial that blocks the mart refresh. |
| ALR-12131331-713 | separate | ETA API TLS certificate expiry notice (20 days, automatic renewal) is an unrelated P4 housekeeping signal. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed the same 90-minute threshold at the same minute, caused by the same failed fct_shipments writes. |

## Causal chain
1. Commit 04c6b87 (SEC-482) changes the composer_mart_editor binding for sa-composer on dataset mart from dataEditor to dataViewer. (2026-12-13T11:05:00Z) [E13] [E15]
2. Terraform apply and SetIamPolicy remove roles/bigquery.dataEditor from sa-composer on dataset mart, leaving only dataViewer. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15Z shipment_marts run's fct_shipments BigQuery job, run as sa-composer, is refused with 403 bigquery.tables.updateData on mart.fct_shipments on all three attempts. (2026-12-13T13:19:11Z) [E11] [E9]
4. fct_shipments ends failed, so agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed and mart.delivery_kpis is not refreshed. (2026-12-13T13:25:08Z) [E12] [E12]
5. The same 403 repeats on the 14:15Z and 15:15Z runs, so mart.fct_shipments and mart.delivery_kpis stay frozen at 12:25-12:27Z and freshness climbs past the 90-minute SLA. (2026-12-13T15:26:35Z) [E17] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 (SEC-482) changes sa-composer's mart role from dataEditor to dataViewer in terraform/iam.tf. | E13 |
| 2026-12-13T12:27:52Z | Last successful refresh of mart.delivery_kpis (fct_shipments last row 12:25:44Z). | E17 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart to roles/bigquery.dataViewer. | E7 |
| 2026-12-13T13:19:30Z | First 403 Access Denied on mart.fct_shipments write by sa-composer (run 13:15Z, try 1/3). | E9 |
| 2026-12-13T13:25:08Z | agg_delivery_kpis, dq_checks and publish_kpis marked upstream_failed for the 13:15Z run. | E12 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires (97.1 min > 90 min SLA); mart.fct_shipments freshness alert fires the same minute. | E1 |
| 2026-12-13T15:26:35Z | Third consecutive hourly run fails with the same 403 on mart.fct_shipments. | E6 |
| 2026-12-13T15:30:00Z | mart.delivery_kpis freshness reaches 182.13 minutes, still rising. | E4 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 terraform/IAM change downgraded sa-composer from dataEditor to dataViewer on dataset mart, so the shipment_marts DAG can no longer write mart.fct_shipments (403 updateData), leaving fct_shipments and delivery_kpis stale past SLA.. The IAM change at 13:02-13:03Z precedes the first 403 at 13:19:30Z; the refused permission (bigquery.tables.updateData) is exactly what dataViewer lacks; the same principal's read/staging jobs still succeed; the 403 repeats on every hourly run. [E7] [E9] [E11]
- **REFUTED**: A code or SQL defect in the shipment_marts DAG or agg_delivery_kpis.sql released shortly before the alert broke the mart refresh.. No code/SQL change appears in the change log for the window, the staging task still succeeds with the same code, and the failure is a write-permission 403 rather than a query or data error. [E7] [E12]
- **REFUTED**: A BigQuery platform/vendor issue or prod-batch reservation capacity problem delayed or failed the mart refresh.. No provider incidents overlap the window, and other jobs on the same reservation and principal complete normally with normal slot usage; the errors are accessDenied, not quota or backend errors. [E8] [E11] [E11]

## Confidence and gaps
The IAM downgrade is recorded in the audit log two minutes before the first 403, the denied permission matches exactly what the removed role granted, the same principal's other jobs still succeed, and the failure repeats on every hourly run with no competing change or provider incident.

Playbooks used: auth_permissions_connectivity, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
  > "fired_at": "2026-12-13T14:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > shipment_marts.fct_shipments failed: 3
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > 2026-12-13T13:02:00Z [terraform_apply] iam/sa-composer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E9** (search_logs {'contains': '403|Access Denied|permission', 'start': '2026-12-13T00:00:00Z', 'order': 'oldest', 'limit': 8})
  > Permission bigquery.tables.updateData denied on table nw-data-prod:mart.fct_shipments
  > 2026-12-13T15:19:59Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
  > 2026-12-13T13:19:30Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
- **E11** (list_warehouse_jobs {'start': '2026-12-13T12:30:00Z', 'limit': 15})
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=206
  > durations: median=221s max=248s
  > error_result=403 Access Denied: Table nw-data-prod:mart.fct_shipments
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T12:00:00Z', 'limit': 20})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-13T13:15:00Z | try_number=0 | state=upstream_failed
  > task_id=stg_scans | run_id=scheduled__2026-12-13T14:15:00Z | try_number=1 | state=success
- **E13** (repo_log {'path': 'terraform/iam.tf', 'since': 'now-72h', 'limit': 5})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E15** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > +  role       = "roles/bigquery.dataViewer"
- **E17** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, MAX(updated_at) AS last_row FROM mart.fct_shipments UNION ALL SELECT 'mart.delivery_kpis', MAX(computed_at) FROM mart.delivery_kpis"})
  > mart.delivery_kpis | 2026-12-13 12:27:52
  > mart.fct_shipments | 2026-12-13 12:25:44

## Usage
LLM calls: 11, input tokens: 144020, output tokens: 10289, tool calls: 23 (triage 8), wall time: 44.3s.
