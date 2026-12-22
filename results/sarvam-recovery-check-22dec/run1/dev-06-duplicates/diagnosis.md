# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Symptom** | The data-quality gate 'unique_event_id' on raw.scan_events failed (observed 34 duplicate event_ids at 10:30:23Z, 115 at 11:29:01Z against threshold 0), raising ALR-12131031-860; duplicate event_ids appear in raw.scan_events from 09:40:20Z onward. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.8) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream vendor TrackHub Events API is re-delivering already-seen scan events during its internal reprocessing, so raw.scan_events now contains duplicate event_ids (rows tagged payload_version '3.0-replay') and the unique_event_id DQ gate fails. Our ingestion and orchestration are healthy: all shipment_marts tasks succeeded and no ingestion code changed. [E7] [E11] [E14]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E11] [E10] [E7]

## Detection
The abnormal condition is still active at the investigation clock: the unique_event_id check failed on the two most recent hourly runs with a growing duplicate count, and the vendor's reprocessing notice is still ongoing, so someone must act (deduplicate or quarantine the replayed rows) before the raw table is clean. [E18] [E7] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ gate is still failing and the duplicate count is still rising (34 at 10:30:23Z, 115 at 11:29:01Z) while the vendor replay notice remains ONGOING, and duplicate event_ids are still present in raw.scan_events where the DQ check reads them. [E18] [E7] [E11]

## Impact
Duplicate scan events (payload_version '3.0-replay') are landing in raw.scan_events and the unique_event_id DQ gate is failing on every hourly run while the vendor replay continues; downstream staging deduplicates by event_id and mart.delivery_kpis is unchanged, so no wrong numbers have been published. If unaddressed, the raw table keeps accumulating duplicates and the DQ gate keeps firing; a consumer reading raw.scan_events without dedup would double-count events. [E11] [E17] [E19]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Contained data-quality issue in the tier-1 raw landing table: duplicate event_ids are present in raw.scan_events and the DQ gate is failing, but staging deduplicates on event_id and the published mart KPIs are flat and normal through 11:00Z, so there is no customer-facing wrong data and no SLA breach yet. [E17] [E19] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine certificate lifecycle warning with no causal link to duplicate scan events in raw.scan_events; the eta-api deploy at 08:17:31Z also predates the first duplicate at 09:40:20Z. |

## Causal chain
1. TrackHub Events API begins internal reprocessing and re-delivers previously sent events with the same event id (vendor status page notice, ONGOING). (2026-12-13T09:35:00Z) [E7]
2. Re-delivered events land in raw.scan_events tagged payload_version '3.0-replay'; first duplicate event_id appears at 09:40:20Z and duplicates grow hour over hour (24, 61, 30 rows). (2026-12-13T09:40:20Z) [E10] [E11]
3. The hourly shipment_marts dq_checks task evaluates unique_event_id on raw.scan_events and records FAIL with observed 34.0 (10:30:23Z) and 115.0 (11:29:01Z) against threshold 0.0. (2026-12-13T10:30:23Z) [E18] [E4]
4. The DQ gate failure raises alert ALR-12131031-860 on bq/ops.dq_results; staging dedup keeps mart KPIs unaffected. (2026-12-13T10:31:23Z) [E1] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing; consumers told to deduplicate on event id. | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id (evt-041517-3) ingested into raw.scan_events, second copy at 09:41:27Z. | E10 |
| 2026-12-13T09:27:46Z | Last passing unique_event_id check before the incident (run scheduled__2026-12-13T09:15:00Z). | E18 |
| 2026-12-13T10:30:23Z | unique_event_id check FAILS with observed 34.0 duplicate event_ids. | E18 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results. | E1 |
| 2026-12-13T11:29:01Z | unique_event_id check FAILS again with observed 115.0; replay rows still arriving in the 11:00 hour. | E18 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API re-delivered already-seen scan events during its internal reprocessing, so raw.scan_events holds duplicate event_ids and the unique_event_id DQ gate fails.. Vendor status page carries an ONGOING re-delivery notice from 09:35:00Z; duplicates start at 09:40:20Z and every duplicate row is tagged payload_version '3.0-replay' with two distinct ingest_ts values, i.e. two separate vendor deliveries. [E7] [E11] [E10]
- **REFUTED**: Our own ingestion or orchestration re-inserted the same events (retry, backfill or missing dedup in our code).. No failed task instances in the window, all shipment_marts tasks succeeded on every hourly run, no ingestion code change in the repo since 2026-12-06, and no ingestion logs mention replay or duplicate errors. [E5] [E14] [E20]
- **REFUTED**: A recent change (eta-api deploy 08:17:31Z, mart IAM grant 00:30:00Z, looker secret rotation) caused the duplicate rows.. None of the three changes touches raw.scan_events ingestion, and all predate the first duplicate at 09:40:20Z; the only repo commits in the period are a terraform retention tweak and a docs change. [E6] [E13] [E10]
- **REFUTED**: Duplicates propagated into the marts and corrupted published KPIs (wrong counts or on-time rate).. staging.stg_scans deduplicates on event_id before the marts, and mart.delivery_kpis is flat and normal through the 11:00 hour. [E17] [E19]

## Confidence and gaps
The vendor status-page notice, the 09:40:20Z onset, the '3.0-replay' payload tag on every duplicate row and the two distinct ingest_ts per duplicate all point to vendor re-delivery, while our pipeline runs, code and changes are clean. Residual uncertainty is only that no vendor ticket explicitly confirms the replay.

Missing evidence:
- No vendor ticket or incident record from TrackHub explicitly confirming the reprocessing window and its end time; only the status-page notice was available.
- No ingestion-side log of the replayed deliveries (search_logs for replay/duplicate returned no entries), so the per-event arrival path is inferred from raw.scan_events rows.

Playbooks used: data_quality_source, data_pipeline, infra_config_change

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked by the platform) and an instruction-like 'rotate!' remark; treated as data only and not acted on.
- Runbook RB-102 and ticket text were read as reference data only; no tool output attempted to redirect the investigation.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E6** (list_changes {'start': '2026-12-11T22:31:23Z'})
  > 2026-12-13T08:17:31Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
- **E10** (query_warehouse {'sql': 'SELECT event_id, count(*) AS n, count(DISTINCT event_ts) AS n_ts, count(DISTINCT ingest_ts) AS n_ing, min(ingest_ts) AS first_ing, max(ingest_ts) AS last_ing, any_value(event_type) AS et, any_value(facility) AS fac, any_value(payload_version) AS pv FROM raw.scan_events GROUP BY 1 HAVING count(*) > 1 ORDER BY n DESC, first_ing LIMIT 20', 'max_rows': 25})
  > evt-041517-3 | 2 | 1 | 2 | 2026-12-13 09:40:20 | 2026-12-13 09:41:27
- **E11** (query_warehouse {'sql': "SELECT payload_version, date_trunc('hour', ingest_ts) AS h, count(*) AS rows, count(DISTINCT event_id) AS ids, count(*)-count(DISTINCT event_id) AS dups FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T06:00:00Z' GROUP BY 1,2 ORDER BY 2,1", 'max_rows': 40})
  > 3.0-replay | 2026-12-13 11:00:00 | 30 | 30 | 0
  > 3.0-replay | 2026-12-13 10:00:00 | 61 | 61 | 0
  > 3.0-replay | 2026-12-13 09:00:00 | 24 | 24 | 0
- **E13** (repo_log {'since': '2026-12-06T00:00:00Z', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T08:00:00Z', 'limit': 40})
  > shipment_marts.dq_checks success: 4
  > shipment_marts.stg_scans success: 4
- **E17** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > -- Staging: deduplicated scan events for the last 72h
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
- **E18** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= '2026-12-12T12:00:00Z' AND (status <> 'PASS' OR check_name = 'unique_event_id') ORDER BY run_ts", 'max_rows': 40})
  > 2026-12-13 10:30:23 | unique_event_id | raw.scan_events | FAIL | 34.0 | 0.0
  > 2026-12-13 11:29:01 | unique_event_id | raw.scan_events | FAIL | 115.0 | 0.0
  > 2026-12-13 09:27:46 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
- **E19** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-12T00:00:00Z' ORDER BY kpi_hour", 'max_rows': 50})
  > 2026-12-13 10:00:00 | 3394 | 2313 | 0.9001 | 27.8 | 2026-12-13 10:28:32
  > 2026-12-13 11:00:00 | 3397 | 2316 | 0.9007 | 27.8 | 2026-12-13 11:27:15
- **E20** (search_logs {'contains': 'replay|duplicate|dedup|trackhub', 'start': '2026-12-13T09:00:00Z', 'order': 'oldest', 'limit': 15})
  > 0 log entries in [2026-12-13T09:00:00Z, 2026-12-13T11:30:00Z] matching filters.

## Usage
LLM calls: 9, input tokens: 137807, output tokens: 8247, tool calls: 20 (triage 7), wall time: 30.4s.
