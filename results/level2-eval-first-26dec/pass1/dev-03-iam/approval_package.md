# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis (and mart.fct_shipments) stopped being refreshed: freshness_minutes climbed monotonically from 2.13 at 12:30Z to 182.13 at 15:30Z, crossing the 90-minute SLA and firing the P1 alert at 14:06Z with observed value 97.1. |
| **Why** | Terraform commit 04c6b87 (SEC-482) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer; after the apply at 13:02Z and SetIamPolicy at 13:03Z, the Composer task running as sa-composer can no longer write mart.fct_shipments, so the mart refresh fails with 403 bigquery.tables.updateData denied. |
| **What to change** | Code change: Restore sa-composer's write role on dataset mart by reverting the one-line change in terraform/iam.tf from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, apply it, then re-run shipment_marts once so mart.fct_shipments and mart.delivery_kpis are rebuilt. **(PROPOSED, NOT APPLIED)** |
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


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore sa-composer's write role on dataset mart by reverting the one-line change in terraform/iam.tf from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, apply it, then re-run shipment_marts once so mart.fct_shipments and mart.delivery_kpis are rebuilt. [E17] [E7] [E6]

Why this fixes it: The mart refresh fails because sa-composer lost bigquery.tables.updateData when commit 04c6b87 (SEC-482) downgraded its binding on dataset mart to dataViewer. Reverting that single binding restores exactly the permission the refused write needs, for that identity and that dataset only; the DAG's other bindings (staging, raw, jobUser) are untouched. Because the terraform state holds the downgraded role, the fix must be in terraform/iam.tf, not an out-of-band IAM edit that the next apply would undo.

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

- `terraform/iam.tf`: Revert the SEC-482 downgrade of the composer_mart_editor binding so sa-composer can write mart tables again. The whole resource block is included because the role line alone also appears in the analysts_mart_viewer binding; the analysts_mart_viewer binding keeps its dataViewer role.

Confirm first:

- [ ] Confirm the SEC-482 requester (security) and platform-infra approve restoring roles/bigquery.dataEditor for sa-composer on dataset mart, or agree an alternative before applying.
- [ ] Confirm no other terraform change is pending that would alter the composer_mart_editor binding at the same time.

### Steps for the engineer

1. Get sign-off from the SEC-482 requester (security) and platform-infra before applying, since this reverses an intentional least-privilege change; if they refuse, stop and escalate for an alternative design.
2. Edit terraform/iam.tf: set the composer_mart_editor role back to roles/bigquery.dataEditor, then run terraform plan and confirm it shows exactly one change (dataViewer -> dataEditor) on google_bigquery_dataset_iam_member.composer_mart_editor and nothing else.
3. Apply the plan via platform-infra-ci (terraform-ci) and confirm the dataset mart IAM policy now lists roles/bigquery.dataEditor for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com and no dataViewer binding for it.
4. Trigger exactly one run of the shipment_marts DAG (or let the next scheduled 15-past run do it) and let stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis complete in order; do not re-run the three failed runs individually, because agg_delivery_kpis is a plain INSERT INTO and would duplicate the current kpi_hour row.
5. Verify mart.fct_shipments and mart.delivery_kpis were rebuilt (max computed_at within the last hour), the freshness_minutes metric for bq/mart.delivery_kpis falls back under 90, and the P1 alert clears.
6. Record the 13:00-15:00Z kpi_hour gap in mart.delivery_kpis as a known gap and hand the backfill decision to data-eng and the dashboard owner; it cannot be faithfully reconstructed from the current fct_shipments snapshot.

### Impact of the change

sa-composer regains write access to dataset mart, so the hourly shipment_marts run can rebuild mart.fct_shipments and insert into mart.delivery_kpis again; the tier-1 on-time dashboard stops serving roughly 3-hour-stale KPIs and the P1 freshness alert clears. If nothing is done, every subsequent hourly run keeps failing with the same 403 and the mart stays frozen at its last successful refresh.

Components touched: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring roles/bigquery.dataEditor on dataset mart re-grants write access that SEC-482 deliberately removed, which security may consider a regression. | medium | Obtain explicit sign-off from the SEC-482 requester before apply, scope the grant to dataset mart and sa-composer only, and track the custom-role follow-up as the permanent least-privilege answer. |
| Re-running the three failed runs individually would insert duplicate rows into mart.delivery_kpis for the current kpi_hour, because agg_delivery_kpis is a plain INSERT INTO. | medium | Trigger exactly one run of shipment_marts after the permission is restored, and check SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY 1 HAVING COUNT(*) > 1 returns no rows for the current hour. |
| An out-of-band IAM grant without the terraform edit would be reverted by the next terraform apply, re-breaking the mart refresh. | medium | Land the terraform/iam.tf change and apply it through terraform-ci; treat any manual grant only as a temporary stopgap. |
| The 13:00-15:00Z kpi_hour rows remain missing from mart.delivery_kpis, so the hourly series has a gap even after the fix. | high | Document the gap and let data-eng and the dashboard owner decide whether a backfill is needed; do not fabricate rows from the current snapshot. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan after the edit | exactly one change: google_bigquery_dataset_iam_member.composer_mart_editor role dataViewer -> dataEditor, 0 to add, 0 to destroy |
| Dataset mart IAM policy after apply | roles/bigquery.dataEditor present for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com and no dataViewer binding for that member |
| shipment_marts task states for the single re-run | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success, no 403 in task logs |
| SELECT MAX(computed_at) FROM mart.delivery_kpis and freshness_minutes for bq/mart.delivery_kpis | max computed_at within the last hour and freshness_minutes back under 90, P1 alert cleared |
| SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY 1 HAVING COUNT(*) > 1 | no duplicate rows for the current kpi_hour |

### Rollback

Revert the one line in terraform/iam.tf back to roles/bigquery.dataViewer and re-apply through terraform-ci, then escalate to security and data-eng for an alternative design.

Roll back when: The SEC-482 requester rejects restoring dataEditor, or the restored role is flagged as broader than the security exception allows; note that reverting re-breaks the hourly mart refresh.

### Alternatives not chosen

- Grant roles/bigquery.dataEditor on dataset mart directly in the IAM console without the terraform edit: terraform state still holds dataViewer, so the next apply would remove the grant and re-break the mart refresh.
- Raise the freshness SLA threshold or add retries to the DAG: The data is stale because writes are refused with 403; a threshold or retry change hides the symptom and the mart stays frozen.
- Grant a broader project-level role to sa-composer: Wider than the refused operation needs; the fix only requires write access on dataset mart.

### Later

- Permission change: Pursue SEC-482's least-privilege goal properly: a custom role limited to bigquery.tables.get/create/updateData on dataset mart, or a dedicated service account for mart writes, so sa-composer does not need dataEditor.
- Code change: Make sql/agg_delivery_kpis.sql idempotent (MERGE or delete-and-insert per kpi_hour) so retries and re-runs cannot insert duplicate rows into mart.delivery_kpis.
- Code change: Add a check to the shipment_marts runbook (RB-101) and a pre-apply guard that flags terraform changes to dataset IAM bindings used by scheduled DAGs, and rename the misleading composer_mart_editor / composer_raw_viewer resources.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Terraform commit 04c6b87 (SEC-482) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer; after the apply at 13:02Z and SetIamPolicy at 13:03Z, the Composer task running as sa-composer can no longer write mart.fct_shipments, so the mart refresh fails with 403 bigquery.tables.updateData denied. [E17] [E7] [E13]

**Trigger:** terraform apply of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 (iam: least-privilege for sa-composer on mart, SEC-482) at 2026-12-13T13:02:00Z

**Failure observed directly:** [E5] [E6] [E7]

## Detection
The freshness breach is not a blip: the mart refresh has been failing on a permission error since the 13:15Z run, the tables have not been updated since 12:27Z, and the condition is still ongoing at the investigation clock. [E5] [E4] [E6]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 13:15Z, 14:15Z and 15:15Z shipment_marts runs all failed with the same 403 and the last failure is at 15:26:35Z, so the mart tables are still stale and the failed runs were never made good. [E6] [E15] [E4]

## Impact
mart.delivery_kpis and mart.fct_shipments have not been updated since the 12:15Z run (max computed_at 12:27:52Z / updated_at 12:25:44Z), so the tier-1 on-time dashboard is serving roughly 3-hour-stale delivery KPIs; the 13:15Z, 14:15Z and 15:15Z runs failed and remain un-backfilled, and every subsequent hourly run will fail until the write permission is restored. [E15] [E6] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: A tier-1 table with a 90-minute SLA has been stale for roughly 3 hours (last computed 12:27:52Z vs clock 15:35Z), the P1 alert fired, the tier-1 looker/ontime-dashboard downstream is served stale delivery KPIs, and the failure is ongoing with no automatic recovery. [E3] [E15] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the direct cause of the stale mart tables; the task log shows the 403 accessDenied on mart.fct_shipments. |
| ALR-12131331-713 | separate | TLS certificate expiry notice for eta-api is 20 days out with automatic renewal and has no causal link to the mart write permission failure. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed the same 90-minute threshold at the same minute (99.3) because the same blocked task writes that table. |

## Causal chain
1. Commit 04c6b87 (SEC-482) changes the composer_mart_editor binding for sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer. (2026-12-13T11:05:00Z) [E17] [E16]
2. Terraform applies the change and the dataset mart IAM policy is set, removing dataEditor and adding dataViewer for sa-composer. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15Z shipment_marts run starts; stg_scans succeeds, then fct_shipments (running as sa-composer) is refused write access to mart.fct_shipments. (2026-12-13T13:19:30Z) [E5] [E10]
4. fct_shipments exhausts its 3 retries and fails; agg_delivery_kpis, dq_checks and publish_kpis go upstream_failed, so mart.delivery_kpis is not refreshed. (2026-12-13T13:24:50Z) [E6] [E10]
5. Freshness of mart.delivery_kpis grows past 90 minutes and the P1 SLA alert fires; the 14:15Z and 15:15Z runs fail the same way. (2026-12-13T14:06:00Z) [E1] [E4] [E6]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 (SEC-482) downgrades sa-composer's role on dataset mart to dataViewer in terraform/iam.tf. | E16 |
| 2026-12-13T12:30:12Z | Last successful shipment_marts run completes (publish_kpis success); mart tables last refreshed. | E10 |
| 2026-12-13T13:02:00Z | Terraform apply changes the composer_mart_editor binding on dataset mart. | E7 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes dataEditor and adds dataViewer for sa-composer. | E7 |
| 2026-12-13T13:19:30Z | First 403 accessDenied on mart.fct_shipments from the 13:15Z run. | E5 |
| 2026-12-13T13:25:50Z | Composer task failure alert for shipment_marts.fct_shipments fires. | E2 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness SLA alert fires (observed 97.1 min); mart.fct_shipments freshness alert fires at the same minute. | E1 |
| 2026-12-13T15:26:35Z | Third consecutive hourly run fails with the same 403; freshness reaches 182.13 min at 15:30Z. | E6 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 IAM least-privilege change downgraded sa-composer from dataEditor to dataViewer on dataset mart, removing write access so shipment_marts.fct_shipments fails with 403 and the mart tables go stale.. The commit diff, the terraform apply and SetIamPolicy events at 13:02-13:03Z precede the first 403 at 13:19:30Z, the refused permission is exactly bigquery.tables.updateData on mart.fct_shipments, and the DAG runs as sa-composer. [E17] [E5] [E13]
- **REFUTED**: A code defect in the eta-api deploy at 12:09Z or in the shipment_marts DAG/SQL broke the mart refresh.. The eta-api deploy is a Cloud Run revision unrelated to the mart write path, and the failures are explicit 403 accessDenied errors rather than exceptions or wrong values from code. [E7] [E6]
- **REFUTED**: A GCP BigQuery platform incident or reservation capacity problem stalled the mart refresh.. No status-page incidents overlap the window, and the failures are permission errors, not 5xx, quota or slot errors. [E8] [E5]
- **REFUTED**: Upstream ingestion (raw.scan_events / raw.orders / datastream) stopped, starving the mart.. stg_scans still succeeds in every failing run, so upstream data is arriving; the block is at the write to mart.fct_shipments. [E10] [E5]

## Confidence and gaps
The refused permission, the identity (sa-composer), the exact binding change and the timing (change 13:03Z, first refusal 13:19:30Z, last good run 12:30Z) all line up, and competing causes (provider outage, code deploy, upstream ingestion) are refuted by direct evidence.

Playbooks used: auth_permissions_connectivity, application_code_defect, data_pipeline

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
  > "fired_at": "2026-12-13T14:06:00Z"
- **E2** (list_alerts {})
  > [ALR-12131325-275] 2026-12-13T13:25:50Z composer/shipment_marts: Composer task failure: shipment_marts.fct_shipments
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
  > last=182.13 at 2026-12-13T15:30:00Z
  > 2026-12-13T12:30:00Z 2.13
  > 2026-12-13T15:30:00Z 182.13
  > 2026-12-13T14:10:00Z 102.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > 2026-12-13T13:19:30Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
  > Permission bigquery.tables.updateData denied on table nw-data-prod:mart.fct_shipments
  > reason: accessDenied
  > Permission bigquery.tables.updateData denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > shipment_marts.fct_shipments failed: 3
  > start=2026-12-13T15:25:45Z | end=2026-12-13T15:26:35Z | dag_id=shipment_marts | task_id=fct_shipments
  > start=2026-12-13T13:24:25Z | end=2026-12-13T13:24:50Z | dag_id=shipment_marts | task_id=fct_shipments
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
  > error=google.api_core.exceptions: 403 Access Denied
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > 2026-12-13T13:02:00Z [terraform_apply] iam/sa-composer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E10** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T10:00:00Z', 'limit': 30})
  > end=2026-12-13T12:30:12Z | dag_id=shipment_marts | task_id=publish_kpis | run_id=scheduled__2026-12-13T12:15:00Z
  > task_id=stg_scans | run_id=scheduled__2026-12-13T13:15:00Z | try_number=1 | state=success
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.stg_scans success: 6
- **E13** (repo_grep {'pattern': 'composer_mart_editor|sa-composer|SEC-482'})
  > gcp_conn_id="google_cloud_default",  # runs as sa-composer
- **E15** (query_warehouse {'sql': "SELECT 'mart.delivery_kpis' AS tbl, COUNT(*) AS rows, MAX(computed_at) AS max_ts FROM mart.delivery_kpis UNION ALL SELECT 'mart.fct_shipments', COUNT(*), MAX(updated_at) FROM mart.fct_shipments"})
  > mart.delivery_kpis | 106 | 2026-12-13 12:27:52
  > mart.fct_shipments | 3490 | 2026-12-13 12:25:44
- **E16** (repo_log {'path': 'terraform/iam.tf', 'since': '2026-12-10T00:00:00Z'})
  > Date: 2026-12-13T11:05:00+00:00
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E17** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > +  role       = "roles/bigquery.dataViewer"

## Usage
LLM calls: 12, input tokens: 150386, output tokens: 17044, tool calls: 22 (triage 8), wall time: 71.3s.
