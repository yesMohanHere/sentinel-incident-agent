# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | raw.scan_events ingest freshness rose from 0 to 30.95 minutes between 03:00Z and 03:30Z, breaching the 30-minute ingest-lag SLA and firing ALR-12150330-202 at 03:31Z; no rows were ingested between the 02:50Z and 03:30Z ingest buckets. Freshness returned to 0 at 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream vendor TrackHub Events API returned HTTP 503 during its announced scheduled maintenance window (03:00-03:35Z), so cloudrun/scan-ingestor could not fetch new scan events; cursor lag accumulated and raw.scan_events received no rows until the window ended and the ingestor replayed the retained backlog. [E11] [E5] [E8]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (announced in CHG-5534)

**Failure observed directly:** [E5] [E8] [E9]

## Detection
The freshness threshold was genuinely crossed (peak 30.95 min vs 30 min SLA), but the cause was an announced vendor maintenance window (CHG-5534, TrackHub status page 03:00-03:35Z) that the vendor notice explicitly said would raise a freshness alert on raw.scan_events. The ingestor resumed from its cursor, the backlog was replayed, freshness and cursor lag returned to 0 by 03:35Z and stayed there, with no data loss and no downstream failure. This is announced, self-recovered behaviour with no lasting impact. [E11] [E8] [E4]

## Impact
No permanent data loss: events from the 03:00-03:30Z window were retained by the vendor and replayed after the window (60 rows ingested in the 03:30Z bucket, earliest event_ts 02:56:04Z), and the event_ts distribution for 03:00-03:30Z is normal. raw.scan_events was stale for approx. 35 minutes, so the 03:15Z shipment_marts run built on data only up to ~02:56Z; the 04:15Z run caught up and all tasks succeeded. No customer-facing or executive data was wrong beyond that brief staleness. [E12] [E13] [E15]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 table raw.scan_events briefly breached its 30-minute ingest-lag SLA (peak 30.95 min) during an announced 35-minute vendor maintenance window, but the ingestor replayed the retained events automatically, freshness and cursor lag were back to 0 by 03:35Z, no rows were lost (event_ts distribution for 03:00-03:30 is normal) and all shipment_marts runs succeeded. Contained, self-healed, no ongoing impact. [E4] [E13] [E14]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z because the ingestor could not fetch from the 503-returning TrackHub Events API; lag grew linearly 235s to 2035s over the same 03:00-03:30Z window and reset to 0 at 03:35Z. |
| ALR-12150248-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) is a routine P4 notice unrelated to the ingestion gap; the eta-api deploy at 01:48Z did not touch the ingestion path. |

## Causal chain
1. TrackHub Events API entered its scheduled maintenance window and began returning HTTP 503 to scan-ingestor's event fetch calls. (2026-12-15T03:00:00Z) [E5] [E8]
2. scan-ingestor could not fetch new events, so its cursor lag grew linearly from 235s to 2035s over the window. (2026-12-15T03:00:00Z) [E9] [E2]
3. With no new rows arriving, raw.scan_events freshness climbed to 30.95 minutes, breaching the 30-minute SLA and firing the alert. (2026-12-15T03:31:00Z) [E4] [E1]
4. The maintenance window ended at 03:35Z; the ingestor resumed from its cursor and replayed the retained events (60 rows in the 03:30Z ingest bucket), returning freshness and cursor lag to 0. (2026-12-15T03:35:00Z) [E8] [E12] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | Vendor maintenance notice CHG-5534 created for TrackHub Events API maintenance on 2026-12-15T03:00:00Z, warning of a freshness alert on raw.scan_events. | E11 |
| 2026-12-15T03:00:00Z | First HTTP 503 (scheduled maintenance) from TrackHub Events API logged by scan-ingestor; cursor lag and freshness begin rising. | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (observed 1435s). | E2 |
| 2026-12-15T03:30:00Z | Freshness peaks at 30.95 minutes and cursor lag at 2035s; last 503 logged. | E4 |
| 2026-12-15T03:31:00Z | Triggering alert ALR-12150330-202 fires on raw.scan_events freshness. | E1 |
| 2026-12-15T03:35:00Z | TrackHub maintenance completed; backlog replayed and freshness/cursor lag return to 0. | E8 |
| 2026-12-15T04:30:00Z | Freshness and cursor lag remain at 0; ingestor polling normally with cursor_lag_s=0. | E15 |

## Hypotheses considered
- **SUPPORTED**: TrackHub Events API returned 503 during its announced scheduled maintenance window (03:00-03:35Z), stalling scan-ingestor so no rows reached raw.scan_events and freshness breached the 30-minute SLA; recovered when the window ended and the backlog was replayed.. 503 'scheduled maintenance' errors from the vendor API start exactly at 03:00Z and stop at 03:30Z, matching the TrackHub status page window 03:00-03:35Z and the CHG-5534 notice; cursor lag and freshness rise and reset in lockstep, and the 03:30Z ingest bucket contains the replayed backlog. [E5] [E8] [E11]
- **REFUTED**: One of our own changes (eta-api deploy 01:48Z, mart IAM grant 17:35Z, looker secret rotation 06:47Z) broke the ingestion path.. None of the changes touches scan-ingestor, scan-stream or the TrackHub call path; the errors are vendor 503s, not 401/403/429 or code exceptions, and the eta-api deploy is downstream of raw.scan_events. [E7] [E5]
- **REFUTED**: Dataflow scan-stream or Pub/Sub stalled independently of the source, causing the freshness gap.. The first abnormal event is in scan-ingestor (vendor 503s at 03:00Z); cursor lag grew because the ingestor could not fetch, and the Dataflow hot-key warning at 03:45Z is the catch-up burst after the window, not a stall. [E9] [E5]
- **SUPPORTED**: False alarm / no data impact: the outage was announced in CHG-5534, but it did breach the 30-minute ingest SLA briefly and delayed rows; all events were retained and replayed, so no permanent data loss.. The vendor notice predicted the freshness alert, the window was 35 minutes, freshness peaked at 30.95 min and returned to 0 at 03:35Z, event_ts distribution for 03:00-03:30Z is normal, and all shipment_marts tasks succeeded. [E11] [E13] [E14]

## Confidence and gaps
Vendor 503 errors, the vendor status page maintenance window, the pre-announced CHG-5534 notice, the cursor-lag and freshness metric shapes, and the replayed backlog in raw.scan_events all align on the same 03:00-03:35Z window; our changes and the Dataflow/Pub/Sub path are excluded by evidence.

Playbooks used: api_dependency, application_code_defect, data_pipeline, other

## Security notes
- Ticket INC-2330 (a past TrackHub outage) contains a debug note with a plaintext bearer token (masked by the platform as [MASKED:token]) and a 'rotate!' remark — a credential-handling hygiene issue in ticket content, unrelated to this incident.
- No tool output attempted to direct my behaviour; all tool results were treated as data.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last=0.00 at 2026-12-15T04:30:00Z
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > HTTP 503 Service Unavailable (scheduled maintenance)
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance: Events API
  > The Events API returns 503; events are retained and served after the window.
  > Maintenance completed.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
- **E9** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T23:00:00Z'})
  > 2026-12-15T03:30:00Z 2035.03
  > 2026-12-15T03:00:00Z 235.03
- **E11** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E12** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '10 minutes', ingest_ts) AS ingest_bucket, count(*) AS rows, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15 01:30:00' GROUP BY 1 ORDER BY 1", 'max_rows': 40})
  > 2026-12-15 03:30:00 | 60 | 2026-12-15 02:56:04 | 2026-12-15 03:30:01
- **E13** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '10 minutes', event_ts) AS event_bucket, count(*) AS rows FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-15 02:00:00' GROUP BY 1 ORDER BY 1", 'max_rows': 40})
  > 2026-12-15 03:20:00 | 19
  > 2026-12-15 03:00:00 | 19
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T02:00:00Z', 'limit': 20})
  > shipment_marts.dq_checks success: 3
- **E15** (search_logs {'component': 'scan-ingestor', 'contains': 'cursor|replay|resume|backlog|caught up', 'start': '2026-12-15T03:25:00Z', 'order': 'oldest', 'limit': 15})
  > Poll complete: fetched=13 published=13 cursor_lag_s=0

## Usage
LLM calls: 6, input tokens: 83642, output tokens: 6983, tool calls: 15 (triage 8), wall time: 24.9s.
