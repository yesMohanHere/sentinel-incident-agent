# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | The data-quality check unique_event_id on raw.scan_events failed in the shipment_marts DAG (observed duplicate count 34 at 10:30:23Z, 115 at 11:29:01Z against threshold 0), and raw.scan_events now contains 115 duplicated event_ids (230 rows, 115 extra rows) ingested between 09:40:20Z and 11:19:29Z. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream vendor TrackHub Events API is re-delivering already-seen scan events with the same event_id during an announced internal reprocessing, so raw.scan_events legitimately receives duplicate event_ids and the unique_event_id DQ gate fails. Our ingestion and DQ code did not change. [E7] [E10] [E9]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on its status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E10]

## Detection
The DQ gate unique_event_id on raw.scan_events is FAIL and still failing at the investigation clock (10:30:23Z and 11:29:01Z runs), with duplicate event_ids still arriving in raw.scan_events up to 11:19:29Z. The vendor's reprocessing is announced as ongoing, so the system will not self-recover until it ends and the duplicates are dealt with. [E1] [E4] [E7]

## Impact
raw.scan_events holds 115 duplicate event_ids (115 extra rows) from the vendor's re-delivery, and the unique_event_id DQ gate has failed on the last two shipment_marts runs, putting the tier-1 mart publication at risk of being blocked or of carrying duplicate scan events. If unaddressed, duplicates will keep accumulating while TrackHub reprocesses and the gate will keep failing. [E10] [E16] [E3]

Affected components: `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: The failing gate sits on the tier-1 composer/shipment_marts path (upstream of the alerting ops.dq_results), so mart publication is at risk of being blocked or inflated by duplicate rows; the duplicate inflow is ongoing and the vendor reprocessing has not ended. No customer-facing wrong data has been demonstrated yet, so SEV2 rather than SEV1. [E3] [E4] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) has no causal link to duplicate scan events; it is a routine P4 notice. |

## Causal chain
1. TrackHub Events API begins internal reprocessing and re-delivers a subset of events with the same event_id (status page notice at 09:35:00Z). (2026-12-13T09:35:00Z) [E7] [E7]
2. The re-delivered events are ingested into raw.scan_events; the first duplicate ingest appears at 09:40:20Z and duplicates accumulate through 11:19:29Z (115 duplicated event_ids, all with identical payload). (2026-12-13T09:40:20Z) [E10] [E11]
3. The shipment_marts DQ task runs unique_event_id on raw.scan_events and fails (observed 34 at 10:30:23Z, 115 at 11:29:01Z, threshold 0), after 22 consecutive PASS runs up to 09:27:46Z. (2026-12-13T10:30:23Z) [E4] [E16]
4. The DQ gate failure raises alert ALR-12131031-860 on bq/ops.dq_results. (2026-12-13T10:31:23Z) [E1] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:27:46Z | Last PASS of unique_event_id on raw.scan_events before the failure (observed 0). | E16 |
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing. | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id ingested into raw.scan_events. | E10 |
| 2026-12-13T10:30:23Z | shipment_marts DQ task fails unique_event_id with observed=34.0. | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results. | E1 |
| 2026-12-13T11:19:29Z | Last duplicate ingest observed in raw.scan_events. | E10 |
| 2026-12-13T11:29:01Z | Next shipment_marts DQ run fails unique_event_id with observed=115.0. | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API re-delivered duplicate scan events (same event_id, identical payload) during its announced internal reprocessing, so raw.scan_events legitimately contains duplicate event_ids and the DQ gate fails.. Vendor status page announces duplicate re-delivery from 09:35:00Z; duplicates appear in raw.scan_events from 09:40:20Z, all 115 with identical event_ts/facility/tracking_id, and hourly extra rows are 0 before 09:00Z and 24/61/30 afterwards. [E7] [E10] [E11]
- **REFUTED**: Our own ingestion code (dataflow/scan-stream) or a recent release introduced duplicate writes.. No commits in the last 36 hours, scan-ingestor reports fetched==published with cursor_lag_s=0 and no errors, and the duplicates are byte-identical re-deliveries of existing events rather than re-writes. [E9] [E19] [E10]
- **REFUTED**: The DQ check or its threshold changed and now flags pre-existing duplicates (monitoring artefact).. No repo commits in the window, unique_event_id passed 22 consecutive runs up to 09:27:46Z with observed=0, and the duplicate rows only exist from 09:40:20Z onward. [E9] [E16] [E11]

## Confidence and gaps
Vendor status page explicitly announces duplicate re-delivery, the duplicate rows in raw.scan_events are identical re-deliveries starting 5 minutes after the notice, and our code/config is unchanged with healthy ingestion logs. Residual uncertainty is only in the size of downstream mart impact, which could not be measured.

Missing evidence:
- No queryable mart.fct_shipments table in the warehouse, so the number of duplicate rows propagated into the mart and whether mart publication was blocked could not be measured.
- No vendor notice of when the TrackHub reprocessing ends, so the expected recovery time is unknown.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[1]: 36

Playbooks used: data_quality_source, application_code_defect, sql_transformation

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token pasted into the ticket body (masked by the platform as [MASKED:token]); it is unrelated to this incident but the credential should be rotated.
- No tool output attempted to direct the investigation; all evidence was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
  > "policy": "DQ gate failed: unique_event_id"
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
- **E9** (repo_log {'since': '2026-12-11T23:00:00Z', 'limit': 20})
  > (no commits match)
- **E10** (query_warehouse {'sql': 'WITH d AS (\n  SELECT event_id, COUNT(*) n, COUNT(DISTINCT event_ts) n_ts, COUNT(DISTINCT facility) n_fac, COUNT(DISTINCT tracking_id) n_trk, COUNT(DISTINCT payload_version) n_pv,\n         MIN(ingest_ts) first_ingest, MAX(ingest_ts) last_ingest, MIN(event_ts) min_event_ts, MAX(event_ts) max_event_ts\n  FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1\n)\nSELECT COUNT(*) dup_event_ids, SUM(n) dup_rows, SUM(n)-COUNT(*) extra_rows,\n       MIN(first_ingest) min_first_ingest, MAX(last_ingest) max_last_ingest,\n       SUM(CASE WHEN n_ts=1 AND n_fac=1 AND n_trk=1 THEN 1 ELSE 0 END) identical_payload_dups,\n       SUM(CASE WHEN n_pv>1 THEN 1 ELSE 0 END) payload_version_mixed\nFROM d'})
  > 115 | 230 | 115 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29
  > 2026-12-13 09:40:20
  > 2026-12-13 11:19:29
  > 115 | 230 | 115 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29 | 115 | 115
- **E11** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour, COUNT(*) rows, COUNT(DISTINCT event_id) distinct_ids, COUNT(*)-COUNT(DISTINCT event_id) extra_rows\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-13T00:00:00Z'\nGROUP BY 1 ORDER BY 1"})
  > 2026-12-13 09:00:00 | 135 | 111 | 24
  > 2026-12-13 08:00:00 | 105 | 105 | 0
- **E16** (query_warehouse {'sql': "SELECT check_name, table_name, status, COUNT(*) n_runs, MIN(run_ts) first_run, MAX(run_ts) last_run, MAX(observed) max_observed\nFROM ops.dq_results\nWHERE run_ts >= TIMESTAMP '2026-12-12T11:30:00Z'\nGROUP BY 1,2,3 ORDER BY check_name, status"})
  > unique_event_id | raw.scan_events | FAIL | 2 | 2026-12-13 10:30:23 | 2026-12-13 11:29:01 | 115.0
  > 2026-12-12 12:28:53 | 2026-12-13 09:27:46 | 0.0
  > unique_event_id | raw.scan_events | PASS | 22 | 2026-12-12 12:28:53 | 2026-12-13 09:27:46 | 0.0
- **E19** (search_logs {'contains': 'duplicate|dedup|reprocess|redeliver|scan-stream|scan-ingestor', 'start': '2026-12-13T09:00:00Z', 'end': '2026-12-13T11:30:00Z', 'order': 'oldest', 'limit': 15})
  > Poll complete: fetched=10 published=10 cursor_lag_s=0

## Usage
LLM calls: 13, input tokens: 155969, output tokens: 9101, tool calls: 19 (triage 7), wall time: 50.3s.
