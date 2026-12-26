# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness exceeded its 90-minute SLA (97.8 min at alert time, 242.8 min by 12:30) because the hourly shipment_marts DAG stopped completing: stg_scans and fct_shipments tasks hit BigQuery's 30-minute job timeout repeatedly and the table has not been written since 08:27:13Z. |
| **Why** | A finops terraform apply reduced the BigQuery reservation prod-batch slot_capacity from 500 to 50 in us-central1. The shipment_marts jobs, which run entirely on that reservation, were starved: the same work (similar total_slot_ms) now takes 5-10x longer and exceeds BigQuery's 30-minute job timeout, so the hourly DAG cannot complete and mart.delivery_kpis goes stale. |
| **What to change** | Infrastructure change: Restore slot_capacity = 500 on the prod-batch BigQuery reservation in terraform/bigquery.tf (reverting the finops right-sizing commit) and apply it, then let the shipment_marts DAG run once to refresh the stale marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Restore slot_capacity = 500 on the prod-batch BigQuery reservation in terraform/bigquery.tf (reverting the finops right-sizing commit) and apply it, then let the shipment_marts DAG run once to refresh the stale marts. [E7] [E13] [E9]

Why this fixes it: The terraform apply at 09:05 cut prod-batch from 500 to 50 slots; the same jobs with unchanged total_slot_ms now take 5-10x longer and hit BigQuery's 30-minute job timeout, so the hourly DAG cannot complete and mart.delivery_kpis goes stale. Restoring the last known-good capacity removes the starvation at its source; the timeouts and the staleness are consequences that clear once capacity is back. The value 500 is the 24h baseline median (n=288) and the value that ran the DAG in ~6 minutes per hour before 09:05.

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

- `terraform/bigquery.tf`: Restore the reservation capacity that was in place before the finops right-sizing apply; this is the value the shipment_marts jobs were sized for and the 24h baseline median.

Confirm first:

- [ ] Confirm the finops owner of the right-sizing change approves reverting prod-batch to 500 slots for the incident.
- [ ] Confirm terraform plan shows only the slot_capacity change on google_bigquery_reservation.prod_batch.

### Steps for the engineer

1. Confirm with the finops owner of the right-sizing change that reverting to 500 slots is acceptable now (the cost goal is not met by a capacity that breaks the hourly DAG), and check no other terraform change is pending on prod-batch.
2. Edit terraform/bigquery.tf to set slot_capacity = 500, open a revert PR referencing the finops commit, and run terraform plan to confirm the only change is google_bigquery_reservation.prod_batch slot_capacity 50 -> 500.
3. Apply the plan (terraform apply) and confirm the reservation shows 500 slots in the console/metrics.
4. Wait for the next scheduled shipment_marts run (or trigger one run of the DAG) and confirm stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed; do not re-run the missed hourly runs individually, because agg_delivery_kpis inserts rows stamped with CURRENT_TIMESTAMP() and repeating it would write several rows for the current hour and none for the missed hours.
5. Treat the missed hours (the runs from 09:15 onward that failed) as a gap in mart.delivery_kpis and mart.fct_shipments; the data owner decides whether to backfill them, and any backfill must be a one-off script that writes the correct kpi_hour per missed hour rather than re-running the DAG.
6. Verify mart.delivery_kpis freshness drops below the 90-minute SLA and the ontime-dashboard shows current data.

### Impact of the change

shipment_marts jobs stop timing out, the hourly DAG completes again, and mart.delivery_kpis / mart.fct_shipments refresh within the 90-minute SLA so the tier-1 ontime-dashboard serves current KPIs. Without the change the staleness keeps growing hourly and the SLA stays breached.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring 500 slots raises BigQuery spend back to the pre-change level, which is what the finops change was trying to reduce. | high | Accept the cost for the incident window and re-do the right-sizing later against measured demand (the DAG needs ~6 minutes of 500 slots per hour), not by cutting capacity 10x. |
| The terraform state or another pending change could conflict with the revert apply. | low | Run terraform plan first and confirm the only diff is slot_capacity 50 -> 500 on prod_batch. |
| Re-running the missed hourly DAG runs would duplicate rows in mart.delivery_kpis because agg_delivery_kpis inserts with CURRENT_TIMESTAMP(). | medium | Run the DAG once after the fix; leave the missed hours as a documented gap for the data owner to backfill with a one-off script. |

### How to validate it

| Check | Expected |
|---|---|
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch after apply | 500.00, matching the 24h baseline median |
| Next shipment_marts run task durations and states | stg_scans ~180-260s and fct_shipments ~300-400s, all tasks success, no 'Job timed out after 30 minutes' |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | drops below 90 minutes after the first successful run |
| Row count in mart.delivery_kpis for the current hour | one row for the current kpi_hour, no duplicate rows for the same hour |

### Rollback

Revert the terraform edit back to slot_capacity = 50 and apply, or set an intermediate value agreed with finops; the DAG will time out again at 50.

Roll back when: If after the apply the reservation still reports 50 slots, or shipment_marts jobs still hit the 30-minute timeout with 500 slots in place (which would point to a different cause).

### Alternatives not chosen

- Raise the BigQuery job timeout or add retries in the DAG: The jobs are starved of slots; a longer timeout or more retries only makes each run slower and does not restore the capacity the work needs.
- Set an intermediate capacity such as 200 slots: There is no measured evidence that 200 slots completes fct_shipments within 30 minutes; 500 is the value known to work and the baseline median.
- Leave capacity at 50 and accept the stale mart: mart.delivery_kpis is tier-1 and its 90-minute SLA is already breached with lasting harm; the staleness grows hourly.

### Later

- Configuration change: Add a guard so a reservation capacity change below the level the shipment_marts jobs need (e.g. a terraform plan check or a capacity alert on bigquery.googleapis.com/reservation/slots_capacity) cannot be applied without review.
- Code change: Make agg_delivery_kpis idempotent per kpi_hour (delete/merge the hour's row before insert) so a re-run or backfill cannot duplicate rows.
- Data correction: Decide and, if approved, backfill the missed hourly kpi_hour rows in mart.delivery_kpis and the corresponding mart.fct_shipments partitions for the hours lost between 09:05 and recovery.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.validation[1].expected: 180; recommendation.validation[1].expected: 300; recommendation.alternatives[1].option: 200; recommendation.alternatives[1].why_not: 200

## Root cause
A finops terraform apply reduced the BigQuery reservation prod-batch slot_capacity from 500 to 50 in us-central1. The shipment_marts jobs, which run entirely on that reservation, were starved: the same work (similar total_slot_ms) now takes 5-10x longer and exceeds BigQuery's 30-minute job timeout, so the hourly DAG cannot complete and mart.delivery_kpis goes stale. [E7] [E14] [E13]

**Trigger:** terraform apply at 2026-12-14T09:05:00Z of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 ("finops: right-size prod-batch reservation")

**Failure observed directly:** [E13] [E9] [E9]

## Detection
A terraform apply cut the prod-batch reservation from 500 to 50 slots, starving the shipment_marts jobs into 30-minute timeouts; the tier-1 mart.delivery_kpis table has been stale for hours, the SLA is breached and the condition is still ongoing with no recovery. [E7] [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The reservation is still at 50 slots at 12:30, mart.delivery_kpis has not been written since 08:27:13Z, and the freshness metric is still climbing (242.78 min at 12:30), so the stale data and failed runs remain unaddressed. [E13] [E19] [E4]

## Impact
mart.delivery_kpis has not been refreshed since 08:27:13Z and mart.fct_shipments is equally stale; the tier-1 ontime-dashboard is serving ~4-hour-old delivery KPIs, the 90-minute SLA is breached, and the shipment_marts runs for 09:15 onward have failed and not been made good. If unaddressed the staleness keeps growing hourly. [E19] [E3] [E6]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis, SLA 90 min) is stale by roughly 4 hours and still worsening, the tier-1 looker/ontime-dashboard downstream is serving stale delivery KPIs, and the condition is ongoing with no automatic recovery. [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed the same threshold 5 minutes earlier; fct_shipments is the task that timed out on the starved reservation, so it is the same stall. |
| ALR-12141113-275 | same incident | The failed shipment_marts.fct_shipments task instance (run scheduled__2026-12-14T09:15:00Z) is the direct consequence of the 30-minute job timeouts after the slot cut. |
| ALR-12141116-520 | same incident | The shipment_marts run duration of 7069.8 s is the same DAG being starved by the reduced reservation. |
| ALR-12140952-713 | separate | eta-api TLS certificate expiry notice is an unrelated, auto-renewing certificate with no dependency on the reservation or shipment_marts. |

## Causal chain
1. Terraform apply of the finops right-sizing commit reduces prod-batch slot_capacity from 500 to 50 at 09:05. (2026-12-14T09:05:00Z) [E7] [E14]
2. The reservation capacity metric drops from 500 to 50 at exactly 09:05 and stays there. (2026-12-14T09:05:00Z) [E13]
3. shipment_marts jobs on prod-batch slow down 5-10x for the same slot_ms: stg_scans goes from 183 s to 1373 s and fct_shipments from 340 s to the 30-minute timeout. (2026-12-14T09:15:14Z) [E9] [E9]
4. fct_shipments and stg_scans tasks fail with BigQuery's 30-minute timeout on all retries, so the DAG never completes. (2026-12-14T10:08:19Z) [E5] [E6]
5. mart.delivery_kpis is not refreshed after 08:27:13Z, freshness climbs past the 90-minute SLA and the alert fires. (2026-12-14T10:06:00Z) [E19] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50 in terraform/bigquery.tf. | E14 |
| 2026-12-14T08:27:13Z | Last successful write to mart.delivery_kpis (08:00 hour run). | E19 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch slot_capacity 500 -> 50; capacity metric drops to 50 at the same minute. | E7 |
| 2026-12-14T09:15:14Z | First post-change stg_scans job runs 1373 s instead of 183 s. | E9 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness alert fires at 97.8 minutes. | E1 |
| 2026-12-14T10:08:19Z | fct_shipments try 1/3 fails with the 30-minute BigQuery job timeout. | E5 |
| 2026-12-14T11:12:39Z | fct_shipments try 3/3 fails; the shipment_marts run is left failed. | E6 |
| 2026-12-14T12:30:00Z | Reservation still at 50 slots and mart.delivery_kpis freshness at 242.78 minutes. | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply at 09:05 cut prod-batch slot_capacity 500 -> 50, starving shipment_marts jobs into the 30-minute timeout and stalling mart.delivery_kpis.. Capacity metric drops to 50 at exactly 09:05, job durations inflate 5-10x with similar total_slot_ms, and the timeouts start right after. [E13] [E9]
- **REFUTED**: A code or SQL change in shipment_marts or agg_delivery_kpis made the queries slow or broken.. No SQL/DAG change appears in the change list for the period; the only relevant change is the reservation apply, and the jobs fail on timeout rather than a query error. [E7] [E9]
- **REFUTED**: An upstream source volume or data-quality shift inflated job input so jobs exceeded 30 minutes.. raw.scan_events volume is flat across the window (103-155 rows/hour), so demand did not rise; only supply changed. [E20] [E20]
- **REFUTED**: BigQuery platform degradation or an IAM/permission problem blocked the jobs.. No provider status incidents overlap the window and the failures are slot-starvation timeouts, not permission or backend errors. [E8] [E9]

## Confidence and gaps
The capacity metric moves at the exact minute of the terraform apply, the duration inflation matches the 10x capacity cut quantitatively with unchanged slot_ms, demand is flat, and no code, source or provider cause is present.

Playbooks used: infra_config_change, application_code_defect, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-14T10:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > state=failed | duration_s=1800
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > error=google.api_core.exceptions: Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E9** (list_warehouse_jobs {'start': '2026-12-14T08:00:00Z', 'limit': 30})
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=340
  > label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=1373
  > duration_s=1800 | total_slot_ms=41742355 | error_result=Job execution was cancelled: Job timed out after 30 minutes
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E13** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
- **E14** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50
- **E19** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', computed_at) AS hr, COUNT(*) AS rows_written, MAX(computed_at) AS last_write FROM mart.delivery_kpis WHERE computed_at >= TIMESTAMP '2026-12-14 05:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 08:00:00 | 1 | 2026-12-14 08:27:13
- **E20** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', event_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 05:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 09:00:00 | 116
  > 2026-12-14 10:00:00 | 144

## Usage
LLM calls: 12, input tokens: 155669, output tokens: 9624, tool calls: 26 (triage 8), wall time: 41.8s.
