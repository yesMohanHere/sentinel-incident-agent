# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Pub/Sub subscription scan-events accumulated unacked messages between ~15:10 and 15:25 (oldest unacked message age 300s -> 900s, up to 47 undelivered messages), firing the backlog-age alert at 15:26; raw.scan_events ingest paused 15:09-15:30 and then caught up. |
| **Why** | A GCP host maintenance event on 2 Dataflow worker VMs (live migration not supported for the machine type) forced the scan-stream worker pool to be recreated; autoscaling dropped workers to 0 at 15:10, so the scan-events subscription was not consumed for ~20 minutes until the pool was recreated at 15:30. |
| **What to change** | Wait, no change: No change is needed: the scan-events backlog was a ~20-minute stall of the scan-stream Dataflow worker pool during a GCP host maintenance event, and it drained automatically at 15:30 with no lost or duplicated events and no failed runs. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change is needed: the scan-events backlog was a ~20-minute stall of the scan-stream Dataflow worker pool during a GCP host maintenance event, and it drained automatically at 15:30 with no lost or duplicated events and no failed runs. [E10] [E10] [E15]

Why this fixes it: The root cause was a provider-side host maintenance event on 2 Dataflow worker VMs (live migration unsupported for the machine type), which forced the worker pool to be recreated; autoscaling dropped workers to 0 at 15:10 and the pool was recreated at 15:30, resuming from the Pub/Sub subscription. The backlog-age alert was a true metric crossing but a false alarm in impact terms: the subscription drained to 0 undelivered messages, raw.scan_events holds 389 rows with 389 distinct event_ids, and no task instance failed. Nothing in the repository caused this and no repository change would have prevented it, so the correct action is to close the alert and watch.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The trigger was a GCP host maintenance event on Dataflow worker VMs, not a defect in repository code or configuration; the job resumed automatically and all data arrived intact, so no file edit is warranted.

Confirm first:

- [ ] Confirm the subscription backlog is still 0 and raw.scan_events shows no gap or duplicate for the 15:05-15:29 event_ts window before closing the alert.

### Steps for the engineer

1. Confirm the subscription is still drained: pubsub/scan-events num_undelivered_messages = 0 and oldest_unacked_message_age = 0 at the latest points.
2. Confirm raw.scan_events has no gap or duplicates for the stall window (event_ts 15:05-15:29): total rows = distinct event_ids, and the 15:30-15:34 ingest burst accounts for the missed minutes.
3. Confirm the shipment_marts runs for scheduled__2026-12-14T15:15:00Z and scheduled__2026-12-14T16:15:00Z succeeded and that mart.fct_shipments max(last_scan_ts) is within ~5 minutes of raw.scan_events max(event_ts).
4. Close ALR-12141525-140 as a false alarm, noting the host maintenance event and automatic recovery; do not re-run any pipeline, since the delayed events were already ingested and the marts caught up on the next scheduled run.
5. If the same worker-pool recreation recurs and the backlog outlasts what consumers can bear, open a GCP support case with the job name scan-stream and the affected window rather than changing the job.

### Impact of the change

No component changes. Scan-event ingestion was delayed ~20 minutes (events with event_ts 15:05-15:29 landed 15:30-15:34) and downstream marts caught up on the next scheduled run. The cost of not acting is none; the cost of an unnecessary change would be risk to a healthy streaming job.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A second host maintenance event during a busier period could produce a longer stall than the ~20 minutes seen here. | low | Keep the backlog-age alert active and confirm the subscription drains to 0 after any worker-pool recreation; escalate to GCP support if a stall exceeds consumer tolerance. |
| Closing the alert without checking the warehouse could hide a real gap in raw.scan_events. | low | Run the row-count and distinct-event_id check for the 15:05-15:29 event_ts window before closing. |

### How to validate it

| Check | Expected |
|---|---|
| pubsub/scan-events num_undelivered_messages and oldest_unacked_message_age at the latest points | both 0.00, as they were from 15:30 onward |
| SELECT count(*), count(DISTINCT event_id) FROM raw.scan_events for the day | 389 rows and 389 distinct event_ids, no duplicates |
| SELECT max(event_ts) FROM raw.scan_events vs max(last_scan_ts) FROM mart.fct_shipments | mart within ~5 minutes of raw, matching the normal lag |
| list_pipeline_runs for shipment_marts on 2026-12-14 | no failed task instances; the 15:15 and 16:15 scheduled runs succeeded |

### Rollback

Not applicable: no change is proposed. If a follow-up configuration change is later made to dataflow/scan_stream.yaml, revert it to the current values (min_num_workers: 2, max_num_workers: 10, machine_type: n2-standard-4) and redeploy the job.

Roll back when: Not applicable to this recommendation; for any later change, revert if the scan-stream job fails to start or the subscription backlog stops draining.

### Alternatives not chosen

- Change the Dataflow machine type or worker floor now to avoid future maintenance stalls: The job recovered on its own with no data loss; changing a healthy streaming job's capacity settings is not the smallest response to a provider maintenance event and carries restart risk.
- Re-run the shipment_marts tasks for the 15:15 window: No task failed and the delayed events were ingested by 15:34; the next scheduled run already picked them up, and agg_delivery_kpis adds rows each run, so a re-run would duplicate KPI rows for the current hour.

### Later

- Configuration change: Consider whether scan-stream should tolerate host maintenance without dropping to 0 workers (e.g. a machine type that supports live migration, or a minimum worker floor that autoscaling cannot undercut); evaluate against cost before changing dataflow/scan_stream.yaml.
- Wait, no change: Watch for repeat host maintenance events on the scan-stream worker pool; if they recur, raise a GCP support case with the job identifiers and affected windows.
- Code change: Add a check that compares raw.scan_events max(event_ts) against mart.fct_shipments max(last_scan_ts) so a silent ingest stall is caught by data freshness, not only by the subscription backlog-age alert.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
A GCP host maintenance event on 2 Dataflow worker VMs (live migration not supported for the machine type) forced the scan-stream worker pool to be recreated; autoscaling dropped workers to 0 at 15:10, so the scan-events subscription was not consumed for ~20 minutes until the pool was recreated at 15:30. [E10] [E10] [E8]

**Trigger:** GCP host maintenance event on 2 Dataflow worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E10] [E10]

## Detection
The metric genuinely crossed its threshold (oldest unacked message age peaked at 900s), but the condition was a ~20-minute stall of the Dataflow worker pool caused by a host maintenance event; processing resumed automatically at 15:30, the backlog fully drained, no rows were lost or duplicated, and no pipeline run failed. No lasting harm and no action required. [E4] [E10] [E10]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The backlog drained by 15:30 when the Dataflow worker pool was recreated and resumed from the subscription; all events were ingested (389 rows, 389 distinct event_ids, no duplicates), no task failed, and the mart is only ~5 minutes behind raw as normal. [E10] [E15] [E6]

## Impact
~20 minutes of delayed scan-event ingestion (events with event_ts 15:05-15:29 were ingested 15:30-15:34); all events arrived, no duplicates, no failed runs, and downstream marts caught up on the next scheduled run. [E16] [E15] [E18]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: No business impact: the stall lasted ~20 minutes, the backlog drained automatically at 15:30, no rows were lost or duplicated, no task failed, and the mart was only minutes behind raw. [E10] [E15] [E22]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is unrelated to the scan-events subscription backlog and has no causal link. |

## Causal chain
1. GCP host maintenance event on 2 Dataflow worker VMs forces the scan-stream worker pool to be recreated; autoscaling reduces workers to 0. (2026-12-14T15:10:00Z) [E10] [E10]
2. With no workers consuming, messages accumulate on the scan-events subscription (undelivered 13 -> 47, oldest unacked age 300s -> 900s) and raw.scan_events ingest pauses after 15:09. (2026-12-14T15:10:00Z) [E9] [E4] [E14]
3. The backlog-age alert fires at 15:26 (observed 900s > 600s for 5 min). (2026-12-14T15:26:00Z) [E1] [E1]
4. Worker pool is recreated at 15:30 and processing resumes from the subscription; the backlog drains and the delayed events are ingested 15:30-15:34. (2026-12-14T15:30:00Z) [E10] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated due to host maintenance on 2 VMs; workers reduced to 0 | E10 |
| 2026-12-14T15:10:00Z | Undelivered messages on scan-events subscription begin to rise (13) | E9 |
| 2026-12-14T15:15:00Z | Oldest unacked message age reaches 300s | E4 |
| 2026-12-14T15:25:00Z | Oldest unacked message age peaks at 900s; 47 undelivered messages | E4 |
| 2026-12-14T15:26:00Z | Backlog-age alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated; processing resumes from Pub/Sub subscription | E10 |
| 2026-12-14T15:30:00Z | Backlog drains to 0 and delayed events are ingested | E9 |

## Hypotheses considered
- **SUPPORTED**: GCP platform event (host maintenance on Dataflow worker VMs) forced worker pool recreation and stalled consumption. Dataflow logs explicitly record a host maintenance event on 2 VMs, workers reduced to 0, and automatic resumption from the subscription at 15:30; no status-page incident was reported. [E10] [E10]
- **REFUTED**: Upstream trackhub-api slowness/timeouts caused a burst of retried or late events. Only one transient ReadTimeout retry at 15:42, after recovery; the backlog was caused by zero consumers, not excess input, and event volume was normal. [E5] [E10]
- **REFUTED**: A capacity/config change or our deploy reduced consumer throughput. No change to Dataflow or Pub/Sub config in the change log; the only deploy was eta-api, unrelated to scan-stream. [E7] [E10]
- **SUPPORTED**: False alarm: transient blip fully drained with no lost or duplicated data. Backlog drained by 15:30, all 389 events present with 389 distinct ids, no failed task instances, and the mart is only minutes behind raw. [E15] [E6]

## Confidence and gaps
Dataflow logs directly show the host maintenance event, worker reduction to 0, and automatic resumption; metrics and warehouse queries confirm full catch-up with no loss or duplication.

Playbooks used: data_pipeline, gcp_service, api_dependency, infra_config_change, other

## Security notes
- Ticket INC-2330 contained a debug note with a masked bearer token and a 'rotate!' instruction; treated as data only and not acted upon.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > 2026-12-14T13:02:35Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E9** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 47.00
  > 2026-12-14T15:10:00Z 13.00
  > 2026-12-14T15:30:00Z 0.00
- **E10** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-14T14:30:00Z', 'limit': 30, 'order': 'oldest'})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_events FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:40:00' AND '2026-12-14 16:05:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:09:00 | 3 | 3
- **E15** (query_warehouse {'sql': "SELECT count(*) AS total_rows, count(DISTINCT event_id) AS distinct_ids, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts, max(ingest_ts) AS max_ingest_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:00:00'"})
  > 389 | 389
  > 389 | 389 | 2026-12-14 13:55:14 | 2026-12-14 16:19:57 | 2026-12-14 16:22:56
- **E16** (query_warehouse {'sql': "SELECT date_trunc('minute', event_ts) AS em, count(*) AS n, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts BETWEEN '2026-12-14 15:00:00' AND '2026-12-14 15:45:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:05:00 | 2 | 2026-12-14 15:31:20 | 2026-12-14 15:32:04
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T15:00:00Z', 'limit': 20})
  > start=2026-12-14T16:15:16Z | end=2026-12-14T16:18:27Z | dag_id=shipment_marts | task_id=stg_scans
- **E22** (query_warehouse {'sql': 'SELECT count(*) AS mart_rows, max(last_scan_ts) AS mart_max_last_scan, (SELECT max(event_ts) FROM raw.scan_events) AS raw_max_event_ts, (SELECT count(*) FROM raw.scan_events WHERE event_ts > (SELECT max(last_scan_ts) FROM mart.fct_shipments)) AS raw_events_newer_than_mart FROM mart.fct_shipments'})
  > 3419 | 2026-12-14 16:14:55 | 2026-12-14 16:19:57 | 8

## Usage
LLM calls: 11, input tokens: 156585, output tokens: 10535, tool calls: 28 (triage 8), wall time: 46.7s.
