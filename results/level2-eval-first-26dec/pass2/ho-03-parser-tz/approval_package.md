# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality gate 'no_future_event_ts' on raw.scan_events failed in the 12:15Z shipment_marts run (observed 42 future-dated event_ts, threshold 0), raising ALR-12131229-370 at 12:29Z; raw.scan_events now contains 110 rows with event_ts after the investigation clock. |
| **Why** | Commit e12688e in ingestion/scan_ingestor/parser.py replaced the offset-aware conversion with value[:19].replace(tzinfo=timezone.utc), truncating the source UTC offset and stamping local wall-clock time as UTC; every scan event ingested after the 11:40Z deploy therefore has event_ts shifted by the facility's offset. |
| **What to change** | Code change: Restore offset-aware timestamp parsing in ingestion/scan_ingestor/parser.py (keep the naive-timestamp tolerance by attaching UTC only when no offset is present), redeploy scan-ingestor, then re-ingest the 253 rows written since the 11:40Z deploy and re-run the shipment_marts DAG so the marts are rebuilt from corrected raw data. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore offset-aware timestamp parsing in ingestion/scan_ingestor/parser.py (keep the naive-timestamp tolerance by attaching UTC only when no offset is present), redeploy scan-ingestor, then re-ingest the 253 rows written since the 11:40Z deploy and re-run the shipment_marts DAG so the marts are rebuilt from corrected raw data. [E9] [E15] [E17]

Why this fixes it: Commit e12688e replaced datetime.fromisoformat(value).astimezone(timezone.utc) with value[:19].replace(tzinfo=timezone.utc), which discards the source UTC offset and stamps local wall-clock time as UTC. Every row ingested after the 11:40Z deploy therefore carries event_ts shifted by the facility offset (BOM/DEL +5.42h, HKG +7.92h, LAX -8.09h), which is exactly what the DQ gate no_future_event_ts detected. Restoring the offset-aware conversion removes the cause at the parser; the purpose of the change (tolerating naive timestamps from the TrackHub sandbox) is preserved by only defaulting to UTC when the string carries no offset. The already-written rows cannot be fixed by the parser, so they must be re-ingested and the marts re-derived.

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/ingestion/scan_ingestor/parser.py
+++ b/ingestion/scan_ingestor/parser.py
@@ -5,7 +5,11 @@
 
 def parse_ts(value: str) -> str:
     # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
-    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
+    # The sandbox occasionally omits the offset; treat those as UTC.
+    ts = datetime.fromisoformat(value)
+    if ts.tzinfo is None:
+        ts = ts.replace(tzinfo=timezone.utc)
+    return ts.astimezone(timezone.utc).isoformat()
 
 
 def parse_event(raw: dict) -> bytes:
````

- `ingestion/scan_ingestor/parser.py`: Restore the offset-aware conversion that was replaced by the truncating value[:19] form, while still accepting naive timestamps (the stated purpose of the change) by defaulting them to UTC.

Confirm first:

- [ ] Confirm the TrackHub API can still return the events for the 11:41Z-13:29Z window so the 253 rows can be re-ingested from source.
- [ ] Confirm whether the 12:15Z publish_kpis task was skipped or is still pending, and whether any consumer read the stale published KPIs.

### Steps for the engineer

1. Review the parser.py edit and confirm the naive-timestamp case (no offset in the string) still parses, then deploy cloudrun/scan-ingestor with the corrected parser.
2. Confirm the new revision is serving and that a fresh event with an offset (e.g. +05:30) lands in raw.scan_events with event_ts equal to the UTC instant, not the local wall clock.
3. Re-ingest the rows written by the faulty revision: the 253 rows in raw.scan_events with ingest_ts >= 2026-12-13 11:40:00 (first bad ingest 11:41:00, last 13:29:22) must be replaced from the TrackHub source (re-poll the API for that window or replay the source payloads) rather than patched in place; verify the replacement rows carry the correct UTC event_ts before deleting the bad ones.
4. Once raw.scan_events is clean, re-run the shipment_marts DAG for the affected window (the 12:15Z run's dq_checks failed and publish_kpis did not run) so stg_scans, fct_shipments, delivery_kpis and publish_kpis are rebuilt from corrected raw data.
5. Confirm ops.dq_results shows no_future_event_ts PASS for the re-run and that mart.delivery_kpis reflects the corrected on-time rates before closing the alert.

### Impact of the change

After the fix, newly ingested scan events carry correct UTC event_ts, the no_future_event_ts gate passes, and the marts rebuilt from corrected raw data restore accurate delivery and on-time KPIs. Without acting, every further scan event continues to be shifted by the facility offset and the published KPIs stay wrong or stale.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-ingesting the 11:41Z-13:29Z window duplicates rows in raw.scan_events if the bad rows are not removed first or if the source API no longer returns that window. | medium | Check the TrackHub API still serves the window before re-polling; stage the corrected rows, verify event_id set matches the 253 bad rows, then replace them in one transaction. |
| The naive-timestamp tolerance is lost if the fix is applied as a plain revert, breaking the TrackHub sandbox feed that motivated the change. | low | The proposed edit keeps the naive branch (tzinfo is None -> UTC) and only restores offset handling; test both inputs before deploy. |
| Downstream marts remain stale or wrong if the DAG is not re-run after raw is corrected, since publish_kpis did not run in the 12:15Z run. | medium | Re-run shipment_marts for the affected window and verify delivery_kpis computed_at and on_time_rate before closing. |

### How to validate it

| Check | Expected |
|---|---|
| Deploy a test event with offset +05:30 through the corrected ingestor and read raw.scan_events.event_ts | event_ts equals the UTC instant (local time minus 5h30m), not the local wall clock |
| After re-ingest, run the no_future_event_ts query on raw.scan_events for ingest_ts >= 2026-12-13 11:40:00 | 0 rows with event_ts after the investigation clock; 253 rows with correct event_ts |
| Re-run shipment_marts and read ops.dq_results for the new run | no_future_event_ts status PASS, observed 0.0 |
| Compare mart.delivery_kpis on_time_rate and avg_transit_hours for the affected hours against the pre-deploy baseline | values return to the pre-deploy range (e.g. BOM avg lag near -0.08h, not +5.42h) |

### Rollback

Redeploy the previous scan-ingestor revision (scan-ingestor-00042-pex) and revert the parser.py edit; do not re-run the marts until raw is clean.

Roll back when: If the corrected parser fails to parse either offset-bearing or naive TrackHub payloads, or if re-ingest produces duplicate or missing event_ids in raw.scan_events.

### Alternatives not chosen

- Patch the 253 rows in place by subtracting the facility offset from event_ts: It repairs data without removing the cause; the deployed parser would keep corrupting new rows, and per-facility offset arithmetic is error-prone compared with re-ingesting from source.
- Raise the no_future_event_ts threshold or disable the DQ gate: The gate is correctly detecting corrupted timestamps; suppressing it hides wrong data in the tier-1 table and the marts.

### Later

- Code change: Add a unit test for parse_ts covering an offset-bearing timestamp (e.g. 2026-12-15T06:12:00+05:30) and a naive timestamp, so the truncation regression cannot recur.
- Code change: Add a DQ check or alert on the ingest path that compares event_ts to ingest_ts per facility, so an offset-sized shift is caught at ingest rather than in the hourly marts run.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Commit e12688e in ingestion/scan_ingestor/parser.py replaced the offset-aware conversion with value[:19].replace(tzinfo=timezone.utc), truncating the source UTC offset and stamping local wall-clock time as UTC; every scan event ingested after the 11:40Z deploy therefore has event_ts shifted by the facility's offset. [E9] [E6] [E15]

**Trigger:** deploy of cloudrun/scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z carrying commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox'

**Failure observed directly:** [E9] [E15] [E15]

## Detection
The DQ gate failure reflects genuinely corrupted timestamps in the tier-1 raw table, caused by our own parser change; the bad rows are still present, the marts were built from them, and the publish step of the 12:15Z run did not complete, so someone must roll back and re-derive. [E4] [E9] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The parser defect is still deployed and rows ingested up to 13:29Z are still shifted, so raw.scan_events holds 110 future-dated and 143 back-shifted timestamps that the 12:15Z shipment_marts run already consumed into the marts while publish_kpis did not run. [E17] [E17] [E19]

## Impact
253 scan events ingested since 11:41Z carry event_ts shifted by the facility UTC offset (110 future-dated, 143 shifted into the past), so raw.scan_events is wrong and the 12:15Z shipment_marts run propagated those timestamps into stg_scans/fct_shipments/agg_delivery_kpis while publish_kpis did not run; delivery and on-time KPIs are therefore wrong or stale until the parser is rolled back and the affected rows are re-ingested and re-derived. [E17] [E15] [E19]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 pipeline shipment_marts is degraded: its DQ gate failed, publish_kpis did not run for the 12:15Z run, and the tier-1 mart tables were built from 253 rows with wrong event_ts, so delivery/on-time KPIs are wrong in both directions. No evidence of external customer-facing outage, so SEV2 rather than SEV1. [E3] [E4] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | Cloud Run managed certificate expiry notice for eta-api (20 days out, auto-renewing, P4); no causal link to timestamp parsing in scan-ingestor, and the topology shows no dependency between eta-api and the DQ path. |

## Causal chain
1. Commit e12688e changes parse_ts to truncate the ISO string to 19 chars and stamp UTC, discarding the source offset. (2026-12-13T08:40:00Z) [E9]
2. The change is deployed to cloudrun/scan-ingestor at 11:40Z. (2026-12-13T11:40:00Z) [E6]
3. Rows ingested from 11:41Z onward land in raw.scan_events with event_ts shifted by each facility's UTC offset (e.g. +5.42h BOM/DEL, +7.92h HKG, -8.09h LAX), 110 of them future-dated. (2026-12-13T11:41:00Z) [E17] [E15]
4. The 12:15Z shipment_marts run reads the corrupted rows and its dq_checks task fails the no_future_event_ts gate (observed 42). (2026-12-13T12:28:16Z) [E4] [E4]
5. The DQ framework raises ALR-12131229-370 at 12:29Z. (2026-12-13T12:29:16Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' authored, changing parse_ts in ingestion/scan_ingestor/parser.py | E8 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed | E6 |
| 2026-12-13T11:41:00Z | First offset-shifted row ingested into raw.scan_events | E17 |
| 2026-12-13T12:28:16Z | dq_checks task of the 12:15Z shipment_marts run logs no_future_event_ts FAILED with observed=42 | E4 |
| 2026-12-13T12:29:16Z | Alert ALR-12131229-370 fires | E1 |
| 2026-12-13T13:29:22Z | Last offset-shifted row ingested; corruption still ongoing at the investigation clock | E17 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor deploy at 11:40Z (commit e12688e) changed timestamp parsing so the source UTC offset is dropped and event_ts is written shifted, producing future-dated rows and failing the DQ gate.. The diff removes the offset-aware astimezone(UTC) conversion; rows ingested after the deploy show a shift equal to each facility's UTC offset while pre-deploy rows show a normal -0.08h lag, and the first bad ingest is 11:41Z, one minute after the deploy. [E9] [E15] [E15]
- **REFUTED**: The upstream source (TrackHub scan feed) sent wrong or future timestamps, i.e. a source data-quality problem independent of our code.. Before the deploy every facility had a consistent -0.08h lag; the offset-sized shift appears only for rows ingested after the deploy and in both directions (positive and negative), which a source data change could not produce. [E15] [E15]
- **REFUTED**: The DQ check or its threshold is misconfigured, so the failure is a monitoring artefact rather than bad data.. 110 rows in raw.scan_events genuinely carry event_ts later than the investigation clock, so the gate correctly fired. [E17] [E13]
- **REFUTED**: A Google Cloud or vendor platform incident corrupted ingestion timestamps.. No status-page incident overlaps the window, and the shift magnitude equals each facility's UTC offset exactly, pointing to our parser rather than the platform. [E7] [E15]

## Confidence and gaps
The diff, the deploy time, the per-facility offset-sized shift starting at 11:41Z and the DQ failure all line up; the only gap is that I did not directly count corrupted rows in the mart tables.

Missing evidence:
- Direct row counts of corrupted first_scan_ts/last_scan_ts/delivered_ts in mart.fct_shipments and mart.agg_delivery_kpis (columns confirmed via information_schema) to size downstream damage precisely.
- Confirmation of whether the 12:15Z publish_kpis task was skipped or is still pending, and whether any consumer read the stale published KPIs.

Playbooks used: application_code_defect, data_quality_source, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T12:29:16Z"
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
  > "run_id": "scheduled__2026-12-13T12:15:00Z", "task_id": "dq_checks"
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E8** (repo_log {'since': '2026-12-11T00:00:00Z', 'limit': 20})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
- **E9** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
- **E13** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour, facility, event_type, COUNT(*) AS n, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts, MIN(EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600) AS min_lag_h, MAX(EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600) AS max_lag_h FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00' GROUP BY 1,2,3 ORDER BY 1,4 DESC"})
  > 2026-12-13 12:00:00 | HKG | DELIVERED | 3 | 2026-12-13 20:17:54 | 2026-12-13 20:46:22
- **E15** (query_warehouse {'sql': "SELECT facility, CASE WHEN ingest_ts >= TIMESTAMP '2026-12-13 11:40:00' THEN 'after_deploy' ELSE 'before_deploy' END AS phase, COUNT(*) AS n, ROUND(AVG(EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600),2) AS avg_lag_h, ROUND(MIN(EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600),2) AS min_lag_h, ROUND(MAX(EXTRACT(EPOCH FROM (event_ts - ingest_ts))/3600),2) AS max_lag_h FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1,2 ORDER BY 1,2"})
  > LAX | after_deploy | 28 | -8.09 | -8.14 | -8.02
  > BOM | before_deploy | 133 | -0.08 | -0.16 | -0.01
  > BOM | after_deploy | 29 | 5.42 | 5.37 | 5.48
  > HKG | after_deploy | 24 | 7.92 | 7.87 | 7.96
  > ATL | after_deploy | 22 | -5.08 | -5.14 | -5.01
  > ATL | before_deploy | 146 | -0.08 | -0.16 | -0.01
- **E17** (query_warehouse {'sql': "SELECT COUNT(*) AS rows_after_deploy, COUNT(*) FILTER (WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00') AS future_rows, COUNT(*) FILTER (WHERE event_ts <= TIMESTAMP '2026-12-13 13:30:00') AS shifted_past_rows, MIN(ingest_ts) AS first_bad_ingest, MAX(ingest_ts) AS last_bad_ingest FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 11:40:00'"})
  > 253 | 110 | 143 | 2026-12-13 11:41:00 | 2026-12-13 13:29:22
  > rows_after_deploy | future_rows | shifted_past_rows | first_bad_ingest | last_bad_ingest
  > 2026-12-13 11:41:00
  > 2026-12-13 13:29:22
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T10:00:00Z', 'limit': 30})
  > shipment_marts.dq_checks running: 1
  > shipment_marts.publish_kpis success: 3

## Usage
LLM calls: 14, input tokens: 165508, output tokens: 13520, tool calls: 26 (triage 7), wall time: 61.6s.
