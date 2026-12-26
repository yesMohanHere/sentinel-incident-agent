# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Trip events per hour on pubsub/trip-events fell to about 27% of the same hours on 22-24 December (e.g. 2460 at 10:00Z vs 8783 the day before), triggering the 'trips per hour far below normal' policy at 09:00Z with observed value 2947. |
| **Why** | Not a fault: 25 December is a public holiday in Portugal and trip demand is expected to be 25-30% of a normal weekday, as announced in OPS-640. The alert policy compares each hour with the previous four days and does not account for public holidays, so the expected seasonal drop tripped it. |
| **What to change** | Wait, no change: Do nothing to the platform: the trip-volume drop is the pre-announced 25 December public-holiday demand (25-30% of a normal weekday), not a fault. Acknowledge and close TRP-1225-0900 as expected seasonal demand and do not re-run or backfill anything. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `pubsub/trip-events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | other |
| **Root-cause component** | `pubsub/trip-events` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do nothing to the platform: the trip-volume drop is the pre-announced 25 December public-holiday demand (25-30% of a normal weekday), not a fault. Acknowledge and close TRP-1225-0900 as expected seasonal demand and do not re-run or backfill anything. [E10] [E19] [E17]

Why this fixes it: The drop is uniform across every hour from 00:00Z and matches the forecast in OPS-640, while every independent health signal is normal: the gateway error ratio is flat at 0.001-0.002, the pubsub backlog age stays at 1-5 s, all 35 hourly load runs succeeded, and mart.trips_daily is complete through 24 December. The alert policy compares each hour with the previous four days and, as its own comment states, does not know public holidays, so the expected seasonal drop tripped it. There is no root cause in the platform to remove, and any 'repair' of the low 25 December volume would corrupt correct data.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: No repository file should change for this incident: the platform behaved correctly and the alert is a false alarm. Making the alert policy holiday-aware is a separate improvement, deferred by the holiday change freeze on cloudrun/trip-gateway until 2027-01-02 and listed in follow_ups.

Confirm first:

- [ ] Confirm no other alert is open alongside TRP-1225-0900 and that the gateway error ratio and pubsub backlog age are still at baseline before closing.
- [ ] Confirm with the on-call lead that OPS-640 is still the active holiday plan and that the change freeze on cloudrun/trip-gateway until 2027-01-02 is in force.

### Steps for the engineer

1. Confirm the alert is the only one open (no other alerts alongside TRP-1225-0900) and that the gateway error ratio and pubsub oldest_unacked_message_age are still at baseline, so nothing has changed since the diagnosis.
2. Acknowledge TRP-1225-0900 and close it as expected seasonal demand, referencing OPS-640 (25 December public holiday, 25-30% of a normal weekday, extra on-call not needed).
3. Do not re-run trips_hourly, do not backfill, and do not adjust any threshold now: the low 25 December volume is the correct value.
4. Expect the 25 December rows to land in mart.trips_daily at about 00:09Z on 26 December with roughly 27% of a normal day's trips; treat that as the expected value, not a new incident.
5. If trip volume is still at holiday levels after 26 December, or the gateway error ratio rises above 0.01, reopen as a new incident rather than continuing to wait.

### Impact of the change

No change to any component or user. Closing the alert as a false alarm costs nothing; the alternative (re-running or backfilling) would overwrite correct holiday data in mart.trips_daily. The only cost of not acting is that the alert stays open and the same policy will fire again on the next public holiday until the follow-up lands.

Components touched: `pubsub/trip-events`, `cloudrun/trip-gateway`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real outage is masked because the page was dismissed as holiday demand. | low | The gateway error ratio (0.001-0.002), pubsub backlog age (1-5 s), 35/35 successful load runs and the complete mart through 24 December all rule out a fault; re-check those four signals before closing, and reopen if any moves. |
| Someone 'repairs' the low 25 December volume by re-running or backfilling, overwriting correct holiday data in mart.trips_daily. | medium | State explicitly in the incident that no re-run or backfill is needed and that ~27% of a normal day is the expected 25 December value. |
| The same policy fires again on 1 January and other holidays, adding noise for on-call. | high | Track the holiday-aware policy change as a follow-up once the change freeze lifts on 2027-01-02. |

### How to validate it

| Check | Expected |
|---|---|
| run.googleapis.com/request_error_ratio on cloudrun/trip-gateway over the last 24h | stays between 0.001 and 0.002, matching its baseline median of 0.0014 |
| pubsub.googleapis.com/subscription/oldest_unacked_message_age on pubsub/trip-events | stays at 1-5 s, matching its baseline median of 3 s |
| list_pipeline_runs for trips_hourly.load_trips since 2026-12-24T00:00:00Z | all runs success, duration about 95 s, no failed task instances |
| mart.trips_daily rows for trip_date 2026-12-25 after the 00:09Z load on 26 December | present for Porto, Braga and Lisbon with roughly 27% of a normal day's trips and the usual ~96% completion rate |

### Rollback

No change is applied, so there is nothing to roll back. If the validation checks move, reopen the incident and treat it as a new fault rather than reversing anything.

Roll back when: If the gateway error ratio rises above 0.01, the pubsub backlog age exceeds 60 s, a trips_hourly run fails, or trip volume stays at holiday levels after 26 December.

### Alternatives not chosen

- Re-run trips_hourly or backfill 25 December to restore normal trip counts: The low volume is real demand, not lost data; a backfill would write incorrect rows into mart.trips_daily.
- Lower the trips_low threshold or add retries to the alert policy now: Raising a threshold does not fix anything and would blind the policy to genuine drops; the holiday-aware change belongs in follow_ups after the change freeze.
- Escalate to the gateway or maps provider: The gateway error ratio is at baseline and the maps provider incident is already resolved; no external party has anything to act on.

### Later

- Configuration change: After the holiday change freeze ends on 2027-01-02, make the trips_low alert policy in terraform/monitoring.tf holiday-aware (calendar exclusion or a baseline that skips public holidays) so the same page does not fire on 1 January and other holidays.
- Code change: Add the public-holiday calendar and the OPS-640 demand forecast to the on-call runbook so this class of page can be dismissed in one step.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.rollback.when: 0.01; recommendation.rollback.when: 26; recommendation.steps[3]: 26; recommendation.steps[4]: 26; recommendation.steps[4]: 0.01; recommendation.validation[3].check: 26; recommendation.validation[3].expected: 96

## Root cause
Not a fault: 25 December is a public holiday in Portugal and trip demand is expected to be 25-30% of a normal weekday, as announced in OPS-640. The alert policy compares each hour with the previous four days and does not account for public holidays, so the expected seasonal drop tripped it. [E10] [E19] [E9]

**Trigger:** Public holiday (25 December) demand drop, pre-announced in change ticket OPS-640

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The metric genuinely crossed its threshold, but the drop is uniform (~27% of the previous days in every hour), matches the pre-announced holiday forecast in OPS-640, and the alert policy itself notes it does not know public holidays. No pipeline, gateway, warehouse or change evidence shows any fault or lasting harm. [E10] [E19] [E15]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The low trip volume is the announced 25 December public-holiday demand (forecast 25-30% of a normal weekday), the hourly pipeline kept succeeding with unchanged durations and completion rate, and the mart table is complete through 24 December with no failed runs or errors. [E10] [E17] [E16]

## Impact
No business or data impact. Trip volume on 25 December is at the forecast holiday level (~27% of a normal weekday, approx.), the hourly load DAG succeeded on every run, and mart.trips_daily is complete through 24 December with an unchanged 0.964 completion rate. The only effect is a spurious page to on-call. [E10] [E16] [E17]

Affected components: `pubsub/trip-events`

Severity rationale: False alarm: the reduced volume is expected holiday demand announced in advance, no SLA was breached, no pipeline run failed and no downstream table or consumer was left with missing, wrong or stale data. [E10] [E6] [E20]

## Causal chain
1. 25 December is a public holiday in Portugal; OPS-640 forecasts demand at 25-30% of a normal weekday and says extra on-call is not needed. (2026-12-18T10:00:00Z) [E10]
2. Real trip demand falls uniformly from 00:00Z on 25 December: every hour is ~27% of the same hour on 22-24 December (e.g. 713 vs 2496 at 00:00Z, 4117 vs 15259 at 08:00Z). (2026-12-25T00:00:00Z) [E9] [E9]
3. The alert policy compares each hour with the same hour on the previous four days and does not know public holidays, so the expected drop falls below its 40% threshold. (2026-12-25T09:00:00Z) [E19] [E1]
4. The policy fires TRP-1225-0900 at 09:00Z with observed value 2947, while the pipeline, gateway and warehouse remain healthy. (2026-12-25T09:00:00Z) [E1] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | OPS-640 change ticket announces the 25 December public holiday and a 25-30% demand forecast. | E10 |
| 2026-12-25T00:00:00Z | Hourly trip volume drops to 713, about 29% of the 2496 seen at the same hour on 24 December. | E9 |
| 2026-12-25T06:50:00Z | Maps provider reports slower route responses (resolved 07:40Z); requests still succeeded. | E8 |
| 2026-12-25T07:14:00Z | Single gateway warning about a 1.9 s maps provider response; request completed. | E5 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires: trips per hour 2947, below 40% of the same hour on previous days. | E1 |
| 2026-12-25T10:00:00Z | Latest metric point is 2460 trips/hour, still at the holiday level; gateway error ratio 0.0017. | E4 |

## Hypotheses considered
- **SUPPORTED**: Expected seasonal demand drop: 25 December is a public holiday in Portugal with forecast demand of 25-30% of a normal weekday (OPS-640), and the alert policy does not account for holidays.. Every hour on 25 December is ~27% of the same hour on 22-24 December, matching the forecast; the policy comment states it does not know public holidays; pipeline, gateway and warehouse are all healthy. [E10] [E19] [E9]
- **REFUTED**: Ingestion or pipeline breakage losing trip events between the gateway, pubsub/trip-events and dataflow/trips-stream.. All 35 hourly load_trips runs succeeded with constant 95 s duration, there were no failed task instances or BigQuery job errors, the mart completion rate is unchanged at 0.964, and the drop is a uniform scale factor rather than erratic loss. [E17] [E20] [E16]
- **REFUTED**: Maps provider degradation (slower route responses 06:50-07:40Z) reduced completed trips.. The vendor window starts hours after the dip began at 00:00Z, requests succeeded, only one 1.9 s warning was logged, and the 06:00-08:00 hours are at the same ~27% ratio as every other hour. [E8] [E5] [E9]
- **REFUTED**: A recent change, credential or permission failure (e.g. expired push certificate as in INC-300) broke rider login or event publishing.. No change or audit events in 48 hours, gateway request_error_ratio stayed at 0.001-0.002 (vs 0.31 in INC-300), no failed runs and no auth errors in logs. [E7] [E15] [E10]

## Confidence and gaps
The drop is uniform across all hours, matches the pre-announced holiday forecast exactly, the alert policy explicitly ignores public holidays, and every independent health signal (pipeline runs, BigQuery jobs, gateway error ratio, mart completion rate, change log) is normal.

Figures not found in the evidence (calculated by the model; check before relying on them): timeline[1]: 29; hypotheses_considered[3]: 48

Playbooks used: other, data_pipeline, api_dependency, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2947
  > "fired_at": "2026-12-25T09:00:00Z"
  > "condition": "value \< 40% of the same hour on previous days, for 1 hour"
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > last=2460.00 at 2026-12-25T10:00:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-25T05:00:00Z', 'limit': 25})
  > WARNING cloudrun/trip-gateway: Slow response from maps provider (1.9 s), request completed
  > Slow response from maps provider (1.9 s), request completed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-24T21:00:00Z', 'limit': 12})
  > 0 task instances in [2026-12-24T21:00:00Z, 2026-12-25T10:30:00Z]
- **E7** (list_changes {'start': '2026-12-23T21:00:00Z'})
  > 0 change/audit events in [2026-12-23T21:00:00Z, 2026-12-25T10:30:00Z]:
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > [RESOLVED] Maps status page / Maps provider (eu) 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > Requests were slower but succeeded.
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-22T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T10:00:00Z 2460.00
  > 2026-12-24T10:00:00Z 8783.00
  > 2026-12-25T08:00:00Z 4117.00
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-25T06:00:00Z 2101.00
- **E10** (search_tickets {'query': 'holiday seasonal trip volume Christmas', 'limit': 10})
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025. Extra on-call is not needed.
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
  > Riders could not log in; gateway error ratio rose to 0.31 at the same time.
- **E15** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': '2026-12-24T12:00:00Z'})
  > in window: min=0.001 max=0.002 mean=0.001422 last=0.0017 at 2026-12-25T10:00:00Z
- **E16** (query_warehouse {'sql': "SELECT trip_date, SUM(trips) AS trips, SUM(completed) AS completed, ROUND(SUM(completed)*1.0/NULLIF(SUM(trips),0),3) AS completion_rate, MAX(loaded_at) AS last_load FROM mart.trips_daily WHERE trip_date >= '2026-12-18' GROUP BY 1 ORDER BY 1", 'max_rows': 20})
  > 2026-12-24 | 208101 | 200609 | 0.964 | 2026-12-25 00:09:00+00:00
- **E17** (list_pipeline_runs {'start': '2026-12-24T00:00:00Z', 'limit': 20})
  > trips_hourly.load_trips success: 35
- **E19** (repo_read_file {'path': 'terraform/monitoring.tf'})
  > # compares with the same hour on the previous four days; does not know public holidays
- **E20** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-24T12:00:00Z', 'limit': 10})
  > 0 BigQuery jobs in [2026-12-24T12:00:00Z, 2026-12-25T10:30:00Z]; durations: n/a

## Usage
LLM calls: 13, input tokens: 141428, output tokens: 11700, tool calls: 25 (triage 8), wall time: 51.5s.
