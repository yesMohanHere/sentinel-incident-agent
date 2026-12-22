# Incident diagnosis: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Data quality gate 'no_future_event_ts' failed in shipment_marts.dq_checks: raw.scan_events contains rows whose event_ts is later than the current time (42 at the 12:28Z check, 110 by 13:30Z, max 2026-12-13 21:23:00). The DQ task logged the FAIL but the pipeline tasks still completed successfully, so the future-dated timestamps flowed into mart.fct_shipments. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Root cause
Commit e12688e in ingestion/scan_ingestor/parser.py changed parse_ts to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the source's UTC offset. Timestamps from facilities with positive offsets are therefore shifted forward by exactly their offset (BOM/DEL approx. +5.5h, HKG approx. +8h, CDG/FRA approx. +1h), producing future-dated event_ts values in raw.scan_events that trip the no_future_event_ts gate. [E8] [E6] [E11]

**Trigger:** commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox', deployed to scan-ingestor at 2026-12-13T11:40:00Z

**Failure observed directly:** [E8] [E13] [E13]

## Detection
The DQ gate genuinely failed on real data: 110 rows in raw.scan_events carry event_ts in the future, and the bad rows began arriving one minute after the 11:40Z scan-ingestor deploy and are still arriving (24 in the 13:00Z hour). The defect is in production code and will keep producing future-dated rows until reverted, and the bad values have already propagated into the tier-1 mart. [E4] [E9] [E11]

## Impact
110 rows in raw.scan_events (tier 1) have event_ts in the future, and 100 shipments in mart.fct_shipments (tier 1) have a future last_scan_ts with 26 a future delivered_ts, so delivery KPIs published to consumers are wrong. The DQ gate logged FAIL but did not stop the run, so the bad data was published. If unaddressed, every hourly run will add more shifted timestamps and the mart's delivery metrics will remain wrong for all facilities with positive UTC offsets. [E9] [E20] [E4]

Affected components: `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 mart.fct_shipments and the published delivery KPIs now carry wrong delivery timestamps: 100 shipments have a future last_scan_ts and 26 a future delivered_ts (max 21:13Z). The DQ gate did not block publication (dq_checks and publish_kpis both succeeded), so the wrong data is live and the defect is still producing new bad rows every hour. [E20] [E17] [E11]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | ETA API TLS certificate expiry notice (20 days to expiry, automatic renewal, P4) is a routine certificate lifecycle notice with no causal link to the timestamp parsing defect; the alert itself states renewal is automatic. |

## Causal chain
1. Commit e12688e changes parse_ts to drop the timezone offset and force UTC on the truncated timestamp string. (2026-12-13T08:40:00Z) [E8]
2. The new revision scan-ingestor-00042-pex is deployed at 11:40Z. (2026-12-13T11:40:00Z) [E6]
3. From the 11:00Z ingest hour onward, rows from facilities with positive UTC offsets land with event_ts shifted forward by that offset (first bad ingest 11:41:12Z). (2026-12-13T11:41:12Z) [E11] [E12]
4. The shipment_marts dq_checks task evaluates no_future_event_ts on raw.scan_events and logs FAIL with 42 future-dated rows. (2026-12-13T12:28:16Z) [E4]
5. The DQ gate does not block the run: dq_checks and publish_kpis complete successfully, so the shifted timestamps reach mart.fct_shipments and the published KPIs. (2026-12-13T12:28:54Z) [E17] [E20]
6. The alert ALR-12131229-370 fires on the FAIL status of the DQ check. (2026-12-13T12:29:16Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' authored, changing parse_ts to truncate the timestamp and force UTC. | E8 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed. | E6 |
| 2026-12-13T11:41:12Z | First future-dated row ingested (HKG), one minute after the deploy. | E12 |
| 2026-12-13T12:28:16Z | dq_checks logs FAIL for no_future_event_ts on raw.scan_events with 42 future-dated rows. | E4 |
| 2026-12-13T12:29:16Z | Alert ALR-12131229-370 fires on the DQ gate failure. | E1 |
| 2026-12-13T13:30:00Z | At investigation time raw.scan_events holds 110 future-dated rows, max event_ts 2026-12-13 21:23:00. | E9 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor parser change (commit e12688e) discards the source UTC offset and stamps UTC, shifting timestamps forward by each facility's offset and creating future event_ts values.. The diff shows value[:19] with tzinfo=timezone.utc; future-dated rows start in the 11:00Z ingest hour right after the 11:40Z deploy, and the per-facility skew matches each facility's UTC offset (BOM/DEL approx. 5.4h, HKG approx. 7.9h, CDG/FRA approx. 0.9h). [E8] [E13] [E11]
- **REFUTED**: The upstream source (TrackHub) genuinely sent future or out-of-range event timestamps.. The anomaly begins exactly at our deploy, not at the source, and the skew is a fixed per-facility offset rather than random bad values; the parser comment documents that TrackHub sends ISO-8601 with offset. [E8] [E13]
- **REFUTED**: The DQ check logic itself is wrong and produced a false FAIL.. The check is behaving correctly: raw.scan_events really does contain event_ts values later than the current time (max 2026-12-13 21:23:00 at 13:30Z), and the check definition is not in the repo grep results, so no recent change to it explains the failure. [E9] [E16]
- **REFUTED**: A producer schema/contract change shifted the meaning of event_ts.. The contract still declares event_ts as UTC and the only schema change history entry is an unrelated payload_version column added on 2026-11-20, well before the onset. [E18] [E10]

## Confidence and gaps
The parser diff, the exact onset one minute after the deploy, and the per-facility skew matching each facility's UTC offset form a complete causal chain from trigger to alert; the source-data, DQ-logic and schema-contract alternatives are each refuted by direct evidence.

Playbooks used: application_code_defect, data_quality_source, sql_transformation, schema_contract

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T12:29:16Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
  > observed=42.0 threshold=0.0
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E8** (repo_show {'commit': 'HEAD'})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
  > return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
- **E9** (query_warehouse {'sql': "SELECT COUNT(*) AS total_rows,\n       COUNT(*) FILTER (WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_rows,\n       MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts\nFROM raw.scan_events"})
  > 24875 | 110 | 2026-12-05 14:09:22 | 2026-12-13 21:23:00
- **E10** (describe_table {'table': 'raw.scan_events'})
  > 2026-11-20T13:30:00Z ADD COLUMN payload_version STRING
- **E11** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour,\n       COUNT(*) AS rows,\n       COUNT(*) FILTER (WHERE event_ts > ingest_ts + INTERVAL 1 HOUR) AS future_vs_ingest,\n       MAX(event_ts - ingest_ts) AS max_skew\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-13 06:00:00'\nGROUP BY 1 ORDER BY 1"})
  > 2026-12-13 13:00:00 | 66 | 24 | 7:57:46
  > 2026-12-13 11:00:00 | 125 | 17 | 7:57:50
- **E12** (query_warehouse {'sql': "SELECT facility, payload_version, COUNT(*) AS future_rows,\n       MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts,\n       MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest\nFROM raw.scan_events\nWHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'\nGROUP BY 1,2 ORDER BY future_rows DESC"})
  > HKG | 3.0 | 24 | 2026-12-13 19:35:41 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12
- **E13** (query_warehouse {'sql': "SELECT facility,\n       COUNT(*) AS future_rows,\n       ROUND(AVG(EXTRACT(EPOCH FROM (event_ts - ingest_ts)))/3600.0, 2) AS avg_skew_hours,\n       ROUND(MIN(EXTRACT(EPOCH FROM (event_ts - ingest_ts)))/3600.0, 2) AS min_skew_hours,\n       ROUND(MAX(EXTRACT(EPOCH FROM (event_ts - ingest_ts)))/3600.0, 2) AS max_skew_hours\nFROM raw.scan_events\nWHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'\nGROUP BY 1 ORDER BY 1"})
  > BOM | 29 | 5.42 | 5.37 | 5.48
  > HKG | 24 | 7.92 | 7.87 | 7.96
- **E16** (repo_grep {'pattern': 'no_future_event_ts'})
  > (no matches)
- **E17** (list_pipeline_runs {'start': '2026-12-13T11:00:00Z', 'limit': 30})
  > shipment_marts.publish_kpis success: 2
- **E18** (repo_grep {'pattern': 'future|event_ts'})
  > - {name: event_ts, type: TIMESTAMP, required: true, description: "UTC"}
- **E20** (query_warehouse {'sql': "SELECT COUNT(*) AS shipments,\n       COUNT(*) FILTER (WHERE last_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_last_scan,\n       COUNT(*) FILTER (WHERE delivered_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_delivered,\n       MAX(last_scan_ts) AS max_last_scan_ts,\n       MAX(delivered_ts) AS max_delivered_ts\nFROM mart.fct_shipments"})
  > 3383 | 100 | 26 | 2026-12-13 21:13:07 | 2026-12-13 20:57:42

## Usage
LLM calls: 11, input tokens: 140369, output tokens: 12235, tool calls: 20 (triage 7), wall time: 49.0s.
