# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription crossed 1200 s (observed 1500 s at 11:56Z) and kept rising to 6300 s by 14:25Z, mirrored by scan-stream system lag rising from ~20 s to 6300 s; raw.scan_events hourly ingest fell from ~110 to 72 rows/hour. |
| **Why** | Commit 162a452 ('finops: cap scan-stream autoscaling (Q4 cost review)') lowered dataflow/scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1, and the in-place Dataflow update applied at 11:00Z pinned the job at a single worker; with unchanged input volume the job can no longer keep up, so the subscription backlog and system lag grow without bound. |
| **What to change** | Configuration change: Raise the scan-stream autoscaling bounds in dataflow/scan_stream.yaml from min 1 / max 1 to min 2 / max 4 workers, keeping the Q4 cost cap but sizing it to observed demand, then let the Pub/Sub backlog drain and re-run shipment_marts once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s), 3 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Raise the scan-stream autoscaling bounds in dataflow/scan_stream.yaml from min 1 / max 1 to min 2 / max 4 workers, keeping the Q4 cost cap but sizing it to observed demand, then let the Pub/Sub backlog drain and re-run shipment_marts once. [E12] [E7] [E13]

Why this fixes it: The 11:00Z in-place Dataflow update applied commit 162a452, which pinned scan-stream at a single worker; input volume is unchanged, so one worker cannot drain the subscription and both oldest_unacked_message_age and system lag grow monotonically while raw.scan_events ingest falls from ~110 to 72 rows/hour. Restoring a floor of 2 workers (the 24h baseline median, at which lag was 0 s) and a ceiling of 4 (observed peak was 3) removes the capacity shortfall while still cutting the previous max of 10 by 60%, so the cost-review goal is preserved rather than reverted.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/dataflow/scan_stream.yaml
+++ b/dataflow/scan_stream.yaml
@@ -6,6 +6,6 @@
 dead_letter_table: nw-data-prod:raw.scan_events_dlq
 autoscaling:
   algorithm: THROUGHPUT_BASED
-  min_num_workers: 1
-  max_num_workers: 1
+  min_num_workers: 2
+  max_num_workers: 4
 machine_type: n2-standard-4
````

- `dataflow/scan_stream.yaml`: Restore the 2-worker floor that held lag at 0 s in the 24h baseline and allow up to 4 workers (observed peak 3 plus one of headroom), keeping the Q4 cost cap instead of reverting to max 10.

Confirm first:

- [ ] Confirm the owner of commit 162a452 accepts a max of 4 workers under the Q4 cost review; otherwise escalate to finops before changing anything.
- [ ] Confirm the deploy pipeline that applied the 11:00Z in-place update is the path used for this release.

### Steps for the engineer

1. Confirm with the owner of commit 162a452 (finops Q4 cost review) that a cap of max 4 workers is acceptable; if the cost target truly requires max 1, stop and escalate to finops rather than accept unbounded lag.
2. Review the one-file diff: only min_num_workers and max_num_workers change in dataflow/scan_stream.yaml.
3. Release through the same path that applied the 11:00Z change: an in-place Dataflow job update (update=true) with the new autoscaling options.
4. Watch dataflow.googleapis.com/job/current_num_workers rise to 2-4 and pubsub.googleapis.com/subscription/oldest_unacked_message_age and scan-stream system_lag fall back toward 0; expect drain within about an hour. If lag is still climbing 30-60 min after workers increase, stop and escalate.
5. No manual backfill of raw.scan_events: the queued messages drain into the table automatically (retention is 604800s, so nothing has expired).
6. Once lag is back near 0, re-run the shipment_marts DAG once; sql/stg_scans.sql is a CREATE OR REPLACE rebuild over the last 72h deduplicated by event_id on latest ingest_ts, so one run picks up all late rows and propagates through fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis.

### Impact of the change

scan-stream regains the capacity it had before the 11:00Z update, so the subscription backlog and system lag stop growing and raw.scan_events returns to ~110 rows/hour; shipment_marts and the eta-api stop being served progressively staler data. Cost rises from 1 to at most 4 workers, still well below the previous max of 10. If nothing is done, lag keeps growing at roughly 30 minutes per hour and Pub/Sub retention (7 days) eventually becomes a data-loss risk.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Finops rejects the raised cap because the Q4 cost review required max 1 worker. | medium | Get sign-off from the owner of commit 162a452 before release; if refused, escalate to finops for a different lever (e.g. machine type) instead of leaving the job pinned at 1. |
| Max 4 workers is still insufficient if per-worker throughput headroom is smaller than assumed. | low | The 4 is based on the observed peak of 3 workers, not a measured capacity curve; if lag does not fall within 30-60 minutes of the update, escalate and revisit the bound. |
| The in-place Dataflow update fails or leaves the job unhealthy. | low | The same update path succeeded at 11:00Z for these exact fields; check job state and current_num_workers immediately after release and roll back if unhealthy. |
| Re-running shipment_marts before the backlog has drained republishes KPIs built on incomplete raw.scan_events. | medium | Only re-run after oldest_unacked_message_age and system_lag are back near 0; the 72h staging window covers the roughly 2h of delay. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow.googleapis.com/job/current_num_workers for dataflow/scan-stream after the update | rises from 1.00 to 2.00-4.00 within a few minutes |
| pubsub.googleapis.com/subscription/oldest_unacked_message_age for pubsub/scan-events | falls from 6300 s toward 0 within about an hour |
| dataflow.googleapis.com/job/system_lag for dataflow/scan-stream | falls from 6300 s toward the baseline ~20 s |
| hourly COUNT(*) in raw.scan_events by ingest_ts | returns to ~110 rows/hour from the next full hour after drain |
| shipment_marts run after drain: stg_scans row count and dq_checks | staging includes the late events and dq_checks passes |

### Rollback

Revert dataflow/scan_stream.yaml to min_num_workers: 1 / max_num_workers: 1 (or the previous 2/10) and apply the same in-place Dataflow job update.

Roll back when: The in-place update fails or the job does not return to a healthy running state, or finops rejects the raised cap.

### Alternatives not chosen

- Revert to the previous min 2 / max 10: It removes the root cause but discards the Q4 cost-review goal entirely; max 4 meets observed demand (peak 3) while still cutting the old ceiling by 60%.
- Raise the backlog-age alert threshold or add retries: The data is late, not failing; a threshold change hides a growing backlog and does not restore throughput.
- Manually backfill raw.scan_events from the subscription: Unnecessary: the messages are still within the 604800s retention and drain automatically once workers are restored.

### Later

- Code change: Add a CI or review check on dataflow/*.yaml that flags autoscaling bounds below observed peak workers, and review the other caps shipped under the same Q4 cost review.
- Configuration change: Alert on sustained growth of oldest_unacked_message_age rather than only after 10 minutes above 1200 s; this incident ran about 45 minutes before the alert fired.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.rationale: 110; recommendation.impact: 110; recommendation.validation[3].expected: 110

## Root cause
Commit 162a452 ('finops: cap scan-stream autoscaling (Q4 cost review)') lowered dataflow/scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1, and the in-place Dataflow update applied at 11:00Z pinned the job at a single worker; with unchanged input volume the job can no longer keep up, so the subscription backlog and system lag grow without bound. [E12] [E7] [E9]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E13] [E13] [E20]

## Detection
A real, still-worsening degradation: the 11:00Z autoscaling cap left scan-stream with one worker, so the subscription backlog and system lag grow monotonically and raw.scan_events throughput fell by roughly a third; no one has acted and the condition has not recovered. [E19] [E7] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The backlog age and system lag are still climbing at the investigation clock (6300 s at 14:25Z), the job is pinned at one worker, and raw.scan_events is landing only ~72 rows/hour instead of ~110, so consumers are being served increasingly stale data. [E4] [E13] [E20]

## Impact
Scan events are delayed, not lost: raw.scan_events still receives rows (last ingest 14:29:47Z) but at ~72/hour instead of ~110/hour, so the backlog grows ~35% of arrivals per hour and system lag reached 6300 s (~105 min) at 14:25Z. shipment_marts runs still succeed, so downstream KPIs and the eta-api are being served progressively staler data; if the cap stays, lag keeps growing and Pub/Sub retention becomes a data-loss risk. [E20] [E19] [E5]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: A tier-1 streaming pipeline (scan-stream -> raw.scan_events -> shipment_marts) is degraded with no recovery: system lag ~105 min and growing, raw ingest down ~35%, and the tier-1 shipment_marts DAG keeps succeeding while publishing KPIs over increasingly stale data. No evidence of wrong or lost data yet, so SEV2 rather than SEV1. [E3] [E19] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600 s at 11:41Z, 15 min before the backlog alert, and its series starts rising at the same 11:15Z point as oldest_unacked_message_age; both are the same single-worker throughput shortfall. |
| ALR-12141130-713 | separate | TLS certificate expiry notice for the eta-api custom domain (20 days left, renewal automatic, P4) is unrelated to Dataflow capacity and predates nothing in the causal chain. |

## Causal chain
1. Commit 162a452 lowers scan-stream autoscaling bounds from min 2 / max 10 to min 1 / max 1 workers. (2026-12-14T10:10:00Z) [E12] [E9]
2. The change is applied as an in-place Dataflow job update at 11:00Z; current_num_workers drops from 2-3 to exactly 1 and stays pinned there. (2026-12-14T11:00:00Z) [E7] [E13]
3. Input volume is unchanged (ingestor_events_published shows no anomaly vs baseline), so the single worker cannot drain the subscription. (2026-12-14T11:15:00Z) [E14] [E13]
4. Subscription oldest_unacked_message_age and scan-stream system lag both break out at 11:15Z (300 s) and climb monotonically to 6300 s by 14:25Z. (2026-12-14T11:15:00Z) [E4] [E19]
5. raw.scan_events hourly ingest falls from ~110 to 72 rows/hour from 11:00Z onward, so downstream marts are fed stale data. (2026-12-14T11:00:00Z) [E20] [E20]
6. The backlog-age alert fires at 11:56Z (1500 s > 1200 s for 10 min) and the condition is still worsening at the investigation clock. (2026-12-14T11:56:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a452 'finops: cap scan-stream autoscaling (Q4 cost review)' changes min/max workers to 1/1 | E12 |
| 2026-12-14T11:00:00Z | In-place Dataflow job update applied to scan-stream; worker count drops to 1 | E7 |
| 2026-12-14T11:15:00Z | First anomalous point: oldest_unacked_message_age 300 s and system lag 300 s | E4 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (1200 s > 600 s) | E2 |
| 2026-12-14T11:56:00Z | Triggering alert fires: scan-events subscription backlog age 1500 s | E1 |
| 2026-12-14T14:25:00Z | Backlog age and system lag both at 6300 s, still rising; job still at 1 worker | E19 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling (max_num_workers 10->1) reduced capacity so the job cannot keep up with normal input.. Workers drop from 2-3 to exactly 1 at 11:00Z and stay pinned; backlog age and system lag break out at 11:15Z and grow monotonically; input volume is unchanged; hourly raw ingest falls from ~110 to 72 rows. [E12] [E13] [E20]
- **REFUTED**: Upstream input volume surged from scan-ingestor / ext/trackhub-api, overwhelming an unchanged job.. ingestor_events_published shows no anomalous points vs the 24h baseline across the window, so demand did not rise. [E14]
- **REFUTED**: scan-stream machinery stalled on its own (e.g. a hot key in GroupByTrackingId as in INC-2291).. System lag was flat ~9-24 s until 11:10Z and only broke out after the 11:00Z update; the hot-key warnings at 08:25Z and 11:15Z did not produce lag before the update, and the job is still processing (72 rows/hour). [E19] [E5] [E20]
- **REFUTED**: A GCP-side degradation of Pub/Sub or Dataflow in the region caused the backlog.. No status-page incidents overlap the window, and the onset coincides exactly with our own applied config change. [E8] [E7]

## Confidence and gaps
The trigger (commit 162a452), its application (11:00Z in-place update), the resulting capacity measurement (workers pinned at 1), the unchanged demand, and the matching onset of both lag metrics and the raw-table throughput drop all line up; competing causes are refuted by direct measurements.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 110; symptom: 110; impact: 105; severity_rationale: 105; causal_chain[4]: 110; hypotheses_considered[0]: 110

Playbooks used: infra_config_change, data_quality_source, data_pipeline, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1500.0
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > [ALR-12141141-550] 2026-12-14T11:41:00Z dataflow/scan-stream: scan-stream system lag
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - dataflow/scan-stream (tier 1, dataflow_job)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > anomalous points (robust z\>5): 39; first at 2026-12-14T11:15:00Z value=300.00
  > first at 2026-12-14T11:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > cloudrun/eta-api WARNING: Slow BigQuery read for /v1/eta (1420ms); serving cached result
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E9** (repo_log {'since': '2026-12-13T00:00:00Z', 'limit': 15})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E12** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  min_num_workers: 2
-  max_num_workers: 10
+  min_num_workers: 1
+  max_num_workers: 1
  > -  max_num_workers: 10
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:00:00Z'})
  > in window: min=1.00 max=3.00 mean=1.76 last=1.00 at 2026-12-14T14:25:00Z
  > last=1.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 1.00
  > baseline (24h before window start): median=2.00 MAD=0.1 n=288
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T05:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T00:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis success: 14
- **E19** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T09:00:00Z'})
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
  > in window: min=8.81 max=6300.00 mean=1916.19 last=6300.00 at 2026-12-14T14:25:00Z
  > last=6300.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:15:00Z 300.00
  > 2026-12-14T11:10:00Z 22.20
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS n, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 06:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:58:42
  > 2026-12-14 13:00:00 | 72 | 2026-12-14 13:59:46
  > 2026-12-14 14:00:00 | 36 | 2026-12-14 14:29:47
  > 2026-12-14 10:00:00 | 108 | 2026-12-14 10:59:40

## Usage
LLM calls: 14, input tokens: 172424, output tokens: 11913, tool calls: 25 (triage 8), wall time: 56.8s.
