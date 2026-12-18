# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-095 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV4 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A GCP host maintenance event on 2 VMs forced the Dataflow job scan-stream to recreate its worker pool at 15:10Z; the pool dropped to 0 workers and no messages were consumed from the scan-events-dataflow subscription for ~20 minutes, so unacked message age and system lag climbed to 900s. The pool was recreated and processing resumed from the subscription at 15:30Z. [E8] [E8] [E8]

**Trigger:** GCP host maintenance event on 2 VMs (live migration not supported for this machine type) at 2026-12-14T15:10:00Z

## Detection
The alerting metric genuinely crossed its threshold: oldest_unacked_message_age rose from a 0.00 baseline to 300s at 15:15, 600s at 15:20 and 900s at 15:25, and Dataflow system_lag mirrored it exactly. The cause was a ~20-minute total stop of the only consumer (worker pool recreated for a host maintenance event, 0 workers from 15:10 to 15:30), which delayed tier-1 scan events and left a visible ingest gap in raw.scan_events. It self-healed at 15:30 with no data loss, so severity is SEV4 rather than NONE. [E3] [E8] [E14]

## Impact
Scan events ingested between ~15:10 and 15:30Z were delayed by up to ~25 minutes (events with event_ts as early as 15:05 landed at 15:30-15:34). No data loss, no duplicates, no failed DAG runs; the 15:15 shipment_marts run completed on time and the 16:15 run picked up the delayed events. Had the worker pool not recovered, raw.scan_events and mart.fct_shipments would have gone stale beyond the 30-minute freshness threshold.

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 streaming path (pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events -> shipment_marts) was fully stalled for ~20 minutes, delaying scan events, but the job resumed automatically at 15:30, the backlog drained within ~4 minutes, no events were lost or duplicated (per-minute count(*) == count(DISTINCT event_id)), all DQ checks passed at 15:28 and 16:28, and the 15:15 and 16:15 shipment_marts runs succeeded. Self-healed with no ongoing impact.

## Causal chain
1. GCP host maintenance event on 2 VMs forces Dataflow to recreate the scan-stream worker pool; autoscaler drops the pool to 0 workers at 15:10Z (2026-12-14T15:10:00Z) [E8] [E8]
2. With no consumers, messages accumulate unacked on subscription scan-events-dataflow and raw.scan_events ingest stops (last pre-gap minute 15:09, next 15:30) (2026-12-14T15:10:00Z) [E14] [E2]
3. oldest_unacked_message_age and Dataflow system_lag climb 300s -> 600s -> 900s between 15:15 and 15:25 (2026-12-14T15:15:00Z) [E3] [E10]
4. Alert ALR-12141525-095 fires at 15:26Z (value > 600s for 5 minutes, observed 900.0) (2026-12-14T15:26:00Z) [E1] [E1]
5. Worker pool recreated at 15:30Z, job scales to 10 workers and resumes from the subscription; backlog drains and delayed events land in raw.scan_events at 15:30-15:34 (2026-12-14T15:30:00Z) [E8] [E14]
6. Metrics return to baseline (0.00 / ~17s) and downstream DQ checks pass at 15:28 and 16:28 (2026-12-14T16:20:00Z) [E3] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated for host maintenance on 2 VMs; autoscaler reduces workers to 0 | E8 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age first anomalous point at 300s; system_lag 300s | E3 |
| 2026-12-14T15:25:00Z | Backlog age and system_lag peak at 900s | E10 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-095 fires (observed_value 900.0) | E1 |
| 2026-12-14T15:28:18Z | shipment_marts 15:15 run completes; DQ checks PASS (freshness_scans 18.7s) | E19 |
| 2026-12-14T15:30:00Z | Worker pool recreated, job scales to 10 workers and resumes from Pub/Sub subscription; catch-up burst of delayed events lands in raw.scan_events | E8 |
| 2026-12-14T15:42:09Z | Single transient trackhub-api ReadTimeout retry in scan-ingestor (after recovery, unrelated) | E4 |
| 2026-12-14T16:20:00Z | Backlog age back to 0.00 and system_lag 17.32s; 16:15 shipment_marts run succeeded with all DQ checks PASS | E3 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event forced the scan-stream worker pool to be recreated, leaving 0 workers for ~20 minutes and stalling consumption from the subscription. The job log explicitly records the host maintenance event and worker pool recreation at 15:10, the drop to 0 workers, and resumption from the subscription at 15:30; the raw.scan_events ingest gap (15:10-15:30) and the lag curve match that window exactly. [E8] [E8] [E14]
- **REFUTED**: An upstream producer burst or trackhub-api slowness caused a volume spike that overwhelmed the consumer. Ingest volume before the gap was normal (1-5 events/minute), the only trackhub-api warning is a single ReadTimeout retry at 15:42 (after recovery), and the backlog appeared while the consumer had zero workers rather than while it was saturated. [E14] [E4]
- **REFUTED**: A config or deploy change to scan-stream (e.g. max_num_workers set to 0) caused the stall. There are no change/audit events for scan-stream since 2026-12-10, the repo config still declares max_num_workers: 10, and the only recent changes are unrelated (looker secret rotation, a BigQuery dataViewer grant, an eta-api deploy). [E12] [E11]
- **REFUTED**: False alarm / monitoring artefact with no real data impact. The metric breach was real and accompanied by a genuine ~20-minute ingest gap in raw.scan_events and a matching Dataflow system_lag spike; the alert reflected a real consumer outage, even though it self-healed. [E10] [E14]

## Confidence and gaps
The mechanism is directly evidenced: the Dataflow job log names the host maintenance event, the drop to 0 workers and the resumption from the subscription, and the Pub/Sub backlog metric, Dataflow system_lag and the raw.scan_events ingest gap all align to the same 15:10-15:30 window. Competing causes (upstream burst, config change, false alarm) are refuted by volume data, absence of change events and the repo config. Residual uncertainty is only about the odd 'capped by max_num_workers=0' wording in the log line, which contradicts the declared max_num_workers: 10.

Missing evidence:
- Dataflow job description / autoscaler state at 15:10Z to explain why the log line reads 'capped by max_num_workers=0' while dataflow/scan_stream.yaml declares max_num_workers: 10 (would confirm it was a transient state during pool recreation rather than a real cap).
- GCP maintenance event record (project-level maintenance window / VM host event) for the two affected VMs, to confirm the maintenance was provider-initiated and not a scheduled in-place upgrade we triggered.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value > 600 seconds for 5 minutes"
  > "observed_value": 900.0
- **E2** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > Topic + subscription scan-events-dataflow
- **E3** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > anomalous points (robust z>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > in window: min=0.00 max=900.00 mean=21.69 last=0.00 at 2026-12-14T16:20:00Z
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E8** (search_logs {'component': 'scan-stream', 'start': '2026-12-14T14:50:00Z', 'end': '2026-12-14T16:00:00Z', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type)
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
- **E10** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
  > anomalous points (robust z>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
- **E11** (repo_grep {'pattern': 'max_num_workers'})
  > HEAD:dataflow/scan_stream.yaml:10:  max_num_workers: 10
- **E12** (list_changes {'component': 'scan-stream', 'start': '2026-12-10T00:00:00Z'})
  > 0 change/audit events in [2026-12-10T00:00:00Z, 2026-12-14T16:25:00Z]:
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_ids, min(event_ts) AS min_evt, max(event_ts) AS max_evt FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:40:00' AND '2026-12-14 16:25:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:30:00 | 13 | 13 | 2026-12-14 15:07:03 | 2026-12-14 15:29:28
  > 2026-12-14 15:09:00 | 3 | 3 | 2026-12-14 15:00:38 | 2026-12-14 15:02:39
- **E19** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-14 16:28:13 | freshness_scans | raw.scan_events | PASS | 8.4 | 30.0

## Usage
LLM calls: 8, input tokens: 106074, output tokens: 7659, tool calls: 19 (triage 7), wall time: 34.2s.
