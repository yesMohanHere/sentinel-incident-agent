# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription rose from a 0 s baseline to 6300 s (alert fired at 1500 s), with scan-stream system lag climbing in lockstep from ~20 s to 6300 s and undelivered messages accumulating to 274; the job is processing at roughly two-thirds of its previous rate. |
| **Why** | Commit 162a4521 ('finops: cap scan-stream autoscaling') lowered dataflow/scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1, and the change was applied in place to the running scan-stream job at 11:00Z. With a single worker the job's throughput dropped below the steady incoming scan volume, so the subscription backlog and system lag grow without bound. |
| **What to change** | Configuration change: Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then apply it to the running job so the single-worker cap that is throttling throughput is removed. **(PROPOSED, NOT APPLIED)** |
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

Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min 1 / max 1 back to min 2 / max 10, then apply it to the running job so the single-worker cap that is throttling throughput is removed. [E13] [E7] [E14]

Why this fixes it: The backlog is not caused by a demand spike or a provider fault: the only change in the window is commit 162a4521, which lowered the job's autoscaling bounds to 1/1 and was applied in place to the running job at 11:00Z. Worker count dropped from its 2-3 baseline to exactly 1 at that minute and stayed pinned, landed rows fell from ~110/h to 72/h while the ingestor kept publishing with cursor_lag_s=0, and system lag plus oldest_unacked_message_age grew monotonically from then on. Restoring the previous bounds (2-10) removes the throughput ceiling, so the job can drain the existing backlog; the cost-review goal is preserved because THROUGHPUT_BASED autoscaling still scales down to the 2-worker floor when idle, and the floor is what the 24h baseline shows the job actually needs.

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

- `dataflow/scan_stream.yaml`: Restore the autoscaling bounds that were in place before commit 162a4521 (min 2, max 10). This is the last value known to work: the 24h baseline worker count is median 2 with peaks of 3, and the job kept up with ~110 rows/h at those bounds. Keeping THROUGHPUT_BASED means the job still scales down to 2 when idle, so the cost intent is retained without starving throughput.

Confirm first:

- [ ] Confirm with the author of the Q4 cost review that restoring the 2-worker floor is acceptable, since the cap was a deliberate cost decision.
- [ ] Confirm no other change to scan-stream or scan-events-dataflow was made between 11:00Z and now that would also need reverting.

### Steps for the engineer

1. Review the one-line revert in dataflow/scan_stream.yaml and confirm with the author of the Q4 cost review that the 2-worker floor is acceptable; the floor is the minimum the baseline shows the job needs.
2. Merge the change and let the normal deployment path apply it to the running scan-stream job (the same in-place update mechanism that applied the cap), or apply the equivalent autoscaling update to the job directly if the pipeline is not triggered by the merge.
3. Watch dataflow/scan-stream current_num_workers rise above 1 and system_lag fall; the backlog drains at roughly the excess of processing rate over the ~110 rows/h arrival rate, so expect the 6300 s lag to take on the order of an hour or two to clear, not minutes.
4. Once oldest_unacked_message_age on scan-events-dataflow is back under the 1200 s alert threshold and num_undelivered_messages is near zero, confirm raw.scan_events ingest_ts is current again.
5. No re-run of scan-stream is needed: the job consumes the subscription backlog itself, so the late rows land automatically. Do not re-run the shipment_marts DAG to catch up: agg_delivery_kpis.sql inserts a row stamped with CURRENT_TIMESTAMP() each run, so a manual run would add a duplicate KPI row for the current hour and still not backfill the missed hours. The hourly schedule (15 * * * *) will pick up the late-arriving scans on its next run; if the dashboard needs the missed hours, that is a separate decision for the data-eng owner.
6. Confirm the alert ALR-12141155-140 resolves on its own once the backlog age drops below the threshold.

### Impact of the change

scan-stream regains its previous 2-10 worker range, so it can process the ~110 scan events/h arrival rate again and drain the 274-message backlog; raw.scan_events ingest latency returns from ~105 minutes to near real time and shipment_marts stops reading stale scans. Cost returns to the pre-change level. If nothing is done, the backlog and lag keep growing without bound and the delay keeps increasing by about 5 minutes every 5 minutes.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cost increase from running 2-10 workers instead of 1, which is what the Q4 cost review was trying to avoid. | medium | THROUGHPUT_BASED autoscaling still scales down to the 2-worker floor when idle; the 2-worker floor matches the 24h baseline, so the increase is bounded to the pre-change cost. Agree the floor with the cost-review owner before merging. |
| The in-place update restarts or drains the job and briefly interrupts processing. | low | The cap itself was applied as an in-place update at 11:00Z without data loss; apply the revert the same way and watch the job state and raw.scan_events ingest_ts during the update. |
| The backlog does not drain because a second, independent bottleneck (e.g. a hot key as in INC-2291) is also limiting throughput. | low | If system_lag does not fall within ~30 minutes of workers rising above 1, treat it as a separate investigation and check for hot keys before making further config changes. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow/scan-stream current_num_workers after the update | rises above 1 (2 or more) within a few minutes, instead of staying pinned at 1.00 |
| dataflow/scan-stream system_lag | stops climbing and falls from 6300 s toward the ~20 s baseline |
| pubsub/scan-events oldest_unacked_message_age and num_undelivered_messages | age drops below the 1200 s alert threshold and undelivered count falls from 274 toward 0 |
| hourly row count in raw.scan_events by ingest_ts | returns to roughly 110 rows/h from the current 72 rows/h |
| alert ALR-12141155-140 | resolves once the backlog age stays under threshold |

### Rollback

Revert dataflow/scan_stream.yaml to min_num_workers 1 / max_num_workers 1 and apply the same in-place autoscaling update to the scan-stream job.

Roll back when: If the cost-review owner rejects the 2-worker floor, or if the update causes the job to fail or raw.scan_events ingest_ts to stop advancing.

### Alternatives not chosen

- Leave the cap at 1 worker and instead raise the alert threshold or add retries.: That hides the symptom; the job still cannot keep up with the arrival rate, so the backlog and the data delay keep growing.
- Restore only max_num_workers to 10 and leave min_num_workers at 1.: The 24h baseline shows the job needs a floor of 2 to keep up; with a floor of 1 it can still be pinned at one worker and fall behind again.
- Re-run the shipment_marts DAG to catch up the marts.: agg_delivery_kpis.sql inserts a CURRENT_TIMESTAMP()-stamped row per run, so a manual run adds a duplicate KPI row for the current hour and does not backfill the missed hours; the real fix is restoring throughput so the scans arrive.

### Later

- Configuration change: Add a guard so autoscaling bounds on streaming jobs cannot be lowered below the observed baseline worker count without a load check (e.g. a CI check on dataflow/*.yaml comparing min_num_workers against the last 24h median current_num_workers).
- Code change: Make sql/agg_delivery_kpis.sql idempotent per hour (delete-or-merge on kpi_hour, or derive kpi_hour from the data rather than CURRENT_TIMESTAMP()) so a catch-up run cannot create duplicate KPI rows.
- Configuration change: Add a Cloud Monitoring alert on dataflow/scan-stream system_lag or current_num_workers pinned at max_num_workers, so a throughput ceiling is caught before the 20-minute backlog-age alert fires.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.impact: 110; recommendation.impact: 105; recommendation.steps[2]: 110; recommendation.changes[0].explanation: 110; recommendation.validation[3].expected: 110

## Root cause
Commit 162a4521 ('finops: cap scan-stream autoscaling') lowered dataflow/scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1, and the change was applied in place to the running scan-stream job at 11:00Z. With a single worker the job's throughput dropped below the steady incoming scan volume, so the subscription backlog and system lag grow without bound. [E13] [E7] [E14]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E14] [E14] [E20]

## Detection
A real, still-unresolved degradation: an in-place Dataflow update capped scan-stream at one worker at 11:00Z, and system lag, subscription backlog age and undelivered message count have grown monotonically since, with no recovery and no one acting. [E7] [E15] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The backlog is still growing at the investigation clock: oldest_unacked_message_age reached 6300 s at 14:25Z and num_undelivered_messages 274, with the job pinned at 1 worker, so consumers are being served data that is roughly 105 minutes stale and falling further behind. [E4] [E16] [E14]

## Impact
Shipment scan events are landing in raw.scan_events roughly 105 minutes late and the delay is increasing by about 5 minutes every 5 minutes; downstream shipment_marts and any consumer of scan_events see stale data. No records are lost so far (raw.scan_events max ingest_ts 14:29:47Z, mart.fct_shipments still updating at 14:25:20Z), but the backlog (274 undelivered messages) will keep growing until worker capacity is restored. [E16] [E21] [E20]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: A tier-1 streaming pipeline (scan-stream, feeding tier-1 raw.scan_events and composer/shipment_marts) is degraded and still falling behind: staleness is ~105 minutes and growing, so freshness SLAs for shipment data are breached or at imminent risk, while no data appears lost and the blast radius is contained to this chain. [E3] [E4] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag crossing 600 s at 11:41Z is the same backlog, driven by the same single-worker cap; system_lag and oldest_unacked_message_age move identically from 11:15Z. |
| ALR-12141130-713 | separate | eta-api managed certificate expiring in 20 days with automatic renewal is an unrelated P4 notice, not caused by the scan-stream capacity change. |

## Causal chain
1. Commit 162a4521 caps scan-stream autoscaling at one worker (min 1, max 1) instead of 2-10. (2026-12-14T10:10:00Z) [E13] [E9]
2. The change is applied in place to the running streaming job at 11:00Z. (2026-12-14T11:00:00Z) [E7]
3. Worker count drops from its usual 2-3 to exactly 1 and stays pinned at the new cap. (2026-12-14T11:00:00Z) [E14] [E14]
4. With one worker the job cannot keep up with unchanged input (scan-ingestor still publishing 7-14 messages per poll with cursor_lag_s=0), so landed rows fall from ~110/h to 72/h. (2026-12-14T11:00:00Z) [E12] [E20]
5. System lag and subscription oldest_unacked_message_age climb monotonically from 11:15Z, and undelivered messages accumulate. (2026-12-14T11:15:00Z) [E15] [E16]
6. Oldest unacked message age exceeds 1200 s for 10 minutes and the P2 alert fires. (2026-12-14T11:56:00Z) [E1] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a4521 caps scan-stream autoscaling at 1 worker (min 1, max 1). | E9 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; worker count drops to 1. | E7 |
| 2026-12-14T11:00:00Z | Undelivered messages on the subscription begin to accumulate (2 at 11:00Z). | E16 |
| 2026-12-14T11:15:00Z | System lag and oldest unacked message age jump to 300 s and then grow linearly. | E15 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires at 1200 s. | E2 |
| 2026-12-14T11:56:00Z | Subscription backlog age alert fires at 1500 s. | E1 |
| 2026-12-14T14:25:00Z | Backlog still growing: oldest unacked age 6300 s, 274 undelivered messages, 1 worker. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling at one worker reduced capacity below the incoming volume, so the job cannot keep up.. The diff shows max_num_workers 10 -> 1 and min_num_workers 2 -> 1; workers fell from 2-3 to exactly 1 at 11:00Z and stayed there, landed rows dropped from ~110/h to 72/h, and lag/backlog grew monotonically from 11:15Z while input volume was unchanged. [E13] [E14] [E20]
- **REFUTED**: Upstream ingestion (scan-ingestor / trackhub-api) sent a burst or bad records that overwhelmed a healthy job.. scan-ingestor polls stayed at 7-14 messages per cycle with cursor_lag_s=0 across the whole window, so demand did not rise; the change was on the supply side. [E12] [E12]
- **REFUTED**: A hot key in GroupByTrackingId (as in INC-2291) caused the throughput collapse.. The hot-key warning already fired at 08:25Z while system lag was still ~11-23 s, and the earlier incident's fix (key salting) is in place; the lag onset coincides with the worker cap, not the warning. [E5] [E18] [E15]
- **REFUTED**: A GCP Pub/Sub or Dataflow regional degradation stalled processing.. No status-page incidents overlap the window, and only this one workload is affected while the worker count change explains the timing exactly. [E8] [E14]

## Confidence and gaps
The configuration diff, the in-place apply event, the worker-count step at the same minute, the drop in landed rows and the monotonic lag/backlog growth are all directly observed and mutually consistent; demand and provider causes are excluded by evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 105; impact: 105; severity_rationale: 105

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1500.0
  > "fired_at": "2026-12-14T11:56:00Z"
  > "condition": "value \> 1200 seconds for 10 minutes"
- **E2** (list_alerts {})
  > scan-stream system lag: threshold crossed.
- **E3** (get_topology {'component': 'pubsub/scan-events', 'depth': 3})
  > - dataflow/scan-stream (tier 1, dataflow_job)
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E9** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 20})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E12** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T09:00:00Z', 'limit': 20})
  > fetched=14 published=14 cursor_lag_s=0
  > fetched=7 published=7 cursor_lag_s=0
- **E13** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  max_num_workers: 10
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > last=1.00 at 2026-12-14T14:25:00Z
  > baseline (24h before window start): median=2.00 MAD=0.1 n=288
  > 2026-12-14T11:00:00Z 1.00
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00; last at 2026-12-14T14:25:00Z value=6300.00
  > first at 2026-12-14T11:15:00Z value=300.00
  > 2026-12-14T08:20:00Z 11.02
- **E16** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T08:00:00Z'})
  > first at 2026-12-14T11:00:00Z value=2.00; last at 2026-12-14T14:25:00Z value=274.00
  > last=274.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 2.00
- **E18** (search_tickets {'query': 'scan-stream autoscaling', 'limit': 10})
  > Fix: added key salting.
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-14 08:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 10:00:00 | 108
  > 2026-12-14 11:00:00 | 72
- **E21** (query_warehouse {'sql': "SELECT 'raw.scan_events' AS tbl, COUNT(*) AS rows, MAX(ingest_ts) AS max_ts FROM raw.scan_events UNION ALL SELECT 'mart.fct_shipments', COUNT(*), MAX(updated_at) FROM mart.fct_shipments"})
  > raw.scan_events | 24846 | 2026-12-14 14:29:47

## Usage
LLM calls: 11, input tokens: 136582, output tokens: 11254, tool calls: 27 (triage 8), wall time: 51.6s.
