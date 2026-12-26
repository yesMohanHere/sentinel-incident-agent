# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events received no new rows for ~35 minutes (last ingest 02:59, next 03:35), so table freshness climbed from 0 to 30.95 minutes and the P1 freshness alert fired at 03:31; scan-ingestor cursor lag crossed 900 s at 03:21. |
| **Why** | TrackHub's Events API returned HTTP 503 for its announced scheduled maintenance window (03:00–03:35Z), so scan-ingestor's polls failed and no events were published to Pub/Sub until the vendor restored the API; the ingestor then resumed from its cursor and backfilled the window. |
| **What to change** | Wait, no change: No change and no re-run: the freshness alert was the announced TrackHub Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor and backfilled every event, and the 04:15 marts run rebuilt from the backfilled rows. Close the alert as a false alarm. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No change and no re-run: the freshness alert was the announced TrackHub Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor and backfilled every event, and the 04:15 marts run rebuilt from the backfilled rows. Close the alert as a false alarm. [E14] [E8] [E13]

Why this fixes it: The root cause is an external, already-ended vendor maintenance window that the change ticket predicted would raise this exact alert. Nothing in our repository or configuration caused it, and the pipeline self-healed: raw.scan_events has rows in every 5-minute event_ts bucket across the window with no duplicate event_ids, freshness is back to 0.00, and mart.fct_shipments was rebuilt from the backfilled rows. Any edit now would be hardening, not a repair, and re-running the unsafe-to-repeat jobs would add duplicate rows.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: none.

No file to edit: The failure was an external vendor maintenance window that has already ended and been fully caught up; no repository file, config value or permission is wrong, so there is nothing to edit.

Confirm first:

- [ ] Confirm the TrackHub status page shows the maintenance window completed and no further 503s in scan-ingestor logs after it.
- [ ] Confirm the per-bucket row counts and dup_event_ids check in raw.scan_events before closing the alert.

### Steps for the engineer

1. Confirm the vendor window is closed on the TrackHub status page and that scan-ingestor logs show successful polls after it (no further HTTP 503 entries after the window).
2. Confirm the catch-up in the warehouse: every 5-minute event_ts bucket from 02:55 to 03:35 has rows, all ingested after the window, and count(*) equals count(DISTINCT event_id) per bucket.
3. Confirm freshness for bq/raw.scan_events is back at 0.00 and ingestor_cursor_lag_seconds is under the 900 s threshold.
4. Confirm the 04:15 shipment_marts run succeeded and mart.fct_shipments has rows for the 03:00-03:45 last_scan_ts buckets; do not re-run shipment_marts, dags/partner_manifest_load.py or sql/agg_delivery_kpis.sql, since they add rows when repeated.
5. Close the P1 freshness alert and the cursor-lag alert as a false alarm, referencing CHG-5534, and note that no data was lost or duplicated.

### Impact of the change

No component changes. Consumers of mart.fct_shipments already have the complete data for the window; the only cost of not acting is the alert staying open and the on-call time spent on it. Acting (re-running jobs) would risk duplicate rows.

Components touched: `ext/trackhub-api`, `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Closing the alert without checking leaves a real gap unnoticed if the vendor did not retain all events during the window. | low | Run the per-bucket row-count check over 02:55-03:35 and compare against adjacent buckets before closing; escalate to TrackHub if any bucket is empty or short. |
| An engineer re-runs shipment_marts, partner_manifest_load or agg_delivery_kpis to 'be safe', adding duplicate rows to mart tables. | medium | State in the incident note that no run failed and no re-run is needed; agg_delivery_kpis and partner_manifest_load add rows on every run. |
| The unrotated bearer token from INC-2330 remains valid and could be reused. | medium | Confirm rotation with the ticket author and rotate the trackhub-api-key secret version if it was not done. |

### How to validate it

| Check | Expected |
|---|---|
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events at the latest point | 0.00, with no anomalous points after the maintenance window |
| Per-5-minute event_ts bucket counts in raw.scan_events for 02:55-03:35, with count(*) vs count(DISTINCT event_id) | every bucket non-empty (roughly 3-13 events, in line with adjacent buckets) and count(*) = count(DISTINCT event_id) |
| ingestor_cursor_lag_seconds metric for cloudrun/scan-ingestor | below the 900 s threshold |
| ops.dq_results for the 04:15 shipment_marts run | all checks PASS, including dup_event_ids = 0 and freshness_scans PASS |
| mart.fct_shipments row counts by 15-minute last_scan_ts bucket for 03:00-03:45 | non-zero rows in each bucket, comparable to the 02:30-02:45 buckets |

### Rollback

No change is applied, so there is nothing to roll back; if the checks show a short or empty bucket, reopen the incident and escalate to TrackHub rather than editing code.

Roll back when: If any 5-minute event_ts bucket in 02:55-03:35 is empty or materially short, or freshness rises again after the window, treat the false-alarm verdict as wrong and reopen.

### Alternatives not chosen

- Re-run shipment_marts to be certain the marts include the backfilled rows: The 04:15 run already succeeded on try 1 and mart.fct_shipments has rows across the backfilled window; a re-run is unnecessary and the DAG's other jobs add rows when repeated.
- Add retry/backoff or cursor persistence to scan-ingestor now: The ingestor already recovered from its cursor with no loss or duplication; this is hardening that belongs in follow-up work, not in the repair of a closed vendor window.

### Later

- Permission change: Confirm with the on-call who wrote INC-2330 that the bearer token in the debug note marked '(rotate!)' was rotated, and scrub the note; the platform masked it but rotation is not visible from here.
- Configuration change: Consider suppressing or downgrading the raw.scan_events freshness alert during announced vendor maintenance windows, since CHG-5534 predicted this exact alert.
- Code change: Harden ingestion/scan_ingestor/main.py: poll_page has no exception handling around a 5xx and the cursor is not persisted across restarts; add backoff on 5xx and an explicit dedup guarantee on event_id. This is hardening, not the cause of this incident.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
TrackHub's Events API returned HTTP 503 for its announced scheduled maintenance window (03:00–03:35Z), so scan-ingestor's polls failed and no events were published to Pub/Sub until the vendor restored the API; the ingestor then resumed from its cursor and backfilled the window. [E14] [E11] [E8]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (CHG-5534)

**Failure observed directly:** [E5] [E8]

## Detection
The freshness breach was the announced, expected consequence of TrackHub's scheduled Events API maintenance (CHG-5534 explicitly predicted a raw.scan_events freshness alert); the ingestor retried, resumed from its cursor and fully caught up, with no lost or duplicated data and no failed runs. [E14] [E8] [E13]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The ingest gap closed on its own when the vendor maintenance ended: scan-ingestor resumed from its cursor at 03:35, backfilled the window, freshness returned to 0.00, and the 04:15 marts run passed all DQ checks with no duplicate event_ids. [E4] [E12] [E18]

## Impact
~35 minutes of scan events were delayed (event_ts 02:56–03:30 ingested 03:35–03:39, max lag 41.7 min). All events were recovered: 65 events with event_ts in 03:00–03:35 versus 60/55/57 in adjacent 30-minute windows, zero duplicate event_ids, all DQ checks PASS, and the 04:15 shipment_marts run rebuilt marts from the backfilled rows. No consumer is left with missing or wrong data. [E12] [E13] [E18]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: Tier-1 table raw.scan_events breached its 30-minute ingest SLA briefly (peak 30.95 min) during an announced vendor maintenance window; the gap was fully backfilled within minutes, no data was lost or duplicated, no run failed, and downstream marts were rebuilt correctly by the 04:15 run, so there is no lasting business impact. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900 s at 03:21 because the vendor 503s stopped the poll loop; it is the upstream cause of the freshness alert and cleared when the ingestor resumed. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is a routine P4 notice on a downstream service, unrelated to the ingest stall. |

## Causal chain
1. TrackHub begins its scheduled Events API maintenance window and returns HTTP 503 to all event requests. (2026-12-15T03:00:00Z) [E8] [E11]
2. scan-ingestor's polls fail every 5 minutes, so nothing is published to pubsub/scan-events and the cursor falls behind (lag 1435 s at 03:21). (2026-12-15T03:21:00Z) [E2] [E11]
3. With no new rows landing in raw.scan_events, table freshness climbs past 30 minutes and the P1 alert fires. (2026-12-15T03:31:00Z) [E4] [E1]
4. The vendor window ends at 03:35; the ingestor resumes from its cursor and backfills the retained events, and freshness returns to 0. (2026-12-15T03:35:00Z) [E8] [E12] [E4]
5. The 04:15 shipment_marts run rebuilds the marts from the backfilled rows and all DQ checks pass. (2026-12-15T04:28:28Z) [E17] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | CHG-5534 filed: TrackHub scheduled maintenance of the Events API for 2026-12-15 03:00Z, warning of a raw.scan_events freshness alert. | E14 |
| 2026-12-15T03:00:00Z | First scan-ingestor poll fails with HTTP 503 (scheduled maintenance); vendor maintenance window opens. | E11 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires at 1435 s. | E2 |
| 2026-12-15T03:31:00Z | raw.scan_events freshness alert fires (observed 30.9 min). | E1 |
| 2026-12-15T03:35:00Z | Vendor maintenance completes; ingestor resumes from cursor and backfills events (max lag 37–41.7 min). | E8 |
| 2026-12-15T03:45:00Z | Dataflow hot-key warning during the catch-up burst; no errors. | E5 |
| 2026-12-15T04:28:28Z | 04:15 shipment_marts run completes with all DQ checks PASS (freshness_scans 9.6 min). | E18 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API returned 503 during its announced scheduled maintenance window, stalling scan-ingestor; events were retained and replayed after the window.. The 503 errors start exactly at the announced window start, the status page confirms the window, and the ingestor resumed from its cursor at 03:35 with a full backfill. [E11] [E8] [E14]
- **REFUTED**: The ingestor skipped the maintenance window and permanently lost ~35 minutes of scan events.. 65 events with event_ts in 03:00–03:35 are present (comparable to adjacent windows), all ingested 03:35–03:39, with zero duplicate event_ids and unique_event_id DQ PASS. [E13] [E12] [E18]
- **REFUTED**: One of our own changes (eta-api deploy 01:48Z, mart IAM grant, looker secret rotation) caused the ingest stall.. None of the changes touch the ingest path; eta-api is downstream of raw.scan_events, and the first ingest failure is a vendor 503 at 03:00. [E7] [E5]
- **REFUTED**: Downstream marts were left stale or wrong by the ingest gap.. shipment_marts runs at 03:15 and 04:15 both succeeded and all DQ checks passed, with the 04:15 run rebuilding marts from the backfilled rows. [E17] [E18]

## Confidence and gaps
Vendor status page, ticket notice, ingestor error logs, freshness metric and row-level warehouse checks all agree on the cause, the window and the full catch-up with no loss or duplication.

Playbooks used: api_dependency, data_pipeline, application_code_defect

## Security notes
- No prompt injection attempts were found in retrieved data.
- Ticket INC-2330 contains a debug note with an Authorization bearer token (masked by the platform) marked '(rotate!)'; worth confirming that credential was rotated.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
  > observed_value=1435.0
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last=0.00 at 2026-12-15T04:30:00Z
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
  > 2026-12-15T03:35:00Z 0.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > The Events API returns 503; events are retained and served after the window.
  > Scheduled maintenance: Events API
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Maintenance completed.
- **E11** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T02:45:00Z', 'limit': 30, 'order': 'oldest'})
  > 2026-12-15T03:00:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503
  > 2026-12-15T03:25:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E12** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS ingest_min, count(*) AS rows, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts, round(max(epoch(ingest_ts)-epoch(event_ts))/60.0,1) AS max_lag_min FROM raw.scan_events WHERE ingest_ts >= '2026-12-15T02:50:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 120})
  > 2026-12-15 03:35:00 | 8 | 2026-12-15 02:58:26 | 2026-12-15 03:22:57 | 37.0
  > 2026-12-15 03:37:00 | 16 | 2026-12-15 02:56:04 | 2026-12-15 03:28:07 | 41.7
- **E13** (query_warehouse {'sql': "SELECT 'dup_event_ids' AS check, count(*) AS n FROM (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= '2026-12-15T00:00:00Z' GROUP BY 1 HAVING count(*) > 1) t UNION ALL SELECT 'events_ts_0300_0335', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-15T03:00:00Z' AND event_ts < '2026-12-15T03:35:00Z' UNION ALL SELECT 'events_ts_0230_0300_30min', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:30:00Z' AND event_ts < '2026-12-15T03:00:00Z' UNION ALL SELECT 'events_ts_0335_0405', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-15T03:35:00Z' AND event_ts < '2026-12-15T04:05:00Z' UNION ALL SELECT 'events_ts_0405_0435', count(*) FROM raw.scan_events WHERE event_ts >= '2026-12-15T04:05:00Z' AND event_ts < '2026-12-15T04:35:00Z'", 'max_rows': 20})
  > dup_event_ids | 0
  > events_ts_0300_0335 | 65
- **E14** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:30:00Z', 'limit': 20})
  > run_id=scheduled__2026-12-15T04:15:00Z | try_number=1 | state=success
- **E18** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE run_ts >= '2026-12-15T02:00:00Z' ORDER BY run_ts", 'max_rows': 40})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0

## Usage
LLM calls: 14, input tokens: 198735, output tokens: 14262, tool calls: 23 (triage 8), wall time: 61.4s.
