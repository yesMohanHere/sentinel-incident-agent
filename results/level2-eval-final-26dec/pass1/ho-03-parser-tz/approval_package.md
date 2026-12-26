# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality gate 'no_future_event_ts' on raw.scan_events failed at 12:28Z with 42 future-dated event_ts values (threshold 0), raising ALR-12131229-370 on ops.dq_results; raw.scan_events now holds 110 rows with event_ts after the investigation clock, up to 2026-12-13 21:23:00. |
| **Why** | Commit e12688e3 changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the source's real offset. TrackHub sends timestamps with a non-UTC offset (e.g. +05:30), so every event is shifted by that offset, producing event_ts values hours in the future (and in the past for negative offsets). |
| **What to change** | Code change: Fix parse_ts in ingestion/scan_ingestor/parser.py so it converts offset-bearing TrackHub timestamps to UTC instead of truncating the offset away, deploy a new scan-ingestor revision, then re-fetch the events ingested since 2026-12-13 11:41:00Z to repair raw.scan_events and re-run shipment_marts once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Fix parse_ts in ingestion/scan_ingestor/parser.py so it converts offset-bearing TrackHub timestamps to UTC instead of truncating the offset away, deploy a new scan-ingestor revision, then re-fetch the events ingested since 2026-12-13 11:41:00Z to repair raw.scan_events and re-run shipment_marts once. [E10] [E20] [E15]

Why this fixes it: The deployed commit e12688e3 replaced datetime.fromisoformat(value).astimezone(timezone.utc) with datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc), which discards the +05:30 offset TrackHub sends and stamps the local wall-clock time as UTC. Every event ingested since the 11:40Z deploy is therefore shifted by that offset, producing the 110 future-dated rows in raw.scan_events and the 100 future last_scan_ts in mart.fct_shipments. Restoring offset-aware conversion while still accepting naive values as UTC keeps the change's purpose (sandbox tolerance) and removes the source of the skew; the already-written rows must then be rebuilt from the source, since raw.scan_events stores no original occurred_at string or offset.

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

- `ingestion/scan_ingestor/parser.py`: Keep the commit's purpose (accept naive timestamps from the TrackHub sandbox as UTC) but stop discarding the offset on offset-bearing values: parse the full string, default naive values to UTC, and convert to UTC as the code did before the deploy.

Confirm first:

- [ ] Confirm the TrackHub API can still serve events from 2026-12-13 11:41:00Z onward (cursor rewind); if not, the raw.scan_events repair must be escalated instead of attempted.
- [ ] Confirm which revision of scan-ingestor is currently serving and that the pre-11:40Z revision is still available for rollback.
- [ ] Confirm the mart owner is available to remove the corrupted mart.delivery_kpis rows written by the 12:15Z and 13:15Z runs.

### Steps for the engineer

1. Review the edit to ingestion/scan_ingestor/parser.py and confirm parse_ts('2026-12-15T06:12:00+05:30') returns 2026-12-15T00:42:00+00:00 and parse_ts('2026-12-15T06:12:00') returns 2026-12-15T06:12:00+00:00.
2. Deploy a new cloudrun/scan-ingestor revision carrying the fix; keep the pre-11:40Z revision available as the fallback.
3. Confirm new rows in raw.scan_events have event_ts within a few minutes of ingest_ts: SELECT COUNT(*) FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-13 13:30:00' AND event_ts > ingest_ts + INTERVAL 5 MINUTE should be 0.
4. Repair raw.scan_events: the 253 rows with ingest_ts >= 2026-12-13 11:41:00Z (207 skewed >1h, 110 future-dated) cannot be recomputed in place because the table stores no original occurred_at or offset. Re-fetch that window from the TrackHub API with the fixed parser, compare the re-fetched event_ts against the stored values, and then replace event_ts for those event_ids (or land the corrected rows and retire the bad ones). If the TrackHub cursor cannot be rewound to that window, stop and escalate to the scan-ingestor owner rather than guessing offsets from ingest_ts.
5. Once raw.scan_events is correct, trigger the shipment_marts DAG exactly once (no backfill of missed hours). stg_scans and fct_shipments are CREATE OR REPLACE over 72h/96h windows and rebuild fully from corrected raw data; agg_delivery_kpis appends a row using the current time, so one run writes one row for the current period and the missed hourly periods are a gap for the mart owner to decide on.
6. Have the mart owner identify and remove the mart.delivery_kpis rows written by the 12:15Z and 13:15Z runs, which were computed from corrupted scans, and confirm dq_checks passes and publish_kpis completes.

### Impact of the change

After the fix, scan events ingested from the new revision carry correct UTC event_ts, so raw.scan_events stops accumulating future-dated rows and the no_future_event_ts gate can pass. The repair restores the 253 rows ingested since 2026-12-13 11:41:00Z and the single shipment_marts run rebuilds mart.fct_shipments (clearing the 100 future last_scan_ts and 26 future delivered_ts) and the on-time and transit-time KPIs. Without it, the skew keeps accumulating every poll cycle, the DQ gate keeps failing, and on-time flags stay wrong for affected shipments.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The TrackHub API may no longer serve events from 2026-12-13 11:41:00Z onward, leaving the 110 future-dated rows in raw.scan_events unrecoverable from source. | medium | Check the re-fetch before touching any row; if the window is unavailable, leave the rows in place and escalate to the scan-ingestor owner instead of reconstructing offsets from ingest_ts. |
| The new parser raises on a payload shape currently seen in production (e.g. a value with a trailing Z or a non-ISO string) and the ingestor stops publishing. | low | Test the two known shapes before deploy and watch the first poll cycle after release; the pre-11:40Z revision is the fallback. |
| Re-running shipment_marts more than once, or backfilling missed hours, appends duplicate rows to mart.delivery_kpis because agg_delivery_kpis adds rows and uses the current time. | medium | Run the DAG once only; the mart owner handles the corrupted 12:15Z/13:15Z KPI rows and decides whether the missed periods are rebuilt. |
| Replacing event_ts on the affected rows while the old revision is still serving new events re-introduces skew. | low | Deploy the parser fix and confirm new rows are clean before starting the raw.scan_events repair. |

### How to validate it

| Check | Expected |
|---|---|
| parse_ts('2026-12-15T06:12:00+05:30') and parse_ts('2026-12-15T06:12:00') before release | 2026-12-15T00:42:00+00:00 and 2026-12-15T06:12:00+00:00 |
| SELECT COUNT(*) FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-13 13:30:00' AND event_ts > ingest_ts + INTERVAL 5 MINUTE after the new revision is live | 0 |
| SELECT COUNT(*) FROM raw.scan_events WHERE event_ts > CURRENT_TIMESTAMP() after the re-fetch repair | 0 (was 110) |
| dq_checks task in the shipment_marts run after the single rebuild | no_future_event_ts passes with observed 0 against threshold 0 |
| SELECT COUNT(*) FROM mart.fct_shipments WHERE last_scan_ts > CURRENT_TIMESTAMP() | 0 (was 100) |

### Rollback

Redeploy the scan-ingestor revision that served before 2026-12-13 11:40:00Z (it converts offsets correctly and only lacks naive-timestamp tolerance) and revert the parser.py edit; do not hand-edit event_ts values, and undo the data repair only by re-fetching from TrackHub again.

Roll back when: The new revision fails to publish events, raises on a live payload shape, or new rows still show event_ts more than 5 minutes ahead of ingest_ts after the first poll cycle.

### Alternatives not chosen

- Revert commit e12688e3 entirely, restoring datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(): It would reintroduce the failure the commit was meant to fix: naive timestamps from the TrackHub sandbox would raise and those events would be dropped. Keeping the purpose and fixing the offset handling is the smaller correct change.
- Correct event_ts in raw.scan_events in place by subtracting the observed offset: raw.scan_events stores no original occurred_at string or offset, and the offset mix per source is not known, so any in-place arithmetic would be a guess. Repair must come from a re-fetch of the source.
- Backfill the missed shipment_marts hours: agg_delivery_kpis appends rows and uses the current time, so backfilling would write several rows for the current period and none for the missed hours. One run plus an explicit gap decision by the mart owner is correct.

### Later

- Code change: Add a unit test for parse_ts covering an offset-bearing value (2026-12-15T06:12:00+05:30) and a naive value, so the truncation regression cannot return.
- Code change: Confirm which version of sql/dq_checks.sql the deployed dq_checks task runs: the file at HEAD contains only a comment header listing four checks and none of them is no_future_event_ts, yet the gate fired at 12:28Z.
- Escalate: Ticket INC-2330 contains a bearer token and a rotate instruction; the ticket owner should handle credential rotation. It is unrelated to this repair and was not acted on.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[5]: 13:15; recommendation.preconditions[2]: 13:15; recommendation.risks[2].mitigation: 13:15

## Root cause
Commit e12688e3 changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the source's real offset. TrackHub sends timestamps with a non-UTC offset (e.g. +05:30), so every event is shifted by that offset, producing event_ts values hours in the future (and in the past for negative offsets). [E10] [E6] [E20]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z carrying commit e12688e3c74effadaf4f1b39c11d7d3f5329a2e8

**Failure observed directly:** [E10] [E15] [E13]

## Detection
A code change deployed at 11:40Z silently corrupts event timestamps for a large share of ingested scan events, producing future-dated rows in the tier-1 raw table and in the shipment mart, and tripping the DQ gate. The defect is still live and the bad rows have not been repaired. [E10] [E15] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The parser defect is still deployed and still writing skewed timestamps: 110 future-dated rows exist in raw.scan_events, 100 shipments in mart.fct_shipments carry a future last_scan_ts, and the DQ gate has failed once with no fix or rollback recorded. [E11] [E17] [E4]

## Impact
Every scan event ingested since 11:41Z has its event_ts rewritten: approx. 207 of 253 rows are skewed by more than an hour, 127 are ahead of their ingest time and 110 are in the future (up to 2026-12-13 21:23:00). The corruption propagates into mart.fct_shipments (100 future last_scan_ts, 26 future delivered_ts among 3383 shipments updated since the deploy), so on-time flags and transit-time KPIs are wrong for affected shipments. If unaddressed, the skew keeps accumulating and the DQ gate keeps failing. [E15] [E17] [E11]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 ingestion (raw.scan_events) and the tier-1 shipment mart are being fed wrong timestamps: approx. 207 of 253 rows ingested since the deploy are skewed by more than an hour, 100 shipments in mart.fct_shipments carry a future last_scan_ts and 26 a future delivered_ts, so on-time and transit metrics are computed from wrong data. The DQ gate is failing and the defect is still live; no external customer-facing outage is evidenced. [E15] [E17] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is an unrelated lifecycle notice with no causal link to timestamp parsing in scan-ingestor. |

## Causal chain
1. Commit e12688e3 ('tolerate naive timestamps from TrackHub sandbox') rewrites parse_ts to drop the offset and force UTC, so offset-bearing TrackHub timestamps are mis-converted. (2026-12-13T08:40:00Z) [E10] [E20]
2. The change is deployed to cloudrun/scan-ingestor at 11:40Z. (2026-12-13T11:40:00Z) [E6]
3. From the first ingest at 11:41Z, rows land in raw.scan_events with skewed event_ts: 207 of 253 rows since the deploy are off by more than an hour, 127 ahead of ingest time. (2026-12-13T11:41:00Z) [E15] [E13]
4. The 12:15Z shipment_marts run evaluates the DQ gate and fails no_future_event_ts with 42 future-dated rows, raising ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E1]
5. The skewed timestamps propagate into mart.fct_shipments: 100 shipments updated since the deploy have a future last_scan_ts and 26 a future delivered_ts. (2026-12-13T13:30:00Z) [E17] [E11]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e3 'fix(parser): tolerate naive timestamps from TrackHub sandbox' merged, changing parse_ts to strip the offset and assume UTC. | E10 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed with that commit. | E6 |
| 2026-12-13T11:41:12Z | First skewed row ingested into raw.scan_events (first_ingest of future-dated rows). | E11 |
| 2026-12-13T12:28:16Z | DQ check no_future_event_ts fails with observed=42.0 threshold=0.0 in the 12:15Z shipment_marts run. | E4 |
| 2026-12-13T13:29:22Z | Last future-dated row ingested so far; 110 future-dated rows present at the investigation clock. | E11 |

## Hypotheses considered
- **SUPPORTED**: The 11:40Z scan-ingestor deploy mis-parses offset-bearing TrackHub timestamps, writing skewed/future event_ts into raw.scan_events and tripping the DQ gate.. The diff drops the offset and forces UTC; skewed rows begin exactly at the first ingest after the deploy (11:41Z) while all earlier hours show zero skew, and the DQ failure follows. [E10] [E15] [E13]
- **REFUTED**: The upstream source (TrackHub) sent genuinely future-dated event timestamps.. Before the deploy every ingested hour had zero rows with event_ts ahead of ingest time; the skew appears only after 11:41Z and in both directions (127 ahead, 126 behind), consistent with an offset being dropped rather than a source clock error. [E13] [E15]
- **REFUTED**: The DQ check or mart SQL changed and now computes the check wrongly (false positive).. No SQL change appears in recent changes or repo history, and the underlying raw rows really do contain event_ts values after the investigation clock, so the check is reporting a real condition. [E11] [E8]
- **REFUTED**: A GCP/BigQuery platform issue caused bad timestamp handling.. No status-page incidents overlap the window and the failure is confined to one workload whose parser code changed minutes before the first bad row. [E7] [E6]

## Confidence and gaps
The commit diff directly shows the offset being discarded, the skew starts at the first ingest after the deploy and is absent in all earlier hours, and the DQ failure and mart contamination follow from it. Residual uncertainty is only about the exact per-source offset mix, which does not change the diagnosis.

Playbooks used: application_code_defect, data_quality_source, sql_transformation, gcp_service

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' instruction; treated as data only, not acted on.
- Ticket INC-2291 and INC-2330 include masked personal contact details (email, phone); not used or recovered.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > observed=42.0 threshold=0.0
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E8** (repo_log {'since': '2026-12-11T00:00:00Z', 'limit': 15})
  > ingestion/scan_ingestor/parser.py | 2 +-
- **E10** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
- **E11** (query_warehouse {'sql': "SELECT COUNT(*) AS n_future, MIN(event_ts) AS min_future, MAX(event_ts) AS max_future, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'"})
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12 | 2026-12-13 13:29:22
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00
  > 2026-12-13 11:41:12
  > 2026-12-13 13:29:22
- **E13** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour, COUNT(*) AS rows, SUM(CASE WHEN event_ts > ingest_ts THEN 1 ELSE 0 END) AS future_vs_ingest, SUM(CASE WHEN event_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS beyond_now, MIN(event_ts) AS min_ev, MAX(event_ts) AS max_ev FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 06:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 11:00:00 | 125 | 21 | 17 | 2026-12-13 03:37:31 | 2026-12-13 19:52:27
  > 2026-12-13 10:00:00 | 117 | 0 | 0 | 2026-12-13 09:57:49 | 2026-12-13 10:54:43
  > 2026-12-13 09:00:00 | 127 | 0 | 0 | 2026-12-13 08:55:22 | 2026-12-13 09:54:38
- **E15** (query_warehouse {'sql': "SELECT COUNT(*) AS rows_since_deploy, SUM(CASE WHEN abs(date_diff('minute', event_ts, ingest_ts)) > 60 THEN 1 ELSE 0 END) AS skew_gt_1h, SUM(CASE WHEN event_ts > ingest_ts THEN 1 ELSE 0 END) AS ahead_of_ingest, SUM(CASE WHEN event_ts < ingest_ts - INTERVAL 60 MINUTE THEN 1 ELSE 0 END) AS behind_ingest_gt_1h, MIN(ingest_ts) AS first_ingest FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 11:41:00'"})
  > 253 | 207 | 127 | 126 | 2026-12-13 11:41:00
- **E17** (query_warehouse {'sql': "SELECT COUNT(*) AS shipments_updated_since_deploy, SUM(CASE WHEN last_scan_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS last_scan_future, SUM(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS delivered_future, SUM(CASE WHEN on_time IS FALSE THEN 1 ELSE 0 END) AS not_on_time FROM mart.fct_shipments WHERE updated_at >= TIMESTAMP '2026-12-13 11:41:00'"})
  > 3383 | 100 | 26 | 1376
- **E20** (repo_read_file {'path': 'ingestion/scan_ingestor/parser.py'})
  > # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30

## Usage
LLM calls: 11, input tokens: 116574, output tokens: 16349, tool calls: 25 (triage 7), wall time: 74.2s.
