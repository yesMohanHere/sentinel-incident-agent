# Incident diagnosis: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Symptom** | Data-quality gate 'no_future_event_ts' on raw.scan_events failed in the 12:15Z shipment_marts run with 42 rows whose event_ts is in the future relative to ingest_ts (threshold 0). All other DQ checks (unique_event_id, not_null_hs_code, row_count_fct, freshness_scans) passed and no pipeline task failed. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit e12688e (deployed as scan-ingestor revision scan-ingestor-00042-pex at 11:40Z) changed parse_ts to truncate the ISO-8601 string to 19 chars and stamp it as UTC, discarding TrackHub's timezone offset. Events from carriers in non-UTC offsets (e.g. +05:30, -05:00, -08:00) are therefore stored with event_ts hours in the future, tripping the no_future_event_ts DQ gate. [E16] [E6] [E17]

**Trigger:** commit e12688e3c74effadaf4f4b1b39c11d7d3f5329a2e8 'fix(parser): tolerate naive timestamps from TrackHub sandbox', deployed 2026-12-13T11:40:00Z as scan-ingestor-00042-pex

**Failure observed directly:** [E16] [E16] [E18]

## Detection
The DQ gate no_future_event_ts genuinely failed on raw.scan_events (42 future-dated rows) in the 12:15Z shipment_marts run, and the bad rows are still being written: 36 future-dated rows landed in the 13:00Z ingest hour and the 13:15Z dq_checks task is still running. The defect is in deployed ingestion code, so it will not self-heal. [E4] [E17] [E20]

## Impact
Approx. 127 rows ingested since the 11:40Z deploy carry event_ts up to ~8 hours in the future (max 2026-12-13 21:23:00), and the count is growing each hour (21 in 11:00Z, 70 in 12:00Z, 36 in 13:00Z). These rows propagate into stg_scans/fct_shipments/agg_delivery_kpis, so delivery KPIs and any SLA/freshness reporting based on scan event times are wrong for affected shipments until the parser is fixed and the rows are corrected. [E17] [E18] [E21]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: The DQ gate on a tier-1 raw table (raw.scan_events) is failing and bad event_ts values are flowing into the shipment marts (fct_shipments/agg_delivery_kpis still succeed), so delivery KPIs computed from scan timestamps are at risk of being wrong. No pipeline task failed, no downstream consumer of ops.dq_results exists, and the affected rows are a small subset (42 of ~146 in the hour), so this is a contained data-quality defect rather than a customer-facing outage. [E3] [E21] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | Cloud Run eta-api managed TLS certificate expiry notice (20 days, auto-renewal) is unrelated to scan_events timestamp parsing; no causal link to the DQ failure. |

## Causal chain
1. Commit e12688e changes parse_ts to drop the timezone offset and force UTC on TrackHub occurred_at values. (2026-12-13T08:40:00Z) [E16] [E15]
2. scan-ingestor revision scan-ingestor-00042-pex is deployed, so the new parser starts writing events. (2026-12-13T11:40:00Z) [E6]
3. Events from non-UTC carriers land in raw.scan_events with event_ts hours ahead of ingest_ts (offsets of approx. +5.5, -5, -6, +1, -8, +8 hours). (2026-12-13T11:00:00Z) [E17] [E18]
4. The shipment_marts dq_checks task evaluates no_future_event_ts on raw.scan_events and records FAIL with 42 future-dated rows. (2026-12-13T12:28:16Z) [E4] [E21]
5. The DQ gate failure raises alert ALR-12131229-370. (2026-12-13T12:29:16Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' authored, changing parse_ts to strip the offset. | E15 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed with the new parser. | E6 |
| 2026-12-13T11:28:46Z | Last DQ run before the deploy: no_future_event_ts PASS with 0.0. | E21 |
| 2026-12-13T12:28:16Z | dq_checks in run scheduled__2026-12-13T12:15:00Z records no_future_event_ts FAIL with 42.0 future-dated rows. | E21 |
| 2026-12-13T12:29:16Z | Alert ALR-12131229-370 fires. | E1 |
| 2026-12-13T13:29:02Z | Next dq_checks task (13:15Z run) is still running; future-dated rows continue to arrive (36 in the 13:00Z ingest hour). | E20 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor parser change deployed at 11:40Z discards the ISO-8601 offset and forces UTC, writing future-dated event_ts into raw.scan_events and tripping no_future_event_ts.. The diff removes the astimezone(timezone.utc) conversion and truncates the string to 19 chars; future-dated rows appear only from the 11:00Z ingest hour onward (0 before, 21/70/36 after), and the event_ts-ingest_ts gaps cluster at whole/half-hour offsets (+5.5, -5, -6, +1, -8, +8) consistent with stripped timezone offsets. [E16] [E17] [E18]
- **REFUTED**: TrackHub (upstream vendor) started sending wrong occurred_at values, so the future timestamps originate at the source.. No vendor status-page incident was reported, payload_version stayed 3.0 throughout, and the anomaly begins exactly at our 11:40Z deploy rather than at a source change; the offsets are consistent with legitimate non-UTC carrier timestamps being mis-parsed by our code. [E7] [E17]
- **REFUTED**: The DQ gate is a false alarm / monitoring artefact (clock or timezone bug in the check), with no real bad data.. The future-dated rows are real rows in raw.scan_events (42 counted by the check, 127 future-dated rows since 11:40Z in the warehouse query) and the check passed with 0.0 in every run before the deploy. [E21] [E17]

## Confidence and gaps
The commit diff directly shows the offset-stripping change, the deploy timestamp precedes the first future-dated rows, the pre-deploy DQ runs all passed, and the observed event_ts-ingest_ts gaps match stripped timezone offsets. The only gap is that the raw TrackHub payloads were not inspected to confirm the original offsets.

Missing evidence:
- Raw TrackHub API payloads for the affected events were not available to confirm the original occurred_at offsets (would require vendor-side or Pub/Sub message inspection).
- The 13:15Z dq_checks task was still running at investigation time, so the latest failure count is not yet recorded.

Playbooks used: application_code_defect, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T12:29:16Z"
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > bq/raw.scan_events (tier 1, bigquery_table)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T00:29:16Z', 'limit': 12})
  > 0 task instances in [2026-12-13T00:29:16Z, 2026-12-13T13:30:00Z]
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E15** (repo_log {'path': 'ingestion/scan_ingestor', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > Date: 2026-12-13T08:40:00+00:00
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
- **E16** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hr, payload_version, count(*) AS n,\n       count(*) FILTER (WHERE event_ts > ingest_ts + INTERVAL 5 MINUTE) AS future_n,\n       min(event_ts) AS min_ev, max(event_ts) AS max_ev\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00'\nGROUP BY 1,2 ORDER BY 1,2"})
  > 2026-12-13 13:00:00 | 3.0 | 66 | 36 | 2026-12-13 04:58:26 | 2026-12-13 21:23:00
  > 2026-12-13 11:00:00 | 3.0 | 125 | 21 | 2026-12-13 03:37:31 | 2026-12-13 19:52:27
  > 2026-12-13 12:00:00 | 3.0 | 146 | 70 | 2026-12-13 04:01:01 | 2026-12-13 20:46:22
  > 2026-12-13 10:00:00 | 3.0 | 117 | 0 | 2026-12-13 09:57:49 | 2026-12-13 10:54:43
- **E18** (query_warehouse {'sql': "SELECT round(extract(epoch FROM (event_ts - ingest_ts))/1800)*0.5 AS approx_offset_hours, count(*) AS n\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-13 11:40:00'\nGROUP BY 1 ORDER BY n DESC LIMIT 15"})
  > 5.5 | 57
  > -8.0 | 28
  > -6.0 | 47
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > task_id=dq_checks | run_id=scheduled__2026-12-13T13:15:00Z | try_number=1 | state=running
  > task_id=fct_shipments | run_id=scheduled__2026-12-13T12:15:00Z | try_number=1 | state=success
  > start=2026-12-13T13:29:02Z | dag_id=shipment_marts | task_id=dq_checks | run_id=scheduled__2026-12-13T13:15:00Z | try_number=1 | state=running
- **E21** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 20'})
  > 2026-12-13 12:28:16 | no_future_event_ts | raw.scan_events | FAIL | 42.0 | 0.0
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0

## Usage
LLM calls: 7, input tokens: 74689, output tokens: 7155, tool calls: 21 (triage 7), wall time: 26.4s.
