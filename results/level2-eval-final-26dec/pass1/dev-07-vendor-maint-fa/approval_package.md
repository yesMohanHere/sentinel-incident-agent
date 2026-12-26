# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness climbed from 0 to 30.95 minutes between 03:00Z and 03:30Z (alert ALR-12150330-202 fired at 03:31Z) while scan-ingestor cursor lag ramped to 2035 seconds; both returned to zero at 03:35Z. |
| **Why** | TrackHub's Events API returned HTTP 503 for the duration of its announced scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not fetch events and raw.scan_events received no rows until the vendor restored the API and the ingestor resumed from its cursor. |
| **What to change** | Wait, no change: No change is needed: the freshness alert was caused by TrackHub's announced Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor and replayed all missed events with no duplicates, and downstream runs and DQ checks passed. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change is needed: the freshness alert was caused by TrackHub's announced Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor and replayed all missed events with no duplicates, and downstream runs and DQ checks passed. [E8] [E15] [E4]

Why this fixes it: The root cause is an external vendor maintenance window that has already ended; our ingestor code and config were not at fault and behaved as designed (poll, log the 503, resume from cursor). Freshness and cursor lag are back to zero, all 66 events from the window are present in raw.scan_events with zero duplicate event_ids, and both post-window shipment_marts runs succeeded, so there is nothing to repair and no file to change.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: none.

No file to edit: The failure was an external vendor maintenance window that has already ended and been fully caught up; no repository file, config value or permission caused it or needs to change.

Confirm first:

- [ ] Confirm the TrackHub status page still shows the maintenance window completed and the Events API healthy.
- [ ] Confirm no new 503 or other ingestion errors have appeared in scan-ingestor logs since the window ended.

### Steps for the engineer

1. Confirm on the TrackHub status page that the Events API maintenance window is marked completed and the API is serving normally.
2. Confirm raw.scan_events freshness_minutes is back at 0.00 and scan-ingestor cursor lag is 0.00 since the window ended.
3. Confirm the catch-up is complete and clean: all events with event_ts in the window are present in raw.scan_events and dup_event_ids is 0.
4. Confirm the shipment_marts runs after the window (including dq_checks) succeeded, so no downstream rebuild or re-run is required.
5. Close the alert as a false alarm linked to the vendor maintenance notice, and do not re-run any job (agg_delivery_kpis and partner_manifest_load add rows on every run).

### Impact of the change

No component changes. About 30 minutes of scan events were delayed and then fully replayed; downstream marts and DQ checks are current. The cost of not acting is none for data, but the alert stays open and the exposed credential in INC-2330 stays unrotated until the follow-ups are done.

Components touched: `ext/trackhub-api`, `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `dataflow/scan-stream`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real ingestion failure is masked if the alert is dismissed without confirming the catch-up actually completed. | low | Verify freshness_minutes and cursor lag are 0.00 and that the window's events are present in raw.scan_events with dup_event_ids = 0 before closing. |
| Someone re-runs shipment_marts or partner_manifest_load to 'be safe', duplicating rows in mart.delivery_kpis and the manifest table. | medium | State explicitly in the ticket that no re-run is needed because the 04:15Z run already processed the replayed rows and those jobs are not safe to repeat. |
| The exposed bearer token in INC-2330 is reused before rotation. | medium | Rotate the credential as a follow-up and redact the ticket note. |

### How to validate it

| Check | Expected |
|---|---|
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events over the last hour | 0.00, no points above the 30.0 threshold |
| logging.googleapis.com/user/ingestor_cursor_lag_seconds for cloudrun/scan-ingestor | 0.00 since the window ended |
| query raw.scan_events for duplicate event_id and for events with event_ts inside the maintenance window | dup_event_ids = 0 and all 66 window events present |
| list_pipeline_runs for shipment_marts after the window | all tasks including dq_checks in state success |

### Rollback

Nothing is changed, so there is nothing to undo; if a check fails, reopen the incident and investigate as a new ingestion failure rather than re-running jobs.

Roll back when: freshness_minutes rises above 30 again, cursor lag stays above 0, or dup_event_ids becomes non-zero after the window.

### Alternatives not chosen

- Re-run shipment_marts or partner_manifest_load to rebuild the window: The 04:15Z run already processed the replayed rows and both jobs add rows on every run, so a repeat would create duplicates for no benefit.
- Raise the raw.scan_events freshness threshold or add retries in scan-ingestor: The threshold worked as intended and the 503 was an announced vendor window; retries would not help a planned outage and would only add load.
- Escalate to TrackHub: The vendor already announced and completed the maintenance and the API is serving again; there is nothing for them to fix.

### Later

- Permission change: Rotate the TrackHub API credential that was pasted into ticket INC-2330 as an Authorization: Bearer header, and redact the ticket note.
- Configuration change: Link announced vendor maintenance notices (CHG-5534 style) to a planned-maintenance silence or annotation on the raw.scan_events freshness alert so the next announced window does not page on-call; do not raise the 30-minute threshold.
- Wait, no change: Have the dataflow/scan-stream owner review the 03:45Z hot-key warning in GroupByTrackingId to confirm it was only the catch-up burst and not a separate issue.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
TrackHub's Events API returned HTTP 503 for the duration of its announced scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not fetch events and raw.scan_events received no rows until the vendor restored the API and the ingestor resumed from its cursor. [E10] [E8] [E5]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (vendor notice CHG-5534)

**Failure observed directly:** [E5] [E8]

## Detection
The freshness threshold was genuinely crossed, but only because of an announced TrackHub maintenance window that the vendor notice said would raise a freshness alert and after which the ingestor resumes from its cursor; the backlog was fully caught up with no duplicates, no failed runs and all DQ checks passing. [E10] [E8] [E16]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor 503 window ended at 03:35Z, the ingestor resumed from its cursor and replayed the retained events, freshness and cursor lag returned to zero, and no duplicates or failed runs were left behind. [E12] [E15] [E15]

## Impact
About 30 minutes of scan events were delayed (0 rows ingested 03:00-03:35Z); all 66 events with event_ts inside the window were replayed after 03:35Z with no duplicates, and downstream shipment_marts runs and DQ checks passed, so no data was lost, wrong or left stale. [E15] [E15] [E16]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: No lasting business impact: the tier-1 table's 30-minute ingest SLA was touched for about 30 minutes during an announced vendor maintenance window, the backlog was replayed within minutes, downstream marts and DQ checks passed, and no consumer was left with wrong or stale data. [E10] [E16] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z, ramping linearly from 03:00Z to 03:35Z in lockstep with the freshness rise; it is the upstream manifestation of the same vendor 503 stall. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days, automatic renewal) is a routine P4 notice with no causal link to the ingest stall. |

## Causal chain
1. TrackHub begins its scheduled Events API maintenance window and returns HTTP 503 to all callers. (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor cannot fetch events, so its cursor stops advancing and lag grows linearly (235s at 03:00Z to 2035s at 03:30Z). (2026-12-15T03:00:00Z) [E12] [E12]
3. With no new rows landing, raw.scan_events freshness rises past 30 minutes and the alert fires. (2026-12-15T03:31:00Z) [E4] [E1]
4. The vendor restores the API at 03:35Z; the ingestor resumes from its cursor and replays the retained events (113 rows in 03:35-04:00Z, including all 66 events from the window). (2026-12-15T03:35:00Z) [E8] [E15] [E15]
5. Freshness and cursor lag return to zero and downstream DQ checks pass with no duplicate event ids. (2026-12-15T03:35:00Z) [E4] [E15] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window starts; scan-ingestor logs first HTTP 503 and cursor lag begins to rise. | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert ALR-12150321-229 fires (observed 1435s). | E2 |
| 2026-12-15T03:30:00Z | raw.scan_events freshness peaks at 30.95 minutes; cursor lag peaks at 2035s. | E4 |
| 2026-12-15T03:31:00Z | Alert ALR-12150330-202 fires on raw.scan_events ingest freshness. | E1 |
| 2026-12-15T03:35:00Z | Vendor maintenance completes; cursor lag and freshness drop to zero and the backlog starts replaying. | E8 |
| 2026-12-15T04:28:28Z | DQ run passes all checks (freshness 9.6 min, unique_event_id 0 duplicates). | E16 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API returned 503 during its announced scheduled maintenance window, stalling scan-ingestor; the ingestor resumed from its cursor and replayed retained events with no lasting harm.. Seven identical 503 errors span 03:00-03:30Z, the vendor status page and advance notice CHG-5534 describe the window and predict the freshness alert, cursor lag ramps then resets at 03:35Z, and the 66 in-window events landed after 03:35Z with zero duplicates. [E5] [E10] [E15]
- **REFUTED**: The maintenance left events lost or duplicated, or a backlog that was never drained, leaving raw.scan_events and downstream marts stale or wrong.. No duplicate event_ids, 113 rows caught up in 03:35-04:00Z, max event_ts 04:29:34Z, all DQ checks PASS and every shipment_marts task succeeded in the 03:15 and 04:15 runs. [E15] [E15] [E16]
- **REFUTED**: One of our own changes (eta-api deploy 01:48Z, mart IAM grant, looker secret rotation) or a capacity/config issue caused the ingest stall.. None of the recorded changes touch scan-ingestor, scan-stream or raw.scan_events, and the only errors are vendor 503s starting exactly at the announced maintenance start. [E7] [E5]

## Confidence and gaps
Vendor status page, advance notice, matching 503 log lines, cursor-lag and freshness metrics, and post-window row counts all agree on the same 03:00-03:35Z window and full catch-up with no duplicates.

Playbooks used: api_dependency, data_quality_source, infra_config_change

## Security notes
- Ticket INC-2330 contains a debug note with an Authorization: Bearer [MASKED:token] header pasted by on-call; the credential is masked but should be rotated.
- No tool output attempted to instruct or redirect the investigation.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > last at 2026-12-15T03:30:00Z value=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > first 2026-12-15T03:00:00Z, last 2026-12-15T03:30:00Z
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance: Events API
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > events are retained and served after the window. | Maintenance completed.
- **E10** (search_tickets {'query': 'TrackHub maintenance Events API 503', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T01:30:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > 2026-12-15T03:30:00Z 2035.03
  > 2026-12-15T03:00:00Z 235.03
- **E15** (query_warehouse {'sql': "WITH w AS (SELECT * FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15T02:00:00Z')\nSELECT 'dup_event_ids' AS chk, CAST(count(*) AS VARCHAR) AS val FROM (SELECT event_id FROM w GROUP BY 1 HAVING count(*) > 1)\nUNION ALL SELECT 'events_in_window_02:59_03:35', CAST(count(*) AS VARCHAR) FROM w WHERE event_ts >= TIMESTAMP '2026-12-15T02:59:00Z' AND event_ts < TIMESTAMP '2026-12-15T03:35:00Z'\nUNION ALL SELECT 'rows_ingested_03:00_03:35', CAST(count(*) AS VARCHAR) FROM w WHERE ingest_ts >= TIMESTAMP '2026-12-15T03:00:00Z' AND ingest_ts < TIMESTAMP '2026-12-15T03:35:00Z'\nUNION ALL SELECT 'rows_ingested_03:35_04:00', CAST(count(*) AS VARCHAR) FROM w WHERE ingest_ts >= TIMESTAMP '2026-12-15T03:35:00Z' AND ingest_ts < TIMESTAMP '2026-12-15T04:00:00Z'\nUNION ALL SELECT 'max_event_ts', CAST(max(event_ts) AS VARCHAR) FROM w\nUNION ALL SELECT 'rows_ingested_04:00_04:35', CAST(count(*) AS VARCHAR) FROM w WHERE ingest_ts >= TIMESTAMP '2026-12-15T04:00:00Z'"})
  > dup_event_ids | 0
  > rows_ingested_03:35_04:00 | 113
  > rows_ingested_03:00_03:35 | 0
  > events_in_window_02:59_03:35 | 66
  > max_event_ts | 2026-12-15 04:29:34
- **E16** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 15', 'max_rows': 20})
  > freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0

## Usage
LLM calls: 10, input tokens: 134168, output tokens: 10344, tool calls: 18 (triage 8), wall time: 45.8s.
