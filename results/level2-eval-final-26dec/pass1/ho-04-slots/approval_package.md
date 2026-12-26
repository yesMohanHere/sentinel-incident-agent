# Approval package: mart.delivery_kpis freshness SLA

*Alert ALR-12141005-511 fired 2026-12-14T10:06:00Z; investigated at 2026-12-14T12:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | mart.delivery_kpis freshness rose past its 90-minute SLA (97.8 min at firing, 242.8 min at 12:30Z) because the hourly shipment_marts run stopped completing: stg_scans and fct_shipments BigQuery jobs now hit the 30-minute task timeout and retry, leaving the mart with no data after kpi_hour 08:00Z. |
| **Why** | The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a Terraform apply at 09:05Z; with a tenth of the slots the shipment_marts queries run far slower and exceed the 30-minute task timeout, so the hourly mart build never completes. |
| **What to change** | Infrastructure change: Restore slot_capacity for the prod-batch BigQuery reservation from 50 back to 500 in terraform/bigquery.tf and apply it, then re-run the shipment_marts DAG once to rebuild the stale mart tables. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `bq-reservation/prod-batch` |
| **Alerts in this incident** | 4 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Restore slot_capacity for the prod-batch BigQuery reservation from 50 back to 500 in terraform/bigquery.tf and apply it, then re-run the shipment_marts DAG once to rebuild the stale mart tables. [E7] [E13] [E9]

Why this fixes it: The 09:05Z Terraform apply cut prod-batch from 500 to 50 slots; with a tenth of the capacity the shipment_marts queries (stg_scans 183s -> 1373s, fct_shipments hitting the 1800s task timeout) can no longer finish, so the DAG never reaches agg_delivery_kpis and mart.delivery_kpis stops at kpi_hour 08:00Z. Restoring the last value known to work removes the cause; the mart then rebuilds on the next successful run. The finops goal is not met by 50 slots because the workload cannot complete at that size, so 500 (the 24h baseline median) is the value to restore.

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

- `terraform/bigquery.tf`: Restore the reservation capacity that was in place before the finops right-size commit, so the next Terraform apply does not re-apply 50 slots.

Confirm first:

- [ ] Confirm with the finops owner that the 09:05Z right-size commit is being reverted rather than adjusted to another value.
- [ ] Confirm no other Terraform change is pending against the prod-batch reservation that the apply would also pick up.

### Steps for the engineer

1. Review the one-line revert in terraform/bigquery.tf (slot_capacity 50 -> 500) and confirm with the finops owner of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 that the right-size is being reverted because the batch workload cannot complete at 50 slots.
2. Run terraform plan for the prod-batch reservation and confirm it shows exactly one change: slot_capacity 50 -> 500, with no other resource touched.
3. Apply the plan and confirm the change event for google_bigquery_reservation.prod_batch appears in the change log.
4. Wait for the slots_capacity metric on bq-reservation/prod-batch to read 500 (5-minute resolution) before triggering any run.
5. Trigger exactly one manual run of the shipment_marts DAG (schedule 15 * * * *). Do not backfill the missed hourly runs: agg_delivery_kpis.sql inserts a row stamped with TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), so each extra run would add another row for the current hour and none for the missed hours.
6. Confirm the run completes through publish_kpis and that mart.delivery_kpis has a new row for the current hour; record the missed kpi_hour periods (after 08:00Z up to the recovery hour) as a gap and hand the decision on whether to rebuild them to the data-eng owner of the dashboard.

### Impact of the change

shipment_marts queries regain the capacity they need to finish inside the 30-minute task timeout, so the hourly mart build completes again and mart.delivery_kpis / mart.fct_shipments refresh for the on-time delivery dashboard. Until this is applied the tier-1 dashboard keeps serving KPIs frozen at kpi_hour 08:00Z and every hourly run keeps timing out.

Components touched: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Restoring 500 slots raises BigQuery spend back to the pre-change level, which is what the finops commit was trying to reduce. | high | Accept the cost for now; the finops owner should re-plan the right-size against measured query slot-ms (stg_scans ~28M, fct_shipments ~34M slot-ms per run) rather than a flat 10x cut. |
| The manual DAG run is repeated or backfilled, adding duplicate rows for the current kpi_hour to mart.delivery_kpis. | medium | Run the DAG exactly once and treat the missed hours as a gap; check the row count for the current kpi_hour before and after. |
| The Terraform apply is run from a branch or state that does not include the revert, leaving slot_capacity at 50. | low | Confirm the plan output shows slot_capacity 50 -> 500 before applying, and re-check the slots_capacity metric afterwards. |

### How to validate it

| Check | Expected |
|---|---|
| slots_capacity metric for bq-reservation/prod-batch after the apply | 500.00, matching the 24h baseline median of 500.00 |
| Terraform plan output before apply | exactly one change: google_bigquery_reservation.prod_batch slot_capacity 50 -> 500 |
| shipment_marts DAG run after the apply | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed; fct_shipments duration well under 1800s |
| MAX(kpi_hour) and row count in mart.delivery_kpis | a new row for the current hour, and exactly one row for that kpi_hour |
| table freshness metric for bq/mart.delivery_kpis | falls back under the 90-minute SLA |

### Rollback

Revert the terraform/bigquery.tf edit back to slot_capacity = 50 and apply, accepting that shipment_marts will time out again; or, if the apply itself misbehaves, re-apply the previous plan for the reservation only.

Roll back when: The apply changes any resource other than the prod-batch reservation, or after restoring 500 slots the shipment_marts queries still time out at 30 minutes (which would mean capacity was not the only cause).

### Alternatives not chosen

- Raise the BigQuery task timeout in dags/shipment_marts.py instead of restoring slots: That treats the symptom: at 50 slots the queries take many times longer and would still blow through any reasonable timeout, and it hides the capacity regression.
- Backfill all missed hourly runs of shipment_marts: agg_delivery_kpis.sql stamps rows with the current hour, so backfilled runs would all write the current kpi_hour and duplicate rows rather than filling the missed hours.
- Leave 50 slots and wait for the finops change to be revisited: The mart has been stale since 08:00Z and every hourly run keeps failing; the tier-1 dashboard stays wrong for as long as the capacity stays at 50.

### Later

- Configuration change: Add a guard so a reservation right-size cannot be applied without a load test or a check that the shipment_marts queries still finish inside the 30-minute task timeout at the new slot_capacity.
- Code change: Make agg_delivery_kpis.sql idempotent per kpi_hour (delete-then-insert or MERGE on kpi_hour) so a re-run or backfill does not duplicate rows in mart.delivery_kpis.
- Configuration change: Alert on BigQuery job duration approaching the 30-minute task timeout for shipment_marts queries, so a capacity cut is caught before the mart goes stale.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The prod-batch BigQuery reservation was right-sized from 500 to 50 slots by a Terraform apply at 09:05Z; with a tenth of the slots the shipment_marts queries run far slower and exceed the 30-minute task timeout, so the hourly mart build never completes. [E7] [E14] [E13]

**Trigger:** terraform apply of commit 12d32a60e05894b0e1f973e6efb38982ce4bf041 ("finops: right-size prod-batch reservation") at 2026-12-14T09:05:00Z

**Failure observed directly:** [E13] [E9]

## Detection
The freshness breach is not a blip: the slot capacity cut at 09:05Z is still in place, shipment_marts tasks keep timing out at 30 minutes, and the tier-1 mart has not been refreshed since the 08:15Z run, so someone must act. [E7] [E5] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The prod-batch reservation is still at 50 slots and mart.delivery_kpis still holds data only up to kpi_hour 08:00Z, so the tier-1 table and its dashboard are still stale and the failed runs have not been made good. [E13] [E20] [E4]

## Impact
mart.delivery_kpis has no rows after kpi_hour 08:00Z and mart.fct_shipments was last updated 08:24:27Z, so the tier-1 on-time delivery dashboard has been serving ~4-hour-stale KPIs; the 09:15Z and later hourly runs are still failing or retrying and will stay broken until the reservation capacity is restored. [E20] [E4] [E16]

Affected components: `bq-reservation/prod-batch`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/mart.fct_shipments`, `looker/ontime-dashboard`

Severity rationale: A tier-1 table (mart.delivery_kpis, 90-minute SLA) has been stale for roughly four hours and the tier-1 looker/ontime-dashboard is serving that stale data, with the hourly shipment_marts pipeline broken and still failing; no wrong values or duplication, and the blast radius is limited to this mart and its dashboard. [E3] [E3] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141001-479 | same incident | mart.fct_shipments freshness crossed 90 min at 10:01Z, five minutes before the delivery_kpis alert; fct_shipments is the upstream task that is timing out in the same stalled run. |
| ALR-12141113-275 | same incident | The failed task shipment_marts.fct_shipments in run scheduled__2026-12-14T09:15:00Z is the direct cause of the missing mart refresh. |
| ALR-12141116-520 | same incident | shipment_marts run duration 7069.8s is the same run being stretched by the 30-minute job timeouts. |
| ALR-12140952-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing) has no dependency on the mart build and no link to the slot capacity change. |

## Causal chain
1. Terraform apply of the finops commit sets prod-batch slot_capacity from 500 to 50. (2026-12-14T09:05:00Z) [E7] [E14]
2. The reservation's measured slot capacity drops to 50 and stays there. (2026-12-14T09:05:00Z) [E13]
3. The 09:15Z shipment_marts run's queries slow down sharply: stg_scans takes 1373s instead of 183s and fct_shipments runs 1800s and is cancelled. (2026-12-14T09:38:19Z) [E16] [E9]
4. fct_shipments fails on all three tries and later runs' stg_scans also time out, so the DAG never reaches agg_delivery_kpis/publish_kpis. (2026-12-14T11:12:39Z) [E5] [E16]
5. mart.delivery_kpis is not refreshed, its freshness climbs past the 90-minute SLA and the alert fires. (2026-12-14T10:06:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T08:05:00Z | Commit 12d32a6 'finops: right-size prod-batch reservation' changes slot_capacity 500 -> 50 in terraform/bigquery.tf. | E11 |
| 2026-12-14T08:15:30Z | Last healthy shipment_marts run starts; stg_scans 183s, fct_shipments 340s, all tasks succeed. | E16 |
| 2026-12-14T09:05:00Z | Terraform apply reduces prod-batch slot_capacity 500 -> 50; the slots_capacity metric drops to 50 at the same time. | E7 |
| 2026-12-14T09:38:19Z | fct_shipments job in the 09:15Z run starts and runs 1800s before being cancelled by the 30-minute timeout. | E9 |
| 2026-12-14T10:06:00Z | mart.delivery_kpis freshness SLA alert fires at 97.8 minutes. | E1 |
| 2026-12-14T11:12:39Z | Third fct_shipments try fails; the 09:15Z run cannot complete. | E6 |
| 2026-12-14T12:30:00Z | Freshness reaches 242.78 minutes and slot capacity is still 50. | E4 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply at 09:05 cut prod-batch slot_capacity 500 -> 50, so shipment_marts jobs now time out and mart.delivery_kpis is not refreshed.. The apply, the commit diff and the slots_capacity metric all show 500 -> 50 at 09:05Z; the same jobs that took 183-340s at 08:15Z now run 1373-1800s and are cancelled, and the mart has no data after 08:00Z. [E7] [E13] [E9]
- **REFUTED**: A code or SQL defect in the shipment_marts DAG or agg_delivery_kpis.sql made the tasks slow or failing.. The only repo change in the last 48h is the terraform slot_capacity edit (plus a storage retention change); no SQL or DAG code changed, and the 08:15Z run with identical code succeeded. [E11] [E16]
- **REFUTED**: An upstream source data volume or quality change inflated the mart build past the 30-minute timeout.. raw.scan_events hourly volume on 12-14 (73-155 rows/hr) is in line with 12-13 (95-198 rows/hr); there is no surge at the onset. [E17] [E17]
- **REFUTED**: BigQuery platform degradation or an IAM/permission change blocked the mart build.. No provider status incidents overlap the window, and the job errors are client-side 30-minute task timeouts rather than 5xx or permission errors. [E8] [E5]

## Confidence and gaps
The change, the measured capacity drop and the resulting job timeouts line up to the minute, and the alternative causes (code, source data, provider) are each contradicted by evidence.

Playbooks used: infra_config_change, application_code_defect, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Delivery KPI table not refreshed within its 90 minute SLA.
  > "fired_at": "2026-12-14T10:06:00Z"
- **E3** (get_topology {'component': 'bq/mart.delivery_kpis', 'depth': 3})
  > Hourly delivery KPIs (SLA: fresh within 90 min)
  > looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-14T04:06:00Z'})
  > last=242.78 at 2026-12-14T12:30:00Z
  > first at 2026-12-14T10:50:00Z value=142.78
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T06:06:00Z', 'limit': 25})
  > Job timed out after 30 minutes. reason: timeout
  > Task shipment_marts.fct_shipments (try 3/3) failed: Job execution was cancelled: Job timed out after 30 minutes.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T22:06:00Z', 'limit': 12})
  > Job execution was cancelled: Job timed out after 30 minutes. reason: timeout
  > end=2026-12-14T11:12:39Z | dag_id=shipment_marts | task_id=fct_shipments
- **E7** (list_changes {'start': '2026-12-12T22:06:00Z'})
  > Apply: google_bigquery_reservation.prod_batch slot_capacity 500 -\> 50
  > slot_capacity 500 -\> 50
- **E8** (get_service_health {'start': '2026-12-13T10:06:00Z'})
  > No status-page incidents overlapping
- **E9** (list_warehouse_jobs {'start': '2026-12-14T08:00:00Z', 'limit': 25})
  > duration_s=1800 | total_slot_ms=41742355 | error_result=Job execution was cancelled: Job timed out after 30 minutes.
  > created=2026-12-14T09:38:19Z | job_id=bqjob_202612140938_00345
- **E11** (repo_log {'since': 'now-48h', 'limit': 20})
  > finops: right-size prod-batch reservation
  > terraform/bigquery.tf | 2 +-
- **E13** (get_metric {'metric': 'bigquery.googleapis.com/reservation/slots_capacity', 'resource': 'bq-reservation/prod-batch', 'start': '2026-12-14T04:00:00Z'})
  > first at 2026-12-14T09:05:00Z value=50.00
  > last=50.00 at 2026-12-14T12:30:00Z
  > baseline (24h before window start): median=500.00 MAD=25.00 n=288
- **E14** (repo_show {'commit': '12d32a60e05894b0e1f973e6efb38982ce4bf041'})
  > -  slot_capacity     = 500
  > +  slot_capacity     = 50
- **E16** (list_pipeline_runs {'start': '2026-12-14T08:00:00Z', 'limit': 25})
  > shipment_marts.fct_shipments up_for_retry: 4
  > start=2026-12-14T08:15:30Z | end=2026-12-14T08:18:33Z | dag_id=shipment_marts | task_id=stg_scans
  > duration_s=1373 | bq_job_id=bqjob_202612140915_00344
  > shipment_marts.agg_delivery_kpis upstream_failed: 1
  > shipment_marts.fct_shipments success: 1
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1", 'max_rows': 50})
  > 2026-12-14 09:00:00 | 116
  > 2026-12-14 10:00:00 | 144
- **E20** (query_warehouse {'sql': "SELECT 'mart.delivery_kpis' AS tbl, CAST(MAX(kpi_hour) AS VARCHAR) AS max_ts, COUNT(*) AS rows FROM mart.delivery_kpis UNION ALL SELECT 'mart.fct_shipments', CAST(MAX(updated_at) AS VARCHAR), COUNT(*) FROM mart.fct_shipments", 'max_rows': 10})
  > mart.delivery_kpis | 2026-12-14 08:00:00 | 105
  > mart.fct_shipments | 2026-12-14 08:24:27 | 3433

## Usage
LLM calls: 11, input tokens: 149559, output tokens: 9684, tool calls: 26 (triage 8), wall time: 44.8s.
