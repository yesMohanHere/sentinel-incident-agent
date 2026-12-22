# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Oldest unacked message age on the scan-events-dataflow subscription rose from a 0 s baseline to 6300 s (105 min) with 274 undelivered messages, and Dataflow scan-stream system lag rose from ~16 s to 6300 s; raw.scan_events has no rows with event_ts after 12:39:23Z. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The in-place Dataflow update at 11:00Z applied commit 162a452, which capped scan-stream autoscaling at min_num_workers 1 / max_num_workers 1 (from 2/10). With demand unchanged, the job was pinned to a single worker and could no longer keep up, so system lag and the subscription backlog grew monotonically. [E7] [E13] [E14]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 'finops: cap scan-stream autoscaling (Q4 cost review)', applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E14] [E13] [E15]

## Detection
The scan-events subscription backlog age crossed the 1200 s threshold at 11:56Z and is still climbing at 14:30Z (6300 s, 274 undelivered messages); the job is pinned at one worker and raw.scan_events has stopped advancing, so there is ongoing impact and no self-recovery. [E1] [E4] [E16]

## Impact
Scan events are not being processed: the oldest unacked message is ~105 min old and the backlog grows ~1 message per 30 s while raw.scan_events stops receiving rows after 12:39:23Z. shipment_marts tasks still succeed, so downstream shipment KPIs are being published stale rather than failing. If unaddressed the backlog keeps growing without bound and tier-1 shipment data stays stale. [E16] [E17] [E18]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion path is stalled: the scan-events subscription backlog age is 6300 s and growing 1:1 with wall clock, raw.scan_events (tier 1) has no rows after 12:39:23Z, and shipment_marts keeps succeeding on stale data, so tier-1 shipment KPIs are stale beyond SLA with ongoing impact. [E3] [E4] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600 s at 11:41Z, 15 min before the backlog alert; it is the same job and the same lag growth (300 s at 11:20Z to 6300 s at 14:25Z) caused by the worker cap. |
| ALR-12141130-713 | separate | eta-api managed certificate expires in 20 days with automatic renewal; unrelated to scan-stream capacity and 5 hops downstream. |

## Causal chain
1. Commit 162a452 changes scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1. (2026-12-14T10:10:00Z) [E13] [E13]
2. The change is applied as an in-place Dataflow job update to scan-stream. (2026-12-14T11:00:00Z) [E7]
3. Worker count drops from 2-3 to exactly 1 and stays pinned at the new cap, while ingestion volume is unchanged (fetched=published, cursor_lag_s=0). (2026-12-14T11:00:00Z) [E14] [E12]
4. With one worker the job cannot keep up: system lag jumps from ~20 s to 300 s and then grows linearly. (2026-12-14T11:20:00Z) [E15] [E15]
5. Unacked messages accumulate on the subscription and the oldest unacked age grows past the 1200 s threshold, firing the alert. (2026-12-14T11:56:00Z) [E16] [E1]
6. raw.scan_events stops receiving rows after 12:39:23Z while shipment_marts keeps succeeding on stale data. (2026-12-14T12:39:23Z) [E17] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a452 authored: cap scan-stream autoscaling to 1 worker. | E13 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; worker count drops to 1. | E7 |
| 2026-12-14T11:15:00Z | First anomalous backlog-age point (300 s) and a hot-key warning in GroupByTrackingId. | E4 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (1200 s). | E2 |
| 2026-12-14T11:56:00Z | scan-events subscription backlog age alert fires at 1500 s. | E1 |
| 2026-12-14T12:39:23Z | Last raw.scan_events row visible in the 12:00 hour. | E17 |
| 2026-12-14T14:25:00Z | Backlog age 6300 s, 274 undelivered messages, still 1 worker. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling at 1 worker reduced capacity below demand, stalling the job and growing the subscription backlog.. Worker count drops to exactly the new cap of 1 at 11:00Z and stays there; system lag and backlog age grow from that point while ingestion volume is flat and error-free. [E14] [E15] [E12]
- **REFUTED**: Upstream ingestion (scan-ingestor / trackhub-api) produced a volume spike or errors that overloaded the pipeline.. scan-ingestor polls show fetched=published with cursor_lag_s=0 and no errors, and hourly raw.scan_events volumes (100-143 rows) are flat across the onset. [E12] [E17]
- **INCONCLUSIVE**: A code defect (hot key in GroupByTrackingId, or the 10:44Z eta-api deploy) caused slow processing.. Hot-key warnings at 08:25Z predate the 11:00Z change while lag was normal, so the hot key is a pre-existing condition (cf. INC-2291) that the single-worker cap made fatal; the eta-api deploy is a different service 5 hops downstream. [E5] [E19]
- **REFUTED**: A GCP Dataflow/PubSub degradation in the region stalled the job.. No status-page incidents overlap the window, and the job is running normally at exactly the new configured cap of 1 worker. [E8] [E14]

## Confidence and gaps
The change, its application time, the resulting worker count pinned at the new cap, and the lag/backlog growth are all directly observed, with demand shown flat and provider/upstream causes excluded. Residual uncertainty is only in how much the pre-existing hot key amplifies the stall and in the exact external business impact.

Missing evidence:
- Dataflow job throughput/ack-rate metric and per-key distribution, to quantify how much the pre-existing GroupByTrackingId hot key amplifies the single-worker stall.
- Direct evidence of external customer impact (e.g. eta-api cache-hit rate or SLA report) to firm up SEV1 vs SEV2.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 105; impact: 105

Playbooks used: infra_config_change, api_dependency, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1500.0
  > Oldest unacked message on scan-events-dataflow older than 20 min.
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > scan-stream system lag: threshold crossed.
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - dataflow/scan-stream (tier 1, dataflow_job)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping
- **E12** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > fetched=8 published=8 cursor_lag_s=0
  > fetched=14 published=14 cursor_lag_s=0
- **E13** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  max_num_workers: 10
  > finops: cap scan-stream autoscaling (Q4 cost review)
  > +  max_num_workers: 1
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:56:00Z'})
  > last=1.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 1.00
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:56:00Z'})
  > first at 2026-12-14T11:15:00Z value=300.00
  > 2026-12-14T11:20:00Z 300.00
  > 2026-12-14T11:10:00Z 22.20
- **E16** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=274.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:50:00Z 60.00
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, count(*) AS n, max(event_ts) AS max_ts FROM raw.scan_events WHERE event_ts >= '2026-12-14T06:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 12:00:00 | 101 | 2026-12-14 12:39:23
  > 2026-12-14 10:00:00 | 102 | 2026-12-14 10:59:27
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T06:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis success: 8
- **E19** (search_tickets {'query': 'scan-stream autoscaling cap finops', 'limit': 8})
  > Dataflow scan-stream lag due to hot key on bulk returns

## Usage
LLM calls: 7, input tokens: 99875, output tokens: 8100, tool calls: 19 (triage 8), wall time: 30.1s.
