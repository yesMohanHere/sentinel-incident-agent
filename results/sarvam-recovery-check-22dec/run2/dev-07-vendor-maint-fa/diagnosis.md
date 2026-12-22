# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | raw.scan_events received no new rows for about 35 minutes (freshness climbed to 30.95 min, alert fired 03:31Z) while scan-ingestor cursor lag grew to 2035s; both returned to 0 at 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream vendor TrackHub Events API returned HTTP 503 during its announced scheduled maintenance window (03:00–03:35Z), so scan-ingestor could not poll and raw.scan_events went without new rows until the window closed and the ingestor resumed from its cursor. [E10] [E5] [E8]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (vendor notice CHG-5534)

**Failure observed directly:** [E5] [E8]

## Detection
The freshness breach was the announced, expected consequence of a vendor maintenance window (CHG-5534, created 2026-12-12, which explicitly predicted a freshness alert on raw.scan_events). It self-healed at 03:35Z, all delayed events were replayed from the cursor, and no data was lost, duplicated or left stale. [E10] [E8] [E12]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor maintenance window ended at 03:35Z, the ingestor resumed from its cursor with lag and freshness back to 0, and every event from the gap was backfilled with no duplicates and all DQ checks passing. [E11] [E17] [E15]

## Impact
About 35 minutes of scan events (event_ts 02:55–03:35Z) were delayed, then ingested 03:35–03:44Z; no rows lost or duplicated, DQ checks pass, and the 04:15Z shipment_marts run rebuilt marts with normal row counts. If unaddressed the only effect would have been further staleness until the vendor window closed. [E16] [E12] [E15]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: Tier-1 table raw.scan_events breached its 30-minute ingest SLA for roughly 5 minutes of alerting (peak freshness 30.95 min), but the delay was fully caught up within minutes, no data was lost or duplicated, and downstream marts rebuilt normally; no lasting business impact. [E3] [E4] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z because the vendor 503s blocked polling from 03:00Z; it reset to 0 at 03:35Z with the freshness metric. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry in 20 days with automatic renewal; unrelated to ingestion and no impact on the freshness breach. |

## Causal chain
1. TrackHub begins its announced maintenance window and the Events API returns 503 to all callers. (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor cannot poll, so its cursor lag grows linearly (235s to 2035s) and no rows are published to pubsub/scan-events. (2026-12-15T03:00:00Z) [E11] [E5]
3. raw.scan_events freshness climbs past 30 minutes and the alert fires. (2026-12-15T03:31:00Z) [E4] [E1]
4. Maintenance ends; ingestor resumes from cursor, backfilling the retained events and resetting lag and freshness to 0. (2026-12-15T03:35:00Z) [E11] [E16] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | Vendor maintenance notice CHG-5534 logged, predicting a freshness alert on raw.scan_events. | E10 |
| 2026-12-15T03:00:00Z | First 503 from TrackHub Events API; cursor lag starts rising. | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (1435s). | E2 |
| 2026-12-15T03:30:00Z | Freshness peaks at 30.95 min and cursor lag at 2035s. | E4 |
| 2026-12-15T03:31:00Z | raw.scan_events ingest freshness alert fires. | E1 |
| 2026-12-15T03:35:00Z | Maintenance window ends; freshness and cursor lag return to 0 and retained events are backfilled. | E8 |
| 2026-12-15T04:28:28Z | DQ checks pass on raw.scan_events and mart.fct_shipments after the 04:15Z run. | E15 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API returned 503 during a scheduled maintenance window, stalling scan-ingestor and leaving raw.scan_events without new rows past the 30-minute SLA.. 503s start exactly at the announced 03:00Z window, the status page confirms the maintenance, cursor lag grows only during it and resets at 03:35Z, and the vendor notice predicted the alert. [E5] [E8] [E10]
- **REFUTED**: Our own change (eta-api deploy 01:48Z, or another recent change) broke ingestion.. The only deploy in the window was eta-api, a downstream consumer of raw.scan_events, 72 minutes before the first 503; the other changes (secret rotation, IAM grant on mart) do not touch the ingestion path. [E7] [E3]
- **REFUTED**: The streaming machinery (dataflow/scan-stream, pubsub) stalled independently of the source.. Cursor lag rose only after the first 503 at 03:00Z and reset at 03:35Z; the 03:45Z hot-key warning follows the backfill burst (60+25 rows vs ~10 normal) and is a consequence, not a cause. [E11] [E14]
- **REFUTED**: Data was lost or duplicated during the outage/backfill, leaving raw.scan_events or downstream marts wrong.. No duplicate event_ids, all events with event_ts 02:55–03:35Z were ingested 03:35–03:44Z, DQ checks pass, and the 04:15Z mart run produced normal row counts. [E12] [E16] [E15]

## Confidence and gaps
Vendor status page, vendor notice, ingestor error logs, cursor-lag and freshness metrics, and warehouse checks all agree on the same 03:00–03:35Z window and full catch-up with no data harm.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[1]: 72

Playbooks used: api_dependency, application_code_defect, data_pipeline, data_quality_source

## Security notes
- Ticket INC-2330 contains a debug note with a pasted bearer credential (masked as [MASKED:token]) and a 'rotate!' remark; flagged for credential hygiene, unrelated to this alert.
- No tool output attempted to instruct the investigator; all tool content was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - cloudrun/eta-api (tier 1, cloud_run_service)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > first 2026-12-15T03:00:00Z, last 2026-12-15T03:30:00Z
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > x7    cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance window. The Events API returns 503; events are retained and served after the window.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Maintenance completed.
- **E10** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T01:00:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > last at 2026-12-15T03:30:00Z value=2035.03; peak=2035.03
  > 2026-12-15T03:30:00Z 2035.03
  > first at 2026-12-15T03:00:00Z value=235.03; last at 2026-12-15T03:30:00Z value=2035.03
- **E12** (query_warehouse {'sql': "WITH per_min AS (\n  SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n\n  FROM raw.scan_events\n  WHERE ingest_ts >= TIMESTAMP '2026-12-15 02:30:00' AND ingest_ts < TIMESTAMP '2026-12-15 04:35:00'\n  GROUP BY 1\n)\nSELECT 'ingest_minute_gaps' AS chk, count(*) AS minutes_with_rows, min(n) AS min_rows, max(n) AS max_rows FROM per_min\nUNION ALL\nSELECT 'dupe_event_ids', count(*), NULL, NULL FROM (\n  SELECT event_id FROM raw.scan_events GROUP BY 1 HAVING count(*) > 1)\nUNION ALL\nSELECT 'events_by_event_ts_hour_03', count(*), NULL, NULL FROM raw.scan_events\n  WHERE event_ts >= TIMESTAMP '2026-12-15 03:00:00' AND event_ts < TIMESTAMP '2026-12-15 04:00:00'\nUNION ALL\nSELECT 'events_by_event_ts_hour_02', count(*), NULL, NULL FROM raw.scan_events\n  WHERE event_ts >= TIMESTAMP '2026-12-15 02:00:00' AND event_ts < TIMESTAMP '2026-12-15 03:00:00'\nUNION ALL\nSELECT 'max_ingest_ts', NULL, NULL, NULL;"})
  > dupe_event_ids | 0 | None | None
- **E14** (query_warehouse {'sql': "WITH h AS (\n  SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n\n  FROM raw.scan_events\n  WHERE ingest_ts >= TIMESTAMP '2026-12-14 04:00:00'\n  GROUP BY 1\n), b AS (\n  SELECT date_trunc('minute', ingest_ts) - INTERVAL (EXTRACT(minute FROM ingest_ts)::INT % 5) MINUTE AS b5, count(*) AS n\n  FROM raw.scan_events\n  WHERE ingest_ts >= TIMESTAMP '2026-12-15 02:45:00' AND ingest_ts < TIMESTAMP '2026-12-15 04:05:00'\n  GROUP BY 1\n)\nSELECT 'hourly' AS kind, strftime(hr, '%m-%d %H') AS bucket, n FROM h\nUNION ALL\nSELECT '5min', strftime(b5, '%H:%M'), n FROM b\nORDER BY kind, bucket;"})
  > 5min | 03:35 | 60
- **E15** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 15;'})
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 04:28:28 | row_count_fct | mart.fct_shipments | PASS | 3395.0 | 3445.0
- **E16** (query_warehouse {'sql': "SELECT strftime(date_trunc('minute', event_ts) - INTERVAL (EXTRACT(minute FROM event_ts)::INT % 5) MINUTE, '%H:%M') AS b5,\n       count(*) AS n, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest\nFROM raw.scan_events\nWHERE event_ts >= TIMESTAMP '2026-12-15 02:45:00' AND event_ts < TIMESTAMP '2026-12-15 04:00:00'\nGROUP BY 1 ORDER BY 1;"})
  > 02:55 | 7 | 2026-12-15 03:35:23 | 2026-12-15 03:39:37
  > 03:30 | 13 | 2026-12-15 03:38:54 | 2026-12-15 03:44:33
- **E17** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T03:30:00Z', 'end': '2026-12-15T04:35:00Z', 'limit': 15, 'order': 'oldest'})
  > Poll complete: fetched=13 published=13 cursor_lag_s=0

## Usage
LLM calls: 8, input tokens: 118065, output tokens: 8932, tool calls: 17 (triage 8), wall time: 33.9s.
