# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription rose from 0 to 6300 s and undelivered messages from 0 to 274 after 11:00Z, with scan-stream system lag reaching 6300 s; raw.scan_events ingest dropped from ~102-127 rows/hour to 72 and then 36, with the newest event at 12:39Z. |
| **Why** | The finops commit 162a452 capped scan-stream autoscaling from min 2 / max 10 workers to min 1 / max 1, and the change was applied in place at 11:00Z. With a single worker the job can no longer keep up with the normal scan-events rate, so the subscription backlog and system lag grow continuously. |
| **What to change** | Configuration change: Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then let the subscription backlog drain and re-run the shipment_marts runs that computed on stale raw.scan_events. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s), 2 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then let the subscription backlog drain and re-run the shipment_marts runs that computed on stale raw.scan_events. [E12] [E7] [E13]

Why this fixes it: The in-place job update at 11:00Z applied a cap that left scan-stream with exactly one worker, while the 24h baseline is 2 workers with peaks of 3. One worker cannot keep up with the normal scan-events rate, so undelivered messages and system lag grow continuously. Restoring the last setting known to work in the file that manages the job removes the capacity shortfall at its source and prevents the next deploy from re-applying the cap.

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

- `dataflow/scan_stream.yaml`: Revert the finops autoscaling cap to the values the job ran with before the 11:00Z in-place update, so scan-stream can scale to the observed demand of 2-3 workers.

Confirm first:

- [ ] Confirm no other change is bundled into the revert commit and that the deploy pipeline is the path that updates scan-stream in place.
- [ ] Confirm the scan-events subscription still holds the backlog (oldest unacked message under 2 hours old) so the messages will drain rather than be lost.

### Steps for the engineer

1. Review the revert of dataflow/scan_stream.yaml against HEAD (currently min_num_workers: 1 / max_num_workers: 1) and confirm no other change is bundled with it.
2. Commit and release through the normal deploy pipeline so scan-stream is updated in place, the same path that applied the cap at 11:00Z; do not stop or restart the job manually, since the queued messages are still in the subscription.
3. Within ~10-15 minutes confirm dataflow.googleapis.com/job/current_num_workers rises above 1 and pubsub.googleapis.com/subscription/num_undelivered_messages and dataflow.googleapis.com/job/system_lag begin to fall.
4. Wait for the backlog to drain (274 undelivered messages, oldest ~6300 s) and confirm oldest_unacked_message_age returns to ~0 and the newest event_ts in raw.scan_events tracks current time.
5. Once raw.scan_events is complete for the affected hours, re-run the shipment_marts runs from ~11:00Z onward in order (staging, fct_shipments, agg_delivery_kpis, dq_checks, publish_kpis), oldest first, so published KPIs are rebuilt from complete data.
6. Compare scan-ingestor publish counts against rows landed in raw.scan_events for the affected window and check raw.scan_events_dlq for anything routed there; if a gap exists, treat it as a separate rebuild from source.

### Impact of the change

scan-stream regains the capacity it had before 11:00Z, so the scan-events subscription backlog and system lag stop growing and drain, and raw.scan_events ingest returns to its normal ~102-127 rows/hour. shipment_marts runs from ~11:00Z onward must be re-run so published KPIs are rebuilt from complete data. Without this change the backlog and staleness keep growing linearly and downstream KPIs stay wrong while reporting success.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The in-place Dataflow update does not take effect and scan-stream stays at one worker, leaving the backlog growing. | low | Check current_num_workers within ~15 minutes; if it is still 1 or lag has not started falling within ~20 minutes, escalate to the Dataflow/platform owners rather than tuning further. |
| Restoring max_num_workers: 10 re-opens the Q4 cost concern that motivated the cap. | medium | Accept the cost for the duration of the incident and size a demand-based cap from the post-recovery worker series as a separate change. |
| Some scan events were dropped rather than queued, so draining the backlog does not fully restore raw.scan_events. | low | After recovery compare ingestor publish counts with rows landed in raw.scan_events for the affected window and inspect raw.scan_events_dlq; rebuild from source if a gap is found. |
| Re-running shipment_marts while the backlog is still draining would recompute on partially stale input. | medium | Only re-run the marts after oldest_unacked_message_age is back near 0 and raw.scan_events max event_ts is current. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow.googleapis.com/job/current_num_workers for scan-stream after the update | rises above 1 within ~10-15 minutes, consistent with the baseline median of 2 |
| pubsub.googleapis.com/subscription/num_undelivered_messages and dataflow.googleapis.com/job/system_lag for scan-stream | both start falling from 274 messages and 6300 s and return near baseline (0 messages, ~17 s lag) |
| Hourly row count and MAX(event_ts) in raw.scan_events | hourly ingest returns to the ~102-127 rows/hour range and max event_ts tracks current time instead of 12:39Z |
| shipment_marts task instances and dq_checks after the re-run | re-run tasks succeed and dq_checks pass on data covering the affected hours |

### Rollback

Revert the commit to dataflow/scan_stream.yaml and release through the same pipeline to restore min_num_workers: 1 / max_num_workers: 1.

Roll back when: current_num_workers stays at 1 or backlog and system_lag have not begun to fall within ~20 minutes of the update, or the job shows errors after the in-place update.

### Alternatives not chosen

- Raise the Pub/Sub backlog alert threshold or add retries to the consumer.: Neither changes the fact that one worker cannot keep up; the backlog and stale data would keep growing.
- Stop and restart scan-stream with a new worker count.: A stop without drain risks the queued messages and is a larger action than an in-place autoscaling update, which is the path that applied the cap.
- Pick a tighter cap such as min 2 / max 4 now to satisfy the cost review.: The observed baseline demand is 2-3 workers; sizing a cap should be done from post-recovery measurements as a separate change, not guessed during the incident.

### Later

- Configuration change: Re-do the Q4 cost review for scan-stream against measured post-recovery worker demand and pick a cap that still lets the job keep up (for example min 2 / max 4), as a separate measured change.
- Code change: Add a freshness assertion on raw.scan_events max event_ts to the shipment_marts DQ checks so marts fail instead of publishing KPIs on stale input.
- Configuration change: Require a load/lag check before autoscaling changes are applied in place to streaming jobs, and alert on system_lag well before the 20-minute backlog threshold.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The finops commit 162a452 capped scan-stream autoscaling from min 2 / max 10 workers to min 1 / max 1, and the change was applied in place at 11:00Z. With a single worker the job can no longer keep up with the normal scan-events rate, so the subscription backlog and system lag grow continuously. [E12] [E7] [E13]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 (finops: cap scan-stream autoscaling), applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E13] [E13] [E14]

## Detection
A real, still-growing backlog on the tier-1 scan-events subscription caused by an applied autoscaling cap that left scan-stream with a single worker; data is not being ingested at the normal rate and downstream marts are computing on stale input. [E7] [E13] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The subscription backlog and system lag were still climbing at the last metric point (14:25Z) and raw.scan_events ingest has fallen well below normal with the newest event at 12:39Z, so data is still missing/stale for consumers. [E14] [E15] [E18]

## Impact
Roughly 1h50m of scan events (approx.) are not yet in raw.scan_events as of 14:30Z; hourly ingest fell from ~102-127 rows to 72 and 36. shipment_marts tasks still report success, so downstream KPIs are being published on stale input without failing. If unaddressed the backlog and staleness keep growing linearly. [E18] [E18] [E20]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion path (pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events -> shipment_marts) is degraded with an ongoing SLA breach: backlog age 6300 s and still growing, ingest roughly halved, and downstream marts silently computing on stale data. No evidence of wrong values or external customer-facing errors yet, so SEV2 rather than SEV1. [E3] [E15] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossed 600 s at 11:41Z, 15 min before the backlog alert, and the same lag series rises from 19 s to 6300 s starting 11:15Z after the worker cap was applied. |
| ALR-12141130-713 | separate | TLS certificate expiry notice for the eta-api custom domain (20 days to expiry, automatic renewal) is unrelated to the scan-events backlog and scan-stream capacity. |

## Causal chain
1. Commit 162a452 changes scan_stream.yaml autoscaling from min 2 / max 10 workers to min 1 / max 1. (2026-12-14T10:10:00Z) [E12]
2. The change is applied in place to the running scan-stream job at 11:00Z. (2026-12-14T11:00:00Z) [E7]
3. scan-stream worker count drops from 2-3 to exactly 1 and stays there. (2026-12-14T11:00:00Z) [E13] [E13]
4. With one worker the job falls behind the normal event rate: undelivered messages and system lag start rising immediately. (2026-12-14T11:00:00Z) [E14] [E15]
5. Oldest unacked message age crosses 1200 s and the backlog alert fires; lag and backlog keep climbing to 6300 s / 274 messages. (2026-12-14T11:56:00Z) [E1] [E4] [E14]
6. raw.scan_events ingest falls to 72 rows/hour and then 36, with the newest event at 12:39Z, while shipment_marts tasks still succeed on stale input. (2026-12-14T14:00:00Z) [E18] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a452 caps scan-stream autoscaling to 1 worker (finops cost review). | E12 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; worker count drops to 1. | E7 |
| 2026-12-14T11:00:00Z | Undelivered messages on scan-events begin to accumulate (2). | E14 |
| 2026-12-14T11:15:00Z | scan-stream system lag jumps from ~19 s to 300 s and oldest unacked age reaches 300 s. | E15 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (1200 s). | E2 |
| 2026-12-14T11:56:00Z | scan-events subscription backlog age alert fires at 1500 s. | E1 |
| 2026-12-14T14:25:00Z | Backlog still growing: oldest unacked age 6300 s, 274 undelivered messages, 1 worker. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling to 1 worker reduced capacity below the normal event rate, causing the growing backlog and lag.. The commit changed max_num_workers 10->1, the update was applied at 11:00Z, workers dropped to exactly 1 and stayed there, and backlog/lag began rising at the same time while demand was unchanged. [E12] [E13] [E14]
- **REFUTED**: An upstream surge or behaviour change from scan-ingestor / trackhub-api overwhelmed an otherwise unchanged pipeline.. scan-ingestor poll volumes were normal (5-14 fetched/published per cycle) with cursor_lag_s=0 across 11:00Z, and no vendor status incidents were reported. [E17] [E17] [E8]
- **REFUTED**: A code defect in scan-stream (hot key in GroupByTrackingId) is stalling processing independent of the config change.. The same hot-key warning fired at 08:25Z with no lag, no scan-stream code changed in the window, and the lag onset coincides with the worker cap rather than the warning. [E5] [E9]
- **REFUTED**: The alert is a transient blip that self-recovered with no lasting data damage (false alarm).. Backlog and lag were still rising at the last metric point (14:25Z) and raw.scan_events ingest is well below normal with the newest event at 12:39Z. [E14] [E15] [E18]

## Confidence and gaps
The change, its application time, the resulting worker count of 1, and the simultaneous onset of backlog and lag are all directly observed, and demand-side alternatives are refuted by ingestor logs and status pages.

Playbooks used: infra_config_change, api_dependency, application_code_defect, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > [ALR-12141141-550] 2026-12-14T11:41:00Z dataflow/scan-stream: scan-stream system lag
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > pubsub/scan-events
  type: pubsub_topic
  tier: 1
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
  > last=6300.00 at 2026-12-14T14:25:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > 2026-12-14T08:25:00Z WARNING dataflow/scan-stream: Hot key detected in step GroupByTrackingId
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E9** (repo_log {'since': '2026-12-10T00:00:00Z', 'limit': 20})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E12** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  min_num_workers: 2
-  max_num_workers: 10
+  min_num_workers: 1
+  max_num_workers: 1
  > -  max_num_workers: 10
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:00:00Z'})
  > baseline (24h before window start): median=2.00 MAD=0.1 n=288
  > last=1.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 1.00
  > 2026-12-14T10:00:00Z 3.00
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:00:00Z'})
  > last=274.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:00:00Z value=2.00; last at 2026-12-14T14:25:00Z value=274.00
  > 2026-12-14T11:00:00Z 2.00
  > first at 2026-12-14T11:00:00Z value=2.00
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:00:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:15:00Z 300.00
- **E17** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T08:00:00Z', 'limit': 20})
  > 2026-12-14T11:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=8 published=8 cursor_lag_s=0
  > 2026-12-14T12:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=14 published=14 cursor_lag_s=0
- **E18** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS hr, COUNT(*) AS rows, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 05:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:26:42
  > 2026-12-14 14:00:00 | 36 | 2026-12-14 12:39:23
  > 2026-12-14 13:00:00 | 72 | 2026-12-14 12:23:47
  > 2026-12-14 10:00:00 | 108 | 2026-12-14 10:53:16
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T08:00:00Z', 'limit': 10})
  > shipment_marts.dq_checks success: 7

## Usage
LLM calls: 11, input tokens: 137753, output tokens: 11425, tool calls: 23 (triage 8), wall time: 49.0s.
