# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Symptom** | Data-quality check unique_event_id on raw.scan_events failed in the shipment_marts DQ gate: duplicate event_ids appeared in the raw table (34 at the 10:15Z run, 115 at the 11:15Z run) against a threshold of 0. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
TrackHub Events API is re-delivering previously sent scan events during an internal reprocessing, so raw.scan_events receives the same event_id twice (original payload_version 3.0 plus a 3.0-replay copy with a later ingest_ts), which trips the unique_event_id DQ gate. [E7] [E13] [E11]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E13] [E11] [E7]

## Detection
The DQ gate unique_event_id genuinely failed on raw.scan_events (34 duplicates at 10:30:23Z, 115 at 11:29:01Z) and the vendor's reprocessing that produces the duplicates is still ongoing, so the condition will persist until TrackHub finishes; it is not a self-recovered blip or a monitoring artefact. [E1] [E4] [E7]

## Impact
115 duplicate event_id rows (approx.) landed in raw.scan_events between 09:40Z and 11:19Z, tripping the unique_event_id DQ gate. Downstream is protected: stg_scans keeps one row per event_id (latest ingest_ts), the DQ task still succeeds so publish_kpis ran, and mart.delivery_kpis shows no movement (shipments ~3,390, on_time_rate ~0.90). If unaddressed, the gate keeps failing and duplicate rows keep accumulating in raw until TrackHub's reprocessing ends. [E8] [E19] [E20]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Contained data-quality issue: duplicates exist only in the tier-1 raw table, staging.stg_scans deduplicates on event_id, the dq_checks task still reports success so publish_kpis was not blocked, and mart.delivery_kpis is flat across the affected hours. No SLA breach or downstream spread; the condition persists until the vendor's reprocessing ends. [E19] [E20] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | ETA API managed TLS certificate expiry notice (20 days, auto-renewing) is a routine certificate lifecycle warning with no causal link to duplicate scan events in raw.scan_events. |

## Causal chain
1. TrackHub Events API begins internal reprocessing and re-delivers events with the same id (status page notice, 09:35Z). (2026-12-13T09:35:00Z) [E7] [E7]
2. Replayed events land in raw.scan_events with a later ingest_ts and payload_version 3.0-replay, duplicating existing event_ids; first duplicates ingested 09:40:20Z. (2026-12-13T09:40:20Z) [E11] [E13]
3. The shipment_marts dq_checks task evaluates unique_event_id on raw.scan_events and records FAIL (34 duplicates at 10:30:23Z, 115 at 11:29:01Z). (2026-12-13T10:30:23Z) [E4] [E17]
4. The DQ gate alert ALR-12131031-860 fires on ops.dq_results; downstream staging deduplicates so mart KPIs are unaffected. (2026-12-13T10:31:23Z) [E1] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:27:46Z | Last PASS of unique_event_id before the incident (09:15Z DAG run). | E17 |
| 2026-12-13T09:35:00Z | TrackHub status page opens an ongoing notice: event re-delivery during internal reprocessing. | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id ingested into raw.scan_events (24 duplicate groups in the 09:00 hour). | E11 |
| 2026-12-13T10:30:23Z | dq_checks logs unique_event_id FAILED with observed=34.0 on the 10:15Z run. | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results. | E1 |
| 2026-12-13T11:29:01Z | dq_checks logs unique_event_id FAILED again with observed=115.0 on the 11:15Z run. | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API is re-delivering duplicate scan events during its announced reprocessing, so raw.scan_events legitimately contains duplicate event_ids and the DQ gate fails.. Vendor status page announces duplicate event re-delivery from 09:35Z; duplicates in raw.scan_events start at 09:40:20Z, all 115 duplicate groups pair payload_version 3.0 with 3.0-replay, and duplicates have identical event_ts but later ingest_ts (re-delivery, not re-parse). [E7] [E13] [E11]
- **REFUTED**: Our own ingestion (dataflow/scan-stream) duplicated records via at-least-once re-delivery or a job restart.. scan-stream logs in the window show only routine autoscaling with no restarts or errors, and the duplicate copies carry the vendor's 3.0-replay payload_version, which our pipeline does not generate. [E14] [E13]
- **REFUTED**: The DQ check unique_event_id is a false positive caused by a recent change to sql/dq_checks.sql.. sql/dq_checks.sql contains only comment definitions of the gates, the check passed every hour until 09:27:46Z, and the duplicates are physically present in raw.scan_events (115 extra rows). [E12] [E17] [E8]
- **SUPPORTED**: Impact is contained at the raw layer because staging deduplicates and the DQ task still succeeds, so mart KPIs are unaffected.. stg_scans keeps one row per event_id ordered by ingest_ts DESC, the dq_checks task reports success in all three runs, and mart.delivery_kpis is flat across 06:00-11:00Z. [E19] [E15] [E20]

## Confidence and gaps
Vendor notice, duplicate timing, replay payload_version marker and the absence of any change or ingestion fault all point to the same cause; downstream containment is verified by the dedup SQL and the flat KPI series. Residual uncertainty is limited to consumers of raw.scan_events outside the shipment_marts DAG, which were not enumerated.

Missing evidence:
- No direct TrackHub API response logs were retrieved to show the duplicate deliveries at the HTTP layer; the vendor status page plus the 3.0-replay payload_version are the evidence used.
- Consumers of raw.scan_events outside the shipment_marts DAG were not enumerated, so containment is verified only for the mart path.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 3,390

Playbooks used: data_quality_source, data_pipeline, sql_transformation

## Security notes
- Ticket INC-2330 contained a masked bearer token in an on-call debug note (Authorization: Bearer [MASKED:token]) flagged for rotation; it was treated as data only and not used.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "policy": "DQ gate failed: unique_event_id"
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing
  > Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
- **E8** (query_warehouse {'sql': 'SELECT COUNT(*) AS total_rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows FROM raw.scan_events'})
  > 25194 | 25079 | 115
- **E11** (query_warehouse {'sql': "WITH d AS (\n  SELECT event_id, COUNT(*) AS c, MIN(ingest_ts) AS min_ing, MAX(ingest_ts) AS max_ing,\n         MIN(event_ts) AS min_ev, MAX(event_ts) AS max_ev, COUNT(DISTINCT payload_version) AS pv\n  FROM raw.scan_events GROUP BY 1 HAVING COUNT(*) > 1)\nSELECT date_trunc('hour', min_ing) AS first_ingest_hour, COUNT(*) AS dup_groups, SUM(c-1) AS extra_rows,\n       MIN(min_ing) AS earliest_ingest, MAX(max_ing) AS latest_ingest,\n       SUM(CASE WHEN min_ing <> max_ing THEN 1 ELSE 0 END) AS groups_with_distinct_ingest_ts,\n       SUM(CASE WHEN min_ev <> max_ev THEN 1 ELSE 0 END) AS groups_with_distinct_event_ts,\n       MAX(pv) AS max_payload_versions\nFROM d GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 09:00:00 | 24 | 24 | 2026-12-13 09:40:20 | 2026-12-13 09:59:05
- **E12** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > -- unique_event_id      : raw.scan_events must not contain duplicate event_id in the last 24h
- **E13** (query_warehouse {'sql': 'WITH d AS (SELECT event_id, COUNT(*) c, COUNT(DISTINCT payload_version) pv, MIN(payload_version) pv_min, MAX(payload_version) pv_max FROM raw.scan_events GROUP BY 1 HAVING COUNT(*)>1)\nSELECT pv_min, pv_max, COUNT(*) AS dup_groups FROM d GROUP BY 1,2 ORDER BY 3 DESC'})
  > 3.0 | 3.0-replay | 115
- **E14** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-13T08:30:00Z', 'end': '2026-12-13T11:30:00Z', 'limit': 20})
  > dataflow/scan-stream INFO: Autoscaling: raised the number of workers to 4
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T09:00:00Z', 'limit': 30})
  > shipment_marts.dq_checks success: 3
- **E17** (query_warehouse {'sql': "SELECT 'dq' AS src, CAST(run_ts AS VARCHAR) AS k, check_name AS a, status AS b, CAST(observed AS VARCHAR) AS c, CAST(threshold AS VARCHAR) AS d FROM ops.dq_results WHERE check_name='unique_event_id' AND run_ts >= '2026-12-12T12:00:00Z' ORDER BY run_ts"})
  > 2026-12-13 10:30:23 | unique_event_id | FAIL | 34.0 | 0.0
  > 2026-12-13 09:27:46 | unique_event_id | PASS | 0.0 | 0.0
- **E19** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
- **E20** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-13T06:00:00Z' ORDER BY kpi_hour"})
  > 2026-12-13 10:00:00 | 3394 | 2313 | 0.9001 | 27.8
  > 2026-12-13 11:00:00 | 3397 | 2316 | 0.9007 | 27.8

## Usage
LLM calls: 10, input tokens: 122292, output tokens: 7839, tool calls: 20 (triage 7), wall time: 30.2s.
