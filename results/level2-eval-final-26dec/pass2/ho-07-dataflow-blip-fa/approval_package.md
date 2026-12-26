# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events Pub/Sub subscription rose from 0 to 900 s between 15:15 and 15:25 (alert fired 15:26 at 900 s), mirroring Dataflow system_lag; the scan-stream job had 0 workers and raw.scan_events received no rows from 15:09 to 15:30. |
| **Why** | A GCP host maintenance event on two Dataflow worker VMs (machine type without live migration) forced the scan-stream worker pool to be torn down and recreated; with 0 workers for ~20 minutes the job could not ack messages from the scan-events subscription, so backlog age grew until the pool came back at 15:30. |
| **What to change** | Data correction: The outage is over and the scan backlog drained with no lost or duplicated rows, so no code or infrastructure change is needed; the only lasting harm is the 15:00 KPI row in mart.delivery_kpis that was computed at 15:26:38 while the delayed scan events were still in the subscription. Recompute that one hour from the now-complete raw.scan_events and replace the row. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Data correction

**PROPOSED, NOT APPLIED**

The outage is over and the scan backlog drained with no lost or duplicated rows, so no code or infrastructure change is needed; the only lasting harm is the 15:00 KPI row in mart.delivery_kpis that was computed at 15:26:38 while the delayed scan events were still in the subscription. Recompute that one hour from the now-complete raw.scan_events and replace the row. [E16] [E25] [E14]

Why this fixes it: The root cause was a GCP host maintenance event that recreated the scan-stream worker pool (0 workers 15:10-15:30); the job resumed from the Pub/Sub subscription on its own and raw.scan_events shows the delayed events landed 15:30-15:34 with no duplicates, so the pipeline itself is healthy and needs no edit. What remains is wrong published data: the shipment_marts run at 15:15 computed mart.delivery_kpis for kpi_hour 15:00 at 15:26:38, before the ~20 minutes of delayed scan events were ingested, so the On-Time Delivery dashboard and eta-api (via mart.delivery_kpis_latest) were served understated KPIs. Recomputing that hour from the complete raw table removes the wrong data; the next scheduled run only writes the current hour, so it will never repair the 15:00 row.

Component: `composer/shipment_marts` (owner: data-eng). Urgency: today.

No file to edit: The pipeline code is correct and the outage was a GCP platform event that has already self-healed; the only defect is one published KPI row, which is repaired by a data correction, not by editing dags/shipment_marts.py or sql/agg_delivery_kpis.sql.

Confirm first:

- [ ] Confirm the 15:00 row in mart.delivery_kpis is still the 15:26:38 snapshot (E25) and that no later run has already corrected it.
- [ ] Confirm raw.scan_events has no remaining gap after 15:34 and the scan-events subscription backlog age is back to 0 before recomputing.

### Steps for the engineer

1. Confirm the scan backlog is fully drained and raw.scan_events has no gap after 15:34 (E14 shows ingest resumed at 15:30 and the subscription oldest_unacked_message_age is back to 0).
2. Before touching anything, snapshot the current row: SELECT * FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-14 15:00:00' (expected shipments=3415, delivered=2261, on_time_rate=0.8859, computed_at=2026-12-14 15:26:38) so it can be restored.
3. Rebuild staging from the now-complete raw data for that hour: run sql/stg_scans.sql and sql/fct_shipments.sql (both are CREATE OR REPLACE, so they are safe to repeat) so staging.stg_scans and mart.fct_shipments include the events that landed 15:30-15:34.
4. Recompute the single affected hour with the same logic as sql/agg_delivery_kpis.sql but pinned to kpi_hour 15:00 and without CURRENT_TIMESTAMP() for kpi_hour: DELETE FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-14 15:00:00'; then INSERT the recomputed row with kpi_hour = TIMESTAMP '2026-12-14 15:00:00' and computed_at = CURRENT_TIMESTAMP(). Do not re-run the whole DAG: agg_delivery_kpis.sql inserts a new row for the current hour each time it runs and would add a duplicate 16:00 row.
5. Re-run sql/publish_kpis.sql (CREATE OR REPLACE VIEW, safe) so mart.delivery_kpis_latest serves the corrected snapshot, then verify the row and the view.
6. Do not repeat the 15:15 shipment_marts run as a whole; the 16:15 run already succeeded and covers the current hour. Note the 15:00 hour as the only affected period.

### Impact of the change

mart.delivery_kpis for kpi_hour 15:00 and the mart.delivery_kpis_latest view (consumed by the On-Time Delivery dashboard and eta-api) will show KPIs computed from the complete scan data instead of the 15:26:38 snapshot that omitted the delayed events. Cost of not acting: one hour of published delivery KPIs stays understated for every consumer that reads the historical table.

Components touched: `composer/shipment_marts`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The recomputed 15:00 row differs from the published one and a consumer has already cached or exported the old numbers. | medium | Record the before/after values in the incident ticket and notify the On-Time Delivery dashboard and eta-api owners that the 15:00 snapshot was corrected. |
| Running the full shipment_marts DAG or agg_delivery_kpis.sql to 'fix' the hour inserts an extra row for the current hour (the SQL uses CURRENT_TIMESTAMP() and inserts, not merges). | high | Do the repair as a targeted delete-and-insert for kpi_hour 15:00 only; do not trigger the DAG. |
| The delete removes the row and the insert fails, leaving the 15:00 hour missing from mart.delivery_kpis_latest. | low | Run the delete and insert in one transaction/script after validating the SELECT against mart.fct_shipments, and keep the snapshot row from step 2 to restore. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT shipments, delivered, on_time_rate, computed_at FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-14 15:00:00' | Exactly one row for 15:00, with computed_at after the repair and shipments/delivered at or above the pre-repair 3415/2261 (the delayed events are now included). |
| SELECT COUNT(*) FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-14 15:00:00' | 1 (no duplicate hour row). |
| SELECT kpi_hour, computed_at FROM mart.delivery_kpis_latest | The view returns the latest hour and, once the 16:15 run has published, the 16:00 row; the 15:00 row is corrected in the history table. |
| SELECT COUNT(*) FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 15:10:00' AND '2026-12-14 15:29:00' | 0 rows (the gap is real and already accounted for; the delayed events landed 15:30-15:34). |

### Rollback

Restore the snapshot row captured in step 2: DELETE FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-14 15:00:00'; INSERT the saved values (shipments=3415, delivered=2261, on_time_rate=0.8859, avg_transit_hours=27.82, computed_at=2026-12-14 15:26:38); then re-run sql/publish_kpis.sql.

Roll back when: The recomputed 15:00 row shows shipments or delivered lower than the pre-repair values, or the row count for that hour is not 1, or the dashboard/eta-api reports an error after the view refresh.

### Alternatives not chosen

- Re-run the 15:15 shipment_marts DAG to regenerate the hour.: agg_delivery_kpis.sql inserts a row keyed on CURRENT_TIMESTAMP() hour, so a re-run writes a row for the current hour, not for 15:00, and adds a duplicate; it would not repair the 15:00 row.
- Change the Dataflow machine type or worker settings to avoid future maintenance recreations.: The job recovered on its own and no configuration change is evidenced as the cause; that is a follow-up to raise with GCP, not a repair for the wrong KPI row.
- Do nothing and let the next hourly run overwrite the KPIs.: The next run writes a new kpi_hour row; the 15:00 row stays wrong in mart.delivery_kpis for anyone reading history.

### Later

- Code change: Make the hourly KPI insert idempotent per kpi_hour (MERGE or delete-then-insert keyed on kpi_hour) so a re-run cannot add a second row for the same hour, and derive kpi_hour from the data window rather than CURRENT_TIMESTAMP().
- Code change: Add a freshness gate before agg_delivery_kpis: the dq_checks.sql freshness_scans check (newest raw.scan_events.ingest_ts younger than 30 minutes) should fail the run instead of publishing KPIs when the scan stream is stalled.
- Escalate: Open a GCP support case for the 2026-12-14T15:10:00Z host maintenance event on the scan-stream worker VMs (live migration not supported for this machine type) and ask whether a machine type with live migration, or a maintenance window, can be used for this job.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
A GCP host maintenance event on two Dataflow worker VMs (machine type without live migration) forced the scan-stream worker pool to be torn down and recreated; with 0 workers for ~20 minutes the job could not ack messages from the scan-events subscription, so backlog age grew until the pool came back at 15:30. [E16] [E13] [E17]

**Trigger:** GCP host maintenance event on 2 worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E16] [E13] [E16]

## Detection
The alert was not a monitoring artefact: the Dataflow job had zero workers for ~20 minutes, raw.scan_events received no rows between 15:09 and 15:30, and the hourly shipment_marts run at 15:15 published KPIs computed while the delayed events were still in the subscription, so a consumer was served incomplete data until the next run. [E16] [E14] [E20]

**Outcome:** recovered; recovery: automatic; lasting harm: present. The worker pool was recreated automatically at 15:30 and the backlog drained by 15:34 with no lost or duplicated rows, but the hourly shipment_marts run at 15:15 executed while raw.scan_events was stalled and published delivery KPIs that omitted the ~20 minutes of delayed scan events, so consumers were served incomplete data until the next run. [E16] [E20] [E14]

## Impact
~20 minutes of scan events (event_ts 15:05-15:29, approx. 57 events) were delayed and landed 15:30-15:34; no rows lost or duplicated and no failed tasks. The shipment_marts run at 15:15 published delivery KPIs that omitted those events for one hour; the 16:15 run succeeded and would include them. [E18] [E19] [E20]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 streaming path (scan-events -> scan-stream -> raw.scan_events -> shipment_marts) was fully stalled for ~20 minutes, breaching the 10-minute backlog SLA, and the 15:15 hourly mart run published KPIs without the delayed events; no data was lost and the next run caught up, so external impact was limited. [E3] [E1] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) is a P4 advisory on an unrelated service; the eta-api deploy at 13:02 and its slow-BigQuery warning are not on the scan-events path. |

## Causal chain
1. GCP host maintenance event on 2 worker VMs forces the scan-stream worker pool to be recreated; autoscaling drops workers to 0 (2026-12-14T15:10:00Z) [E16] [E13]
2. With no workers, no messages are acked from the scan-events subscription and no rows reach raw.scan_events (last ingest 15:09, next 15:30) (2026-12-14T15:10:00Z) [E14] [E14]
3. Subscription oldest_unacked_message_age and Dataflow system_lag climb 300 -> 600 -> 900 s (2026-12-14T15:15:00Z) [E4] [E12]
4. Alert ALR-12141525-140 fires on oldest unacked message age > 600 s for 5 minutes (2026-12-14T15:26:00Z) [E1] [E1]
5. Worker pool recreated at 15:30, processing resumes from the subscription and the backlog drains by 15:34 (2026-12-14T15:30:00Z) [E16] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:09:00Z | Last raw.scan_events rows ingested before the stall | E14 |
| 2026-12-14T15:10:00Z | Host maintenance event on 2 VMs; worker pool recreated, workers reduced to 0 | E16 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age and system_lag first anomalous at 300 s | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900 s | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers raised to 10, processing resumes from subscription | E16 |
| 2026-12-14T15:34:00Z | Backlog drained; normal ingest cadence resumes | E18 |
| 2026-12-14T16:20:00Z | Alerting metric back to 0 | E4 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event on worker VMs forced recreation of the scan-stream worker pool, stalling consumption for ~20 minutes. Platform log names the maintenance event at 15:10, workers drop to 0, no rows land 15:10-15:29, backlog age and system_lag rise in lockstep, and processing resumes at 15:30 with full catch-up. [E16] [E13] [E16]
- **REFUTED**: Upstream trackhub-api failure or rate limiting caused the backlog. No vendor status incident, and the only ingestor warning is a single ReadTimeout retry at 15:42:09, 30 minutes after recovery; the stall began at 15:10 with the worker pool teardown. [E8] [E5]
- **INCONCLUSIVE**: A capacity or configuration change (e.g. max_num_workers cap) reduced consumer throughput. No change/audit event exists for dataflow/scan-stream in 48h, but the 15:10 autoscaling line reports workers reduced to 0 'capped by max_num_workers=0', which is unexplained and worth confirming against the job parameters. [E17] [E16]
- **REFUTED**: Self-recovered blip with no lasting damage, i.e. a false alarm. Although the backlog was fully caught up with no loss or duplicates, the 15:15 shipment_marts run executed while raw.scan_events was stalled and published KPIs without the delayed events, so a consumer was served incomplete data for one hour. [E20] [E14]

## Confidence and gaps
The Dataflow platform log directly names the host maintenance event and worker-pool recreation at 15:10, and worker count, system_lag, subscription backlog age and raw.scan_events ingest gaps all align to the minute; recovery and catch-up are verified by row counts and duplicate checks. Residual uncertainty is only about the odd 'capped by max_num_workers=0' wording and the exact KPI values published at 15:15.

Missing evidence:
- The actual KPI values published by the 15:15 shipment_marts run were not queried, so the incompleteness of that hour's KPIs is inferred from task timing and the raw table gap.
- The job's max_num_workers parameter was not inspected to explain the 'capped by max_num_workers=0' autoscaling message at 15:10.

Playbooks used: data_pipeline, api_dependency, infra_config_change, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "condition": "value \> 600 seconds for 5 minutes"
  > "fired_at": "2026-12-14T15:26:00Z"
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - dataflow/scan-stream (tier 1, dataflow_job)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
  > last=0.00 at 2026-12-14T16:20:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > first 2026-12-14T15:42:09Z, last 2026-12-14T15:42:09Z
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T13:00:00Z'})
  > 2026-12-14T15:15:00Z 300.00
  > 2026-12-14T15:25:00Z 900.00
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T13:00:00Z'})
  > 2026-12-14T15:15:00Z 0.00
  > 2026-12-14T15:10:00Z 0.00
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS uniq FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:30:00' AND '2026-12-14 16:25:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:30:00 | 13 | 13
  > 2026-12-14 15:09:00 | 3 | 3
- **E16** (search_logs {'contains': 'scan-stream|dataflow|worker|drain|restart', 'start': '2026-12-14T14:40:00Z', 'end': '2026-12-14T16:00:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
- **E17** (list_changes {'component': 'dataflow/scan-stream', 'start': '2026-12-12T16:25:00Z'})
  > 0 change/audit events in [2026-12-12T16:25:00Z, 2026-12-14T16:25:00Z]:
- **E18** (query_warehouse {'sql': "SELECT date_trunc('minute', event_ts) AS ev_m, count(*) AS n, min(ingest_ts) AS first_ing, max(ingest_ts) AS last_ing FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 15:29:00' AND '2026-12-14 15:36:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:05:00 | 2 | 2026-12-14 15:31:20 | 2026-12-14 15:32:04
  > 2026-12-14 15:34:00 | 1 | 2026-12-14 15:35:50 | 2026-12-14 15:35:50
  > 2026-12-14 15:29:00 | 5 | 2026-12-14 15:30:56 | 2026-12-14 15:33:30
- **E19** (query_warehouse {'sql': "SELECT count(*) AS total, count(DISTINCT event_id) AS uniq, sum(CASE WHEN dup THEN 1 ELSE 0 END) AS dup_rows FROM (SELECT event_id, count(*) OVER (PARTITION BY event_id) > 1 AS dup FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 00:00:00')"})
  > 2133 | 2133 | 0
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T14:00:00Z', 'limit': 15})
  > start=2026-12-14T15:15:31Z | end=2026-12-14T15:19:20Z | dag_id=shipment_marts | task_id=stg_scans
  > start=2026-12-14T16:15:16Z | end=2026-12-14T16:18:27Z | dag_id=shipment_marts | task_id=stg_scans
- **E25** (query_warehouse {'sql': 'SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours, computed_at FROM mart.delivery_kpis ORDER BY kpi_hour DESC LIMIT 12'})
  > 2026-12-14 15:00:00 | 3415 | 2261 | 0.8859 | 27.82 | 2026-12-14 15:26:38

## Usage
LLM calls: 14, input tokens: 214869, output tokens: 16011, tool calls: 26 (triage 8), wall time: 68.1s.
