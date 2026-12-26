# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis stopped being refreshed: freshness crossed the 90-minute SLA at 10:06Z (97.8 min) and reached 242.78 min by 12:30Z, because the shipment_marts BigQuery tasks fct_shipments and stg_scans repeatedly ran to the 30-minute job timeout and failed. |
| **Why** | The FinOps right-sizing terraform apply cut the prod-batch BigQuery reservation from 500 to 50 slots at 09:05Z. With roughly a tenth of the slots, the shipment_marts queries (fct_shipments, stg_scans) could no longer finish inside the 30-minute job timeout, so the marts stopped being refreshed. |
| **What to change** | Infrastructure change: Restore the prod-batch BigQuery reservation slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it, so the shipment_marts queries finish inside the 30-minute timeout again; then re-run the DAG once to refresh the marts and treat the missed KPI hours as a gap for the data owner to decide on. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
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

Restore the prod-batch BigQuery reservation slot_capacity from 50 back to 500 in terraform/bigquery.tf and apply it, so the shipment_marts queries finish inside the 30-minute timeout again; then re-run the DAG once to refresh the marts and treat the missed KPI hours as a gap for the data owner to decide on. [E7] [E12] [E10]

Why this fixes it: The only change in the window is the terraform apply that cut prod-batch from 500 to 50 slots at 09:05Z; immediately after, fct_shipments and stg_scans jobs run to the 1800s timeout with roughly the same slot-ms they previously completed in 403s and 253s. Restoring the capacity that worked removes the cause of the timeouts, so the hourly marts refresh again. The FinOps cost goal is not met by a value that cannot finish the job, so the working value is restored and the right-sizing is left to be re-derived from measured slot-ms.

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

- `terraform/bigquery.tf`: Restore the slot capacity that the shipment_marts jobs completed under before the right-sizing apply; this is the value in the file before commit 12d32a60 and the 24h baseline median of the slots_capacity metric.

Confirm first:

- [ ] Confirm with the FinOps owner of the right-sizing commit that reverting prod-batch to 500 slots is approved for the duration of the incident.
- [ ] Confirm no other terraform change is pending against the prod-batch reservation that would conflict with the revert.

### Steps for the engineer

1. Review the one-line terraform change and confirm with the FinOps author of the right-sizing commit that reverting to 500 slots is acceptable for now (the cost goal is not achievable at 50 slots).
2. Apply terraform for the prod-batch reservation (same pipeline that applied the change) and confirm the apply log shows slot_capacity 50 -> 500.
3. Wait for the slots_capacity metric for bq-reservation/prod-batch to read 500 before triggering anything.
4. Trigger exactly one run of the shipment_marts DAG (do not backfill the missed hours): stg_scans and fct_shipments rebuild staging.stg_scans and mart.fct_shipments from source, then agg_delivery_kpis, dq_checks and publish_kpis run in order.
5. Note that agg_delivery_kpis stamps kpi_hour with TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), so that single run writes only the current hour; the missed KPI hours (09:00Z onward, last row is 08:00Z) remain a gap and the data owner decides whether to rebuild them.
6. Confirm mart.delivery_kpis freshness falls back under the 90-minute SLA and the dashboard shows the new hour.

### Impact of the change

prod-batch regains the capacity the shipment_marts queries need, so stg_scans and fct_shipments stop hitting the 30-minute timeout and mart.delivery_kpis refreshes hourly again; the tier-1 on-time dashboard stops serving data more than 4 hours stale. Cost returns to the pre-change level. Without the change every hourly run keeps failing and the KPI gap keeps growing.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring 500 slots raises BigQuery spend back to the pre-right-sizing level, which is what the FinOps change was trying to reduce. | high | Accept the cost for the duration of the incident and track the re-sizing as a follow-up with a measured, validated target capacity. |
| The terraform state or another pending change conflicts with the revert, so the apply fails or drifts. | low | Run terraform plan first and confirm the only planned change is prod_batch slot_capacity 50 -> 500. |
| Someone backfills the missed hourly runs, and because agg_delivery_kpis stamps CURRENT_TIMESTAMP() each run inserts another row for the current hour and none for the missed hours. | medium | Trigger one run only and record the missed hours as a gap for the data owner; do not clear or truncate mart.delivery_kpis. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan / apply output for google_bigquery_reservation.prod_batch | slot_capacity 50 -> 500, no other resource changes |
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch after the apply | reads 500.00, back at the 24h baseline median |
| BigQuery job history for label=fct_shipments and label=stg_scans after the single DAG run | both succeed with duration well under 1800s and no 'Job timed out after 30 minutes' error_result |
| SELECT MAX(kpi_hour), COUNT(*) FROM mart.delivery_kpis | max kpi_hour advances past 08:00Z to the current hour |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back below the 90-minute SLA instead of climbing past 242.78 |

### Rollback

Revert the one-line change in terraform/bigquery.tf back to slot_capacity = 50 and apply, accepting that the marts will time out again.

Roll back when: The apply fails or drifts, or the restored capacity causes quota or cost alarms that the FinOps owner will not accept while the marts are still timing out.

### Alternatives not chosen

- Raise the BigQuery job timeout above 30 minutes instead of restoring slots: It treats the symptom: the jobs would still run at a tenth of the capacity, cost more slot-ms, and delay the hourly marts; the capacity cut is the cause.
- Leave 50 slots and optimise the SQL in fct_shipments/stg_scans: A rewrite is not a small, verified change and cannot be validated before the next hourly run; the working configuration is known and can be restored now.
- Backfill the missed hourly runs after the fix: agg_delivery_kpis stamps kpi_hour with CURRENT_TIMESTAMP(), so repeated runs add rows for the current hour and none for the missed hours; the gap needs a separate decision.

### Later

- Configuration change: Re-do the FinOps right-sizing from measured demand: the pre-change jobs used ~43.1M slot-ms in 403s (fct_shipments) and ~20.5M slot-ms in 253s (stg_scans), so pick a capacity that finishes well inside the 30-minute timeout and validate it on a non-production reservation before applying to prod-batch.
- Code change: Add an alert on bigquery.googleapis.com/reservation/slots_capacity for prod-batch (step change vs baseline) so a capacity cut that breaks the marts is caught at apply time rather than via the freshness SLA.
- Data correction: Decide with the dashboard owner whether the missing KPI hours (09:00Z onward) should be rebuilt; agg_delivery_kpis uses CURRENT_TIMESTAMP() for kpi_hour, so a backfill needs a parameterised variant rather than repeated DAG runs.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.follow_ups[0].description: 43.1; recommendation.follow_ups[0].description: 20.5

## Root cause
The FinOps right-sizing terraform apply cut the prod-batch BigQuery reservation from 500 to 50 slots at 09:05Z. With roughly a tenth of the slots, the shipment_marts queries (fct_shipments, stg_scans) could no longer finish inside the 30-minute job timeout, so the marts stopped being refreshed. [E7] [E12] [E17]

**Trigger:** terraform apply of commit 12d32a60 (finops: right-size prod-batch reservation) at 2026-12-14T09:05:00Z, slot_capacity 500 -> 50

**Failure observed directly:** [E12] [E10] [E10]

## Detection
The SLA breach is not a blip: it began at 10:06Z, the freshness metric has risen monotonically since, the underlying capacity cut is still in place and the hourly KPI rows for 09:00Z onward have not been produced. [E1] [E12] [E5]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the reservation is still at 50 slots, jobs are still timing out, freshness is still climbing (242.78 min at 12:30Z) and mart.delivery_kpis still ends at KPI hour 08:00Z, so the 09:00-12:00 hours are missing for the tier-1 dashboard. [E12] [E4] [E16]

## Impact
Hourly delivery KPIs for 09:00Z onward are missing from mart.delivery_kpis (last row is KPI hour 08:00Z) and the tier-1 on-time dashboard is serving data more than 4 hours stale; the 09:15Z shipment_marts run failed all retries and later runs are still timing out. If the 50-slot reservation is left in place, every hourly run will keep failing and the gap will grow. [E16] [E3] [E6]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis, 90-minute SLA) is stale well beyond SLA and the tier-1 looker/ontime-dashboard consumes it, so external reporting is wrong/stale; the shipment_marts pipeline is broken with repeated task failures and no automatic recovery, but the blast radius is limited to this mart chain. [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed 90 min at 10:01Z; fct_shipments is the upstream task of mart.delivery_kpis and its jobs are the ones timing out. |
| ALR-12141113-275 | same incident | Composer task shipment_marts.fct_shipments failed after 3 tries with the 30-minute BigQuery job timeout, the direct cause of the stale marts. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s is the same run being stretched by the timed-out BigQuery jobs. |
| ALR-12140952-713 | separate | ETA API managed certificate expiry in 20 days with automatic renewal; unrelated to BigQuery reservation capacity and no dependency on the alerting table. |

## Causal chain
1. FinOps commit 12d32a60 changes the prod-batch reservation slot_capacity and is applied by terraform-ci at 09:05Z, cutting capacity 500 -> 50 slots. (2026-12-14T09:05:00Z) [E7] [E17]
2. The reservation slots_capacity metric steps from 500 to 50 at 09:05Z and stays there. (2026-12-14T09:05:00Z) [E12]
3. shipment_marts BigQuery jobs on prod-batch get a fraction of the slots they had (approx. 43.1M slot-ms in 403s before vs 41.7M slot-ms in 1800s after) and run to the 30-minute limit. (2026-12-14T09:38:19Z) [E9] [E10]
4. fct_shipments and stg_scans tasks fail with 'Job timed out after 30 minutes' on all retries, so mart.fct_shipments and mart.delivery_kpis are not refreshed. (2026-12-14T10:08:19Z) [E5] [E6]
5. mart.delivery_kpis freshness crosses the 90-minute SLA and keeps climbing, firing the P1 alert. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a60 'finops: right-size prod-batch reservation' merged to terraform/bigquery.tf | E17 |
| 2026-12-14T09:05:00Z | Terraform apply cuts prod-batch slot_capacity 500 -> 50 | E7 |
| 2026-12-14T09:05:00Z | slots_capacity metric drops to 50 and stays there | E12 |
| 2026-12-14T09:38:19Z | First fct_shipments job on prod-batch runs to the 1800s timeout | E10 |
| 2026-12-14T10:01:00Z | mart.fct_shipments freshness alert fires (95.5 min) | E2 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness alert fires at 97.8 min | E1 |
| 2026-12-14T11:13:39Z | Composer task shipment_marts.fct_shipments reported failed after 3 tries | E2 |
| 2026-12-14T12:30:00Z | Freshness at 242.78 min and reservation still at 50 slots | E4 |

## Hypotheses considered
- **SUPPORTED**: FinOps terraform apply cut prod-batch slot_capacity 500 -> 50, starving shipment_marts BigQuery jobs into the 30-minute timeout and staling the marts.. The capacity metric steps to 50 at the exact apply time, job durations jump from a median of 372s to 1800s with timeout errors, and raw input volume is flat. [E12] [E10] [E7]
- **REFUTED**: An upstream source (raw.scan_events / raw.orders) grew in volume or changed shape, making the queries slow enough to time out.. Hourly scan_events ingest is flat across the onset (101-162 rows/h, no spike at 09:00) and no load or schema errors appear in the logs. [E14] [E14]
- **REFUTED**: A code defect in the shipment_marts SQL made the queries expensive or hang.. No shipment_marts code change in the window; the only relevant change is the reservation setting, and the same queries completed in 100-403s before 09:05Z. [E9] [E7]
- **REFUTED**: A Google Cloud BigQuery platform degradation in the region caused the timeouts.. No status-page incidents overlap the window, and the failures are our own jobs hitting the 30-minute timeout rather than service 5xx errors. [E8] [E10]

## Confidence and gaps
The capacity metric steps from 500 to 50 at the exact terraform apply time, job durations jump to the 1800s timeout immediately after, input volume is flat, no code change or provider incident exists, and the freshness alert follows directly.

Figures not found in the evidence (calculated by the model; check before relying on them): causal_chain[2]: 43.1; causal_chain[2]: 41.7

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "observed_value": 97.8
  > "fired_at": "2026-12-14T10:06:00Z"
- **E2** (list_alerts {})
  > mart.fct_shipments freshness: threshold crossed.
  > Task shipment_marts.fct_shipments failed (run_id scheduled__2026-12-14T09:15:00Z).
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > anomalous points (robust z\>5): 21; first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job timed out after 30 minutes. reason: timeout  (first 2026-12-14T10:08:19Z, last 2026-12-14T12:14:44Z)
  > Task shipment_marts.fct_shipments (try 1/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > state=failed | duration_s=1800
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E9** (list_warehouse_jobs {'start': '2026-12-14T07:00:00Z', 'limit': 25})
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=403 | total_slot_ms=43104891
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=403
- **E10** (list_warehouse_jobs {'start': '2026-12-14T09:00:00Z', 'limit': 14})
  > duration_s=1800 | total_slot_ms=41742355 | error_result=Job execution was cancelled: Job timed out after 30 minutes
  > created=2026-12-14T09:38:19Z | job_id=bqjob_202612140938_00345
  > label=fct_shipments | destination=mart.fct_shipments | reservation=prod-batch | duration_s=1800 | total_slot_ms=41742355
  > durations: median=1800s max=1800s
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E12** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > anomalous points (robust z\>5): 42; first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
- **E14** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 05:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 09:00:00 | 113
  > 2026-12-14 10:00:00 | 135
- **E16** (query_warehouse {'sql': 'SELECT MAX(kpi_hour) AS max_kpi_hour, COUNT(*) AS rows FROM mart.delivery_kpis'})
  > 2026-12-14 08:00:00 | 105
- **E17** (repo_log {'path': 'terraform', 'since': '2026-12-10T00:00:00Z', 'limit': 6})
  > finops: right-size prod-batch reservation

## Usage
LLM calls: 12, input tokens: 149303, output tokens: 9752, tool calls: 23 (triage 8), wall time: 42.9s.
