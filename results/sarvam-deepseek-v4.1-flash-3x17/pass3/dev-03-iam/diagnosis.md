# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | mart.delivery_kpis stopped being refreshed: its freshness metric climbed past the 90-minute SLA threshold (97.1 at alert time, 182.13 at 15:30Z) because the hourly shipment_marts DAG's fct_shipments task fails with 403 Access Denied on mart.fct_shipments, leaving agg_delivery_kpis, dq_checks and publish_kpis upstream_failed. |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A Terraform apply at 13:02-13:03Z (commit 04c6b87, 'iam: least-privilege for sa-composer on mart (SEC-482)') downgraded sa-composer@nw-data-prod from roles/bigquery.dataEditor to roles/bigquery.dataViewer on dataset mart. The Composer DAG's BigQuery jobs run as that service account, so every write to mart.fct_shipments is now refused with 403 bigquery.tables.updateData denied, blocking the whole shipment_marts DAG and leaving mart.delivery_kpis stale. [E13] [E7] [E5]

**Trigger:** terraform apply 2026-12-13T13:02:00Z of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 (google_bigquery_dataset_iam_member.composer_mart_editor: roles/bigquery.dataEditor -> roles/bigquery.dataViewer)

**Failure observed directly:** [E11] [E11] [E7]

## Detection
The alert is a genuine SLA breach: mart.delivery_kpis freshness rose monotonically from 13:30Z to 182.13 minutes at 15:30Z against a 90-minute SLA, and the hourly shipment_marts runs have failed with 403 Access Denied on every attempt since the 13:15 run. Nothing has self-recovered; the table has not been recomputed since 12:27:52Z and the failure repeats each hour. [E1] [E4] [E6]

## Impact
mart.fct_shipments and mart.delivery_kpis have not been updated since the 12:15Z run (last writes 12:25:44Z and 12:27:52Z); the 13:15, 14:15 and 15:15 hourly runs all failed, so delivery KPIs are stale by roughly 3 hours and the tier-1 Looker on-time dashboard shows outdated numbers. If unaddressed, every subsequent hourly run will fail the same way and the gap grows by one hour per run. [E18] [E4] [E6]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: A tier-1 table (mart.delivery_kpis, SLA fresh within 90 minutes) is stale beyond SLA with ongoing impact: last computed 12:27:52Z, freshness 182.13 minutes and still rising, and the tier-1 downstream looker/ontime-dashboard is serving stale delivery KPIs. The hourly DAG cannot recover on its own because the write permission is gone. [E3] [E18] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments at 13:25:50Z is the direct cause of the stale mart tables; the task fails with the same 403 updateData denial. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed its 90-minute threshold at the same minute as the triggering alert, because fct_shipments can no longer be written. |
| ALR-12131331-713 | separate | ETA API managed certificate expiry notice is a P4 informational notice with automatic renewal, 20 days out, and has no causal link to the mart write permission failure. |

## Causal chain
1. Commit 04c6b87 changes the composer_mart_editor binding for sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer. (2026-12-13T11:05:00Z) [E13]
2. Terraform apply and SetIamPolicy on dataset mart remove dataEditor and add dataViewer for sa-composer@nw-data-prod. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15 shipment_marts run's fct_shipments task, running as sa-composer, is refused: 403 Access Denied, bigquery.tables.updateData denied on mart.fct_shipments; all three tries fail. (2026-12-13T13:19:30Z) [E5] [E11]
4. Downstream tasks agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not recomputed; the same failure repeats on the 14:15 and 15:15 runs. (2026-12-13T14:25:34Z) [E10] [E6]
5. mart.delivery_kpis freshness climbs past the 90-minute SLA and the alert fires at 97.1 minutes, reaching 182.13 minutes by 15:30Z. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 'iam: least-privilege for sa-composer on mart (SEC-482)' changes the mart binding role to dataViewer. | E12 |
| 2026-12-13T12:25:44Z | Last successful fct_shipments write to mart.fct_shipments (12:15 run). | E18 |
| 2026-12-13T12:27:52Z | Last successful agg_delivery_kpis computation of mart.delivery_kpis. | E18 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart from dataEditor to dataViewer. | E7 |
| 2026-12-13T13:19:30Z | First fct_shipments failure: 403 Access Denied, bigquery.tables.updateData denied on mart.fct_shipments. | E5 |
| 2026-12-13T13:25:50Z | Composer task-failure alert for shipment_marts.fct_shipments. | E2 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires at 97.1 minutes. | E1 |
| 2026-12-13T15:30:00Z | Freshness reaches 182.13 minutes; the 15:15 run has also failed. | E4 |

## Hypotheses considered
- **SUPPORTED**: The Terraform/IAM least-privilege change at 13:02-13:03Z downgraded sa-composer from bigquery.dataEditor to dataViewer on dataset mart, so shipment_marts.fct_shipments can no longer write mart tables (403 updateData denied) and mart.delivery_kpis stops refreshing.. The refused permission is exactly the one removed, the refused identity is the one whose binding changed, the first refusal (13:19:30Z) follows the apply (13:02Z), and the same task succeeded at 12:15-12:25Z before the change. [E7] [E11] [E10]
- **REFUTED**: A BigQuery platform degradation or provider outage caused the 403 errors.. Status pages show no incidents in the window, the errors are explicit accessDenied on one table for one principal rather than 5xx or quota errors, and other queries in the same DAG (stg_scans) succeed on the same reservation. [E8] [E11] [E10]
- **REFUTED**: A code defect in the shipment_marts DAG or fct_shipments SQL introduced by a recent deploy causes the task failure.. No sql/ or DAG code change appears in the change log for the window, and the identical task succeeded at 12:15Z; the failure is a permission error, not a query error. [E10] [E6]
- **REFUTED**: The orchestration or streaming machinery stalled, or upstream raw data stopped arriving.. The DAG is scheduled and executing hourly, stg_scans succeeds on every run, and only the mart write is refused. [E10] [E10]

## Confidence and gaps
Identity, permission, resource and timing all line up: the binding for sa-composer on dataset mart was changed from dataEditor to dataViewer at 13:02-13:03Z, and the first 403 updateData denial on mart.fct_shipments for that principal appears at 13:19:30Z, while the same task succeeded at 12:15Z. Provider status is clean and no code change occurred.

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.1
- **E2** (list_alerts {})
  > Composer task failure: shipment_marts.fct_shipments
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > first at 2026-12-13T14:50:00Z value=142.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-13T14:15:00Z | try_number=3 | state=failed
  > google.api_core.exceptions: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E10** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T12:00:00Z', 'limit': 30})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > task_id=fct_shipments | run_id=scheduled__2026-12-13T12:15:00Z | try_number=1 | state=success
  > shipment_marts.stg_scans success: 4
  > shipment_marts.fct_shipments failed: 3
- **E11** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:30:00Z', 'limit': 15})
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=fct_shipments | destination=mart.fct_shipments
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
- **E12** (repo_log {'path': 'terraform', 'since': '2026-12-11T00:00:00Z', 'limit': 10})
  > iam: least-privilege for sa-composer on mart (SEC-482)
- **E13** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
- **E18** (query_warehouse {'sql': "SELECT 'mart.delivery_kpis' AS tbl, COUNT(*) AS rows, MAX(kpi_hour) AS max_ts, MAX(computed_at) AS max_updated FROM mart.delivery_kpis UNION ALL SELECT 'mart.fct_shipments', COUNT(*), MAX(first_scan_ts), MAX(updated_at) FROM mart.fct_shipments"})
  > mart.fct_shipments | 3490 | 2026-12-13 12:14:45 | 2026-12-13 12:25:44
  > mart.delivery_kpis | 106 | 2026-12-13 12:00:00 | 2026-12-13 12:27:52

## Usage
LLM calls: 8, input tokens: 111999, output tokens: 8306, tool calls: 18 (triage 8), wall time: 39.5s.
