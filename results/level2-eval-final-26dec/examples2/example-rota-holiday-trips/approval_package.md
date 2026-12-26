# Approval package: trips per hour far below normal

*Alert TRP-1225-0900 fired 2026-12-25T09:00:00Z; investigated at 2026-12-25T10:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | custom.googleapis.com/trips/per_hour on pubsub/trip-events fell to 2,947/h at 09:00Z (about 70% below the previous days), with the series down from 3,906/h at 2026-12-24T23:00Z to 713/h at 2026-12-25T00:00Z and still only 2,460/h at 10:00Z. |
| **Why** | Nothing failed. 25 December is a public holiday in Portugal, so trip demand fell to the forecast 25-30% of a normal weekday (matching 2025-12-25 actuals); the trips/per_hour alert policy compares against the previous four days and has no holiday calendar, so it fired on expected seasonal behaviour. |
| **What to change** | Wait, no change: Do nothing to the pipeline: the low trip volume is the forecast Christmas Day demand dip, not a fault. Acknowledge and close TRP-1225-0900 as expected seasonal behaviour and re-check once on 2026-12-26. **(PROPOSED, NOT APPLIED)** |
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

Do nothing to the pipeline: the low trip volume is the forecast Christmas Day demand dip, not a fault. Acknowledge and close TRP-1225-0900 as expected seasonal behaviour and re-check once on 2026-12-26. [E16] [E17] [E15]

Why this fixes it: 25 December is a Portuguese public holiday and OPS-640 forecast demand at 25-30% of a normal weekday, matching the 2025-12-25 actuals (54,600 trips vs 193,050 the week before). The trips_low policy compares each hour with the same hour on the previous four days and has no holiday calendar, so it fired on expected seasonal behaviour. Every downstream signal is healthy: no failed task instances, no BigQuery job errors, 0 late and 0 dead-letter records, and a Pub/Sub backlog of 1-5 s. There is no wrong data to repair and no code or config change that removes a cause, because nothing failed.

Component: `pubsub/trip-events` (owner: trips). Urgency: none.

No file to edit: Nothing in the repository is wrong: terraform/monitoring.tf implements the documented policy exactly as intended, and the pipeline processed every event. Editing the threshold or adding a holiday calendar is an improvement, not a repair, and belongs in follow_ups.

Confirm first:

- [ ] Confirm the 2026-12-25 daily mart run is scheduled and pending rather than failed, since the orchestrator shows no failed tasks but the pending run was not directly observed.
- [ ] Confirm no other alert or consumer-side issue is open for pubsub/trip-events or mart.trips_daily.

### Steps for the engineer

1. Confirm the alert is the only one open for this incident and that no change or audit events occurred in the last 48 h, so the dip has no operational cause.
2. Acknowledge TRP-1225-0900 and close it as expected seasonal behaviour, referencing OPS-640 and the 2025-12-25 comparison.
3. Notify consumers of mart.trips_daily that the 2026-12-25 row will land at roughly 25-30% of a normal weekday so it is not mistaken for a partial load.
4. Do not re-run or backfill anything: no run failed and no data is missing, late or duplicated.
5. Re-check on 2026-12-26 after the morning peak: trips/per_hour should be back in its usual range and the 2026-12-25 row present in mart.trips_daily; if not, reopen and escalate to the platform on-call.

### Impact of the change

No change to any component. Consumers keep receiving complete, non-duplicated trip data; the only cost of not acting is the alert staying open and on-call being paged again on the next holiday. Acting (raising the threshold or adding retries) would mask genuine traffic drops.

Components touched: `pubsub/trip-events`, `dataflow/trips-stream`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real traffic drop on a normal day is dismissed as seasonal because the alert was closed without investigation. | low | Re-check trips/per_hour and the 2026-12-25 mart row on 2026-12-26; reopen and escalate if volume is still depressed on a normal day or the row fails to load. |
| Consumers treat the low 2026-12-25 row in mart.trips_daily as a partial load and trigger their own backfills. | medium | Send the consumer notice in step 3 before the row lands. |

### How to validate it

| Check | Expected |
|---|---|
| trips/per_hour on pubsub/trip-events on 2026-12-26 after the morning peak | Back in the usual range, roughly 9,000-16,000/h, instead of the 261-4,117/h seen on 2026-12-25. |
| SELECT trip_date, SUM(trips) FROM mart.trips_daily WHERE trip_date = '2026-12-25' | One row present with roughly 25-30% of a normal weekday total, consistent with the 54,600 trips recorded on 2025-12-25. |
| dataflow/trips-stream window close logs and oldest_unacked_message_age on pubsub/trip-events | Still 0 late and 0 in dead-letter, backlog 1-5 s. |

### Rollback

No change is applied, so there is nothing to roll back; if the re-check on 2026-12-26 shows depressed volume or a missing mart row, reopen TRP-1225-0900 and escalate to the platform on-call.

Roll back when: trips/per_hour is still far below normal on 2026-12-26, or the 2026-12-25 row is absent from mart.trips_daily, or late/dead-letter counts rise above zero.

### Alternatives not chosen

- Raise the trips_low threshold or add retries to the alert policy now: The metric is correct; loosening the threshold would hide genuine traffic drops and does not address any failure, since none occurred.
- Backfill or re-run the 2026-12-25 daily mart load: No run failed and no data is missing; the day is simply not due yet at 10:30Z, and a re-run would risk duplicate rows for no benefit.

### Later

- Configuration change: Make the trips_low alert policy holiday-aware, or schedule a silence/maintenance window for holidays announced in tickets like OPS-640, so expected seasonal dips do not page on-call.
- Code change: Add a prior-year same-day comparison as a secondary condition on the trips_low policy so seasonal dips self-explain in the alert payload.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

Figures not found in the evidence: recommendation.validation[0].expected: 9,000

## Root cause
Nothing failed. 25 December is a public holiday in Portugal, so trip demand fell to the forecast 25-30% of a normal weekday (matching 2025-12-25 actuals); the trips/per_hour alert policy compares against the previous four days and has no holiday calendar, so it fired on expected seasonal behaviour. [E16] [E17] [E9]

**Trigger:** Christmas Day public holiday in Portugal (expected seasonal demand dip, announced in OPS-640)

**Failure observed directly:** [E16] [E17] [E15]

## Detection
The metric genuinely crossed its threshold, but the drop is announced, expected seasonal behaviour: OPS-640 forecast 25-30% of a normal weekday for 25 December, the 2025-12-25 actuals show the same 28% ratio, and the alert policy explicitly does not know public holidays. No run failed, no backlog built up and no data was lost or left stale. [E16] [E17] [E15]

**Outcome:** ongoing; recovery: not recovered; lasting harm: none. The low trip volume is the forecast Christmas Day demand dip (still low at 10:00Z, 2,460/h) rather than a fault, and every downstream check shows the pipeline fully keeping up with no lost, late or duplicated data. [E16] [E11] [E13]

## Impact
None. Trip events are lower because riders are making fewer trips on a Portuguese public holiday; the stream processed every event with no late or dead-letter records, the backlog never exceeded 5 s, and the daily mart is loaded normally through 2026-12-24. No data is missing, wrong or duplicated for consumers. [E13] [E11] [E14]

Affected components: `pubsub/trip-events`

Severity rationale: No business impact: the reduced volume is the forecast public-holiday demand (25-30% of a normal weekday), the streaming pipeline closed every hourly window with 0 late and 0 dead-letter, Pub/Sub backlog stayed at 1-5 s, gateway error ratio was flat, and mart.trips_daily is complete through 2026-12-24. No SLA breach and no downstream spread. [E16] [E11] [E12]

## Causal chain
1. 25 December is a public holiday in Portugal; OPS-640 forecast demand at 25-30% of a normal weekday, as in 2024 and 2025. (2026-12-18T10:00:00Z) [E16]
2. Trip events into pubsub/trip-events drop from 3,906/h at 23:00Z to 713/h at 00:00Z and stay at 261-4,117/h through the morning. (2026-12-25T00:00:00Z) [E9] [E4]
3. The alert policy compares the hour with the same hour on the previous four days and has no holiday calendar, so the expected dip trips the threshold. (2026-12-25T09:00:00Z) [E17] [E1]
4. Downstream stayed healthy: dataflow/trips-stream closed every hourly window with 0 late and 0 in dead-letter, and the Pub/Sub backlog stayed at 1-5 s. (2026-12-25T10:08:00Z) [E11] [E13]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-18T10:00:00Z | OPS-640 change ticket announces the Christmas holiday demand forecast of 25-30% of a normal weekday. | E16 |
| 2026-12-25T00:00:00Z | Hourly trip events fall to 713/h from 3,906/h the previous hour, the start of the holiday dip. | E9 |
| 2026-12-25T03:00:00Z | Daily minimum of 261 trip events per hour. | E9 |
| 2026-12-25T06:50:00Z | Maps provider reports slower route responses (resolved 07:40Z, requests succeeded); starts six hours after the dip. | E8 |
| 2026-12-25T09:00:00Z | Alert TRP-1225-0900 fires with observed value 2,947 trips/h. | E1 |
| 2026-12-25T10:08:00Z | dataflow/trips-stream closes its latest hourly window with 0 late and 0 in dead-letter. | E11 |
| 2026-12-25T10:00:00Z | Latest metric point is 2,460 trips/h, still at holiday level. | E4 |

## Hypotheses considered
- **SUPPORTED**: Expected Christmas Day public-holiday demand dip (25-30% of a normal weekday) tripping an alert policy with no holiday calendar.. OPS-640 forecast the dip, 2025-12-25 actuals show the same 28% ratio, today's 00:00-10:00Z volume is approx. 27% of 2026-12-24, and monitoring.tf states the policy does not know public holidays. [E16] [E17] [E15]
- **REFUTED**: Ingestion edge (rider-app -> cloudrun/trip-gateway) failing or throttled, so fewer events reach the topic.. Gateway request error ratio stayed at 0.001-0.002 (baseline median 0.0014) and the only warning was a single 1.9 s slow maps response, not an error. [E14] [E5]
- **REFUTED**: Streaming pipeline (dataflow/trips-stream) or Pub/Sub stalled, losing or delaying events.. Every hourly window closed with 0 late and 0 in dead-letter, oldest unacked message age stayed at 1-5 s, and there were no failed task instances. [E11] [E13] [E6]
- **REFUTED**: Maps provider degradation (06:50-07:40Z) suppressed trip creation.. The vendor incident began at 06:50Z, six hours after the dip started at 00:00Z, and requests succeeded. [E8] [E9]

## Confidence and gaps
The forecast ticket, the prior-year actuals, the alert policy comment and the healthy pipeline metrics all agree; no change events occurred and the only vendor notice is too late to explain the onset.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 28; hypotheses_considered[0]: 28; hypotheses_considered[0]: 27

Playbooks used: other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Trip events are about 70% below the previous days.
  > "observed_value": 2947
- **E4** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': '2026-12-25T03:00:00Z'})
  > in window: min=261.00 max=4117.00 mean=2075.50 last=2460.00 at 2026-12-25T10:00:00Z
  > last=2460.00 at 2026-12-25T10:00:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-25T05:00:00Z', 'limit': 25})
  > Slow response from maps provider (1.9 s), request completed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-24T21:00:00Z', 'limit': 12})
  > 0 task instances in [2026-12-24T21:00:00Z, 2026-12-25T10:30:00Z]
- **E8** (get_service_health {'start': '2026-12-24T09:00:00Z'})
  > 2026-12-25T06:50:00Z -\> 2026-12-25T07:40:00Z: Slower route responses
  > Requests were slower but succeeded.
- **E9** (get_metric {'metric': 'custom.googleapis.com/trips/per_hour', 'resource': 'pubsub/trip-events', 'start': 'now-48h'})
  > 2026-12-25T00:00:00Z 713.00
  > 2026-12-25T03:00:00Z 261.00
- **E11** (search_logs {'component': 'dataflow/trips-stream', 'start': 'now-24h', 'limit': 25})
  > Window closed: 0 late, 0 in dead-letter
  > 2026-12-25T10:08:00Z INFO    dataflow/trips-stream: Window closed: 0 late, 0 in dead-letter
- **E12** (query_warehouse {'sql': 'SELECT * FROM mart.trips_daily ORDER BY 1 DESC LIMIT 20'})
  > 2026-12-24 | Lisbon | 118581 | 114312 | 2026-12-25 00:09:00+00:00
- **E13** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/trip-events', 'start': 'now-24h'})
  > in window: min=1.00 max=5.00 mean=3.21 last=4.00 at 2026-12-25T10:00:00Z
- **E14** (get_metric {'metric': 'run.googleapis.com/request_error_ratio', 'resource': 'cloudrun/trip-gateway', 'start': 'now-24h'})
  > in window: min=0.001 max=0.002 mean=0.001437 last=0.0017 at 2026-12-25T10:00:00Z
- **E15** (query_warehouse {'sql': "SELECT trip_date, SUM(trips) AS trips, SUM(completed) AS completed FROM mart.trips_daily WHERE trip_date >= '2025-12-15' AND trip_date <= '2026-01-05' GROUP BY 1 ORDER BY 1"})
  > 2025-12-25 | 54600 | 52688
- **E16** (search_tickets {'query': 'Christmas holiday low traffic expected seasonal', 'limit': 10})
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday
  > Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025
  > 25 December is a public holiday in Portugal. Demand forecast: 25-30% of a normal weekday, as in 2024 and 2025.
- **E17** (repo_grep {'pattern': 'trips/per_hour|previous days|holiday'})
  > compares with the same hour on the previous four days; does not know public holidays

## Usage
LLM calls: 11, input tokens: 112550, output tokens: 12298, tool calls: 21 (triage 8), wall time: 48.5s.
