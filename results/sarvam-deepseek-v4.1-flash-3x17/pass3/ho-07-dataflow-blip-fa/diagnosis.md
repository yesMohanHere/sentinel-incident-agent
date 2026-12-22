# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV4 |
| **Symptom** | Oldest unacked message age on the scan-events subscription rose from 0 to 900 s between 15:10 and 15:25, firing the backlog-age alert at 15:26; undelivered messages accumulated to 47 and Dataflow system_lag peaked at 900 s, with no rows landing in raw.scan_events from 15:10 to 15:29. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.8) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A GCP host maintenance event on two Dataflow VMs forced the scan-stream worker pool to be recreated (live migration not supported for the machine type); workers dropped to 0 from 15:10 to 15:25, so the job stopped consuming the scan-events subscription and unacked messages aged to 900 s. Processing resumed automatically at 15:30. [E10] [E14] [E10]

**Trigger:** GCP host maintenance event on 2 VMs of the scan-stream worker pool at 15:10

**Failure observed directly:** [E10] [E14] [E10]

## Detection
The alert was not a monitoring artefact: the Pub/Sub backlog age really crossed the threshold (900 s at 15:25) and the warehouse confirms a genuine ~20-minute ingestion gap in raw.scan_events (no rows 15:10-15:29). The cause was a GCP host maintenance event that recreated the Dataflow worker pool, so the incident was real but self-healed by 15:30 with the backlog drained and no evidence of data loss. [E4] [E10] [E20]

## Impact
Approx. 20 minutes of scan events (15:10-15:29) were not loaded into raw.scan_events while the Dataflow worker pool was recreated; the events stayed in the Pub/Sub subscription and were processed in a catch-up burst from 15:30 (13/8/13/16 rows per minute), so no data loss is evident. Downstream shipment_marts runs succeeded, though the 15:15 snapshot may have been slightly stale for that window. [E20] [E21] [E19]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: Tier-1 stream was interrupted for approx. 20 minutes (15:10-15:30) and the backlog-age alert fired, but the job resumed automatically, the backlog drained to 0 by 15:30, and downstream shipment_marts runs at 15:15 and 16:15 both completed with dq_checks success. No ongoing impact and no evidence of data loss, so minor/self-healed. [E10] [E21] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days out, automatic renewal) fired 46 min earlier on a downstream component; no causal link to the Dataflow worker-pool recreation or the Pub/Sub backlog. |

## Causal chain
1. GCP host maintenance event on 2 VMs forces the scan-stream worker pool to be recreated; workers drop to 0 at 15:10. (2026-12-14T15:10:00Z) [E10] [E14]
2. With no workers consuming the subscription, undelivered messages accumulate (13 at 15:10 to 47 at 15:25) and no rows land in raw.scan_events. (2026-12-14T15:10:00Z) [E21] [E20]
3. Oldest unacked message age and Dataflow system_lag climb 300 -> 600 -> 900 s, crossing the 600 s threshold and firing the alert at 15:26. (2026-12-14T15:25:00Z) [E4] [E13]
4. Worker pool recreated at 15:30, workers scale to 10, processing resumes from the subscription and the backlog drains to 0 with a catch-up burst in raw.scan_events. (2026-12-14T15:30:00Z) [E10] [E21] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated for a host maintenance event on 2 VMs; workers drop to 0. | E10 |
| 2026-12-14T15:10:00Z | Undelivered messages on scan-events begin to accumulate (13). | E21 |
| 2026-12-14T15:15:00Z | Oldest unacked message age reaches 300 s (first anomalous point). | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900 s and undelivered messages at 47. | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires on the scan-events subscription backlog age. | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers scale to 10, processing resumes and the backlog drains to 0. | E10 |
| 2026-12-14T15:42:09Z | Single transient ReadTimeout from the trackhub API during a poll (attempt 1/3); the 16:00 poll completed with cursor_lag_s=0. | E9 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event recreated the scan-stream worker pool, dropping workers to 0 and stalling consumption of the scan-events subscription.. The Dataflow log explicitly names the host maintenance event and worker-pool recreation at 15:10; current_num_workers is 0 from 15:10 to 15:25, undelivered messages and backlog age rise in the same window, raw.scan_events has no rows 15:10-15:29, and everything recovers at 15:30. [E10] [E14] [E20]
- **REFUTED**: Upstream trackhub API slowdown reduced ingestion and caused the backlog.. scan-ingestor polls at 15:00 and 15:30 completed with cursor_lag_s=0 and published all fetched events; the only vendor warning is a single ReadTimeout at 15:42, after recovery, and the 16:00 poll succeeded. [E9] [E9]
- **REFUTED**: Our own configuration change (e.g. max_num_workers) caused workers to drop to zero.. dataflow/scan_stream.yaml still sets max_num_workers: 10 and has not changed since the initial import on 2026-11-01; list_changes shows no Dataflow config push near the onset (only an unrelated eta-api deploy at 13:02). [E16] [E17] [E7]
- **REFUTED**: Monitoring artefact / false alarm: the 900 s value does not reflect real processing delay.. The Pub/Sub undelivered-message metric, Dataflow system_lag and the warehouse row gap in raw.scan_events all independently confirm a real ~20-minute stall. [E21] [E13] [E20]

## Confidence and gaps
The Dataflow job log directly names the host maintenance event and worker-pool recreation, and the worker-count, backlog, lag and warehouse-row evidence all align on the 15:10-15:30 window with clean recovery. The only gap is that GCP's status page shows no published incident, which is common for host maintenance.

Missing evidence:
- No GCP status-page incident covers the window (get_service_health returned none), so the platform event is evidenced only by the Dataflow job log; a GCP maintenance/notification record for the two VMs would confirm it.
- The log line 'capped by max_num_workers=0' contradicts the configured max_num_workers: 10; the actual autoscaler state during teardown is not visible.
- No explicit check that the 15:15 shipment_marts snapshot was not stale for the 15:10-15:30 gap.

Playbooks used: gcp_service, api_dependency, infra_config_change, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > anomalous points (robust z\>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > 2026-12-14T13:02:35Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:00:00Z', 'limit': 30})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
  > 2026-12-14T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=10 published=10 cursor_lag_s=0
  > 2026-12-14T16:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=14 published=14 cursor_lag_s=0
- **E10** (search_logs {'component': 'scan-stream', 'start': '2026-12-14T14:00:00Z', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:10:00Z 0.00
- **E16** (repo_read_file {'path': 'dataflow/scan_stream.yaml'})
  > max_num_workers: 10
- **E17** (repo_log {'path': 'dataflow/scan_stream.yaml', 'limit': 10})
  > Date: 2026-11-01T16:25:00+00:00
- **E19** (list_pipeline_runs {'start': '2026-12-14T14:00:00Z', 'limit': 30})
  > start=2026-12-14T15:15:31Z | end=2026-12-14T15:19:20Z | dag_id=shipment_marts | task_id=stg_scans | run_id=scheduled__2026-12-14T15:15:00Z | try_number=1 | state=success
  > shipment_marts.dq_checks success: 2
- **E20** (query_warehouse {'sql': "SELECT DATE_TRUNC('minute', ingest_ts) AS m, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:50:00' AND '2026-12-14 15:50:00' GROUP BY 1 ORDER BY 1", 'max_rows': 80})
  > 2026-12-14 15:09:00 | 3
2026-12-14 15:30:00 | 13
  > 2026-12-14 15:30:00 | 13
- **E21** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T14:30:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-14T15:10:00Z value=13.00; last at 2026-12-14T15:25:00Z value=47.00; peak=47.00
  > 2026-12-14T15:25:00Z 47.00
  > 2026-12-14T15:30:00Z 0.00
  > first at 2026-12-14T15:10:00Z value=13.00
  > first at 2026-12-14T15:10:00Z value=13.00; last at 2026-12-14T15:25:00Z value=47.00; peak=47.00
  > last at 2026-12-14T15:25:00Z value=47.00; peak=47.00

## Usage
LLM calls: 7, input tokens: 101951, output tokens: 7711, tool calls: 21 (triage 8), wall time: 32.5s.
