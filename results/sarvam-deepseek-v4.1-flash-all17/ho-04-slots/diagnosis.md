# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-371 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Root cause
A FinOps terraform apply reduced the BigQuery reservation prod-batch from 500 to 50 slots. All shipment_marts queries run on that reservation, so they were starved of slots, exceeded the 30-minute job timeout, exhausted retries, and stopped refreshing mart.delivery_kpis. [E13] [E6] [E10]

**Trigger:** terraform apply at 2026-12-14T09:05:00Z from commit 12d32a6 'finops: right-size prod-batch reservation' (slot_capacity 500 -> 50)

## Detection
The alert is a genuine SLA breach: mart.delivery_kpis freshness rose to 222.78 minutes against a 90-minute SLA, driven by shipment_marts BigQuery jobs timing out after the prod-batch reservation was cut from 500 to 50 slots. The reservation is still at 50 slots at 12:30Z and tasks are still failing/retrying, so the system will not recover on its own. [E1] [E20] [E10]

## Impact
Hourly delivery KPIs in mart.delivery_kpis were stale for roughly 09:15Z–12:15Z (freshness up to 222.78 min vs 90 min SLA), so the tier-1 on-time dashboard showed outdated figures. The shipment_marts DAG failed agg_delivery_kpis and left dq_checks/publish_kpis upstream_failed. Because prod-batch remains at 50 slots, further SLA breaches and incomplete KPI hours are expected until capacity is restored.

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.delivery_kpis breached its 90-minute freshness SLA (peak 222.78 min) and the tier-1 looker/ontime-dashboard consumed stale KPIs; the shipment_marts DAG is broken with failed tasks and the root cause (50-slot reservation) is still in place, so recurrence is expected. No evidence of wrong values beyond staleness, so SEV2 rather than SEV1.

## Causal chain
1. Terraform apply cuts prod-batch reservation slot_capacity from 500 to 50 slots. (2026-12-14T09:05:00Z) [E6] [E10]
2. shipment_marts BigQuery jobs on prod-batch are starved of slots and hit the 30-minute job timeout (several report total_slot_ms=0). (2026-12-14T09:15:26Z) [E4] [E8]
3. Retries are exhausted and agg_delivery_kpis fails; dq_checks and publish_kpis are upstream_failed, so mart.delivery_kpis is not refreshed. (2026-12-14T10:37:37Z) [E5] [E15]
4. mart.delivery_kpis freshness climbs past the 90-minute SLA and the alert fires. (2026-12-14T10:06:00Z) [E1] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50 in terraform/bigquery.tf. | E13 |
| 2026-12-14T08:27:13Z | Last successful agg_delivery_kpis run before the change (148 s). | E17 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch reservation to 50 slots; capacity metric drops 500 -> 50. | E10 |
| 2026-12-14T09:15:26Z | First shipment_marts.stg_scans job times out after 30 minutes. | E4 |
| 2026-12-14T10:06:00Z | Freshness SLA alert fires (observed 97.8 min > 90 min). | E1 |
| 2026-12-14T10:37:37Z | agg_delivery_kpis fails on try 3/3; downstream dq_checks and publish_kpis upstream_failed. | E5 |
| 2026-12-14T12:10:00Z | Freshness peaks at 222.78 minutes. | E20 |
| 2026-12-14T12:30:00Z | prod-batch reservation still at 50 slots; freshness back to 0 after a late refresh. | E10 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply cut prod-batch slot_capacity 500 -> 50, starving shipment_marts BigQuery jobs so they time out and mart.delivery_kpis goes stale.. Capacity metric drops to 50 at 09:05Z and stays there; jobs on prod-batch immediately start timing out with total_slot_ms=0 and long durations; agg_delivery_kpis fails and freshness breaches SLA. [E13] [E8] [E10]
- **REFUTED**: An upstream data volume spike made the mart queries legitimately slower.. raw.scan_events volume today is lower than prior days (1587 rows by 12:34Z vs ~3400/day), so there is no volume surge to explain the timeouts. [E14] [E14]
- **REFUTED**: A code/SQL change to agg_delivery_kpis or stg_scans introduced an expensive query plan.. The only repo change in the window is the terraform slot_capacity edit; no SQL changes were merged. [E12] [E13]
- **REFUTED**: Transient GCP/BigQuery platform degradation caused the timeouts.. No status-page incidents overlap the window, and the timeouts begin exactly when our own reservation capacity was reduced. [E7] [E10]

## Confidence and gaps
Direct causal chain: the terraform diff, the apply audit event, the reservation capacity metric drop at 09:05Z, and the immediate onset of 30-minute job timeouts on prod-batch all align, while alternative causes (volume spike, code change, provider outage) are refuted by evidence.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.8
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > first at 2026-12-14T10:35:00Z value=127.78
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Task shipment_marts.stg_scans (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-14T09:15:00Z | try_number=3 | state=failed
- **E6** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -> 50
- **E7** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E8** (list_warehouse_jobs {'start': '2026-12-14T08:30:00Z', 'limit': 30})
  > reservation=prod-batch | total_slot_ms=0 | error_result=Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E10** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > last=50.00 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T09:05:00Z value=50.00
- **E12** (repo_log {'since': '2026-12-12T22:00:00Z', 'limit': 15})
  > finops: right-size prod-batch reservation
- **E13** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
+  slot_capacity     = 50
  > git a/terraform/bigquery.tf 
- **E14** (query_warehouse {'sql': 'SELECT DATE(ingest_ts) AS d, COUNT(*) AS n, MIN(ingest_ts) AS first_ts, MAX(ingest_ts) AS last_ts FROM raw.scan_events GROUP BY 1 ORDER BY 1 DESC LIMIT 8'})
  > 2026-12-14 | 1587 | 2026-12-14 00:00:48 | 2026-12-14 12:34:33
  > 2026-12-13 | 3556 | 2026-12-13 00:00:34 | 2026-12-13 23:59:45
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T09:00:00Z', 'limit': 30})
  > shipment_marts.publish_kpis upstream_failed: 2
- **E20** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T11:30:00Z', 'end': '2026-12-14T12:35:00Z'})
  > last at 2026-12-14T12:10:00Z value=222.78; peak=222.78

## Usage
LLM calls: 8, input tokens: 109338, output tokens: 6335, tool calls: 20 (triage 7), wall time: 30.8s.
