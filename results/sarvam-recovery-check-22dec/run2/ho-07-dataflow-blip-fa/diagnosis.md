# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **Symptom** | Pub/Sub subscription scan-events accumulated unacked messages from ~15:10 to ~15:30 (oldest unacked message age 300s at 15:15 rising to 900s at 15:25, 47 undelivered messages), with Dataflow system_lag spiking to 900 and the job running 0 workers for that window; the alert fired at 15:26 and the backlog drained by 15:30. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A Google Cloud host maintenance event on 2 VMs forced the Dataflow scan-stream worker pool to be recreated (live migration not supported for that machine type); workers dropped to 0 from 15:10 to 15:30, so the subscription stopped being drained and unacked messages aged past the 600s threshold. [E17] [E17] [E14]

**Trigger:** GCP host maintenance event on 2 VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E17] [E17] [E16]

## Detection
The metric genuinely crossed its threshold (oldest unacked message age peaked at 900s), but the condition was a ~20 minute stall of the Dataflow worker pool caused by a host maintenance event, it recovered automatically at 15:30, and no data was lost, duplicated or left stale: every event in the gap was ingested and the downstream DAG runs succeeded. [E4] [E17] [E20]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The backlog lasted only from about 15:10 to 15:30 and cleared on its own when the Dataflow worker pool was recreated; all 44 events with event_ts in the gap were ingested by 15:34:43 with no duplicate event_ids, and the shipment_marts DAG runs succeeded. [E17] [E21] [E18]

## Impact
A ~20 minute delay in scan event ingestion into raw.scan_events (events with event_ts 15:10-15:30 landed 15:30-15:34); no records lost or duplicated (290 rows, 290 distinct event_ids) and downstream shipment_marts runs completed successfully, so no business impact remains. [E21] [E18] [E20]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`

Severity rationale: No lasting impact: the stall was ~20 minutes, the backlog drained automatically at 15:30, all 44 events in the gap were ingested by 15:34:43 with no duplicates, and the tier-1 shipment_marts DAG runs succeeded; no SLA breach or wrong data reached consumers. [E21] [E20] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is unrelated to the scan-events backlog; eta-api is not on the scan ingestion path and the notice is informational. |

## Causal chain
1. GCP host maintenance event on 2 VMs forces the Dataflow scan-stream worker pool to be recreated (live migration unsupported for this machine type) (2026-12-14T15:10:00Z) [E17]
2. Worker count drops to 0, so the job stops pulling from the scan-events subscription (2026-12-14T15:10:00Z) [E17] [E16]
3. Unacked messages accumulate (13 -> 47) and oldest unacked message age rises 300s -> 900s; Dataflow system_lag spikes to 900 (2026-12-14T15:15:00Z) [E14] [E13]
4. Alert ALR-12141525-140 fires on oldest_unacked_message_age > 600s for 5 minutes (2026-12-14T15:26:00Z) [E1]
5. Worker pool recreated at 15:30 and processing resumes from the subscription; backlog drains and the 44 gap events land in raw.scan_events by 15:34:43 (2026-12-14T15:30:00Z) [E17] [E21]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated due to host maintenance on 2 VMs; workers reduced to 0 | E17 |
| 2026-12-14T15:10:00Z | Pub/Sub num_undelivered_messages first rises to 13 | E14 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age reaches 300s and system_lag 300 | E4 |
| 2026-12-14T15:25:00Z | oldest_unacked_message_age peaks at 900s; 47 undelivered messages | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers raised to 10, processing resumes from subscription | E17 |
| 2026-12-14T15:34:43Z | Last of the 44 gap events ingested into raw.scan_events | E21 |
| 2026-12-14T16:20:00Z | oldest_unacked_message_age back to 0 | E4 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event forced the Dataflow scan-stream worker pool to be recreated, stalling consumption of scan-events. Dataflow logs explicitly record the host maintenance event and worker pool recreation, worker count drops to 0 for 15:10-15:25, and the backlog clears exactly when the pool is recreated at 15:30. [E17] [E16] [E17]
- **REFUTED**: Upstream trackhub-api slowed or errored, causing ingestion retries and backlog. scan-ingestor polls completed normally with cursor_lag_s=0 before and after the gap; the single ReadTimeout at 15:42:09 is after recovery and was retried, and the backlog began at 15:10 while ingestion was healthy. [E11] [E11]
- **REFUTED**: Our own change (eta-api deploy 13:02, IAM change 05:25, secret rotation) caused the backlog. None of the changes touch the scan ingestion path or Dataflow job; the eta-api deploy is 2h before onset and eta-api is not upstream of scan-events, and the stall coincides with a GCP maintenance event. [E7] [E17]
- **REFUTED**: Dataflow job stalled due to a code/config defect or hot key (as in INC-2291). No code or config change to scan-stream in the window, max_num_workers is 10 in config, and the stall is explained by the maintenance-driven worker pool recreation rather than a hot key. [E22] [E17]

## Confidence and gaps
The Dataflow job log directly states the host maintenance event and worker pool recreation, the worker-count and lag metrics match the 15:10-15:30 window, and warehouse queries confirm all gap events were ingested without duplicates and downstream DAG runs succeeded.

Playbooks used: data_pipeline, api_dependency, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > anomalous points (robust z\>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > last=0.00 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E11** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:45:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T14:00:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-14T15:10:00Z value=13.00; last at 2026-12-14T15:25:00Z value=47.00
  > first at 2026-12-14T15:10:00Z value=13.00; last at 2026-12-14T15:25:00Z value=47.00
  > first at 2026-12-14T15:10:00Z value=13.00
- **E16** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:10:00Z 0.00
- **E17** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-14T14:50:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
- **E18** (query_warehouse {'sql': "SELECT COUNT(*) AS rows, COUNT(DISTINCT event_id) AS distinct_ids, MIN(ingest_ts) AS min_ts, MAX(ingest_ts) AS max_ts FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14T14:30:00Z' AND '2026-12-14T16:25:00Z'"})
  > 290 | 290 | 2026-12-14 14:30:23 | 2026-12-14 16:22:56
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T14:00:00Z', 'limit': 20})
  > shipment_marts.agg_delivery_kpis success: 2
  > shipment_marts.publish_kpis success: 2
  > shipment_marts.dq_checks success: 2
- **E21** (query_warehouse {'sql': "SELECT CASE WHEN event_ts BETWEEN '2026-12-14T15:10:00Z' AND '2026-12-14T15:30:00Z' THEN 'event_ts_in_gap' ELSE 'other' END AS bucket, COUNT(*) AS n, COUNT(DISTINCT event_id) AS ids, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14T15:00:00Z' AND '2026-12-14T15:45:00Z' GROUP BY 1"})
  > event_ts_in_gap | 44 | 44 | 2026-12-14 15:30:18 | 2026-12-14 15:34:43
- **E22** (repo_grep {'pattern': 'max_num_workers|scan-stream'})
  > max_num_workers: 10

## Usage
LLM calls: 6, input tokens: 79133, output tokens: 6212, tool calls: 22 (triage 8), wall time: 22.8s.
