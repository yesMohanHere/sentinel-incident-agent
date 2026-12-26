# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the tier-1 scan-events subscription rose from 0 to 900s between 15:15 and 15:25 (alert fired 15:26), mirroring a Dataflow system_lag spike to 900s, while no rows were written to raw.scan_events between 15:10 and 15:29; the backlog drained by 15:30. |
| **Why** | A GCP host maintenance event on two Dataflow worker VMs (machine type without live migration) forced the scan-stream worker pool to be recreated; workers dropped to 0 at 15:10 and the job stopped consuming the scan-events subscription until it resumed at 15:30, so messages aged past the 600s threshold. |
| **What to change** | Wait, no change: No change is needed: a GCP host maintenance event recreated the scan-stream worker pool at 15:10, the job resumed consuming the scan-events subscription at 15:30, and the backlog drained with no lost or duplicated events. Confirm the 16:15 shipment_marts run covers the 44 caught-up events, then close the alert. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.8) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change is needed: a GCP host maintenance event recreated the scan-stream worker pool at 15:10, the job resumed consuming the scan-events subscription at 15:30, and the backlog drained with no lost or duplicated events. Confirm the 16:15 shipment_marts run covers the 44 caught-up events, then close the alert. [E9] [E18] [E4]

Why this fixes it: The stall was caused by the provider recreating the worker pool (host maintenance on 2 VMs, no live migration), not by our code, config or data. The job resumed on its own, current_num_workers returned to 2-3, oldest_unacked_message_age and system_lag are back at baseline, and row-level checks show 44 events with event_ts in the gap, 0 duplicates and 0 rows ingested during the gap, so the backlog was fully replayed from Pub/Sub. Editing scan_stream.yaml or the pipeline would not remove a provider-side event and would risk breaking a healthy job.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The root cause is a GCP host maintenance event on the Dataflow worker VMs; the job recovered by itself and no repository file, config value or permission is wrong. dataflow/scan_stream.yaml still has min_num_workers: 2 and max_num_workers: 10, matching the observed scaling back to 10 workers at 15:30.

Confirm first:

- [ ] Confirm the 16:15 shipment_marts run completed successfully and that stg_scans/fct_shipments include the 44 events with event_ts between 15:10 and 15:30; if they do not, re-run the 15:15 run's tasks in order before closing.

### Steps for the engineer

1. Confirm the alert has cleared: pubsub/scan-events oldest_unacked_message_age and dataflow/scan-stream system_lag are back at baseline (0 and ~17s) and current_num_workers is 2-3.
2. Wait for the 16:15 shipment_marts run to finish and check that stg_scans/fct_shipments include the 44 events with event_ts between 15:10 and 15:30; if those tasks read an incremental watermark rather than a lookback window, re-run stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis for the 15:15 run so the gap is not skipped.
3. Verify raw.scan_events still has 0 duplicate event_ids and that the 15:10-15:30 event_ts bucket holds 44 rows.
4. Close the alert as a provider maintenance event and note the 15:10-15:30 window; optionally open a GCP support case with job scan-stream to confirm the host maintenance and the 'capped by max_num_workers=0' log line, since no status-page incident was published.

### Impact of the change

No change to any component. Consumers saw about 44 scan events delayed roughly 20 minutes and delivered in the 15:30-15:34 catch-up; no events were lost or duplicated and no runs failed. Acting on the job config would risk breaking a healthy pipeline for a provider-side event that has already ended.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 15:15 shipment_marts run finished before the 15:30 catch-up burst, so its marts may exclude the 44 delayed events if the SQL uses an incremental watermark. | medium | Check the 16:15 run's stg_scans/fct_shipments row counts for event_ts 15:10-15:30; if the gap is missing, re-run the 15:15 run's tasks in order. |
| A second host maintenance event could stall consumption again and push oldest_unacked_message_age past the 600s threshold. | low | Watch current_num_workers and the Dataflow job log; the job resumes automatically from the subscription, so no manual intervention is needed unless the stall outlasts consumer tolerance. |

### How to validate it

| Check | Expected |
|---|---|
| pubsub/scan-events oldest_unacked_message_age and dataflow/scan-stream system_lag over the last 30 minutes | 0s and ~17s respectively, no points above the 600s threshold |
| dataflow/scan-stream current_num_workers | 2-3 workers, not 0 |
| raw.scan_events duplicate event_id count and event_ts 15:10-15:30 count | 0 duplicates and 44 rows |
| shipment_marts 16:15 run task states and stg_scans/fct_shipments coverage of event_ts 15:10-15:30 | all tasks success and the 44 events present in the marts |

### Rollback

Nothing is changed, so no rollback is needed; if any edit were made to dataflow/scan_stream.yaml, revert it to the committed version.

Roll back when: If oldest_unacked_message_age rises above 600s again with current_num_workers at 0 and no maintenance log line, or if the 16:15 shipment_marts run fails or is missing the 44 events, escalate instead of waiting.

### Alternatives not chosen

- Raise max_num_workers or change the machine type in dataflow/scan_stream.yaml: The job was not capacity-limited; the workers were recreated by a provider maintenance event and the job scaled back to 10 on its own. A config edit would not prevent the event and would change a healthy job.
- Re-run the 15:15 shipment_marts run immediately: The 16:15 run is still in progress and may already cover the gap; re-running before checking would duplicate work and could race with the running DAG.

### Later

- Code change: Add a note to the scan-stream runbook: a worker-pool recreation on this machine type (no live migration) can stall consumption for ~20 minutes; check current_num_workers and the job log before acting, and verify the next shipment_marts run covers the gap.
- Configuration change: Review the backlog-age alert threshold or 'for' duration so a ~20-minute provider maintenance does not page, and evaluate a machine type that supports live migration for the scan-stream workers.
- Escalate: Open a GCP support case with job scan-stream and the 15:10-15:30 window to confirm the host maintenance event and explain the 'capped by max_num_workers=0' autoscaler log line.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
A GCP host maintenance event on two Dataflow worker VMs (machine type without live migration) forced the scan-stream worker pool to be recreated; workers dropped to 0 at 15:10 and the job stopped consuming the scan-events subscription until it resumed at 15:30, so messages aged past the 600s threshold. [E9] [E20] [E8]

**Trigger:** GCP host maintenance event on 2 Dataflow worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E9] [E20] [E18]

## Detection
The metric genuinely crossed its threshold (900s at 15:25) because the scan-stream worker pool was recreated for a GCP host maintenance event and processed nothing for about 20 minutes, but it recovered by itself at 15:30, the backlog was fully drained, and row-level checks show no lost or duplicated events and no failed runs, so nothing is left damaged and no one needs to act. [E9] [E18] [E6]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The Dataflow worker pool was recreated for a host maintenance event at 15:10 and resumed processing from the Pub/Sub subscription at 15:30; backlog age returned to 0 and stayed there, all 44 events with event_ts in the gap are present with no duplicate event_ids, and the downstream shipment_marts run succeeded including dq_checks. [E9] [E4] [E18]

## Impact
About 44 scan events were delayed roughly 20 minutes before being ingested in the 15:30-15:34 catch-up burst; no events were lost or duplicated, no runs failed, and the 16:15 shipment_marts run completed successfully, so there is no residual impact on consumers. [E18] [E13] [E19]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: A tier-1 ingestion path was stalled for about 20 minutes, but the stall self-healed, the backlog was fully drained within minutes, no data was lost or duplicated, no pipeline run failed and the downstream marts completed normally, so there is no SLA breach or lasting business impact. [E9] [E18] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days remaining, auto-renewing, P4) on a component 5 hops downstream of scan-events; it has no causal link to the Dataflow worker-pool recreation and no errors were logged by eta-api. |

## Causal chain
1. A GCP host maintenance event on two Dataflow worker VMs (machine type not supporting live migration) forces the scan-stream worker pool to be recreated at 15:10. (2026-12-14T15:10:00Z) [E9]
2. The job's worker count falls to 0 and stays there through 15:25, so nothing is consumed from the scan-events subscription and no rows are written to raw.scan_events. (2026-12-14T15:10:00Z) [E20] [E18]
3. Unacked messages accumulate, so oldest_unacked_message_age and Dataflow system_lag climb 300 -> 600 -> 900s and the alert fires at 15:26. (2026-12-14T15:25:00Z) [E4] [E14]
4. The worker pool is recreated and processing resumes from the subscription at 15:30; workers scale to 10 and the backlog drains in a catch-up burst, with backlog age back to 0. (2026-12-14T15:30:00Z) [E9] [E13] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:00:00Z | Ingestor poll healthy: fetched=7 published=7 cursor_lag_s=0; Dataflow at 2 workers. | E9 |
| 2026-12-14T15:10:00Z | Dataflow logs that the worker pool is being recreated for a host maintenance event on 2 VMs; worker count drops to 0. | E9 |
| 2026-12-14T15:15:00Z | First anomalous backlog point: oldest unacked message age 300s, system_lag 300s. | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900s; alert ALR-12141525-140 fires at 15:26. | E14 |
| 2026-12-14T15:30:00Z | Worker pool recreated and processing resumes from the Pub/Sub subscription; workers scale to 10 and 13 rows land in raw.scan_events. | E9 |
| 2026-12-14T15:42:00Z | Single transient trackhub-api ReadTimeout, retried (attempt 1/3); ingestor poll at 16:00 is clean. | E5 |
| 2026-12-14T16:15:00Z | shipment_marts run starts and completes all tasks including dq_checks successfully. | E19 |

## Hypotheses considered
- **SUPPORTED**: A GCP host maintenance event on the Dataflow worker VMs forced the scan-stream worker pool to be recreated, stalling consumption for about 20 minutes and causing the backlog-age spike.. The Dataflow log explicitly attributes the recreation to a host maintenance event, the worker-count metric shows 0 workers from 15:10 to 15:25 and 10 at 15:30, no rows were ingested in that window, and the backlog drained immediately after the pool was recreated. [E9] [E20] [E9]
- **REFUTED**: Our own configuration or capacity change (e.g. max_num_workers lowered) caused the worker pool to scale to 0 and stall.. scan_stream.yaml sets min_num_workers 2 and max_num_workers 10, no Dataflow change appears in the 48h audit trail, and the log attributes the recreation to a host maintenance event rather than a config change. [E17] [E7]
- **REFUTED**: Upstream trackhub-api degradation starved the ingestor and caused the backlog.. The ingestor polled normally at 15:00 and 15:30 with cursor_lag_s=0, the only trackhub ReadTimeout is a single retried attempt at 15:42 after recovery, and no vendor status incident overlaps the window. [E9] [E5] [E8]
- **REFUTED**: The stall left data lost, duplicated or downstream marts wrong.. There are 0 duplicate event_ids, all 44 events with event_ts in the 15:10-15:30 gap are present (ingested in the catch-up burst), no pipeline runs failed, and shipment_marts tasks including dq_checks succeeded. [E18] [E18] [E19]

## Confidence and gaps
The mechanism is directly evidenced: the Dataflow log names the host maintenance event, the worker-count metric shows 0 workers for the stall window, the backlog metric and row-level ingest counts agree, and the catch-up is verified with no loss or duplication. The only gap is that no GCP status-page incident was published for the maintenance, so the provider-side attribution rests on the job log alone.

Missing evidence:
- A GCP status-page or maintenance notice for the host event on the two Dataflow VMs would confirm the provider-side attribution independently of the job log.
- The 15:10 log line reads 'capped by max_num_workers=0' while scan_stream.yaml sets max_num_workers: 10; the job's effective autoscaling configuration at that moment was not retrievable and would explain that discrepancy.

Playbooks used: gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > in window: min=0.00 max=900.00 mean=21.69 last=0.00 at 2026-12-14T16:20:00Z
  > anomalous points (robust z\>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > last=0.00 at 2026-12-14T16:20:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > 3 change/audit events in [2026-12-13T03:26:00Z, 2026-12-14T16:25:00Z]:
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E9** (search_logs {'start': '2026-12-14T14:55:00Z', 'end': '2026-12-14T16:25:00Z', 'order': 'oldest', 'limit': 40})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Poll complete: fetched=7 published=7 cursor_lag_s=0
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E13** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_events FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:40:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:30:00 | 13 | 13
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
- **E17** (repo_read_file {'path': 'dataflow/scan_stream.yaml'})
  > max_num_workers: 10
- **E18** (query_warehouse {'sql': "SELECT 'dup_event_ids' AS chk, count(*) AS n FROM (SELECT event_id FROM raw.scan_events GROUP BY 1 HAVING count(*) > 1) UNION ALL SELECT 'events_event_ts_1510_1530', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-14 15:10:00' AND event_ts < '2026-12-14 15:30:00' UNION ALL SELECT 'events_ingest_1510_1530', count(*) FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 15:10:00' AND ingest_ts < '2026-12-14 15:30:00' UNION ALL SELECT 'events_event_ts_1450_1510', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-14 14:50:00' AND event_ts < '2026-12-14 15:10:00' UNION ALL SELECT 'events_event_ts_1530_1550', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-14 15:30:00' AND event_ts < '2026-12-14 15:50:00'"})
  > events_event_ts_1510_1530 | 44
  > dup_event_ids | 0
  > events_ingest_1510_1530 | 0
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T14:00:00Z', 'limit': 20})
  > start=2026-12-14T16:15:16Z | end=2026-12-14T16:18:27Z | dag_id=shipment_marts | task_id=stg_scans
  > shipment_marts.dq_checks success: 2
- **E20** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:30:00Z'})
  > in window: min=0.00 max=10.00 mean=2.43 last=2.00 at 2026-12-14T16:20:00Z
  > 2026-12-14T15:15:00Z 0.00
  > 2026-12-14T15:10:00Z 0.00

## Usage
LLM calls: 11, input tokens: 139286, output tokens: 13442, tool calls: 25 (triage 8), wall time: 55.2s.
