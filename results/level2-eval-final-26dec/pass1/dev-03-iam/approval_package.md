# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis (and its upstream mart.fct_shipments) stopped being refreshed after the 12:15Z run; freshness rose monotonically from ~2 min to 182 min against a 90 min SLA, and the shipment_marts.fct_shipments task failed with 403 Access Denied on every hourly run from 13:15Z onward. |
| **Why** | The terraform apply at 13:02Z (commit 04c6b87a, SEC-482) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG can no longer write mart.fct_shipments and every hourly run fails with 403 bigquery.tables.updateData denied. |
| **What to change** | Permission change: Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 downgrade to dataViewer), apply it, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and mart.delivery_kpis. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Permission change

**PROPOSED, NOT APPLIED**

Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 downgrade to dataViewer), apply it, then re-run the shipment_marts DAG once to rebuild mart.fct_shipments and mart.delivery_kpis. [E5] [E7] [E12]

Why this fixes it: The 403 is bigquery.tables.updateData on mart.fct_shipments for principal sa-composer, and the only change that removed that permission is the terraform apply at 13:02Z that swapped the composer_mart_editor binding from dataEditor to dataViewer. Restoring the narrowest role that grants write on dataset mart for that one service account removes the cause; the DAG code and SQL are unchanged and were succeeding before the apply. The missed hours are then repaired by one re-run, not by new code.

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

- `terraform/iam.tf`: Restores the write role on dataset mart for sa-composer only, which is the permission the fct_shipments job needs; the binding name and member are unchanged so the plan is a single in-place role change.

Confirm first:

- [ ] Confirm the SEC-482 owner agrees to revert the least-privilege change on dataset mart for sa-composer.
- [ ] Confirm no other IAM change is in flight on dataset mart that would be overwritten by the apply.

### Steps for the engineer

1. Confirm with the SEC-482 owner (platform-infra / Sara Lindqvist) that the least-privilege change is being reverted for now, and that the mart write role is required by the shipment_marts DAG.
2. Review the terraform plan: it must show exactly one change, google_bigquery_dataset_iam_member.composer_mart_editor role dataViewer -> dataEditor, with 0 to add and 0 to destroy.
3. Apply the change through the normal terraform pipeline (platform-infra-ci) and confirm the SetIamPolicy event on dataset mart shows roles/bigquery.dataEditor added for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com.
4. Re-run the shipment_marts DAG once for the current hour (a single manual run, not a backfill of 13:15/14:15/15:15Z): stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis must all succeed.
5. Verify mart.fct_shipments and mart.delivery_kpis now carry a row with kpi_hour at the current hour and that freshness_minutes for bq/mart.delivery_kpis drops back under the 90 minute SLA.
6. Record the 13:15Z, 14:15Z and 15:15Z hours as a known gap in mart.delivery_kpis and hand the decision on whether to rebuild those hours to the dashboard owner: agg_delivery_kpis inserts a row stamped with CURRENT_TIMESTAMP(), so repeating those runs would write rows for now, not for the missed hours.

### Impact of the change

sa-composer regains write on dataset mart, so the hourly shipment_marts build can refresh mart.fct_shipments and mart.delivery_kpis again and the On-Time Delivery dashboard stops serving data frozen at 12:25/12:27Z. Without it every hourly run keeps failing with 403 and the freshness gap grows past the 90 minute SLA.

Components touched: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring dataEditor re-grants write on all tables in dataset mart to sa-composer, which is what SEC-482 was trying to reduce. | medium | Scope the revert to this one binding and one service account, get the SEC-482 owner's sign-off, and track the narrower custom role as a follow-up. |
| Re-running the DAG more than once, or backfilling the missed hours, inserts extra rows into mart.delivery_kpis because agg_delivery_kpis appends a row stamped with CURRENT_TIMESTAMP(). | medium | Run the DAG exactly once for the current hour; treat 13:15/14:15/15:15Z as a gap and leave any backfill to the dashboard owner. |
| The terraform apply is picked up by another concurrent change and the plan is not the single expected role swap. | low | Check the plan output before apply: exactly 1 to change, 0 to add, 0 to destroy, on composer_mart_editor only. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan for terraform/iam.tf | 1 to change, 0 to add, 0 to destroy: composer_mart_editor role dataViewer -> dataEditor |
| IAM policy on dataset mart after apply | serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com holds roles/bigquery.dataEditor |
| shipment_marts DAG run after the change | fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed; no 403 bigquery.tables.updateData in the task logs |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back below the 90 minute SLA after the run (was 182.13 at 15:30Z) |
| mart.delivery_kpis latest row | one new row with kpi_hour at the current hour and computed_at after the re-run |

### Rollback

Revert the terraform change back to roles/bigquery.dataViewer for composer_mart_editor and apply, which returns sa-composer to read-only on dataset mart.

Roll back when: The SEC-482 owner rejects the revert, or the restored role is found to grant access beyond dataset mart.

### Alternatives not chosen

- Grant a narrower custom role with only bigquery.tables.updateData on dataset mart instead of dataEditor.: It is the better long-term shape, but it needs a new role definition and testing; restoring the role known to work is the smallest change that unblocks the hourly build now, and the custom role belongs in follow-ups.
- Change the DAG to write to a different dataset or table that sa-composer can still write.: That changes the contract with the dashboard and the downstream views for no reason; the failure is a permission regression, not a design problem.
- Backfill the 13:15Z, 14:15Z and 15:15Z runs to close the gap.: agg_delivery_kpis stamps rows with CURRENT_TIMESTAMP(), so repeated runs would write several rows for the current hour and none for the missed hours; the gap must be handled by the dashboard owner.

### Later

- Permission change: Re-do SEC-482 properly: give sa-composer a role that allows writing mart tables (e.g. a custom role with bigquery.tables.updateData / bigquery.tables.create on dataset mart) instead of dataViewer, and test the shipment_marts DAG in a non-prod project before applying.
- Code change: Add a preflight check in the shipment_marts DAG (or a CI check on terraform/iam.tf) that fails fast when sa-composer lacks write on dataset mart, so an IAM change cannot silently break the hourly build.
- Data correction: Decide with the dashboard owner whether the 13:15Z, 14:15Z and 15:15Z KPI hours should be backfilled; if so, it needs a backfill that writes the correct kpi_hour rather than CURRENT_TIMESTAMP().

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The terraform apply at 13:02Z (commit 04c6b87a, SEC-482) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG can no longer write mart.fct_shipments and every hourly run fails with 403 bigquery.tables.updateData denied. [E12] [E7] [E5]

**Trigger:** terraform apply 2026-12-13T13:02:00Z / SetIamPolicy 13:03Z from commit 04c6b87a (SEC-482)

**Failure observed directly:** [E5] [E16] [E7]

## Detection
A real permission regression broke the hourly mart build: three consecutive runs failed with 403 on mart.fct_shipments, the tier-1 tables are stale well past their 90 minute SLA and nothing has recovered on its own, so someone must restore write access and re-run the failed hours. [E5] [E1] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 403 write denials recur on every hourly run through 15:26Z, the marts remain frozen at their 12:25/12:27Z contents and freshness is still climbing at 15:30Z, so the stale data is still being served to the dashboard. [E6] [E17] [E4]

## Impact
mart.fct_shipments and mart.delivery_kpis have not been refreshed since the 12:15Z run (last rows 12:25:44 and 12:27:52), so the tier-1 on-time dashboard shows stale delivery KPIs; the 13:15, 14:15 and 15:15Z runs are failed and not made good, and the gap widens each hour until write access is restored and the runs are re-run. [E17] [E17] [E6]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: A tier-1 table with a 90 minute SLA has been stale for roughly 3 hours (freshness 182 min at 15:30Z) with ongoing impact, and the tier-1 looker/ontime-dashboard downstream is being served stale delivery KPIs; the break is not self-healing and requires an IAM fix plus backfill. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the first manifestation of the same 403 write denial that starves the mart. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossing 90 min at 14:06Z is the direct upstream consequence of the same failed fct_shipments task. |
| ALR-12131331-713 | separate | ETA API managed certificate expiring in 20 days with automatic renewal is a routine P4 notice unrelated to the mart write failure. |

## Causal chain
1. Commit 04c6b87a changes the composer_mart_editor binding on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer for sa-composer. (2026-12-13T11:05:00Z) [E12] [E9]
2. Terraform apply and SetIamPolicy remove dataEditor and add dataViewer for sa-composer on dataset mart. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15Z shipment_marts run reaches fct_shipments and its BigQuery job is refused with 403 bigquery.tables.updateData on mart.fct_shipments; the task fails after 3 tries. (2026-12-13T13:19:30Z) [E5] [E16]
4. Downstream tasks agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not refreshed and stays at its 12:27:52 content. (2026-12-13T13:24:50Z) [E11] [E17]
5. The 14:15Z and 15:15Z runs fail the same way, freshness climbs past the 90 minute SLA and the freshness alerts fire. (2026-12-13T14:06:00Z) [E6] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87a (SEC-482) changes sa-composer's mart role from dataEditor to dataViewer in terraform/iam.tf. | E9 |
| 2026-12-13T12:25:44Z | Last successful fct_shipments write to mart.fct_shipments (12:15Z run). | E17 |
| 2026-12-13T12:27:52Z | Last successful refresh of mart.delivery_kpis. | E17 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades composer_mart_editor to roles/bigquery.dataViewer. | E7 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes dataEditor and adds dataViewer for sa-composer. | E7 |
| 2026-12-13T13:19:30Z | First 403 Access Denied on mart.fct_shipments from the 13:15Z run. | E5 |
| 2026-12-13T14:06:00Z | Freshness alert ALR-12131405-511 fires at 97.1 minutes. | E1 |
| 2026-12-13T15:26:35Z | Third consecutive hourly fct_shipments failure (15:15Z run) ends. | E6 |

## Hypotheses considered
- **SUPPORTED**: The terraform/IAM change at 13:02Z downgraded sa-composer on dataset mart from dataEditor to dataViewer, so shipment_marts.fct_shipments can no longer write mart.fct_shipments.. The role change precedes the first 403 by 16 minutes, the denied permission is exactly bigquery.tables.updateData on mart.fct_shipments, the principal is sa-composer, and staging writes by the same identity still succeed. [E7] [E5] [E16]
- **REFUTED**: A code defect in the shipment_marts DAG or agg_delivery_kpis.sql broke the mart build.. The only commit in the last 36 hours touched terraform/iam.tf, and the failing jobs fail at the permission check with zero slot usage rather than producing wrong results. [E9] [E16]
- **REFUTED**: Upstream source data stalled so the mart had nothing to refresh from.. stg_scans succeeds every hour and the failure is a 403 on the write destination, not an empty or late input. [E11] [E16]
- **REFUTED**: A BigQuery platform issue caused the write failures.. No provider status-page incidents overlap the window, and only this one principal/dataset combination is refused while other jobs on the same service succeed. [E8] [E16]

## Confidence and gaps
The IAM change, the exact denied permission, the affected principal and the onset timing all line up, and the alternative layers (code, upstream data, provider) are each contradicted by retrieved evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[0]: 16; hypotheses_considered[1]: 36

Playbooks used: auth_permissions_connectivity, application_code_defect, data_pipeline, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
  > "fired_at": "2026-12-13T14:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Permission bigquery.tables.updateData denied on table nw-data-prod:mart.fct_shipments
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > start=2026-12-13T15:25:45Z | end=2026-12-13T15:26:35Z | dag_id=shipment_marts | task_id=fct_shipments
  > error=google.api_core.exceptions: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
  > shipment_marts.fct_shipments failed: 3
  > start=2026-12-13T14:25:34Z | end=2026-12-13T14:26:18Z | dag_id=shipment_marts | task_id=fct_shipments
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E9** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 20})
  > iam: least-privilege for sa-composer on mart (SEC-482)
  > terraform/iam.tf | 2 +-
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:00:00Z', 'limit': 30})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.stg_scans success: 5
- **E12** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
- **E16** (list_warehouse_jobs {'start': '2026-12-13T12:30:00Z', 'limit': 25})
  > error_result=403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans | destination=staging.stg_scans
  > destination=mart.fct_shipments | reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=221
  > ERROR PATTERNS:
  x9 403 Access Denied: Table nw-data-prod:mart.fct_shipments
- **E17** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, MAX(updated_at) AS max_ts, COUNT(*) AS n FROM mart.fct_shipments UNION ALL SELECT 'mart.delivery_kpis', MAX(computed_at), COUNT(*) FROM mart.delivery_kpis"})
  > mart.fct_shipments | 2026-12-13 12:25:44 | 3490
  > mart.delivery_kpis | 2026-12-13 12:27:52 | 106

## Usage
LLM calls: 10, input tokens: 136683, output tokens: 11584, tool calls: 23 (triage 8), wall time: 50.6s.
