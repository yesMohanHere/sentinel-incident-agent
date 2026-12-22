# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | mart.delivery_kpis (tier 1, 90-min freshness SLA) stopped being refreshed: freshness_minutes climbed monotonically from ~2 min after the 08:30 refresh to 97.8 min when the alert fired at 10:06 and 242.78 min by 12:30, while the shipment_marts DAG's BigQuery tasks repeatedly hit the 30-minute task timeout. |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The BigQuery reservation prod-batch was right-sized from 500 to 50 slots by a terraform apply at 2026-12-14T09:05Z. With one tenth of the slots, the shipment_marts queries run roughly 6-10x longer (stg_scans 1373 s vs 183-253 s before; fct_shipments exceeds the 1800 s task timeout), so the DAG's tasks time out, the mart tables stop refreshing and freshness breaches the 90-minute SLA. [E7] [E13] [E14]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 ("finops: right-size prod-batch reservation") at 2026-12-14T09:05:00Z, changing slot_capacity 500 -> 50

**Failure observed directly:** [E14] [E12] [E12]

## Detection
The alert fired on a genuine SLA breach: mart.delivery_kpis freshness rose from a ~30 min baseline to 97.8 min at 10:06 and kept climbing to 242.78 min at 12:30, with no successful mart refresh since ~08:30. The cause is an applied capacity change that is still in place (slots_capacity still 50 at 12:30), so the system will not recover on its own. [E1] [E4] [E14]

## Impact
mart.delivery_kpis and mart.fct_shipments (both tier 1) have not been refreshed since the ~08:30 run; freshness is 242.78 min against a 90-min SLA and still growing. The shipment_marts DAG's 09:15 run failed after 3 timed-out attempts and the 10:15 run is still retrying, so agg_delivery_kpis, dq_checks and publish_kpis are upstream_failed. The On-Time Delivery dashboard used by operations leadership is therefore showing stale KPIs. If the 50-slot reservation stays in place, every hourly run will keep timing out and the mart will remain stale indefinitely. [E4] [E6] [E19]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis, 90-min SLA) and tier-1 mart.fct_shipments are stale far beyond SLA with ongoing impact (freshness 242.78 min and rising, no successful refresh since ~08:30), and the tier-1 looker/ontime-dashboard used by operations leadership is serving stale data. The DAG has exhausted retries and downstream tasks are upstream_failed. [E3] [E19] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed 90 min at 10:01 (95.5) — the same stalled shipment_marts run that starves mart.delivery_kpis; fct_shipments is the upstream task that timed out. |
| ALR-12141113-275 | same incident | Composer task shipment_marts.fct_shipments failed (run scheduled__2026-12-14T09:15:00Z) — the direct consequence of the slot starvation causing the freshness breach. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8 s > 1800 s threshold — the same run stretched by 30-minute task timeouts after the slot cut. |
| ALR-12140952-713 | separate | eta-api managed TLS certificate expiry notice (20 days, auto-renewing, P4) is unrelated to BigQuery reservation capacity and has no dependency on the shipment_marts path. |

## Causal chain
1. Commit 12d32a6 changes terraform/bigquery.tf slot_capacity for prod-batch from 500 to 50 (finops right-sizing). (2026-12-14T08:05:00Z) [E10] [E13]
2. Terraform apply lands the change on bq-reservation/prod-batch; the reservation capacity metric steps from 500 to 50 at 09:05 and stays there. (2026-12-14T09:05:00Z) [E7] [E14]
3. With 1/10th the slots and unchanged input volume, shipment_marts queries slow down sharply: stg_scans takes 1373 s (vs 183-253 s in the 07:00/08:00 runs) and fct_shipments runs past the 1800 s task timeout. (2026-12-14T09:15:14Z) [E12] [E9] [E17]
4. fct_shipments fails all three tries with 'Job timed out after 30 minutes'; agg_delivery_kpis, dq_checks and publish_kpis go upstream_failed, so mart.fct_shipments and mart.delivery_kpis are not refreshed. (2026-12-14T11:12:39Z) [E6] [E20]
5. mart.delivery_kpis freshness climbs past the 90-minute SLA (97.8 at 10:06, 242.78 at 12:30) and the freshness alert fires. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50 in terraform/bigquery.tf | E10 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch slot_capacity 500 -> 50; capacity metric drops to 50 | E7 |
| 2026-12-14T09:15:14Z | First post-change stg_scans job starts and takes 1373 s (vs 183-253 s earlier) | E12 |
| 2026-12-14T10:08:19Z | fct_shipments try 1/3 fails: Job timed out after 30 minutes | E5 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness alert fires at 97.8 min (>90 SLA) | E1 |
| 2026-12-14T11:12:39Z | fct_shipments try 3/3 fails; run scheduled__2026-12-14T09:15:00Z marked failed and downstream tasks upstream_failed | E6 |
| 2026-12-14T12:30:00Z | Freshness reaches 242.78 min and reservation capacity is still 50 — impact ongoing | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform right-sizing of bq-reservation/prod-batch (slot_capacity 500 -> 50, applied 09:05) starved shipment_marts of slots, causing 30-minute task timeouts and the freshness SLA breach.. Capacity metric steps 500 -> 50 at exactly 09:05 and stays at 50; job durations jump from 183-403 s to 1373-1800 s with comparable slot-ms; timeouts start on the first post-change run; input volume is flat. [E14] [E12] [E9]
- **REFUTED**: An upstream data-volume spike made the mart queries legitimately slower.. raw.scan_events hourly counts are flat (102-155 rows per hour from 04:00 to 12:00) with no surge around the onset, and per-job slot-ms are in the same range as before the change. [E17] [E17]
- **REFUTED**: A code or SQL change in the shipment_marts DAG or agg_delivery_kpis.sql introduced a slow or broken query.. The only repo commit in the 36 hours before the alert is the terraform slot_capacity change; no SQL or DAG code changed. [E10] [E13]
- **REFUTED**: A GCP-side BigQuery degradation or platform event caused the timeouts.. No status-page incidents overlap the window, and the slowdown coincides exactly with our own reservation capacity change rather than a provider event. [E8] [E14]

## Confidence and gaps
The causal chain is directly observed: the terraform apply at 09:05 is recorded, the reservation capacity metric steps 500 -> 50 at the same minute and remains at 50, the first post-change jobs run 6-10x longer with comparable slot-ms, and the 30-minute timeouts begin on that run. Demand is flat, no code changed, and no provider incident exists.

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
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > anomalous points (robust z\>5): 21; first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > state=failed | duration_s=1800 | bq_job_id=bqjob_202612141042_00347
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E9** (list_warehouse_jobs {'start': '2026-12-14T07:00:00Z', 'limit': 30})
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=183
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=403
- **E10** (repo_log {'since': '2026-12-13T12:00:00Z', 'limit': 20})
  > finops: right-size prod-batch reservation
  > terraform/bigquery.tf | 2 +-
- **E12** (list_warehouse_jobs {'start': '2026-12-14T09:00:00Z', 'limit': 30})
  > created=2026-12-14T09:15:14Z | job_id=bqjob_202612140915_00344
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=1373
  > durations: median=1800s max=1800s
- **E13** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50
- **E14** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
  > first at 2026-12-14T09:05:00Z value=50.00
- **E17** (query_warehouse {'sql': "SELECT 'scan_events' AS tbl, DATE_TRUNC('hour', event_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 04:00:00' GROUP BY 1,2 ORDER BY 2 DESC LIMIT 10"})
  > scan_events | 2026-12-14 09:00:00 | 116
  > scan_events | 2026-12-14 04:00:00 | 102
- **E19** (get_topology {'component': 'looker/ontime-dashboard'})
  > On-Time Delivery dashboard used by operations leadership
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T09:00:00Z', 'limit': 15})
  > shipment_marts.agg_delivery_kpis upstream_failed: 1
  > shipment_marts.publish_kpis upstream_failed: 1

## Usage
LLM calls: 9, input tokens: 129805, output tokens: 7206, tool calls: 20 (triage 8), wall time: 26.8s.
