# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness_minutes crossed its 90-minute SLA threshold (97.1 at 14:06, rising to 182.13 at 15:30) because the hourly shipment_marts run stopped refreshing the table after 12:27:52; mart.fct_shipments freshness crossed the same threshold at the same time. |
| **Why** | The SEC-482 least-privilege IAM change downgraded sa-composer from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart, so the shipment_marts DAG's fct_shipments task is refused bigquery.tables.updateData on mart.fct_shipments and the downstream agg/publish tasks are upstream_failed, leaving mart.delivery_kpis stale. |
| **What to change** | Permission change: Restore write access for sa-composer on dataset mart by reverting the SEC-482 binding in terraform/iam.tf from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the three failed shipment_marts runs in order. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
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

Restore write access for sa-composer on dataset mart by reverting the SEC-482 binding in terraform/iam.tf from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the three failed shipment_marts runs in order. [E5] [E7] [E20]

Why this fixes it: The DAG's fct_shipments task writes mart.fct_shipments with CREATE OR REPLACE TABLE, which needs bigquery.tables.updateData; the SEC-482 apply removed dataEditor and left only dataViewer, so every hourly run since 13:15 is refused and the downstream agg_delivery_kpis/publish_kpis tasks are upstream_failed, leaving mart.delivery_kpis stale. Restoring the exact role that worked before the change (dataEditor on dataset mart for sa-composer only) removes the refusal at its source; the alternative of narrowing further is a decision for the SEC-482 owner, not an on-call repair.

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

- `terraform/iam.tf`: Revert the SEC-482 role change for sa-composer on dataset mart only, restoring the binding that was in place when the 11:15 and 12:15 runs succeeded. No other binding, dataset or identity is touched.

Confirm first:

- [ ] Confirm with the SEC-482 owner that restoring roles/bigquery.dataEditor for sa-composer on dataset mart is acceptable as a temporary measure.
- [ ] Confirm terraform plan shows only the single composer_mart_editor role change before applying.

### Steps for the engineer

1. Confirm with the SEC-482 owner (Sara Lindqvist / platform-infra) that the mart write access for sa-composer is being restored temporarily, and note that the least-privilege goal will be re-done in follow_ups.
2. Edit terraform/iam.tf as above, run terraform plan and confirm it shows exactly one change: google_bigquery_dataset_iam_member.composer_mart_editor dataViewer -> dataEditor, 0 to add, 0 to destroy.
3. Apply the plan (platform-infra-ci or an engineer with SetIamPolicy on dataset mart) and verify the dataset IAM policy now lists roles/bigquery.dataEditor for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com.
4. Re-run the three failed shipment_marts runs in dependency order, oldest first: scheduled__2026-12-13T13:15:00Z, then 14:15:00Z, then 15:15:00Z (clear the failed fct_shipments task instances so agg_delivery_kpis, dq_checks and publish_kpis run after them).
5. After the 15:15 run completes, confirm mart.fct_shipments and mart.delivery_kpis were rewritten and that freshness_minutes for mart.delivery_kpis has dropped back under the 90-minute SLA.
6. Check that mart.delivery_kpis has one row per kpi_hour for the missed hours and no duplicate kpi_hour rows from the re-runs; if duplicates appear, remove only the duplicate rows for the re-run hours.

### Impact of the change

sa-composer regains write access to dataset mart, so the hourly shipment_marts DAG can refresh mart.fct_shipments and mart.delivery_kpis again and the On-Time Delivery dashboard stops serving data more than three hours old. Cost of not acting: every hourly run keeps failing with 403, freshness keeps climbing past the 90-minute SLA, and the tier-1 dashboard stays stale.

Components touched: `iam/sa-composer`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `composer/shipment_marts`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring dataEditor on dataset mart widens sa-composer's access beyond what SEC-482 intended, re-opening the finding. | high | Treat it as a time-boxed restoration agreed with the SEC-482 owner; track the narrower custom role in follow_ups and revert to it once in place. |
| Re-running the 13:15, 14:15 and 15:15 runs appends rows to mart.delivery_kpis via INSERT INTO, so a partially successful earlier attempt could leave duplicate kpi_hour rows. | medium | Before re-running, check mart.delivery_kpis for rows with kpi_hour at or after the 13:00 hour; the last successful write was 12:27:52, so any later rows indicate a partial run to reconcile first. |
| Terraform state drift: someone may have changed the binding outside Terraform, so the plan could show more than one change. | low | Review terraform plan output before apply and stop if it shows anything other than the single composer_mart_editor role change. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan before apply | exactly 1 to change (composer_mart_editor dataViewer -> dataEditor), 0 to add, 0 to destroy |
| BigQuery dataset mart IAM policy after apply | roles/bigquery.dataEditor present for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com |
| Re-run of scheduled__2026-12-13T15:15:00Z shipment_marts | fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success, no 403 in task logs |
| freshness_minutes for bq/mart.delivery_kpis after the re-runs | back under the 90-minute SLA (well below 90, not the 182.13 seen at 15:30) |
| mart.delivery_kpis rows for the missed hours | one row per kpi_hour for the 13:00, 14:00 and 15:00 hours, no duplicate kpi_hour values |

### Rollback

Revert terraform/iam.tf to roles/bigquery.dataViewer for composer_mart_editor and apply, restoring the SEC-482 state; the DAG will fail with 403 again but no data is harmed.

Roll back when: The SEC-482 owner objects to the restoration, or the apply changes any binding other than composer_mart_editor, or the re-runs still fail with 403 after the policy shows dataEditor.

### Alternatives not chosen

- Grant a custom role with only bigquery.tables.updateData/create on dataset mart instead of dataEditor.: That is the right end state but needs a role definition and security sign-off; it is not the smallest change an on-call engineer can approve now, and the DAG is still stale.
- Wait for the next scheduled hourly run to pick up the fix.: Nothing will change until the IAM binding is restored; waiting only grows the staleness past the 90-minute SLA and leaves the three failed runs un-made-good.
- Change the DAG to write to a different dataset where sa-composer still has dataEditor.: It moves the tier-1 table and breaks the dashboard's contract; the refusal is a permission on mart, not a code defect.

### Later

- Permission change: Re-do SEC-482 with the smallest role that still lets shipment_marts write mart: e.g. a custom role with bigquery.tables.updateData/create on dataset mart only, or split the DAG so only the writer identity holds write access, agreed with the security owner.
- Code change: Add a preflight check in the shipment_marts DAG (or a scheduled canary) that verifies sa-composer can write mart before the hourly run, so a permission regression fails loudly at deploy time rather than as a stale tier-1 table.
- Configuration change: Add an alert on shipment_marts task failures (not only on table freshness) so a 403 on fct_shipments pages on-call on the first failed run instead of after the 90-minute SLA breach.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The SEC-482 least-privilege IAM change downgraded sa-composer from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart, so the shipment_marts DAG's fct_shipments task is refused bigquery.tables.updateData on mart.fct_shipments and the downstream agg/publish tasks are upstream_failed, leaving mart.delivery_kpis stale. [E7] [E13] [E12]

**Trigger:** terraform apply / SetIamPolicy at 13:02-13:03 from commit 04c6b87 "iam: least-privilege for sa-composer on mart (SEC-482)"

**Failure observed directly:** [E5] [E6]

## Detection
A real, still-ongoing failure: the shipment_marts DAG cannot write mart.fct_shipments (403 updateData denied) after the SEC-482 IAM downgrade, so the tier-1 mart.delivery_kpis table has been stale for over three hours and its 90-minute SLA is breached with no self-recovery. [E5] [E7] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 403 permission denials recur on every hourly run through 15:26:35, mart.delivery_kpis has not been written since 12:27:52, and freshness is still climbing (182.13 min at 15:30), so the table is still stale and three runs remain un-made-good. [E6] [E15] [E4]

## Impact
mart.delivery_kpis and mart.fct_shipments have not been refreshed since 12:27:52 / 12:25:44, so the tier-1 on-time dashboard is serving data more than three hours old; the 13:15, 14:15 and 15:15 hourly runs failed and are not made good. If unaddressed, staleness keeps growing and every subsequent hourly run fails. [E15] [E14] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: A tier-1 table (mart.delivery_kpis, 90-minute SLA) is stale beyond SLA with ongoing impact and its tier-1 downstream dashboard (looker/ontime-dashboard) is being served stale data; three hourly runs are lost. No evidence of wrong values or wider customer-facing corruption, so SEV2 rather than SEV1. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50 is the direct cause of the stale mart tables; the task failed with the 403 updateData denial. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed the same 90-minute threshold at the same minute, from the same failed fct_shipments task. |
| ALR-12131331-713 | separate | ETA API managed certificate expiry notice (20 days, auto-renew) is unrelated to the mart write-permission failure. |

## Causal chain
1. Commit 04c6b87 (SEC-482) changes the sa-composer binding on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer in terraform/iam.tf. (2026-12-13T11:05:00Z) [E13] [E12]
2. Terraform apply and SetIamPolicy on dataset mart remove dataEditor and add dataViewer for sa-composer. (2026-12-13T13:03:00Z) [E7]
3. The 13:15 shipment_marts run's fct_shipments task is refused bigquery.tables.updateData on mart.fct_shipments and fails after three tries. (2026-12-13T13:19:30Z) [E5] [E6]
4. agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not refreshed after 12:27:52. (2026-12-13T13:24:50Z) [E14] [E15]
5. Freshness of mart.delivery_kpis climbs past the 90-minute SLA and the alert fires at 97.1 minutes. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 'iam: least-privilege for sa-composer on mart (SEC-482)' changes the mart binding to dataViewer. | E13 |
| 2026-12-13T12:27:52Z | Last successful agg_delivery_kpis write to mart.delivery_kpis (12:15 run). | E15 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes dataEditor and adds dataViewer for sa-composer. | E7 |
| 2026-12-13T13:19:30Z | First 403 updateData denial on mart.fct_shipments from the 13:15 run. | E5 |
| 2026-12-13T13:25:50Z | Composer task-failure alert ALR-12131325-275 for shipment_marts.fct_shipments. | E2 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires at 97.1 minutes. | E1 |
| 2026-12-13T15:26:35Z | Third consecutive hourly fct_shipments failure (15:15 run) with the same 403. | E6 |
| 2026-12-13T15:30:00Z | mart.delivery_kpis freshness reaches 182.13 minutes, still rising. | E4 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 IAM downgrade of sa-composer on dataset mart removed write access, so shipment_marts.fct_shipments gets 403 updateData denied and mart.delivery_kpis goes stale.. The IAM change precedes the first 403 by 16 minutes, the denied permission is exactly the one removed, and the same task succeeded in the 12:15 run before the change. [E7] [E5] [E14]
- **REFUTED**: Upstream source data (raw.orders / scan events) stopped arriving, starving the DAG.. raw.orders is still receiving CDC rows up to 15:35:54, and stg_scans still succeeds in every run; the failure is a permission error, not missing input. [E17] [E14]
- **REFUTED**: BigQuery platform degradation or reservation capacity problem stalled the mart refresh.. No provider status incidents in the window and the only errors are 403 accessDenied on one table, while other tasks on the same service succeed. [E8] [E6]

## Confidence and gaps
The IAM change, the exact denied permission, the first refusal 16 minutes later, the last successful run before the change and the ongoing staleness all line up; no competing cause is supported.

Playbooks used: auth_permissions_connectivity, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
- **E2** (list_alerts {})
  > mart.fct_shipments freshness: threshold crossed.
  > Task shipment_marts.fct_shipments failed (run_id scheduled__2026-12-13T13:15:00Z).
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
  > 2026-12-13T14:10:00Z 102.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > start=2026-12-13T15:25:45Z | end=2026-12-13T15:26:35Z | dag_id=shipment_marts | task_id=fct_shipments
  > start=2026-12-13T13:24:25Z | end=2026-12-13T13:24:50Z | dag_id=shipment_marts | task_id=fct_shipments
  > reason: accessDenied
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E12** (repo_read_file {'path': 'terraform/iam.tf'})
  > role       = "roles/bigquery.dataViewer"
- **E13** (repo_log {'path': 'terraform/iam.tf', 'since': 'now-14d'})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:00:00Z', 'limit': 40})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > start=2026-12-13T12:19:33Z | end=2026-12-13T12:25:44Z | dag_id=shipment_marts | task_id=fct_shipments
  > shipment_marts.stg_scans success: 5
- **E15** (query_warehouse {'sql': "SELECT 'mart.delivery_kpis' AS tbl, MAX(computed_at) AS max_ts, COUNT(*) AS n FROM mart.delivery_kpis UNION ALL SELECT 'mart.fct_shipments', MAX(updated_at), COUNT(*) FROM mart.fct_shipments"})
  > mart.delivery_kpis | 2026-12-13 12:27:52 | 106
  > mart.fct_shipments | 2026-12-13 12:25:44 | 3490
- **E17** (query_warehouse {'sql': "SELECT MAX(_cdc_ts) AS max_cdc_ts, MAX(created_ts) AS max_created_ts, COUNT(*) FILTER (WHERE _cdc_ts > TIMESTAMP '2026-12-13 13:00:00') AS rows_since_13 FROM raw.orders"})
  > 2026-12-13 15:35:54 | 2026-12-13 15:34:46 | 143
- **E20** (repo_show {'commit': '04c6b87'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"

## Usage
LLM calls: 13, input tokens: 156783, output tokens: 13644, tool calls: 24 (triage 8), wall time: 55.8s.
