# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141155-095 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s), 2 quote(s) re-aligned to source text |

## Root cause
Commit 162a4521 ('finops: cap scan-stream autoscaling (Q4 cost review)') changed dataflow/scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1, and was applied in place to the scan-stream streaming job at 11:00Z. With a single worker the job's throughput fell below the steady scan-events publish rate, so the subscription backlog and system lag grow linearly. [E10] [E6] [E11]

**Trigger:** Commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 (2026-12-14T10:10Z) applied as an in-place Dataflow job update at 2026-12-14T11:00Z

## Detection
The scan-events subscription backlog is real and still growing at investigation time: oldest_unacked_message_age rose from 0 to 6300s (last point 14:25Z), Dataflow system_lag tracked it identically, and raw.scan_events ingest dropped from ~110 to 72 rows/hour after 11:00Z. Nothing self-recovered and no maintenance was announced. [E3] [E12] [E1]

## Impact
Scan events are being consumed far slower than they are published: the scan-events-dataflow subscription backlog reached 6300s at 14:25Z and grows ~1 min per minute. raw.scan_events ingest fell from ~102-117 rows/hour to 72 rows/hour from the 11:00Z hour. mart.fct_shipments.max(last_scan_ts) is 12:34Z against a 14:30Z clock, so shipment scan state, delivery KPIs, eta-api and the on-time dashboard are roughly 2 hours stale and the gap widens until the job is given capacity back.

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 streaming path (pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events -> shipment_marts -> mart.fct_shipments/delivery_kpis -> eta-api, ontime-dashboard) is degraded with a monotonically growing backlog (6300s and rising) and ~2h stale scan-derived shipment state; the hourly DAG still reports success so the staleness is silent. No total outage and no confirmed wrong values yet, so SEV2 rather than SEV1.

## Causal chain
1. FinOps commit caps scan-stream autoscaling to a single worker (min 1, max 1) in dataflow/scan_stream.yaml (2026-12-14T10:10:00Z) [E10]
2. The change is applied in place to the running scan-stream streaming job (2026-12-14T11:00:00Z) [E6]
3. Worker count drops from 2-3 to a hard 1 and stays there (2026-12-14T11:00:00Z) [E11] [E11]
4. Single-worker throughput falls below the unchanged ingest rate (scan-ingestor still publishes 7-14 events per poll with cursor_lag_s=0), so raw.scan_events ingest drops from ~110 to 72 rows/hour (2026-12-14T11:00:00Z) [E15] [E15] [E14]
5. Dataflow system_lag and the subscription's oldest_unacked_message_age grow linearly from 300s at 11:15Z to 6300s at 14:25Z (2026-12-14T11:15:00Z) [E12] [E3]
6. Alert fires on oldest_unacked_message_age > 1200s for 10 minutes; downstream marts keep running green but on stale scan data (max last_scan_ts 12:34Z) (2026-12-14T11:56:00Z) [E1] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a4521 'finops: cap scan-stream autoscaling (Q4 cost review)' sets min_num_workers 1 and max_num_workers 1 | E10 |
| 2026-12-14T11:00:00Z | In-place Dataflow job update applied to scan-stream; worker count drops to 1 | E6 |
| 2026-12-14T11:00:00Z | raw.scan_events ingest falls from 108 to 72 rows/hour while scan-ingestor keeps publishing at the same rate | E15 |
| 2026-12-14T11:15:00Z | Dataflow system_lag and oldest_unacked_message_age first become anomalous at 300s | E12 |
| 2026-12-14T11:56:00Z | Alert ALR-12141155-095 fires (observed 1500s > 1200s for 10 min) | E1 |
| 2026-12-14T14:25:00Z | Backlog reaches 6300s and is still growing; mart.fct_shipments last_scan_ts stuck at 12:34Z | E20 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling to 1 worker reduced capacity below the ingest rate, causing the growing backlog (infra_config_change). Worker count fell from 2-3 to 1 exactly at 11:00Z and stayed at 1; system_lag and oldest_unacked_message_age went from ~20s baseline to 300s at 11:15Z and grew linearly to 6300s; raw.scan_events ingest dropped from ~110 to 72 rows/hour at the same hour while ingest volume was unchanged. [E10] [E11] [E12]
- **REFUTED**: A hot key in GroupByTrackingId is throttling the scan-stream step and causing the backlog (data_quality_source). The hot-key warning already occurred at 08:25Z while lag was normal (~17s), and the busiest tracking_id in raw.scan_events today has only 3 events, so there is no key skew to explain a 6300s backlog. [E4] [E16]
- **REFUTED**: Upstream ingestion (scan-ingestor / trackhub-api) is emitting a burst or failing, inflating the subscription backlog (api_dependency / data_pipeline). scan-ingestor polls are steady at 7-14 fetched/published per poll with cursor_lag_s=0 and no errors, and no provider status-page incidents overlap the window. [E14] [E7]
- **REFUTED**: False alarm or self-recovered blip with no downstream impact. The backlog is still growing at 14:25Z (6300s) and mart.fct_shipments.max(last_scan_ts) is 12:34Z against a 14:30Z clock, so scan-derived shipment state is ~2h stale and worsening. [E3] [E20]

## Confidence and gaps
Timing, mechanism and impact all line up: the autoscaling cap was committed at 10:10Z, applied at 11:00Z, worker count dropped to 1 at 11:00Z, ingest throughput fell in the same hour, and system_lag/oldest_unacked_message_age grew linearly from 11:15Z onward. Competing causes (hot key, upstream burst, provider incident) are refuted by direct evidence. The only unverified detail is the exact per-worker throughput ceiling, which is not needed for causation.

Missing evidence:
- Dataflow per-worker throughput / CPU utilisation metric to quantify the exact capacity shortfall (only current_num_workers and system_lag are exposed for dataflow/scan-stream).
- Confirmation of whether any downstream consumer (eta-api, ontime-dashboard) has breached its own freshness SLA; only the mart's max(last_scan_ts) was measurable.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1500.0
  > "condition": "value > 1200 seconds for 10 minutes"
- **E3** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > first 2026-12-14T08:25:00Z, last 2026-12-14T11:15:00Z
- **E6** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E7** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E10** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > - max_num_workers: 10
  > -  min_num_workers: 2
-  max_num_workers: 10
+  min_num_workers: 1
+  max_num_workers: 1
- **E11** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > 2026-12-14T11:00:00Z 1.00
  > baseline (24h before window start): median=2.00 MAD=0.10 n=288
  > in window: min=1.00 max=3.00 mean=1.56 last=1.00 at 2026-12-14T14:25:00Z
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
- **E14** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > 2026-12-14T11:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=12 published=12 cursor_lag_s=0
  > 2026-12-14T12:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=14 published=14 cursor_lag_s=0
- **E15** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows_ingested, max(ingest_ts) AS max_ingest_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 06:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 10:00:00 | 108 | 2026-12-14 10:59:40
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:58:42
- **E16** (query_warehouse {'sql': "SELECT tracking_id, count(*) AS c, min(event_ts) AS first_ts, max(event_ts) AS last_ts FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 00:00:00' GROUP BY 1 ORDER BY 2 DESC LIMIT 5"})
  > NW9100041671 | 3 | 2026-12-14 00:00:21 | 2026-12-14 11:07:42
- **E20** (query_warehouse {'sql': "SELECT max(updated_at) AS max_updated_at, max(last_scan_ts) AS max_last_scan_ts, count(*) AS total_rows, count(*) FILTER (WHERE updated_at >= TIMESTAMP '2026-12-14 11:00:00') AS rows_updated_since_11 FROM mart.fct_shipments"})
  > 2026-12-14 14:25:20 | 2026-12-14 12:34:21 | 3465 | 3465

## Usage
LLM calls: 10, input tokens: 125098, output tokens: 7056, tool calls: 20 (triage 7), wall time: 41.1s.
