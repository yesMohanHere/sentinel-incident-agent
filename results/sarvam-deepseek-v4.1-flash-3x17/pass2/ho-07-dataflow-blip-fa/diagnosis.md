# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV4 |
| **Symptom** | Pub/Sub subscription scan-events-dataflow stopped being drained: oldest_unacked_message_age rose 300 -> 600 -> 900 s between 15:15 and 15:25 and the alert fired at 15:26; Dataflow system_lag and raw.scan_events freshness rose in lockstep and no rows were written to raw.scan_events between the 15:05 and 15:30 five-minute buckets. Everything returned to baseline by 15:30. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A GCP host maintenance event on 2 VMs forced the Dataflow job scan-stream to recreate its worker pool (live migration is not supported for its n2-standard-4 machine type). During the recreation the job had 0 workers from 15:10 to 15:25, so it stopped acknowledging scan-events-dataflow and the subscription backlog aged to 900 s; the pool was recreated and processing resumed from the subscription at 15:30. [E10] [E19] [E10]

**Trigger:** GCP host maintenance event on 2 VMs (live migration not supported for machine type n2-standard-4)

**Failure observed directly:** [E10] [E13] [E10]

## Detection
The alerting metric genuinely crossed its threshold: oldest unacked message age on pubsub/scan-events reached 900 s at 15:25, and the same stall is independently visible as Dataflow system_lag (900 s), raw.scan_events freshness (15.4 min) and a complete absence of ingested rows between the 15:05 and 15:30 buckets. The cause was an unplanned GCP host maintenance event that forced a worker-pool recreation, not announced/scheduled behaviour, and the backlog only cleared after the pool came back at 15:30. [E4] [E10] [E17]

## Impact
About 20 minutes of staleness on the tier-1 raw.scan_events table (freshness peak 15.4 min) and a corresponding delay for downstream composer/shipment_marts; the backlog was fully consumed at 15:30 with no rows lost and no DLQ growth seen. If the worker pool had not been recreated automatically, the backlog would have kept growing and the mart would have gone stale beyond SLA. [E18] [E17] [E3]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion was stalled for roughly 20 minutes (15:10-15:30) with raw.scan_events freshness peaking at 15.4 min, but the job resumed automatically, the backlog drained in a single burst at 15:30, and freshness and unacked age were back to 0 for the rest of the window with no data loss or DLQ growth observed. Self-healed, contained impact. [E10] [E18] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days to expiry, automatic renewal, P4) fired 46 min earlier and is unrelated to the Dataflow worker-pool stall; the eta-api deploy at 13:02 and its slow-BigQuery warning are a different component and time. |

## Causal chain
1. GCP host maintenance event hits 2 VMs hosting scan-stream workers; live migration is not supported for the machine type, so the worker pool must be recreated. (2026-12-14T15:10:00Z) [E10]
2. Worker count drops to 0 and stays there for the next ~20 minutes, so the job stops pulling/acking from scan-events-dataflow. (2026-12-14T15:10:00Z) [E13] [E13]
3. Unacked messages accumulate: oldest_unacked_message_age and Dataflow system_lag both climb 300 -> 600 -> 900 s, and raw.scan_events freshness climbs to 15.4 min with no rows written in the 15:10-15:25 buckets. (2026-12-14T15:15:00Z) [E4] [E14] [E18]
4. The backlog-age condition (>600 s for 5 min) is met and the alert fires. (2026-12-14T15:26:00Z) [E1]
5. Worker pool is recreated, workers scale to 10 and processing resumes from the Pub/Sub subscription; the backlog drains in one burst and freshness/lag return to baseline. (2026-12-14T15:30:00Z) [E10] [E17] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:05:00Z | Last normal ingest bucket before the stall (21 rows in raw.scan_events); Dataflow autoscales to 4 workers. | E17 |
| 2026-12-14T15:10:00Z | Dataflow logs the host maintenance event and worker-pool recreation; worker count drops to 0. | E10 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age first becomes anomalous at 300 s; system_lag and freshness rise in parallel. | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900 s; raw.scan_events freshness peaks at 15.4 min; no rows ingested in the 15:10-15:25 buckets. | E18 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires on the scan-events subscription backlog age. | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers raised to 10, processing resumes from the subscription and the backlog drains (57 rows). | E10 |
| 2026-12-14T15:30:00Z | Freshness and unacked age return to 0 and stay at baseline through 16:20. | E18 |

## Hypotheses considered
- **REFUTED**: Upstream vendor ext/trackhub-api degraded, stalling cloudrun/scan-ingestor and causing the Pub/Sub backlog.. scan-ingestor polls succeeded with cursor_lag_s=0 at 15:00 and 15:30 and published normally; the only trackhub warning is a single transient ReadTimeout at 15:42, after recovery, and no vendor status-page incident exists. [E9] [E9] [E8]
- **SUPPORTED**: A GCP host maintenance event forced the Dataflow worker pool to be recreated, leaving scan-stream with 0 workers and stalling consumption of scan-events-dataflow.. The Dataflow log names the host maintenance event and the worker-pool recreation at 15:10; current_num_workers is 0 from 15:10 to 15:25 and 10 at 15:30; system_lag, oldest_unacked_message_age and table freshness all peak at 15:25 and return to baseline at 15:30, and no rows land in raw.scan_events in between. [E10] [E13] [E14]
- **REFUTED**: One of our own changes (deploy, terraform, IAM) broke the pipeline.. The only changes in the window are an unrelated eta-api revision at 13:02 and a mart dataViewer grant at 05:25; dataflow/scan_stream.yaml has no commits in 14 days and still declares min_num_workers 2 / max_num_workers 10. [E7] [E20] [E19]
- **SUPPORTED**: Transient blip that self-recovered with no lasting data impact.. The stall lasted ~20 minutes, the backlog drained in one burst at 15:30, and freshness and unacked age were 0 for the rest of the window; no failed pipeline runs and no DLQ growth were observed. [E17] [E18] [E6]

## Confidence and gaps
The platform log names the host maintenance event and worker-pool recreation at 15:10, and four independent signals (worker count 0, system_lag 900 s, oldest_unacked_message_age 900 s, freshness 15.4 min plus a missing 15:10-15:25 ingest bucket) align to the minute and all recover at 15:30. Our changes and the vendor are excluded by direct evidence. Residual uncertainty is only about downstream mart SLA impact and whether other regional workloads saw the same maintenance event. Not verified: whether composer/shipment_marts breached any SLA, and whether other workloads in the region saw the same host maintenance event.

Missing evidence:
- No composer/shipment_marts run history or SLA measurement was retrieved, so downstream SLA breach cannot be confirmed or excluded.
- No regional GCP maintenance notice or other-workload telemetry was available to confirm the host maintenance event was provider-wide rather than specific to this job.
- DLQ row counts for raw.scan_events_dlq were not queried, so 'no data loss' rests on the backlog draining and freshness returning to 0.

Playbooks used: api_dependency, data_pipeline, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - bq/raw.scan_events (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:45:00Z', 'order': 'oldest', 'limit': 30})
  > 2026-12-14T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=10 published=10 cursor_lag_s=0
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E10** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-14T14:30:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:10:00Z 0.00
  > 2026-12-14T15:25:00Z 0.00
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
- **E17** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL 5 MINUTE, ingest_ts) AS b, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 14:50:00' AND ingest_ts < TIMESTAMP '2026-12-14 15:50:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:05:00 | 21
  > 2026-12-14 15:30:00 | 57
- **E18** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T14:00:00Z'})
  > last at 2026-12-14T15:25:00Z value=15.40; peak=15.40
  > in window: min=0.00 max=15.40 mean=1.09 last=0.00 at 2026-12-14T16:20:00Z
  > 2026-12-14T15:30:00Z 0.00
  > 2026-12-14T15:25:00Z 15.40
  > last=0.00 at 2026-12-14T16:20:00Z
- **E19** (repo_read_file {'path': 'dataflow/scan_stream.yaml'})
  > machine_type: n2-standard-4
  > max_num_workers: 10
- **E20** (repo_log {'path': 'dataflow', 'since': 'now-14d'})
  > (no commits match)

## Usage
LLM calls: 7, input tokens: 91725, output tokens: 7340, tool calls: 20 (triage 8), wall time: 30.9s.
