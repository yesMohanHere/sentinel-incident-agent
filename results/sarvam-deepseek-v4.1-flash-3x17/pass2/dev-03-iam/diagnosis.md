# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | mart.delivery_kpis (tier-1 hourly delivery KPI table, 90-minute freshness SLA) stopped being refreshed: freshness crossed 90 minutes around 14:00Z and reached 182.13 minutes by 15:30Z. The underlying hourly shipment_marts DAG task fct_shipments fails on every run with 403 Access Denied on mart.fct_shipments, leaving agg_delivery_kpis, dq_checks and publish_kpis upstream_failed. |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A least-privilege IAM change (SEC-482) downgraded service account sa-composer from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart. The shipment_marts DAG runs as sa-composer, so its BigQuery jobs can no longer write mart.fct_shipments (bigquery.tables.updateData denied), the hourly task fails, and mart.delivery_kpis is never recomputed. [E13] [E7] [E12]

**Trigger:** terraform apply at 2026-12-13T13:02:00Z of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 (iam: least-privilege for sa-composer on mart (SEC-482))

**Failure observed directly:** [E14] [E14] [E7]

## Detection
The alert is a genuine SLA breach with ongoing impact: mart.delivery_kpis freshness has been climbing monotonically since the 12:15Z run and is still rising at the last observed point (182.13 min at 15:30Z), and the hourly shipment_marts DAG has failed with 403 on every run since 13:15Z. Nothing self-healed and the system cannot recover without a permission fix. [E1] [E4] [E6]

## Impact
mart.fct_shipments has not been written since 12:25:44Z and mart.delivery_kpis since 12:27:52Z (max kpi_hour 12:00), so the delivery KPI table is roughly 3 hours stale and the tier-1 on-time dashboard is serving stale figures. Every hourly run since 13:15Z fails, so the gap grows by one hour per cycle until the permission is restored; after restoration the next run should backfill. [E18] [E18] [E4]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: Tier-1 mart.delivery_kpis is stale beyond its 90-minute SLA with ongoing impact (freshness still rising, 182 min at 15:30Z), the hourly tier-1 shipment_marts pipeline is broken and the tier-1 looker/ontime-dashboard downstream is fed stale data. No evidence of wrong values in already-published data or of wider customer-facing spread beyond the dashboard, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the direct cause of the stale mart tables; the same 403 updateData error appears in its logs from 13:19:30Z. |
| ALR-12131331-713 | separate | eta-api managed certificate expiry notice (20 days out, renewal automatic, P4) is unrelated to the mart write permission failure. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed its threshold at the same minute as the triggering alert; both tables are written by the same failing fct_shipments task. |

## Causal chain
1. Commit 04c6b87 (SEC-482) changes the sa-composer binding on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer in terraform/iam.tf. (2026-12-13T11:05:00Z) [E13] [E13]
2. Terraform apply and SetIamPolicy on dataset mart remove roles/bigquery.dataEditor from sa-composer@nw-data-prod. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15Z shipment_marts run's fct_shipments BigQuery job, executed as sa-composer, is refused write access to mart.fct_shipments with 403 updateData denied; the task retries 3 times and fails. (2026-12-13T13:19:11Z) [E14] [E12]
4. Downstream tasks agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not recomputed; the same failure repeats on the 14:15Z and 15:15Z runs. (2026-12-13T14:25:34Z) [E11] [E6]
5. mart.delivery_kpis freshness grows past the 90-minute SLA and the alert fires; freshness continues rising to 182.13 minutes by 15:30Z. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 'iam: least-privilege for sa-composer on mart (SEC-482)' changes the sa-composer role on dataset mart to dataViewer. | E13 |
| 2026-12-13T12:25:44Z | Last successful write to mart.fct_shipments (12:15Z run). | E18 |
| 2026-12-13T12:27:52Z | Last successful computation of mart.delivery_kpis (max kpi_hour 12:00). | E18 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart from dataEditor to dataViewer. | E7 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes roles/bigquery.dataEditor for sa-composer. | E7 |
| 2026-12-13T13:19:30Z | First 403 Access Denied (bigquery.tables.updateData) on mart.fct_shipments from the 13:15Z run. | E12 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness SLA alert fires (observed 97.1 min); mart.fct_shipments freshness alert fires at the same minute. | E1 |
| 2026-12-13T15:30:00Z | mart.delivery_kpis freshness reaches 182.13 minutes, still rising; 15:15Z run also failed. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z terraform IAM change downgraded sa-composer from dataEditor to dataViewer on dataset mart, so the shipment_marts DAG can no longer write mart.fct_shipments (403 updateData) and mart.delivery_kpis goes stale past its 90-minute SLA.. The commit diff, the apply/SetIamPolicy audit events, the failing BigQuery jobs' principal (sa-composer) and destination (mart.fct_shipments), and the exact denied permission all line up, and the first refusal (13:19:30Z) follows the change (13:02Z) while the 12:15Z run still succeeded. [E13] [E14] [E12]
- **REFUTED**: A code defect in the shipment_marts SQL/transformations broke fct_shipments.. The failures are 403 permission errors on the write, not query or parse errors, and the upstream stg_scans task still succeeds each hour; no SQL change appears in the change list. [E14] [E11]
- **REFUTED**: A BigQuery platform outage or prod-batch reservation saturation stalled the mart refresh.. No status-page incidents overlap the window, and the failing jobs report total_slot_ms=0 because they were rejected before executing, not queued or throttled. [E8] [E14]
- **REFUTED**: Upstream raw data stopped arriving, so the DAG had nothing to process.. stg_scans, which reads raw.scan_events, succeeded on the 13:15Z run and the failure occurs at the write step of fct_shipments with an explicit accessDenied error. [E11] [E12]

## Confidence and gaps
Direct, mutually consistent evidence: the terraform diff, the apply and SetIamPolicy audit events, the failing jobs' principal and destination, the exact denied permission, and the timing (last success 12:25Z, change 13:02Z, first refusal 13:19:30Z). Alternative layers (code, provider, source data) are excluded by the same evidence. Residual uncertainty is only about whether a narrower role was intended and whether other mart tables are also affected.

Missing evidence:
- No ticket exists for SEC-482 in the tracker, so the intended scope of the least-privilege change (which mart tables the DAG is expected to write) could not be confirmed.
- A full list of mart tables written by the shipment_marts DAG was not enumerated; only mart.fct_shipments and mart.delivery_kpis were checked, so other mart tables may also be stale.

Playbooks used: auth_permissions_connectivity, application_code_defect, gcp_service, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
  > "fired_at": "2026-12-13T14:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > Hourly delivery KPIs (SLA: fresh within 90 min)
  > looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
  > 2026-12-13T15:30:00Z 182.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > shipment_marts.fct_shipments failed: 3
  > run_id=scheduled__2026-12-13T14:15:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > 2026-12-13T13:02:00Z [terraform_apply] iam/sa-composer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:00:00Z', 'limit': 30})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.stg_scans success: 5
  > start=2026-12-13T13:15:31Z | end=2026-12-13T13:18:58Z | dag_id=shipment_marts | task_id=stg_scans
- **E12** (search_logs {'contains': '403|Access Denied|permission', 'start': '2026-12-13T12:00:00Z', 'order': 'oldest', 'limit': 20})
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
  > 2026-12-13T13:19:30Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
  > Permission bigquery.tables.updateData denied
  > reason: accessDenied
- **E13** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > iam: least-privilege for sa-composer on mart (SEC-482)
  > +  role       = "roles/bigquery.dataViewer"
- **E14** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > created=2026-12-13T13:19:11Z | job_id=bqjob_202612131319_00350
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=fct_shipments | destination=mart.fct_shipments
  > error_result=403 Access Denied: Table nw-data-prod:mart.fct_shipments
  > reservation=prod-batch | total_slot_ms=0
- **E18** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, MAX(updated_at) AS last_update, COUNT(*) AS rows FROM mart.fct_shipments\nUNION ALL SELECT 'delivery_kpis', MAX(computed_at), COUNT(*) FROM mart.delivery_kpis\nUNION ALL SELECT 'delivery_kpis_max_hour', MAX(kpi_hour), COUNT(*) FROM mart.delivery_kpis"})
  > fct_shipments | 2026-12-13 12:25:44 | 3490
  > delivery_kpis | 2026-12-13 12:27:52 | 106

## Usage
LLM calls: 8, input tokens: 124071, output tokens: 7311, tool calls: 20 (triage 8), wall time: 50.2s.
