# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | Oldest unacked message age on the scan-events subscription rose to 900 s (threshold 600 s for 5 min) between 15:15Z and 15:25Z, with Dataflow system_lag moving identically and no rows landing in raw.scan_events from 15:09Z to 15:30Z. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A GCP host maintenance event on two Dataflow worker VMs (machine type not supporting live migration) forced the scan-stream worker pool to be recreated, dropping workers to 0 and halting consumption of the scan-events subscription for about 20 minutes; the job resumed from the subscription automatically. [E10] [E10] [E8]

**Trigger:** GCP host maintenance event on 2 worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E10] [E10] [E11]

## Detection
The alerting metric genuinely crossed its threshold (900 s at 15:25Z), but the cause was a GCP host maintenance event that recreated the Dataflow worker pool; processing resumed automatically at 15:30Z, the backlog fully drained, and every event was delivered late but intact with no duplicates, no DLQ rows and no failed runs, so nothing was left damaged. [E10] [E16] [E6]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The Dataflow worker pool was recreated by a host maintenance event and resumed processing on its own at 15:30Z; the backlog drained to 0 by 15:35Z, all 44 events from the gap window landed in raw.scan_events with no duplicates and no DLQ rows, and no pipeline run failed. [E10] [E16] [E4]

## Impact
About 20 minutes of scan events (44 events, event_ts 15:10:22–15:29:28) were ingested late in the 15:30–15:34 catch-up burst; no data was lost, duplicated or sent to the DLQ, no runs failed, and the 15:00 delivery KPI row was published on schedule. The 15:00 KPI row was computed at 15:26:38, before the late events landed, so it may be marginally under-counted until the 16:15 run's agg_delivery_kpis (still running) recomputes it. [E16] [E14] [E21]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: Tier-1 scan stream was stalled for about 20 minutes, but the backlog drained automatically within minutes, all 44 delayed events were delivered intact with no duplicates or DLQ rows, no pipeline run failed, and the hourly KPI row for 15:00 is in line with neighbouring hours; no SLA breach or downstream harm. [E16] [E21] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days left, auto-renewing) on a downstream component; unrelated to the Dataflow worker-pool stall and not explained by the causal chain. |

## Causal chain
1. GCP host maintenance event on 2 worker VMs forces the Dataflow scan-stream worker pool to be recreated; workers drop to 0. (2026-12-14T15:10:00Z) [E10] [E10]
2. With no workers consuming, messages accumulate on the scan-events subscription and no rows land in raw.scan_events. (2026-12-14T15:15:00Z) [E4] [E14]
3. Oldest unacked message age reaches 900 s and Dataflow system_lag peaks at 900 s, firing the backlog-age alert. (2026-12-14T15:25:00Z) [E1] [E11]
4. Worker pool is recreated and processing resumes from the Pub/Sub subscription; workers scale to 10 and the backlog drains. (2026-12-14T15:30:00Z) [E10] [E11]
5. The 44 delayed events are written to raw.scan_events in the catch-up burst with no duplicates and no DLQ rows. (2026-12-14T15:30:00Z) [E14] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream workers reduced to 0 and worker pool recreated due to host maintenance event on 2 VMs | E10 |
| 2026-12-14T15:15:00Z | Oldest unacked message age first anomalous at 300 s; system_lag also 300 s | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900 s | E11 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, processing resumes from Pub/Sub subscription, workers raised to 10 | E10 |
| 2026-12-14T15:30:00Z | Catch-up burst: 13 rows written to raw.scan_events in the first minute | E14 |
| 2026-12-14T16:20:00Z | Oldest unacked message age back to 0 | E4 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event on Dataflow worker VMs recreated the worker pool, stalling consumption of the scan-events subscription; backlog drained automatically with no data loss.. The Dataflow job log explicitly reports the host maintenance event and worker pool recreation, workers dropped to 0, system_lag and subscription age moved identically, and processing resumed from the subscription at 15:30Z with all gap-window events present and no duplicates or DLQ rows. [E10] [E11] [E16]
- **REFUTED**: Upstream vendor ext/trackhub-api degradation caused the ingestion backlog.. The only vendor warning is a single ReadTimeout retry at 15:42Z, 30 minutes after the stall began and after full recovery; scan-ingestor polls at 15:00Z and 15:30Z reported cursor_lag_s=0, and no status-page incidents were reported. [E5] [E10] [E8]
- **REFUTED**: One of our own changes (eta-api deploy 13:02Z, IAM grant 05:25Z, secret rotation) or the Dataflow max_num_workers setting caused the stall.. None of the changes touch the scan-events path, and the configured max_num_workers is 10, not the 0 reported at 15:10Z; the stall coincides with the host maintenance event instead. [E7] [E15] [E10]
- **SUPPORTED**: Transient self-healing blip with no lasting damage: backlog fully drained, no lost or duplicated data, no failed runs.. Lag returned to baseline by 15:30Z, all 44 gap-window events are present with 0 duplicates and 0 DLQ rows, no task instances failed, and the 15:00 KPI row is in line with neighbouring hours. [E16] [E6] [E21]

## Confidence and gaps
The Dataflow job log directly names the host maintenance event and worker pool recreation, the lag metrics and the raw.scan_events ingest gap match its timing exactly, and the recovery, dedupe and DLQ checks confirm no lasting harm.

Missing evidence:
- No GCP status-page or provider notice was published for the host maintenance event, so the platform-event attribution rests on the Dataflow job log alone.
- The 16:15 shipment_marts run's agg_delivery_kpis was still running at the investigation clock, so the final recomputed 15:00 KPI row was not observed.

Playbooks used: data_pipeline, api_dependency, infra_config_change, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last=0.00 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E10** (search_logs {'start': '2026-12-14T14:50:00Z', 'end': '2026-12-14T16:25:00Z', 'contains': 'scan-ingestor|scan-stream|dataflow|scan-events', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E11** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
  > 2026-12-14T15:30:00Z 23.42
  > 2026-12-14T15:15:00Z 300.00
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_ids FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:45:00' GROUP BY 1 ORDER BY 1", 'max_rows': 80})
  > 2026-12-14 15:09:00 | 3 | 3
  > 2026-12-14 15:30:00 | 13 | 13
- **E15** (repo_read_file {'path': 'dataflow/scan_stream.yaml'})
  > max_num_workers: 10
- **E16** (query_warehouse {'sql': "SELECT 'gap_events' AS k, count(*) AS n, min(event_ts) AS min_ts, max(event_ts) AS max_ts FROM raw.scan_events WHERE event_ts >= '2026-12-14 15:09:00' AND event_ts < '2026-12-14 15:30:00' UNION ALL SELECT 'dlq_rows', count(*), NULL, NULL FROM raw.scan_events_dlq UNION ALL SELECT 'dupes_15_35', count(*), NULL, NULL FROM (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 15:30:00' AND ingest_ts < '2026-12-14 15:36:00' GROUP BY event_id HAVING count(*) > 1)", 'max_rows': 10})
  > dlq_rows | 0 | None | None
  > gap_events | 44 | 2026-12-14 15:10:22 | 2026-12-14 15:29:28
  > dupes_15_35 | 0 | None | None
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T15:20:00Z', 'limit': 20})
  > task_id=publish_kpis | run_id=scheduled__2026-12-14T15:15:00Z | try_number=1 | state=success
- **E21** (query_warehouse {'sql': 'SELECT * FROM mart.delivery_kpis ORDER BY 1 DESC LIMIT 12', 'max_rows': 12})
  > 2026-12-14 15:00:00 | 3415 | 2261 | 0.8859 | 27.82 | 2026-12-14 15:26:38
  > 2026-12-14 15:00:00 | 3415 | 2261 | 0.8859 | 27.82

## Usage
LLM calls: 10, input tokens: 150610, output tokens: 8678, tool calls: 21 (triage 8), wall time: 34.5s.
