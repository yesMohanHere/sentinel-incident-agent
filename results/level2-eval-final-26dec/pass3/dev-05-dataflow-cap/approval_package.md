# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription crossed 1200s (observed 1500s at firing) and kept rising to 6300s, with Dataflow scan-stream system lag rising in lockstep and undelivered messages accumulating; raw.scan_events ingestion rate fell from ~110 to ~72 and then 36 rows/hour. |
| **Why** | An in-place Dataflow update at 11:00Z applied commit 162a4521 ("finops: cap scan-stream autoscaling (Q4 cost review)"), which lowered scan-stream autoscaling from min 2 / max 10 workers to min 1 / max 1; the job has run on a single worker ever since, so it can no longer keep up with the normal scan-events publish rate and the subscription backlog grows continuously. |
| **What to change** | Configuration change: Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then apply it to the running job as an in-place Dataflow update so the single-worker cap that is causing the Pub/Sub backlog is removed. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then apply it to the running job as an in-place Dataflow update so the single-worker cap that is causing the Pub/Sub backlog is removed. [E18] [E7] [E12]

Why this fixes it: The 11:00Z in-place update applied commit 162a4521, which lowered scan-stream autoscaling from 2/10 to 1/1. Worker count fell to 1 at the same moment undelivered messages began accumulating and raw.scan_events ingestion dropped from ~110 to 72 and then 36 rows/hour. Restoring the previous autoscaling values restores the capacity the job had before the change; the backlog then drains on its own because the events are still in the subscription and carry their original event_ts.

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
+  max_num_workers: 10
 machine_type: n2-standard-4
````

- `dataflow/scan_stream.yaml`: Restore the autoscaling bounds that were in place before commit 162a4521. The 24h baseline (median 2 workers, peaks of 3) shows normal scan-events demand needs 2-3 workers, so min 2 / max 10 is the last known-good setting.

Confirm first:

- [ ] Confirm the running scan-stream job is still at 1 worker and the subscription backlog is still growing at the time of the change.
- [ ] Confirm how the 11:00Z in-place Dataflow update was triggered so the revert reaches the running job, not just the repository.
- [ ] Confirm the scan-events subscription retention period is longer than the age of the oldest queued message.

### Steps for the engineer

1. Confirm the running job is still at 1 worker and the subscription backlog is still growing (num_undelivered_messages and oldest_unacked_message_age), and check raw.scan_events_dlq for any dead-lettered messages before changing anything.
2. Review and merge the dataflow/scan_stream.yaml edit restoring min_num_workers: 2 and max_num_workers: 10.
3. Apply the change to the running job the same way the 11:00Z change was applied: an in-place Dataflow update (update=true) of scan-stream from the deploy pipeline. Confirm with the deploy owner whether merging to main triggers this automatically; an in-place autoscaling update does not stop the streaming job.
4. Watch the backlog drain: current_num_workers should rise to 2-3, num_undelivered_messages and oldest_unacked_message_age should fall toward zero, and raw.scan_events hourly ingest should return to ~110 rows/hour. Expect roughly an hour for ~400 queued messages to clear.
5. Do not re-run agg_delivery_kpis for the missed hours: it appends rows stamped with the current hour, so a repeat would duplicate the current kpi_hour and still leave 11:00-14:00 missing. The marts self-heal on the next scheduled shipment_marts run because stg_scans and fct_shipments are CREATE OR REPLACE over event_ts within 72h.
6. Tell the author of the finops cap that it was reverted so it is not re-applied on the next deploy; if a cap is still wanted, it should be a separate reviewed change (min 2 / max 4 is supported by the observed peak of 3).

### Impact of the change

scan-stream regains the 2-3 worker capacity it had before 11:00Z, so the ~274 undelivered messages and the ~3.5h of missed scan volume drain and raw.scan_events returns to ~110 rows/hour. The next shipment_marts run then rebuilds stg_scans and fct_shipments with the late events, so the On-Time Delivery dashboard stops showing stale data. If nothing is done, the backlog and system lag keep growing and the marts stay stale.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The repo edit alone does not change the running job; if the deploy path does not apply it, the job stays at 1 worker and the backlog keeps growing. | medium | Confirm with the deploy owner how the 11:00Z in-place update was triggered and verify current_num_workers rises to 2-3 after release. |
| Restoring max_num_workers: 10 raises cost, which is what the finops change was trying to avoid. | medium | Autoscaling only reaches 10 under real throughput; the baseline peak was 3. Agree a lower cap (e.g. max 4) as a separate change after the incident. |
| The finops commit is re-applied on the next deploy and re-caps the job. | medium | Notify the author and the deploy owner that the cap was reverted, and check the next deploy diff for dataflow/scan_stream.yaml. |
| Messages older than the subscription retention could be dropped before the backlog drains. | low | The oldest message is about 1.75h old; confirm the subscription retention period and check raw.scan_events_dlq before and after the change. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow.googleapis.com/job/current_num_workers for dataflow/scan-stream after the update | rises from 1.00 to 2-3 within a few minutes and stays at or above 2 |
| pubsub.googleapis.com/subscription/num_undelivered_messages and oldest_unacked_message_age for pubsub/scan-events | both fall from 274 and 6300s toward 0 within about an hour |
| Hourly COUNT(*) from raw.scan_events by ingest_ts | returns to roughly 110 rows/hour instead of 36 |
| MAX(updated_at) and MAX(last_scan_ts) in mart.fct_shipments after the next shipment_marts run | both advance past the pre-incident values, showing the late events were picked up |
| Row count in raw.scan_events_dlq | no new dead-lettered messages during the drain |

### Rollback

Re-apply the previous dataflow/scan_stream.yaml values (min_num_workers: 1, max_num_workers: 1) as an in-place update, or revert the merge commit; the job keeps running either way and no data is lost.

Roll back when: The in-place update fails or leaves the job unhealthy, or worker count rises but the backlog does not start falling within about an hour.

### Alternatives not chosen

- Keep the 1/1 cap and raise the alert threshold or add retries: The data is wrong and stale, not just slow to alert; a threshold change does not restore processing capacity.
- Restart or recreate the scan-stream job instead of an in-place update: A restart does not change the autoscaling bounds, so the job would return to 1 worker; an in-place update is the same path the breaking change used and does not stop the job.
- Backfill raw.scan_events from the carrier API: The events were never lost; they are still in the subscription and will be written with their original event_ts once capacity returns.

### Later

- Configuration change: If finops still wants a Q4 cost cap on scan-stream, propose min_num_workers: 2 / max_num_workers: 4 as a separate reviewed change, based on the 24h baseline median of 2 and observed peak of 3, with a load test before rollout.
- Code change: Add a check that flags a Dataflow autoscaling change which lowers max_num_workers below the observed peak worker count, or an alert on subscription oldest_unacked_message_age that pages before the 1200s threshold is crossed.
- Data correction: Decide with the dashboard owner whether to backfill the missing mart.delivery_kpis kpi_hour rows for the 11:00-14:00 window with an explicit one-off insert, since agg_delivery_kpis cannot be safely repeated.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.rationale: 110; recommendation.impact: 3.5; recommendation.impact: 110; recommendation.steps[3]: 110; recommendation.risks[3].mitigation: 1.75; recommendation.validation[2].expected: 110

## Root cause
An in-place Dataflow update at 11:00Z applied commit 162a4521 ("finops: cap scan-stream autoscaling (Q4 cost review)"), which lowered scan-stream autoscaling from min 2 / max 10 workers to min 1 / max 1; the job has run on a single worker ever since, so it can no longer keep up with the normal scan-events publish rate and the subscription backlog grows continuously. [E18] [E18] [E7]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E12] [E12] [E20]

## Detection
The subscription backlog and Dataflow system lag are still climbing monotonically at 14:25Z, the streaming job has been stuck at a single worker since the 11:00Z in-place update, and raw.scan_events throughput has dropped by roughly two thirds, so tier-1 scan data is stale and no one has acted. [E13] [E12] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the backlog is still growing (oldest unacked message age 6300s and 274 undelivered messages at 14:25Z), the job is pinned at 1 worker, and raw.scan_events ingestion has fallen from ~110 to 36 rows/hour so downstream marts are being fed stale scan data. [E4] [E20] [E19]

## Impact
Scan events are being ingested at roughly one third of the normal rate (approx. 36 rows/hour in the 14:00Z hour vs ~110 before), the subscription holds 274 undelivered messages with the oldest 6300s old, and raw.scan_events plus the shipment marts built from it are progressively stale; if the one-worker cap stays in place the backlog will keep growing and the lag will exceed any SLA window. [E19] [E20] [E22]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion path (pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events -> composer/shipment_marts) is degraded and still degrading: the streaming job is capped at one worker, the subscription backlog is growing without bound, and raw.scan_events throughput has dropped by roughly two thirds, so tier-1 shipment scan data is stale and the SLA is at risk/breached; no evidence yet of wrong data or broad external customer impact. [E3] [E19] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600s at 11:41Z and rises in lockstep with the subscription backlog age from the same 11:15Z onset, i.e. the same stalled job. |
| ALR-12141130-713 | separate | TLS certificate expiry notice for the eta-api custom domain (20 days remaining, auto-renewal) is unrelated to the scan-stream backlog and predates the onset by 26 minutes with no causal link. |

## Causal chain
1. Commit 162a4521 caps scan-stream autoscaling at min_num_workers 1 / max_num_workers 1 (previously 2 / 10) for a Q4 cost review. (2026-12-14T10:10:00Z) [E18] [E16]
2. The change is applied as an in-place Dataflow job update on scan-stream. (2026-12-14T11:00:00Z) [E7]
3. Worker count drops from 2-3 to 1 and stays at 1, so processing capacity falls below the normal scan-events rate. (2026-12-14T11:00:00Z) [E12] [E12]
4. Undelivered messages begin to accumulate on the subscription and system lag starts climbing. (2026-12-14T11:00:00Z) [E20] [E13]
5. Oldest unacked message age crosses the 1200s threshold and the alert fires; the backlog keeps growing to 6300s. (2026-12-14T11:56:00Z) [E1] [E4]
6. raw.scan_events ingestion falls from ~110 to 72 and then 36 rows/hour, leaving downstream shipment marts stale. (2026-12-14T11:00:00Z) [E19] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a4521 lowers scan-stream autoscaling from min 2/max 10 to min 1/max 1. | E16 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; worker count drops to 1 and undelivered messages start to appear. | E7 |
| 2026-12-14T11:15:00Z | Oldest unacked message age and system lag first become anomalous (300s). | E4 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (observed 1200s). | E2 |
| 2026-12-14T11:56:00Z | Subscription backlog age alert fires at 1500s. | E1 |
| 2026-12-14T14:25:00Z | Backlog still growing: oldest unacked message age 6300s, 274 undelivered messages, job still on 1 worker. | E20 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling at 1 worker reduced capacity below the normal scan-events rate, causing the growing backlog and lag.. Worker count drops from 2-3 to 1 exactly at 11:00Z and stays at 1; undelivered messages and system lag start rising at the same time and grow monotonically while raw.scan_events throughput falls by roughly two thirds. [E18] [E12] [E20]
- **REFUTED**: An upstream surge or change at cloudrun/scan-ingestor or ext/trackhub-api increased scan-events volume or altered message shape, overwhelming the pipeline.. No ingestor or vendor errors appear in the warning/error logs, the provider status pages show no incidents, and the throughput drop in raw.scan_events is on the consumption side (job pinned at 1 worker) rather than an increase in input. [E5] [E8]
- **REFUTED**: A code defect in scan-stream (hot key in GroupByTrackingId) is the root cause of the stall.. The hot-key warning already appeared at 08:25Z, well before the onset, and system lag stayed at baseline (~10-23s) until the 11:00Z update, so the hot key did not cause the backlog. [E5] [E13]
- **REFUTED**: A GCP-side Dataflow/PubSub degradation in the region is stalling the job.. Provider status pages report no incidents in the window and the failure coincides exactly with our own in-place autoscaling update. [E8] [E7]

## Confidence and gaps
The change, its application time, the worker-count drop to 1 and the simultaneous onset of backlog and lag growth all line up, and competing causes (upstream surge, hot key, provider outage) are contradicted by logs, status pages and pre-onset metrics.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 110; symptom: 110; impact: 110; causal_chain[5]: 110

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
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
  > 4 log entries in [2026-12-14T07:56:00Z, 2026-12-14T14:30:00Z]
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > last=1.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 1.00
  > 2026-12-14T10:50:00Z 2.00
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
  > 2026-12-14T11:20:00Z 300.00
  > 2026-12-14T10:50:00Z 21.61
- **E16** (repo_log {'path': 'dataflow/scan_stream.yaml', 'since': '2026-12-01T00:00:00Z', 'limit': 10})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E18** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > +  max_num_workers: 1
  > -  min_num_workers: 2
- **E19** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS hr, COUNT(*) AS n, MAX(ingest_ts) AS max_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 06:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:58:42
  > 2026-12-14 14:00:00 | 36 | 2026-12-14 14:29:47
  > 2026-12-14 10:00:00 | 108 | 2026-12-14 10:59:40
- **E20** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:00:00Z'})
  > last=274.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 2.00
  > first at 2026-12-14T11:00:00Z value=2.00
- **E22** (query_warehouse {'sql': "SELECT MAX(updated_at) AS max_updated, MAX(last_scan_ts) AS max_last_scan, COUNT(*) FILTER (WHERE updated_at >= TIMESTAMP '2026-12-14 11:00:00') AS rows_since_11 FROM mart.fct_shipments"})
  > 2026-12-14 12:34:21

## Usage
LLM calls: 13, input tokens: 150985, output tokens: 11998, tool calls: 27 (triage 8), wall time: 53.3s.
