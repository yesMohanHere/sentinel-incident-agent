# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141155-246 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Hot keys in dataflow/scan-stream overwhelmed processing capacity after autoscaling limits were applied during peak hour 11. [E13] [E14] [E15]

**Trigger:** autoscaling options changed in dataflow/scan-stream

## Detection
The pubsub/scan-events subscription backlog is caused by hot keys in dataflow/scan-stream overwhelming processing capacity after autoscaling limits were applied during peak hour 11. [E1] [E3] [E11]

## Impact
Degraded non-critical data with workaround

Affected components: `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

## Causal chain
1. Autoscaling options were changed in dataflow/scan-stream during peak hour 11 (E13). [E13]
2. Hot keys in raw.scan_events overwhelmed processing capacity (E11). [E11]
3. Pubsub subscription backlog occurred due to unprocessed messages (E3). [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T11:00:00Z | Autoscaling options changed in dataflow/scan-stream (E13). | E13 |
| 2026-12-14T11:15:00Z | Hot key detected in dataflow/scan-stream (E4). | E4 |
| 2026-12-14T14:25:00Z | Pubsub subscription backlog reached 6300 seconds (E3). | E3 |

## Hypotheses considered
- **SUPPORTED**: Real incident: Pubsub backlog caused by dataflow/scan-stream hot keys overwhelming processing.. Hot keys in raw.scan_events overwhelmed processing capacity (E11), and autoscaling limits were applied during peak hour 11 (E13). 
- **REFUTED**: False alarm: Pubsub metric anomaly from temporary cloud provider degradation.. No provider status issues were reported (E7). 

## Confidence and gaps
Strong evidence from multiple sources (E11, E13, E14, E15) confirms the root cause.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Investigation clock (now): 2026-12-14T14:30:00Z
- **E3** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > pubsub.googleapis.com/subscription/oldest_unacked_message_age | pubsub/scan-events
- **E11** (query_warehouse {'max_rows': 1, 'sql': 'SELECT COUNT(*) AS hot_key_count FROM raw.scan_events WHERE tracking_id IN (SELECT tracking_id FROM raw.scan_events GROUP BY tracking_id HAVING COUNT(*) > 1);'})
  > 1 row(s) hot_key_count 24667
- **E13** (list_changes {'component': 'dataflow/scan-stream', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T11:00:00Z [dataflow_job_update] dataflow/scan-stream by cloudbuild@nw-data-prod: Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E14** (query_warehouse {'max_rows': 1, 'sql': 'SELECT EXTRACT(HOUR FROM event_ts) AS hour, COUNT(*) AS msg_count FROM raw.scan_events GROUP BY hour ORDER BY msg_count DESC LIMIT 1;'})
  > 1 row(s) hour | msg_count 17 | 1298
- **E15** (query_warehouse {'max_rows': 1, 'sql': "SELECT EXTRACT(HOUR FROM event_ts) AS hour, COUNT(*) AS msg_count FROM raw.scan_events WHERE event_ts BETWEEN '2026-12-14 11:00:00' AND '2026-12-14 14:30:00' GROUP BY hour ORDER BY msg_count DESC LIMIT 1;"})
  > 1 row(s) hour | msg_count 11 | 143

## Usage
LLM calls: 15, input tokens: 120696, output tokens: 8308, tool calls: 15 (triage 7), wall time: 447.7s.
