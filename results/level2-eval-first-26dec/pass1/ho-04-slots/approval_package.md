# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness climbed monotonically past its 90-minute SLA (97.8 min at alert time, 242.8 min at 12:30) because the hourly shipment_marts run stopped producing output: fct_shipments and stg_scans BigQuery jobs hit the 30-minute job timeout and the fct_shipments task failed after 3 tries. |
| **Why** | The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a terraform apply at 09:05 UTC; the hourly shipment_marts jobs need the same slot-ms as before (approx. 42M slot-ms for fct_shipments) but with one tenth of the capacity they can no longer finish inside the 30-minute job timeout, so they fail and the marts go stale. |
| **What to change** | Infrastructure change: Restore google_bigquery_reservation.prod_batch slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it, then re-run the failed shipment_marts hours so mart.fct_shipments and mart.delivery_kpis catch up. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Restore google_bigquery_reservation.prod_batch slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it, then re-run the failed shipment_marts hours so mart.fct_shipments and mart.delivery_kpis catch up. [E7] [E13] [E10]

Why this fixes it: The 50-slot reservation is the root cause: the hourly jobs still need roughly the same slot-ms (fct_shipments ~42M slot-ms, 403 s at 500 slots) but at one tenth of the capacity they cannot finish inside the 30-minute job timeout, so every hourly run fails and the marts go stale. Restoring the last capacity known to work removes the cause; the missing KPI hours are then repaired by re-running the DAG, not by touching the SQL.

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

- `terraform/bigquery.tf`: Restore the reservation capacity that the hourly shipment_marts jobs were sized for; 500 is the value in place before the right-size apply and the baseline median of the slots_capacity metric.

Confirm first:

- [ ] Confirm no other terraform change to google_bigquery_reservation.prod_batch is in flight that would conflict with the revert.
- [ ] Confirm the finops owner accepts the temporary cost increase of 500 slots.

### Steps for the engineer

1. Review the revert of slot_capacity 50 -> 500 in terraform/bigquery.tf (this undoes the finops right-size apply of 2026-12-14T09:05:00Z; the cost goal is deferred, see follow_ups).
2. Apply the terraform change through the normal platform-infra-ci pipeline and confirm the apply log shows slot_capacity 50 -> 500.
3. Confirm the reservation metric bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch reads 500 before re-running anything.
4. Re-run the failed shipment_marts runs for the hours after 08:00 (the 09:15, 10:15, 11:15 and 12:15 scheduled runs) in order, oldest first, so stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis complete for each hour.
5. Verify mart.delivery_kpis now has kpi_hour rows through the current hour and that freshness_minutes for bq/mart.delivery_kpis drops back under the 90-minute SLA; confirm mart.fct_shipments was refreshed.
6. Tell the dashboard owners that the 09:00-12:00 KPI hours were backfilled and the on-time dashboard can be re-read.

### Impact of the change

Restoring 500 slots lets the hourly shipment_marts jobs finish inside the 30-minute timeout again, so mart.fct_shipments and mart.delivery_kpis resume refreshing and the on-time dashboard stops showing stale figures. Without it the hourly batch keeps timing out and the 09:00-12:00 KPI gap grows.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring 500 slots raises BigQuery batch cost back to the pre-change level, which is what the finops change was trying to reduce. | high | Accept the cost temporarily to restore the tier-1 KPI table, and track the right-size follow-up with a demand-based capacity. |
| Re-running the missed hours concurrently with the next scheduled run could double-insert KPI rows for the same kpi_hour. | medium | Re-run the missed hours oldest first and check mart.delivery_kpis for duplicate kpi_hour values before releasing the next scheduled run. |
| The terraform apply is reverted by another pending change or the pipeline does not pick up the revert. | low | Confirm the apply log and the slots_capacity metric read 500 before re-running the DAG. |

### How to validate it

| Check | Expected |
|---|---|
| terraform apply log for google_bigquery_reservation.prod_batch | slot_capacity 50 -> 500 applied |
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch | 500 (baseline median) instead of 50 |
| shipment_marts run for the next hour: fct_shipments job duration and error_result | completes in roughly 400 s with no 'Job timed out after 30 minutes' error |
| SELECT max(kpi_hour), max(computed_at) FROM mart.delivery_kpis | kpi_hour rows present for the 09:00-12:00 hours and computed_at recent |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | back under the 90-minute SLA |

### Rollback

Revert terraform/bigquery.tf slot_capacity back to 50 and apply, accepting that the hourly marts will time out again.

Roll back when: The apply does not restore capacity to 500, or the re-run jobs still hit the 30-minute timeout at 500 slots (which would mean the cause is not capacity).

### Alternatives not chosen

- Raise the BigQuery job timeout or add retries in the DAG: The jobs need ~42M slot-ms; at 50 slots they cannot finish in any reasonable timeout, and retries only repeat the same failure. It treats the symptom, not the capacity cut.
- Leave 50 slots and shrink the SQL to fit: That is a redesign of the hourly pipeline, not the smallest change that removes the cause; the last known-good capacity is 500.
- Wait for the next scheduled run: The reservation is still at 50 slots and every hourly run keeps timing out, so the gap only grows.

### Later

- Configuration change: Re-do the finops right-size with a capacity that meets the measured demand (fct_shipments needs ~42M slot-ms and stg_scans ~24M slot-ms per hourly run) instead of 50 slots, and validate against a full hourly run before applying.
- Code change: Add a check that alerts when a shipment_marts run fails or when mart.delivery_kpis freshness exceeds the SLA, so a capacity regression is caught before the dashboard goes stale.
- Configuration change: Require a capacity/utilisation review (runbook RB-101 step 4) on terraform changes to google_bigquery_reservation before apply.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a terraform apply at 09:05 UTC; the hourly shipment_marts jobs need the same slot-ms as before (approx. 42M slot-ms for fct_shipments) but with one tenth of the capacity they can no longer finish inside the 30-minute job timeout, so they fail and the marts go stale. [E7] [E15] [E12]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 ("finops: right-size prod-batch reservation") at 2026-12-14T09:05:00Z

**Failure observed directly:** [E12] [E13] [E10]

## Detection
The freshness breach is not a blip: the capacity cut is still in force, the hourly mart jobs keep failing after three tries, and the tier-1 KPI table is roughly four hours stale with missing hours, so someone must act. [E1] [E4] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the reservation is still at 50 slots, the shipment_marts tasks are still timing out, and mart.delivery_kpis has not been recomputed since 08:27:13, so the 09:00-12:00 KPI hours are missing for consumers. [E12] [E18] [E6]

## Impact
mart.delivery_kpis holds no KPI rows after kpi_hour 08:00 (last computed 08:27:13), so the 09:00-12:00 hourly delivery KPIs are missing and the tier-1 on-time dashboard shows stale figures; mart.fct_shipments is likewise not refreshed. If the 50-slot reservation is left in place the hourly batch will keep timing out and the gap will grow. [E18] [E3] [E4]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

Severity rationale: A tier-1 mart (mart.delivery_kpis, SLA 90 min) is stale by roughly four hours with the 09:00-12:00 hours missing, its tier-1 downstream looker/ontime-dashboard is served stale data, and the tier-1 shipment_marts pipeline is broken with repeated task failures; impact is internal/BI rather than direct customer-facing, so SEV2. [E3] [E3] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness breach 5 min earlier is the same stalled shipment_marts run under the reduced reservation. |
| ALR-12141113-275 | same incident | The Composer task failure for shipment_marts.fct_shipments is the direct cause of the stale marts. |
| ALR-12141116-520 | same incident | Run duration 7069.8 s reflects the same jobs timing out and retrying under 50 slots. |
| ALR-12140952-713 | separate | ETA API certificate expiry notice (20 days out, auto-renewal) is unrelated to batch slot capacity and the mart freshness. |

## Causal chain
1. Commit 12d32a60 changes google_bigquery_reservation.prod_batch slot_capacity from 500 to 50 in terraform/bigquery.tf. (2026-12-14T08:05:00Z) [E15] [E14]
2. Terraform apply by platform-infra-ci puts the 50-slot capacity into effect; the reservation capacity metric drops from 500 to 50 at 09:05 and stays there. (2026-12-14T09:05:00Z) [E7] [E12]
3. The 09:15 shipment_marts run starts; stg_scans stretches to 1373 s (vs 183-253 s earlier) and fct_shipments, needing approx. 42M slot-ms as before, cannot finish in 30 minutes. (2026-12-14T09:15:14Z) [E13] [E10]
4. fct_shipments times out on all three tries and the task fails; stg_scans for the 10:15 run also times out. (2026-12-14T11:12:39Z) [E5] [E6]
5. With no successful hourly run, mart.delivery_kpis freshness rises past the 90-minute SLA and the alert fires; the table's newest kpi_hour remains 08:00. (2026-12-14T10:06:00Z) [E1] [E4] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a60 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50 in terraform/bigquery.tf. | E14 |
| 2026-12-14T09:05:00Z | Terraform apply sets prod-batch slot_capacity to 50; capacity metric drops 500 -> 50. | E7 |
| 2026-12-14T09:15:14Z | shipment_marts run scheduled__2026-12-14T09:15:00Z starts; stg_scans takes 1373 s. | E13 |
| 2026-12-14T10:08:19Z | First fct_shipments try fails with 30-minute job timeout. | E5 |
| 2026-12-14T10:45:11Z | stg_scans of the 10:15 run also times out after 30 minutes. | E5 |
| 2026-12-14T11:12:39Z | Third fct_shipments try fails; the task instance ends in state failed. | E6 |
| 2026-12-14T12:30:00Z | mart.delivery_kpis freshness reaches 242.78 min and reservation capacity is still 50 slots. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 09:05 terraform apply right-sizing bq-reservation/prod-batch from 500 to 50 slots starved the shipment_marts BigQuery jobs, causing 30-minute timeouts and the freshness SLA breach.. Capacity metric drops to 50 exactly at 09:05 and stays there; jobs need the same slot-ms as before (approx. 42M for fct_shipments) but now time out at 1800 s; demand is flat. [E12] [E13] [E10]
- **REFUTED**: An upstream volume spike or bad data in raw.scan_events made the mart jobs scan far more data and time out.. Hourly scan_events volume is flat (approx. 100-155 events/hour) across the whole day, including after 09:00, and the jobs' slot-ms consumption did not grow. [E19] [E19]
- **REFUTED**: A code or SQL change in shipment_marts or agg_delivery_kpis slowed the queries.. The only change in the window affecting the batch is the terraform reservation edit; no SQL/DAG change appears in the change list, and the same jobs succeeded at 500 slots. [E14] [E10]
- **REFUTED**: BigQuery platform degradation in us-central1 caused the job timeouts.. No status-page incidents overlap the window, and the timeouts begin immediately after our own capacity change. [E8] [E12]

## Confidence and gaps
The capacity metric moves at the exact apply time, the job slot-ms work is unchanged while duration hits the 30-minute timeout, demand is flat, and no provider or code change competes as an explanation.

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.8
  > "fired_at": "2026-12-14T10:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > description: Hourly delivery KPIs (SLA: fresh within 90 min)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
  > Task shipment_marts.stg_scans (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > error=google.api_core.exceptions: Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > try_number=3 | state=failed | duration_s=1800
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E10** (list_warehouse_jobs {'start': '2026-12-14T07:00:00Z', 'limit': 25})
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=403 | total_slot_ms=43104891
  > duration_s=403 | total_slot_ms=43104891
  > label=agg_delivery_kpis | destination=mart.delivery_kpis | reservation=prod-batch | duration_s=100
- **E12** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
  > first at 2026-12-14T09:05:00Z value=50.00
- **E13** (list_warehouse_jobs {'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > duration_s=1800 | total_slot_ms=41742355 | error_result=Job execution was cancelled: Job timed out after 30 minutes.
  > created=2026-12-14T09:15:14Z | job_id=bqjob_202612140915_00344
- **E14** (repo_log {'path': 'terraform', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > finops: right-size prod-batch reservation
- **E15** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50
- **E18** (query_warehouse {'sql': 'SELECT max(kpi_hour) AS max_kpi_hour, max(computed_at) AS last_computed_at, count(*) AS rows FROM mart.delivery_kpis'})
  > max_kpi_hour | last_computed_at | rows
  > 2026-12-14 08:00:00 | 2026-12-14 08:27:13 | 105
- **E19** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, count(*) AS events FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 09:00:00 | 116
  > 2026-12-14 10:00:00 | 144

## Usage
LLM calls: 12, input tokens: 148927, output tokens: 10243, tool calls: 25 (triage 8), wall time: 46.0s.
