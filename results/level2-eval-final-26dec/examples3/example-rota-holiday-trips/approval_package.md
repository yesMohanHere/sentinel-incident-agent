# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Trip events per hour on pubsub/trip-events fell to 2947 at 09:00Z, about 70% below the same hour on previous days; the series shows the drop starting at 00:00Z (713 vs ~2490 on 22-24 Dec) and staying at roughly 26-29% of normal through 10:00Z. |
| **Why** | Not a fault: 25 December is a public holiday in Portugal and rider demand is expected to be 25-30% of a normal weekday, as announced in OPS-640 and as seen on 2024-12-25 and 2025-12-25. The trips_low alert policy compares against the previous four days and does not know public holidays, so it fired on the expected seasonal dip. |
| **What to change** | Wait, no change: No change: the trips_low alert fired on the announced 25 December public-holiday demand dip (25-30% of a normal weekday per OPS-640), not on a fault. Nothing in the repository should be edited and no run or data needs repair. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `pubsub/trip-events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | other |
| **Root-cause component** | `pubsub/trip-events` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change: the trips_low alert fired on the announced 25 December public-holiday demand dip (25-30% of a normal weekday per OPS-640), not on a fault. Nothing in the repository should be edited and no run or data needs repair. [E17] [E19] [E20]

Why this fixes it: The root cause is expected seasonal demand, not a defect: OPS-640 forecasts 25-30% of a normal weekday for 25 December, the observed series (713 at 00:00Z, 261 at 03:00Z, 4117 at 08:00Z) sits in that band, and mart.trips_daily shows the same pattern on 2024-12-25 and 2025-12-25 with an unchanged completion ratio of 0.964-0.965. Gateway error ratio, Pub/Sub oldest unacked message age and failed pipeline runs are all normal, so there is no damage to repair and no code, config or infrastructure change that would remove a cause. The alert policy's holiday blindness is a monitoring improvement, not a fix for this incident.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: The alert is a false alarm caused by expected holiday demand; no repository file is wrong, so there is nothing to edit. Making the alert policy holiday-aware is a separate monitoring improvement, listed in follow_ups.

Confirm first:

- [ ] Confirm OPS-640 is still the active change ticket covering 25 December demand and that no other alert fired alongside TRP-1225-0900.

### Steps for the engineer

1. Confirm the alert is the holiday dip: check custom.googleapis.com/trips/per_hour on pubsub/trip-events for 25 December is roughly 25-30% of the same hours on 22-24 December and is climbing through the day.
2. Confirm platform health is normal: run.googleapis.com/request_error_ratio on cloudrun/trip-gateway stays near 0.001-0.002, oldest_unacked_message_age on pubsub/trip-events stays at a few seconds, and list_pipeline_runs shows no failed task instances.
3. Confirm no data repair is needed: mart.trips_daily has no 2026-12-25 row yet only because the day has not closed, and prior days show completion_ratio 0.964; do not re-run or backfill anything for 25 December.
4. Acknowledge and close alert TRP-1225-0900 as a false alarm, referencing OPS-640, and note that the same alert is expected on 1 January and other Portuguese public holidays.
5. Hand the monitoring gap to the alert-policy owner (follow_ups) rather than changing terraform/monitoring.tf during this incident.

### Impact of the change

No component changes behaviour and no user is affected: trip volume is tracking the announced holiday forecast and the stream is consuming normally. The only cost of not acting is that trips_low will keep paging on public holidays until the alert policy is made holiday-aware.

Components touched: `pubsub/trip-events`, `cloudrun/trip-gateway`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real demand drop on 25 December is dismissed as holiday noise and goes unnoticed. | low | The health signals that distinguish a real fault (gateway error ratio, Pub/Sub backlog, failed runs, completion ratio) were all checked and are normal; if any of them moves, treat it as a real incident regardless of the holiday. |
| The alert keeps firing on public holidays and adds noise to the on-call rotation. | high | Track the holiday-aware alert policy change in follow_ups with the monitoring owner; no action needed during this incident. |

### How to validate it

| Check | Expected |
|---|---|
| custom.googleapis.com/trips/per_hour on pubsub/trip-events for 25 December versus the same hours on 22-24 December | Roughly 25-30% of the prior-day value, rising through the day (261 at 03:00Z to 4117 at 08:00Z), matching OPS-640. |
| run.googleapis.com/request_error_ratio on cloudrun/trip-gateway and oldest_unacked_message_age on pubsub/trip-events | Error ratio near 0.001-0.002 and unacked message age of a few seconds, as on prior days. |
| list_pipeline_runs for failed task instances over the last 24h and mart.trips_daily completion_ratio for prior days | Zero failed task instances and completion_ratio 0.964, so no run needs repeating and no data needs rebuilding. |

### Rollback

No change is applied, so there is nothing to roll back; if a health signal later turns abnormal, reopen the incident and treat it as a real fault.

Roll back when: If gateway error ratio rises above its normal 0.001-0.002 band, Pub/Sub oldest unacked message age grows, failed pipeline runs appear, or the 2026-12-25 mart.trips_daily row shows a completion_ratio below 0.96.

### Alternatives not chosen

- Raise the trips_low threshold or add retries in terraform/monitoring.tf: The threshold was crossed by expected demand, not by wrong data; loosening it would also hide genuine drops and does not address the holiday blindness.
- Re-run or backfill the 25 December pipeline: No run failed and no data is missing; the day has not closed yet, so a re-run would add nothing and risks duplicate rows.

### Later

- Configuration change: Make the trips_low alert policy in terraform/monitoring.tf holiday-aware (holiday calendar in the comparison baseline, or a scheduled silence tied to OPS-640-style notices) so expected public-holiday dips do not page on-call; expect the same alert on 1 January.
- Wait, no change: After day close, confirm the 2026-12-25 row lands in mart.trips_daily with a completion_ratio near 0.964, as a routine check rather than a repair.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
Not a fault: 25 December is a public holiday in Portugal and rider demand is expected to be 25-30% of a normal weekday, as announced in OPS-640 and as seen on 2024-12-25 and 2025-12-25. The trips_low alert policy compares against the previous four days and does not know public holidays, so it fired on the expected seasonal dip. [E17] [E19] [E20]

**Trigger:** Public holiday (25 December, Portugal) with announced low demand per OPS-640

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The alerting metric genuinely crossed its threshold, but the drop is announced, expected behaviour: OPS-640 forecasts 25-30% of a normal weekday for 25 December (a public holiday in Portugal), the observed 26-29% of prior days matches that band and the 2024/2025 Christmas Days in mart.trips_daily, and the alert policy itself notes it does not know public holidays. Gateway error ratio, Pub/Sub backlog, pipeline runs and completion ratio are all normal, so there is no lasting harm. [E17] [E19] [E20]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The low trip volume is the expected public-holiday demand pattern announced in OPS-640 (25-30% of a normal weekday, as in 2024 and 2025); the metric is already climbing back through the day (261 at 03:00Z to 4117 at 08:00Z) with no failed runs, no backlog and no change in completion ratio, so nothing was left damaged. [E17] [E4] [E20]

## Impact
No data loss, duplication or failed runs: mart.trips_daily shows the same completion ratio (0.964) as prior days, the stream is consuming normally (oldest unacked message age 1-5s) and the hourly volume is tracking the announced holiday forecast. If unaddressed, the only consequence is that this alert will keep firing on public holidays. [E14] [E6]

Affected components: `pubsub/trip-events`

Severity rationale: No business impact: the volume reduction is the forecast holiday demand (25-30% of a normal weekday), the platform is healthy (gateway error ratio ~0.0015, Pub/Sub oldest unacked age 1-5s, zero failed task instances) and the completion ratio is unchanged at 0.964, so no SLA breach and no downstream spread. [E17] [E12] [E20]

## Causal chain
1. 25 December is a public holiday in Portugal; OPS-640 forecasts demand at 25-30% of a normal weekday, as in 2024 and 2025. (2026-12-18T10:00:00Z) [E17]
2. Rider demand and therefore trip events fall from 00:00Z on 25 December (713 vs ~2490 on prior days) and stay at roughly 26-29% of normal. (2026-12-25T00:00:00Z) [E9] [E9]
3. The trips_low alert policy compares the hour with the previous four days and has no holiday calendar, so the expected dip crosses the 40% threshold. (2026-12-25T09:00:00Z) [E19] [E1]
4. Alert TRP-1225-0900 fires at 09:00Z with observed_value 2947; platform health metrics (gateway error ratio, Pub/Sub backlog, failed runs, completion ratio) remain normal. (2026-12-25T09:00:00Z) [E1] [E12] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | OPS-640 change ticket announces 25 December holiday demand forecast of 25-30% of a normal weekday. | E17 |
| 2026-12-25T00:00:00Z | Hourly trip events drop to 713 (vs 2496 on 24 Dec), the start of the holiday dip. | E9 |
| 2026-12-25T06:50:00Z | Maps provider (eu) reports slower route responses; resolved 07:40Z, requests succeeded. | E8 |
| 2026-12-25T07:14:00Z | Single gateway warning about a slow maps provider response (1.9 s), request completed. | E5 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires: trips per hour 2947, about 70% below previous days. | E1 |
| 2026-12-25T10:00:00Z | Latest metric point 2460; gateway error ratio 0.0017 and Pub/Sub oldest unacked age 4s, both normal. | E4 |

## Hypotheses considered
- **SUPPORTED**: Expected public-holiday demand drop (25 December, Portugal) with an alert policy that does not know holidays.. OPS-640 forecasts 25-30% of a normal weekday; observed 26-29% of prior days; 2024-12-25 and 2025-12-25 in mart.trips_daily show the same shape; the policy comment says it does not know public holidays. [E17] [E19] [E20]
- **REFUTED**: Upstream ingestion break in rider-app/trip-gateway (release or errors) stopped trip events.. Gateway request error ratio stayed flat at ~0.001-0.0018 with no spike, there were no change/audit events in 48h and no failed pipeline runs. [E12] [E7] [E6]
- **REFUTED**: Maps provider degradation caused fewer completed trips.. The provider slowdown ran 06:50-07:40Z, hours after the 00:00Z drop, and requests succeeded; the completion ratio is unchanged. [E8] [E9] [E20]
- **REFUTED**: Pub/Sub/Dataflow ingestion edge stalled or lost events.. Oldest unacked message age stayed at 1-5s (stream consuming normally), no failed task instances and the completion ratio is unchanged. [E14] [E6]

## Confidence and gaps
An active change ticket explicitly forecasts the observed 25-30% holiday demand, the warehouse shows the identical pattern on 2024-12-25 and 2025-12-25, the alert policy comment admits it ignores holidays, and every health signal (gateway errors, Pub/Sub backlog, failed runs, completion ratio, change log) is normal.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 26; symptom: 2490; symptom: 26; causal_chain[1]: 2490; causal_chain[1]: 26; hypotheses_considered[0]: 26; hypotheses_considered[1]: 48

Playbooks used: application_code_defect, api_dependency, data_pipeline, infra_config_change, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2947
  > Trip events are about 70% below the previous days.
  > "fired_at": "2026-12-25T09:00:00Z"
  > "condition": "value \< 40% of the same hour on previous days, for 1 hour"
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > 2026-12-25T08:00:00Z 4117.00
  > 2026-12-25T10:00:00Z 2460.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-25T05:00:00Z', 'limit': 25})
  > WARNING cloudrun/trip-gateway: Slow response from maps provider (1.9 s), request completed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-24T21:00:00Z', 'limit': 12})
  > 0 task instances in [2026-12-24T21:00:00Z, 2026-12-25T10:30:00Z]
- **E7** (list_changes {'start': '2026-12-23T21:00:00Z'})
  > 0 change/audit events in [2026-12-23T21:00:00Z, 2026-12-25T10:30:00Z]:
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > [RESOLVED] Maps status page / Maps provider (eu) 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > Requests were slower but succeeded.
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-22T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-24T00:00:00Z 2496.00
- **E12** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': '2026-12-24T18:00:00Z'})
  > in window: min=0.001 max=0.0018 mean=0.001388 last=0.0017 at 2026-12-25T10:00:00Z
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/trip-events', 'start': '2026-12-24T18:00:00Z'})
  > in window: min=1.00 max=5.00 mean=3.29 last=4.00 at 2026-12-25T10:00:00Z
- **E17** (search_tickets {'query': 'holiday Christmas low demand expected trips', 'limit': 10})
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
  > [OPS-640] (change, active, created 2026-12-18T10:00:00Z) Holiday staffing and expected demand
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
- **E19** (repo_read_file {'path': 'terraform/monitoring.tf'})
  > # compares with the same hour on the previous four days; does not know public holidays
- **E20** (query_warehouse {'sql': 'SELECT trip_date, count(*) AS rows, sum(trips) AS trips, sum(completed) AS completed, round(sum(completed)/nullif(sum(trips),0),3) AS completion_ratio FROM mart.trips_daily GROUP BY 1 ORDER BY 1 DESC LIMIT 10'})
  > 2025-12-25 | 3 | 54600 | 52688 | 0.965
  > 2026-12-24 | 3 | 208101 | 200609 | 0.964
  > 2024-12-25 | 3 | 50700 | 48925 | 0.965

## Usage
LLM calls: 13, input tokens: 135329, output tokens: 9794, tool calls: 22 (triage 8), wall time: 42.0s.
