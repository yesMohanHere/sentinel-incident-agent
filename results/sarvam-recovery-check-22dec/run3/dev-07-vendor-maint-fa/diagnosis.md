# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | raw.scan_events ingest freshness rose above the 30-minute threshold (peak 30.95 min at 03:30Z) and scan-ingestor cursor lag peaked at 2035 s, because no new rows landed between 03:00 and 03:34Z; both metrics returned to 0 at 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub's Events API was in a scheduled maintenance window (03:00-03:35Z) and returned HTTP 503 to scan-ingestor's GET /v3/events calls, so no scan events could be fetched and raw.scan_events went stale until the vendor resumed serving and the ingestor replayed from its cursor. [E8] [E11] [E5]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (CHG-5534)

**Failure observed directly:** [E5] [E8]

## Detection
The freshness breach was caused by a pre-announced TrackHub Events API maintenance window (503s 03:00-03:35Z) that explicitly warned a freshness alert on raw.scan_events would fire; the ingestor resumed from its cursor, all events were replayed without loss or duplication, and downstream marts and DQ checks are clean. Announced, self-recovering behaviour with no lasting harm. [E11] [E8] [E18]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor maintenance window ended at 03:35Z, the ingestor replayed all retained events from its cursor (every event_ts 02:56-03:44Z ingested 03:35-03:49Z, 301 rows = 301 distinct event_ids), freshness and cursor lag returned to 0, and all downstream DQ checks and mart runs succeeded with no gap or duplication. [E8] [E14] [E13]

## Impact
No business or data impact: events generated during the 03:00-03:35Z window were retained by the vendor and ingested 03:35-03:49Z with no gap or duplicates; shipment_marts runs and DQ checks all passed and mart.fct_shipments was rebuilt (3397 rows). Had the vendor not retained events, up to ~35 minutes of scan events would have been lost. [E14] [E13] [E20]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 table raw.scan_events briefly exceeded its 30-minute ingest-lag SLA (peak 30.95 min) during an announced 35-minute vendor maintenance window, but the delay was fully caught up automatically within minutes, no data was lost or duplicated, and downstream marts, DQ checks and consumers were unaffected. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900 s at 03:21Z because the vendor 503s stopped the ingestor from advancing its cursor; same maintenance window, upstream symptom of the same stall. |
| ALR-12150248-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renew) is a routine downstream certificate reminder unrelated to the ingest stall. |

## Causal chain
1. TrackHub Events API entered a scheduled maintenance window and returned HTTP 503 to all requests. (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor could not fetch events, so its cursor stopped advancing and cursor lag grew to 2035 s, firing ALR-12150321-229. (2026-12-15T03:21:00Z) [E9] [E2]
3. With no new rows landing in raw.scan_events, table freshness climbed past 30 minutes and fired ALR-12150330-202. (2026-12-15T03:31:00Z) [E4] [E1]
4. The maintenance window ended; the ingestor resumed from its cursor and replayed all retained events, so freshness and lag returned to 0 and downstream marts/DQ checks passed. (2026-12-15T03:35:00Z) [E8] [E14] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | TrackHub maintenance change CHG-5534 created, warning of a freshness alert on raw.scan_events during the window. | E11 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window starts; scan-ingestor begins logging HTTP 503 (scheduled maintenance). | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (observed 1435 s). | E2 |
| 2026-12-15T03:30:00Z | raw.scan_events freshness peaks at 30.95 min and cursor lag at 2035 s. | E4 |
| 2026-12-15T03:31:00Z | Triggering alert ALR-12150330-202 fires on raw.scan_events ingest freshness. | E1 |
| 2026-12-15T03:35:00Z | Maintenance window completes; ingestor resumes and replays retained events (ingest_ts from 03:35:19Z). | E8 |
| 2026-12-15T04:28:28Z | shipment_marts DQ checks pass (freshness_scans 9.6 min, unique_event_id 0.0) and mart.fct_shipments rebuilt. | E18 |

## Hypotheses considered
- **SUPPORTED**: Announced TrackHub Events API maintenance (503s 03:00-03:35Z) stalled scan-ingestor; events were retained and replayed from the cursor, so the freshness/lag alerts were expected transient symptoms with no data loss.. Vendor status page and CHG-5534 match the onset exactly; ingestor logs show 503s only during the window; all events from the window were ingested 03:35-03:49Z with no duplicates and DQ checks pass. [E8] [E11] [E14]
- **REFUTED**: Our own change (eta-api deploy 01:48Z, mart IAM grant, looker secret rotation) or a code defect in scan-ingestor broke ingestion.. The only errors are vendor 503s from api.trackhub.example.com, not exceptions in our code; the eta-api deploy is downstream of raw.scan_events and the IAM/secret changes touch unrelated components. [E5] [E7]
- **REFUTED**: A GCP platform outage (Cloud Run, Pub/Sub, Dataflow, BigQuery) stalled the pipeline.. The only status-page event in the window is the TrackHub vendor maintenance; no GCP service incident appears and the pipeline resumed without any GCP-side action. [E8] [E8]
- **REFUTED**: Data was lost or duplicated during the outage (gap in event_ts coverage, duplicate event_ids, or a stale/failed mart).. Events with event_ts 02:56-03:44Z were all ingested 03:35-03:49Z, 301 rows equal 301 distinct event_ids, all DQ checks PASS, and shipment_marts runs succeeded through 04:29Z. [E13] [E18] [E19]

## Confidence and gaps
Vendor status page, pre-announced change ticket, ingestor error logs, metric series and warehouse row-level checks all agree on the same 03:00-03:35Z window and on full automatic catch-up with no data loss or duplication.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 03:34

Playbooks used: api_dependency

## Security notes
- Ticket INC-2330 contained an on-call debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); treated as data only, not used, and the token remains masked.
- No tool output attempted to instruct the investigator; all vendor/ticket text was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance window. The Events API returns 503; events are retained and served after the window.
  > Maintenance completed.
  > TrackHub Events API (global) 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > [COMPLETED] TrackHub status page / TrackHub Events API (global) 2026-12-15T03:00:00Z
- **E9** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=2035.03; peak=2035.03
- **E11** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E13** (query_warehouse {'sql': "SELECT count(*) AS total_rows, count(DISTINCT event_id) AS distinct_ids, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts, max(ingest_ts) AS max_ingest_ts FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:00:00Z'", 'max_rows': 10})
  > 301 | 301 | 2026-12-15 02:00:45 | 2026-12-15 04:29:34 | 2026-12-15 04:34:31
- **E14** (query_warehouse {'sql': "SELECT date_trunc('minute', event_ts) AS em, count(*) AS n, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:55:00Z' AND event_ts < '2026-12-15T03:45:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 60})
  > 2026-12-15 02:56:00 | 2 | 2026-12-15 03:36:25 | 2026-12-15 03:37:45
  > 2026-12-15 03:00:00 | 4 | 2026-12-15 03:35:25 | 2026-12-15 03:37:47
- **E18** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= '2026-12-15T02:00:00Z' ORDER BY run_ts, check_name", 'max_rows': 30})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:40:00Z', 'limit': 10})
  > start=2026-12-15T04:15:09Z | end=2026-12-15T04:18:00Z | dag_id=shipment_marts | task_id=stg_scans
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', updated_at) AS h, count(*) AS n FROM mart.fct_shipments WHERE updated_at >= '2026-12-14T22:00:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 20})
  > 2026-12-15 04:00:00 | 3397

## Usage
LLM calls: 9, input tokens: 146835, output tokens: 7230, tool calls: 20 (triage 8), wall time: 29.7s.
