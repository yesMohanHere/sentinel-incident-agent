# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Symptom** | Data-quality check 'unique_event_id' in ops.dq_results failed for the shipment_marts DAG: raw.scan_events contains duplicate event_id values in the last 24h (34 duplicates at the 10:15 run, 115 at the 11:15 run). All pipeline tasks still succeed; only the DQ gate fails. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream vendor TrackHub Events API is re-delivering previously sent scan events during an announced internal reprocessing, so raw.scan_events now receives a second copy of the same event_id (payload_version '3.0-replay'). The vendor's own status page states clients may receive duplicate events with the same id and should deduplicate on event id; our ingestion passes them through unchanged, so the unique_event_id DQ gate fails. [E7] [E11] [E12]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E11] [E12]

## Detection
The DQ gate 'unique_event_id' on raw.scan_events is failing and still failing at the latest run (11:29:01Z), with duplicate counts growing (34 -> 115). The cause is an ongoing vendor re-delivery of events, so the condition is not self-healing and duplicates are still landing in the raw table. [E4] [E7] [E10]

## Impact
Duplicate scan events from the vendor are landing in raw.scan_events (approx. 24 duplicates in the 09:00 hour, 61 in the 10:00 hour, 30 in the 11:00 hour), so the raw table no longer satisfies its uniqueness contract and the DQ gate fails on every run. Because stg_scans deduplicates by event_id, the marts are not shown to be corrupted, but any consumer reading raw.scan_events directly (or any check that assumes uniqueness) would double-count events. If the vendor re-delivery continues, duplicate volume and the DQ failure will keep growing. [E10] [E12] [E15]

Affected components: `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 raw table and the tier-1 shipment_marts DAG are affected, but the DAG's staging model deduplicates on event_id (QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1), so the duplicate rows are contained at the raw layer and the mart outputs are not shown to be wrong. No pipeline task failed and no downstream dependents of ops.dq_results exist; the DQ gate is a contained data-quality issue with a workaround (dedup in staging) rather than a broken tier-1 pipeline. [E15] [E3] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, auto-renewal) is an unrelated certificate lifecycle warning; it shares no causal mechanism with duplicate scan events and is not explained by the vendor re-delivery. |

## Causal chain
1. TrackHub Events API begins internal reprocessing and re-delivers previously sent events, announcing that clients may receive duplicate events with the same id. (2026-12-13T09:35:00Z) [E7] [E7]
2. Re-delivered events arrive at the ingestion edge and are written into raw.scan_events as additional rows with the same event_id and payload_version '3.0-replay'; duplicate counts per hour go from 0 to 24 (09:00), 61 (10:00), 30 (11:00). (2026-12-13T09:40:20Z) [E11] [E10] [E12]
3. The shipment_marts DAG's dq_checks task evaluates unique_event_id over raw.scan_events and records FAIL in ops.dq_results (observed=34.0 at the 10:15 run, 115.0 at the 11:15 run). (2026-12-13T10:30:23Z) [E4] [E4]
4. The DQ gate failure raises alert ALR-12131031-860 on bq/ops.dq_results. (2026-12-13T10:31:23Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing; clients may receive duplicate events with the same id. | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id (evt-041517-3) ingested into raw.scan_events with payload_version 3.0-replay. | E11 |
| 2026-12-13T10:30:23Z | shipment_marts dq_checks logs unique_event_id FAILED with observed=34.0 for the 10:15 run. | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results. | E1 |
| 2026-12-13T11:29:01Z | dq_checks logs unique_event_id FAILED again with observed=115.0 for the 11:15 run; duplicates still accumulating. | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API is re-delivering duplicate scan events during its announced internal reprocessing, so raw.scan_events legitimately contains duplicate event ids (source-side duplicate data).. Vendor status page announces ongoing event re-delivery and tells consumers to deduplicate on event id; duplicates in raw.scan_events start at 09:40Z, minutes after the 09:35Z notice, and every duplicate row carries payload_version '3.0-replay' with the same event_id and event_ts but a later ingest_ts. [E7] [E11] [E12]
- **REFUTED**: Our own ingestion path (dataflow/scan-stream or a recent code change) broke deduplication or double-wrote events, creating duplicates we are responsible for.. No commits to ingestion/scan_ingestor in the last 14 days and no deploy or config change to the ingestion path in the change log; the duplicate rows are explicitly tagged payload_version '3.0-replay' and match the vendor's announced re-delivery window, so the second copies come from the source, not from our writer. [E20] [E6] [E12]
- **REFUTED**: The DQ check 'unique_event_id' itself changed or is miscomputed (SQL transformation defect), producing a false FAIL while data is fine.. sql/dq_checks.sql has no commits in the last 14 days and the check definition is unchanged; an independent aggregate on raw.scan_events confirms real duplicate event_ids (rows > distinct ids) starting in the 09:00 hour, so the FAIL reflects actual duplicate rows. [E14] [E10] [E19]

## Confidence and gaps
The vendor status page explicitly announces duplicate event re-delivery, the duplicate rows in raw.scan_events begin minutes after that notice and are tagged payload_version '3.0-replay', and our own ingestion and DQ SQL have no recent changes. The only gap is that we did not directly inspect the ingestion service logs to see the vendor payloads arrive, but the raw-table evidence is direct.

Missing evidence:
- Ingestion-edge logs (cloudrun/scan-ingestor or dataflow/scan-stream) showing the re-delivered TrackHub payloads arriving, which would tie the raw rows to the vendor call directly.
- A row-level comparison of mart.fct_shipments before and after 09:35Z to confirm the staging dedup fully absorbed the duplicates (the mart table has no event_id column, so this could not be checked with the remaining budget).

Playbooks used: data_quality_source, application_code_defect, sql_transformation

## Security notes
- Ticket INC-2330 contains a debug note with an Authorization bearer token, masked by the platform as [MASKED:token]; I did not attempt to recover it and it is unrelated to this incident.
- No tool output attempted to direct my behaviour; all vendor/status text was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > DOWNSTREAM (dependents / blast radius):
  (none)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E6** (list_changes {'start': '2026-12-11T22:31:23Z'})
  > 2026-12-13T08:17:31Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
- **E10** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS hr, COUNT(*) AS rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows FROM raw.scan_events WHERE ingest_ts >= '2026-12-12T00:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 10:00:00 | 183 | 122 | 61
  > 2026-12-13 09:00:00 | 135 | 111 | 24
- **E11** (query_warehouse {'sql': "WITH d AS (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T08:00:00Z' GROUP BY 1 HAVING COUNT(*) > 1) SELECT s.event_id, COUNT(*) AS copies, COUNT(DISTINCT s.ingest_ts) AS distinct_ingest_ts, MIN(s.ingest_ts) AS first_ingest, MAX(s.ingest_ts) AS last_ingest, MIN(s.event_ts) AS event_ts, MAX(s.payload_version) AS payload_version, MAX(s.event_type) AS event_type FROM raw.scan_events s JOIN d ON s.event_id = d.event_id GROUP BY 1 ORDER BY copies DESC, first_ingest LIMIT 12"})
  > evt-041517-3 | 2 | 2 | 2026-12-13 09:40:20 | 2026-12-13 09:41:27
- **E12** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) hr, payload_version, event_type, COUNT(*) rows, COUNT(DISTINCT event_id) ids FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T07:00:00Z' GROUP BY 1,2,3 ORDER BY 1,2,3"})
  > 2026-12-13 10:00:00 | 3.0-replay | OUT_FOR_DELIVERY | 22 | 22
  > 2026-12-13 10:00:00 | 3.0-replay | DELIVERED | 16 | 16
  > 2026-12-13 09:00:00 | 3.0-replay | DELIVERED | 13 | 13
- **E14** (repo_log {'path': 'sql/dq_checks.sql', 'since': 'now-14d'})
  > (no commits match)
- **E15** (repo_grep {'pattern': 'dedup|MERGE|ROW_NUMBER|event_id'})
  > -- Staging: deduplicated scan events for the last 72h
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T09:00:00Z', 'limit': 30})
  > shipment_marts.dq_checks success: 3
- **E19** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > unique_event_id      : raw.scan_events must not contain duplicate event_id in the last 24h
- **E20** (repo_log {'path': 'ingestion/scan_ingestor', 'since': 'now-14d'})
  > (no commits match)

## Usage
LLM calls: 7, input tokens: 81468, output tokens: 5882, tool calls: 21 (triage 7), wall time: 30.6s.
