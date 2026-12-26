# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis breached its 90-minute freshness SLA (97.8 minutes at firing, 242.78 minutes by 12:30Z) because the hourly shipment_marts DAG stopped completing: fct_shipments and stg_scans BigQuery jobs hit the 30-minute job timeout and failed after three tries. |
| **Why** | The terraform apply at 09:05Z right-sized google_bigquery_reservation.prod_batch slot_capacity from 500 to 50; all shipment_marts jobs run on that reservation, so the same queries took 4-10x longer, hit the 30-minute job timeout and failed, leaving the marts unrefreshed. |
| **What to change** | Infrastructure change: Restore google_bigquery_reservation.prod_batch slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it now, then re-run the failed shipment_marts hours in order so mart.fct_shipments and mart.delivery_kpis catch up. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 2 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Restore google_bigquery_reservation.prod_batch slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it now, then re-run the failed shipment_marts hours in order so mart.fct_shipments and mart.delivery_kpis catch up. [E7] [E12] [E13]

Why this fixes it: The terraform apply at 09:05Z cut the prod-batch reservation from 500 to 50 slots; every shipment_marts job runs on that reservation, so the same queries went from 100-403s to 1373-1800s and hit the 30-minute job timeout, leaving the marts unrefreshed. Restoring the last value known to work removes the starvation at its source; the timeout is a symptom and is not changed. The edit is made in the file that manages the reservation so the next apply does not undo the fix.

Component: `bq-reservation/prod-batch` (owner: platform-infra). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/terraform/bigquery.tf
+++ b/terraform/bigquery.tf
@@ -2,7 +2,7 @@
 resource "google_bigquery_reservation" "prod_batch" {
   name              = "prod-batch"
   location          = "us-central1"
-  slot_capacity     = 50
+  slot_capacity     = 500
   ignore_idle_slots = false
 }
 
````

- `terraform/bigquery.tf`: Restore the reservation capacity that worked before the finops right-size apply, so the next terraform apply does not re-cut it to 50.

Confirm first:

- [ ] Confirm no other terraform change is pending on prod-batch that would conflict with the slot_capacity revert.
- [ ] Confirm the shipment_marts DAG's catchup/backfill settings so the missed hours can be re-run in order without duplicating data.

### Steps for the engineer

1. Review the revert of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 (or the one-line edit to terraform/bigquery.tf) and confirm the plan shows only google_bigquery_reservation.prod_batch slot_capacity 50 -> 500.
2. Apply it now with the normal terraform pipeline for prod-batch; do not wait for the next scheduled run and do not change the 30-minute job timeout.
3. Confirm slots_capacity for bq-reservation/prod-batch reads 500 and that the next shipment_marts run's stg_scans and fct_shipments jobs complete in the 100-400s range with no timeout error_result.
4. Clear the failed task instances for the shipment_marts runs from scheduled__2026-12-14T09:15:00Z onward and re-run them oldest first (or backfill 09:00-12:00 if the DAG supports it), in task order stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis.
5. Verify mart.fct_shipments and mart.delivery_kpis have advanced past their last good computed_at values (08:24:27Z and 08:27:13Z) and that kpi_hour covers 09:00 through the current hour with no gaps; expect roughly 1-1.5 hours of sequential catch-up.

### Impact of the change

shipment_marts jobs stop timing out and the hourly DAG completes again, so mart.delivery_kpis and mart.fct_shipments return to their 90-minute freshness SLA and the on-time dashboard stops serving roughly four-hour-stale KPIs. Without the change the reservation stays at 50 slots, every hourly run keeps failing after three 30-minute timeouts, and the SLA breach and stale data continue to grow.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cost increase: prod-batch returns to 500 slots, undoing the finops saving the right-size apply was meant to make. | high | Accept the cost for the SLA; afterwards run one full shipment_marts cycle at 500 slots, record peak concurrent slot usage, and set a measured capacity from that number as a separate validated change. |
| Re-running the missed hours out of order leaves mart.delivery_kpis computed from stale upstream staging data. | medium | Re-run oldest first and in task order stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis; check kpi_hour coverage for gaps afterwards. |
| The terraform apply is reverted by another pipeline run or a later finops commit before the fix lands. | low | Land the edit in terraform/bigquery.tf (not just a console change) and confirm the plan shows only the slot_capacity change before applying. |

### How to validate it

| Check | Expected |
|---|---|
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch | 500 (was 50 since 2026-12-14T09:05:00Z) |
| Next shipment_marts stg_scans and fct_shipments BigQuery jobs | duration in the 100-400s range, no 'Job timed out after 30 minutes' error_result |
| max computed_at and max kpi_hour in mart.delivery_kpis | computed_at later than 2026-12-14 08:27:13 and kpi_hour covering 09:00 through the current hour with no gaps |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back below 90 minutes after the backfill completes |

### Rollback

Revert the terraform edit back to slot_capacity = 50 and apply, accepting that shipment_marts will time out again; only do this if the capacity restore itself is shown to be harmful.

Roll back when: Jobs still hit the 30-minute timeout at 500 slots, or slot usage/cost spikes unexpectedly, indicating the capacity change is not the whole story and the incident must be re-investigated.

### Alternatives not chosen

- Raise the 30-minute BigQuery job timeout instead of restoring capacity.: The timeout is a symptom of slot starvation; longer-running starved jobs would still miss the 90-minute freshness SLA and cost more slot-ms.
- Set an intermediate capacity such as 200 slots.: No measurement supports an intermediate value; fct_shipments alone consumes about 43M slot-ms per run, so restore the last value known to work and right-size from measured peak usage later.
- Wait for the next scheduled terraform run to pick up a fix.: Capacity is still 50 slots and freshness is still climbing; the breach is ongoing and each hour adds another failed run to backfill.

### Later

- Configuration change: Alert on reservation slot_capacity changes, or require a load test before a finops right-size apply, so a capacity cut cannot silently break the delivery_kpis SLA.
- Configuration change: Add a freshness/computed_at check on mart.delivery_kpis that fires before the 90-minute SLA is breached (the current alert fired at 97.8 minutes, already late).
- Configuration change: Add a reservation-utilisation or job-duration alert for shipment_marts so slot starvation is visible before three retries burn 90 minutes.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.alternatives[1].option: 200

## Root cause
The terraform apply at 09:05Z right-sized google_bigquery_reservation.prod_batch slot_capacity from 500 to 50; all shipment_marts jobs run on that reservation, so the same queries took 4-10x longer, hit the 30-minute job timeout and failed, leaving the marts unrefreshed. [E7] [E14] [E12]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 (finops: right-size prod-batch reservation) at 2026-12-14T09:05:00Z

**Failure observed directly:** [E12] [E13] [E13]

## Detection
A terraform apply cut the prod-batch reservation from 500 to 50 slots, so shipment_marts BigQuery jobs time out after 30 minutes and the tier-1 mart.delivery_kpis table is roughly four hours stale and still degrading. [E7] [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The reservation is still at 50 slots and mart.delivery_kpis has not been recomputed since 08:27:13Z, with freshness still climbing to 242.78 minutes at 12:30Z, so the SLA breach and stale data are ongoing. [E12] [E4] [E17]

## Impact
mart.delivery_kpis has not been recomputed since 08:27:13Z (max kpi_hour 08:00) and mart.fct_shipments since 08:24:27Z; the on-time dashboard is serving roughly four-hour-stale KPIs and the missed hours will need backfill once capacity is restored. [E17] [E17] [E3]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

Severity rationale: Tier-1 mart.delivery_kpis is stale beyond its 90-minute SLA with ongoing impact (freshness still rising at 242.78 minutes), the tier-1 shipment_marts DAG is broken, and the tier-1 looker/ontime-dashboard consumes it. [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed the same 90-minute threshold five minutes earlier; fct_shipments is the task that timed out and its max updated_at is 08:24:27Z. |
| ALR-12141113-275 | same incident | Composer task failure for shipment_marts.fct_shipments in run scheduled__2026-12-14T09:15:00Z, the same timed-out task. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s is the same stalled run whose tasks are timing out. |
| ALR-12140952-713 | separate | eta-api TLS certificate expiry notice, auto-renewing and 20 days out; no dependency link to mart.delivery_kpis. |

## Causal chain
1. Terraform apply cuts prod-batch reservation slot_capacity from 500 to 50. (2026-12-14T09:05:00Z) [E7] [E12]
2. shipment_marts jobs on prod-batch slow from 100-403s to 1373-1800s with 10x fewer slots. (2026-12-14T09:38:19Z) [E9] [E13]
3. fct_shipments and stg_scans jobs hit the 30-minute timeout and fail after three tries. (2026-12-14T10:08:19Z) [E5] [E6]
4. The DAG never completes, so mart.delivery_kpis is not refreshed and its freshness crosses the 90-minute SLA. (2026-12-14T10:06:00Z) [E17] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50. | E14 |
| 2026-12-14T09:05:00Z | Terraform apply lands; slots_capacity metric drops to 50. | E7 |
| 2026-12-14T09:38:19Z | First fct_shipments job on prod-batch runs the full 1800s and times out. | E13 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness alert fires at 97.8 minutes. | E1 |
| 2026-12-14T12:30:00Z | Freshness still climbing at 242.78 minutes with slots still at 50. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 09:05Z terraform apply cutting prod-batch slot_capacity 500 -> 50 starved shipment_marts jobs, causing 30-minute timeouts and stale marts.. Slots metric drops at 09:05Z, job durations jump from 100-403s to 1373-1800s, and timeouts begin only after the apply. [E12] [E13] [E7]
- **REFUTED**: A code or SQL defect in shipment_marts or agg_delivery_kpis.sql made the queries slow.. No code or SQL commit in the 48h before onset; the same job definitions ran in 100-403s before 09:05Z. [E11] [E9]
- **REFUTED**: An upstream volume surge in raw.scan_events inflated the job workload.. Scan-event volume is flat at 103-155 rows/hour across 05:00-12:00Z with no surge after 09:00Z. [E17] [E17]
- **REFUTED**: A Google Cloud BigQuery platform degradation slowed the jobs.. No status-page incident overlaps the window and the degradation is confined to the one reservation whose capacity changed at 09:05Z. [E8] [E12]

## Confidence and gaps
The capacity metric drops at the exact apply time, job durations and timeouts change immediately after, demand is flat, and no code, data or provider cause fits.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[1]: 48

Playbooks used: infra_config_change, application_code_defect, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > observed_value": 97.8
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > try_number=3 | state=failed | duration_s=1800
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping
- **E9** (list_warehouse_jobs {'start': '2026-12-14T07:00:00Z', 'limit': 30})
  > duration_s=403 | total_slot_ms=43104891
- **E11** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > finops: right-size prod-batch reservation
- **E12** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
- **E13** (list_warehouse_jobs {'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > duration_s=1800 | total_slot_ms=41742355
  > durations: median=1800s max=1800s
- **E14** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
- **E17** (query_warehouse {'sql': "WITH se AS (SELECT DATE_TRUNC('hour', event_ts) h, COUNT(*) n FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 05:00:00' GROUP BY 1) SELECT 'scan_events_hourly' k, h::VARCHAR t, n::DOUBLE v FROM se UNION ALL SELECT 'delivery_kpis_max_computed_at', MAX(computed_at)::VARCHAR, NULL FROM mart.delivery_kpis UNION ALL SELECT 'delivery_kpis_max_kpi_hour', MAX(kpi_hour)::VARCHAR, NULL FROM mart.delivery_kpis UNION ALL SELECT 'fct_shipments_max_updated_at', MAX(updated_at)::VARCHAR, NULL FROM mart.fct_shipments ORDER BY 1, 2", 'max_rows': 60})
  > delivery_kpis_max_computed_at | 2026-12-14 08:27:13 | None
  > fct_shipments_max_updated_at | 2026-12-14 08:24:27 | None
  > scan_events_hourly | 2026-12-14 09:00:00 | 116.0
  > scan_events_hourly | 2026-12-14 10:00:00 | 144.0

## Usage
LLM calls: 12, input tokens: 163021, output tokens: 16458, tool calls: 19 (triage 8), wall time: 66.3s.
