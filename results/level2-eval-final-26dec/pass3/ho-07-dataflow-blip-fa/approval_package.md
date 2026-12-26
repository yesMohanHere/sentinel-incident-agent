# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the scan-events subscription rose from 0 to 900 s between 15:15 and 15:25 (alert ALR-12141525-140 fired at 15:26), because no rows were written to raw.scan_events between 15:09:36 and 15:30:59 while the scan-stream job had zero workers. |
| **Why** | A GCP host maintenance event on two VMs of the Dataflow scan-stream worker pool (live migration not supported for that machine type) forced the pool to be recreated at 15:10; the job dropped to zero workers and processed nothing until the pool came back at 15:30, so scan-events messages accumulated unacked and the oldest-unacked-age alert fired. |
| **What to change** | Wait, no change: No change is needed: the scan-stream job recovered on its own from a GCP host maintenance event, all 25,113 scan events are in raw.scan_events with no duplicates and no DLQ rows, and the 16:15 shipment_marts run is already rebuilding the mart. Close the alert as a false alarm and let the scheduled run finish. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change is needed: the scan-stream job recovered on its own from a GCP host maintenance event, all 25,113 scan events are in raw.scan_events with no duplicates and no DLQ rows, and the 16:15 shipment_marts run is already rebuilding the mart. Close the alert as a false alarm and let the scheduled run finish. [E9] [E9] [E15]

Why this fixes it: The alert fired because a provider-side host maintenance event forced the Dataflow worker pool to be recreated, dropping the job to zero workers for about 20 minutes; the job resumed from the Pub/Sub subscription at 15:30 and drained the backlog by 15:34. Nothing in the repository caused this and nothing in it can prevent a provider maintenance event, so editing code or config would not remove the root cause. The only residual effect is that mart.delivery_kpis has no row for the 16:00 hour yet, which the in-flight 16:15 run will write; re-running the DAG would not help because agg_delivery_kpis stamps CURRENT_TIMESTAMP() and would add a duplicate row for the current hour rather than backfill the missed one.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The trigger was a GCP host maintenance event on the worker pool, not a defect in any repository file; the job recovered automatically and no code, config, infrastructure or permission change would remove the cause.

Confirm first:

- [ ] Confirm the 16:15 shipment_marts run reaches success for all five tasks before closing the alert.
- [ ] Confirm no new alert has fired on pubsub/scan-events or dataflow/scan-stream since 15:26.

### Steps for the engineer

1. Confirm the 16:15 shipment_marts run has completed all five tasks (stg_scans, fct_shipments, agg_delivery_kpis, dq_checks, publish_kpis) successfully; the agg_delivery_kpis task was still running at 16:25.
2. Verify mart.delivery_kpis now has a row for kpi_hour 2026-12-14 16:00:00 with computed_at after 16:15, and that the 15:00 row (computed_at 15:26:38, before the backlog drained) is the only stale one.
3. Confirm raw.scan_events still holds 25,113 rows with 25,113 distinct event_ids and raw.scan_events_dlq has 0 rows since 14:00, and that oldest_unacked_message_age on pubsub/scan-events is back at 0.
4. Resolve alert ALR-12141525-140 as a false alarm, noting the GCP host maintenance event on the scan-stream worker pool as the cause; do not re-run shipment_marts or scan-stream.
5. If the 16:00 KPI row is still missing after the 16:15 run succeeds, escalate to the data-eng owner to decide whether to backfill that single hour; do not re-run the DAG, since agg_delivery_kpis inserts a new row stamped with the current hour each time.

### Impact of the change

No component changes. Ingestion is fully caught up and the mart is being refreshed by the scheduled run; the cost of acting (re-running the DAG or editing the job config) would be duplicate KPI rows or an unnecessary change to a healthy pipeline.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 16:15 shipment_marts run fails or is delayed, leaving mart.delivery_kpis without a 16:00 row and the dashboard one cycle stale. | low | Check the run's task states before closing the alert; if it fails, let Airflow's configured retries (2, 2-minute delay) run and escalate to data-eng rather than re-running the DAG manually. |
| Someone re-runs shipment_marts to 'catch up', which inserts a second mart.delivery_kpis row for the current hour because agg_delivery_kpis stamps CURRENT_TIMESTAMP(). | medium | State in the alert resolution that no re-run is needed and that the DAG is not safe to repeat; the 16:00 hour is covered by the scheduled 16:15 run. |
| The 15:00 KPI row (computed_at 15:26:38) was computed against pre-halt data and is slightly stale. | high | Accept it: the 16:00 row from the 16:15 run supersedes it, and the difference is within the normal hourly variation (on_time_rate 0.8859 vs 0.8891-0.8918 in prior hours). |

### How to validate it

| Check | Expected |
|---|---|
| list_pipeline_runs for shipment_marts since 15:30 | All five tasks of run scheduled__2026-12-14T16:15:00Z in state success. |
| SELECT kpi_hour, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-14 15:00:00' ORDER BY kpi_hour | Two rows: 15:00 (computed_at 15:26:38) and 16:00 with computed_at after 16:15; no duplicate kpi_hour values. |
| SELECT count(*), count(DISTINCT event_id) FROM raw.scan_events; and count of raw.scan_events_dlq rows since 14:00 | 25113 rows, 25113 distinct event_ids, 0 DLQ rows. |
| get_metric oldest_unacked_message_age on pubsub/scan-events | 0.00 at 16:20 and later, with no new anomalous points. |

### Rollback

Nothing is applied, so there is nothing to roll back; if any change is later made under the follow-ups, revert it in the repository and redeploy the previous scan-stream job parameters.

Roll back when: Not applicable to this recommendation; for the follow-up changes, undo if the scan-stream job fails to start or raw.scan_events ingestion stops after the change.

### Alternatives not chosen

- Re-run the shipment_marts DAG to refresh the mart immediately: agg_delivery_kpis inserts a new row stamped with CURRENT_TIMESTAMP() each run, so a re-run adds a duplicate row for the current hour and still does not backfill the 16:00 hour; the scheduled 16:15 run already covers it.
- Change the Dataflow job to a machine type supporting live migration or raise max_num_workers: The job already recovered and the checked-in max_num_workers is 10; this is a resilience improvement for a future maintenance event, not a fix for damage that exists now.
- Escalate to GCP support as the primary action: The provider event is over and the job resumed on its own; a support case is useful only to obtain the maintenance record, so it belongs in follow-ups.

### Later

- Escalate: Open a GCP support case with the scan-stream job id and the 15:10 worker-pool recreation log line to obtain the maintenance event record (region, machine type, scheduled window) and confirm whether the 'capped by max_num_workers=0' autoscaling line reflects the effective job parameters or a transient artefact of the pool recreation.
- Configuration change: Consider a machine type that supports live migration for the scan-stream worker pool, or a maintenance-window policy, so a host maintenance event does not drop the job to zero workers; this is a resilience improvement, not a repair.
- Code change: Make sql/agg_delivery_kpis.sql idempotent per kpi_hour (delete-then-insert or MERGE on kpi_hour) so a re-run cannot add a duplicate row for the current hour; this would also make a missed-hour backfill safe.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
A GCP host maintenance event on two VMs of the Dataflow scan-stream worker pool (live migration not supported for that machine type) forced the pool to be recreated at 15:10; the job dropped to zero workers and processed nothing until the pool came back at 15:30, so scan-events messages accumulated unacked and the oldest-unacked-age alert fired. [E9] [E9] [E8]

**Trigger:** GCP host maintenance event on 2 VMs of the scan-stream worker pool at 2026-12-14T15:10:00Z

**Failure observed directly:** [E9] [E9] [E14]

## Detection
The metric genuinely crossed its threshold, but the condition was a ~20-minute processing pause caused by a routine GCP host maintenance event that the job recovered from on its own; every event was delivered, no duplicates or DLQ rows exist, no run failed, and the mart is being refreshed by the next scheduled run, so nothing is left damaged and no one needs to act. [E9] [E15] [E6]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The Dataflow job recreated its worker pool and resumed from the Pub/Sub subscription at 15:30, the backlog drained by 15:34, and raw.scan_events holds all 25,113 events with no duplicates and no DLQ rows; the 16:15 shipment_marts run is already rebuilding the mart. [E9] [E15] [E21]

## Impact
Approx. 20 minutes of scan-event ingestion delay (15:10-15:30); all events were subsequently processed, raw.scan_events has 25,113 rows with 25,113 distinct event_ids and 0 DLQ rows, and the 15:15 shipment_marts run computed against pre-halt data so mart.delivery_kpis is one cycle stale (max computed_at 15:26:38) until the 16:15 run completes. No customer-facing wrong data and no failed runs. [E14] [E21] [E15]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 path was paused for approx. 20 minutes by a provider maintenance event, but the job resumed automatically, the backlog was fully drained by 15:34, no data was lost or duplicated, no run failed, and the only residual effect is that mart.delivery_kpis is one scheduled cycle behind until the in-progress 16:15 run finishes. No SLA breach, no external impact, no action required. [E9] [E15] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days left, automatic renewal) is a P4 advisory with no causal link to the Dataflow worker-pool recreation; it fired 46 min earlier and is 5 hops downstream. |

## Causal chain
1. GCP host maintenance event on 2 VMs of the scan-stream worker pool; live migration unsupported, so the pool is recreated and autoscaling drops the job to 0 workers. (2026-12-14T15:10:00Z) [E9] [E9]
2. With no workers, no rows are written to raw.scan_events: last ingest 15:09:36, next ingest 15:30:59. (2026-12-14T15:10:00Z) [E14] [E14]
3. Messages published by scan-ingestor (which kept polling normally) stay unacked on the scan-events subscription, so oldest_unacked_message_age climbs 300 -> 600 -> 900 s. (2026-12-14T15:15:00Z) [E4] [E10]
4. Alert ALR-12141525-140 fires on oldest_unacked_message_age > 600 s for 5 minutes. (2026-12-14T15:26:00Z) [E1] [E1]
5. Worker pool recreated at 15:30 and the job resumes from the Pub/Sub subscription, scaling to 10 workers and draining the backlog by 15:34. (2026-12-14T15:30:00Z) [E9] [E9] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:09:36Z | Last raw.scan_events row ingested before the pause | E14 |
| 2026-12-14T15:10:00Z | Host maintenance event on 2 VMs; worker pool recreated and job reduced to 0 workers | E9 |
| 2026-12-14T15:15:00Z | Oldest unacked message age first anomalous at 300 s | E4 |
| 2026-12-14T15:25:00Z | Oldest unacked message age peaks at 900 s | E4 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated; processing resumes from the Pub/Sub subscription and scales to 10 workers | E9 |
| 2026-12-14T15:33:59Z | Backlog drained: 16 rows ingested in the 15:33 minute | E14 |
| 2026-12-14T16:23:58Z | 16:15 shipment_marts run reaches agg_delivery_kpis (running), refreshing the mart | E19 |

## Hypotheses considered
- **SUPPORTED**: GCP host maintenance event on the Dataflow worker pool forced a pool recreation, halting scan-stream processing for ~20 minutes. The job log explicitly names the maintenance event and the pool recreation, the job dropped to 0 workers at 15:10, raw.scan_events ingestion stopped 15:09:36-15:30:59, and processing resumed automatically at 15:30 with the backlog drained by 15:34. [E9] [E9] [E14]
- **REFUTED**: Upstream trackhub API degradation slowed scan-ingestor and caused the backlog. scan-ingestor reported fetched=published with cursor_lag_s=0 at 15:00 and 15:30, the only ReadTimeout retry was at 15:42 (after recovery), and no vendor status incidents were reported. [E10] [E10] [E8]
- **REFUTED**: A capacity or configuration change (max_num_workers cap, terraform apply) throttled the job. No dataflow/pubsub change appears in the audit trail, dataflow/scan_stream.yaml has had no commits in 30 days and sets max_num_workers: 10, and the job did scale to 10 workers at 15:30; the 'capped by max_num_workers=0' line at 15:10 is a transient artefact of the pool recreation, not a persistent cap. [E12] [E16] [E9]
- **SUPPORTED**: Harmless blip with nothing left damaged (false alarm). The pause was real but self-healed: all 25,113 events are present with 25,113 distinct ids, 0 DLQ rows, no failed runs, and the mart is being refreshed by the 16:15 run, so no lasting harm remains. [E15] [E21] [E6]

## Confidence and gaps
The Dataflow job log directly names the host maintenance event and the worker-pool recreation, the zero-worker interval matches the raw.scan_events ingestion gap and the unacked-age curve minute for minute, and the recovery is confirmed by the resume log and the drained backlog. The only loose end is the 'capped by max_num_workers=0' line, which contradicts the checked-in max_num_workers: 10 and is best read as a transient artefact of the pool recreation.

Missing evidence:
- Effective Dataflow job parameters at 15:10 (to explain the 'capped by max_num_workers=0' autoscaling line against the checked-in max_num_workers: 10)
- GCP maintenance event record for the two VMs (region, machine type, scheduled window) to confirm the provider-side event independently of the job log

Playbooks used: data_pipeline, api_dependency, other, infra_config_change, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
  > "condition": "value \> 600 seconds for 5 minutes"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
  > last at 2026-12-14T15:25:00Z value=900.00
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E9** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-14T14:30:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Processing will resume automatically.
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Autoscaling: raised the number of workers to 10
- **E10** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:30:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E12** (repo_grep {'pattern': 'max_num_workers|scan-stream|maintenance'})
  > max_num_workers: 10
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS ingest_min, count(*) AS n, count(DISTINCT event_id) AS n_distinct, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts, max(ingest_ts) AS max_ingest\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-14 14:40:00' AND ingest_ts < TIMESTAMP '2026-12-14 16:25:00'\nGROUP BY 1 ORDER BY 1", 'max_rows': 120})
  > 2026-12-14 15:09:00 | 3 | 3 | 2026-12-14 15:00:38 | 2026-12-14 15:02:39 | 2026-12-14 15:09:36
  > 2026-12-14 15:30:00 | 13 | 13 | 2026-12-14 15:07:03 | 2026-12-14 15:29:28 | 2026-12-14 15:30:59
  > 2026-12-14 15:33:00 | 16 | 16 | 2026-12-14 15:07:28 | 2026-12-14 15:29:19 | 2026-12-14 15:33:59
- **E15** (query_warehouse {'sql': "SELECT count(*) AS total, count(DISTINCT event_id) AS distinct_ids,\n  sum(CASE WHEN event_ts >= TIMESTAMP '2026-12-14 15:05:00' AND event_ts < TIMESTAMP '2026-12-14 15:35:00' THEN 1 ELSE 0 END) AS events_in_outage_window,\n  sum(CASE WHEN ingest_ts >= TIMESTAMP '2026-12-14 15:05:00' AND ingest_ts < TIMESTAMP '2026-12-14 15:35:00' THEN 1 ELSE 0 END) AS ingested_in_outage_window,\n  max(ingest_ts) AS latest_ingest, max(event_ts) AS latest_event\nFROM raw.scan_events"})
  > 25113 | 25113 | 66 | 78 | 2026-12-14 16:22:56 | 2026-12-14 16:19:57
- **E16** (repo_log {'path': 'dataflow/scan_stream.yaml', 'since': 'now-30d'})
  > (no commits match)
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T15:30:00Z', 'limit': 20})
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-14T16:15:00Z | try_number=1 | state=running
  > start=2026-12-14T16:23:58Z | dag_id=shipment_marts | task_id=agg_delivery_kpis | run_id=scheduled__2026-12-14T16:15:00Z | try_number=1 | state=running
- **E21** (query_warehouse {'sql': "SELECT 'dlq_rows_since_14:00' AS metric, count(*)::BIGINT AS n, max(ingest_ts) AS ts FROM raw.scan_events_dlq WHERE ingest_ts >= TIMESTAMP '2026-12-14 14:00:00'\nUNION ALL\nSELECT 'kpi_rows_15to16', count(*)::BIGINT, max(computed_at) FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-14 15:00:00' AND kpi_hour < TIMESTAMP '2026-12-14 16:00:00'\nUNION ALL\nSELECT 'kpi_rows_total', count(*)::BIGINT, max(computed_at) FROM mart.delivery_kpis"})
  > dlq_rows_since_14:00 | 0 | None
  > kpi_rows_total | 108 | 2026-12-14 15:26:38

## Usage
LLM calls: 12, input tokens: 179775, output tokens: 15959, tool calls: 27 (triage 8), wall time: 69.3s.
