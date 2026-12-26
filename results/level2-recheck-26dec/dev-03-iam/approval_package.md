# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness rose monotonically from ~2 min at 12:30Z to 182.13 min at 15:30Z, crossing the 90-minute SLA threshold and firing ALR-12131405-511 at 14:06Z; mart.fct_shipments freshness crossed the same threshold at the same minute. |
| **Why** | The terraform apply at 13:02Z (commit 04c6b87, SEC-482) changed the dataset-level binding for sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG's BigQuery jobs can no longer write mart.fct_shipments and fail with 403 bigquery.tables.updateData denied. |
| **What to change** | Permission change: Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 role change), apply it through the terraform pipeline, then run shipment_marts exactly once to rebuild the marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Permission change

**PROPOSED, NOT APPLIED**

Restore roles/bigquery.dataEditor for sa-composer on dataset mart in terraform/iam.tf (reverting the SEC-482 role change), apply it through the terraform pipeline, then run shipment_marts exactly once to rebuild the marts. [E7] [E15] [E12]

Why this fixes it: The 403 bigquery.tables.updateData denials on mart.fct_shipments began immediately after the terraform apply that changed the dataset-level binding for sa-composer on mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer. fct_shipments is a CREATE OR REPLACE TABLE and agg_delivery_kpis is an INSERT INTO mart.delivery_kpis, so the dataset-level dataEditor role is the smallest predefined role that satisfies both; restoring it removes the permission denial that blocks every downstream task, rather than masking the symptom.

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

- `terraform/iam.tf`: Restores the dataset-level write role on mart that sa-composer needs for CREATE OR REPLACE TABLE mart.fct_shipments and INSERT INTO mart.delivery_kpis; this is the value that worked until the SEC-482 apply.

Confirm first:

- [ ] Confirm with platform-infra/security (SEC-482 requester) that the least-privilege change on the sa-composer mart binding can be paused; no change ticket for SEC-482 was found.
- [ ] Confirm no other principal or job is expected to refresh mart.fct_shipments or mart.delivery_kpis, so the blast radius is bounded to sa-composer.

### Steps for the engineer

1. Confirm with platform-infra/security (the SEC-482 requester) that the least-privilege change on this binding can be paused; no change ticket for SEC-482 was found, so this is a precondition, not an assumption.
2. Edit terraform/iam.tf as shown and open a PR; run terraform plan and confirm it reports exactly 1 to change, 0 to add, 0 to destroy, touching only google_bigquery_dataset_iam_member.composer_mart_editor.
3. Apply through the platform-infra-ci terraform pipeline (do not grant the role manually with gcloud, which would drift from Terraform).
4. Wait for the next scheduled shipment_marts run (or trigger one manual run) and let it complete; do not clear or re-run the failed 13:15, 14:15 and 15:15 runs, because agg_delivery_kpis inserts a row stamped with the current hour and three re-runs would add three rows for the current hour and none for the missed hours.
5. If a manual run is triggered in the same clock hour as the scheduled run, skip the scheduled one so mart.delivery_kpis gets a single row for that kpi_hour.
6. Record the gap: mart.delivery_kpis has no rows for kpi_hour 13:00, 14:00 and 15:00Z; the dashboard owner/data-eng decides whether to backfill those three hours as a separate data_correction. mart.fct_shipments needs no backfill because the single CREATE OR REPLACE rebuilds the full 96-hour window.

### Impact of the change

sa-composer regains write access to dataset mart, so shipment_marts can write mart.fct_shipments and mart.delivery_kpis again and the tier-1 On-Time Delivery dashboard stops serving data more than 3 hours stale. Without this, every hourly run keeps failing with 403 and freshness keeps climbing past the 90-minute SLA.

Components touched: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| SEC-482 was an intentional least-privilege change; restoring dataEditor on mart widens sa-composer's access back to what it had before. | medium | Get explicit sign-off from the SEC-482 requester before applying, and track the custom-role follow-up so the intent is met without the broad role. |
| A manual run plus the scheduled run in the same hour inserts two rows for the same kpi_hour in mart.delivery_kpis. | medium | Run shipment_marts exactly once per hour: either trigger one manual run and skip the scheduled one, or just let the next scheduled run go. |
| The apply does not clear the 403 if another binding or a table-level deny is also in play. | low | Check the next fct_shipments BigQuery job for absence of the 403; if it persists, revert and escalate to platform-infra rather than granting broader roles. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan output for the PR | 1 to change, 0 to add, 0 to destroy, only google_bigquery_dataset_iam_member.composer_mart_editor |
| BigQuery job history for label=fct_shipments after the apply | next job succeeds with no 403 bigquery.tables.updateData denied error |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | drops back below the 90-minute SLA and ALR-12131405-511 clears |
| SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY kpi_hour ORDER BY kpi_hour DESC LIMIT 5 | exactly one row for the current kpi_hour, and no rows for 13:00, 14:00, 15:00Z unless a backfill was approved |
| shipment_marts task states for the run after the apply | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success |

### Rollback

Revert the terraform/iam.tf edit and re-apply through the platform-infra-ci pipeline so the binding returns to roles/bigquery.dataViewer, then escalate to platform-infra/security for the custom-role path.

Roll back when: The next fct_shipments job still fails with 403 bigquery.tables.updateData denied after the apply, or security rejects the restored role.

### Alternatives not chosen

- Grant roles/bigquery.dataEditor at project level or bigquery.admin to sa-composer: Broader than the fix needs; dataset-level dataEditor on mart is the smallest predefined role that satisfies CREATE OR REPLACE and INSERT on the two mart tables.
- Grant table-level updateData on mart.fct_shipments and mart.delivery_kpis: fct_shipments runs CREATE OR REPLACE TABLE, which needs bigquery.tables.create on the dataset; a table-level binding cannot satisfy it.
- Re-run the failed 13:15, 14:15 and 15:15 runs to catch up: agg_delivery_kpis inserts rows stamped with the current hour, so three re-runs would add three rows for the current hour and none for the missed hours; the missed hours are a declared gap for the dashboard owner to decide on.

### Later

- Permission change: Satisfy SEC-482 properly with a custom role limited to bigquery.tables.create, bigquery.tables.updateData and bigquery.tables.getData on dataset mart (or a dedicated writer service account), instead of the broad predefined dataEditor role.
- Code change: Make sql/agg_delivery_kpis.sql idempotent per kpi_hour (MERGE or delete-then-insert on kpi_hour) so a retry or backfill cannot duplicate rows in mart.delivery_kpis.
- Configuration change: Review terraform/iam.tf: google_bigquery_dataset_iam_member.composer_raw_viewer grants roles/bigquery.dataEditor on raw despite its name, and require a change ticket for IAM applies that touch a DAG's write path.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The terraform apply at 13:02Z (commit 04c6b87, SEC-482) changed the dataset-level binding for sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer, so the shipment_marts DAG's BigQuery jobs can no longer write mart.fct_shipments and fail with 403 bigquery.tables.updateData denied. [E12] [E7] [E5]

**Trigger:** terraform apply of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 ("iam: least-privilege for sa-composer on mart (SEC-482)") at 2026-12-13T13:02:00Z

**Failure observed directly:** [E15] [E15] [E7]

## Detection
A real permission regression broke the tier-1 shipment_marts DAG: every fct_shipments job since 13:19Z is rejected with 403 updateData denied, downstream tasks are upstream_failed, and mart.delivery_kpis has been stale past its 90-minute SLA since about 14:00Z with no recovery. [E5] [E9] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 403 permission denials recur on every hourly run through 15:26Z, the marts have not been written since 12:25-12:27Z, and freshness is still climbing (182.13 min at 15:30Z), so tier-1 consumers are being served stale data with no self-recovery. [E6] [E18] [E4]

## Impact
mart.fct_shipments (last write 12:25:44Z) and mart.delivery_kpis (last write 12:27:52Z) have not been refreshed for the 13:15, 14:15 and 15:15 runs; the tier-1 on-time dashboard is serving data more than 3 hours stale, and the gap will keep growing each hour until the permission is restored and the missed partitions are backfilled. [E18] [E18] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: Tier-1 mart.delivery_kpis (SLA: fresh within 90 min) has been stale since 12:27Z and is still stale at the investigation clock, breaching SLA with ongoing impact; the tier-1 looker/ontime-dashboard consumes it, and three hourly runs have failed with no automatic recovery. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task shipment_marts.fct_shipments failed in run scheduled__2026-12-13T13:15:00Z with the 403 updateData denial that froze the marts; it is the direct cause of the freshness alert. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed the same 90-minute threshold at the same minute because the same fct_shipments task cannot write the table. |
| ALR-12131331-713 | separate | Managed certificate expiry notice for the ETA API custom domain (20 days out, renewal automatic); no dependency on the mart write path and no error observed. |

## Causal chain
1. Terraform apply (commit 04c6b87, SEC-482) changes the sa-composer binding on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer. (2026-12-13T13:02:00Z) [E7] [E12]
2. The 13:15 shipment_marts run starts; stg_scans succeeds, then the fct_shipments task's BigQuery job is rejected with 403 updateData denied on mart.fct_shipments. (2026-12-13T13:19:11Z) [E15] [E5]
3. All three retries fail and the task ends failed; agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so neither mart.fct_shipments nor mart.delivery_kpis is written. (2026-12-13T13:24:50Z) [E6] [E9]
4. The same 403 repeats on the 14:15 and 15:15 runs; the last successful writes remain 12:25:44Z (fct_shipments) and 12:27:52Z (delivery_kpis) while raw.orders keeps arriving. (2026-12-13T15:26:35Z) [E6] [E18]
5. mart.delivery_kpis freshness grows past the 90-minute SLA and the alert fires; freshness is still rising at 182.13 min at 15:30Z. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T12:25:44Z | Last successful write to mart.fct_shipments (12:15 run). | E18 |
| 2026-12-13T12:27:52Z | Last successful write to mart.delivery_kpis (12:15 run). | E18 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart from dataEditor to dataViewer (SEC-482). | E7 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes roles/bigquery.dataEditor for sa-composer. | E7 |
| 2026-12-13T13:19:11Z | First BigQuery job by sa-composer on mart.fct_shipments rejected with 403 updateData denied. | E15 |
| 2026-12-13T13:25:50Z | Composer task failure alert for shipment_marts.fct_shipments. | E2 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires (observed 97.1 min); mart.fct_shipments freshness alert fires at the same minute. | E1 |
| 2026-12-13T15:30:00Z | Freshness still climbing, 182.13 min, with the 15:15 run having failed at 15:26:35Z. | E4 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 IAM downgrade of sa-composer on dataset mart removed write access, so shipment_marts can no longer write mart.fct_shipments and the marts go stale.. The binding change precedes the first refusal by 16 minutes; every failing job runs as sa-composer and fails with updateData denied; tasks before fct_shipments still succeed and raw.orders is current. [E7] [E15] [E18]
- **REFUTED**: A code defect in the eta-api deploy or in the shipment_marts SQL caused the failure.. The only repo commit in the window is the IAM change; the failures are 403 accessDenied, not exceptions or wrong values, and stg_scans and earlier tasks succeed. [E11] [E5]
- **REFUTED**: A BigQuery/GCP platform problem or reservation capacity issue stalled the mart refresh.. No status-page incidents overlap the window, and the failing jobs show total_slot_ms=0, i.e. rejected before execution rather than capacity-limited. [E8] [E15]
- **REFUTED**: Upstream source data stopped or the pipeline machinery stalled.. raw.orders is current to 15:34:46Z and stg_scans succeeds every hour; the stall begins exactly at the first 403 after the IAM change. [E18] [E9]

## Confidence and gaps
The IAM binding change, the exact denied permission, the affected principal and the resulting stale tables line up in time and mechanism, and alternative layers (code, provider, capacity, upstream data) are each contradicted by direct evidence.

Missing evidence:
- No change ticket for SEC-482 was found (only runbook RB-101), so it is unconfirmed whether the write dependency of shipment_marts on dataset mart was reviewed before the apply.
- I did not verify whether any other principal or job could refresh the marts, which would bound the blast radius more precisely.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[0]: 16

Playbooks used: auth_permissions_connectivity, application_code_defect, gcp_service, data_pipeline

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
  > "fired_at": "2026-12-13T14:06:00Z"
- **E2** (list_alerts {})
  > mart.fct_shipments freshness: threshold crossed.
  > 2026-12-13T13:25:50Z composer/shipment_marts: Composer task failure: shipment_marts.fct_shipments
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Permission bigquery.tables.updateData denied on table nw-data-prod:mart.fct_shipments
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > error=google.api_core.exceptions: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
  > run_id=scheduled__2026-12-13T13:15:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E9** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:00:00Z', 'limit': 40})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.stg_scans success: 5
- **E11** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E12** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > +  role       = "roles/bigquery.dataViewer"
- **E15** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > created=2026-12-13T13:19:11Z | job_id=bqjob_202612131319_00350
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=fct_shipments | destination=mart.fct_shipments
  > reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
- **E18** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, COUNT(*) AS n, MAX(updated_at) AS latest FROM mart.fct_shipments\nUNION ALL SELECT 'delivery_kpis', COUNT(*), MAX(computed_at) FROM mart.delivery_kpis\nUNION ALL SELECT 'raw.orders', COUNT(*), MAX(created_ts) FROM raw.orders\nORDER BY 1"})
  > delivery_kpis | 106 | 2026-12-13 12:27:52
  > fct_shipments | 3490 | 2026-12-13 12:25:44
  > raw.orders | 6896 | 2026-12-13 15:34:46

## Usage
LLM calls: 14, input tokens: 193477, output tokens: 15045, tool calls: 23 (triage 8), wall time: 64.5s.
