# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness crossed its 90-minute SLA (97.1 min at 14:06Z, 182.13 min by 15:30Z) because the hourly shipment_marts run cannot write mart.fct_shipments; the table was last computed at 12:27:52Z and the downstream Looker dashboard is served stale KPIs. |
| **Why** | The SEC-482 least-privilege terraform apply downgraded sa-composer from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart, so the shipment_marts DAG (which runs as sa-composer) can no longer write mart.fct_shipments and every hourly run fails with 403 bigquery.tables.updateData denied. |
| **What to change** | Permission change: Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 downgrade to dataViewer), apply it, then re-run the shipment_marts DAG once to refresh mart.fct_shipments and mart.delivery_kpis. **(PROPOSED, NOT APPLIED)** |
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

Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 downgrade to dataViewer), apply it, then re-run the shipment_marts DAG once to refresh mart.fct_shipments and mart.delivery_kpis. [E7] [E12] [E10]

Why this fixes it: The DAG runs as sa-composer and its fct_shipments task does CREATE OR REPLACE TABLE mart.fct_shipments, which needs bigquery.tables.updateData on dataset mart. The SEC-482 apply removed roles/bigquery.dataEditor and left only roles/bigquery.dataViewer, so every hourly run since 13:19Z is refused with 403. Restoring the editor role on dataset mart for that one service account is the narrowest access that satisfies the refused operation; the downstream tasks then run normally and the stale KPI table is recomputed.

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

- `terraform/iam.tf`: Reverts the SEC-482 downgrade so sa-composer can again write mart.fct_shipments; the resource name and member are unchanged, only the role goes back to the value that worked before.

Confirm first:

- [ ] Confirm with the SEC-482 owner that sa-composer is still expected to write mart.fct_shipments, so the revert is agreed rather than a unilateral undo of a security change.
- [ ] Confirm no other IAM change on dataset mart has landed since the 13:02Z apply (terraform plan shows only this binding).

### Steps for the engineer

1. Confirm with the SEC-482 owner (platform-infra / the author of the least-privilege change) that the mart write by sa-composer is intended, and that the fix is to restore dataEditor rather than move the DAG to another identity.
2. Review the one-line terraform/iam.tf change: composer_mart_editor role back to roles/bigquery.dataEditor for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com on dataset mart only.
3. Run terraform plan and confirm it shows exactly 1 to change (the composer_mart_editor binding) and 0 to add / 0 to destroy; then apply it and verify the SetIamPolicy audit entry on dataset mart.
4. Re-run the shipment_marts DAG once (a single manual run, not a backfill of 13:15/14:15/15:15) and confirm fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed.
5. Note the missed hourly KPI periods (13:15, 14:15, 15:15) as a gap: agg_delivery_kpis.sql does INSERT INTO mart.delivery_kpis with TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), so repeating those runs would write rows for the current hour only. The data-eng owner decides whether to rebuild those hours from mart.fct_shipments.
6. Watch the freshness metric for bq/mart.delivery_kpis until it drops back under the 90-minute SLA and the Looker on-time dashboard shows the new computed_at.

### Impact of the change

sa-composer regains write access to dataset mart, so the hourly shipment_marts run can rebuild mart.fct_shipments and recompute mart.delivery_kpis; the tier-1 Looker on-time dashboard stops serving stale KPIs. Without it, every hourly run keeps failing with 403 and the freshness gap keeps growing past the 90-minute SLA.

Components touched: `iam/sa-composer`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `composer/shipment_marts`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring dataEditor on dataset mart gives sa-composer write access to every table in mart, which is broader than the single fct_shipments write and partly undoes SEC-482. | medium | Scope the grant to dataset mart only (as the existing binding does), get the SEC-482 owner's sign-off, and track a narrower follow-up (e.g. table-level or a dedicated writer identity) in the security ticket. |
| Re-running the DAG more than once, or backfilling the missed hours, appends duplicate rows to mart.delivery_kpis because agg_delivery_kpis.sql uses INSERT INTO with the current hour. | medium | Run the DAG exactly once; treat the missed hours as a gap and let the data-eng owner decide on a rebuild after the idempotency follow-up. |
| Terraform apply drifts from the committed state if someone else has changed dataset mart IAM in the meantime. | low | Run terraform plan first and confirm it shows only the composer_mart_editor binding changing. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan output for the change | 1 to change, 0 to add, 0 to destroy, and the changed resource is google_bigquery_dataset_iam_member.composer_mart_editor |
| Audit log / IAM policy on dataset mart after apply | sa-composer@nw-data-prod.iam.gserviceaccount.com holds roles/bigquery.dataEditor on dataset mart |
| Manual shipment_marts run task states | fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed with no 403 in the BigQuery job error_result |
| SELECT MAX(computed_at), COUNT(*) FROM mart.delivery_kpis | MAX(computed_at) is after the re-run time (previously 2026-12-13 12:27:52) and the row count grows by exactly one row for the current hour |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | drops back below the 90-minute SLA (was 182.13 at 2026-12-13T15:30:00Z) |

### Rollback

Revert the terraform/iam.tf line to roles/bigquery.dataViewer and apply, which returns sa-composer to read-only on dataset mart.

Roll back when: The SEC-482 owner rejects the write access, or the restored role is observed being used for writes outside mart.fct_shipments.

### Alternatives not chosen

- Grant a narrower table-level role on mart.fct_shipments only: The DAG also writes other mart objects through the same identity and the existing binding is dataset-scoped; a table-level grant is a larger terraform change and can be a follow-up, not the smallest immediate fix.
- Run the DAG as a different service account that still has editor on mart: That changes the DAG's identity and connection, widening the blast radius and leaving the SEC-482 intent unresolved; restoring the one role is smaller.
- Wait for the next scheduled run to recover on its own: Nothing has changed since the apply; the 403 repeats on every run and freshness keeps climbing, so waiting does not recover.

### Later

- Code change: Make agg_delivery_kpis.sql idempotent per hour (e.g. MERGE or delete-then-insert on kpi_hour) so a re-run cannot duplicate rows for the same hour.
- Configuration change: Add a pre-apply check in the platform-infra terraform pipeline that fails when a dataset IAM downgrade removes a role a scheduled DAG's service account needs to write (sa-composer on mart).
- Code change: Add a freshness/row-count check on mart.delivery_kpis to the DAG's dq_checks so a stale KPI table is caught before the 90-minute SLA alert fires.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The SEC-482 least-privilege terraform apply downgraded sa-composer from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart, so the shipment_marts DAG (which runs as sa-composer) can no longer write mart.fct_shipments and every hourly run fails with 403 bigquery.tables.updateData denied. [E7] [E13] [E10]

**Trigger:** terraform apply at 2026-12-13T13:02:00Z of commit 04c6b87a 'iam: least-privilege for sa-composer on mart (SEC-482)'

**Failure observed directly:** [E12] [E12] [E7]

## Detection
A real permission regression is still blocking the tier-1 mart refresh: every shipment_marts.fct_shipments attempt since 13:19Z fails with 403 updateData denied, the downstream tasks are upstream_failed, and the freshness metric is still climbing (182 min at 15:30Z). Nothing has recovered and no one has acted. [E5] [E15] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 403 permission denials continue through the 15:15Z run and mart.delivery_kpis has not been recomputed since 12:27:52Z, so the table and its downstream dashboard remain stale with no recovery in sight. [E19] [E6] [E4]

## Impact
mart.fct_shipments and mart.delivery_kpis have not been refreshed since 12:27:52Z; the hourly runs for 13:15, 14:15 and 15:15 all failed and their downstream tasks (agg_delivery_kpis, dq_checks, publish_kpis) were skipped. The tier-1 Looker on-time dashboard is showing stale KPIs. If unaddressed the staleness keeps growing and the missed hourly partitions must be backfilled. [E19] [E15] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: Tier-1 mart.delivery_kpis (SLA 90 min) has been stale for roughly 3 hours and the SLA is breached and still growing; the tier-1 looker/ontime-dashboard downstream is served stale KPIs. The pipeline is broken with limited external impact and no data corruption, so SEV2. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure for shipment_marts.fct_shipments at 13:25:50Z is the direct consequence of the same 403 permission denial on mart.fct_shipments. |
| ALR-12131331-713 | separate | eta-api TLS certificate expiry notice (P4, auto-renewal, 20 days out) is unrelated to the mart write permission failure. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossing 90 minutes at 14:06Z is the same stalled DAG run, one hop upstream of delivery_kpis. |

## Causal chain
1. Commit 04c6b87a (SEC-482) changes the composer_mart_editor binding in terraform/iam.tf from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart. (2026-12-13T11:05:00Z) [E16] [E13]
2. Terraform apply and SetIamPolicy on dataset mart remove roles/bigquery.dataEditor and add roles/bigquery.dataViewer for sa-composer. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15 shipment_marts run starts; fct_shipments, running as sa-composer, is denied bigquery.tables.updateData on mart.fct_shipments and fails after 3 tries. (2026-12-13T13:19:11Z) [E12] [E5]
4. agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not recomputed and stays at its 12:27:52Z version. (2026-12-13T13:25:08Z) [E15] [E19]
5. The same 403 repeats on the 14:15 and 15:15 runs; freshness climbs past the 90-minute SLA and the alert fires. (2026-12-13T14:06:00Z) [E6] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87a 'iam: least-privilege for sa-composer on mart (SEC-482)' edits terraform/iam.tf | E16 |
| 2026-12-13T12:25:44Z | Last successful shipment_marts.fct_shipments run (12:15 schedule) | E18 |
| 2026-12-13T12:27:52Z | mart.delivery_kpis last computed | E19 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart to dataViewer | E7 |
| 2026-12-13T13:19:11Z | First BigQuery job as sa-composer fails with 403 updateData denied on mart.fct_shipments | E12 |
| 2026-12-13T13:25:08Z | agg_delivery_kpis, dq_checks and publish_kpis go upstream_failed | E15 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires at 97.1 minutes | E1 |
| 2026-12-13T15:26:35Z | Latest 403 failure logged for the 15:15 run | E5 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 terraform/IAM change downgraded sa-composer from dataEditor to dataViewer on dataset mart, so shipment_marts.fct_shipments can no longer write and the mart refresh stalls.. The IAM change at 13:02-13:03Z precedes the first 403 by 16 minutes; every failing job runs as sa-composer against mart.fct_shipments with updateData denied, and terraform/iam.tf at HEAD still grants dataViewer on mart. [E7] [E12] [E13]
- **REFUTED**: Upstream raw data (scan_events, orders, customs_manifest) was late or empty, causing the mart refresh to fail or produce nothing.. stg_scans succeeded on the 14:15 run and every failure is a 403 permission error, not a data or parse error. [E15] [E12]
- **REFUTED**: BigQuery platform degradation or prod-batch reservation saturation blocked the mart jobs.. No provider status incidents overlap the window, and the failing jobs show total_slot_ms=0 with accessDenied rather than quota or slot errors. [E8] [E12]
- **REFUTED**: The 12:09Z eta-api deploy or a code change in the shipment_marts DAG caused the failure.. eta-api is not in the mart DAG dependency path and all task errors are 403 permission denials on mart.fct_shipments, not code exceptions. [E7] [E5]

## Confidence and gaps
The IAM downgrade is directly observed in the audit log and terraform file, the first 403 follows it by 16 minutes, the failing principal and table match exactly, and all alternative layers (data, provider, code) are refuted by evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): confidence.rationale: 16; hypotheses_considered[0]: 16

Playbooks used: auth_permissions_connectivity, data_quality_source, gcp_service, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-13T14:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
  > last=182.13 at 2026-12-13T15:30:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > first 2026-12-13T13:19:30Z, last 2026-12-13T15:26:35Z
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E10** (repo_grep {'pattern': 'sa-composer|composer_mart_editor'})
  > gcp_conn_id="google_cloud_default",  # runs as sa-composer
- **E12** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > created=2026-12-13T13:19:11Z | job_id=bqjob_202612131319_00350
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=fct_shipments | destination=mart.fct_shipments
  > reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
- **E13** (repo_read_file {'path': 'terraform/iam.tf'})
  > role       = "roles/bigquery.dataViewer"
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:00:00Z', 'limit': 20})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.publish_kpis upstream_failed: 3
  > start=2026-12-13T13:25:08Z | end=2026-12-13T13:25:08Z | dag_id=shipment_marts | task_id=agg_delivery_kpis
  > task_id=stg_scans | run_id=scheduled__2026-12-13T14:15:00Z | try_number=1 | state=success
- **E16** (repo_log {'path': 'terraform/iam.tf', 'since': '2026-12-10T00:00:00Z'})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'task_id': 'fct_shipments', 'state': 'success', 'start': '2026-12-13T08:00:00Z', 'limit': 5})
  > end=2026-12-13T12:25:44Z | dag_id=shipment_marts | task_id=fct_shipments | run_id=scheduled__2026-12-13T12:15:00Z
- **E19** (query_warehouse {'sql': 'SELECT MAX(computed_at) AS last_computed, COUNT(*) AS rows FROM mart.delivery_kpis'})
  > 2026-12-13 12:27:52 | 106

## Usage
LLM calls: 12, input tokens: 159694, output tokens: 11218, tool calls: 25 (triage 8), wall time: 46.3s.
