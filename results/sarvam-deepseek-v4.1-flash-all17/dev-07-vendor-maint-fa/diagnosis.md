# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-536 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub's Events API was unavailable during a scheduled maintenance window (03:00-03:35Z), returning HTTP 503 to cloudrun/scan-ingestor. The ingestor published nothing for ~30 minutes, so raw.scan_events freshness crossed the 30-minute SLA and fired the alert; it resumed from its cursor and backfilled once maintenance ended. [E7] [E4] [E8]

**Trigger:** TrackHub scheduled maintenance window 2026-12-15T03:00:00Z-03:35:00Z (CHG-5534)

## Detection
The freshness spike was caused by an announced, scheduled TrackHub Events API maintenance window (03:00-03:35Z, ticket CHG-5534 created 2026-12-12) that returned HTTP 503. Ingestion resumed from cursor at 03:35, all events from the window were backfilled (no gap in per-10-min event volumes), the freshness metric returned to 0.00, and all downstream DAG runs and DQ checks passed. No ongoing impact or data loss. [E7] [E8] [E11]

## Impact
No lasting impact. raw.scan_events ingest lag peaked at 30.95 minutes during the 03:00-03:35Z vendor maintenance window; ~30 minutes of scan events were delayed but fully backfilled by 03:39Z. shipment_marts runs at 03:15 and 04:15 succeeded and all ops.dq_results checks passed (freshness_scans 29.1 at 03:28, 9.6 at 04:28).

Affected components: `bq/raw.scan_events`, `cloudrun/scan-ingestor`, `dataflow/scan-stream`, `pubsub/scan-events`

Severity rationale: Announced vendor maintenance window; the alert was explicitly predicted in CHG-5534, the pipeline self-recovered within minutes of the window closing, no rows were lost, and downstream marts/DQ checks all passed. No customer-facing or ongoing impact.

## Causal chain
1. TrackHub Events API enters scheduled maintenance and returns HTTP 503 to scan-ingestor (2026-12-15T03:00:00Z) [E7] [E4]
2. scan-ingestor publishes no new scan events for ~30 minutes (2026-12-15T03:00:00Z) [E4]
3. raw.scan_events freshness climbs from 0 to 30.95 minutes and the alert fires (2026-12-15T03:31:00Z) [E3] [E1]
4. Maintenance ends; ingestor resumes from cursor and backfills the delayed events (2026-12-15T03:35:00Z) [E14] [E11]
5. Freshness returns to 0 and downstream DAG runs and DQ checks pass (2026-12-15T03:35:00Z) [E3] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | CHG-5534 filed announcing TrackHub Events API maintenance for 2026-12-15T03:00Z and predicting a raw.scan_events freshness alert | E8 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance begins; scan-ingestor starts receiving HTTP 503 | E4 |
| 2026-12-15T03:00:00Z | raw.scan_events freshness begins climbing (0.95 min at 03:00) | E3 |
| 2026-12-15T03:31:00Z | Alert ALR-12150330-536 fires: freshness 30.9 min > 30 min for 5 minutes | E1 |
| 2026-12-15T03:35:00Z | Maintenance completes; scan-stream scales to 10 workers and ingestor backfills events from 03:00-03:30 | E16 |
| 2026-12-15T03:35:00Z | Freshness metric returns to 0.00 | E3 |
| 2026-12-15T04:28:28Z | shipment_marts DQ checks all PASS (freshness_scans 9.6) | E17 |
| 2026-12-15T04:30:00Z | scan-ingestor poll complete with cursor_lag_s=0 | E11 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API scheduled maintenance (03:00-03:35Z) returned 503s, stalling scan-ingestor and tripping the freshness SLA; self-recovered with full backfill.. Vendor status page confirms the maintenance window, ingestor logs show 503s only during 03:00-03:30, CHG-5534 predicted the alert, and per-10-min event volumes show no gap with backfill at 03:35-03:39. [E7] [E8] [E14]
- **REFUTED**: Our own changes (eta-api deploy 01:48Z, mart IAM grant, looker-db-password rotation) or a code defect in scan-ingestor caused the ingestion gap.. None of the three changes touched scan-ingestor, scan-stream or the ingestion path; the only errors are vendor HTTP 503s, and the ingestor revision was unchanged. [E6] [E4]
- **REFUTED**: GCP-side degradation or capacity/quota limits in Pub/Sub, Dataflow or Cloud Run stalled the stream.. No GCP service incident was reported; Dataflow autoscaling behaved normally and only scaled up after the vendor window closed to drain the backlog; the hot-key warning at 03:45 is post-recovery and benign. [E16] [E7]

## Confidence and gaps
Vendor status page, pre-filed change ticket, ingestor error logs, freshness metric, and warehouse backfill queries all independently corroborate the same maintenance-window cause and full recovery with no data loss.

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and the note 'rotate!' — credential material in ticket text; recommend confirming that token was rotated.
- No prompt-injection attempts were found in retrieved tool output.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95
  > 2026-12-15T03:35:00Z 0.00
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > HTTP 503 Service Unavailable (scheduled maintenance)
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > x7    cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed
- **E6** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E7** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance: Events API
  > The Events API returns 503; events are retained and served after the window.
  > [COMPLETED] TrackHub status page / TrackHub Events API (global)
- **E8** (search_tickets {'query': 'TrackHub maintenance Events API 503', 'limit': 10})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Expect a freshness alert on raw.scan_events during the window.
- **E11** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T03:30:00Z', 'order': 'oldest', 'limit': 15})
  > Poll complete: fetched=13 published=13 cursor_lag_s=0
  > Poll complete: fetched=3 published=3 cursor_lag_s=0
- **E14** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '10 minutes', event_ts) AS bucket, count(*) AS rows, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:30:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 03:00:00 | 19 | 2026-12-15 03:35:25 | 2026-12-15 03:39:33
  > 2026-12-15 03:20:00 | 19 | 2026-12-15 03:35:34 | 2026-12-15 03:39:28
- **E16** (search_logs {'component': 'scan-stream', 'start': '2026-12-15T02:30:00Z', 'limit': 10})
  > Autoscaling: raised the number of workers to 10 (capped by max_num_workers=10)
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 15'})
  > freshness_scans | raw.scan_events | PASS | 9.6 | 30.0

## Usage
LLM calls: 8, input tokens: 104041, output tokens: 6394, tool calls: 17 (triage 7), wall time: 35.7s.
