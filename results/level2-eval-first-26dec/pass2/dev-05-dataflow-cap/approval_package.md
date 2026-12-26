# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription rose from 0 to 1500s at the alert time and to 6300s by 14:25Z, with scan-stream system lag also breaching its threshold; raw.scan_events rows are arriving about two hours late while hourly volumes stay normal. |
| **Why** | Commit 162a4521 ('finops: cap scan-stream autoscaling (Q4 cost review)') changed dataflow/scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to 1 / 1, and the in-place Dataflow update at 11:00Z applied it. With demand unchanged, the job was pinned to a single worker, so it could no longer keep up with the scan-events subscription and the backlog age grew monotonically. |
| **What to change** | Configuration change: Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min_num_workers 1 / max_num_workers 1 back to 2 / 10, and apply it as an in-place Dataflow job update so the job can drain the scan-events backlog. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Restore scan-stream autoscaling in dataflow/scan_stream.yaml from min_num_workers 1 / max_num_workers 1 back to 2 / 10, and apply it as an in-place Dataflow job update so the job can drain the scan-events backlog. [E12] [E7] [E13]

Why this fixes it: The job was pinned to a single worker by commit 162a4521 and the in-place update at 11:00Z, while demand stayed at baseline (2 workers, peaks of 3). With one worker the job cannot keep up with the scan-events-dataflow subscription, so oldest_unacked_message_age grows monotonically and raw.scan_events lands hours late. Restoring the last settings known to work removes the capacity cap that is the root cause; the backlog then drains on its own and the stale mart hours can be re-run.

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

- `dataflow/scan_stream.yaml`: Revert the Q4 cost-review cap to the last values known to work (baseline median 2 workers, peaks of 3), so the job can drain the subscription again and the next deploy does not re-pin it to one worker.

Confirm first:

- [ ] Confirm the finops owner accepts a temporary raise of the scan-stream worker cap for the duration of the incident.
- [ ] Confirm the Cloud Build deploy path will apply the YAML change as an in-place Dataflow job update and is not blocked by a cost policy gate.

### Steps for the engineer

1. Review the revert of dataflow/scan_stream.yaml against commit 162a4521 and confirm no other file sets scan-stream autoscaling (repo_grep shows only this file).
2. Confirm with the finops owner that raising the cap is acceptable for the duration of the incident; if a cap must stay, agree a value validated against peak demand (e.g. max_num_workers 4) rather than 1.
3. Deploy the change through the same Cloud Build path that applied the 11:00Z in-place update, and confirm the Dataflow job update log line reports autoscaling options changed.
4. Watch dataflow.googleapis.com/job/current_num_workers rise above 1 and pubsub.googleapis.com/subscription/oldest_unacked_message_age stop climbing, then fall toward 0 as the backlog drains.
5. Wait until raw.scan_events has complete hourly partitions through the current hour (the 13:00Z and 14:00Z hours had not landed), then re-run shipment_marts for every hour computed from stale raw data, at minimum from the 11:00Z hour onward, and re-check dq_checks.
6. Confirm raw.scan_events_dlq still has 0 rows after the drain so no rows were lost while the job was capped.

### Impact of the change

scan-stream regains worker capacity, the scan-events-dataflow backlog drains, and raw.scan_events catches up so shipment_marts can be re-run on complete data. If nothing is done, oldest_unacked_message_age keeps growing past 6300s and delivery KPIs stay stale.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cost increases while the job runs at 2-10 workers during the drain. | medium | Agree the temporary cap with the finops owner before deploy and revert to a demand-validated cap once the backlog is drained. |
| The deploy is blocked by a finops policy gate, leaving the job pinned at one worker. | medium | Confirm the gate with the finops owner first; if blocked, escalate to the Dataflow and finops owners rather than raising the cap unilaterally. |
| shipment_marts re-runs overlap with hours still draining and read incomplete raw data again. | medium | Re-run only after oldest_unacked_message_age is near 0 and the hourly partitions for 13:00Z and 14:00Z are present. |
| The in-place update does not take effect and workers stay at 1. | low | Check current_num_workers within a few minutes of the update; if it stays at 1, escalate to the Dataflow owner. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow.googleapis.com/job/current_num_workers for dataflow/scan-stream after the update | rises above 1 within a few minutes and stays at or above the baseline median of 2 |
| pubsub.googleapis.com/subscription/oldest_unacked_message_age for pubsub/scan-events | stops climbing and falls toward 0 as the backlog drains |
| Hourly row counts in raw.scan_events for the 13:00Z and 14:00Z hours | both hours present with counts in line with the normal hourly baseline |
| shipment_marts re-runs and dq_checks for the re-run hours | runs succeed and dq_checks success count matches the normal 15 |
| Row count in raw.scan_events_dlq | 0 rows, no loss during the capped period |

### Rollback

Revert dataflow/scan_stream.yaml to min_num_workers 1 / max_num_workers 1 and apply the same in-place Dataflow job update.

Roll back when: current_num_workers stays at 1 after the update, or oldest_unacked_message_age is still rising 30 minutes after the revert, or the finops owner rejects the raised cap.

### Alternatives not chosen

- Set max_num_workers to a smaller demand-validated value such as 4 instead of restoring 10.: It may be a reasonable cost compromise, but it is a new value not known to work; restore the last working setting first and let the cost owner tune it after the drain.
- Leave the cap and wait for the backlog to drain at one worker.: The backlog age is still climbing at the investigation clock and the job is pinned at 1 worker, so it will not drain on its own.
- Re-run shipment_marts now without changing the job.: The raw data is still late, so re-runs would read the same stale hours and the backlog would keep growing.

### Later

- Configuration change: Have the finops owner set a cost cap validated against observed peak demand (baseline median 2 workers, peaks of 3) instead of 1/1, and add a review step so autoscaling floors are not set below measured demand.
- Code change: Add an alert on dataflow.googleapis.com/job/current_num_workers dropping below the baseline floor, so a capacity cap is caught before the subscription backlog alert fires.
- Code change: Add a freshness check on raw.scan_events hourly partitions so shipment_marts fails or warns when it reads an incomplete hour instead of succeeding on stale data.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Commit 162a4521 ('finops: cap scan-stream autoscaling (Q4 cost review)') changed dataflow/scan_stream.yaml from min_num_workers 2 / max_num_workers 10 to 1 / 1, and the in-place Dataflow update at 11:00Z applied it. With demand unchanged, the job was pinned to a single worker, so it could no longer keep up with the scan-events subscription and the backlog age grew monotonically. [E12] [E7] [E13]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 'finops: cap scan-stream autoscaling (Q4 cost review)', applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E13] [E12] [E4]

## Detection
A real, still-unresolved incident: the scan-events subscription backlog age crossed the threshold and keeps growing, the Dataflow job is capacity-capped at one worker, and raw data plus downstream marts are stale. Nothing recovered on its own and no one has acted. [E1] [E4] [E7]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The backlog age is still climbing at the investigation clock (6300s at 14:25Z), the job is still pinned at 1 worker, and raw.scan_events is landing roughly two hours late with the 13:00 and 14:00 hours not yet ingested, so downstream marts are serving stale data. [E4] [E13] [E19]

## Impact
Scan events are delayed by roughly two hours: the 11:00Z hour only finished landing at 13:08Z and the 12:00Z hour at 14:29Z, while the 13:00Z and 14:00Z hours have not landed at all. shipment_marts runs still succeed but read stale raw data, so delivery KPIs are stale. No rows are lost or duplicated (DLQ has 0 rows) and the backlog will drain once worker capacity is restored; if left unaddressed the lag keeps growing. [E19] [E20] [E16]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: A tier-1 streaming pipeline (scan-stream, feeding tier-1 raw.scan_events and composer/shipment_marts) is degraded and not recovering: the backlog age is still growing past 20 minutes and raw data is landing about two hours late, so tier-1 marts are served stale data. No data is lost (DLQ empty) and no failed runs exist, so this is a broken/degraded tier-1 pipeline with SLA at risk rather than wrong customer-facing data. [E3] [E4] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | scan-stream system lag breaching 600s is the direct consequence of the same worker-capacity cut that grew the subscription backlog; it fired 15 minutes before the backlog alert. |
| ALR-12141130-713 | separate | A P4 notice that the eta-api managed certificate expires in 20 days with automatic renewal; unrelated to scan-stream capacity and not explained by the causal chain. |

## Causal chain
1. Commit 162a4521 caps scan-stream autoscaling: min_num_workers 2->1 and max_num_workers 10->1 in dataflow/scan_stream.yaml. (2026-12-14T10:10:00Z) [E12] [E9]
2. The change is applied as an in-place Dataflow job update to scan-stream at 11:00Z. (2026-12-14T11:00:00Z) [E7]
3. scan-stream worker count drops from 2-3 to exactly 1 and stays pinned at 1, while ingestor event volume remains at baseline. (2026-12-14T11:00:00Z) [E13] [E14]
4. With one worker the job cannot drain the subscription: oldest_unacked_message_age starts rising at 11:15Z and system lag breaches 600s at 11:41Z. (2026-12-14T11:15:00Z) [E4] [E2]
5. Backlog age passes 1200s for 10 minutes and the alert fires at 11:56Z; it keeps growing to 6300s by 14:25Z. (2026-12-14T11:56:00Z) [E1] [E4]
6. raw.scan_events rows land about two hours late, so shipment_marts runs succeed on stale raw data. (2026-12-14T13:08:08Z) [E19] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a4521 'finops: cap scan-stream autoscaling (Q4 cost review)' changes min/max workers to 1. | E12 |
| 2026-12-14T11:00:00Z | In-place Dataflow update applied to scan-stream; worker count drops to 1. | E7 |
| 2026-12-14T11:15:00Z | First anomalous oldest_unacked_message_age (300s). | E4 |
| 2026-12-14T11:41:00Z | scan-stream system lag alert fires (observed 1200s). | E2 |
| 2026-12-14T11:56:00Z | scan-events subscription backlog age alert fires (observed 1500s). | E1 |
| 2026-12-14T13:08:08Z | 11:00Z scan_events hour finishes landing, about two hours late. | E19 |
| 2026-12-14T14:25:00Z | Backlog age reaches 6300s and worker count is still 1. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update capping scan-stream autoscaling (min 2->1, max 10->1) cut worker capacity below normal demand, so the job cannot drain scan-events-dataflow.. The worker count drops to exactly 1 at 11:00Z and stays pinned there, the backlog age starts rising 15 minutes later and grows monotonically, and demand is unchanged. [E13] [E12] [E4]
- **REFUTED**: Upstream ingestion (scan-ingestor / ext/trackhub-api) increased or corrupted event volume, overwhelming a healthy job.. ingestor_events_published shows no anomalous points against the 24h baseline, and hourly raw.scan_events volumes stay in the normal 100-143 range. [E14] [E19]
- **REFUTED**: A code defect in scan-stream (hot key in GroupByTrackingId) slowed processing.. The hot-key warning already appeared at 08:25Z with no backlog, no scan-stream code change exists in the repo log, and the backlog only starts after the 11:00Z autoscaling update. [E5] [E9]
- **REFUTED**: A GCP Dataflow/PubSub degradation in the region stalled the job.. No status-page incidents overlap the window, and the job's own worker count shows the capacity cut rather than a platform fault. [E8] [E13]

## Confidence and gaps
The trigger (commit 162a4521), its application (in-place update at 11:00Z), the measured capacity change (workers pinned at 1), the unchanged demand, and the resulting backlog growth and late raw data all line up in time and mechanism; competing causes are refuted by direct evidence.

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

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
  > anomalous points (robust z\>5): 39; first at 2026-12-14T11:15:00Z value=300.00
  > last=6300.00 at 2026-12-14T14:25:00Z
  > first at 2026-12-14T11:15:00Z value=300.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T07:56:00Z', 'limit': 25})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-12T23:56:00Z'})
  > Updated streaming job scan-stream in place (update=true): autoscaling options changed
- **E8** (get_service_health {'start': '2026-12-13T11:56:00Z'})
  > No status-page incidents overlapping [2026-12-13T11:56:00Z, 2026-12-14T14:30:00Z]
- **E9** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 20})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E12** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  max_num_workers: 10
  > +  max_num_workers: 1
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T08:00:00Z'})
  > 2026-12-14T11:00:00Z 1.00
  > last=1.00 at 2026-12-14T14:25:00Z
  > baseline (24h before window start): median=2.00 MAD=0.1 n=288
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T08:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T00:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 15
- **E19** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', event_ts) AS hr, COUNT(*) AS n, MAX(ingest_ts) AS max_ingest FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-14 05:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 12:00:00 | 101 | 2026-12-14 14:29:47
  > 2026-12-14 11:00:00 | 143 | 2026-12-14 13:08:08
  > 2026-12-14 09:00:00 | 124 | 2026-12-14 10:04:36
- **E20** (query_warehouse {'sql': "SELECT COUNT(*) AS dlq_rows, MIN(ingest_ts) AS first_ts, MAX(ingest_ts) AS last_ts FROM raw.scan_events_dlq WHERE ingest_ts >= TIMESTAMP '2026-12-14 00:00:00'"})
  > dlq_rows | first_ts | last_ts

## Usage
LLM calls: 12, input tokens: 148116, output tokens: 10467, tool calls: 22 (triage 8), wall time: 47.9s.
