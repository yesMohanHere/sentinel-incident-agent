# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality gate 'no_future_event_ts' on raw.scan_events failed (observed 42 future-dated events vs threshold 0) in the 12:15 shipment_marts run, and raw.scan_events now holds 110 events with event_ts after the investigation clock (max 21:23:00Z), which have propagated into mart.fct_shipments. |
| **Why** | Commit e12688e in ingestion/scan_ingestor/parser.py changed parse_ts to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the sender's UTC offset; TrackHub timestamps with non-UTC offsets are therefore stored shifted by that offset, producing future-dated (and past-dated) event_ts values in raw.scan_events. |
| **What to change** | Code change: Fix parse_ts in ingestion/scan_ingestor/parser.py so it keeps the sender's UTC offset and only assumes UTC for naive timestamps, redeploy scan-ingestor, then re-derive the 253 scan events ingested since 11:41:00Z and rebuild the shipment marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Fix parse_ts in ingestion/scan_ingestor/parser.py so it keeps the sender's UTC offset and only assumes UTC for naive timestamps, redeploy scan-ingestor, then re-derive the 253 scan events ingested since 11:41:00Z and rebuild the shipment marts. [E10] [E12] [E18]

Why this fixes it: Commit e12688e truncated the ISO-8601 string to 19 characters and stamped it as UTC, discarding the offset; every scan event ingested since the deploy is shifted by a whole timezone offset (127 forward, 126 backward, clustered at +/-5.5, 6 and 8 hours). Restoring offset-aware conversion while keeping the naive-timestamp tolerance removes the cause of the wrong event_ts values; the already-written rows must then be re-derived from the source and the marts rebuilt, because the DQ gate did not block publishing.

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/ingestion/scan_ingestor/parser.py
+++ b/ingestion/scan_ingestor/parser.py
@@ -5,7 +5,10 @@
 
 def parse_ts(value: str) -> str:
     # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
-    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
+    dt = datetime.fromisoformat(value)
+    if dt.tzinfo is None:
+        dt = dt.replace(tzinfo=timezone.utc)
+    return dt.astimezone(timezone.utc).isoformat()
 
 
 def parse_event(raw: dict) -> bytes:
````

- `ingestion/scan_ingestor/parser.py`: Keep the purpose of e12688e (tolerate naive timestamps from the TrackHub sandbox) but stop discarding the offset: convert offset-bearing values to UTC and only assume UTC when tzinfo is absent. Uses only calls the file already imports.

Confirm first:

- [ ] Confirm the TrackHub API can re-supply occurred_at for the 253 event_ids ingested since 2026-12-13 11:41:00Z; if it cannot, the repair becomes a vendor escalation.
- [ ] Confirm the deployed scan-ingestor revision is still scan-ingestor-00042-pex and no other change has touched parser.py since commit e12688e.

### Steps for the engineer

1. Review the parser.py edit and confirm the naive-timestamp case still yields a UTC-stamped value (e.g. 2026-12-15T06:12:00 -> 2026-12-15T06:12:00+00:00) and an offset value converts (2026-12-15T06:12:00+05:30 -> 2026-12-15T00:42:00+00:00).
2. Deploy scan-ingestor with the fix as a new revision; if the release cannot go out within minutes, shift traffic back to the previous revision to stop new bad rows (it handles offset-bearing timestamps correctly).
3. Confirm the bleeding stopped: rows in raw.scan_events with ingest_ts after the new revision's deploy must have event_ts <= ingest_ts + 5 minutes and the event_ts - ingest_ts histogram must collapse toward zero.
4. Repair the rows written by the buggy revision: the affected set is raw.scan_events with ingest_ts >= 2026-12-13 11:41:00 (253 rows, last ingest 13:29:22Z). Re-fetch occurred_at for those event_ids from the TrackHub API and either re-publish them through the fixed ingestor (stg_scans dedups by event_id taking the latest ingest_ts, so corrected rows supersede the bad ones) or update event_ts in place for exactly those event_ids; check the count is 253 before and after.
5. Trigger one shipment_marts run so stg_scans, mart.fct_shipments, mart.delivery_kpis and ops.dq_results are rebuilt from the corrected raw rows (the DAG is CREATE OR REPLACE end to end).
6. Verify: mart.fct_shipments has zero rows with last_scan_ts, first_scan_ts or delivered_ts after the investigation clock, and ops.dq_results shows no_future_event_ts observed = 0.

### Impact of the change

New scan events stop being written with shifted event_ts, and the 253 already-corrupted rows plus the marts derived from them are corrected. Until this lands, every scan event ingested since 11:41:00Z keeps a wrong timestamp and mart.fct_shipments keeps showing future-dated scan and delivery timestamps for roughly 100 shipments, with on_time flags wrong for those shipments.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-publishing the corrected events creates duplicate event_id values in raw.scan_events within 24h, so the unique_event_id check fires. | high | Expected and harmless for the marts because stg_scans dedups by event_id on latest ingest_ts; tell the on-call so it is not chased as a new incident. |
| The TrackHub API cannot replay the 11:41:00Z-to-deploy window, so the original occurred_at values cannot be recovered from source. | medium | Check replay availability before starting the repair; if unavailable, escalate to the vendor for the 253 events rather than guessing offsets. |
| The in-place update touches rows outside the affected set or misses some, leaving mixed correct and shifted timestamps. | low | Scope strictly to ingest_ts >= 2026-12-13 11:41:00 and the re-fetched event_ids, and assert the row count is 253 before and after. |
| The rebuilt marts change shipment counts or KPI values materially, indicating the re-fetched values do not line up with the stored event_ids. | low | Compare row_count_fct against its 30% band and on_time_rate against the 0.885-0.889 baseline before publishing; hold the run if they drift. |

### How to validate it

| Check | Expected |
|---|---|
| After the new revision is live, query raw.scan_events for rows with ingest_ts after the deploy and count those with event_ts > ingest_ts + 5 minutes. | 0 rows; the event_ts - ingest_ts offset histogram collapses toward zero instead of the +/-5.5, 6 and 8 hour buckets. |
| After the repair and the shipment_marts rebuild, count mart.fct_shipments rows with last_scan_ts, first_scan_ts or delivered_ts after the investigation clock. | 0 rows for each of the three columns (previously 100, 32 and 26). |
| Read ops.dq_results for the latest shipment_marts run. | no_future_event_ts observed = 0 against threshold 0.0. |
| Compare mart.delivery_kpis on_time_rate and mart.fct_shipments row count with the pre-incident baseline. | on_time_rate within the 0.885-0.889 baseline and row_count_fct within 30% of the 7-day median. |

### Rollback

Revert the parser.py change and redeploy the previous scan-ingestor revision; the repair step is reversible by re-running the same re-fetch/update for the same event_ids from source.

Roll back when: New post-fix rows in raw.scan_events still show event_ts > ingest_ts + 5 minutes (the source sends something other than ISO-8601 with offset), or the rebuilt mart.fct_shipments row count drifts outside the 30% band, meaning the re-fetched values do not match the stored event_ids.

### Alternatives not chosen

- Roll back scan-ingestor to the previous revision and leave the parser as it was.: It stops new bad rows but drops the naive-timestamp tolerance the commit was added for, so TrackHub sandbox events would be misread; the fix keeps that purpose and corrects the mistake.
- Only rebuild the marts without fixing the parser.: The buggy revision is still live and bad rows keep landing (last ingest 13:29:22Z), so the marts would be corrupted again on the next hourly run.
- Raise the no_future_event_ts threshold or add retries to the DQ check.: That hides the symptom; the timestamps in raw.scan_events and mart.fct_shipments would still be wrong.

### Later

- Code change: Make the DQ gate blocking: dq_checks currently ends success and publish_kpis runs anyway, so a failed check cannot stop publication. Reconcile sql/dq_checks.sql (comments only at HEAD) with the deployed check definitions first.
- Code change: Add a unit test for parse_ts covering an offset value (2026-12-15T06:12:00+05:30) and a naive value, so this regression is caught before deploy.
- Code change: Add a guard in the ingestor that rejects or quarantines events whose event_ts is far ahead of ingest time, instead of publishing them to raw.scan_events.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Commit e12688e in ingestion/scan_ingestor/parser.py changed parse_ts to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the sender's UTC offset; TrackHub timestamps with non-UTC offsets are therefore stored shifted by that offset, producing future-dated (and past-dated) event_ts values in raw.scan_events. [E10] [E6] [E8]

**Trigger:** Deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z (commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox')

**Failure observed directly:** [E10] [E12] [E18]

## Detection
A real code defect in the scan-ingestor parser deployed at 11:40:00Z is corrupting event_ts for every scan event ingested since 11:41:12Z, the DQ check fired on the future-dated subset, and the wrong timestamps have already been published into tier-1 marts with no recovery or rollback. [E10] [E4] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The buggy scan-ingestor revision is still live and bad rows are still landing (last ingest 13:29:22Z), the DQ gate did not block publishing, and mart.fct_shipments already carries future-dated scan and delivery timestamps. [E11] [E14] [E17]

## Impact
Every scan event ingested since 11:41:12Z (253 rows by 13:29:22Z) has a wrong event_ts: 127 shifted into the future (110 still ahead of now, up to 21:23:00Z) and 126 pushed hours into the past, because the sender's UTC offset is discarded. The DQ gate is non-blocking, so the 12:15 run published anyway: mart.fct_shipments now shows 100 shipments with future last_scan_ts, 32 future first_scan_ts and 26 future delivered_ts, and mart.delivery_kpis was recomputed from it. Aggregate KPIs moved only slightly (on_time_rate 0.8883 vs 0.885-0.889 baseline), but shipment-level timestamps and on_time flags are wrong for approx. 100+ shipments and the corruption continues until the parser is fixed and the affected rows are re-derived. [E12] [E14] [E18]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 marts are wrong and already published: mart.fct_shipments has 100 shipments with future last_scan_ts, 32 future first_scan_ts and 26 future delivered_ts, and mart.delivery_kpis was recomputed at 13:28:48Z from that data; the DQ gate did not block publishing and corrupted rows are still arriving, so the wrong data is customer/report-facing and ongoing. [E14] [E20] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | ETA API TLS certificate expiry notice (20 days, auto-renewing, P4) has no causal link to timestamp parsing in scan-ingestor; it only shares upstream components. |

## Causal chain
1. Commit e12688e changes parse_ts to drop the ISO-8601 offset and label wall-clock time as UTC, and scan-ingestor revision scan-ingestor-00042-pex is deployed at 11:40:00Z. (2026-12-13T11:40:00Z) [E10] [E6]
2. From 11:41:12Z onward, scan events with non-UTC offsets are written to raw.scan_events with event_ts shifted by the discarded offset: 127 rows ahead of ingest_ts and 126 hours behind, clustered at exactly +/-5.5, 6 and 8 hours. (2026-12-13T11:41:12Z) [E11] [E18]
3. The 12:15 shipment_marts run's dq_checks task evaluates no_future_event_ts on raw.scan_events and fails with observed=42.0 against threshold=0.0, raising ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E1]
4. The DQ gate does not block the run: dq_checks ends success and publish_kpis succeeds, so the corrupted timestamps reach mart.fct_shipments (100 future last_scan_ts, 32 future first_scan_ts, 26 future delivered_ts) and mart.delivery_kpis. (2026-12-13T12:28:54Z) [E17] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' authored, changing parse_ts to strip the UTC offset. | E8 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed. | E6 |
| 2026-12-13T11:41:12Z | First shifted event_ts row ingested into raw.scan_events; before this point no row had event_ts after ingest_ts. | E11 |
| 2026-12-13T12:28:16Z | dq_checks task of run scheduled__2026-12-13T12:15:00Z logs no_future_event_ts FAILED observed=42.0 threshold=0.0. | E4 |
| 2026-12-13T12:28:54Z | publish_kpis succeeds despite the failed DQ gate, publishing the corrupted timestamps. | E17 |
| 2026-12-13T12:29:16Z | Alert ALR-12131229-370 fires on ops.dq_results. | E1 |
| 2026-12-13T13:29:22Z | Last corrupted row ingested; 110 future-dated rows still present at the investigation clock. | E11 |

## Hypotheses considered
- **SUPPORTED**: The 11:40 scan-ingestor deploy (commit e12688e) changed timestamp parsing so the sender's UTC offset is discarded, shifting event_ts and causing the no_future_event_ts DQ failure.. The diff replaces offset-aware conversion with value[:19] stamped as UTC; the first shifted row lands one minute after the deploy, and post-deploy offsets cluster at exactly +/-5.5, 6 and 8 hours while pre-deploy rows show zero anomalies. [E10] [E12] [E18]
- **REFUTED**: TrackHub source sent genuinely wrong or future event timestamps (source data quality).. Before the deploy 1,390 rows had zero event_ts after ingest_ts and zero future values; the anomaly begins exactly at the deploy and the offsets match the sender's documented ISO-8601 offsets that the new parser discards. [E12] [E10]
- **REFUTED**: TrackHub changed the structure or semantics of the feed (schema contract change).. No structural change is visible: raw.scan_events columns and payload_version are unchanged and the only change near the onset is our own parser commit; the values are shifted by whole timezone offsets, not reshaped. [E13] [E8]
- **REFUTED**: False alarm: the DQ failure is a monitoring artefact or the bad rows were contained with no lasting impact.. The corrupted rows are still arriving and have already been published into mart.fct_shipments and mart.delivery_kpis because the DQ gate did not block the run. [E14] [E17]

## Confidence and gaps
The mechanism is directly observed: the diff shows the offset being stripped, the first shifted row follows the deploy by one minute, pre-deploy rows are clean, and the post-deploy offset histogram matches whole timezone offsets. Downstream contamination is measured in mart.fct_shipments.

Playbooks used: application_code_defect, data_quality_source, schema_contract, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-13T12:29:16Z"
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
  > 2026-12-13T11:40:00Z [deploy] cloudrun/scan-ingestor by cloudbuild@nw-data-prod: Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E8** (repo_log {'since': '2026-12-11T00:00:00Z', 'limit': 15})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
  > Date: 2026-12-13T08:40:00+00:00
  > ingestion/scan_ingestor/parser.py | 2 +-
- **E10** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
- **E11** (query_warehouse {'sql': "SELECT COUNT(*) AS future_rows, MIN(event_ts) AS min_future, MAX(event_ts) AS max_future, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'"})
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12 | 2026-12-13 13:29:22
- **E12** (query_warehouse {'sql': "SELECT CASE WHEN ingest_ts >= TIMESTAMP '2026-12-13 11:41:00' THEN 'after_deploy' ELSE 'before_deploy' END AS phase,\n  COUNT(*) AS rows,\n  COUNT(*) FILTER (WHERE event_ts > ingest_ts + INTERVAL 5 MINUTE) AS event_after_ingest,\n  COUNT(*) FILTER (WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_vs_now,\n  COUNT(*) FILTER (WHERE event_ts < ingest_ts - INTERVAL 24 HOUR) AS older_than_24h,\n  ROUND(AVG(EXTRACT(EPOCH FROM (ingest_ts - event_ts))/3600.0),2) AS avg_lag_h,\n  MIN(ingest_ts) AS min_ingest, MAX(ingest_ts) AS max_ingest\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00'\nGROUP BY 1 ORDER BY 1"})
  > after_deploy | 253 | 127 | 110 | 0 | 0.91 | 2026-12-13 11:41:00 | 2026-12-13 13:29:22
  > before_deploy | 1390 | 0 | 0 | 0 | 0.08 | 2026-12-13 00:00:08 | 2026-12-13 11:38:59
- **E13** (query_warehouse {'sql': 'SHOW ALL TABLES'})
  > raw | scan_events | ['event_id', 'tracking_id', 'event_type', 'event_ts', 'facility', 'ingest_ts', 'payload_version']
- **E14** (query_warehouse {'sql': "SELECT COUNT(*) AS shipments,\n COUNT(*) FILTER (WHERE last_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_last_scan,\n COUNT(*) FILTER (WHERE first_scan_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_first_scan,\n COUNT(*) FILTER (WHERE delivered_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_delivered,\n MAX(updated_at) AS max_updated_at\nFROM mart.fct_shipments"})
  > 3383 | 100 | 32 | 26 | 2026-12-13 13:26:31
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T12:00:00Z', 'limit': 20})
  > start=2026-12-13T12:28:23Z | end=2026-12-13T12:28:54Z | dag_id=shipment_marts | task_id=publish_kpis
- **E18** (query_warehouse {'sql': "SELECT ROUND((EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600.0)*2)/2 AS offset_bucket_h, COUNT(*) AS rows\nFROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 11:41:00'\nGROUP BY 1 ORDER BY 1"})
  > -8.0 | 28
-6.0 | 47
-5.0 | 51
1.0 | 46
5.5 | 57
8.0 | 24
- **E20** (query_warehouse {'sql': 'SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours, computed_at FROM mart.delivery_kpis ORDER BY kpi_hour DESC LIMIT 8'})
  > 2026-12-13 13:00:00 | 3374 | 2257 | 0.8883 | 27.78 | 2026-12-13 13:28:48

## Usage
LLM calls: 16, input tokens: 203467, output tokens: 22985, tool calls: 25 (triage 7), wall time: 90.1s.
