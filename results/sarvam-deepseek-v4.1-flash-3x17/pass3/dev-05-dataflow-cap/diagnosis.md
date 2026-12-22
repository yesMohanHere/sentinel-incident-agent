# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Pub/Sub subscription scan-events-dataflow accumulated an unacked backlog: oldest_unacked_message_age crossed 1200 s and reached 6300 s, mirrored by scan-stream system lag climbing from ~20 s to 6300 s, while scan-stream throughput collapsed and raw.scan_events ingest fell to roughly a third of normal. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 162a4521 lowered scan-stream's autoscaling bounds from min 2 / max 10 workers to min 1 / max 1, and the in-place Dataflow update applied at 11:00Z pinned the job to a single worker. One worker cannot keep up with the normal scan-event rate, so the job's system lag and the scan-events subscription backlog grow monotonically from 11:15Z onward. [E12] [E12] [E7]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 ("finops: cap scan-stream autoscaling (Q4 cost review)"), applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E11] [E13] [E14]

## Detection
The alert is not a blip or announced maintenance: oldest_unacked_message_age on scan-events-dataflow rose from a 0.00 baseline to 6300 s and was still climbing at the last observed point (14:25Z), with system lag on scan-stream rising in lockstep and raw.scan_events ingest volume dropping from ~110 rows/hour to 36 in the 14:00 hour. Impact is ongoing and the job cannot recover on its own while capped at one worker. [E4] [E14] [E19]

## Impact
Scan events are being consumed far slower than they arrive: the subscription backlog reached 6300 s (~105 min) and is still growing, raw.scan_events ingest dropped from ~110 rows/hour to 72 and then 36, and the shipment marts are built on scans that stop at 12:34Z while the KPI table keeps being recomputed. If the one-worker cap stays, backlog and staleness grow without bound and downstream shipment/ETA reporting stays stale; eta-api is already falling back to cached BigQuery results. [E4] [E19] [E5]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`, `cloudrun/eta-api`

Severity rationale: Tier-1 ingestion path is broken: the tier-1 scan-stream job is capped at one worker and cannot drain the tier-1 scan-events subscription, so raw.scan_events (tier-1) is being fed at roughly a third of normal rate and the tier-1 shipment marts are being computed from stale scans (fct_shipments last_scan_ts 12:34Z while delivery_kpis is recomputed at 14:27Z). Backlog is still growing at 14:25Z with no self-recovery, so SLA is at risk/breached; external customer impact is limited so far (eta-api is serving cached results). [E3] [E19] [E21]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600 s at 11:41Z, 15 min before the backlog alert; the same job's lag series rises from ~20 s to 6300 s starting 11:15Z, i.e. the same stalled consumer that leaves messages unacked on scan-events-dataflow. |
| ALR-12141130-713 | separate | eta-api managed certificate expiry notice (20 days to expiry, automatic renewal) is a routine P4 notice on a downstream service; it has no causal link to the Dataflow worker cap or the Pub/Sub backlog. |

## Causal chain
1. FinOps commit 162a4521 changes scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1. (2026-12-14T10:10:00Z) [E12] [E12]
2. The change is applied as an in-place Dataflow job update on scan-stream, changing its autoscaling options. (2026-12-14T11:00:00Z) [E7]
3. Autoscaler reduces the job to one worker and is capped there; worker count stays at 1.00 for the rest of the window. (2026-12-14T11:00:00Z) [E11] [E13]
4. With one worker the job cannot keep pace with the unchanged input rate (ingestor_events_published stays at baseline ~12/5min), so system lag starts climbing. (2026-12-14T11:15:00Z) [E14] [E16]
5. Unacked messages pile up on scan-events-dataflow, oldest_unacked_message_age rises past 1200 s and the alert fires; raw.scan_events ingest drops to 72 then 36 rows/hour. (2026-12-14T11:56:00Z) [E4] [E1] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a4521 caps scan-stream autoscaling at min 1 / max 1 worker (Q4 cost review). | E10 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; autoscaler reduces job to 1 worker, capped by max_num_workers=1. | E11 |
| 2026-12-14T11:15:00Z | First anomalous point: system lag 300 s and oldest_unacked_message_age 300 s; hot-key warning logged on scan-stream. | E14 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (threshold 600 s). | E2 |
| 2026-12-14T11:56:00Z | scan-events subscription backlog age alert fires at 1500 s. | E1 |
| 2026-12-14T14:25:00Z | Backlog still growing: oldest_unacked_message_age 6300 s, worker count still 1. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update that capped scan-stream autoscaling at one worker reduced capacity below demand, so the job cannot drain scan-events-dataflow.. Worker count drops to 1.00 exactly at 11:00Z and stays there, the log states the reduction was capped by max_num_workers=1, and system lag / backlog age begin rising at 11:15Z and grow monotonically; the commit diff shows max_num_workers 10 -> 1. [E11] [E13] [E12]
- **REFUTED**: Upstream ingestion volume spiked around 11:00-11:15Z, overwhelming an otherwise unchanged scan-stream.. ingestor_events_published shows no anomalous points versus baseline across the window (values 3-22, mean 11.08 vs median 12.00) and upstream 5xx responses are zero, so demand did not rise; only supply changed. [E16] [E17]
- **INCONCLUSIVE**: A hot key in GroupByTrackingId (as in INC-2291) is throttling scan-stream independently of the autoscaling cap.. Hot-key warnings appear at 08:25Z and 11:15Z, but the 08:25Z warning occurred with zero backlog and normal lag, so the hot key alone did not stall the job; it may be a secondary effect of the single worker, and I could not inspect key skew to rule it out fully. [E5] [E14]
- **REFUTED**: A GCP-side Dataflow/PubSub degradation or quota event in the region is stalling the job.. No status-page incidents overlap the window, and the stall coincides exactly with our own applied autoscaling change and the worker count dropping to the new cap. [E8] [E7]

## Confidence and gaps
Direct observation of the capped worker count (1.00 from 11:00Z), the explicit 'capped by max_num_workers=1' log line, the commit diff lowering max_num_workers from 10 to 1, and the exact timing match with lag/backlog onset at 11:15Z, with demand metrics flat and no provider incident. Residual uncertainty is only the secondary hot-key warning and the absence of a per-worker throughput metric.

Missing evidence:
- Per-worker throughput / CPU utilisation for scan-stream before and after 11:00Z, to quantify how far one worker falls short of the ~12 events/5min input rate.
- Key-skew distribution for GroupByTrackingId to confirm whether the 11:15Z hot-key warning is a consequence of the single worker rather than a contributing cause.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 110; impact: 105; impact: 110

Playbooks used: infra_config_change, data_quality_source, data_pipeline, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Oldest unacked message on scan-events-dataflow older than 20 min.
  > "observed_value": 1500.0
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > scan-stream system lag: threshold crossed.
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - dataflow/scan-stream (tier 1, dataflow_job)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > cloudrun/eta-api WARNING: Slow BigQuery read for /v1/eta (1420ms); serving cached result
  > Hot key detected in step GroupByTrackingId; throughput may be reduced  (first 2026-12-14T08:25:00Z, last 2026-12-14T11:15:00Z)
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E10** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E11** (search_logs {'component': 'scan-stream', 'start': '2026-12-14T10:30:00Z', 'order': 'oldest', 'limit': 25})
  > Autoscaling: reduced the number of workers to 1 (capped by max_num_workers=1)
- **E12** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  max_num_workers: 10
  > +  max_num_workers: 1
  > +  min_num_workers: 1
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > 2026-12-14T11:00:00Z 1.00
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > anomalous points (robust z\>5): 39; first at 2026-12-14T11:15:00Z value=300.00
  > in window: min=8.81 max=6300.00 mean=1624.08 last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
  > 2026-12-14T08:30:00Z 23.14
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T08:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E17** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-14T08:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-14T14:25:00Z
- **E19** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14T08:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 36 | 2026-12-14 12:39:23
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:26:42
  > 2026-12-14 13:00:00 | 72 | 2026-12-14 12:23:47
- **E21** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, MAX(computed_at) AS last_update, MAX(kpi_hour) AS last_period FROM mart.delivery_kpis UNION ALL SELECT 'fct_shipments', MAX(updated_at), MAX(last_scan_ts) FROM mart.fct_shipments"})
  > fct_shipments | 2026-12-14 14:25:20 | 2026-12-14 12:34:21

## Usage
LLM calls: 7, input tokens: 91127, output tokens: 5354, tool calls: 22 (triage 8), wall time: 30.4s.
