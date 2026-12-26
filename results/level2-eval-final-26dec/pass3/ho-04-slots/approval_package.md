# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis breached its 90-minute freshness SLA (97.8 min at firing, 242.78 min by 12:30Z) because the hourly shipment_marts Composer run stopped completing: fct_shipments and stg_scans BigQuery jobs hit the 30-minute timeout on every try and the run failed. |
| **Why** | A finops terraform apply cut the prod-batch BigQuery reservation from 500 to 50 slots, leaving the shipment_marts queries with a tenth of their capacity; they now run far longer and exceed the 30-minute job timeout, so the hourly marts are never written. |
| **What to change** | Infrastructure change: Restore the prod-batch BigQuery reservation to 500 slots in terraform/bigquery.tf (undoing the finops right-sizing commit), apply it, then re-run the shipment_marts DAG once so mart.fct_shipments and mart.delivery_kpis are rebuilt. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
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

Restore the prod-batch BigQuery reservation to 500 slots in terraform/bigquery.tf (undoing the finops right-sizing commit), apply it, then re-run the shipment_marts DAG once so mart.fct_shipments and mart.delivery_kpis are rebuilt. [E7] [E11] [E12]

Why this fixes it: The only change in the window is the terraform apply that cut google_bigquery_reservation.prod_batch slot_capacity from 500 to 50 at 09:05Z; with a tenth of the slots the same queries run ~7x longer (stg_scans 183s -> 1373s) and fct_shipments hits the 30-minute job timeout on every try, so the hourly marts are never written. Restoring the capacity that worked removes the cause of the timeouts; the stale KPI table is then repaired by one re-run of the DAG, which rebuilds staging.stg_scans and mart.fct_shipments with CREATE OR REPLACE and inserts one delivery_kpis row.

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

- `terraform/bigquery.tf`: Restore the slot capacity that was in place before the finops right-sizing commit, so the next terraform apply does not re-apply the 50-slot setting and the shipment_marts queries finish inside the 30-minute job timeout.

Confirm first:

- [ ] Confirm with the finops owner of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 that reverting the right-sizing is acceptable now (cost).
- [ ] Confirm no other terraform change is pending on the prod-batch reservation, so the plan shows only the slot_capacity change.

### Steps for the engineer

1. Review the one-line change in terraform/bigquery.tf (slot_capacity 50 -> 500) and confirm with the finops owner of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 that the right-sizing is being reverted for now; note the cost implication of 500 slots.
2. Run terraform plan for the prod-batch reservation and confirm it shows exactly one change: slot_capacity 50 -> 500, with no other resource touched.
3. Apply the plan (or revert the commit and let the normal terraform pipeline apply it) and confirm the apply log shows slot_capacity 50 -> 500.
4. Wait for the next scheduled shipment_marts run (hourly at :15) or trigger one run of the DAG manually; do not trigger several, because agg_delivery_kpis.sql inserts a row stamped with CURRENT_TIMESTAMP() and repeating it would add duplicate rows for the current hour.
5. Confirm the run completes: stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed and mart.delivery_kpis has a new computed_at.
6. Treat the hours between the 09:15Z run and the first successful run as a gap in mart.delivery_kpis: the DAG has catchup=False and agg_delivery_kpis stamps the current hour, so missed hours cannot be backfilled by re-running; the data-eng owner decides whether to rebuild those hours from mart.fct_shipments.

### Impact of the change

prod-batch returns to 500 slots so the hourly shipment_marts queries complete within the 30-minute timeout; mart.fct_shipments and mart.delivery_kpis refresh again and the On-Time Delivery dashboard stops serving ~4-hour-old KPIs. Cost of not acting: every subsequent hourly run keeps timing out and the KPI history gap grows.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cost increase: prod-batch returns to 500 slots, undoing the finops saving that motivated the change. | high | Accept for the duration of the incident; agree a measured right-size value with finops as a follow-up rather than leaving the tier-1 KPI table stale. |
| The manual DAG run inserts a delivery_kpis row for the current hour while the missed hours stay empty, leaving a visible gap in the KPI history. | high | Run the DAG exactly once, record the missed hours (from the 09:15Z run onward) and hand the backfill decision to the data-eng owner. |
| Terraform state drift: if the revert is applied by hand in the console instead of through terraform, the next apply re-imposes 50 slots. | medium | Apply through terraform from the edited file so the repository and state agree. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan output for google_bigquery_reservation.prod_batch | exactly one change: slot_capacity 50 -> 500 |
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch after apply | 500.00, matching the 24h baseline median of 500.00 |
| shipment_marts DAG run after the apply (task states and BigQuery job durations) | stg_scans and fct_shipments succeed with durations well under 1800s, no 'Job timed out after 30 minutes' error |
| SELECT max(computed_at), count(*) FROM mart.delivery_kpis | computed_at within the last hour and row count increased by exactly one |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back under the 90-minute SLA |

### Rollback

Revert the one-line edit in terraform/bigquery.tf back to slot_capacity = 50 and apply, or re-apply commit 12d32a60e05894b0e1f973e6efb38982ce4bf041.

Roll back when: If the restored 500 slots cause a quota or cost alert on prod-batch, or if shipment_marts still times out at 500 slots (which would mean the cause is not capacity).

### Alternatives not chosen

- Raise the BigQuery job timeout above 30 minutes instead of restoring slots: It treats the symptom: the queries would still run ~7x slower on 50 slots and the hourly schedule would keep falling behind, and the timeout is not the thing that changed.
- Leave 50 slots and re-run the DAG manually each hour: The jobs still exceed the 30-minute timeout at 50 slots, so the runs would keep failing.
- Wait for the finops change to be reverted by its owner: The tier-1 KPI table has been stale for hours and every hourly run keeps failing; the revert is a one-line change the on-call can make now, with finops notified.

### Later

- Configuration change: Re-do the finops right-sizing with a measured floor: size prod-batch from observed slot_ms of the shipment_marts queries (stg_scans ~28M slot_ms, fct_shipments ~34M slot_ms) so the queries still finish well inside the 30-minute job timeout, and stage the change outside the hourly run window.
- Code change: Add a check that alerts when a BigQuery reservation's slot_capacity changes by more than a set factor, or when shipment_marts job durations approach the 30-minute timeout, so a capacity cut is caught before the freshness SLA fires.
- Code change: Make agg_delivery_kpis.sql idempotent per kpi_hour (delete-then-insert or MERGE on kpi_hour) so a repeated run cannot add duplicate rows for the current hour.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
A finops terraform apply cut the prod-batch BigQuery reservation from 500 to 50 slots, leaving the shipment_marts queries with a tenth of their capacity; they now run far longer and exceed the 30-minute job timeout, so the hourly marts are never written. [E7] [E19] [E11]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 ("finops: right-size prod-batch reservation") at 2026-12-14T09:05:00Z

**Failure observed directly:** [E11] [E12] [E12]

## Detection
The freshness breach is not a blip: the underlying reservation was cut 10x at 09:05Z, BigQuery jobs now time out at 30 minutes, the 09:15Z shipment_marts run failed, and the tier-1 KPI table has been stale for roughly four hours with no recovery or rollback in evidence. [E7] [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Slot capacity is still 50 at 12:30Z, the shipment_marts run failed on all three tries, and mart.delivery_kpis has not been recomputed since 08:27:13Z, so the tier-1 table and its dashboard are still serving stale data. [E11] [E18] [E6]

## Impact
mart.delivery_kpis and mart.fct_shipments have not been refreshed since 08:27Z, so the tier-1 on-time delivery dashboard is serving ~4-hour-old KPIs; the 09:15Z shipment_marts run failed and later runs are timing out too. If unaddressed, every subsequent hourly run will keep failing and the KPI history will have a growing gap. [E18] [E4] [E6]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: A tier-1 customer-facing KPI table (mart.delivery_kpis, SLA 90 min) has been stale for roughly four hours and its tier-1 downstream looker/ontime-dashboard is serving wrong/old delivery KPIs; the producing DAG run failed and the condition is ongoing with no rollback in evidence. [E3] [E3] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness breach 5 min earlier is the same stalled shipment_marts run; fct_shipments is the task that timed out. |
| ALR-12141113-275 | same incident | Composer task failure for shipment_marts.fct_shipments in run scheduled__2026-12-14T09:15:00Z is the direct cause of the stale marts. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s is the same run being stretched by the 30-minute job timeouts and retries. |
| ALR-12140952-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing) is unrelated to BigQuery slot capacity and predates the onset by 14 min with no dependency. |

## Causal chain
1. Terraform apply of the finops right-sizing commit reduces prod-batch slot_capacity from 500 to 50 at 09:05Z. (2026-12-14T09:05:00Z) [E7] [E11]
2. With 10x fewer slots the same shipment_marts queries take far longer: stg_scans goes from 183s to 1373s. (2026-12-14T09:15:14Z) [E12] [E12]
3. fct_shipments and stg_scans jobs exceed the 30-minute job timeout and are cancelled on all three tries. (2026-12-14T10:08:19Z) [E5] [E12]
4. The shipment_marts run scheduled__2026-12-14T09:15:00Z fails after 1800s on its third try, so no new mart rows are written. (2026-12-14T11:12:39Z) [E6] [E2]
5. mart.delivery_kpis stays at its 08:27Z contents and its freshness climbs past the 90-minute SLA, firing the alert. (2026-12-14T10:06:00Z) [E18] [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' merged, changing slot_capacity 500 -> 50 in terraform/bigquery.tf. | E16 |
| 2026-12-14T08:27:13Z | Last successful computation of mart.delivery_kpis (the 08:15 run's jobs completed normally). | E18 |
| 2026-12-14T09:05:00Z | Terraform apply sets prod-batch slot_capacity to 50; the reservation metric steps from 500 to 50. | E7 |
| 2026-12-14T09:15:14Z | First post-change stg_scans job starts and runs 1373s instead of 183s. | E12 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness alert fires at 97.8 minutes. | E1 |
| 2026-12-14T10:08:19Z | First fct_shipments try fails with the 30-minute job timeout. | E5 |
| 2026-12-14T11:12:39Z | Third fct_shipments try fails; the shipment_marts run is marked failed. | E6 |
| 2026-12-14T12:30:00Z | Slot capacity still 50 and delivery_kpis freshness at 242.78 minutes; no recovery. | E11 |

## Hypotheses considered
- **SUPPORTED**: The terraform right-sizing of bq-reservation/prod-batch (500 -> 50 slots) starved shipment_marts BigQuery jobs, which then hit the 30-minute timeout and left the marts stale.. The reservation metric steps to 50 exactly at the 09:05 apply, the same stg_scans job jumps from 183s to 1373s, and fct_shipments/stg_scans time out at 1800s on every try while demand is flat. [E11] [E12] [E5]
- **REFUTED**: An upstream volume spike in raw.scan_events overloaded the pipeline and made the jobs slow.. Hourly scan_events volume through 09:00-12:00 (113, 113, 135, 162, 83) is in line with the preceding 36 hours, so demand did not rise; only slot supply changed. [E14] [E14]
- **REFUTED**: A code or SQL change in shipment_marts or agg_delivery_kpis made the queries slow or wrong.. The only terraform commit in the window is the reservation right-sizing; no SQL/model change to shipment_marts or agg_delivery_kpis appears in the change log or repo history, and the jobs fail on timeout rather than on a query error. [E16] [E6]
- **REFUTED**: A BigQuery managed-service degradation or provider quota event caused the timeouts.. No status-page incident overlaps the window, and the failures begin immediately after our own reservation apply while the reservation metric shows the reduced capacity. [E8] [E11]

## Confidence and gaps
Direct measurement of the changed resource (slots_capacity 500 -> 50 at 09:05Z), the exact terraform apply and commit diff, the resulting job-duration blow-up and 30-minute timeouts, flat input demand, and no provider incident or code change all point to the same cause.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[1]: 36

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-14T10:06:00Z"
  > "observed_value": 97.8
- **E2** (list_alerts {})
  > Task shipment_marts.fct_shipments failed (run_id scheduled__2026-12-14T09:15:00Z).
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > Hourly delivery KPIs (SLA: fresh within 90 min)
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
  > 2026-12-14T10:08:19Z ERROR   composer/shipment_marts: Task shipment_marts.fct_shipments (try 1/3) failed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > state=failed | duration_s=1800 | bq_job_id=bqjob_202612141042_00347
  > error=google.api_core.exceptions: Job execution was cancelled: Job timed out after 30 minutes.
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > run_id=scheduled__2026-12-14T09:15:00Z | try_number=3 | state=failed | duration_s=1800
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E11** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T04:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
  > in window: min=50.00 max=500.00 mean=316.50
- **E12** (list_warehouse_jobs {'start': '2026-12-14T08:00:00Z', 'limit': 20})
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=1800
  > created=2026-12-14T09:15:14Z | job_id=bqjob_202612140915_00344
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=1373
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=183
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E14** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T00:00:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 50})
  > 2026-12-14 09:00:00 | 113
  > 2026-12-14 11:00:00 | 162
- **E16** (repo_log {'path': 'terraform', 'since': '2026-12-12T00:00:00Z', 'limit': 10})
  > finops: right-size prod-batch reservation
- **E18** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, max(computed_at) AS last_refresh, count(*) AS rows FROM mart.delivery_kpis", 'max_rows': 5})
  > delivery_kpis | 2026-12-14 08:27:13 | 105
- **E19** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500

## Usage
LLM calls: 11, input tokens: 143168, output tokens: 10709, tool calls: 25 (triage 8), wall time: 45.8s.
