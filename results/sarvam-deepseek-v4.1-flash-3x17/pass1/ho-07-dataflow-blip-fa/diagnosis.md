# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV4 |
| **Symptom** | Pub/Sub subscription scan-events accumulated unacked messages from ~15:10Z to ~15:30Z: oldest_unacked_message_age peaked at 900s, num_undelivered_messages rose to 47, Dataflow system_lag hit 900s and raw.scan_events freshness reached 15.4 minutes. All metrics returned to baseline by 15:30Z. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A Google Cloud host maintenance event forced the Dataflow streaming job scan-stream to recreate its worker pool; the job dropped to 0 workers from 15:10Z to 15:30Z, so it stopped pulling from the scan-events subscription while scan-ingestor kept publishing normally, and the unacked backlog aged past the 10-minute threshold. [E16] [E15] [E16]

**Trigger:** GCP host maintenance event on 2 VMs requiring worker pool recreation (live migration not supported for this machine type)

**Failure observed directly:** [E16] [E15] [E16]

## Detection
The alerting metric genuinely crossed its threshold: oldest unacked message age reached 900s at 15:25Z, corroborated independently by Dataflow system_lag (900s), num_undelivered_messages (47) and raw.scan_events freshness (15.4 min). The cause was a real 20-minute halt of the stream consumer, not a monitoring artefact; it self-recovered at 15:30Z with no data loss, so impact was transient but real. [E4] [E12] [E19]

## Impact
Approx. 20 minutes of scan events were delayed in reaching raw.scan_events (freshness peaked at 15.4 min); the backlog of 47 messages was processed after 15:30Z, no rows were diverted to the DLQ and no data gap remains. Downstream composer/shipment_marts saw stale data only for that window. [E13] [E21] [E22]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion path was stalled for approx. 20 minutes (15:10Z-15:30Z), delaying raw.scan_events freshness to 15.4 min and breaching the 10-min backlog threshold, but the job resumed automatically, the backlog drained within the same 5-minute bucket, no rows were lost (no DLQ rows, no gap in ingest_ts after catch-up) and no downstream failure occurred. Transient, self-healed, no lasting impact. [E16] [E22] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is unrelated to the Pub/Sub/Dataflow backlog; eta-api is a downstream component and the notice is informational P4. |

## Causal chain
1. GCP host maintenance event on 2 VMs forces Dataflow to recreate the scan-stream worker pool (live migration unsupported for this machine type). (2026-12-14T15:10:00Z) [E16]
2. Worker count falls to 0, so the job stops consuming from the scan-events subscription. (2026-12-14T15:10:00Z) [E15] [E16]
3. scan-ingestor keeps publishing normally (cursor lag 0, published volume in baseline range), so messages pile up unacked on the subscription. (2026-12-14T15:10:00Z) [E14] [E11] [E13]
4. Backlog age and Dataflow system_lag climb to 900s and raw.scan_events freshness to 15.4 min, firing the alert. (2026-12-14T15:25:00Z) [E4] [E12] [E19]
5. Worker pool is recreated at 15:30Z, workers scale up to 10 and the job resumes from the subscription, draining the backlog with no DLQ rows. (2026-12-14T15:30:00Z) [E16] [E16] [E22]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:05:00Z | scan-stream autoscaling raises workers to 4; normal operation | E16 |
| 2026-12-14T15:10:00Z | Host maintenance event on 2 VMs; worker pool recreated, workers drop to 0 | E16 |
| 2026-12-14T15:10:00Z | num_undelivered_messages starts rising (13) and raw.scan_events freshness begins to climb | E13 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age and system_lag reach 300s | E4 |
| 2026-12-14T15:25:00Z | Backlog peaks: oldest unacked age 900s, 47 undelivered messages, freshness 15.4 min | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires (value > 600s for 5 minutes) | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers raised to 10, processing resumes from the subscription | E16 |
| 2026-12-14T15:30:00Z | Backlog drained: undelivered messages back to 0, freshness back to 0, rows land in raw.scan_events | E13 |

## Hypotheses considered
- **SUPPORTED**: Dataflow job scan-stream (the subscription consumer) stalled or restarted, so messages accumulated unacked while the producer kept publishing normally.. Worker count dropped to 0 at 15:10Z with an explicit worker-pool recreation message and resumed at 15:30Z; system_lag, backlog age and freshness all moved in lockstep while ingestor cursor lag stayed 0 and published volume stayed in baseline range. [E16] [E15] [E11]
- **REFUTED**: A capacity/scaling or config change on the Dataflow job or subscription (max_num_workers, quota, scheduler) reduced throughput and caused the backlog.. No change/audit events exist for dataflow/scan-stream since 2026-12-01, and the repo config still sets max_num_workers: 10; the 'capped by max_num_workers=0' line is a consequence of the pool being torn down, not a configured limit. [E17] [E20]
- **SUPPORTED**: A Google Cloud Pub/Sub or Dataflow regional degradation caused delayed delivery/ack (provider-side).. The provider-side host maintenance event on the Dataflow VMs is the direct cause; no status-page incident was published, but the job's own log records the platform event and the job recovered automatically when the pool was recreated. [E16] [E8]
- **REFUTED**: Upstream vendor trackhub-api slowness/timeouts caused an abnormal ingestion pattern that overwhelmed the consumer.. The only vendor warning is a single ReadTimeout retry at 15:42Z, after recovery; ingestor cursor lag stayed 0 and published volume stayed within baseline throughout the stall, so the producer was healthy. [E5] [E14]

## Confidence and gaps
The Dataflow job log explicitly names the host maintenance event and worker-pool recreation at 15:10Z and the resume at 15:30Z, and four independent metrics (backlog age, undelivered messages, system_lag, table freshness) plus the warehouse row counts agree on the same 20-minute stall and full recovery with no DLQ rows. Residual uncertainty is only about why the pool took 20 minutes to recreate and whether the 'capped by max_num_workers=0' line indicates an additional autoscaler quirk.

Missing evidence:
- Dataflow job-level event history / autoscaler decision detail explaining why the worker pool took 20 minutes to recreate and why the log line reports 'capped by max_num_workers=0' while the repo config sets max_num_workers: 10.
- GCP maintenance event record (VM maintenance window) for the two affected VMs, to confirm the platform event independently of the job log.

Playbooks used: data_pipeline, infra_config_change, gcp_service, api_dependency, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > anomalous points (robust z\>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > in window: min=0.00 max=900.00 mean=21.69 last=0.00 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-14T16:20:00Z
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > anomalous points (robust z\>5): 3; first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
- **E13** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T14:00:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-14T15:10:00Z value=13.00; last at 2026-12-14T15:25:00Z value=47.00
  > 2026-12-14T15:25:00Z 47.00
  > 2026-12-14T15:10:00Z 13.00
  > 2026-12-14T15:30:00Z 0.00
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T14:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:10:00Z 0.00
- **E16** (search_logs {'start': '2026-12-14T15:00:00Z', 'end': '2026-12-14T15:40:00Z', 'limit': 30, 'order': 'oldest'})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Autoscaling: raised the number of workers to 4
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Autoscaling: raised the number of workers to 10
- **E17** (list_changes {'component': 'dataflow/scan-stream', 'start': '2026-12-01T00:00:00Z'})
  > 0 change/audit events in [2026-12-01T00:00:00Z, 2026-12-14T16:25:00Z]:
- **E19** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T14:00:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-14T15:10:00Z value=0.4; last at 2026-12-14T15:25:00Z value=15.40
  > in window: min=0.00 max=15.40 mean=1.09 last=0.00 at 2026-12-14T16:20:00Z
  > 2026-12-14T15:30:00Z 0.00
  > last at 2026-12-14T15:25:00Z value=15.40; peak=15.40
- **E20** (repo_grep {'pattern': 'max_num_workers|scan-stream'})
  > max_num_workers: 10
- **E21** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS rows FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:50:00' AND '2026-12-14 16:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:30:00 | 13
- **E22** (get_metric {'metric': 'custom.googleapis.com/table/dlq_rows', 'resource': 'bq/raw.scan_events_dlq', 'start': '2026-12-14T14:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-14T16:20:00Z

## Usage
LLM calls: 6, input tokens: 81337, output tokens: 6633, tool calls: 22 (triage 8), wall time: 22.6s.
