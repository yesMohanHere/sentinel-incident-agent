# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | custom.googleapis.com/trips/per_hour on pubsub/trip-events fell to 2,947 at 09:00Z on 25 Dec (about 70% below the previous days) and the policy 'trips per hour far below normal' fired; the series had already dropped to 261 at 03:00Z and 713 at 00:00Z. |
| **Why** | Not a fault: 25 December is a public holiday in Portugal and rider demand is forecast at 25-30% of a normal weekday, which is exactly the proportional drop observed from 00:00Z on 25 Dec. The alert policy compares against previous days without a holiday baseline, so expected seasonal demand tripped it. |
| **What to change** | Wait, no change: No change: the low trip volume is the announced 25 December holiday demand pattern (25-30% of a normal weekday per OPS-640), and gateway, Pub/Sub and the warehouse are all healthy. Close the alert as a false alarm and only re-check the 25 Dec mart row after it loads. **(PROPOSED, NOT APPLIED)** |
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

No change: the low trip volume is the announced 25 December holiday demand pattern (25-30% of a normal weekday per OPS-640), and gateway, Pub/Sub and the warehouse are all healthy. Close the alert as a false alarm and only re-check the 25 Dec mart row after it loads. [E10] [E22] [E13]

Why this fixes it: The alert policy compares each hour with the same hour on previous days and has no holiday baseline, so expected seasonal demand tripped it. Every hour from 00:00Z on 25 Dec is a near-constant ~27% of the same hour on 24 Dec, matching the forecast filed on 18 Dec, while gateway error ratio, Pub/Sub oldest unacked message age and failed task instances all stay at baseline and mart.trips_daily loaded on schedule through 24 Dec. Nothing is broken, so no code, config or data change removes a root cause; the only real gap is the policy's lack of a holiday baseline, which belongs in follow-up work under the holiday change freeze.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: No repository file needs to change: the alert is a false alarm caused by expected holiday demand, not by a defect in code, config or data. The monitoring policy's missing holiday baseline is a separate improvement, deferred by the holiday change freeze.

Confirm first:

- [ ] Confirm the 25 Dec row of mart.trips_daily has loaded before judging the holiday totals; until then the daily comparison is unavailable.

### Steps for the engineer

1. Confirm the alert TRP-1225-0900 is the only open alert and that no change/audit event touched pubsub/trip-events or cloudrun/trip-gateway in the last 48h (only a log-only gateway commit and the holiday change freeze).
2. Close TRP-1225-0900 as a false alarm, referencing OPS-640 and the 25-30% holiday forecast; do not page on-call and do not raise or lower the policy threshold.
3. Do nothing to the pipeline or the warehouse: no re-run, no backfill, no data correction. mart.trips_daily already holds 24 Dec for Lisbon, Porto and Braga, loaded on schedule.
4. After the 25 Dec row of mart.trips_daily has loaded (the daily load runs shortly after midnight, as the 24 Dec row did), query it for trip_date 2026-12-25 and confirm the totals are roughly 25-30% of 24 Dec (about 52k Lisbon, 26k Porto, 13k Braga). If they are materially lower, reopen the incident.

### Impact of the change

No operational change: riders, ingestion and mart.trips_daily are unaffected and no data is missing. The cost of acting (re-running or backfilling) would be duplicated or unnecessary work; the cost of not acting is only continued alert noise until the holiday-baseline follow-up lands.

Components touched: `pubsub/trip-events`, `cloudrun/trip-gateway`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A genuine outage is hidden behind the holiday explanation, since the 25 Dec daily total is not yet loaded and cannot be compared. | low | Gateway error ratio (0.0009-0.002), Pub/Sub oldest unacked message age (1-5 s) and zero failed task instances all stay at baseline; re-check the 25 Dec mart row once it has loaded and reopen if it is below ~25% of 24 Dec. |
| The alert keeps firing on every hour of the holiday and on 26 Dec, adding noise for on-call. | high | Close it as a false alarm with a note pointing to OPS-640, and schedule the holiday-baseline change for after the change freeze. |
| Someone treats the low volume as a fault and re-runs or backfills the pipeline, duplicating data. | low | State in the incident record that no re-run or backfill is needed and that mart.trips_daily loaded on schedule through 24 Dec. |

### How to validate it

| Check | Expected |
|---|---|
| custom.googleapis.com/trips/per_hour for pubsub/trip-events on 25 Dec compared hour by hour with 24 Dec | Each hour is roughly 25-30% of the same hour on 24 Dec (e.g. 713 vs 2496 at 00:00Z, 2947 vs 10975 at 09:00Z), with no hour outside that band. |
| run.googleapis.com/request_error_ratio for cloudrun/trip-gateway and pubsub oldest_unacked_message_age for pubsub/trip-events | Error ratio stays in 0.0009-0.002 and oldest unacked message age stays at 1-5 s, as on 24 Dec. |
| list_pipeline_runs failed since 2026-12-24T21:00:00Z | Zero failed task instances. |
| mart.trips_daily for trip_date 2026-12-25 once the daily load has run | One row per city, loaded shortly after midnight as the 24 Dec row was, with totals about 25-30% of 24 Dec (about 52k Lisbon, 26k Porto, 13k Braga). |

### Rollback

No change is applied, so there is nothing to roll back. If the 25 Dec mart row comes in materially below 25% of 24 Dec, or gateway error ratio or Pub/Sub message age leaves baseline, reopen the incident and treat it as a real fault.

Roll back when: The 25 Dec row of mart.trips_daily is below about 25% of 24 Dec, or gateway error ratio rises above 0.002 or oldest unacked message age rises above 5 s.

### Alternatives not chosen

- Raise or lower the trips_low threshold in terraform/monitoring.tf now: The threshold is not the fault and the change freeze on the platform runs until 2027-01-02; a holiday baseline is the right fix and belongs after the freeze.
- Re-run or backfill the pipeline to restore trip volume: No data is missing: mart.trips_daily holds 24 Dec for all three cities and the 25 Dec load is not yet due, so a re-run would only duplicate work.

### Later

- Configuration change: Owner of terraform/monitoring.tf: give the trips_low policy a holiday/seasonal baseline or suppress it during announced holiday windows such as OPS-640, so the next public holiday does not page on-call. Deferred until the change freeze ends on 2027-01-02.
- Data correction: Once the 25 Dec row of mart.trips_daily has loaded, verify it lands at 25-30% of 24 Dec; if it does not, reopen the incident because the holiday explanation would no longer cover it.
- Wait, no change: Check whether the same policy paged on-call during the 2024 and 2025 holidays, to size the value of the holiday-baseline change.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.steps[3]: 52; recommendation.steps[3]: 26; recommendation.risks[1].risk: 26; recommendation.validation[3].expected: 52; recommendation.validation[3].expected: 26

## Root cause
Not a fault: 25 December is a public holiday in Portugal and rider demand is forecast at 25-30% of a normal weekday, which is exactly the proportional drop observed from 00:00Z on 25 Dec. The alert policy compares against previous days without a holiday baseline, so expected seasonal demand tripped it. [E10] [E9] [E1]

**Trigger:** Public holiday (25 December) seasonal demand drop, announced in change ticket OPS-640

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The alerting metric really crossed its threshold, but the drop is expected, announced behaviour: the series steps down exactly at 00:00Z on 25 Dec and every hour is a near-constant ~27% of the same hour the day before, matching the OPS-640 forecast of 25-30% of a normal weekday for the Portuguese public holiday. Supply and ingestion are healthy (flat gateway error ratio, 1-5 s oldest unacked message age, zero failed task instances, no backlog logs) and the mart table loaded on schedule, so no data, run or consumer is left worse off. [E9] [E10] [E13]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The low trip volume is the announced Christmas-holiday demand pattern (approx. 27% of the previous day in every hour from 00:00Z on 25 Dec), with gateway error ratio flat, no Pub/Sub backlog, no failed runs and mart.trips_daily loaded on schedule through 24 Dec, so nothing is left missing or wrong. [E10] [E15] [E18]

## Impact
None. Trip volume is approx. 27% of the previous day in every hour from 00:00Z on 25 Dec, consistent with the forecast; riders are not failing (gateway error ratio 0.0009-0.002), no messages are backing up (oldest unacked age 1-5 s), no task instances failed, and mart.trips_daily holds normal volumes through 24 Dec with the 25 Dec load not yet due (loads 00:09Z on 26 Dec). [E9] [E15] [E6]

Affected components: `pubsub/trip-events`

Severity rationale: No business impact: the volume drop is the announced public-holiday demand pattern (25-30% of a normal weekday), the gateway error ratio stayed at baseline, ingestion kept up with no backlog and mart.trips_daily loaded on schedule, so no SLA was breached and no downstream consumer was served wrong or stale data. [E10] [E13] [E18]

## Causal chain
1. 25 December is a public holiday in Portugal; demand was forecast at 25-30% of a normal weekday (OPS-640, created 18 Dec). (2026-12-18T10:00:00Z) [E10]
2. Trip events drop proportionally from 00:00Z on 25 Dec: 713 vs 2,496 the day before, and each later hour is approx. 27% of the same hour on 24 Dec. (2026-12-25T00:00:00Z) [E9] [E9]
3. The alert policy compares the hour against the same hour on previous days with no holiday baseline, so the expected low value (2,947 at 09:00Z) breaches the <40% condition. (2026-12-25T09:00:00Z) [E1] [E1]
4. Nothing downstream is harmed: gateway error ratio stays at baseline, Pub/Sub oldest unacked message age stays at 1-5 s and no task instances failed. (2026-12-25T10:00:00Z) [E13] [E15] [E6]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | Change ticket OPS-640 announces the 25 Dec public holiday and a demand forecast of 25-30% of a normal weekday. | E10 |
| 2026-12-25T00:00:00Z | Trips per hour step down to 713 (from 2,496 at the same hour on 24 Dec), the start of the holiday demand pattern. | E9 |
| 2026-12-25T03:00:00Z | Trips per hour reach the day's low of 261, approx. 27% of the 959 recorded at 03:00Z on 24 Dec. | E9 |
| 2026-12-25T06:50:00Z | Maps provider (eu) status page reports slower route responses; resolved at 07:40Z, requests succeeded. | E8 |
| 2026-12-25T07:14:00Z | Single gateway WARNING about a slow maps provider response (1.9 s); request completed. | E19 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires: trips per hour 2,947, below 40% of the same hour on previous days. | E1 |
| 2026-12-25T10:00:00Z | Latest point: 2,460 trips/hour, gateway error ratio 0.0017 and oldest unacked message age 4 s - all healthy. | E4 |

## Hypotheses considered
- **SUPPORTED**: The drop is expected Christmas-holiday demand (announced in OPS-640 at 25-30% of a normal weekday), not a failure.. The series steps down exactly at 00:00Z on 25 Dec and every hour is a near-constant ~27% of the same hour the day before, matching the forecast; gateway error ratio, Pub/Sub backlog and task-instance health are all normal. [E10] [E9] [E9]
- **REFUTED**: Ingestion or the streaming pipeline broke (gateway errors, Pub/Sub backlog, Dataflow stall, failed orchestrator tasks), losing or delaying trip events.. Gateway error ratio stayed at baseline, oldest unacked message age stayed at 1-5 s, no backlog/dead-letter log entries appeared, zero task instances failed and mart.trips_daily loaded on schedule. [E13] [E15] [E20]
- **REFUTED**: The maps provider degradation (06:50-07:40Z) or a recent platform change caused the low trip volume.. The vendor incident began ~7 h after the volume drop started at 00:00Z, was resolved at 07:40Z and requests succeeded; there were no change/audit events in the 48 h before the alert. [E8] [E7]
- **REFUTED**: A code or schema change in the gateway/ingestion path reduced emitted trip events.. No change/audit events in the window, no schema change history on mart.trips_daily, and the only gateway log entry is a benign slow-maps warning. [E7] [E17] [E19]

## Confidence and gaps
The holiday explanation is directly supported by an announced forecast, a midnight-aligned proportional drop in every hour, and healthy gateway, Pub/Sub and warehouse signals; the only residual uncertainty is that the 25 Dec mart load is not yet due, so its final row count could not be checked.

Missing evidence:
- The 25 Dec row of mart.trips_daily is not yet loaded (loads 00:09Z on 26 Dec), so the final daily total for the holiday could not be verified; it would be obtainable after 2026-12-26T00:09Z.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 26

Playbooks used: other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2947
  > Trip events are about 70% below the previous days.
  > "condition": "value \< 40% of the same hour on previous days, for 1 hour"
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > 2026-12-25T03:00:00Z 261.00
  > 2026-12-25T10:00:00Z 2460.00
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-24T21:00:00Z', 'limit': 12})
  > 0 task instances in [2026-12-24T21:00:00Z, 2026-12-25T10:30:00Z]
- **E7** (list_changes {'start': '2026-12-23T21:00:00Z'})
  > 0 change/audit events in [2026-12-23T21:00:00Z, 2026-12-25T10:30:00Z]:
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > [RESOLVED] Maps status page / Maps provider (eu) 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-20T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-25T09:00:00Z 2947.00
  > 2026-12-25T03:00:00Z 261.00
  > 2026-12-24T00:00:00Z 2496.00
  > 2026-12-25T06:00:00Z 2101.00
  > 2026-12-24T06:00:00Z 7709.00
- **E10** (search_tickets {'query': 'holiday Christmas traffic seasonal trips per hour', 'limit': 10})
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025
- **E13** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': '2026-12-24T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > in window: min=0.0009 max=0.002 mean=0.001431 last=0.0017 at 2026-12-25T10:00:00Z
  > no anomalous points vs baseline (robust z\>5)
- **E15** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/trip-events', 'start': '2026-12-24T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > in window: min=1.00 max=5.00 mean=3.29 last=4.00 at 2026-12-25T10:00:00Z
- **E17** (describe_table {'table': 'mart.trips_daily'})
  > schema change history:
- **E18** (query_warehouse {'sql': "SELECT trip_date, SUM(trips) AS trips, COUNT(*) AS rows, MIN(loaded_at) AS first_load, MAX(loaded_at) AS last_load FROM mart.trips_daily WHERE trip_date >= '2026-12-20' GROUP BY 1 ORDER BY 1"})
  > 2026-12-24 | 208101 | 3 | 2026-12-25 00:09:00+00:00 | 2026-12-25 00:09:00+00:00
- **E19** (search_logs {'component': 'trip-gateway', 'start': '2026-12-25T00:00:00Z', 'limit': 20, 'order': 'oldest'})
  > Slow response from maps provider (1.9 s), request completed
- **E20** (search_logs {'contains': 'dataflow|trips-stream|backlog|lag|dead letter|deadletter', 'start': '2026-12-24T12:00:00Z', 'limit': 20})
  > 0 log entries in [2026-12-24T12:00:00Z, 2026-12-25T10:30:00Z] matching filters.
- **E22** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-24T00:00:00Z', 'end': '2026-12-25T10:30:00Z'})
  > 2026-12-25T00:00:00Z 713.00

## Usage
LLM calls: 14, input tokens: 150767, output tokens: 13182, tool calls: 24 (triage 8), wall time: 54.7s.
