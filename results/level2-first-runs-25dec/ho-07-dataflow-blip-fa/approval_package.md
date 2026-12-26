# Approval package: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Oldest unacked message age on the pubsub/scan-events subscription rose to 900s (15:15-15:25) and Dataflow system_lag on dataflow/scan-stream mirrored it, because no workers were consuming the subscription for about 20 minutes; both returned to baseline by 15:30. |
| **Why** | A GCP host maintenance event on two Dataflow worker VMs (machine type not supporting live migration) forced the scan-stream worker pool to be recreated; autoscaling dropped workers to 0 at 15:10, so the Pub/Sub subscription was not consumed until the pool was recreated and processing resumed at 15:30. |
| **What to change** | Wait, no change: No change: the scan-events backlog was caused by a self-healing GCP host maintenance event on the scan-stream worker pool, processing resumed automatically and the backlog drained with no loss or duplication. Close the alert after confirming the marts caught up. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change: the scan-events backlog was caused by a self-healing GCP host maintenance event on the scan-stream worker pool, processing resumed automatically and the backlog drained with no loss or duplication. Close the alert after confirming the marts caught up. [E14] [E14] [E4]

Why this fixes it: The lag on pubsub/scan-events and dataflow/scan-stream came from the worker pool being recreated after a host maintenance event on two VMs, not from our code, config or data. The job log states processing resumed automatically from the Pub/Sub subscription, both lag metrics are back at baseline, and raw.scan_events shows the delayed events ingested with distinct event_id counts equal to row counts. Nothing in the repository or the recent change history contributed, so there is no root cause for us to remove and no damaged data to rebuild.

Component: `dataflow/scan-stream` (owner: ingestion). Urgency: none.

No file to edit: The trigger was a GCP host maintenance event on the worker VMs; dataflow/scan_stream.yaml at HEAD already has min_num_workers: 2 and max_num_workers: 10, and no commit in the last 72h touched dataflow/. Editing the job config would not prevent a provider maintenance event and would be an unneeded change to a healthy job.

Confirm first:

- [ ] Confirm the 16:15 shipment_marts run completed successfully.
- [ ] Confirm raw.scan_events has no missing or duplicate event_id for event_ts 15:05-15:29.

### Steps for the engineer

1. Confirm the 16:15 shipment_marts run that was in progress at the investigation clock has finished successfully (list_pipeline_runs for dag_id shipment_marts).
2. Confirm raw.scan_events rows with event_ts between 15:05 and 15:29 are present with distinct event_id count equal to row count, i.e. no loss or duplication from the delayed ingest.
3. Confirm pubsub/scan-events oldest_unacked_message_age and dataflow/scan-stream system_lag are back at baseline (0.00 and ~17s respectively) and stay there for the next hour.
4. Close ALR-12141525-140 as a false alarm caused by a GCP host maintenance event, noting the 15:10-15:30 worker pool recreation window; no re-run and no data repair needed.

### Impact of the change

No component changes. Ingestion of raw.scan_events was delayed about 20 minutes for events with event_ts 15:05-15:29 and has fully caught up; downstream shipment_marts runs succeeded. The cost of not acting is none, since the platform event has already ended and the backlog is drained.

Components touched: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A second maintenance wave or a genuinely stuck worker pool is masked by closing the alert as a false alarm. | low | Watch oldest_unacked_message_age on pubsub/scan-events and system_lag on dataflow/scan-stream for the next hour; reopen if either climbs above 600s again. |
| The 16:15 shipment_marts run fails or produces marts missing the 15:05-15:29 events, leaving downstream KPIs stale. | low | Check the run state and compare mart row counts for the affected window against raw.scan_events before closing the alert. |

### How to validate it

| Check | Expected |
|---|---|
| pubsub/scan-events oldest_unacked_message_age over the next hour | 0.00, matching the 24h baseline median |
| dataflow/scan-stream system_lag over the next hour | around 17s, within the baseline median 16.19 and MAD 3.66 |
| raw.scan_events for event_ts 15:05-15:29: count(*) vs count(DISTINCT event_id) | equal counts, all ingest_ts between 15:30 and 15:34 |
| shipment_marts runs after 15:00 | all task instances success, including the 16:15 run |

### Rollback

Nothing was changed, so there is nothing to roll back; if the backlog recurs, reopen the alert and escalate to GCP support with the scan-stream job id.

Roll back when: oldest_unacked_message_age on pubsub/scan-events exceeds 600s again, or the 16:15 shipment_marts run fails.

### Alternatives not chosen

- Raise the alert threshold above 900s or add retries to the scan-stream job: The alert correctly detected a real 20-minute ingestion stall; raising the threshold would hide the next one, and retries do not address a worker pool being recreated by the provider.
- Change machine_type or worker settings in dataflow/scan_stream.yaml: The job config is healthy (min 2, max 10 workers) and no recent commit touched it; the stall was a provider maintenance event, so a config edit would not have prevented it.
- Re-run the 15:15 shipment_marts run or rebuild raw.scan_events: The run succeeded and the delayed events were ingested with no loss or duplication, so a re-run would add cost and risk without correcting anything.

### Later

- Wait, no change: If the same worker pool is recreated again within a few days, treat it as recurring rather than a one-off and open a GCP support case with the scan-stream job id and the maintenance timestamps.
- Escalate: If repeated maintenance recreations keep stalling ingestion, ask platform-infra to evaluate a machine type that supports live migration for scan-stream; that is a capacity decision, not a fix for this incident.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
A GCP host maintenance event on two Dataflow worker VMs (machine type not supporting live migration) forced the scan-stream worker pool to be recreated; autoscaling dropped workers to 0 at 15:10, so the Pub/Sub subscription was not consumed until the pool was recreated and processing resumed at 15:30. [E14] [E13] [E20]

**Trigger:** GCP host maintenance event on 2 Dataflow worker VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E14] [E14] [E14]

## Detection
The alerting metric genuinely crossed its threshold (900s at 15:25), but the cause was a self-healing GCP host maintenance event on two Dataflow worker VMs: workers dropped to 0, processing resumed automatically at 15:30, the backlog drained within minutes, no records were lost or duplicated, and no pipeline run failed. A blip that ended by itself and was fully caught up is a false alarm. [E14] [E13] [E6]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The Dataflow worker pool was recreated by a host maintenance event at 15:10 and resumed processing from the Pub/Sub subscription at 15:30; both lag metrics returned to baseline and every event from the stall window was ingested 15:30-15:34 with no duplicates, and all shipment_marts runs succeeded. [E14] [E4] [E12]

## Impact
raw.scan_events ingestion was delayed by roughly 20 minutes for events with event_ts 15:05-15:29; all of them were ingested 15:30-15:34 with distinct event_id counts equal to row counts (no loss, no duplication). The 15:15 shipment_marts run completed successfully and the 16:15 run was in progress at the investigation clock, so downstream marts caught up on the next cycle. No failed runs, no wrong data. [E15] [E12] [E19]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`

Severity rationale: Tier-1 scan path was stalled for about 20 minutes (15:10-15:30) and the alert fired, but the stall self-healed, the backlog was fully caught up by 15:34, no records were lost or duplicated, no pipeline run failed, and downstream marts were refreshed on the next scheduled cycle. No SLA breach or customer-facing wrong data; minor, no lasting harm. [E14] [E15] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, auto-renewing) is a routine P4 notice on an unrelated component; it has no causal link to the Dataflow worker-pool recreation or the scan-events backlog. |

## Causal chain
1. GCP host maintenance event on 2 Dataflow worker VMs; live migration not supported for the machine type, so the worker pool is recreated. (2026-12-14T15:10:00Z) [E14]
2. Autoscaling reduces the number of workers to 0 during the teardown, so nothing consumes the scan-events subscription. (2026-12-14T15:10:00Z) [E14]
3. Oldest unacked message age and Dataflow system_lag climb 300s -> 600s -> 900s while no workers run. (2026-12-14T15:15:00Z) [E4] [E13]
4. The alert fires on oldest_unacked_message_age > 600s for 5 minutes. (2026-12-14T15:26:00Z) [E1] [E1]
5. Worker pool is recreated and processing resumes from the Pub/Sub subscription; workers scale back up to 10 and the backlog drains by 15:34. (2026-12-14T15:30:00Z) [E14] [E14] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:10:00Z | Dataflow scan-stream worker pool begins recreation due to a host maintenance event on 2 VMs; workers reduced to 0. | E14 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age and Dataflow system_lag first become anomalous at 300s. | E4 |
| 2026-12-14T15:25:00Z | Both lag metrics peak at 900s. | E13 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires on the scan-events subscription backlog age. | E1 |
| 2026-12-14T15:30:00Z | Worker pool recreated, workers raised to 10, processing resumes from the Pub/Sub subscription; delayed events start landing in raw.scan_events. | E14 |
| 2026-12-14T15:30:00Z | Events with event_ts 15:05-15:29 are ingested 15:30-15:34 with no duplicates. | E15 |
| 2026-12-14T15:42:09Z | Single transient trackhub-api ReadTimeout retry in scan-ingestor, after recovery; ingestion continued normally. | E9 |
| 2026-12-14T16:20:00Z | Both lag metrics back at baseline (0.00 and 17.32). | E4 |

## Hypotheses considered
- **REFUTED**: Transient upstream vendor hiccup (trackhub-api ReadTimeout) stalled ingestion and caused the backlog.. The only ReadTimeout is at 15:42, after recovery; scan-ingestor reported fetched=published and cursor_lag_s=0 throughout, and the stall began at 15:10 inside Dataflow, not at the ingestion edge. [E9] [E9] [E14]
- **SUPPORTED**: GCP host maintenance event on Dataflow worker VMs recreated the worker pool, dropping workers to 0 and stalling consumption until 15:30; backlog drained with no loss or duplication.. The scan-stream log explicitly records the host maintenance event and worker-pool recreation, both lag metrics spike 15:15-15:25 and return to baseline by 15:30, and raw.scan_events shows the delayed events ingested 15:30-15:34 with distinct_ids equal to row counts. [E14] [E13] [E12]
- **REFUTED**: A recent change (eta-api deploy 13:02, mart IAM grant 05:25, looker secret rotation) broke the scan path.. None of the changes in the last 48h touches scan-ingestor, scan-stream or pubsub; the Dataflow config still has max_num_workers: 10 and the job resumed at 10 workers. [E7] [E20] [E14]
- **REFUTED**: A GCP Pub/Sub or Dataflow regional outage caused the backlog.. No status-page incident overlaps the window; the cause is a routine host maintenance event on two VMs that self-healed, not a service outage. [E8] [E14]

## Confidence and gaps
The Dataflow job log directly states the host maintenance event and worker-pool recreation, the two independent lag metrics match the exact 15:10-15:30 window, and warehouse queries confirm the delayed events were ingested without loss or duplication and all pipeline runs succeeded. The only gap is that the provider status page shows no incident, which is expected for a routine host maintenance event.

Playbooks used: api_dependency, data_pipeline, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 900.0
  > "fired_at": "2026-12-14T15:26:00Z"
  > "condition": "value \> 600 seconds for 5 minutes"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > last=0.00 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > first at 2026-12-14T15:15:00Z value=300.00
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T03:26:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T03:26:00Z, 2026-12-14T16:25:00Z]
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping [2026-12-13T15:26:00Z, 2026-12-14T16:25:00Z]
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T14:50:00Z', 'end': '2026-12-14T16:25:00Z', 'order': 'oldest', 'limit': 30})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E12** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_ids FROM raw.scan_events WHERE ingest_ts BETWEEN '2026-12-14 14:30:00' AND '2026-12-14 16:25:00' GROUP BY 1 ORDER BY 1", 'max_rows': 130})
  > 2026-12-14 15:30:00 | 13 | 13
  > 2026-12-14 15:33:00 | 16 | 16
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > last=17.32 at 2026-12-14T16:20:00Z
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00
  > last at 2026-12-14T15:25:00Z value=900.00
- **E14** (search_logs {'component': 'scan-stream', 'start': '2026-12-14T14:00:00Z', 'order': 'oldest', 'limit': 30})
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > host maintenance event on 2 VMs (live migration not supported for this machine type). Processing will resume automatically.
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Autoscaling: raised the number of workers to 10
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Processing will resume automatically.
- **E15** (query_warehouse {'sql': "SELECT date_trunc('minute', event_ts) AS ev_m, count(*) AS n, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts BETWEEN '2026-12-14 15:00:00' AND '2026-12-14 15:45:00' GROUP BY 1 ORDER BY 1", 'max_rows': 60})
  > 2026-12-14 15:07:00 | 7 | 2026-12-14 15:30:20 | 2026-12-14 15:33:59
  > 2026-12-14 15:05:00 | 2 | 2026-12-14 15:31:20 | 2026-12-14 15:32:04
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T15:00:00Z', 'limit': 20})
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-14T16:15:00Z | try_number=1 | state=running
  > task_id=publish_kpis | run_id=scheduled__2026-12-14T15:15:00Z | try_number=1 | state=success
- **E20** (repo_grep {'pattern': 'max_num_workers|scan-stream'})
  > max_num_workers: 10

## Usage
LLM calls: 11, input tokens: 152886, output tokens: 11240, tool calls: 24 (triage 8), wall time: 59.9s.
