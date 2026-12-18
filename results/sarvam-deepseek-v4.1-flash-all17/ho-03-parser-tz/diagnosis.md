# Incident diagnosis: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-750 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Root cause
The scan-ingestor parser change in commit e12688e replaced offset-aware conversion with truncation of the ISO-8601 string to 19 characters and re-stamping it as UTC, so every event timestamp is shifted forward by the sender's local UTC offset. The resulting future-dated rows in raw.scan_events trip the no_future_event_ts DQ gate and have already flowed into mart.fct_shipments. [E9] [E9] [E5]

**Trigger:** Deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z (commit e12688e, 'fix(parser): tolerate naive timestamps from TrackHub sandbox')

## Detection
The DQ gate no_future_event_ts is FAILing on raw.scan_events and the condition is still worsening (42 future rows at 12:28Z, 91 at 13:30Z, 110 in the table now), with the newest shifted row ingested at 13:29:22Z. The bad timestamps have already propagated into the tier-1 mart, so the system will not self-recover. [E3] [E15] [E11]

## Impact
Every scan event ingested since 11:41Z is timestamped forward by the facility's UTC offset (BOM/DEL +5:30, HKG +8:00, FRA/CDG +1:00). 127 rows are shifted, 110 are future-dated as of 13:30Z and the count is still rising. The DQ gate failed but did not block publication: mart.fct_shipments (refreshed 13:26:31Z) has 100 future last_scan_ts, 32 future first_scan_ts, 26 future delivered_ts and 81 shipments falsely flagged on_time=false, so on-time delivery KPIs published to consumers are wrong. If unaddressed, the error accumulates for every shipment scanned until the parser is rolled back and the affected window is re-ingested and backfilled.

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`

Severity rationale: Tier-1 customer-facing shipment marts are already wrong: mart.fct_shipments carries 100 shipments with future last_scan_ts, 26 with future delivered_ts and 81 falsely marked on_time=false, and publish_kpis succeeded despite the failing gate, so incorrect on-time KPIs are being published. Impact is ongoing and grows with every ingest until the parser is fixed.

## Causal chain
1. Commit e12688e changes parse_ts to truncate the ISO-8601 offset and stamp UTC, discarding the sender's offset instead of converting it. (2026-12-13T08:40:00Z) [E9] [E7]
2. scan-ingestor revision scan-ingestor-00042-pex is deployed, activating the broken parser for all incoming scan events. (2026-12-13T11:40:00Z) [E5] [E5]
3. Events ingested from 11:41:12Z onward land in raw.scan_events with event_ts shifted forward by the facility offset (BOM/DEL +5:30, HKG +8:00, FRA/CDG +1:00); 127 rows are shifted and 0 were shifted before the deploy. (2026-12-13T11:41:12Z) [E11] [E10]
4. The shipment_marts DQ check no_future_event_ts sees future-dated rows and flips from PASS (0.0) to FAIL (42.0), firing alert ALR-12131229-750. (2026-12-13T12:28:16Z) [E3] [E15]
5. The failing gate does not block publication: publish_kpis succeeds in the same run, so the shifted timestamps reach mart.fct_shipments (100 future last_scan_ts, 81 falsely on_time=false). (2026-12-13T12:28:23Z) [E16] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' changes parse_ts to truncate the offset and stamp UTC. | E7 |
| 2026-12-13T11:28:46Z | Last clean DQ run: no_future_event_ts PASS with observed 0.0. | E15 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed with the parser change. | E5 |
| 2026-12-13T11:41:12Z | First shifted row ingested into raw.scan_events (event_ts ahead of ingest_ts). | E11 |
| 2026-12-13T12:28:16Z | DQ check no_future_event_ts FAILS with observed=42.0, threshold=0.0; alert ALR-12131229-750 fires. | E3 |
| 2026-12-13T12:28:23Z | publish_kpis succeeds in the same run despite the failed gate, publishing shifted timestamps downstream. | E16 |
| 2026-12-13T13:26:31Z | mart.fct_shipments refreshed with 100 future last_scan_ts, 26 future delivered_ts and 81 falsely on_time=false. | E18 |
| 2026-12-13T13:30:35Z | DQ check still FAILing with observed=91.0; 110 future rows in raw.scan_events and newest shifted ingest at 13:29:22Z. | E15 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor parser change (commit e12688e, deployed 11:40Z) truncates the ISO-8601 offset and re-stamps UTC, shifting event_ts forward by the facility offset and producing future-dated rows that trip no_future_event_ts and pollute the mart.. The diff removes the offset-aware conversion; 127 rows are shifted with 0 before the 11:40 deploy and the first at 11:41:12Z; future timestamps match facility offsets (HKG +8, BOM/DEL +5:30, FRA/CDG +1); the DQ check flips from PASS to FAIL right after. [E9] [E11] [E10]
- **REFUTED**: Upstream producer TrackHub genuinely sent future-dated event timestamps (source data quality issue) independent of our code.. No shifted rows exist before our 11:40 deploy and the first appears one minute after it; the previous parser converted offsets correctly, so the future timestamps are created by our truncation, not by the sender. [E11] [E9]
- **REFUTED**: Cloud provider degradation or an IAM/credential change caused the bad timestamps.. No status-page incidents overlap the window, and the only IAM change was a read-only dataViewer grant on dataset mart, unrelated to ingestion. [E6] [E5]
- **REFUTED**: The DQ gate blocked downstream publication, containing the impact to raw.scan_events.. publish_kpis succeeded at 12:28:23Z in the same run where dq_checks failed at 12:28:16Z, and mart.fct_shipments already contains 100 future last_scan_ts and 81 falsely on_time=false rows. [E16] [E18]

## Confidence and gaps
The trigger, mechanism and blast radius are each backed by direct evidence: the exact diff line, a clean before/after boundary at the 11:40 deploy (0 shifted rows before, first at 11:41:12Z), facility offsets matching the observed future timestamps, the DQ status flip, and quantified pollution of mart.fct_shipments. Residual uncertainty is limited to the exact definition of the no_future_event_ts gate, which is not present in the repo at HEAD.

Missing evidence:
- Definition of the no_future_event_ts check is not in sql/dq_checks.sql at HEAD (repo_grep found no matches), so the gate's logic and why it did not block publish_kpis could not be inspected.
- No direct log of the scan-ingestor parser handling a specific offset-bearing payload was retrieved; the mechanism is inferred from the diff plus the offset-aligned future timestamps.
- No confirmation of whether any consumer outside mart.fct_shipments (e.g. dashboards or exports) already read the polluted KPI values.

## Security notes
- None.

## Evidence cited
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E5** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E6** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E7** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
- **E9** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
- **E10** (query_warehouse {'sql': "SELECT payload_version, event_type, facility, COUNT(*) AS n, MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts, MIN(ingest_ts) AS min_ingest, MAX(ingest_ts) AS max_ingest\nFROM raw.scan_events\nWHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'\nGROUP BY 1,2,3 ORDER BY n DESC"})
  > 3.0 | DELIVERED | HKG | 8 | 2026-12-13 19:35:41 | 2026-12-13 21:19:02
  > 3.0 | PICKED_UP | BOM | 11 | 2026-12-13 17:15:19 | 2026-12-13 18:48:43
- **E11** (query_warehouse {'sql': "SELECT\n  COUNT(*) FILTER (WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_rows,\n  COUNT(*) FILTER (WHERE event_ts > ingest_ts + INTERVAL 30 MINUTE) AS shifted_rows,\n  MIN(ingest_ts) FILTER (WHERE event_ts > ingest_ts + INTERVAL 30 MINUTE) AS first_shifted_ingest,\n  MAX(ingest_ts) FILTER (WHERE event_ts > ingest_ts + INTERVAL 30 MINUTE) AS last_shifted_ingest,\n  COUNT(*) FILTER (WHERE ingest_ts < TIMESTAMP '2026-12-13 11:40:00' AND event_ts > ingest_ts + INTERVAL 30 MINUTE) AS shifted_before_deploy\nFROM raw.scan_events"})
  > future_rows | shifted_rows | first_shifted_ingest | last_shifted_ingest | shifted_before_deploy
  > 110 | 127 | 2026-12-13 11:41:12 | 2026-12-13 13:29:22 | 0
- **E15** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE check_name = 'no_future_event_ts' ORDER BY 1 DESC LIMIT 10"})
  > 2026-12-13 13:30:35 | no_future_event_ts | raw.scan_events | FAIL | 91.0 | 0.0
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'task_id': 'publish_kpis', 'start': '2026-12-13T11:30:00Z', 'limit': 10})
  > start=2026-12-13T12:28:23Z | end=2026-12-13T12:28:54Z | dag_id=shipment_marts | task_id=publish_kpis
- **E18** (query_warehouse {'sql': "SELECT\n  COUNT(*) AS total_rows,\n  COUNT(*) FILTER (WHERE last_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_last_scan,\n  COUNT(*) FILTER (WHERE delivered_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_delivered,\n  COUNT(*) FILTER (WHERE first_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_first_scan,\n  COUNT(*) FILTER (WHERE on_time = false AND last_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_and_late,\n  MAX(updated_at) AS max_updated_at\nFROM mart.fct_shipments"})
  > 3383 | 100 | 26 | 32 | 81 | 2026-12-13 13:26:31

## Usage
LLM calls: 10, input tokens: 121433, output tokens: 11716, tool calls: 18 (triage 6), wall time: 48.4s.
