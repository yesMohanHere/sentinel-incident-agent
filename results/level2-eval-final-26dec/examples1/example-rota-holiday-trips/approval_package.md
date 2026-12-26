# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Trip events per hour on pubsub/trip-events fell to 2947 at 09:00Z, below 40% of the same hour on previous days (alert TRP-1225-0900); the hourly series was already low from 00:00Z (713) and stayed at roughly a quarter of the previous days' volume. |
| **Why** | No fault. The alert fired because the policy compares against the previous days without a holiday calendar, while 25 December is a public holiday in Portugal with demand forecast at 25-30% of a normal weekday (as in 2024 and 2025). |
| **What to change** | Wait, no change: Do nothing: the low trip volume is the announced Christmas Day demand dip (OPS-640), not a fault. No repository change, no re-run and no data repair are needed; only the alert policy's holiday blindness is worth a separate follow-up. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `pubsub/trip-events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | other |
| **Root-cause component** | `pubsub/trip-events` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do nothing: the low trip volume is the announced Christmas Day demand dip (OPS-640), not a fault. No repository change, no re-run and no data repair are needed; only the alert policy's holiday blindness is worth a separate follow-up. [E10] [E19] [E15]

Why this fixes it: The alert compares each hour against the same hour on previous days with no holiday calendar, so an expected seasonal drop crosses the 40% threshold. The drop is proportional in every hour (713 vs 2496 at 00:00Z, 4117 vs 15259 at 08:00Z, 2947 vs 10975 at 09:00Z), matching the OPS-640 forecast of 25-30% of a normal weekday and the same holiday in 2024 and 2025. Every independent health signal is normal: gateway error ratio flat, oldest unacked message age 1-5 s, all 35 hourly load_trips runs successful, and mart.trips_daily complete through 2026-12-24. Nothing was written wrongly, so there is no root cause to remove and no damage to repair.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: No code, config, infrastructure or permission change removes a root cause, because there is no fault: the volume drop is expected holiday demand. Editing terraform/monitoring.tf to make the alert holiday-aware is a monitoring improvement, not a repair, and is listed under follow_ups.

Confirm first:

- [ ] Confirm OPS-640 is still active and its 25-30% forecast applies to 2026-12-25.
- [ ] Confirm no other alert fired alongside TRP-1225-0900 and that gateway error ratio and unacked message age remain at baseline before closing.

### Steps for the engineer

1. Confirm the alert is the holiday dip: check that trips/per_hour on 25 Dec is a uniform ~25-30% of the same hour on 24 Dec across all hours, and that OPS-640 is still active with the 25-30% forecast.
2. Confirm downstream health before closing: oldest_unacked_message_age on pubsub/trip-events stays in the 1-5 s range, run.googleapis.com/request_error_ratio on cloudrun/trip-gateway stays around 0.001-0.002, and list_pipeline_runs shows no failed trips_hourly.load_trips instances.
3. Close TRP-1225-0900 as a false alarm and annotate it with the OPS-640 ticket reference so the next on-call does not re-investigate.
4. Do not re-run or backfill anything: all 35 hourly loads succeeded and mart.trips_daily is complete through 2026-12-24; the 2026-12-25 row is not due until the next scheduled load.
5. On 2026-12-26 after the scheduled load, check mart.trips_daily for trip_date 2026-12-25 and confirm the total is in the ~50-60k range seen on 2024-12-25 and 2025-12-25, not zero.

### Impact of the change

No change to any component or user. Trip volume is lower because of the public holiday, and the stream, gateway and warehouse all behaved normally. The cost of not acting is only the on-call time spent on this alert and the risk of the same false alarm on the next public holiday.

Components touched: `pubsub/trip-events`, `cloudrun/trip-gateway`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real consumer or gateway fault on 25 Dec is masked by the holiday explanation, since volume is already low. | low | The dip is uniform across all hours and gateway error ratio (0.001-0.002) and unacked message age (1-5 s) are at baseline; re-check those two metrics before closing, and treat any non-uniform hour or rising error ratio as a real incident. |
| The 2026-12-25 daily row is not yet in mart.trips_daily, so a load failure on the holiday could go unnoticed. | low | All 35 hourly load_trips runs succeeded; verify the 2026-12-25 row after the next scheduled load and expect a total near 50-60k. |
| Closing as a false alarm without a note leads the next on-call to re-investigate the same alert on 1 January. | medium | Annotate the alert with the OPS-640 reference and record the holiday-aware policy change as a follow-up. |

### How to validate it

| Check | Expected |
|---|---|
| trips/per_hour on pubsub/trip-events for 25 Dec compared hour by hour with 24 Dec | Each hour is roughly 25-30% of the same hour on 24 Dec (e.g. 713 vs 2496 at 00:00Z, 4117 vs 15259 at 08:00Z), with no hour near zero and no step change. |
| pubsub oldest_unacked_message_age and cloudrun/trip-gateway request_error_ratio | Unacked age stays within 1-5 s and error ratio within 0.001-0.002, both at baseline. |
| list_pipeline_runs for trips_hourly.load_trips over 24-25 Dec | All runs success on try 1, no failed instances. |
| mart.trips_daily for trip_date 2026-12-25 after the next scheduled load | Row present with total_trips in the ~50-60k range seen on 2024-12-25 and 2025-12-25. |

### Rollback

No change is applied, so there is nothing to roll back. If a real fault is later found, reopen TRP-1225-0900 and investigate the consumer path.

Roll back when: If any hour on 25 Dec is far below the ~25-30% ratio, or gateway error ratio rises above ~0.01, or unacked message age grows beyond a few seconds, treat the holiday explanation as wrong and reopen the incident.

### Alternatives not chosen

- Edit terraform/monitoring.tf now to add a holiday exclusion or raise the threshold: It changes monitoring behaviour, not the data path, and the alert is behaving as designed; it belongs in a reviewed follow-up, not in the repair of a false alarm.
- Re-run the hourly loads or backfill 25 Dec: All 35 hourly loads succeeded and mart.trips_daily is complete through 2026-12-24; a re-run would add nothing and the 25 Dec row is not due yet.
- Escalate to the trip-gateway or Pub/Sub owner: Gateway error ratio, unacked message age and pipeline runs are all at baseline, so there is no evidence of a fault for another team to act on.

### Later

- Configuration change: Make google_monitoring_alert_policy.trips_low in terraform/monitoring.tf holiday-aware (holiday calendar exclusion or a documented suppression window tied to OPS-640) so announced demand dips do not page; route through normal review.
- Wait, no change: Expect the same alert on 1 January and other Portuguese public holidays; the owner of OPS-640 should decide in advance whether to suppress or annotate them.
- Code change: Document the discriminator for this alert shape: a uniform ratio across hours with normal gateway error ratio and unacked message age means demand, while a non-uniform drop or rising error ratio points at the consumer.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.rollback.when: 0.01

## Root cause
No fault. The alert fired because the policy compares against the previous days without a holiday calendar, while 25 December is a public holiday in Portugal with demand forecast at 25-30% of a normal weekday (as in 2024 and 2025). [E10] [E18] [E1]

**Trigger:** Public holiday (25 December) seasonal demand drop, announced in change ticket OPS-640

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The metric genuinely crossed its threshold, but the drop is announced, expected seasonal behaviour (OPS-640 forecast 25-30% of a normal weekday) and matches the same holiday in 2024 and 2025 (approx. 26-28% of a normal day). Gateway error ratio, Pub/Sub backlog, pipeline runs and mart.trips_daily loads are all normal, so nothing is wrong or left damaged. [E10] [E18] [E16]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The low trip volume is the expected Christmas Day demand dip (25-30% of a normal weekday per OPS-640, matching 2024-12-25 and 2025-12-25), and every downstream check is healthy: no backlog, no failed runs, daily loads on schedule with normal counts. [E10] [E15] [E11]

## Impact
None. Trip volume is lower because of the holiday, not because of a fault; the stream kept up (oldest unacked message age 1-5 s), mart.trips_daily loaded on schedule at 00:09Z with normal counts for 2026-12-24, and no consumer was served wrong or stale data. [E15] [E13] [E17]

Affected components: `pubsub/trip-events`

Severity rationale: No business impact: the volume reduction is the expected public-holiday demand (forecast 25-30% of a normal weekday, consistent with 2024 and 2025), no SLA was breached, no run failed and no downstream table or consumer received wrong or stale data. [E10] [E18] [E6]

## Causal chain
1. 25 December is a public holiday in Portugal; OPS-640 forecast demand at 25-30% of a normal weekday, as in 2024 and 2025. (2026-12-18T10:00:00Z) [E10]
2. Rider demand fell accordingly: hourly trip events dropped from 5730 at 22:00Z on 24 Dec to 713 at 00:00Z on 25 Dec and stayed at roughly a quarter of the previous days' volume (4117 vs 15259 at 08:00Z). (2026-12-25T00:00:00Z) [E9] [E9]
3. The alert policy compares against the same hour on previous days with no holiday calendar, so the expected dip crossed the <40% threshold at 09:00Z. (2026-12-25T09:00:00Z) [E1] [E1]
4. Downstream stayed healthy throughout: gateway error ratio flat, no Pub/Sub backlog, no failed runs, mart.trips_daily loaded on schedule. (2026-12-25T10:00:00Z) [E16] [E15] [E11]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | Change ticket OPS-640 announces the 25 December public holiday and forecast demand of 25-30% of a normal weekday. | E10 |
| 2026-12-25T00:00:00Z | Hourly trip events drop to 713, the start of the holiday dip. | E9 |
| 2026-12-25T06:50:00Z | Maps provider reports slower route responses (resolved 07:40Z); requests still succeeded. | E8 |
| 2026-12-25T07:14:00Z | Single gateway warning about a slow maps-provider response (1.9 s), request completed. | E5 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires: trips per hour 2947, below 40% of the same hour on previous days. | E1 |
| 2026-12-25T10:00:00Z | Latest metric point: 2460 trips/hour, Pub/Sub oldest unacked message age 4 s, gateway error ratio 0.0017 — all normal. | E4 |

## Hypotheses considered
- **SUPPORTED**: The trip-volume drop is the expected Christmas Day seasonal dip announced in OPS-640, so the alert is a false alarm.. Observed volume is approx. 27% of 2026-12-24 at the same hours, matching the 25-30% forecast and the 2024-12-25 (50700 vs 193050) and 2025-12-25 (54600 vs 193050) holiday rows; all downstream health checks are normal. [E10] [E18] [E9]
- **REFUTED**: Real ingestion break upstream: rider-app / cloudrun/trip-gateway stopped sending events (auth/login failure like INC-300 or gateway outage).. Gateway request error ratio stayed at 0.001-0.002 across the window, there were zero ERROR log entries since 2026-12-24T18:00Z, and no IAM, secret or config changes were recorded. [E16] [E17] [E7]
- **REFUTED**: Streaming/orchestration machinery (dataflow/trips-stream) stalled or lost data, so events were not processed into mart.trips_daily.. Pub/Sub oldest unacked message age stayed at 1-5 s (no backlog), there were zero failed task instances, and mart.trips_daily loaded on schedule at 00:09Z with normal counts. [E15] [E6] [E11]
- **REFUTED**: The maps-provider slowdown (06:50-07:40Z) degraded trip creation and caused the volume drop.. The dip was already present at 00:00-03:00Z, hours before the provider incident, and the provider reported that requests succeeded; only one slow-response warning was logged. [E8] [E9] [E5]

## Confidence and gaps
The holiday forecast in OPS-640 matches the observed volume ratio and the same holiday in two prior years, and every independent health signal (gateway errors, Pub/Sub backlog, failed runs, warehouse loads, change log) is normal.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[0]: 27

Playbooks used: other, auth_permissions_connectivity, data_pipeline, api_dependency

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2947
  > "condition": "value \< 40% of the same hour on previous days, for 1 hour"
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > 2026-12-25T10:00:00Z 2460.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-25T05:00:00Z', 'limit': 25})
  > Slow response from maps provider (1.9 s), request completed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-24T21:00:00Z', 'limit': 12})
  > 0 task instances in [2026-12-24T21:00:00Z, 2026-12-25T10:30:00Z]
- **E7** (list_changes {'start': '2026-12-23T21:00:00Z'})
  > 0 change/audit events in [2026-12-23T21:00:00Z, 2026-12-25T10:30:00Z]:
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > [RESOLVED] Maps status page / Maps provider (eu) 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > Requests were slower but succeeded.
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-21T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-25T08:00:00Z 4117.00
  > 2026-12-25T02:00:00Z 311.00
- **E10** (search_tickets {'query': 'holiday|Christmas|seasonal|low trip volume|expected dip', 'limit': 10})
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
- **E11** (query_warehouse {'sql': 'SELECT trip_date, COUNT(*) AS trips, MIN(loaded_at) AS first_load, MAX(loaded_at) AS last_load FROM mart.trips_daily GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-24 | 3 | 2026-12-25 00:09:00+00:00 | 2026-12-25 00:09:00+00:00
- **E13** (query_warehouse {'sql': 'SELECT * FROM mart.trips_daily ORDER BY trip_date DESC LIMIT 20'})
  > 2026-12-24 | Lisbon | 118581 | 114312 | 2026-12-25 00:09:00+00:00
- **E15** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/trip-events', 'start': '2026-12-24T12:00:00Z'})
  > in window: min=1.00 max=5.00 mean=3.13 last=4.00 at 2026-12-25T10:00:00Z
- **E16** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': '2026-12-24T12:00:00Z'})
  > in window: min=0.001 max=0.002 mean=0.001422 last=0.0017 at 2026-12-25T10:00:00Z
- **E17** (search_logs {'severity_min': 'ERROR', 'start': '2026-12-24T18:00:00Z', 'limit': 20, 'order': 'oldest'})
  > 0 log entries in [2026-12-24T18:00:00Z, 2026-12-25T10:30:00Z] matching filters.
- **E18** (query_warehouse {'sql': "SELECT trip_date, SUM(trips) AS total_trips, SUM(completed) AS completed FROM mart.trips_daily WHERE trip_date IN ('2024-12-25','2024-12-18','2025-12-25','2025-12-18','2026-12-20','2026-12-24') GROUP BY 1 ORDER BY 1"})
  > 2025-12-25 | 54600 | 52688
  > 2024-12-25 | 50700 | 48925
- **E19** (repo_read_file {'path': 'terraform/monitoring.tf'})
  > # compares with the same hour on the previous four days; does not know public holidays

## Usage
LLM calls: 11, input tokens: 127899, output tokens: 12500, tool calls: 23 (triage 8), wall time: 56.3s.
