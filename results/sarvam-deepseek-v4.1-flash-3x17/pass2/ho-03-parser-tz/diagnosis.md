# Incident diagnosis: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Data-quality check no_future_event_ts on raw.scan_events failed (42 rows with event_ts in the future) in the 12:15Z shipment_marts DAG run; all pipeline tasks succeeded, so only the DQ gate surfaced it. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit e12688e changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the ISO-8601 string to 19 chars and stamp it as UTC, discarding the source's UTC offset. TrackHub timestamps with offsets are therefore stored as local wall-clock time labelled UTC, shifting event_ts by the facility offset (future for east-of-UTC, past for west-of-UTC) and tripping the no_future_event_ts DQ gate. [E9] [E6] [E8]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z from commit e12688e3c74effadaf4f1b39c11d7d3f5329a2e8

**Failure observed directly:** [E9] [E15] [E13]

## Detection
The DQ gate no_future_event_ts failed at 12:28:16Z with 42 future-dated scan events, and the underlying defect is still live: the buggy scan-ingestor revision is serving and raw.scan_events keeps receiving offset-shifted timestamps (36 future rows in the 13:00Z ingest hour). Nothing self-recovered and the mart is already corrupted, so this is a real incident. [E4] [E13] [E6]

## Impact
Every scan event ingested since the 11:40Z deploy from a non-UTC facility has a timestamp shifted by that facility's UTC offset (east-of-UTC facilities future-dated, US facilities back-dated by 3.5-6h). This has propagated into tier-1 mart.fct_shipments: 100 shipments with future last_scan_ts, 26 with future delivered_ts, and 1376 rows marked on_time=false since the deploy. Delivery KPIs (on_time_rate, avg_transit_hours) are wrong for a large share of shipments and will keep degrading until the revision is rolled back and the affected rows are backfilled and the mart rebuilt. [E19] [E15] [E15]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 mart.fct_shipments is already wrong: 100 shipments carry future last_scan_ts (max 21:13Z) and 26 future delivered_ts, and roughly half of all scan events since 11:40Z are offset-shifted, so on_time, avg_transit_hours and delivery_kpis.on_time_rate are wrong for a large share of shipments. The defect is still active (buggy revision serving, new bad rows every hour), so customer-facing delivery KPIs are wrong and worsening. [E19] [E15] [E13]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewing, P4) is unrelated to timestamp parsing; no causal link to the scan-ingestor deploy or the DQ failure. |

## Causal chain
1. Commit e12688e replaces offset-aware UTC conversion with truncation to 19 chars and tzinfo=UTC, so the source UTC offset is dropped. (2026-12-13T08:40:00Z) [E9] [E8]
2. The commit is deployed as scan-ingestor revision scan-ingestor-00042-pex at 11:40Z. (2026-12-13T11:40:00Z) [E6]
3. From the 11:00Z ingest hour onward, events from non-UTC facilities are written with event_ts shifted by the facility offset: east-of-UTC facilities future-dated, US facilities back-dated. (2026-12-13T11:00:00Z) [E13] [E15] [E15]
4. The 12:15Z shipment_marts DAG run's DQ gate no_future_event_ts sees 42 future-dated rows and fails, firing ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E20]
5. The shifted timestamps propagate into tier-1 mart.fct_shipments (100 future last_scan_ts, 26 future delivered_ts), corrupting on_time and transit KPIs. (2026-12-13T12:28:16Z) [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' merged, changing parse_ts to drop the UTC offset. | E8 |
| 2026-12-13T11:28:46Z | Last DQ run before the deploy: no_future_event_ts PASS with observed 0.0. | E20 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed. | E6 |
| 2026-12-13T12:28:16Z | DQ check no_future_event_ts fails with observed=42.0; alert ALR-12131229-370 fires. | E4 |
| 2026-12-13T13:00:00Z | Bad rows still arriving: 36 future-dated rows in the 13:00Z ingest hour, max event_ts 21:23:00. | E13 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor deploy at 11:40Z (commit e12688e) changed timestamp parsing so the source UTC offset is discarded, writing offset-shifted event_ts into raw.scan_events and tripping no_future_event_ts.. The diff truncates the ISO string to 19 chars and stamps UTC; anomalies start in the 11:00Z ingest hour (0 in 09:00/10:00Z), the shift equals each facility's UTC offset (east-of-UTC future, US past), and the DQ check passed until the first run after the deploy. [E9] [E15] [E20]
- **REFUTED**: Upstream source TrackHub sent genuinely bad or out-of-range timestamps in the expected structure.. Future/back-dated rows appear only after the 11:40Z deploy and the shift is exactly the facility UTC offset (east-of-UTC future, west-of-UTC past), which is a parser artefact rather than arbitrary vendor values; no vendor status-page incident. [E13] [E15] [E7]
- **REFUTED**: The DQ check logic or threshold changed and now mis-evaluates, producing a false alarm.. no_future_event_ts passed with observed 0.0 at every run through 11:28:46Z and failed first at 12:28:16Z with observed 42.0; no change to the check appears in the audit trail and the check is not in sql/dq_checks.sql. [E20] [E16]
- **REFUTED**: A Google Cloud or vendor platform incident caused the timestamp anomalies.. No status-page incidents overlap the window, and the anomaly is confined to non-UTC facilities in a pattern matching their offsets, not a regional service failure. [E7]

## Confidence and gaps
The commit diff, deploy time, onset hour, per-facility offset pattern and DQ pass/fail transition all line up; the only gaps are the unmeasured external consumers of the mart and whether the DQ gate was meant to block publication.

Missing evidence:
- Enumeration of downstream consumers of mart.fct_shipments and mart.delivery_kpis (dashboards, ETA API, finance exports) to quantify external blast radius.
- Confirmation of whether the no_future_event_ts DQ gate is supposed to block mart publication (it did not; the DAG ran green).

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 3.5

Playbooks used: application_code_defect, data_quality_source, sql_transformation

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
  > WARNING composer/shipment_marts: DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T00:29:16Z', 'limit': 12})
  > 0 task instances in [2026-12-13T00:29:16Z, 2026-12-13T13:30:00Z]
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E8** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 20})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
- **E9** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
- **E13** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hr, count(*) AS n, min(event_ts) AS min_evt, max(event_ts) AS max_evt, min(epoch(event_ts)-epoch(ingest_ts))/60 AS min_delta_min, max(epoch(event_ts)-epoch(ingest_ts))/60 AS max_delta_min, count(*) FILTER (WHERE event_ts > ingest_ts + INTERVAL 5 MINUTE) AS future_rows FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 09:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 13:00:00 | 66 | 2026-12-13 04:58:26 | 2026-12-13 21:23:00
  > 2026-12-13 12:00:00 | 146 | 2026-12-13 04:01:01 | 2026-12-13 20:46:22
  > 2026-12-13 11:00:00 | 125 | 2026-12-13 03:37:31 | 2026-12-13 19:52:27
  > 2026-12-13 10:00:00 | 117 | 2026-12-13 09:57:49 | 2026-12-13 10:54:43
- **E15** (query_warehouse {'sql': "SELECT facility, count(*) AS n, count(*) FILTER (WHERE epoch(event_ts)-epoch(ingest_ts) > 1800) AS ahead_gt30m, count(*) FILTER (WHERE epoch(event_ts)-epoch(ingest_ts) < -1800) AS behind_gt30m, round(avg(epoch(event_ts)-epoch(ingest_ts))/60,1) AS avg_delta_min FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 11:00:00' GROUP BY 1 ORDER BY 1"})
  > HKG | 28 | 24 | 0 | 406.7
  > LAX | 38 | 0 | 28 | -358.8
  > BOM | 34 | 29 | 0 | 276.8
- **E16** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > -- Data quality gates for the shipment marts. Results land in ops.dq_results.
- **E19** (query_warehouse {'sql': "SELECT count(*) AS total, count(*) FILTER (WHERE updated_at >= TIMESTAMP '2026-12-13 11:40:00') AS updated_since_deploy, count(*) FILTER (WHERE last_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_last_scan, count(*) FILTER (WHERE delivered_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_delivered, count(*) FILTER (WHERE on_time = FALSE AND updated_at >= TIMESTAMP '2026-12-13 11:40:00') AS ontime_false_since_deploy, max(last_scan_ts) AS max_last_scan FROM mart.fct_shipments"})
  > 3383 | 3383 | 100 | 26 | 1376 | 2026-12-13 21:13:07
- **E20** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-13 00:00:00' ORDER BY run_ts DESC, check_name LIMIT 30"})
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0
  > 2026-12-13 12:28:16 | no_future_event_ts | raw.scan_events | FAIL | 42.0 | 0.0

## Usage
LLM calls: 10, input tokens: 120303, output tokens: 9846, tool calls: 20 (triage 7), wall time: 43.1s.
