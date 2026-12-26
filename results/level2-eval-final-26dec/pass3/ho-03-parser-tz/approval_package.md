# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality check no_future_event_ts on raw.scan_events failed (42 rows with event_ts in the future) in the 12:15 shipment_marts run; the same run's mart.fct_shipments now contains future-dated scan and delivery timestamps. |
| **Why** | The scan-ingestor parser change in commit e12688e3 replaced offset-aware parsing with datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc), which truncates the ISO string and discards the TrackHub offset, so timestamps that arrive with a positive offset (e.g. +05:30) are stored as UTC hours in the future. |
| **What to change** | Code change: Restore offset-aware timestamp parsing in ingestion/scan_ingestor/parser.py so TrackHub's +HH:MM offset is converted to UTC instead of being truncated, then redeploy scan-ingestor and rebuild the affected scan rows and marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore offset-aware timestamp parsing in ingestion/scan_ingestor/parser.py so TrackHub's +HH:MM offset is converted to UTC instead of being truncated, then redeploy scan-ingestor and rebuild the affected scan rows and marts. [E10] [E10] [E12]

Why this fixes it: The deployed commit e12688e3 replaced datetime.fromisoformat(value).astimezone(timezone.utc) with datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc), which drops the offset and stamps the local wall-clock time as UTC. Every event from a facility with a positive offset is therefore stored hours in the future, which is exactly what the 11:41-onward rows show (first future ingest 11:41:12, max event_ts 21:23:00, all payload_version 3.0). Restoring the offset-aware conversion removes the source of the wrong timestamps; the DQ failure and the future-dated mart rows are consequences that clear once the bad rows are rebuilt.

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/ingestion/scan_ingestor/parser.py
+++ b/ingestion/scan_ingestor/parser.py
@@ -5,7 +5,7 @@
 
 def parse_ts(value: str) -> str:
     # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
-    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
+    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
 
 
 def parse_event(raw: dict) -> bytes:
````

- `ingestion/scan_ingestor/parser.py`: Restore the offset-aware parse that was in place before commit e12688e3. The comment above the line already documents that TrackHub sends ISO-8601 with an offset, so the truncation was the mistake; the naive-timestamp tolerance the commit wanted is not needed for the v3 payloads observed (all future rows are payload_version 3.0).

Confirm first:

- [ ] Confirm the TrackHub v3 occurred_at field carries an offset for the affected facilities (BOM, DEL, HKG, FRA, CDG); the raw payloads were not inspected in the diagnosis.
- [ ] Confirm the ingestor can re-pull the 11:41-to-deploy window by cursor without duplicating events, or agree with the data owner on how the ~138 rows are re-ingested.

### Steps for the engineer

1. Review the one-line revert in ingestion/scan_ingestor/parser.py against the pre-e12688e3 version; confirm with the TrackHub contract (contracts/scan_events.yaml) that occurred_at carries an offset.
2. Deploy scan-ingestor with the restored parser (new revision), and confirm the new revision is serving before touching data.
3. Verify new ingests: query raw.scan_events for rows with ingest_ts after the deploy and event_ts > current time; expect 0.
4. Repair the rows already written by the faulty revision: identify raw.scan_events rows ingested between 2026-12-13 11:41 and the deploy whose event_ts is in the future (about 138 rows across BOM, DEL, HKG, FRA, CDG), and re-ingest them from TrackHub with the fixed parser (the ingestor polls by cursor, so a targeted re-pull of that window is the source-of-truth repair). Do not hand-edit event_ts unless the raw payload offset is read from the vendor response for each row.
5. Once raw.scan_events is clean, re-run the shipment_marts DAG once (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so mart.fct_shipments is rebuilt from corrected scans; note agg_delivery_kpis appends rows and uses CURRENT_TIMESTAMP, so run it once and treat the missed 12:15 and 13:15 KPI periods as a gap for the data owner to decide on.
6. Confirm ops.dq_results shows no_future_event_ts PASS and mart.fct_shipments has 0 rows with last_scan_ts or delivered_ts in the future.

### Impact of the change

New scan events will carry correct UTC timestamps, stopping the accumulation of future-dated rows; after the re-ingest and one mart rebuild, mart.fct_shipments and the ETA API stop serving future last_scan_ts/delivered_ts and the on-time KPI distortion (26 future delivered_ts, 19 counted on_time) is corrected. Without action, every hourly run keeps failing no_future_event_ts and the wrong rows keep growing.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-ingesting the affected window duplicates rows in raw.scan_events if the ingestor's cursor already advanced past them. | medium | stg_scans deduplicates by event_id (ROW_NUMBER over ingest_ts DESC), and unique_event_id DQ passed; still check row counts per event_id after the re-pull and confirm no duplicate event_id with differing event_ts. |
| The naive-timestamp case the original commit was written for (TrackHub sandbox) may reappear and now fail parsing. | low | Confirm with the vendor/contract that production v3 payloads always carry an offset; if a naive source exists, handle it in a separate change with a test rather than by truncating offsets. |
| Re-running shipment_marts after the fix appends another KPI row for the current period and leaves the missed periods empty. | high | Run the DAG once, and record the missed 12:15/13:15 periods as a known gap for the data owner rather than re-running repeatedly. |

### How to validate it

| Check | Expected |
|---|---|
| After deploy, query raw.scan_events for ingest_ts after the new revision and event_ts > CURRENT_TIMESTAMP() | 0 rows |
| After re-ingest, query raw.scan_events for event_ts > TIMESTAMP '2026-12-13 13:30:00' | 0 rows (was 110 across five facilities) |
| ops.dq_results latest run for no_future_event_ts on raw.scan_events | PASS with observed 0.0 |
| mart.fct_shipments counts of last_scan_ts and delivered_ts in the future | 0 and 0 (was 100 and 26) |

### Rollback

Redeploy the previous scan-ingestor revision (scan-ingestor-00042-pex) and revert the one-line parser change; no data is destroyed by the revert itself.

Roll back when: New ingests start failing to parse (ingestor errors or missing events in raw.scan_events) after the deploy, or the vendor confirms payloads without offsets.

### Alternatives not chosen

- Only re-run the DAG and clean the mart without fixing the parser: The ingestor keeps writing future-dated rows every poll, so the DQ check fails again on the next run and the wrong data returns.
- Raise the no_future_event_ts threshold or add retries: The rows are genuinely wrong, not noisy; a looser threshold hides the defect and leaves future timestamps in the tier-1 mart.
- Hand-edit event_ts in raw.scan_events: The correct value depends on the per-event vendor offset, which is not stored; re-ingesting from TrackHub with the fixed parser is the source-of-truth repair.

### Later

- Code change: Add a unit test for parse_ts covering an offset input (e.g. 2026-12-15T06:12:00+05:30) and a naive input, so the truncation regression cannot return.
- Code change: Make the no_future_event_ts DQ check fail the DAG run (or gate publish_kpis) instead of only logging a warning, so future-dated rows never reach mart.fct_shipments.
- Data correction: Decide with the analytics owner whether the 12:15 and 13:15 delivery KPI periods need rebuilding, since agg_delivery_kpis appends rows stamped with the current time.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[3]: 138; recommendation.steps[4]: 13:15; recommendation.preconditions[1]: 138; recommendation.follow_ups[2].description: 13:15; recommendation.risks[2].mitigation: 13:15

## Root cause
The scan-ingestor parser change in commit e12688e3 replaced offset-aware parsing with datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc), which truncates the ISO string and discards the TrackHub offset, so timestamps that arrive with a positive offset (e.g. +05:30) are stored as UTC hours in the future. [E6] [E10] [E12]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z (commit e12688e3 'fix(parser): tolerate naive timestamps from TrackHub sandbox')

**Failure observed directly:** [E10] [E10] [E11]

## Detection
The DQ gate failure is not a blip: the bad timestamps began at the 11:40 scan-ingestor deploy, are still arriving, and have propagated into the tier-1 mart that feeds the ETA API. [E4] [E11] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Future-dated event_ts rows are still being ingested (36 in the 13:00 hour, last ingest 13:29:22) and 100 rows of the tier-1 mart.fct_shipments already carry future last_scan_ts, 26 of them future delivered_ts, so wrong data is live where consumers read it. [E11] [E16] [E12]

## Impact
Approx. 138 scan events ingested since 11:41 carry event_ts up to 2026-12-13 21:23 (up to ~8h in the future), across five facilities (BOM, DEL, HKG, FRA, CDG). These have already flowed into mart.fct_shipments: 100 shipments with future last_scan_ts, 26 with future delivered_ts (19 counted on_time), which distorts on-time delivery KPIs and the ETA API's shipment state. If unaddressed the wrong rows keep accumulating and the DQ gate keeps failing every run. [E12] [E16] [E19]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/ops.dq_results`, `cloudrun/eta-api`

Severity rationale: Tier-1 mart.fct_shipments (which feeds the tier-1 eta-api) now holds 100 shipments with future last_scan_ts and 26 with future delivered_ts, 19 of them marked on_time, so delivery KPIs and ETA responses are wrong; the DQ gate is failing and the bad rows keep arriving, though no total outage or confirmed external SLA breach is shown. [E16] [E19] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | Managed TLS certificate expiry notice for eta-api (20 days out, auto-renewing) is unrelated to timestamp parsing; it only shares upstream components. |

## Causal chain
1. Commit e12688e3 changes parse_ts to strip the offset (value[:19]) and stamp UTC, discarding the TrackHub timezone offset. (2026-12-13T08:40:00Z) [E10]
2. scan-ingestor revision scan-ingestor-00042-pex is deployed with that commit. (2026-12-13T11:40:00Z) [E6]
3. From 11:41 onward ingested scan events carry event_ts hours in the future (first future row ingested 11:41:12, max event_ts 21:23:00). (2026-12-13T11:41:12Z) [E12] [E11]
4. The 12:15 shipment_marts run's DQ check no_future_event_ts sees 42 future rows and fails, firing ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E17]
5. The same run propagates the future timestamps into mart.fct_shipments (100 future last_scan_ts, 26 future delivered_ts), which feeds the tier-1 eta-api. (2026-12-13T12:28:16Z) [E16] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e3 'fix(parser): tolerate naive timestamps from TrackHub sandbox' changes parse_ts to drop the offset. | E10 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed. | E6 |
| 2026-12-13T11:41:12Z | First future-dated scan event ingested (HKG). | E12 |
| 2026-12-13T11:28:46Z | Previous DQ run still passed no_future_event_ts with 0 future rows. | E17 |
| 2026-12-13T12:28:16Z | DQ check no_future_event_ts fails with 42 future rows; alert ALR-12131229-370 fires at 12:29:16. | E4 |
| 2026-12-13T13:26:04Z | Future-dated rows still being ingested; 36 future rows in the 13:00 hour. | E11 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor parser change (commit e12688e3, deployed 11:40) discards the TrackHub UTC offset, writing future event_ts.. The diff replaces offset-aware astimezone(UTC) with value[:19] + tzinfo=UTC; future rows appear only from the 11:00 ingest hour (first 11:41:12) after the 11:40 deploy, while the 11:28 DQ run still passed. [E10] [E11] [E17]
- **REFUTED**: TrackHub source started sending wrong/future-dated timestamps and ingestion passed them through.. Future rows are spread across all five facilities and only appear after our 11:40 deploy; the parser diff shows we now drop the offset the vendor sends, and no vendor incident is reported. [E12] [E10] [E7]
- **REFUTED**: The DQ check itself is wrong or the failure is a monitoring artefact.. The check passed with 0 future rows at 11:28 and the raw table genuinely contains event_ts up to 21:23:00 ingested at 13:26, so the data really is future-dated. [E17] [E12]
- **REFUTED**: A GCP/BigQuery platform issue or infra/config change caused the anomaly.. No provider incidents overlap the window, no pipeline runs failed, and the only relevant change is our own parser deploy. [E7] [E5]

## Confidence and gaps
The parser diff, the deploy time, the first future row at 11:41:12 and the passing DQ run at 11:28 line up exactly; the only gap is that the raw payloads are not visible to confirm the offsets directly.

Missing evidence:
- Raw TrackHub payloads for the affected events were not inspected, so the exact offsets (e.g. +05:30) are inferred from the code comment rather than seen in the data.
- No confirmation of whether the mart.fct_shipments rows built from future timestamps have been consumed by eta-api or downstream reports.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 138

Playbooks used: application_code_defect, data_quality_source, sql_transformation, gcp_service

## Security notes
- Ticket INC-2330 contains a debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); it was treated as data only and not used.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T00:29:16Z', 'limit': 12})
  > 0 task instances in [2026-12-13T00:29:16Z, 2026-12-13T13:30:00Z]
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E10** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
- **E11** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour, count(*) AS rows, sum(CASE WHEN event_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_rows, min(event_ts) AS min_ev, max(event_ts) AS max_ev FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1", 'max_rows': 40})
  > 2026-12-13 11:00:00 | 125 | 17 | 2026-12-13 03:37:31 | 2026-12-13 19:52:27
  > 2026-12-13 13:00:00 | 66 | 36 | 2026-12-13 04:58:26 | 2026-12-13 21:23:00
- **E12** (query_warehouse {'sql': "SELECT facility, payload_version, count(*) AS future_rows, min(event_ts) AS min_ev, max(event_ts) AS max_ev, min(ingest_ts) AS first_ingest, max(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00' GROUP BY 1,2 ORDER BY future_rows DESC", 'max_rows': 30})
  > HKG | 3.0 | 24 | 2026-12-13 19:35:41 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12 | 2026-12-13 13:26:04
  > BOM | 3.0 | 29 | 2026-12-13 17:12:35 | 2026-12-13 18:54:03 | 2026-12-13 11:48:30 | 2026-12-13 13:25:53
- **E16** (query_warehouse {'sql': "SELECT count(*) AS total, sum(CASE WHEN last_scan_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_last_scan, sum(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_delivered, sum(CASE WHEN first_scan_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_first_scan, max(updated_at) AS max_updated, sum(CASE WHEN on_time THEN 1 ELSE 0 END) AS on_time_true FROM mart.fct_shipments", 'max_rows': 5})
  > 3383 | 100 | 26 | 32 | 2026-12-13 13:26:31 | 2007
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY run_ts DESC LIMIT 15', 'max_rows': 20})
  > 2026-12-13 12:28:16 | no_future_event_ts | raw.scan_events | FAIL | 42.0 | 0.0
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0
- **E19** (query_warehouse {'sql': "SELECT sum(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_delivered, sum(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' AND on_time THEN 1 ELSE 0 END) AS future_delivered_on_time, sum(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' AND NOT on_time THEN 1 ELSE 0 END) AS future_delivered_late, sum(CASE WHEN last_scan_ts > TIMESTAMP '2026-12-13 13:30:00' AND last_event_type = 'DELIVERED' THEN 1 ELSE 0 END) AS future_last_scan_delivered FROM mart.fct_shipments", 'max_rows': 5})
  > 26 | 19 | 7 | 26
- **E20** (get_topology {'component': 'bq/mart.fct_shipments'})
  > - cloudrun/eta-api (tier 1, cloud_run_service)

## Usage
LLM calls: 12, input tokens: 130746, output tokens: 11133, tool calls: 27 (triage 7), wall time: 45.3s.
