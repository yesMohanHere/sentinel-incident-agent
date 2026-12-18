# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-371 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A terraform apply (commit 04c6b87, SEC-482) downgraded sa-composer's role on dataset mart from roles/bigquery.dataEditor to roles/bigquery.dataViewer. The Composer DAG shipment_marts runs as sa-composer and can no longer write mart.fct_shipments, so every fct_shipments task fails with 403 updateData and the downstream delivery KPI table is never refreshed. [E11] [E6] [E19]

**Trigger:** terraform apply at 2026-12-13T13:02Z of commit 04c6b87a9522c61e7c9693ca3405477d59aead35 ("iam: least-privilege for sa-composer on mart (SEC-482)")

## Detection
The freshness metric for tier-1 mart.delivery_kpis crossed its 90-minute SLA at 14:06Z and has kept climbing to 182 minutes at 15:30Z; the underlying shipment_marts runs have failed with 403 permission errors on every attempt since 13:19Z, so the table will not refresh on its own. [E1] [E3] [E13]

## Impact
mart.fct_shipments last written 12:25:44Z and mart.delivery_kpis last computed 12:27:52Z (last kpi_hour 12:00Z); the 13:15Z, 14:15Z and 15:15Z hourly runs all failed, so delivery KPIs are ~3 hours stale and the tier-1 ontime-dashboard is showing outdated numbers. Impact continues until the IAM binding is restored and the failed runs are re-run.

Affected components: `iam/sa-composer`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.delivery_kpis is stale beyond its 90-minute SLA with ongoing impact (freshness 182 min and rising, downstream tier-1 looker/ontime-dashboard serving ~3h-old KPIs), and the hourly shipment_marts pipeline is broken; no evidence of broader customer-facing data corruption, so SEV2 rather than SEV1.

## Causal chain
1. Terraform apply changes the composer_mart_editor binding for sa-composer on dataset mart from dataEditor to dataViewer (least-privilege change SEC-482). (2026-12-13T13:02:00Z) [E6] [E11]
2. SetIamPolicy on dataset mart removes roles/bigquery.dataEditor from sa-composer@nw-data-prod. (2026-12-13T13:03:00Z) [E6]
3. The 13:15Z shipment_marts run starts; stg_scans succeeds but fct_shipments, running as sa-composer, fails with 403 updateData on mart.fct_shipments on all three tries. (2026-12-13T13:19:11Z) [E19] [E10]
4. Downstream tasks agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not refreshed; the same failure repeats in the 14:15Z and 15:15Z runs. (2026-12-13T13:24:50Z) [E10] [E5]
5. Table freshness for mart.delivery_kpis grows past the 90-minute SLA and the Cloud Monitoring policy fires. (2026-12-13T14:06:00Z) [E1] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T12:25:44Z | Last successful write to mart.fct_shipments (12:15Z run); mart.delivery_kpis computed at 12:27:52Z. | E20 |
| 2026-12-13T13:02:00Z | Terraform apply downgrades sa-composer on dataset mart from dataEditor to dataViewer (SEC-482). | E6 |
| 2026-12-13T13:03:00Z | SetIamPolicy on dataset mart removes roles/bigquery.dataEditor for sa-composer. | E6 |
| 2026-12-13T13:19:30Z | First 403 Access Denied on mart.fct_shipments from shipment_marts.fct_shipments (run 13:15Z). | E4 |
| 2026-12-13T13:24:50Z | Third try of fct_shipments fails; downstream tasks upstream_failed, delivery_kpis not refreshed. | E5 |
| 2026-12-13T14:06:00Z | Freshness SLA alert ALR-12131405-371 fires (observed 97.1 min > 90 min). | E1 |
| 2026-12-13T15:26:35Z | Latest 403 failure (15:15Z run); freshness reaches 182.13 min at 15:30Z. | E3 |

## Hypotheses considered
- **SUPPORTED**: Terraform IAM change at 13:02-13:03Z downgraded sa-composer from bigquery.dataEditor to bigquery.dataViewer on dataset mart, so shipment_marts can no longer write mart tables and delivery_kpis goes stale.. The diff and IAM audit event show the role downgrade, and every BigQuery job since 13:19Z fails with 403 updateData on mart.fct_shipments as principal sa-composer; the last successful write was 12:25:44Z, before the change. [E11] [E19] [E20]
- **REFUTED**: Upstream ingestion (scan-stream, orders-cdc, partner_manifest_load) delayed or broke the shipment_marts run.. In the failing runs stg_scans succeeded and the failure is a 403 permission error on the write to mart.fct_shipments, not a missing-input or upstream task failure. [E10] [E13]
- **REFUTED**: BigQuery platform/reservation capacity issue (prod-batch) or GCP outage slowed the aggregation job.. No status-page incidents overlap the window, and the failing jobs report total_slot_ms=0 with an accessDenied error rather than quota or slot exhaustion. [E7] [E19]
- **REFUTED**: False alarm / expected behaviour or self-recovered blip.. Freshness is still rising (182.13 min at 15:30Z) and the 15:15Z run also failed with 403, so the condition is ongoing and will not clear without a permission fix. [E3] [E5]

## Confidence and gaps
Direct causal chain: the terraform diff and IAM audit event show the exact role downgrade, the BigQuery job history shows the same principal failing with 403 updateData immediately after, and the table contents confirm no refresh since 12:27Z. No competing cause is supported.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-13T14:06:00Z"
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > last=182.13 at 2026-12-13T15:30:00Z
  > first at 2026-12-13T14:35:00Z value=127.13
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > run_id=scheduled__2026-12-13T15:15:00Z | try_number=3 | state=failed
- **E6** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer for serviceAccount:sa-composer@nw-data-prod.iam.gserviceaccount.com
  > Apply: google_bigquery_dataset_iam_member.composer_mart_editor role roles/bigquery.dataEditor -> roles/bigquery.dataViewer
  > SetIamPolicy on dataset mart: removed roles/bigquery.dataEditor, added roles/bigquery.dataViewer
- **E7** (get_service_health {'start': '2026-12-12T14:06:00Z'})
  > No status-page incidents overlapping
- **E10** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T10:00:00Z', 'limit': 25})
  > task_id=fct_shipments | run_id=scheduled__2026-12-13T13:15:00Z | try_number=1 | state=up_for_retry
  > shipment_marts.agg_delivery_kpis upstream_failed: 3
  > task_id=stg_scans | run_id=scheduled__2026-12-13T13:15:00Z | try_number=1 | state=success
- **E11** (repo_show {'commit': '04c6b87a9522c61e7c9693ca3405477d59aead35'})
  > -  role       = "roles/bigquery.dataEditor"
+  role       = "roles/bigquery.dataViewer"
  > iam: least-privilege for sa-composer on mart (SEC-482)
  > +  role       = "roles/bigquery.dataViewer"
- **E13** (search_logs {'severity_min': 'ERROR', 'contains': '403|denied|accessDenied', 'start': '2026-12-13T12:00:00Z', 'limit': 15})
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > Permission bigquery.tables.updateData denied
- **E19** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=fct_shipments | destination=mart.fct_shipments
  > 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied
  > reservation=prod-batch | total_slot_ms=0 | error_result=403 Access Denied
- **E20** (query_warehouse {'sql': "SELECT 'mart.delivery_kpis' AS tbl, CAST(MAX(kpi_hour) AS VARCHAR) AS last_kpi_hour, CAST(MAX(computed_at) AS VARCHAR) AS last_computed, COUNT(*) AS rows FROM mart.delivery_kpis UNION ALL SELECT 'mart.fct_shipments', NULL, CAST(MAX(updated_at) AS VARCHAR), COUNT(*) FROM mart.fct_shipments"})
  > mart.delivery_kpis | 2026-12-13 12:00:00 | 2026-12-13 12:27:52 | 106

## Usage
LLM calls: 8, input tokens: 113056, output tokens: 6344, tool calls: 20 (triage 7), wall time: 30.0s.
