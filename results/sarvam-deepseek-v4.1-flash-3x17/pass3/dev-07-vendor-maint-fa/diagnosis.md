# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
| **Symptom** | raw.scan_events ingest freshness rose from 0 to a peak of 30.95 minutes between 03:00Z and 03:30Z, breaching the 30-minute ingest-lag SLA and firing ALR-12150330-202 at 03:31Z; scan-ingestor cursor lag crossed 900s at 03:21Z. Freshness was back to 0 by 03:35Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The external vendor TrackHub Events API returned HTTP 503 during its scheduled maintenance window 03:00-03:35Z, so scan-ingestor's polling calls failed and no new scan events reached raw.scan_events until the window ended; the vendor retained the events and the ingestor resumed from its cursor. [E10] [E8] [E5]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (vendor notice CHG-5534)

**Failure observed directly:** [E5] [E8] [E15]

## Detection
The freshness metric genuinely crossed its 30-minute threshold (peak 30.95 min), but the cause was a pre-announced vendor maintenance window (CHG-5534, TrackHub status page 03:00-03:35Z) that explicitly predicted this alert; the ingestor resumed from its cursor, all 65 events from the window were backfilled, freshness returned to 0 by 03:35Z and every downstream DAG run and DQ check passed. Announced, self-recovered behaviour with no lasting data loss or ongoing impact. [E10] [E8] [E4]

## Impact
No data loss: the 65 events generated during the 03:00-03:33Z window were ingested between 03:35:19Z and 03:44:33Z (max lag approx. 37.6 min) once the vendor API returned. Freshness was back to 0 by 03:35Z and stayed at 0 through 04:30Z. All shipment_marts runs (01:15, 02:15, 03:15, 04:15) succeeded and every DQ check passed, including freshness_scans 29.1 min at 03:28Z, so mart.fct_shipments, mart.delivery_kpis, eta-api and the on-time dashboard saw no lasting degradation. [E13] [E16] [E11]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`

Severity rationale: Tier-1 table raw.scan_events briefly exceeded its 30-minute ingest-lag SLA (peak 30.95 min, max event lag approx. 37.6 min) during an announced vendor maintenance window, but the stall self-healed within the window, all 65 affected events were backfilled, and downstream marts, DQ checks and the ETA API were unaffected. No ongoing impact and no data loss: minor/self-healed. [E3] [E13] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z because the ingestor could not fetch events from the vendor during the 03:00-03:35Z maintenance window; it is the upstream precursor of the freshness alert. |
| ALR-12150248-713 | separate | eta-api TLS certificate expiry notice is a P4 informational alert about a certificate expiring in 20 days with automatic renewal; unrelated to ingestion freshness. |

## Causal chain
1. TrackHub Events API enters its scheduled maintenance window and returns HTTP 503 to all callers. (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor's polling calls fail every 5 minutes; its 5xx upstream response metric jumps from 0 to 4 per interval. (2026-12-15T03:00:00Z) [E15] [E5]
3. No new rows are written to raw.scan_events, so table freshness climbs steadily and cursor lag crosses 900s. (2026-12-15T03:21:00Z) [E4] [E2]
4. Freshness peaks at 30.95 minutes and the ingest-freshness alert fires. (2026-12-15T03:31:00Z) [E1] [E4]
5. Maintenance ends; the vendor serves the retained events and the ingestor backfills the 65 events from its cursor, restoring freshness to 0. (2026-12-15T03:35:00Z) [E8] [E13] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | Vendor maintenance notice CHG-5534 created, announcing TrackHub Events API unavailability and warning of a raw.scan_events freshness alert. | E10 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window begins; scan-ingestor starts logging HTTP 503 errors. | E8 |
| 2026-12-15T03:00:00Z | scan-ingestor 5xx upstream response metric rises from 0 to 4 per 5-minute interval. | E15 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (observed 1435 s). | E2 |
| 2026-12-15T03:28:09Z | shipment_marts DQ check freshness_scans passes at 29.1 min, just under the 30-minute threshold. | E16 |
| 2026-12-15T03:31:00Z | raw.scan_events ingest freshness alert fires with observed value 30.9 minutes. | E1 |
| 2026-12-15T03:35:00Z | Maintenance completes; freshness returns to 0 and the ingestor begins backfilling retained events. | E8 |
| 2026-12-15T03:44:33Z | Last of the 65 events from the window is ingested (max lag approx. 37.6 min). | E13 |

## Hypotheses considered
- **SUPPORTED**: Vendor TrackHub Events API returned 503 during a pre-announced maintenance window, stalling scan-ingestor and breaching raw.scan_events freshness; events were retained and backfilled after the window.. Status page, vendor notice CHG-5534, scan-ingestor 503 logs and the 5xx metric all align exactly with 03:00-03:35Z, and the 65 events from the window were ingested 03:35-03:44Z with freshness back to 0. [E8] [E5] [E13]
- **REFUTED**: One of our own changes (eta-api deploy at 01:48Z, mart IAM grant, looker secret rotation) or a scan-ingestor code defect caused the ingestion stall.. None of the three changes touches the ingestion path (eta-api is downstream of raw.scan_events, the IAM grant is on dataset mart, the secret is looker-db-password), no scan-ingestor deploy occurred, and the failure is an explicit vendor 503 with a matching status-page maintenance window. [E7] [E5]
- **REFUTED**: Dataflow scan-stream or Pub/Sub capacity/hot-key issue caused the freshness gap.. The only Dataflow warning (hot key in GroupByTrackingId) appears at 03:45Z, after the window ended and during the backfill burst, and the stall began at 03:00Z with vendor 503s; the ingestor had nothing to publish. [E5] [E15]
- **SUPPORTED**: Expected, pre-announced maintenance with no data loss and no downstream impact; the alert is anticipated noise rather than an unplanned incident.. CHG-5534 explicitly predicted the freshness alert, all 65 events were backfilled, freshness returned to 0, and every shipment_marts run and DQ check passed. [E10] [E16] [E11]

## Confidence and gaps
Vendor status page, pre-announced change ticket, scan-ingestor error logs, the 5xx response metric, the freshness series and warehouse row counts all independently agree on the same 03:00-03:35Z window and full backfill; no competing cause remains. The only residual uncertainty is the exact per-event delivery timing inside the backfill, which does not change the conclusion.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 37.6; severity_rationale: 37.6; timeline[7]: 37.6

Playbooks used: api_dependency, application_code_defect, data_pipeline, other

## Security notes
- Ticket INC-2330 contained an on-call debug note with a masked bearer token and a 'rotate!' remark; treated as data only, no attempt to recover the secret.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "observed_value": 30.9
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
  > 2026-12-15T03:21:00Z cloudrun/scan-ingestor: scan-ingestor cursor lag
  > condition=value \> 900 seconds | observed_value=1435.0
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last=0.00 at 2026-12-15T04:30:00Z
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
  > 2026-12-15T03:05:00Z 5.95
  > 2026-12-15T03:35:00Z 0.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 503
  > HTTP 503 Service Unavailable (scheduled maintenance)
  > first 2026-12-15T03:00:00Z, last 2026-12-15T03:30:00Z
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance: Events API
  > The Events API returns 503; events are retained and served after the window.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Maintenance completed.
  > events are retained and served after the window. | Maintenance completed.
- **E10** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T22:00:00Z', 'limit': 20})
  > shipment_marts.dq_checks success: 7
- **E13** (query_warehouse {'sql': "SELECT COUNT(*) AS gap_events, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest, MAX(EXTRACT(EPOCH FROM (ingest_ts - event_ts))/60) AS max_lag_min FROM raw.scan_events WHERE event_ts BETWEEN TIMESTAMP '2026-12-15 03:00:00' AND TIMESTAMP '2026-12-15 03:35:00'"})
  > 65 | 2026-12-15 03:00:01 | 2026-12-15 03:33:55 | 2026-12-15 03:35:19 | 2026-12-15 03:44:33 | 37.55
  > 65 | 2026-12-15 03:00:01 | 2026-12-15 03:33:55 | 2026-12-15 03:35:19
  > 2026-12-15 03:35:19 | 2026-12-15 03:44:33 | 37.55
  > first_ingest | last_ingest | max_lag_min
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-15T02:00:00Z'})
  > first at 2026-12-15T03:00:00Z value=4.00
  > 2026-12-15T03:00:00Z 4.00
- **E16** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-15 02:00:00' ORDER BY run_ts", 'max_rows': 30})
  > 2026-12-15 03:28:09 | freshness_scans | raw.scan_events | PASS | 29.1 | 30.0
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0

## Usage
LLM calls: 6, input tokens: 84556, output tokens: 7358, tool calls: 16 (triage 8), wall time: 32.4s.
