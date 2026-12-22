# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-511 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | mart.delivery_kpis stopped being refreshed after the 12:15Z run; its freshness metric crossed the 90-minute SLA at 14:06Z and kept rising to 182.13 minutes by 15:30Z, because the shipment_marts DAG's fct_shipments task fails with 403 Access Denied on mart.fct_shipments and blocks agg_delivery_kpis/publish_kpis. |
| **First affected component** | `composer/shipment_marts` |
| **Alerts in this incident** | 3 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 04c6b87 (SEC-482) changed the terraform binding composer_mart_editor for sa-composer on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer; the 13:02Z apply and 13:03Z SetIamPolicy removed sa-composer's write access, so the shipment_marts.fct_shipments job is refused bigquery.tables.updateData on mart.fct_shipments and the mart refresh stalls. [E15] [E7] [E5]

**Trigger:** commit 04c6b87a9522c61e7c9693ca3405477d59aead35 (iam: least-privilege for sa-composer on mart (SEC-482)), applied by terraform at 2026-12-13T13:02:00Z

**Failure observed directly:** [E12] [E12] [E7]

## Detection
The mart.delivery_kpis freshness SLA alert is backed by a real, ongoing failure: every hourly shipment_marts run since 13:15Z fails with 403 accessDenied on mart.fct_shipments, and freshness has climbed monotonically to 182.13 minutes at 15:30Z with no sign of self-recovery. [E1] [E4] [E6]

## Impact
mart.delivery_kpis and mart.fct_shipments have not been refreshed since the 12:15Z run (approx. 3 hours stale at 15:35Z), breaching the 90-minute SLA; the tier-1 ontime-dashboard is showing stale delivery KPIs. If unaddressed, every hourly run will keep failing and staleness will grow. [E4] [E9] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `iam/sa-composer`

Severity rationale: Tier-1 mart.delivery_kpis is stale beyond its 90-minute SLA with ongoing impact (freshness 182.13 min and rising), the hourly pipeline is broken, and the tier-1 downstream looker/ontime-dashboard is serving stale delivery KPIs. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131325-275 | same incident | Composer task failure of shipment_marts.fct_shipments is the direct cause of the stalled mart refresh; it is the same 403 permission failure. |
| ALR-12131406-479 | same incident | mart.fct_shipments freshness crossed its threshold at the same moment because fct_shipments itself cannot be written. |
| ALR-12131331-713 | separate | ETA API TLS certificate expiry notice (20 days out, auto-renewing) is unrelated to the mart write permission failure. |

## Causal chain
1. Commit 04c6b87 (SEC-482) changes the composer_mart_editor binding for sa-composer on dataset mart from dataEditor to dataViewer. (2026-12-13T11:05:00Z) [E15] [E15]
2. Terraform apply and SetIamPolicy remove roles/bigquery.dataEditor and add roles/bigquery.dataViewer for sa-composer on dataset mart. (2026-12-13T13:02:00Z) [E7] [E7]
3. The 13:15Z shipment_marts run's fct_shipments task is refused bigquery.tables.updateData on mart.fct_shipments and fails after 3 tries. (2026-12-13T13:19:11Z) [E12] [E5]
4. Downstream tasks agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not refreshed. (2026-12-13T13:24:50Z) [E9] [E9]
5. mart.delivery_kpis freshness crosses the 90-minute SLA and keeps rising, firing the alert. (2026-12-13T14:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T11:05:00Z | Commit 04c6b87 changes sa-composer's mart binding from dataEditor to dataViewer (SEC-482). | E15 |
| 2026-12-13T12:19:33Z | Last successful fct_shipments task in the 12:15Z run. | E9 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart to dataViewer. | E7 |
| 2026-12-13T13:19:11Z | First BigQuery job by sa-composer on mart.fct_shipments fails with 403 updateData denied. | E12 |
| 2026-12-13T14:06:00Z | mart.delivery_kpis freshness alert fires at 97.1 minutes. | E1 |
| 2026-12-13T15:30:00Z | Freshness reaches 182.13 minutes, still rising. | E4 |

## Hypotheses considered
- **SUPPORTED**: The SEC-482 IAM change downgraded sa-composer on dataset mart from dataEditor to dataViewer, causing 403 updateData denials on mart.fct_shipments and stalling mart.delivery_kpis.. The commit, apply and SetIamPolicy all precede the first refusal; the refused permission is exactly the one removed; the same identity still succeeds on staging where dataEditor remains. [E15] [E7] [E12]
- **REFUTED**: A code or SQL defect in shipment_marts or agg_delivery_kpis.sql broke the refresh.. No SQL/code change appears in the window; stg_scans still succeeds and the only error is a 403 permission denial, not a query or logic error. [E9] [E5]
- **REFUTED**: A BigQuery/GCP platform or reservation problem delayed the mart refresh.. No provider incidents overlap the window, and the failing jobs are rejected at 0 slot-ms with accessDenied before execution. [E8] [E12]
- **REFUTED**: Upstream source data stopped arriving, leaving nothing to refresh.. stg_scans, which reads raw.scan_events, succeeds every hour; the failure is at the write to mart, not at ingestion. [E9] [E12]

## Confidence and gaps
The permission change precedes the first refusal by 16 minutes, the refused permission is exactly the one removed, the same identity still succeeds on datasets where dataEditor remains, and no competing cause (code, provider, data) is supported.

Playbooks used: auth_permissions_connectivity, application_code_defect, gcp_service, data_quality_source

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
  > anomalous points (robust z\>5): 9; first at 2026-12-13T14:50:00Z value=142.13
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Task shipment_marts.fct_shipments (try 1/3) failed: 403 Access Denied
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > error=google.api_core.exceptions: 403 Access Denied: Table nw-data-prod:mart.fct_shipments
- **E7** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -\> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
- **E8** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping [2026-12-12T14:06:00Z, 2026-12-13T15:35:00Z]
- **E9** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T11:30:00Z', 'limit': 30})
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > shipment_marts.publish_kpis upstream_failed: 3
  > start=2026-12-13T12:19:33Z | end=2026-12-13T12:25:44Z | dag_id=shipment_marts | task_id=fct_shipments
  > shipment_marts.stg_scans success: 4
- **E12** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:00:00Z', 'limit': 15})
  > created=2026-12-13T13:19:11Z | job_id=bqjob_202612131319_00350
  > error_result=403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
  > destination=mart.fct_shipments | reservation=prod-batch | total_slot_ms=0
- **E15** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > iam: least-privilege for sa-composer on mart (SEC-482)
  > +  role       = "roles/bigquery.dataViewer"

## Usage
LLM calls: 7, input tokens: 96904, output tokens: 7201, tool calls: 16 (triage 8), wall time: 26.8s.
