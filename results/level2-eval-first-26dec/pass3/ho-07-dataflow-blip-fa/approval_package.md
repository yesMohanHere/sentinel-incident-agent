# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events subscription rose from 0 to 900 s between 15:15Z and 15:25Z, with the Dataflow job system_lag rising identically, while the scan-stream job had no workers; both returned to baseline by 15:30Z. |
| **Why** | A GCP host maintenance event on two Dataflow VMs forced the scan-stream worker pool to be recreated (workers dropped to 0 at 15:10Z), so the job stopped consuming from the scan-events subscription for about 20 minutes; the pool recreated itself and resumed from the subscription at 15:30Z. |
| **What to change** | Wait, no change: No change is needed: the backlog-age alert was a false alarm caused by a GCP host maintenance event that recreated the scan-stream worker pool, and processing resumed and fully caught up on its own. Nothing in the repository should be edited. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.8) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change is needed: the backlog-age alert was a false alarm caused by a GCP host maintenance event that recreated the scan-stream worker pool, and processing resumed and fully caught up on its own. Nothing in the repository should be edited. [E10] [E10] [E14]

Why this fixes it: The lag on pubsub/scan-events and dataflow/scan-stream system_lag rose in lockstep only because the worker pool was recreated by a GCP host maintenance event and had no workers consuming for about 20 minutes; the job resumed from the subscription automatically, the backlog drained, and warehouse queries show every delayed event present and unique with no failed task instances. The root cause is a provider-side platform event that has already ended, so the only correct action is to wait and confirm the data is complete.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The cause was a GCP host maintenance event on the Dataflow worker pool, not a defect in repository code or configuration; the job self-healed and no file edit would remove the cause.

Confirm first:

- [ ] Confirm the scan-stream job is currently running with workers and that system_lag and oldest_unacked_message_age are at baseline before closing the alert.
- [ ] Confirm the 15:00 kpi_hour row in mart.delivery_kpis is actually under-counted before re-running the shipment_marts cycle.

### Steps for the engineer

1. Confirm the scan-stream job is running with workers and that dataflow.googleapis.com/job/system_lag and pubsub/scan-events oldest_unacked_message_age are back at baseline (system_lag last=17.32 at 2026-12-14T16:20:00Z, oldest_unacked_message_age last=0.00).
2. Confirm no duplicate or missing scan events: re-run the duplicate check on raw.scan_events for ingest_ts >= 2026-12-14 14:00:00 (expect 0 rows) and confirm the delayed event_ts 15:05Z-15:29Z rows are present.
3. Check the 15:15Z shipment_marts cycle: the 15:00 kpi_hour row in mart.delivery_kpis was computed at 2026-12-14 15:26:38, before the delayed rows landed, so verify whether that hour's KPIs are under-counted; if so, re-run the shipment_marts DAG for that cycle once the backlog is confirmed drained, in order stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis.
4. Confirm the 16:15Z shipment_marts run completed normally and includes the delayed events (task instances in [2026-12-14T16:00:00Z, 2026-12-14T16:25:00Z]).
5. Close the alert as a false alarm and note the GCP host maintenance event; no repository change is proposed.

### Impact of the change

No component changes. The scan-stream job and scan-events subscription are already back at baseline and all delayed events are in raw.scan_events; the only residual effect is a possible transient under-count in the 15:00 kpi_hour row of mart.delivery_kpis, which the 16:15Z cycle supersedes. Acting on the code would risk breaking a healthy pipeline for a provider-side event that has ended.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 15:00 kpi_hour row in mart.delivery_kpis stays under-counted because it was computed before the delayed scan events landed. | medium | Verify that row against raw.scan_events and, if under-counted, re-run the shipment_marts DAG for that cycle after confirming the backlog is drained. |
| A second host maintenance event on the same worker pool causes another consumption gap. | low | Track the GCP support case on live migration support and watch the subscription backlog-age alert. |

### How to validate it

| Check | Expected |
|---|---|
| dataflow.googleapis.com/job/system_lag for dataflow/scan-stream over the last 30 minutes | values near the baseline median (~16 s), no point above 600 s |
| pubsub.googleapis.com/subscription/oldest_unacked_message_age for pubsub/scan-events | 0.00, as at 2026-12-14T16:20:00Z |
| Duplicate check: SELECT event_id, count(*) c FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:00:00' GROUP BY 1 HAVING c > 1 | 0 rows |
| Presence check for delayed events: count of raw.scan_events rows with event_ts between 2026-12-14 15:05:00 and 2026-12-14 15:29:00 | matches the expected event volume for that window, all with ingest_ts between 15:30 and 15:34 |
| shipment_marts task instances for the 16:15Z run | all tasks succeeded and the 16:00 kpi_hour row in mart.delivery_kpis includes the delayed events |

### Rollback

No change is applied, so there is nothing to roll back; if a re-run of the 15:15Z shipment_marts cycle is performed, revert by re-running the DAG again once the underlying data is confirmed correct.

Roll back when: If system_lag or oldest_unacked_message_age rises again above 600 s, or if the duplicate check returns rows, stop and re-open the investigation instead of re-running marts.

### Alternatives not chosen

- Edit dataflow/scan_stream.yaml (e.g. raise max_num_workers or change machine_type) to prevent worker-pool recreation: The job already has max_num_workers: 10 and the recreation was a GCP host maintenance event, not a capacity problem; changing config would not remove the cause and would alter a healthy job.
- Re-run the 15:15Z shipment_marts cycle immediately as a code/data fix: The pipeline code is correct; the under-count is a timing effect of delayed events. A re-run is only warranted after confirming the 15:00 kpi_hour row is actually short, and it is a data repair step, not a root-cause fix.

### Later

- Escalate: Open a GCP support case with the scan-stream job identifiers asking why the log reported 'reduced the number of workers to 0 (capped by max_num_workers=0)' while dataflow/scan_stream.yaml sets max_num_workers: 10, and whether live migration can be enabled for this machine type to avoid future worker-pool recreation.
- Code change: Add a freshness/completeness check (e.g. in sql/dq_checks.sql) that compares the max event_ts in raw.scan_events against the expected ingestion watermark, so a mart cycle computed while events are still delayed is flagged rather than silently under-counted.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
A GCP host maintenance event on two Dataflow VMs forced the scan-stream worker pool to be recreated (workers dropped to 0 at 15:10Z), so the job stopped consuming from the scan-events subscription for about 20 minutes; the pool recreated itself and resumed from the subscription at 15:30Z. [E10] [E10] [E8]

**Trigger:** GCP host maintenance event on 2 Dataflow VMs (live migration not supported for this machine type)

**Failure observed directly:** [E10] [E10] [E18]

## Detection
The subscription backlog age really crossed its threshold (900 s at 15:25Z), but the cause was a self-healing GCP host maintenance event on the Dataflow worker pool; processing resumed automatically at 15:30Z, the backlog was fully caught up by 15:34Z, no events were lost or duplicated, and no run failed. A blip that ended by itself and was fully caught up is a false alarm. [E4] [E10] [E15]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The Dataflow worker pool recreated itself after a host maintenance event and resumed from the Pub/Sub subscription at 15:30Z; the backlog drained by 15:34Z with every delayed event present and no duplicate event_ids, and no task instance failed. [E10] [E14] [E6]

## Impact
About 20 minutes of scan events (event_ts 15:05Z-15:29Z) were delayed in the subscription and landed in raw.scan_events at 15:30Z-15:34Z; all are present and unique. The 15:15Z shipment_marts run's stg_scans finished at 15:19Z, before the delayed rows arrived, so that one cycle's KPIs were transiently under-counted; the 16:15Z run is progressing normally and includes them. No data loss, duplication or failed run. [E15] [E16] [E14]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 ingestion was stalled for about 20 minutes by a GCP host maintenance event, but the backlog drained automatically by 15:34Z with no lost or duplicated events and no failed runs; the only residual effect is one shipment_marts cycle (15:15Z) computed before the delayed rows landed, which the next run picks up. No SLA breach or customer-facing wrong data. [E10] [E14] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) on a downstream 5-hop consumer; unrelated to the scan-events backlog and no causal link. |

## Causal chain
1. GCP host maintenance event on 2 VMs forces the scan-stream worker pool to be recreated; autoscaling drops workers to 0. (2026-12-14T15:10:00Z) [E10] [E10]
2. With no workers consuming, the oldest unacked message age on the scan-events subscription and the job system_lag climb 300 -> 900 s. (2026-12-14T15:15:00Z) [E4] [E18]
3. The backlog-age alert fires at 15:26Z (value 900 s > 600 s for 5 min). (2026-12-14T15:26:00Z) [E1] [E1]
4. Worker pool recreated and processing resumes from the Pub/Sub subscription; workers raised to 10 and both metrics return to baseline. (2026-12-14T15:30:00Z) [E10] [E4]
5. Delayed events (event_ts 15:05Z-15:29Z) land in raw.scan_events at 15:30Z-15:34Z, complete and unique. (2026-12-14T15:30:00Z) [E15] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated for host maintenance; workers reduced to 0. | E10 |
| 2026-12-14T15:15:00Z | Subscription oldest_unacked_message_age and job system_lag first anomalous at 300 s. | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900 s. | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires. | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated; processing resumes from the Pub/Sub subscription, workers raised to 10. | E10 |
| 2026-12-14T15:30:00Z | Delayed events begin landing in raw.scan_events (ingest_ts 15:30Z-15:34Z). | E15 |
| 2026-12-14T16:20:00Z | Subscription backlog age back at 0.00 and system_lag at 17.32 s. | E4 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event on Dataflow VMs forced worker-pool recreation, stalling consumption from the scan-events subscription; backlog drained automatically with no loss.. Worker-pool recreation log at 15:10Z, matching system_lag and oldest_unacked_message_age spike 15:15Z-15:25Z, resume at 15:30Z, full drain by 15:34Z, zero duplicate event_ids and no failed runs. [E10] [E18] [E14]
- **REFUTED**: Upstream vendor (trackhub-api) or scan-ingestor failure starved or flooded the topic.. scan-ingestor polls were steady with fetched=published and cursor_lag_s=0 through 15:00Z and 15:30Z; only one transient ReadTimeout retry at 15:42Z, after recovery; no vendor status-page incidents. [E10] [E5] [E8]
- **REFUTED**: A change of ours (eta-api deploy, mart IAM grant, secret rotation) or a Dataflow capacity/config defect caused the stall.. No change touched scan-stream, scan-ingestor, the subscription or raw.scan_events; dataflow/scan_stream.yaml sets max_num_workers: 10; eta-api is a downstream consumer unrelated to ingestion. [E7] [E20]
- **REFUTED**: Data was lost or duplicated during the stall, or a downstream run failed, leaving lasting damage.. Zero duplicate event_ids since 14:00Z; every event_ts minute 15:05Z-15:29Z is present with ingest_ts 15:30Z-15:34Z; no failed task instances; 16:15Z shipment_marts run progressing normally. [E14] [E15] [E6]

## Confidence and gaps
The Dataflow log explicitly names the host maintenance event and worker-pool recreation, the lag metrics move in lockstep with it and recover at the resume log, and warehouse queries confirm complete, unique data with no failed runs. Residual uncertainty: the 'capped by max_num_workers=0' log line is unexplained given the config value of 10, and the transient under-count of the 15:15Z mart cycle is inferred from task timings rather than measured.

Missing evidence:
- Direct query of the mart tables for the 15:15Z shipment_marts cycle to measure the transient KPI under-count (inferred from task timings only).
- Explanation of the 'reduced the number of workers to 0 (capped by max_num_workers=0)' log line versus max_num_workers: 10 in dataflow/scan_stream.yaml.

Playbooks used: gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
  > "condition": "value \> 600 seconds for 5 minutes"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
  > last=0.00 at 2026-12-14T16:20:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E10** (search_logs {'start': '2026-12-14T14:30:00Z', 'end': '2026-12-14T16:25:00Z', 'contains': 'scan-stream|dataflow|scan-ingestor|scan-events', 'limit': 30, 'order': 'oldest'})
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E14** (query_warehouse {'sql': "SELECT event_id, count(*) c FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:00:00' GROUP BY 1 HAVING count(*) > 1 ORDER BY c DESC LIMIT 20"})
  > 0 row(s)
- **E15** (query_warehouse {'sql': "SELECT date_trunc('minute', event_ts) AS m, count(*) AS n, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts >= '2026-12-14 15:00:00' AND event_ts < '2026-12-14 15:45:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 15:05:00 | 2 | 2026-12-14 15:31:20 | 2026-12-14 15:32:04
  > 2026-12-14 15:07:00 | 7 | 2026-12-14 15:30:20 | 2026-12-14 15:33:59
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T13:00:00Z', 'limit': 30})
  > start=2026-12-14T15:15:31Z | end=2026-12-14T15:19:20Z | dag_id=shipment_marts | task_id=stg_scans
- **E18** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:15:00Z 300.00
  > 2026-12-14T15:25:00Z 900.00
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T16:00:00Z', 'limit': 10})
  > task_id=stg_scans | run_id=scheduled__2026-12-14T16:15:00Z | try_number=1 | state=success
- **E20** (repo_grep {'pattern': 'max_num_workers|scan-stream'})
  > max_num_workers: 10

## Usage
LLM calls: 10, input tokens: 131078, output tokens: 12899, tool calls: 26 (triage 8), wall time: 54.4s.
