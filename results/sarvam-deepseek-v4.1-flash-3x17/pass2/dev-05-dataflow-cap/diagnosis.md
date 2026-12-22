# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Oldest unacked message age on the scan-events-dataflow subscription rose from a 0s baseline to 6300s (105 min) and was still rising at 14:25Z, with undelivered messages growing to 274 and Dataflow system lag tracking the same curve; raw.scan_events ingestion dropped to ~72 rows/hour and the newest landed event_ts is 12:39:23Z, roughly 1h50m behind now. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s), 2 quote(s) re-aligned to source text |

## Root cause
An in-place Dataflow update at 11:00Z applied commit 162a452 ('finops: cap scan-stream autoscaling (Q4 cost review)'), which changed scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1. The job has run on exactly one worker since then and cannot keep up with normal input, so the scan-events subscription backlog and system lag grow monotonically. [E13] [E7] [E14]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E14] [E14] [E16]

## Detection
The alerting metric left its 24h baseline of 0 at 11:15Z and has climbed monotonically to 6300s by 14:25Z, with the subscription backlog still growing and raw.scan_events still stale at investigation time; the system will not recover on its own because the job is pinned to one worker. [E4] [E18] [E1]

## Impact
Shipment scan events are being ingested at roughly two-thirds of normal rate and are ~1h50m stale; the backlog (274 undelivered messages, oldest 105 min) is still growing linearly, so raw.scan_events and the tier-1 shipment_marts built on it will keep falling further behind until worker capacity is restored. No data loss is evident (messages remain queued), but the staleness window widens continuously. [E18] [E20] [E3]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion path is broken: the scan-events subscription backlog and system lag grow without bound, raw.scan_events is ~1h50m stale and hourly ingest has fallen from ~110 to 72 rows, so the tier-1 composer/shipment_marts downstream is being fed stale data. No self-recovery is possible while the job is capped at one worker, and the stale window widens each minute. [E3] [E20] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600s at 11:41Z and follows the identical curve as the subscription backlog age (both 300s at 11:15Z, 6300s at 14:25Z); it is the downstream symptom of the same worker-capacity reduction. |
| ALR-12141130-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewing, P4) is unrelated to scan-stream capacity and predates the onset by 26 min with no causal link. |

## Causal chain
1. Commit 162a452 changes scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1 worker. (2026-12-14T10:10:00Z) [E13]
2. The change is applied as an in-place update of the streaming job scan-stream, changing its autoscaling options. (2026-12-14T11:00:00Z) [E7]
3. Worker count drops from 2 to 1 and stays pinned at 1 for the rest of the window, while input volume is normal. (2026-12-14T11:00:00Z) [E14] [E15]
4. With one worker the job cannot keep up: undelivered messages on scan-events begin to accumulate from 11:00Z and system lag leaves its ~17s baseline at 11:15Z. (2026-12-14T11:00:00Z) [E18] [E16]
5. Oldest unacked message age crosses 1200s for 10 minutes and the P2 alert fires; backlog and lag continue climbing to 6300s by 14:25Z. (2026-12-14T11:56:00Z) [E1] [E4]
6. raw.scan_events ingest falls to 72 rows/hour and the newest landed event_ts is 12:39:23Z, leaving the tier-1 shipment_marts downstream stale. (2026-12-14T14:00:00Z) [E20] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a452 'finops: cap scan-stream autoscaling (Q4 cost review)' changes min/max workers to 1/1. | E9 |
| 2026-12-14T11:00:00Z | In-place Dataflow job update applies the autoscaling change to scan-stream. | E7 |
| 2026-12-14T11:00:00Z | Worker count drops to 1 and undelivered messages on scan-events start accumulating (2). | E18 |
| 2026-12-14T11:15:00Z | Oldest unacked message age and system lag leave baseline (300s). | E4 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (observed 1200s). | E2 |
| 2026-12-14T11:56:00Z | Triggering alert ALR-12141155-140 fires on oldest unacked message age. | E1 |
| 2026-12-14T14:25:00Z | Backlog age reaches 6300s and undelivered messages 274; still rising. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling at 1 worker reduced capacity below what normal input requires, causing the growing backlog and lag.. The config diff shows max_num_workers 10 -> 1, the job update was applied at 11:00Z, worker count fell 2 -> 1 at exactly 11:00Z and never scaled again, and backlog/lag left baseline immediately after while input volume was normal. [E13] [E14] [E18]
- **REFUTED**: Upstream demand or key skew (scan-ingestor burst or a hot key in GroupByTrackingId) overloaded the job.. ingestor_events_published shows no anomalous points vs baseline, and the hot-key warning also occurred at 08:25Z before the change and is a known pre-existing pattern from INC-2291; demand was flat while only supply changed. [E15] [E5] [E19]
- **REFUTED**: A code regression (e.g. the 10:44Z eta-api deploy) slowed scan-stream processing.. The only deploy in the window is cloudrun/eta-api, which is downstream of scan-events in the topology, not in the ingestion path; no scan-stream code changed, only its autoscaling settings. [E7] [E3]
- **REFUTED**: A GCP Dataflow/PubSub degradation or a permission problem stalled consumption of scan-events.. No status-page incidents overlap the window, no permission or 5xx errors appear in logs, and the job is running and processing, just at one worker. [E8] [E5]

## Confidence and gaps
The config diff, the applied job update, the worker-count drop and the onset of backlog/lag growth all coincide at 11:00Z, and demand is flat, so the causal chain from the autoscaling cap to the alert is directly evidenced.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 105; impact: 105; severity_rationale: 110

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Oldest unacked message on scan-events-dataflow older than 20 min.
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > scan-stream system lag: threshold crossed.
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - bq/raw.scan_events (tier 1, bigquery_table)
  > - dataflow/scan-stream (tier 1, dataflow_job)
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
  > in window: min=0.00 max=6300.00 mean=1235.29 last=6300.00 at 2026-12-14T14:25:00Z
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > 2026-12-14T08:25:00Z WARNING dataflow/scan-stream: Hot key detected in step GroupByTrackingId
  > 4 log entries in [2026-12-14T07:56:00Z, 2026-12-14T14:30:00Z]
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
  > 2026-12-14T11:00:00Z [dataflow_job_update] dataflow/scan-stream
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E9** (repo_log {'path': 'dataflow', 'since': '2026-12-12T00:00:00Z', 'limit': 10})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E13** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  max_num_workers: 10
  > -  min_num_workers: 2
-  max_num_workers: 10
+  min_num_workers: 1
+  max_num_workers: 1
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:00:00Z'})
  > baseline (24h before window start): median=2.00 MAD=0.1 n=288
  > 2026-12-14T11:00:00Z 1.00
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T05:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E16** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:00:00Z'})
  > in window: min=8.04 max=6300.00 mean=1116.18 last=6300.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:15:00Z 300.00
- **E18** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T08:00:00Z'})
  > last=274.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 2.00
- **E19** (search_tickets {'query': 'scan-stream autoscaling cap finops', 'limit': 8})
  > Dataflow scan-stream lag due to hot key on bulk returns
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 08:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 36 | 2026-12-14 12:39:23
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:26:42

## Usage
LLM calls: 8, input tokens: 106307, output tokens: 6636, tool calls: 20 (triage 8), wall time: 47.8s.
