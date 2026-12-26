# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness exceeded its 90-minute SLA (97.8 min at alert time, 242.78 min by 12:30Z) because the hourly shipment_marts run stopped completing: fct_shipments and stg_scans BigQuery jobs time out after 30 minutes and downstream tasks are upstream_failed. |
| **Why** | The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a terraform apply at 09:05Z, leaving shipment_marts queries with roughly a tenth of their previous capacity; they now run past the 30-minute BigQuery job timeout and the hourly mart refresh never completes. |
| **What to change** | Infrastructure change: Restore the prod-batch BigQuery reservation to 500 slots in terraform/bigquery.tf (reverting the finops right-size commit) and apply it, then re-run the failed shipment_marts runs so mart.fct_shipments and mart.delivery_kpis catch up. **(PROPOSED, NOT APPLIED)** |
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

Restore the prod-batch BigQuery reservation to 500 slots in terraform/bigquery.tf (reverting the finops right-size commit) and apply it, then re-run the failed shipment_marts runs so mart.fct_shipments and mart.delivery_kpis catch up. [E7] [E12] [E11]

Why this fixes it: The 09:05Z terraform apply cut prod-batch from 500 to 50 slots, which is the only change coinciding with the job-duration jump: stg_scans went from ~183-253 s to 1373 s and fct_shipments now exhausts the 30-minute BigQuery job timeout on every try, so the hourly mart refresh never completes. Restoring the slot_capacity in the file that manages it removes the capacity deficit itself (not the timeout symptom) and prevents the next terraform apply from re-applying 50.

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

- `terraform/bigquery.tf`: Restore the slot capacity that was in place before the finops right-size commit; 500 is the value the reservation ran at for the whole 24h baseline and the value at which the 08:15Z run completed in 340 s.

Confirm first:

- [ ] Confirm with the finops owner of the right-size commit that restoring 500 slots is approved for the duration of the incident.
- [ ] Confirm no other terraform change is in flight that would re-apply slot_capacity = 50 after the revert.

### Steps for the engineer

1. Review the one-line revert in terraform/bigquery.tf and confirm with the finops owner of the right-size change that 500 slots is acceptable for now (the cost goal is not met by 50 slots, which cannot run the hourly marts at all).
2. Open a revert PR and let terraform-ci plan/apply it; confirm the plan shows only google_bigquery_reservation.prod_batch slot_capacity 50 -> 500.
3. Verify the reservation metric bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch returns to 500.
4. Re-run the failed shipment_marts runs in order (oldest first) so stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis complete; the 09:15Z and later runs are the ones that failed or are stuck up_for_retry.
5. Confirm mart.fct_shipments and mart.delivery_kpis are refreshed and that the freshness metric for bq/mart.delivery_kpis drops back under the 90-minute SLA; tell the dashboard owner the figures were stale from the 08:15Z run until the re-run completes.
6. Expect the backlog to clear within one to two hourly cycles: the re-run of the missed hours plus the next scheduled 15-minute-past-the-hour run; no partitions were lost, only delayed.

### Impact of the change

shipment_marts BigQuery jobs regain the capacity they had before 09:05Z, so the hourly refresh of mart.fct_shipments and mart.delivery_kpis can complete again and the On-Time Delivery dashboard stops serving figures frozen at the 08:15Z run. Without the change every hourly run keeps timing out at 30 minutes and the unrefreshed backlog grows.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring 500 slots raises BigQuery spend back to the pre-change level, which is what the finops commit was trying to reduce. | high | Accept the cost for the duration of the incident and re-plan the right-size with the finops owner using measured slot demand; do not leave 50 slots in place, since it cannot complete the hourly marts. |
| The re-run of the missed hourly runs overlaps the next scheduled run and competes for the same slots. | medium | Re-run the failed runs oldest-first and let the scheduler's max_active_runs limit serialise them; watch job durations rather than clearing runs in parallel. |
| A later terraform apply from a branch still containing slot_capacity = 50 re-applies the cut. | medium | Merge the revert to the default branch before any other terraform change, and check the plan output of concurrent terraform PRs. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan for terraform/bigquery.tf | exactly one change: google_bigquery_reservation.prod_batch slot_capacity 50 -> 500 |
| bigquery.googleapis.com/reservation/slots_capacity for bq-reservation/prod-batch after apply | 500.00, matching the 24h baseline median of 500.00 |
| shipment_marts task instances for the re-run runs | stg_scans and fct_shipments succeed with durations back near the pre-change 183-403 s range, and agg_delivery_kpis, dq_checks, publish_kpis succeed instead of upstream_failed |
| custom.googleapis.com/table/freshness_minutes for bq/mart.delivery_kpis | falls back below the 90-minute SLA after the re-run publishes |

### Rollback

Revert the revert (set slot_capacity back to 50 in terraform/bigquery.tf) and apply, only if the finops owner decides the cost is unacceptable and an alternative capacity or scheduling change is ready.

Roll back when: If the restored 500 slots do not bring fct_shipments job durations back under the 30-minute timeout, or if BigQuery spend for prod-batch exceeds the agreed budget before the incident is closed.

### Alternatives not chosen

- Raise the BigQuery job timeout or add retries in the DAG instead of restoring slots.: The jobs are not failing on a too-short timeout; they are starved of slots (50 vs 500). A longer timeout or more retries only makes each run slower and does not restore the capacity the queries need.
- Leave 50 slots and move shipment_marts to on-demand pricing.: That is a larger billing and architecture change than the incident needs, and it abandons the reservation the DAG is designed around; the smallest fix is restoring the value that worked.

### Later

- Configuration change: Add an alert on bigquery.googleapis.com/reservation/slots_capacity for prod-batch (e.g. below 400 slots) so a capacity cut that breaks the hourly marts pages before the freshness SLA is breached.
- Code change: Have the finops right-size change validated against observed peak slot usage of the shipment_marts jobs (total_slot_ms of stg_scans/fct_shipments) before it is applied, and re-plan the cost goal with a capacity that still meets the hourly run.
- Configuration change: Add a freshness/SLA check on mart.delivery_kpis that fails the DAG run rather than only alerting, so a missed refresh is visible in the pipeline state.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a terraform apply at 09:05Z, leaving shipment_marts queries with roughly a tenth of their previous capacity; they now run past the 30-minute BigQuery job timeout and the hourly mart refresh never completes. [E7] [E17] [E12]

**Trigger:** terraform apply of commit 12d32a60 (finops: right-size prod-batch reservation) at 2026-12-14T09:05:00Z

**Failure observed directly:** [E12] [E11] [E9]

## Detection
The alert reflects a genuine, still-active capacity cut: the prod-batch reservation was reduced from 500 to 50 slots at 09:05Z, shipment_marts BigQuery jobs now hit the 30-minute timeout, and the tier-1 delivery KPI table and its dashboard are hours stale with no recovery. [E7] [E11] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The reservation is still at 50 slots at 12:30Z, shipment_marts tasks are still timing out, and mart.delivery_kpis freshness has climbed to 242.78 minutes with no successful refresh since the 08:15Z run. [E12] [E4] [E18]

## Impact
Hourly delivery KPIs and fct_shipments have not been refreshed since the 08:15Z run published at 08:29Z; the operations leadership dashboard is serving stale figures and the SLA is breached by more than 150 minutes. If the 50-slot reservation is left in place, every subsequent hourly run will keep timing out and the backlog of unrefreshed partitions will grow. [E18] [E4] [E19]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis) and the tier-1 operations-leadership dashboard looker/ontime-dashboard are serving data roughly four hours stale, well beyond the 90-minute SLA, and the condition is ongoing with no successful refresh since 08:29Z. [E19] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness breach is the same stalled shipment_marts run caused by the slot cut. |
| ALR-12141113-275 | same incident | The fct_shipments task failure is the direct consequence of the 30-minute BigQuery job timeouts under 50 slots. |
| ALR-12141116-520 | same incident | The 7069.8 s run duration is the same run stretched by retries and timeouts after the capacity cut. |
| ALR-12140952-713 | separate | ETA API certificate expiry notice is an unrelated P4 notice with automatic renewal and no dependency on the reservation. |

## Causal chain
1. Commit 12d32a60 changes prod_batch slot_capacity from 500 to 50 and is applied by terraform-ci at 09:05Z. (2026-12-14T09:05:00Z) [E17] [E7]
2. The reservation's slots_capacity metric drops from 500 to 50 at 09:05Z and stays there. (2026-12-14T09:05:00Z) [E12]
3. The 09:15Z shipment_marts run's stg_scans stretches from ~183-253 s to 1373 s, and fct_shipments then exceeds the 30-minute BigQuery job timeout on all three tries. (2026-12-14T09:38:19Z) [E18] [E11]
4. fct_shipments fails permanently at 11:12Z and agg_delivery_kpis, dq_checks and publish_kpis are marked upstream_failed, so mart.delivery_kpis is not refreshed. (2026-12-14T11:12:39Z) [E6] [E18]
5. mart.delivery_kpis freshness climbs past the 90-minute SLA and reaches 242.78 minutes by 12:30Z, firing the freshness alert. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a60 'finops: right-size prod-batch reservation' merged, changing slot_capacity 500 -> 50. | E16 |
| 2026-12-14T08:29:38Z | Last successful shipment_marts run completes (publish_kpis), the last refresh of mart.delivery_kpis. | E18 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod_batch slot_capacity from 500 to 50; slots_capacity metric drops to 50. | E7 |
| 2026-12-14T09:38:19Z | First fct_shipments job after the cut starts and later times out after 30 minutes. | E11 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness SLA alert fires at 97.8 minutes. | E1 |
| 2026-12-14T11:12:39Z | fct_shipments third try fails permanently; downstream tasks upstream_failed. | E6 |
| 2026-12-14T12:30:00Z | Reservation still at 50 slots and mart.delivery_kpis freshness at 242.78 minutes. | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply at 09:05Z cut prod-batch slot_capacity 500 -> 50, starving shipment_marts jobs into the 30-minute timeout and staling mart.delivery_kpis.. The commit and apply match the metric drop at 09:05Z, job durations jump from 183-403 s to 1373-1800 s with timeouts, and freshness climbs monotonically afterwards. [E7] [E12] [E11]
- **REFUTED**: An upstream input volume surge in raw.scan_events made the transforms heavier.. Hourly raw.scan_events counts stay in the ~100-200 range through 12:00Z on 12-14 with no surge at onset. [E15] [E15]
- **REFUTED**: A Google Cloud BigQuery platform degradation slowed queries.. No status-page incidents overlap the window, and the only capacity change is our own reservation apply. [E8] [E12]
- **REFUTED**: A code change to the shipment_marts DAG or SQL introduced the slow tasks.. The only repo change in the window is the terraform slot_capacity edit; no sql/ or DAG changes appear. [E16] [E17]

## Confidence and gaps
The change, the capacity metric drop, the job-duration jump and the freshness climb all line up at 09:05Z, and competing causes (input surge, provider outage, code change) are directly refuted by evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 150

Playbooks used: infra_config_change, data_quality_source, gcp_service, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-14T10:06:00Z"
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > anomalous points (robust z\>5): 21; first at 2026-12-14T10:50:00Z value=142.78
  > last=242.78 at 2026-12-14T12:30:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
  > state=failed | duration_s=1800 | bq_job_id=bqjob_202612141042_00347
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping [2026-12-13T10:06:00Z, 2026-12-14T12:35:00Z]
- **E11** (list_warehouse_jobs {'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > created=2026-12-14T09:38:19Z | job_id=bqjob_202612140938_00345
- **E12** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T06:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
- **E15** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE event_ts >= '2026-12-13T00:00:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 50})
  > 2026-12-14 09:00:00 | 116
  > 2026-12-14 10:00:00 | 144
- **E16** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > finops: right-size prod-batch reservation
  > terraform/bigquery.tf | 2 +-
- **E17** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T08:00:00Z', 'limit': 30})
  > shipment_marts.fct_shipments up_for_retry: 4
  > shipment_marts.agg_delivery_kpis upstream_failed: 1
  > start=2026-12-14T08:28:58Z | end=2026-12-14T08:29:38Z | dag_id=shipment_marts | task_id=publish_kpis
  > duration_s=1373 | bq_job_id=bqjob_202612140915_00344
- **E19** (get_topology {'component': 'looker/ontime-dashboard'})
  > On-Time Delivery dashboard used by operations leadership

## Usage
LLM calls: 14, input tokens: 189562, output tokens: 10197, tool calls: 25 (triage 8), wall time: 49.0s.
