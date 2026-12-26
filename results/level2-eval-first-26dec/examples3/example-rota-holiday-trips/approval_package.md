# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | custom.googleapis.com/trips/per_hour on pubsub/trip-events fell to 2947 at 09:00Z, about 70% below the same hour on previous days, firing alert TRP-1225-0900; the low volume persisted all day (713 at 00:00Z, 261 at 03:00Z, 2460 at 10:00Z). |
| **Why** | No fault: 25 December is a public holiday in Portugal and demand is forecast at 25-30% of a normal weekday, so trip events legitimately fell to about 27% of the previous days' volume; the alert compares against ordinary weekdays and therefore fires on expected holiday behaviour. |
| **What to change** | Wait, no change: No change: the low trip volume is the announced 25 December holiday demand (OPS-640 forecast 25-30% of a normal weekday), all loads succeeded and no data is missing or wrong. Close the alert as a false alarm and let the 2026-12-25 daily mart row load normally. **(PROPOSED, NOT APPLIED)** |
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

No change: the low trip volume is the announced 25 December holiday demand (OPS-640 forecast 25-30% of a normal weekday), all loads succeeded and no data is missing or wrong. Close the alert as a false alarm and let the 2026-12-25 daily mart row load normally. [E11] [E15] [E12]

Why this fixes it: The alert policy compares each hour with the same hour on previous days and has no holiday awareness, so a day at ~27% of normal volume necessarily trips it. The volume matches the OPS-640 forecast and the 2024/2025 Christmas rows in mart.trips_daily, while gateway error ratio stayed at baseline, every hourly load succeeded and no records were late or dead-lettered. There is no fault to remove, so acting would only risk changing healthy behaviour.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: No repository file should change: the alert policy in terraform/monitoring.tf is behaving as written and the data is correct, so there is no root cause to remove. Making the policy holiday-aware is separate later work, listed in follow_ups.

Confirm first:

- [ ] OPS-640 is still active and its 25-30% forecast applies to 2026-12-25.
- [ ] No other alert or failed pipeline run appeared for 2026-12-25 after the investigation window.

### Steps for the engineer

1. Confirm OPS-640 is still active and covers 25 December with the 25-30% demand forecast.
2. Confirm the 2026-12-25 hourly loads are all success and that gateway request_error_ratio remains at its ~0.0014 baseline.
3. Close TRP-1225-0900 as a false alarm with a link to OPS-640; do not silence or edit the alert policy during the incident.
4. Do nothing to the data: let the next scheduled daily load write the 2026-12-25 row into mart.trips_daily, then check its trip counts are in the 25-30% band of a normal weekday.

### Impact of the change

Nothing changes for any component or user. The cost of acting would be editing a healthy alert policy or rebuilding correct data during an expected holiday dip; the cost of not acting is only repeated false-alarm pages until the policy is made holiday-aware.

Components touched: `pubsub/trip-events`, `cloudrun/trip-gateway`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real outage on a holiday goes unnoticed because the team assumes low volume is expected. | low | Keep the alert active and rely on the independent signals: gateway request_error_ratio, failed pipeline runs and dead-letter counts, all of which were clean here. |
| The alert keeps firing on 26 December and through the holiday week, causing alert fatigue. | medium | Handle each firing with the same OPS-640 check rather than silencing the policy ad hoc; fix holiday awareness in the planned follow-up. |

### How to validate it

| Check | Expected |
|---|---|
| Query mart.trips_daily for trip_date = '2026-12-25' after the next scheduled daily load. | Three city rows present with trip counts at roughly 25-30% of the 2026-12-23/24 values, matching the 2024-12-25 and 2025-12-25 ratios. |
| Check run.googleapis.com/request_error_ratio for cloudrun/trip-gateway over 2026-12-25. | Stays in the 0.001-0.0018 range seen in the window, with no step change. |
| Check trips_hourly.load_trips task instances for 2026-12-25. | All hourly runs success on try_number=1, no failed runs and no dead-lettered records. |

### Rollback

No change is applied, so there is nothing to revert; if the 2026-12-25 mart row is missing or short, reopen the incident and investigate as a real data fault.

Roll back when: The 2026-12-25 row in mart.trips_daily is absent after the next scheduled daily load, or its counts fall well below the 25-30% holiday band.

### Alternatives not chosen

- Edit terraform/monitoring.tf now to raise the threshold or add a holiday exception.: The policy is working as written; changing it during a false alarm weakens detection and is better done as planned follow-up work.
- Re-run the 2026-12-25 hourly loads or rebuild mart.trips_daily.: All 11 hourly loads succeeded and no records were late or dead-lettered, so a re-run would only rewrite correct data.

### Later

- Configuration change: Make the trips_low alert policy holiday-aware (compare against the same calendar date in prior years, or suppress on dates from a public-holiday calendar for the operating cities) so expected holiday dips stop firing it without weakening detection on normal days.
- Code change: Add a runbook note to the trips_low policy: before treating a low-volume alert as an incident, check for an active holiday/forecast ticket and compare with the same date last year in mart.trips_daily.
- Escalate: Ask the platform owner whether the resolved maps-provider slowdown (eu) needs its own ticket; it is unrelated to this alert but was flagged during the investigation.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.rationale: 27

## Root cause
No fault: 25 December is a public holiday in Portugal and demand is forecast at 25-30% of a normal weekday, so trip events legitimately fell to about 27% of the previous days' volume; the alert compares against ordinary weekdays and therefore fires on expected holiday behaviour. [E11] [E11] [E15]

**Trigger:** Public holiday (25 December) with announced low demand in change ticket OPS-640

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The metric genuinely crossed its threshold, but the drop is announced, expected holiday behaviour with no errors, no failed runs and no data loss: gateway error ratio stayed at baseline, every hourly load succeeded, and historical Christmas days show the same ~26-28% volume ratio. [E11] [E12] [E15]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The low trip volume is the expected 25 December holiday demand (OPS-640 forecast 25-30% of a normal weekday), matching the 2024 and 2025 Christmas rows in mart.trips_daily; all hourly loads succeeded, no records were late or dead-lettered, and the daily mart loaded normally, so nothing is missing or wrong. [E11] [E18] [E14]

## Impact
No business or data impact: trip volume is at the forecast holiday level, the gateway error ratio is at baseline, all 11 hourly loads today succeeded, and mart.trips_daily contains the complete 2026-12-24 data loaded at 00:09Z. [E12] [E14] [E18]

Affected components: `pubsub/trip-events`

Severity rationale: False alarm: the volume drop is expected public-holiday demand (OPS-640 forecast 25-30% of a normal weekday), no SLA breach, no errors, no failed runs and no data loss or staleness downstream. [E11] [E14] [E13]

## Causal chain
1. 25 December is a public holiday in Portugal and OPS-640 forecasts demand at 25-30% of a normal weekday, as in 2024 and 2025. (2026-12-18T10:00:00Z) [E11] [E11]
2. Trip events on pubsub/trip-events fall to the holiday level from 00:00Z (713 vs 2496 the day before) and stay at roughly 27% of prior days all day. (2026-12-25T00:00:00Z) [E9] [E9]
3. The alert policy compares against the same hour on previous (weekday) days, so at 09:00Z the value 2947 is below 40% of the baseline and TRP-1225-0900 fires. (2026-12-25T09:00:00Z) [E1] [E4]
4. Downstream processing is healthy: gateway error ratio stays at baseline, every hourly load succeeds, and no records are late or dead-lettered. (2026-12-25T10:08:00Z) [E12] [E14] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | Change ticket OPS-640 announces the 25 December public holiday and forecast demand of 25-30% of a normal weekday. | E11 |
| 2026-12-25T00:00:00Z | Hourly trip volume drops to holiday level (713 vs 2496 the previous day). | E9 |
| 2026-12-25T06:50:00Z | Maps provider reports slower route responses until 07:40Z; requests still succeeded. | E8 |
| 2026-12-25T07:14:00Z | Single gateway WARNING for a slow maps provider response (1.9 s), request completed. | E5 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires: trips per hour 2947, about 70% below previous days. | E1 |
| 2026-12-25T10:08:00Z | Dataflow window closes with 0 late and 0 dead-letter records; hourly loads continue to succeed. | E18 |

## Hypotheses considered
- **SUPPORTED**: Expected holiday demand drop: 25 December is a public holiday and OPS-640 forecasts 25-30% of a normal weekday, so the low volume is legitimate and the alert is a false alarm.. Today's hourly volume is ~27% of the previous days all day, matching the forecast and the 2024/2025 Christmas rows in mart.trips_daily, with no errors or failed runs. [E11] [E15] [E9]
- **REFUTED**: Real ingestion or pipeline outage stopped trip events reaching pubsub/trip-events.. Gateway error ratio stayed at baseline, all 11 hourly loads succeeded, no failed task instances, and Dataflow closed every window with 0 late and 0 dead-letter records. [E12] [E14] [E18]
- **REFUTED**: Maps provider slowdown (status page 06:50-07:40Z) reduced trip creation.. The volume dip began at 00:00Z, about seven hours before the vendor slowdown, and the gateway error ratio never moved; the vendor reported requests still succeeded. [E8] [E9] [E12]
- **REFUTED**: Source data with wrong or missing values understated trip counts.. No late or dead-letter records, all hourly loads succeeded, and the daily mart rows for prior days and prior Christmases are complete and consistent. [E18] [E14] [E15]

## Confidence and gaps
The holiday forecast ticket, the historical Christmas rows in the mart, the flat gateway error ratio, the successful hourly loads and the clean Dataflow windows all agree; the only loose end is the benign maps-provider slowdown, which is excluded by timing.

Figures not found in the evidence (calculated by the model; check before relying on them): root_cause.summary: 27; causal_chain[1]: 27; hypotheses_considered[0]: 27

Playbooks used: other, data_pipeline, api_dependency, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Trip events are about 70% below the previous days.
  > value \< 40% of the same hour on previous days, for 1 hour
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > 2026-12-25T09:00:00Z 2947.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-25T05:00:00Z', 'limit': 25})
  > Slow response from maps provider (1.9 s), request completed
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > Requests were slower but succeeded.
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-20T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T03:00:00Z 261.00
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-24T00:00:00Z 2496.00
  > 2026-12-25T06:00:00Z 2101.00
- **E11** (search_tickets {'query': 'holiday Christmas traffic expected lower trips', 'limit': 10})
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
  > 25 December is a public holiday in Portugal.
- **E12** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': '2026-12-25T00:00:00Z'})
  > in window: min=0.001 max=0.0018 mean=0.001427
  > baseline (24h before window start): median=0.00145 MAD=0.00035 n=24
- **E13** (query_warehouse {'sql': 'SELECT trip_date, count(*) AS rows, min(loaded_at) AS first_load, max(loaded_at) AS last_load FROM mart.trips_daily GROUP BY 1 ORDER BY 1 DESC LIMIT 10'})
  > 2026-12-24 | 3 | 2026-12-25 00:09:00+00:00
- **E14** (list_pipeline_runs {'start': '2026-12-25T00:00:00Z', 'limit': 20})
  > trips_hourly.load_trips success: 11
- **E15** (query_warehouse {'sql': "SELECT * FROM mart.trips_daily WHERE trip_date IN ('2024-12-18','2024-12-25','2025-12-18','2025-12-25','2026-12-23','2026-12-24') ORDER BY trip_date"})
  > 2025-12-25 | Lisbon | 31080 | 29992
  > 2024-12-25 | Lisbon | 28860 | 27850
  > 2026-12-24 | Lisbon | 118581 | 114312
- **E18** (search_logs {'component': 'dataflow/trips-stream', 'start': '2026-12-24T12:00:00Z', 'limit': 15})
  > Window closed: 0 late, 0 in dead-letter

## Usage
LLM calls: 13, input tokens: 143906, output tokens: 10902, tool calls: 21 (triage 8), wall time: 46.5s.
