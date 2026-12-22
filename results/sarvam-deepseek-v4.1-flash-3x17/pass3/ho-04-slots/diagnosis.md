# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | mart.delivery_kpis stopped being refreshed: freshness climbed from ~2 minutes after the 08:30 refresh to 97.8 minutes at 10:06 (alert) and 242.78 minutes at 12:30, while shipment_marts tasks fct_shipments and stg_scans repeatedly hit the 30-minute BigQuery job timeout. |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The FinOps right-sizing commit cut the prod-batch BigQuery reservation from 500 to 50 slots and was applied at 09:05; shipment_marts queries then ran roughly ten times slower (e.g. stg_scans 1373s vs 188-253s baseline) and exceeded the 30-minute task timeout, so mart.delivery_kpis was never refreshed. [E7] [E15] [E11]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 (slot_capacity 500 -> 50) at 2026-12-14T09:05:00Z

**Failure observed directly:** [E11] [E10]

## Detection
The alert is a genuine SLA breach: mart.delivery_kpis freshness rose monotonically to 242.78 minutes and was still 242.78 at 12:30, with no refresh since 08:27, and the underlying Composer tasks are still failing with 30-minute BigQuery timeouts. Nothing announced, scheduled or self-recovering explains it. [E1] [E4] [E5]

## Impact
mart.delivery_kpis has not been refreshed since computed_at 2026-12-14 08:27:13 (latest kpi_hour 08:00), so the tier-1 on-time delivery dashboard is showing data roughly four hours old; the shipment_marts DAG is failing repeatedly and will keep failing until slot capacity is restored. [E13] [E3] [E10]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.delivery_kpis is ~4 hours stale against a 90-minute SLA with ongoing impact (freshness still rising at 12:30, tasks still timing out), and the tier-1 downstream looker/ontime-dashboard is serving stale delivery KPIs. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed 90 minutes at 10:01, five minutes before the delivery_kpis alert; fct_shipments is the upstream task that is timing out on the starved reservation. |
| ALR-12141113-275 | same incident | Composer task shipment_marts.fct_shipments failed in run scheduled__2026-12-14T09:15:00Z with the 30-minute BigQuery timeout caused by the slot cut. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s is the direct consequence of the same timed-out tasks on the reduced reservation. |
| ALR-12140952-713 | separate | ETA API managed certificate expiry notice (20 days, auto-renewal) is unrelated to BigQuery slot capacity and the mart freshness breach. |

## Causal chain
1. Commit 12d32a60 changes google_bigquery_reservation.prod_batch slot_capacity from 500 to 50 in terraform/bigquery.tf. (2026-12-14T08:05:00Z) [E14] [E15]
2. Terraform apply lands the change; the reservation's slots_capacity metric drops from 500 to 50 and stays there. (2026-12-14T09:05:00Z) [E7] [E11]
3. shipment_marts jobs on prod-batch slow down ~10x: stg_scans takes 1373s and fct_shipments runs 1800s and is cancelled. (2026-12-14T09:15:14Z) [E10] [E10]
4. Repeated 30-minute BigQuery timeouts fail fct_shipments and stg_scans across retries. (2026-12-14T10:08:19Z) [E5] [E6]
5. mart.delivery_kpis is never refreshed; freshness climbs past the 90-minute SLA and the alert fires. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a60 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50. | E14 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch reservation slot_capacity from 500 to 50. | E7 |
| 2026-12-14T09:15:14Z | First post-change stg_scans job on prod-batch runs 1373s (baseline 188-253s). | E10 |
| 2026-12-14T10:06:00Z | Alert ALR-12141005-511 fires: mart.delivery_kpis freshness 97.8 minutes > 90. | E1 |
| 2026-12-14T10:08:19Z | First fct_shipments task failure: BigQuery job timed out after 30 minutes. | E5 |
| 2026-12-14T11:12:39Z | Third fct_shipments try fails; task instance marked failed (duration 1800s). | E6 |
| 2026-12-14T12:30:00Z | mart.delivery_kpis freshness still 242.78 minutes; reservation still at 50 slots. | E4 |

## Hypotheses considered
- **SUPPORTED**: FinOps right-sizing of bq-reservation/prod-batch (slot_capacity 500 -> 50, committed 08:05, applied 09:05) starved shipment_marts jobs of slots, causing 30-minute timeouts and stalling mart.delivery_kpis past its 90-minute SLA.. The capacity metric drops to 50 at exactly 09:05 and stays there; job durations jump from a 128s median to 1800s timeouts immediately after, with unchanged SQL and DAG cadence. [E11] [E12] [E10]
- **REFUTED**: Upstream raw data volume grew sharply, making the mart queries legitimately more expensive.. No volume or data anomaly appears; the same jobs that took 188-253s before 09:05 took 1373-1800s after, and the only change in the window is the reservation slot value. [E12] [E10]
- **REFUTED**: A code or SQL change in shipment_marts or agg_delivery_kpis made the jobs expensive or broken.. The only commit in the 36 hours before the alert is the terraform slot_capacity change; no SQL or DAG code changed. [E14] [E15]
- **REFUTED**: A Google Cloud BigQuery platform incident caused the job timeouts.. No status-page incidents overlap the window, and only prod-batch workloads are affected while the reservation capacity metric shows our own change. [E8] [E11]

## Confidence and gaps
Direct measurement of the reservation capacity dropping 500 -> 50 at 09:05, the matching terraform apply and commit, and the immediate ~10x slowdown and 30-minute timeouts of the dependent jobs; no competing change or provider event exists.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[2]: 36

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.8
  > "fired_at": "2026-12-14T10:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > looker/ontime-dashboard (tier 1, dashboard)
  > Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T10:50:00Z value=142.78
  > 2026-12-14T10:00:00Z 92.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > 2026-12-14T10:08:19Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > start=2026-12-14T10:42:39Z | end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > error=google.api_core.exceptions: Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > slot_capacity 500 -\> 50
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E10** (list_warehouse_jobs {'start': '2026-12-14T08:30:00Z', 'limit': 25})
  > x8 Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > created=2026-12-14T09:15:14Z | job_id=bqjob_202612140915_00344
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=1373
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=1800
  > durations: median=1800s max=1800s
- **E11** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T04:00:00Z'})
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
  > first at 2026-12-14T09:05:00Z value=50.00
  > in window: min=50.00 max=500.00 mean=316.50
- **E12** (list_warehouse_jobs {'start': '2026-12-14T05:00:00Z', 'end': '2026-12-14T09:10:00Z', 'limit': 25})
  > durations: median=128s max=403s
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=188
- **E13** (query_warehouse {'sql': 'SUMMARIZE mart.delivery_kpis'})
  > 2026-12-14 08:27:13
- **E14** (repo_log {'since': '2026-12-12T22:00:00Z', 'limit': 15})
  > finops: right-size prod-batch reservation
  > terraform/bigquery.tf | 2 +-
- **E15** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50

## Usage
LLM calls: 8, input tokens: 109717, output tokens: 6979, tool calls: 15 (triage 8), wall time: 30.7s.
