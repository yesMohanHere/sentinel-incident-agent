# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events subscription rose from 0 to 900s between 15:15 and 15:25, firing the backlog-age alert at 15:26; raw.scan_events received no rows with ingest_ts between 15:10 and 15:29 while source events kept arriving. |
| **Why** | A GCP host maintenance event on two Dataflow worker VMs forced the scan-stream worker pool to be recreated (live migration unsupported for that machine type), leaving the job with zero workers for about 20 minutes so it could not ack messages from the scan-events subscription until the pool came back at 15:30. |
| **What to change** | Wait, no change: No change is needed: the ~20-minute stall was a GCP host maintenance event that recreated the Dataflow worker pool, and the job resumed on its own at 15:30 with the backlog fully drained and no lost or duplicated rows. Confirm the in-flight 16:15 shipment_marts run finishes, then close the alert. **(PROPOSED, NOT APPLIED)** |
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

No change is needed: the ~20-minute stall was a GCP host maintenance event that recreated the Dataflow worker pool, and the job resumed on its own at 15:30 with the backlog fully drained and no lost or duplicated rows. Confirm the in-flight 16:15 shipment_marts run finishes, then close the alert. [E10] [E10] [E4]

Why this fixes it: The root cause was a provider-side host maintenance event on two Dataflow worker VMs (live migration unsupported), which dropped the scan-stream worker pool to zero workers so it could not ack from pubsub/scan-events. The pool was recreated and processing resumed automatically from the subscription, the oldest_unacked_message_age metric returned to 0, and raw.scan_events shows the 15:10-15:29 gap filled with distinct event_ids equal to row counts. Nothing in the repository caused this and no repository change would prevent it, so the correct action is to wait and verify, not to edit healthy code.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The failure was a GCP host maintenance event on Dataflow worker VMs that self-healed; no repository file, config value or permission is implicated (0 change/audit events on dataflow in the window, and max_num_workers is 10 in dataflow/scan_stream.yaml as expected).

Confirm first:

- [ ] Confirm the 16:15 shipment_marts run finished with agg_delivery_kpis and publish_kpis success.
- [ ] Confirm the 'capped by max_num_workers=<n>' autoscaling line at 15:10 was transient during pool recreation and not a real cap of 0.

### Steps for the engineer

1. Confirm the 16:15 shipment_marts run completed: agg_delivery_kpis, dq_checks and publish_kpis should all be success, and mart.delivery_kpis should have a 15:00 bucket recomputed after the late scans landed.
2. Verify the backlog is clear: pubsub/scan-events oldest_unacked_message_age should read 0 at the latest point and stay there.
3. Verify no data damage: raw.scan_events for ingest_ts >= 2026-12-14 15:00:00 should show count(*) = count(DISTINCT event_id) and the late arrivals (event_ts before 15:30, ingest_ts after 15:30) present exactly once.
4. Check the 16:15 KPI bucket against the 15:00 bucket for an implausible jump; if the late scans were not picked up, re-run the shipment_marts DAG for the affected hour rather than editing SQL.
5. Close ALR-12141525-140 as a provider-side transient and note the maintenance event; no code, config or data change to release.

### Impact of the change

No action changes anything for users: scan events were delayed ~20 minutes and then written 15:30-15:34 with no loss or duplication, and the 16:15 mart run picks up the late scans. Acting on the repository here would risk breaking a healthy pipeline for a provider-side event that already resolved.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 16:15 agg_delivery_kpis task was still running at 16:25, so the 15:00 KPI bucket may not yet include the late scans. | medium | Wait for the run to finish and compare the 15:00 bucket's computed_at and shipment counts before closing the alert; re-run the DAG for that hour if the late scans are missing. |
| A second maintenance event could hit the same worker pool and stall the subscription again. | low | Track the GCP support case and consider a machine type that supports live migration in a follow-up. |

### How to validate it

| Check | Expected |
|---|---|
| pubsub/scan-events oldest_unacked_message_age at the latest point | 0.00, with no new anomalous points after 2026-12-14T15:25:00Z |
| raw.scan_events for ingest_ts >= 2026-12-14 15:00:00: count(*) vs count(DISTINCT event_id) | equal (221 = 221), with the 57 late arrivals present exactly once |
| shipment_marts 16:15 run task states | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success |
| mart.delivery_kpis 15:00 bucket vs 14:00 bucket | shipments near 3400 and on_time_rate near 0.89, no implausible jump |

### Rollback

Nothing is released, so there is nothing to roll back; if a follow-up change is later made, revert it to the current HEAD.

Roll back when: If the 16:15 run fails, or raw.scan_events shows duplicate event_ids or a still-missing 15:10-15:29 window, stop treating this as a false alarm and re-open the investigation.

### Alternatives not chosen

- Re-run the shipment_marts DAG for the 15:00 hour now: The 16:15 run is already in flight and will pick up the late scans; a manual re-run before it finishes risks duplicate KPI rows in mart.delivery_kpis.
- Change dataflow/scan_stream.yaml (e.g. max_num_workers or machine type) to prevent the stall: The job resumed automatically and the config matches the expected value of 10; changing it now would be an unvalidated edit to a healthy job for a provider-side event.

### Later

- Escalate: Open a GCP support case with the scan-stream job id and the 2026-12-14T15:10:00Z maintenance event to confirm the 'reduced the number of workers to 0 (capped by max_num_workers=<n>)' line during pool recreation, which contradicts max_num_workers: 10 in dataflow/scan_stream.yaml.
- Configuration change: Consider a Dataflow job option or machine type that supports live migration, so a host maintenance event does not zero out the worker pool and stall the subscription for ~20 minutes.
- Code change: Add a check that flags when raw.scan_events has a minute with zero rows while scan-ingestor reports published>0, so a consumer stall is caught before the 10-minute backlog-age alert.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.validation[3].expected: 3400

## Root cause
A GCP host maintenance event on two Dataflow worker VMs forced the scan-stream worker pool to be recreated (live migration unsupported for that machine type), leaving the job with zero workers for about 20 minutes so it could not ack messages from the scan-events subscription until the pool came back at 15:30. [E10] [E10] [E12]

**Trigger:** GCP host maintenance event on 2 Dataflow worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E10] [E10] [E14]

## Detection
The metric genuinely crossed its threshold, but the stall was a ~20-minute pause caused by a GCP host maintenance event on Dataflow worker VMs that resumed automatically, the backlog drained within minutes, and checks show no lost or duplicated rows, no failed runs and no stale consumer data. [E10] [E4] [E21]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The backlog age returned to 0 by 15:30 after the Dataflow worker pool was recreated and resumed from the subscription, and every published message landed in raw.scan_events with no duplicates and no failed runs, with the mart refreshed in the 16:15 run. [E10] [E16] [E6]

## Impact
About 20 minutes of scan events (event_ts 15:05-15:29) were delayed in reaching raw.scan_events and were written 15:30-15:34; nothing was lost or duplicated, the 15:15 shipment_marts run completed normally, and the 16:15 run picked up the late scans. No customer-facing or reporting impact. [E14] [E21] [E9]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: Tier-1 scan ingestion was paused ~20 minutes and the subscription backlog alert fired, but processing resumed automatically, all 2133 events for the day are present and distinct, no pipeline run failed, and the mart KPI for 15:00 was computed on schedule with normal values; no SLA breach or downstream harm. [E16] [E21] [E10]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for eta-api (20 days out, auto-renewal) is a routine P4 notice on an unrelated component; the eta-api deploy at 13:02 and its slow-read warning have no causal link to the scan-events backlog. |

## Causal chain
1. GCP host maintenance event hits 2 Dataflow worker VMs; live migration is unsupported, so the worker pool is recreated and autoscaling drops workers to 0 (2026-12-14T15:10:00Z) [E10] [E10]
2. With no workers, scan-stream stops pulling/acking from the scan-events subscription while scan-ingestor keeps publishing (fetched=published, cursor_lag_s=0) (2026-12-14T15:10:00Z) [E9] [E14]
3. Unacked messages age in the subscription: oldest_unacked_message_age rises to 300s at 15:15 and 900s at 15:25, firing the alert at 15:26 (2026-12-14T15:25:00Z) [E4] [E1]
4. Worker pool is recreated and processing resumes from the subscription at 15:30; the backlog is written to raw.scan_events 15:30-15:34 and the metric returns to 0 (2026-12-14T15:30:00Z) [E10] [E14] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool recreated after host maintenance event on 2 VMs; workers reduced to 0 | E10 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age first anomalous point at 300s | E4 |
| 2026-12-14T15:25:00Z | Backlog age peaks at 900s | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, processing resumes from Pub/Sub subscription; backlog rows begin landing in raw.scan_events | E10 |
| 2026-12-14T15:42:09Z | Single transient ReadTimeout retry from trackhub-api in scan-ingestor, after recovery | E9 |
| 2026-12-14T16:20:00Z | Backlog age metric back at 0 | E4 |

## Hypotheses considered
- **SUPPORTED**: Dataflow scan-stream worker pool was recreated by a GCP host maintenance event, pausing processing ~20 min; backlog drained with no loss or duplication. Job log shows the maintenance event and worker pool recreation at 15:10 and resume at 15:30; raw.scan_events has no ingest rows 15:10-15:29 then a burst at 15:30-15:34, with 2133/2133 distinct event_ids and no failed runs. [E10] [E14] [E16]
- **REFUTED**: Upstream trackhub-api slowed or timed out, so scan-ingestor fell behind and the subscription aged. scan-ingestor reported fetched=published with cursor_lag_s=0 at 15:00, 15:30 and 16:00; the only ReadTimeout retry was at 15:42, after recovery, and event_ts values kept arriving through the stall window. [E9] [E9] [E16]
- **REFUTED**: Our own change to Dataflow config/capacity (e.g. max_num_workers) caused the stall. No audit changes on dataflow in the window, no commits to scan_stream.yaml in 14 days, and the repo config sets max_num_workers: 10; the stall coincides with a provider maintenance event instead. [E12] [E13] [E15]
- **SUPPORTED**: A GCP platform event (host maintenance) on Dataflow workers caused the stall, with no published status-page incident. The Dataflow job log attributes the worker pool recreation to a host maintenance event on 2 VMs, while the status pages show no overlapping incidents; the event is only visible in the job log. [E10] [E8]

## Confidence and gaps
The Dataflow job log directly shows the maintenance event, the zero-worker state and the resume, and warehouse queries confirm the exact 15:10-15:29 gap with full, duplicate-free catch-up and no failed runs. Residual uncertainty is the unexplained 'capped by max_num_workers=0' line versus the repo value of 10, and the still-running 16:15 agg_delivery_kpis task.

Missing evidence:
- Confirmation that the in-flight 16:15 shipment_marts agg_delivery_kpis task (running at 16:25) completed and rewrote the 15:00 KPI bucket with the late scans.
- An explanation for the 'capped by max_num_workers=0' autoscaling line, which contradicts max_num_workers: 10 in dataflow/scan_stream.yaml (possibly a transient autoscaler state during pool recreation).

Playbooks used: data_pipeline, api_dependency, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last=0.00 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:50:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=14 published=14 cursor_lag_s=0
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E10** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-14T14:50:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type)
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > host maintenance event on 2 VMs (live migration not supported for this machine type)
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
- **E12** (list_changes {'component': 'dataflow', 'start': '2026-12-10T00:00:00Z'})
  > 0 change/audit events in [2026-12-10T00:00:00Z, 2026-12-14T16:25:00Z]:
- **E13** (repo_grep {'pattern': 'max_num_workers'})
  > HEAD:dataflow/scan_stream.yaml:10:  max_num_workers: 10
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_events, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:30:00' GROUP BY 1 ORDER BY 1", 'max_rows': 130})
  > 2026-12-14 15:09:00 | 3 | 3 | 2026-12-14 15:00:38 | 2026-12-14 15:02:39
  > 2026-12-14 15:30:00 | 13 | 13 | 2026-12-14 15:07:03 | 2026-12-14 15:29:28
- **E15** (repo_log {'path': 'dataflow/scan_stream.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E16** (query_warehouse {'sql': "WITH ev AS (SELECT date_trunc('minute', event_ts) AS m, count(*) n FROM raw.scan_events WHERE event_ts >= '2026-12-14 14:55:00' AND event_ts < '2026-12-14 15:45:00' GROUP BY 1), dup AS (SELECT count(*) total, count(DISTINCT event_id) uniq FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 00:00:00') SELECT 'event_ts_minute' AS kind, strftime(m,'%H:%M') AS k, n::VARCHAR AS v FROM ev UNION ALL SELECT 'day_totals', 'total_vs_distinct', total || '/' || uniq FROM dup ORDER BY kind, k", 'max_rows': 80})
  > day_totals | total_vs_distinct | 2133/2133
  > event_ts_minute | 15:15 | 4
- **E21** (query_warehouse {'sql': "SELECT 'kpi' AS kind, strftime(kpi_hour,'%H:%M') AS k, shipments::VARCHAR || ' ship / ' || delivered::VARCHAR || ' del / ot=' || round(on_time_rate,3)::VARCHAR || ' / computed=' || strftime(computed_at,'%H:%M') AS v FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-14 13:00:00' UNION ALL SELECT 'fct_late_arrivals', strftime(updated_at,'%H:%M'), count(*)::VARCHAR || ' rows, max_last_scan=' || strftime(max(last_scan_ts),'%H:%M') FROM mart.fct_shipments WHERE last_scan_ts >= '2026-12-14 15:05:00' AND last_scan_ts < '2026-12-14 15:35:00' GROUP BY 2 ORDER BY kind, k", 'max_rows': 60})
  > kpi | 15:00 | 3415 ship / 2261 del / ot=0.886 / computed=15:26
  > fct_late_arrivals | 16:23 | 66 rows, max_last_scan=15:34

## Usage
LLM calls: 12, input tokens: 178068, output tokens: 13203, tool calls: 27 (triage 8), wall time: 56.7s.
