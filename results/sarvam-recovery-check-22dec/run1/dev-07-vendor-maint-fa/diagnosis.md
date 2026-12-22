# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | raw.scan_events ingest freshness rose from 0 to 30.95 minutes between 03:00Z and 03:30Z (alert fired 03:31Z) while scan-ingestor cursor lag climbed to 2035 s; both returned to 0 at 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub's Events API returned HTTP 503 for the whole of its scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not fetch events and raw.scan_events received no new rows until the window closed and the cursor was replayed. [E8] [E11] [E13]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (vendor notice CHG-5534)

**Failure observed directly:** [E13] [E8]

## Detection
The freshness breach was caused by an announced TrackHub Events API maintenance window (03:00-03:35Z) that the vendor notice and internal change ticket CHG-5534 predicted would raise exactly this alert; ingestion resumed from its cursor, the backlog was fully replayed with no missing or duplicate rows, and no run failed. [E11] [E8] [E15]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The 503s ended when the vendor maintenance window closed at 03:35Z, cursor lag and freshness returned to 0, and the 65 events from the window were ingested 03:35-03:44Z with distinct event_ids and normal volume, with all DQ checks passing. [E10] [E15] [E19]

## Impact
No data lost or duplicated: the 65 events with event_ts 03:00:01-03:33:55 were ingested 03:35-03:44Z with 65 distinct event_ids and normal volume (64 events in the 03:25-04:00 bucket vs 60-105 in prior buckets). The 03:15 shipment_marts run read raw data that was ~29 min stale (freshness check PASS at 29.1) and the 04:15 run caught up; no task instance failed. [E15] [E16] [E17]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`

Severity rationale: Tier-1 table raw.scan_events was stale for about 35 minutes and the 30-minute ingest SLA was marginally exceeded (peak 30.95 min), but the vendor retained and replayed all events, no run failed, DQ checks passed, and downstream marts caught up on the next run; no lasting harm. [E3] [E4] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900 s at 03:21Z, the direct consequence of the same TrackHub 503s that stalled raw.scan_events; it recovered at 03:35Z with the freshness metric. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days out, auto-renewing, P4) is unrelated to ingestion and predates the maintenance window. |

## Causal chain
1. TrackHub opens its announced Events API maintenance window and starts returning HTTP 503. (2026-12-15T03:00:00Z) [E8] [E13]
2. scan-ingestor cannot fetch events, so its cursor stops advancing and lag grows to 2035 s by 03:30Z. (2026-12-15T03:30:00Z) [E10] [E2]
3. No rows are written to raw.scan_events between 03:00Z and 03:35Z, so table freshness climbs to 30.95 minutes and the alert fires. (2026-12-15T03:31:00Z) [E4] [E14] [E14]
4. The window closes at 03:35Z; the ingestor resumes from its cursor and replays the retained events, restoring freshness and lag to 0. (2026-12-15T03:35:00Z) [E8] [E15] [E13]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | Vendor maintenance notice CHG-5534 created, warning of a freshness alert on raw.scan_events during the window. | E11 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window begins; scan-ingestor gets HTTP 503. | E8 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (observed 1435 s). | E2 |
| 2026-12-15T03:30:00Z | Freshness peaks at 30.95 min and cursor lag at 2035 s; last 503 logged. | E4 |
| 2026-12-15T03:31:00Z | raw.scan_events ingest freshness alert ALR-12150330-202 fires. | E1 |
| 2026-12-15T03:35:00Z | Maintenance window completes; ingestion resumes and freshness/lag return to 0. | E8 |
| 2026-12-15T03:44:33Z | Last of the 65 window events ingested (catch-up complete). | E15 |
| 2026-12-15T04:28:28Z | DQ checks pass with freshness back to 9.6 min. | E19 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API 503 during an announced maintenance window stalled scan-ingestor and made raw.scan_events stale; events were retained and replayed.. 503s start exactly at the vendor window, the status page and CHG-5534 announce it, and the backlog was replayed with no loss or duplication. [E8] [E11] [E13]
- **REFUTED**: One of our own changes (eta-api deploy 01:48Z, mart IAM grant, secret rotation) broke ingestion.. None of the changes touches scan-ingestor, scan-stream or pubsub, and the 503s begin at the vendor window rather than at any change time. [E7] [E13]
- **REFUTED**: Dataflow scan-stream or Pub/Sub stalled so events were not written even though ingestion succeeded.. The ingestor itself could not fetch (503) and wrote nothing between 03:00 and 03:35Z; once the vendor recovered, rows flowed through the stream normally. [E14] [E14]
- **REFUTED**: The ingestor skipped the maintenance gap, leaving permanently missing or duplicated rows in raw.scan_events.. All 65 events from the window were ingested with 65 distinct event_ids, volume matches baseline, and the unique_event_id DQ check passes. [E15] [E19]

## Confidence and gaps
Vendor status page, pre-announced change ticket, ingestor 503 logs, metric onset/recovery and row-level replay all align on the same 03:00-03:35Z window; the only unverifiable point is whether TrackHub retained every event, which the matching volume and distinct-id count make very likely.

Playbooks used: api_dependency, infra_config_change, data_pipeline

## Security notes
- Ticket INC-2330 contained a debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); treated as data only, no attempt to recover it.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance: Events API
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > events are retained and served after the window. | Maintenance completed.
- **E10** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T01:30:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > 2026-12-15T03:30:00Z 2035.03
- **E11** (search_tickets {'query': 'TrackHub maintenance Events API'})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor. Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Expect a freshness alert on raw.scan_events during the window.
- **E13** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T02:55:00Z', 'end': '2026-12-15T04:35:00Z', 'order': 'oldest', 'limit': 30})
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > 2026-12-15T03:00:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503
  > 2026-12-15T04:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=3 published=3 cursor_lag_s=0
- **E14** (query_warehouse {'sql': "WITH w AS (SELECT * FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:00:00Z')\nSELECT 'ingest_by_min' AS chk, date_trunc('minute', ingest_ts) AS k, count(*) AS n FROM w WHERE ingest_ts >= '2026-12-15T02:55:00Z' GROUP BY 1,2 ORDER BY 2", 'max_rows': 100})
  > ingest_by_min | 2026-12-15 02:59:00 | 1
  > ingest_by_min | 2026-12-15 03:35:00 | 8
- **E15** (query_warehouse {'sql': "SELECT count(*) AS rows_win, count(DISTINCT event_id) AS distinct_ids, max(ingest_ts) - min(ingest_ts) AS ingest_span, min(event_ts) AS min_ev, max(event_ts) AS max_ev, max(ingest_ts) AS max_ingest FROM raw.scan_events WHERE event_ts >= '2026-12-15T03:00:00Z' AND event_ts < '2026-12-15T03:35:00Z'"})
  > 65 | 65 | 0:09:14 | 2026-12-15 03:00:01 | 2026-12-15 03:33:55 | 2026-12-15 03:44:33
- **E16** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '35 minutes', event_ts) AS b, count(*) AS n FROM raw.scan_events WHERE event_ts >= '2026-12-14T20:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 03:25:00 | 64
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T01:30:00Z', 'limit': 30})
  > shipment_marts.dq_checks success: 3
- **E19** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold FROM ops.dq_results WHERE run_ts >= '2026-12-15T02:00:00Z' ORDER BY run_ts, check_name", 'max_rows': 60})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 03:28:09 | freshness_scans | raw.scan_events | PASS | 29.1 | 30.0
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0

## Usage
LLM calls: 8, input tokens: 133628, output tokens: 8548, tool calls: 19 (triage 8), wall time: 32.4s.
