# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-061 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub Events API is re-delivering a subset of scan events with the same event_id during its internal reprocessing, so raw.scan_events receives exact duplicate rows and the unique_event_id DQ gate on raw.scan_events fails. Our ingestion path is not at fault: no repo commits, no dedup logic to regress, and scan-stream shows only autoscaling. [E6] [E6] [E16]

**Trigger:** TrackHub Events API vendor incident: event re-delivery during internal reprocessing, announced 2026-12-13T09:35:00Z and still ongoing

## Detection
The DQ gate unique_event_id is failing on raw.scan_events and the failure is ongoing (observed duplicates rising 34 -> 115 across consecutive runs). The cause is an ongoing vendor incident (TrackHub Events API re-delivery during internal reprocessing, announced 09:35Z and still open), so the system will not self-recover until the vendor stops re-delivering; raw data is polluted and the gate stays red. [E3] [E6] [E1]

## Impact
raw.scan_events contains 115 duplicated event ids (each exactly 2 copies, identical payloads, re-delivered within 259s) ingested between 09:40:20Z and 11:19:29Z; the unique_event_id DQ gate fails on every shipment_marts run (34 then 115 duplicate rows). No downstream impact observed: mart.fct_shipments has 0 duplicate tracking_ids and is fresh (latest_update 11:25:31Z). If unaddressed, any consumer that does not deduplicate on event_id (or a future mart build that aggregates raw scans) would double-count scan events while TrackHub continues re-delivery.

Affected components: `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 raw table raw.scan_events is polluted with duplicate event ids and the DQ gate is red, but the gate is advisory (WARNING logs, zero failed task instances) and the downstream mart is clean: mart.fct_shipments has 3401 rows with 0 duplicate tracking_ids and was refreshed at 11:25:31Z. Impact is a contained data-quality issue in the raw layer with no downstream corruption or staleness, so SEV3 rather than SEV2.

## Causal chain
1. TrackHub Events API begins internal reprocessing and re-delivers a subset of events with the same event id (vendor notice 09:35:00Z, still ongoing). (2026-12-13T09:35:00Z) [E6] [E6]
2. The scan-stream Dataflow job ingests the re-delivered events into raw.scan_events without deduplication, producing exact duplicate rows (115 event ids, 2 copies each, identical payloads, max gap 259s). (2026-12-13T09:40:20Z) [E10] [E16]
3. Duplicate event ids in the last 24h trip the unique_event_id DQ gate in shipment_marts, which logs FAILED with observed=34 then 115 against threshold 0. (2026-12-13T10:30:23Z) [E3] [E3]
4. The DQ framework records status FAIL in ops.dq_results and alert ALR-12131031-061 fires. (2026-12-13T10:31:23Z) [E1] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing; consumers told to deduplicate on event id. | E6 |
| 2026-12-13T09:40:20Z | First duplicate event_id ingested into raw.scan_events (duplicates appear in the 09:00Z hour: 24 dup rows; all prior hours since 2026-12-12 12:00Z had 0). | E10 |
| 2026-12-13T10:00:00Z | Duplicate rows rise to 61 in the 10:00Z hour. | E8 |
| 2026-12-13T10:30:23Z | shipment_marts dq_checks logs unique_event_id FAILED observed=34.0 threshold=0.0. | E3 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-061 fires for DQ gate failure unique_event_id. | E1 |
| 2026-12-13T11:19:29Z | Latest duplicate re-delivery ingested; 115 duplicated event ids total, all with identical payloads. | E10 |
| 2026-12-13T11:25:31Z | mart.fct_shipments refreshed with 3401 rows and 0 duplicate tracking_ids (no downstream corruption). | E18 |
| 2026-12-13T11:29:01Z | Next shipment_marts run logs unique_event_id FAILED observed=115.0 threshold=0.0. | E3 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API re-delivery during internal reprocessing produced duplicate event ids in raw.scan_events, tripping the unique_event_id DQ gate.. Vendor notice at 09:35Z explicitly warns of duplicate events with the same id; duplicates start 09:40:20Z, are exact payload matches re-delivered within 259s, and no duplicates existed in any prior hour. [E6] [E16] [E8]
- **REFUTED**: Our own ingestion/streaming code or a recent deploy (scan-stream Dataflow job, composer DAG, dq_checks.sql) introduced duplicate writes or a broken dedup/check.. No repo commits since 2026-12-11T23:00Z, no dedup/MERGE/QUALIFY logic exists in the repo to have regressed, scan-stream logs show only autoscaling with no retries or errors, and the only recent deploy (eta-api) is unrelated. [E9] [E15] [E11]
- **REFUTED**: Warehouse-side issue (BigQuery load/merge job re-run or reservation contention) duplicated rows in raw.scan_events.. Zero failed pipeline task instances, and the duplicates are exact re-deliveries arriving minutes apart in the stream rather than a bulk load duplication. [E4] [E10]
- **REFUTED**: Downstream marts are corrupted by the duplicate raw rows (blast radius beyond the DQ gate).. mart.fct_shipments has 3401 rows with 0 duplicate tracking_ids and was refreshed at 11:25:31Z, so impact is contained to the raw layer and the advisory DQ gate. [E18]

## Confidence and gaps
Vendor status page explicitly describes duplicate event re-delivery with the same id, the duplicate onset (09:40:20Z) follows the notice by ~5 minutes, duplicates are byte-identical payloads re-delivered within 259s, and all our-side causes (commits, code, Dataflow retries, warehouse jobs) are ruled out by direct evidence. Residual uncertainty is only the vendor's end time, since the incident is still ongoing.

Missing evidence:
- Vendor confirmation of when TrackHub's reprocessing/re-delivery ends (status page incident is still ONGOING), which would pin the recovery time and confirm no further duplicates arrive after 11:19:29Z.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "policy": "DQ gate failed: unique_event_id"
  > "fired_at": "2026-12-13T10:31:23Z"
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E4** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E6** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -> ongoing: Event re-delivery during internal reprocessing
  > Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > 2026-12-13T09:35:00Z -> ongoing: Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id.
- **E8** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, count(*) - count(DISTINCT event_id) AS dup_rows FROM raw.scan_events WHERE ingest_ts >= '2026-12-12T12:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 09:00:00 | 135 | 24
- **E9** (repo_log {'since': '2026-12-11T23:00:00Z', 'limit': 20})
  > (no commits match)
- **E10** (query_warehouse {'sql': "SELECT count(*) AS dup_event_ids, min(c) AS min_copies, max(c) AS max_copies, min(first_ingest) AS earliest_ingest, max(last_ingest) AS latest_ingest FROM (SELECT event_id, count(*) c, min(ingest_ts) first_ingest, max(ingest_ts) last_ingest FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T08:00:00Z' GROUP BY event_id HAVING count(*) > 1)"})
  > 115 | 2 | 2 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29
- **E11** (search_logs {'start': '2026-12-13T08:00:00Z', 'end': '2026-12-13T11:30:00Z', 'contains': 'scan-stream|dataflow|retry|replay|duplicate|TrackHub', 'limit': 25})
  > dataflow/scan-stream INFO: Autoscaling: raised the number of workers to 4
- **E15** (repo_grep {'pattern': 'unique_event_id|dedup|QUALIFY|MERGE'})
  > (no matches)
- **E16** (query_warehouse {'sql': "WITH d AS (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T09:00:00Z' GROUP BY event_id HAVING count(*)>1) SELECT count(*) AS dup_ids, sum(CASE WHEN n_payload=1 THEN 1 ELSE 0 END) AS identical_payload, sum(CASE WHEN gap_sec <= 3600 THEN 1 ELSE 0 END) AS gap_le_1h, max(gap_sec) AS max_gap_sec FROM (SELECT s.event_id, count(DISTINCT (s.event_type||'|'||CAST(s.event_ts AS VARCHAR)||'|'||COALESCE(s.facility,'')||'|'||COALESCE(s.tracking_id,''))) AS n_payload, date_diff('second', min(s.ingest_ts), max(s.ingest_ts)) AS gap_sec FROM raw.scan_events s JOIN d USING (event_id) GROUP BY s.event_id)"})
  > dup_ids | identical_payload | gap_le_1h | max_gap_sec
  > 115 | 115 | 115 | 259
- **E18** (query_warehouse {'sql': 'SELECT count(*) AS rows_total, count(*) - count(DISTINCT tracking_id) AS dup_tracking_ids, max(updated_at) AS latest_update FROM mart.fct_shipments'})
  > 3401 | 0 | 2026-12-13 11:25:31

## Usage
LLM calls: 11, input tokens: 112036, output tokens: 6981, tool calls: 18 (triage 6), wall time: 35.6s.
