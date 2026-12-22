# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **Symptom** | raw.scan_events ingest freshness rose from 0 to 30.95 minutes between 03:00Z and 03:30Z, crossing the 30-minute threshold and firing ALR-12150330-202 at 03:31Z; the upstream scan-ingestor cursor lag grew to 2035s over the same window. Both returned to 0 by 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub's Events API returned HTTP 503 during its announced scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not poll and raw.scan_events went stale beyond 30 minutes; the vendor retained the events and the ingestor replayed them from its cursor after the window. [E10] [E8] [E18]

**Trigger:** TrackHub scheduled maintenance window 2026-12-15T03:00:00Z (change ticket CHG-5534, created 2026-12-12)

**Failure observed directly:** [E5] [E8] [E18]

## Detection
The freshness threshold was genuinely crossed (peak 30.95 min at 03:30Z), but the cause was an announced, scheduled TrackHub Events API maintenance window (CHG-5534, created 2026-12-12) that explicitly predicted a freshness alert on raw.scan_events. The vendor returned 503 only from 03:00 to 03:30, the ingestor resumed from its cursor, and freshness and cursor lag were back to 0 by 03:35 with no data loss or duplicates. Announced behaviour, self-recovered, no ongoing impact. [E10] [E8] [E4]

## Impact
No lasting business or data impact. Events with event_ts 02:55-03:30Z were ingested late (max per-row ingest lag approx. 2501s, i.e. ~42 min) but all arrived: row counts per 5-minute bucket match the normal rate and rows equal distinct event_id in every bucket, so no gap and no duplicates. Downstream shipment_marts runs all succeeded and every ops.dq_results check passed (unique_event_id 0.0, freshness_scans 9.6 vs threshold 30.0). [E13] [E17] [E14]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`

Severity rationale: False alarm: the cause was announced vendor maintenance, the stall lasted only the 03:00-03:35Z window, the ingestor replayed from its cursor with no gaps or duplicates, all shipment_marts runs and ops.dq_results checks passed, and mart.fct_shipments freshness showed no anomaly. The 30-minute freshness SLA was marginally exceeded (peak 30.95 min) but with no lasting data loss or downstream impact. [E10] [E17] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z (observed 1435s) and grew linearly from 03:00Z to 2035s at 03:30Z, exactly tracking the vendor 503 window that also drove the freshness alert; it is the same event one hop upstream. |
| ALR-12150248-713 | separate | eta-api TLS certificate expiry notice (20 days to expiry, automatic renewal, P4) is unrelated to scan ingestion; the eta-api deploy at 01:48Z does not touch the ingestion path and no eta-api errors appear in the window. |

## Causal chain
1. TrackHub Events API enters its announced scheduled maintenance window and returns HTTP 503 to scan-ingestor polls. (2026-12-15T03:00:00Z) [E8] [E18]
2. scan-ingestor cannot fetch new events, so its cursor lag grows linearly from 235s to 2035s and no new rows reach raw.scan_events. (2026-12-15T03:00:00Z) [E12] [E12]
3. raw.scan_events freshness climbs past 30 minutes, firing the freshness alert and the upstream cursor-lag alert. (2026-12-15T03:31:00Z) [E4] [E2]
4. The maintenance window ends; the ingestor resumes from its cursor and replays the retained events, with ingest_ts 03:38-03:44 for event_ts 02:55-03:30 and no duplicates. (2026-12-15T03:35:00Z) [E8] [E13]
5. Cursor lag and freshness return to 0 and downstream shipment_marts runs and DQ checks pass. (2026-12-15T03:35:00Z) [E12] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | Change ticket CHG-5534 announces TrackHub scheduled maintenance for 2026-12-15T03:00:00Z and predicts a freshness alert on raw.scan_events. | E10 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window starts; scan-ingestor logs HTTP 503 Service Unavailable (scheduled maintenance). | E18 |
| 2026-12-15T03:00:00Z | scan-ingestor cursor lag begins climbing (235.03s) and raw.scan_events freshness begins rising (0.95 min). | E12 |
| 2026-12-15T03:21:00Z | Cursor lag alert ALR-12150321-229 fires (observed 1435.0s > 900s). | E2 |
| 2026-12-15T03:30:00Z | Freshness peaks at 30.95 min and cursor lag at 2035.03s; last 503 logged. | E4 |
| 2026-12-15T03:31:00Z | Freshness alert ALR-12150330-202 fires (observed 30.9 > 30 for 5 minutes). | E1 |
| 2026-12-15T03:35:00Z | Maintenance window completes; cursor lag and freshness return to 0. | E8 |
| 2026-12-15T03:39:33Z | Replayed events from the 03:00 bucket are ingested (max ingest lag 2253s), confirming backfill from cursor. | E13 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API returned 503 during its announced scheduled maintenance window 03:00-03:35Z, stalling scan-ingestor so raw.scan_events went stale beyond its 30-minute SLA; events were retained and replayed after the window.. Vendor status page, change ticket CHG-5534, ingestor 503 logs, cursor-lag and freshness metrics, and warehouse replay all agree on the same 03:00-03:35 window; no gaps or duplicates after replay. [E8] [E10] [E13]
- **REFUTED**: Our own change (eta-api deploy 01:48Z, mart IAM grant 17:35Z, looker secret rotation 06:47Z) broke ingestion or the freshness metric.. None of the three changes touches scan-ingestor, scan-stream, Pub/Sub or raw.scan_events; the only errors in the window are vendor 503s, not code exceptions, and they start at 03:00Z, over an hour after the eta-api deploy. [E7] [E5]
- **REFUTED**: Dataflow scan-stream or Pub/Sub stalled independently (capacity, hot key, backlog) and caused the freshness spike.. The stall starts and ends exactly with the vendor 503 window; cursor lag and freshness return to 0 at 03:35Z, and the 03:45Z hot-key warning is a post-recovery replay burst, not the cause. [E12] [E5]

## Confidence and gaps
Vendor status page, pre-announced change ticket, ingestor error logs, cursor-lag and freshness metrics, and warehouse replay/duplicate checks all independently agree on the same cause and window; downstream DQ checks and mart freshness confirm no lasting impact.

Playbooks used: api_dependency, application_code_defect, data_pipeline

## Security notes
- Closed ticket INC-2330 contains an on-call debug note with a bearer token (masked by the platform) and the remark '(rotate!)' — a credential-hygiene follow-up, not part of this incident.
- No tool output attempted to direct the investigator's behaviour; all retrieved text was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > in window: min=0.00 max=30.95 mean=1.33 last=0.00 at 2026-12-15T04:30:00Z
  > anomalous points (robust z\>5): 7; first at 2026-12-15T03:00:00Z value=0.95; last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance window. The Events API returns 503; events are retained and served after the window.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > events are retained and served after the window. | Maintenance completed.
- **E10** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor. Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T01:30:00Z'})
  > in window: min=0.00 max=2035.03 mean=214.74 last=0.00 at 2026-12-15T04:30:00Z
  > 2026-12-15T03:00:00Z 235.03
  > 2026-12-15T03:30:00Z 2035.03
  > 2026-12-15T03:35:00Z 0.00
- **E13** (query_warehouse {'sql': "WITH w AS (SELECT event_id, event_ts, ingest_ts, date_trunc('minute', event_ts) - INTERVAL (extract(minute from event_ts)::INT % 5) MINUTE AS ev_bucket FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-15T02:50:00Z' AND event_ts < TIMESTAMP '2026-12-15T03:50:00Z') SELECT ev_bucket, count(*) AS rows, count(DISTINCT event_id) AS distinct_ids, round(avg(date_diff('second', event_ts, ingest_ts)),1) AS avg_ingest_lag_s, max(date_diff('second', event_ts, ingest_ts)) AS max_ingest_lag_s, max(ingest_ts) AS last_ingest FROM w GROUP BY 1 ORDER BY 1", 'max_rows': 30})
  > 2026-12-15 03:00:00 | 9 | 9 | 2106.7 | 2253 | 2026-12-15 03:39:33
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T01:00:00Z', 'limit': 20})
  > shipment_marts.dq_checks success: 4
- **E16** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.fct_shipments', 'start': '2026-12-15T01:30:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 20', 'max_rows': 20})
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0 | scheduled__2026-12-15T04:15:00Z
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0 | scheduled__2026-12-15T04:15:00Z
- **E18** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T02:50:00Z', 'order': 'oldest', 'limit': 20})
  > 2026-12-15T04:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=3 published=3 cursor_lag_s=0
  > 2026-12-15T03:00:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)

## Usage
LLM calls: 8, input tokens: 129535, output tokens: 9481, tool calls: 18 (triage 8), wall time: 42.6s.
