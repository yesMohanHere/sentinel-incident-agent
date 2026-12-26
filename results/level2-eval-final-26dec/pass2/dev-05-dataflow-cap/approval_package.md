# Approval package: scan-events subscription backlog age

*Alert ALR-12141155-140 fired 2026-12-14T11:56:00Z; investigated at 2026-12-14T14:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events-dataflow subscription rose from 0 s to 6300 s (105 min) between 11:15Z and 14:25Z, with undelivered messages growing to 274 and Dataflow scan-stream system lag tracking the same curve; the alert fired at 11:56Z and the condition is still worsening. |
| **Why** | An in-place Dataflow update at 11:00Z applied commit 162a452 ('finops: cap scan-stream autoscaling (Q4 cost review)'), which changed dataflow/scan_stream.yaml autoscaling from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1. The job was pinned to a single worker, its throughput fell below the unchanged ingest rate, and the scan-events subscription backlog and system lag have grown linearly ever since. |
| **What to change** | Configuration change: Restore dataflow/scan_stream.yaml autoscaling to min_num_workers 2 / max_num_workers 10 (the values before commit 162a452) and re-apply it as an in-place update of the scan-stream job, so the job stops being pinned to one worker and the scan-events backlog can drain. **(PROPOSED, NOT APPLIED)** |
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

Restore dataflow/scan_stream.yaml autoscaling to min_num_workers 2 / max_num_workers 10 (the values before commit 162a452) and re-apply it as an in-place update of the scan-stream job, so the job stops being pinned to one worker and the scan-events backlog can drain. [E11] [E7] [E12]

Why this fixes it: The 11:00Z in-place Dataflow update applied commit 162a452, which changed autoscaling from 2/10 to 1/1. current_num_workers dropped to exactly 1 and stayed at the new ceiling, throughput fell below the unchanged ingest rate, and the subscription backlog and system lag grew linearly. Restoring the last known-good autoscaling values in the file that manages the job removes the cause; the file edit alone does nothing until the same pipeline applies it in place to the running job.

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

- `dataflow/scan_stream.yaml`: Restore the autoscaling bounds that ran for the 24h baseline (median 2 workers, peak 3) before commit 162a452 pinned the job to a single worker.

Confirm first:

- [ ] Confirm the revert diff touches only the two autoscaling lines in dataflow/scan_stream.yaml.
- [ ] Confirm the cloudbuild pipeline will apply the change as an in-place update of scan-stream (update=true), not a new job or a drain.

### Steps for the engineer

1. Review the revert commit: it must touch only the two autoscaling lines in dataflow/scan_stream.yaml and nothing else.
2. Merge the revert and let the same cloudbuild pipeline apply it as an in-place update of scan-stream (update=true), not a new job and not a drain.
3. Confirm within ~10 minutes that dataflow/scan-stream current_num_workers is back to 2-3 and that oldest_unacked_message_age and system_lag have stopped climbing.
4. Watch the backlog drain: oldest_unacked_message_age on pubsub/scan-events should fall from 6300 s toward 0 and num_undelivered_messages from 274 toward 0; expect a few hours (roughly 2-4 h) since throughput is only modestly above ingest.
5. Once the backlog is clear, let the next scheduled shipment_marts run (or one manual run) refresh stg_scans, fct_shipments, dq_checks and publish_kpis so mart.delivery_kpis_latest reflects complete scan data. Do not re-run the DAG repeatedly: agg_delivery_kpis.sql appends a row stamped with the current hour each time.
6. Hand the stale mart.delivery_kpis rows for the hours between 11:00Z and the drain hour to the mart owner as a gap to backfill with explicit kpi_hour values; that backfill is a separate decision.

### Impact of the change

scan-stream regains 2-3 workers and can consume the scan-events subscription faster than ingest, so the ~105-minute backlog drains and raw.scan_events returns to ~102-117 rows/hour from 72. shipment_marts then publishes fresh KPIs and eta-api/Looker stop serving stale scan data. If nothing is done the lag keeps growing linearly and the freshness breach widens; no records are lost, only delayed.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The revert commit is merged but the running scan-stream job is not updated in place, so the backlog keeps growing. | medium | Check the pipeline log for an in-place update of scan-stream and confirm current_num_workers rises above 1 within ~10 minutes; if not, escalate to the streaming owner. |
| Cost rises back to the pre-change level (2-10 workers) that the Q4 review was trying to cut. | high | Accept the cost for the duration of the incident and settle a demand-sized cap (e.g. max_num_workers 4) with finops afterwards; do not leave the job pinned at 1. |
| Re-running shipment_marts to catch up writes duplicate mart.delivery_kpis rows for the current hour and none for the missed hours. | medium | Run the DAG once after the backlog clears; treat the missed hours as a gap for a separate explicit backfill. |
| The backlog takes longer to drain than estimated because per-worker throughput is unknown. | medium | Watch the oldest_unacked_message_age and system_lag curves; if lag is not falling within an hour of the update, escalate. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow/scan-stream current_num_workers after the in-place update | 2-3 within ~10 minutes, not pinned at 1 |
| pubsub/scan-events oldest_unacked_message_age and dataflow/scan-stream system_lag | stop climbing from 6300 s, then fall toward the baseline of ~0 s / ~16 s |
| pubsub/scan-events num_undelivered_messages | falls from 274 toward 0 |
| raw.scan_events hourly row count (ingest_ts) | returns to ~102-117 rows/hour from 72 |
| mart.delivery_kpis_latest after the next shipment_marts run | kpi_hour and computed_at advance and reflect the drained scan data |

### Rollback

Revert the revert commit and re-apply through the same pipeline, or escalate to the streaming owner if the job will not update in place.

Roll back when: current_num_workers is still 1 about 15 minutes after the update, or the job fails to update in place and needs a restart.

### Alternatives not chosen

- Keep a cap but raise it to max_num_workers 4 (baseline peak was 3 workers).: It is a reasonable finops compromise, but it is a new value not known to work; restoring 2/10 is the smallest change that removes the cause, and the cap can be set afterwards with throughput data.
- Restart the scan-stream job instead of an in-place update.: A restart is a bigger action than needed and is a decision for the streaming owner; the original change was applied in place, so the revert should be too.
- Wait for the backlog to clear on its own.: The lag has grown linearly for over three hours with the job pinned at one worker; it will not recover without the autoscaling change.

### Later

- Configuration change: Redo the Q4 cost review for scan-stream against measured throughput and, if a cap is still wanted, set max_num_workers to a value that meets demand (baseline peak was 3 workers, so 4 is the smallest defensible cap) rather than 1.
- Code change: Add a guard so autoscaling changes to streaming jobs are reviewed against observed peak worker counts, and an alert on dataflow/scan-stream system_lag so a cost change cannot silently breach freshness.
- Data correction: Decide with the mart owner whether to backfill mart.delivery_kpis for the hours computed from incomplete scan data, using explicit kpi_hour values rather than re-running the current-time-stamped insert.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
An in-place Dataflow update at 11:00Z applied commit 162a452 ('finops: cap scan-stream autoscaling (Q4 cost review)'), which changed dataflow/scan_stream.yaml autoscaling from min_num_workers 2 / max_num_workers 10 to min_num_workers 1 / max_num_workers 1. The job was pinned to a single worker, its throughput fell below the unchanged ingest rate, and the scan-events subscription backlog and system lag have grown linearly ever since. [E11] [E11] [E7]

**Trigger:** commit 162a4521c9cf54ca7605afe71486cffdf5727ca5 'finops: cap scan-stream autoscaling (Q4 cost review)', applied as an in-place Dataflow job update at 2026-12-14T11:00:00Z

**Failure observed directly:** [E12] [E12] [E13]

## Detection
A real, still-worsening capacity shortfall: the scan-stream job was capped to a single worker at 11:00Z, the subscription backlog and Dataflow system lag grow linearly with no sign of recovery, and the tier-1 raw.scan_events table is ingesting far fewer rows per hour than before, so shipment_marts are published stale. [E7] [E13] [E15]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The backlog age and system lag are still climbing at the last observed points (6300 s at 14:25Z), the job is still pinned at one worker, and raw.scan_events ingest volume has been roughly a third below normal since 11:00Z, so downstream marts are being published with stale scan data. [E4] [E12] [E20]

## Impact
Scan events are arriving in raw.scan_events at roughly two-thirds of the normal rate (72 rows/hour vs ~102-117 before 11:00Z) and the backlog is ~105 minutes deep and still growing, so shipment_marts KPIs and the ETA API are being served progressively stale scan data. If unaddressed the lag keeps growing linearly and the freshness breach widens; no records are lost, they are only delayed. [E20] [E15] [E5]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`, `cloudrun/eta-api`

Severity rationale: A tier-1 streaming pipeline (scan-stream -> raw.scan_events -> shipment_marts) is degraded and its SLA is breached: the subscription backlog is 105 minutes old and still growing, and raw.scan_events ingest volume dropped from ~102-117 rows/hour to 72 rows/hour from 11:00Z. The Composer DAG tasks still report success, so downstream marts are published with stale scan data; external impact is limited to freshness of shipment KPIs and ETA reads. [E3] [E20] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141141-550 | same incident | Dataflow scan-stream system lag crossed 600 s at 11:41Z, 15 min before the PubSub alert; it is the same backlog measured inside the job and its series mirrors oldest_unacked_message_age exactly (300 s at 11:15Z to 6300 s at 14:25Z). |
| ALR-12141130-713 | separate | TLS certificate expiry notice for cloudrun/eta-api is a P4 informational notice about a certificate expiring in 20 days with automatic renewal; it has no causal link to the scan-stream backlog and predates the onset by 26 min. |

## Causal chain
1. Commit 162a452 caps scan-stream autoscaling to a single worker (min_num_workers 2->1, max_num_workers 10->1) for a Q4 cost review. (2026-12-14T10:10:00Z) [E11] [E9]
2. The change is applied as an in-place Dataflow job update on scan-stream at 11:00Z. (2026-12-14T11:00:00Z) [E7]
3. current_num_workers drops from 2-3 to exactly 1 and stays pinned at the new ceiling of 1 for the rest of the window. (2026-12-14T11:00:00Z) [E12] [E12]
4. With one worker the job cannot keep up with the unchanged ingest rate (ingestor_events_published shows no anomaly), so raw.scan_events ingest volume falls from ~102-117 to 72 rows/hour. (2026-12-14T11:00:00Z) [E19] [E20]
5. Messages accumulate on the subscription: undelivered messages grow 0 -> 274 and oldest unacked message age grows 0 -> 6300 s, mirrored by Dataflow system lag. (2026-12-14T11:15:00Z) [E15] [E4] [E13]
6. The backlog-age policy fires at 11:56Z (value 1500 s > 1200 s for 10 min) and the condition is still worsening at 14:25Z. (2026-12-14T11:56:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T10:10:00Z | Commit 162a452 'finops: cap scan-stream autoscaling (Q4 cost review)' changes scan_stream.yaml autoscaling to min 1 / max 1 worker. | E9 |
| 2026-12-14T11:00:00Z | In-place Dataflow job update applies the autoscaling change to scan-stream; current_num_workers drops to 1 and undelivered messages begin to accumulate. | E7 |
| 2026-12-14T11:15:00Z | First anomalous oldest_unacked_message_age point (300 s) and the second hot-key warning in GroupByTrackingId. | E4 |
| 2026-12-14T11:41:00Z | Dataflow scan-stream system lag alert fires (observed 1200 s > 600 s threshold). | E2 |
| 2026-12-14T11:56:00Z | PubSub scan-events subscription backlog age alert fires at 1500 s. | E1 |
| 2026-12-14T14:25:00Z | Last observed points: oldest unacked message age 6300 s, system lag 6300 s, 274 undelivered messages, job still at 1 worker. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 11:00Z in-place Dataflow update that capped scan-stream autoscaling (min/max workers 2/10 -> 1/1) reduced capacity below the ingest rate, so the subscription backlog and system lag grow linearly.. The diff shows max_num_workers 10 -> 1; current_num_workers drops to exactly 1 at 11:00Z and stays pinned at the new ceiling; the backlog and system lag start growing at 11:15Z while ingest volume is unchanged. [E11] [E12] [E13]
- **REFUTED**: Upstream ingestion volume surged, overwhelming an unchanged scan-stream job.. ingestor_events_published shows no anomalous points against the 24h baseline (mean 10.57 vs median 12), and raw.scan_events ingest volume fell rather than rose after 11:00Z. [E19] [E20]
- **REFUTED**: A scan-stream code defect or hot key in GroupByTrackingId is stalling processing.. The only scan-stream change in the window is the autoscaling config update (no code deploy); the hot-key warnings at 08:25Z and 11:15Z predate the onset and match a closed November incident (INC-2291), and the lag curve starts exactly at the config apply. [E5] [E18] [E7]
- **REFUTED**: A GCP-side Dataflow/PubSub degradation in the region is causing the lag.. No status-page incidents overlap the window, and the onset coincides exactly with our own in-place job update rather than a provider event. [E8] [E7]

## Confidence and gaps
The config diff, the apply event, the worker-count drop to the new ceiling of 1, the unchanged ingest rate and the linearly growing backlog all line up in time and mechanism; provider status, code deploys and upstream volume are excluded.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 105; impact: 105; severity_rationale: 105

Playbooks used: infra_config_change, data_quality_source, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value \> 1200 seconds for 10 minutes"
  > "fired_at": "2026-12-14T11:56:00Z"
- **E2** (list_alerts {})
  > scan-stream system lag: threshold crossed.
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
- **E9** (repo_log {'since': '2026-12-13T00:00:00Z', 'limit': 20})
  > finops: cap scan-stream autoscaling (Q4 cost review)
- **E11** (repo_show {'commit': '162a4521c9cf54ca7605afe71486cffdf5727ca5'})
  > -  min_num_workers: 2
-  max_num_workers: 10
+  min_num_workers: 1
+  max_num_workers: 1
  > -  min_num_workers: 2
  > +  max_num_workers: 1
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/current_num_workers', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:56:00Z'})
  > last=1.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 1.00
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T05:56:00Z'})
  > last=6300.00 at 2026-12-14T14:25:00Z
  > in window: min=8.07 max=6300.00 mean=1245.73 last=6300.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:20:00Z 300.00
- **E15** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T05:56:00Z'})
  > last=274.00 at 2026-12-14T14:25:00Z
  > 2026-12-14T11:00:00Z 2.00
- **E18** (search_tickets {'query': 'scan-stream autoscaling', 'limit': 10})
  > Dataflow scan-stream lag due to hot key on bulk returns
- **E19** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T05:56:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n, max(ingest_ts) AS max_ingest FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 06:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 11:00:00 | 72 | 2026-12-14 11:58:42
  > 2026-12-14 10:00:00 | 108 | 2026-12-14 10:59:40

## Usage
LLM calls: 12, input tokens: 155310, output tokens: 12091, tool calls: 26 (triage 8), wall time: 52.3s.
