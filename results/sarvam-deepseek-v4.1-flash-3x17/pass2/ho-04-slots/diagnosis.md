# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | mart.delivery_kpis stopped being refreshed after 08:27:13Z; its freshness metric rose monotonically past the 90-minute SLA (97.8 min at alert time, 242.78 min at 12:30Z) because the upstream shipment_marts Composer tasks (fct_shipments, stg_scans) now exceed the 30-minute BigQuery job timeout and fail, leaving agg_delivery_kpis/dq_checks/publish_kpis upstream_failed. |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The terraform apply at 09:05Z right-sized the prod-batch BigQuery reservation from 500 to 50 slots (commit 12d32a60, 'finops: right-size prod-batch reservation'). With one tenth of the compute, the shipment_marts queries take roughly 7-10x longer for the same total_slot_ms, exceed the 30-minute BigQuery job timeout, and the marts stop refreshing. [E7] [E16] [E11]

**Trigger:** terraform apply 2026-12-14T09:05:00Z of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 (slot_capacity 500 -> 50)

**Failure observed directly:** [E11] [E9] [E9]

## Detection
The freshness metric for tier-1 mart.delivery_kpis crossed its 90-minute SLA at 10:06Z and kept climbing to 242.78 minutes at 12:30Z; the table has not been refreshed since 08:27:13Z and the hourly shipment_marts runs are still failing, so the impact is ongoing and will not self-heal. [E1] [E4] [E20]

## Impact
mart.delivery_kpis has not been refreshed since 08:27:13Z (approx. 4h stale at 12:35Z) and mart.fct_shipments is also stale; the tier-1 ontime-dashboard reads stale delivery KPIs. Hourly shipment_marts runs continue to time out and fail, so the staleness grows until the reservation capacity is restored. [E20] [E3] [E19]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.delivery_kpis (SLA: fresh within 90 min) and mart.fct_shipments are stale for roughly 4 hours and the hourly pipeline keeps failing, so the SLA is breached and the tier-1 looker/ontime-dashboard is serving stale delivery KPIs; no evidence of wrong data or wider customer-facing outage beyond that dashboard. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed 90 min at 10:01Z; fct_shipments is the shipment_marts task that is timing out and failing, so it is the same stalled pipeline. |
| ALR-12141113-275 | same incident | Composer task shipment_marts.fct_shipments failed in run scheduled__2026-12-14T09:15:00Z with the 30-minute BigQuery job timeout — the direct cause of the stale marts. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s > 1800s threshold is the same run being stretched by the slot shortage and retries. |
| ALR-12140952-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) is unrelated to BigQuery reservation capacity and the mart freshness breach. |

## Causal chain
1. Commit 12d32a60 changes terraform/bigquery.tf slot_capacity from 500 to 50 for the prod-batch reservation. (2026-12-14T08:05:00Z) [E16] [E16]
2. Terraform apply lands the change; the reservation's slots_capacity metric drops from 500 to 50 at 09:05Z and stays there. (2026-12-14T09:05:00Z) [E7] [E11]
3. With 50 slots, the same shipment_marts queries take far longer: stg_scans runs 1373s instead of 183s for comparable total_slot_ms, and fct_shipments hits the 30-minute job timeout on all three tries. (2026-12-14T09:38:19Z) [E9] [E9] [E19]
4. fct_shipments fails, so agg_delivery_kpis, dq_checks and publish_kpis are upstream_failed and mart.delivery_kpis is not refreshed after 08:27:13Z. (2026-12-14T11:12:49Z) [E19] [E20]
5. Freshness of mart.delivery_kpis climbs past the 90-minute SLA and the alert fires at 10:06Z, reaching 242.78 minutes by 12:30Z. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a60 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50. | E16 |
| 2026-12-14T08:27:13Z | Last successful refresh of mart.delivery_kpis (computed_at). | E20 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch reservation slot_capacity 500 -> 50; slots_capacity metric drops to 50. | E7 |
| 2026-12-14T09:15:14Z | stg_scans of the 09:15 run starts and takes 1373s (vs 183s earlier) for similar total_slot_ms. | E19 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness SLA alert fires (observed 97.8 min). | E1 |
| 2026-12-14T10:08:19Z | First fct_shipments try fails with 30-minute BigQuery job timeout. | E5 |
| 2026-12-14T11:12:39Z | fct_shipments try 3/3 fails; agg_delivery_kpis/dq_checks/publish_kpis go upstream_failed. | E19 |
| 2026-12-14T12:30:00Z | mart.delivery_kpis freshness reaches 242.78 minutes; reservation still at 50 slots. | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply at 09:05 cut prod-batch slot_capacity 500 -> 50, starving shipment_marts BigQuery jobs so they exceed the 30-minute timeout and the marts stop refreshing.. slots_capacity metric steps from 500 to 50 at exactly 09:05Z and stays at 50; job durations jump ~7x with unchanged total_slot_ms and then hit the 30-minute timeout; mart.delivery_kpis last refreshed 08:27:13Z. [E11] [E9] [E7]
- **REFUTED**: Upstream data volume growth made the mart queries heavier.. raw.scan_events hourly counts are flat (~100-155/hr) with no step at 09:00, and total_slot_ms per job is comparable before and after the change. [E14] [E9]
- **REFUTED**: A code/SQL change in shipment_marts or agg_delivery_kpis slowed or broke the queries.. No commits to dags/shipment_marts in the last 72h; the only recent repo change is the terraform slot edit. [E13] [E15]
- **REFUTED**: A GCP BigQuery platform degradation caused the timeouts.. No status-page incidents overlap the window, and only jobs on the prod-batch reservation are slow while the reservation's own capacity metric shows the 500->50 step. [E8] [E11]

## Confidence and gaps
The capacity metric steps 500->50 at the exact minute of the terraform apply, job durations lengthen ~7x with unchanged total_slot_ms and then hit the 30-minute timeout, and the mart's last refresh predates the change; alternative causes (data volume, code, provider) are refuted by direct evidence.

Missing evidence:
- No change ticket or approval record for the finops terraform apply was found (search_tickets returned only unrelated INC-2317 and runbook RB-101).
- Per-job queue wait time was not inspected, so the exact slot shortfall is not quantified beyond the 500->50 capacity step.

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-14T10:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > anomalous points (robust z\>5): 21; first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E9** (list_warehouse_jobs {'start': '2026-12-14T08:00:00Z', 'end': '2026-12-14T12:35:00Z', 'limit': 25})
  > duration_s=1373 | total_slot_ms=24102842
  > duration_s=1800 | total_slot_ms=41742355 | error_result=Job execution was cancelled: Job timed out after 30 minutes.
  > duration_s=340 | total_slot_ms=34424049
- **E11** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
  > first at 2026-12-14T09:05:00Z value=50.00
  > in window: min=50.00 max=500.00 mean=260.76
- **E13** (repo_log {'path': 'dags/shipment_marts', 'since': 'now-72h'})
  > (no commits match)
- **E14** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', event_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 04:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 09:00:00 | 116
- **E15** (repo_log {'since': 'now-72h', 'limit': 15})
  > finops: right-size prod-batch reservation
- **E16** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > shipment_marts.agg_delivery_kpis upstream_failed: 1
  > shipment_marts.fct_shipments failed: 1
  > start=2026-12-14T09:15:14Z | end=2026-12-14T09:38:07Z | dag_id=shipment_marts | task_id=stg_scans
  > try_number=3 | state=failed | duration_s=1800
- **E20** (query_warehouse {'sql': 'SELECT MAX(computed_at) AS last_refresh, COUNT(*) AS rows FROM mart.delivery_kpis'})
  > 2026-12-14 08:27:13 | 105

## Usage
LLM calls: 10, input tokens: 139738, output tokens: 6640, tool calls: 20 (triage 8), wall time: 30.6s.
