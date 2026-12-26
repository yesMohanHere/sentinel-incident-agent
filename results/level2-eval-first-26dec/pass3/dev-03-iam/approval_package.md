# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis and mart.fct_shipments stopped refreshing: freshness rose past the 90-minute SLA (97.1 at 14:06Z, 182.13 at 15:30Z) because shipment_marts.fct_shipments fails with 403 Access Denied on mart.fct_shipments, leaving agg_delivery_kpis, dq_checks and publish_kpis upstream_failed. |
| **Why** | A Terraform IAM least-privilege change (SEC-482) downgraded sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer; the shipment_marts DAG runs as sa-composer, so its BigQuery write to mart.fct_shipments is refused with 403 updateData denied and the whole mart chain stalls. |
| **What to change** | Permission change: Restore sa-composer's write access on dataset mart by reverting the SEC-482 Terraform change from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the failed shipment_marts runs so mart.fct_shipments and mart.delivery_kpis refresh. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Permission change

**PROPOSED, NOT APPLIED**

Restore sa-composer's write access on dataset mart by reverting the SEC-482 Terraform change from roles/bigquery.dataViewer back to roles/bigquery.dataEditor, then re-run the failed shipment_marts runs so mart.fct_shipments and mart.delivery_kpis refresh. [E5] [E7] [E19]

Why this fixes it: The DAG's fct_shipments task runs as sa-composer and does CREATE OR REPLACE TABLE mart.fct_shipments, which needs bigquery.tables.updateData on dataset mart. The 13:02Z terraform apply downgraded that identity to dataViewer, so every hourly run since 13:15Z is refused with 403 updateData denied and the downstream tasks are upstream_failed. Restoring the exact role that worked before the change removes the refusal; nothing else in the chain is broken. The least-privilege intent of SEC-482 cannot be met by a viewer role for a writer identity, so the smallest correct role for this identity and dataset is dataEditor, and the narrower scoping question goes back to the security owner as a follow-up.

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

- `terraform/iam.tf`: Revert the SEC-482 role downgrade for sa-composer on dataset mart so the shipment_marts writes to mart.fct_shipments are permitted again. This restores the exact binding that was in place before the 13:02Z apply; the resource name composer_mart_editor already describes an editor binding.

Confirm first:

- [ ] Confirm with the SEC-482 owner that sa-composer is intended to write mart.fct_shipments and mart.delivery_kpis (the DAG's fct_shipments task does CREATE OR REPLACE TABLE on mart).
- [ ] Confirm terraform plan shows only the composer_mart_editor binding changing before applying.

### Steps for the engineer

1. Confirm with the SEC-482 owner (platform-infra / security) that sa-composer is expected to write mart.fct_shipments and mart.delivery_kpis; the DAG's fct_shipments task does CREATE OR REPLACE TABLE on mart, so a viewer role cannot satisfy it.
2. Review the one-line revert in terraform/iam.tf, then run terraform plan and confirm it shows exactly 1 to change (composer_mart_editor: dataViewer -> dataEditor) and 0 to add, 0 to destroy.
3. Apply the plan (terraform apply) and confirm the audit log records the iam_policy_change on bq/mart for sa-composer back to roles/bigquery.dataEditor.
4. Verify the permission directly: run a BigQuery dry run or a trivial CREATE OR REPLACE TABLE in dataset mart as sa-composer and confirm no 403 updateData denied.
5. Re-run the failed shipment_marts runs in dependency order (scheduled__2026-12-13T13:15:00Z, then 14:15Z, then 15:15Z), or trigger one fresh run and let the chain stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis complete; do not clear or backfill out of order.
6. Confirm mart.fct_shipments and mart.delivery_kpis timestamps advance past 12:25:44Z / 12:27:52Z and that the freshness metric for bq/mart.delivery_kpis drops back under the 90-minute SLA.

### Impact of the change

sa-composer regains write access to dataset mart, so the hourly shipment_marts chain can rewrite mart.fct_shipments and mart.delivery_kpis and the on-time delivery dashboard stops serving ~3-hour-old KPIs. Without the change every hourly run keeps failing with 403 and the freshness breach grows past the 90-minute SLA.

Components touched: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring dataEditor on dataset mart re-grants write access that SEC-482 deliberately removed, which the security owner may consider a regression. | medium | Get explicit sign-off from the SEC-482 owner before applying, and record that the DAG's fct_shipments task performs CREATE OR REPLACE TABLE on mart.fct_shipments so a read-only role cannot work; track the narrower design as a follow-up. |
| The re-run of the three failed hourly runs could overlap with the next scheduled 16:15Z run and contend on mart.fct_shipments. | low | Re-run the failed runs in order and let them finish before the next schedule, or trigger a single fresh run instead of backfilling all three; the DAG has catchup=False and no cross-run dependency. |
| Terraform state drift: if the binding was changed outside Terraform, the apply may not produce the expected 1-to-change plan. | low | Inspect terraform plan output before applying and confirm it targets only google_bigquery_dataset_iam_member.composer_mart_editor. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan after the edit | 1 to change, 0 to add, 0 to destroy, targeting google_bigquery_dataset_iam_member.composer_mart_editor (dataViewer -> dataEditor) |
| Audit log / IAM policy on bq/mart for sa-composer after apply | roles/bigquery.dataEditor present for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com |
| shipment_marts.fct_shipments task log on the next run | state=success, no '403 Access Denied ... updateData denied' entry |
| MAX(updated_at) on mart.fct_shipments and mart.delivery_kpis | timestamps advance past 2026-12-13 12:25:44 / 12:27:52 to the time of the re-run |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back below the 90-minute SLA after the successful run |

### Rollback

Revert the terraform/iam.tf line back to roles/bigquery.dataViewer and re-apply, restoring the SEC-482 state.

Roll back when: The security owner rejects the re-grant, or the apply changes any binding other than composer_mart_editor, or the DAG still fails with 403 after the role is restored (which would mean a second, different cause).

### Alternatives not chosen

- Grant a narrower custom role or a dedicated writer service account for the marts DAG instead of restoring dataEditor: That is the right long-term design but needs a new identity, DAG connection change and security review; it cannot restore the hourly refresh now, so it belongs in follow-ups.
- Change the DAG to write to a different dataset or table that sa-composer can still write: It would move the mart tables away from their consumers (Looker dashboard, eta-api) and is a larger change than restoring the one binding that worked before 13:02Z.
- Wait for the next scheduled run: Every run since 13:15Z fails with the same 403; the permission will not fix itself and the freshness breach grows each hour.

### Later

- Escalate: Return SEC-482 to the security owner: sa-composer legitimately writes mart, so the least-privilege design needs a role that allows table writes on mart only (or a dedicated writer identity for the marts DAG) rather than a blanket dataViewer downgrade.
- Code change: Add a pre-deploy check that any terraform change to a dataset IAM binding used by a DAG's gcp_conn_id is validated against the SQL that identity runs (e.g. CREATE OR REPLACE TABLE requires updateData), so a viewer downgrade fails in CI instead of in production.
- Configuration change: Add an alert on shipment_marts task failures (403/accessDenied) so a permission regression pages within one run rather than being detected only when the 90-minute freshness SLA is breached.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.risks[1].risk: 16:15

## Root cause
A Terraform IAM least-privilege change (SEC-482) downgraded sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer; the shipment_marts DAG runs as sa-composer, so its BigQuery write to mart.fct_shipments is refused with 403 updateData denied and the whole mart chain stalls. [E17] [E19] [E13]

**Trigger:** terraform apply at 2026-12-13T13:02:00Z of commit 04c6b87 (iam: least-privilege for sa-composer on mart (SEC-482))

**Failure observed directly:** [E5] [E7]

## Detection
Real, still-active failure: every hourly shipment_marts run since 13:15Z fails with 403 updateData denied on mart.fct_shipments, no run has succeeded since the 13:02-13:03Z IAM downgrade, and the tier-1 mart tables are ~3 hours stale against a 90-minute SLA. [E5] [E7] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The freshness metric is still climbing (182.13 min at 15:30Z), the 15:15Z run failed again with the same 403, and both mart tables remain frozen at their 12:25/12:27Z timestamps, so the SLA breach is ongoing and consumers are served stale data. [E4] [E6] [E16]

## Impact
mart.fct_shipments and mart.delivery_kpis have not been updated since 12:25:44Z / 12:27:52Z; the hourly runs at 13:15, 14:15 and 15:15Z failed and their downstream tasks are upstream_failed, so the on-time delivery dashboard serves ~3-hour-old KPIs. Without action the staleness grows every hour. [E16] [E6] [E18]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: Tier-1 mart tables are ~3 hours stale against a 90-minute SLA with the tier-1 on-time dashboard downstream; no external customer impact, and data is stale rather than wrong. [E3] [E18] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the direct cause of the stale mart tables. |
| ALR-12131331-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing) is unrelated to the mart write failure. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness breach at 14:06Z is the same stalled DAG run, one hop upstream of delivery_kpis. |

## Causal chain
1. Terraform apply sets sa-composer's role on dataset mart to bigquery.dataViewer, removing dataEditor. (2026-12-13T13:02:00Z) [E7] [E17]
2. The 13:15Z shipment_marts run executes as sa-composer; fct_shipments fails all 3 tries with 403 updateData denied on mart.fct_shipments. (2026-12-13T13:19:30Z) [E5] [E19]
3. agg_delivery_kpis, dq_checks and publish_kpis are upstream_failed, so mart.fct_shipments and mart.delivery_kpis are not rewritten. (2026-12-13T13:24:50Z) [E10] [E16]
4. Freshness of mart.delivery_kpis climbs past the 90-minute SLA and the alert fires; the breach continues through 15:30Z. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 changes sa-composer's mart role from dataEditor to dataViewer (SEC-482). | E14 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart to bigquery.dataViewer. | E7 |
| 2026-12-13T13:19:30Z | First fct_shipments failure: 403 updateData denied on mart.fct_shipments. | E5 |
| 2026-12-13T14:06:00Z | Freshness alert fires at 97.1 minutes; mart.fct_shipments freshness alert fires at 99.3. | E1 |
| 2026-12-13T15:30:00Z | Freshness reaches 182.13 minutes, still rising; 15:15Z run also failed. | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform IAM least-privilege change downgraded sa-composer on mart, causing 403 write failures and stale marts.. The role change precedes the first refusal by 16 minutes, the error names the exact permission and table, and the DAG runs as sa-composer. [E7] [E5]
- **REFUTED**: BigQuery platform degradation or prod-batch reservation capacity problem delayed the mart refresh.. No provider incidents in the window, and the failures are permission errors rather than 5xx or slot contention. [E8] [E6]
- **REFUTED**: A code defect in the shipment_marts DAG or mart SQL caused the task failures.. No code change to the DAG or SQL in the window; the failure is an accessDenied error, not a query or logic error. [E19] [E5]
- **REFUTED**: False alarm: the freshness blip self-resolved with no lasting damage.. The metric is still rising at 15:30Z and the 15:15Z run failed again; the mart tables remain frozen at 12:25/12:27Z. [E4] [E16]

## Confidence and gaps
The IAM change, the exact denied permission, the identity the DAG runs as, and the frozen table timestamps all line up in time and mechanism; no competing cause is supported.

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
  > last=182.13 at 2026-12-13T15:30:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
  > Permission bigquery.tables.updateData denied on table nw-data-prod:mart.fct_shipments
  > reason: accessDenied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
  > shipment_marts.fct_shipments failed: 3
  > error=google.api_core.exceptions: 403 Access Denied
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E10** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T10:00:00Z', 'limit': 30})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
- **E13** (repo_read_file {'path': 'terraform/iam.tf'})
  > role       = "roles/bigquery.dataViewer"
- **E14** (repo_log {'path': 'terraform/iam.tf', 'since': 'now-72h', 'limit': 10})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E16** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, COUNT(*) AS n, MAX(updated_at) AS max_ts FROM mart.fct_shipments UNION ALL SELECT 'mart.delivery_kpis', COUNT(*), MAX(computed_at) FROM mart.delivery_kpis"})
  > mart.delivery_kpis | 106 | 2026-12-13 12:27:52
  > mart.fct_shipments | 3490 | 2026-12-13 12:25:44
- **E17** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > +  role       = "roles/bigquery.dataViewer"
- **E18** (get_topology {'component': 'looker/ontime-dashboard'})
  > On-Time Delivery dashboard used by operations leadership
- **E19** (repo_read_file {'path': 'dags/shipment_marts.py'})
  > gcp_conn_id="google_cloud_default",  # runs as sa-composer
  > stg_scans \>\> fct \>\> kpis \>\> dq \>\> publish

## Usage
LLM calls: 12, input tokens: 158849, output tokens: 15708, tool calls: 25 (triage 8), wall time: 59.6s.
