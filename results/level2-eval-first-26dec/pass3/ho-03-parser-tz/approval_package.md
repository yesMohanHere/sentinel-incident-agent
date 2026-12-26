# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality gate 'no_future_event_ts' on raw.scan_events failed at 12:28:16Z with 42 future-dated event timestamps (threshold 0), raising ALR-12131229-370; the same bad rows have flowed into mart.fct_shipments and mart.delivery_kpis. |
| **Why** | Commit e12688e3 changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the source's timezone offset; timestamps from TrackHub with a positive offset are therefore stored hours in the future. |
| **What to change** | Code change: Restore parse_ts in ingestion/scan_ingestor/parser.py to convert offset-bearing ISO-8601 timestamps to UTC, while still accepting naive timestamps as UTC (the purpose of the bad commit), then redeploy scan-ingestor and rebuild the affected raw and mart rows. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore parse_ts in ingestion/scan_ingestor/parser.py to convert offset-bearing ISO-8601 timestamps to UTC, while still accepting naive timestamps as UTC (the purpose of the bad commit), then redeploy scan-ingestor and rebuild the affected raw and mart rows. [E13] [E13] [E15]

Why this fixes it: The deployed parse_ts truncates the string to 19 characters and stamps UTC, discarding the source offset, so TrackHub timestamps with a positive offset are stored hours in the future. Keeping the offset-aware conversion and only defaulting to UTC when the value is naive removes the root cause without losing the commit's stated purpose (tolerating naive timestamps from the TrackHub sandbox).

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/ingestion/scan_ingestor/parser.py
+++ b/ingestion/scan_ingestor/parser.py
@@ -5,7 +5,10 @@
 
 def parse_ts(value: str) -> str:
     # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
-    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
+    parsed = datetime.fromisoformat(value)
+    if parsed.tzinfo is None:
+        parsed = parsed.replace(tzinfo=timezone.utc)
+    return parsed.astimezone(timezone.utc).isoformat()
 
 
 def parse_event(raw: dict) -> bytes:
````

- `ingestion/scan_ingestor/parser.py`: Convert offset-bearing timestamps to UTC as before, and treat only naive timestamps as UTC, which preserves the intent of commit e12688e3 without discarding the offset.

Confirm first:

- [ ] Confirm from raw payload samples or ingestor logs that TrackHub timestamps carry a positive offset, so the UTC conversion is the correct fix.
- [ ] Confirm the TrackHub sandbox naive-timestamp case still needs to be tolerated.

### Steps for the engineer

1. Review the parser.py edit and confirm the TrackHub payloads in raw.scan_events_dlq or ingestor logs carry an offset (e.g. +05:30) so the conversion is the right one.
2. Deploy the corrected scan-ingestor revision to Cloud Run and confirm the new revision is serving traffic.
3. Wait for the next poll cycle and verify new rows in raw.scan_events have event_ts <= ingest_ts.
4. Identify the rows written by the faulty revision (ingest_ts >= 2026-12-13 11:40:00 with event_ts > ingest_ts) and re-ingest them from the TrackHub API with the corrected parser, or rebuild them from the raw payloads in the DLQ, rather than editing timestamps by hand.
5. Re-run the shipment_marts DAG (stg_scans, fct_shipments, agg_delivery_kpis, dq_checks, publish_kpis) so mart.fct_shipments and mart.delivery_kpis are recomputed from corrected raw data.
6. Confirm the no_future_event_ts check passes and the published KPIs no longer show future last_scan_ts or delivered_ts.

### Impact of the change

Future-dated scan events stop being written, and the 110 affected raw rows plus the 100 shipments with future last_scan_ts and 26 with future delivered_ts are corrected, restoring accurate delivery KPIs. Without action, every subsequent scan from the affected sources keeps corrupting shipment state and on-time metrics.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Naive timestamps from the TrackHub sandbox are still interpreted as UTC, which may be wrong if the sandbox emits local time. | medium | Confirm with the TrackHub payload samples whether naive values are UTC; if not, handle them explicitly in a follow-up. |
| Re-ingesting the affected rows could duplicate events if the API returns them again. | medium | Deduplicate by event_id (stg_scans already does ROW_NUMBER over event_id) and verify counts before and after. |
| The mart rebuild may briefly publish corrected KPIs that differ from the previously published values. | low | Notify consumers of the KPI correction and verify the recomputed values against the pre-incident baseline. |

### How to validate it

| Check | Expected |
|---|---|
| Query raw.scan_events for rows with ingest_ts >= 2026-12-13 11:40:00 and event_ts > ingest_ts after the new revision is live. | Zero new rows with event_ts after ingest_ts; max skew is small and negative or near zero. |
| Run the no_future_event_ts DQ check on raw.scan_events. | PASS with observed=0.0. |
| Query mart.fct_shipments for shipments with last_scan_ts or delivered_ts in the future. | Zero shipments with future last_scan_ts or delivered_ts. |
| Compare mart.delivery_kpis on_time_rate and avg_transit_hours against the pre-incident baseline. | Values return to the pre-incident range. |

### Rollback

Redeploy the previous scan-ingestor revision (scan-ingestor-00042-pex) and revert the parser.py edit.

Roll back when: New rows still show event_ts after ingest_ts, or the corrected parser rejects valid TrackHub payloads and ingest stops.

### Alternatives not chosen

- Revert commit e12688e3 entirely to the previous parse_ts.: That would reintroduce the naive-timestamp failure the commit was meant to fix; keeping the purpose and correcting the mistake is safer.
- Manually update event_ts in raw.scan_events to subtract the offset.: Hand-editing timestamps is error-prone and does not fix the parser; re-ingesting or rebuilding from source is the correct repair.

### Later

- Code change: Add a unit test for parse_ts covering an offset-bearing timestamp (e.g. 2026-12-15T06:12:00+05:30) and a naive timestamp, so this regression is caught before deploy.
- Code change: Add a DQ check that fails when event_ts is more than a small skew ahead of ingest_ts, and alert on it before the mart is published.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
Commit e12688e3 changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the ISO-8601 string to 19 characters and stamp it as UTC, discarding the source's timezone offset; timestamps from TrackHub with a positive offset are therefore stored hours in the future. [E6] [E13] [E15]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-pex at 2026-12-13T11:40:00Z (commit e12688e3 'fix(parser): tolerate naive timestamps from TrackHub sandbox')

**Failure observed directly:** [E13] [E13] [E15]

## Detection
A code change to the scan ingestor's timestamp parser is writing future-dated event_ts values into raw.scan_events, which has already propagated into mart.fct_shipments and the published KPIs; the fault is still active and the data is wrong, so this is not a false alarm. [E13] [E15] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The parser fix is still deployed and future-dated scan events keep landing (last ingest 13:29:22Z, 110 rows with event_ts up to 21:23:00Z), and the mart already carries 100 shipments with future last_scan_ts and 26 with future delivered_ts, so wrong data is live for consumers. [E14] [E17] [E20]

## Impact
110 scan events in raw.scan_events carry event_ts in the future (up to 21:23:00Z), and 100 shipments in mart.fct_shipments now have future last_scan_ts with 26 future delivered_ts and 81 marked late; the published delivery KPIs are computed from this data. If unaddressed, every subsequent scan from the affected sources keeps corrupting shipment state and on-time metrics. [E14] [E17] [E21]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: Tier-1 shipment marts (composer/shipment_marts, mart.fct_shipments, mart.delivery_kpis) are being fed wrong timestamps: 100 shipments show future last_scan_ts and 26 future delivered_ts, and the DQ gate is failing, so the tier-1 pipeline is degraded and SLA is at risk; no evidence of external customer-facing outage yet. [E17] [E3] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is an unrelated lifecycle notice with no causal link to the timestamp parsing defect. |

## Causal chain
1. Commit e12688e3 changes parse_ts to drop the timezone offset and force UTC, so offset-bearing TrackHub timestamps are misread. (2026-12-13T08:40:00Z) [E13]
2. The change is deployed to cloudrun/scan-ingestor as revision scan-ingestor-00042-pex. (2026-12-13T11:40:00Z) [E6]
3. From 11:41:12Z onward scan events land in raw.scan_events with event_ts hours in the future (127 of 253 rows after deploy vs 0 before). (2026-12-13T11:41:12Z) [E14] [E15]
4. The shipment_marts DQ check no_future_event_ts sees 42 future rows and fails, firing ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E20]
5. The bad timestamps propagate into mart.fct_shipments (100 shipments with future last_scan_ts, 26 future delivered_ts) and the published KPIs. (2026-12-13T13:26:31Z) [E17] [E21]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e3 'fix(parser): tolerate naive timestamps from TrackHub sandbox' changes parse_ts to truncate the offset and force UTC. | E13 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex is deployed. | E6 |
| 2026-12-13T11:41:12Z | First future-dated scan event is ingested into raw.scan_events. | E14 |
| 2026-12-13T12:28:16Z | DQ check no_future_event_ts fails with observed=42.0 and the alert fires. | E4 |
| 2026-12-13T13:29:22Z | Last future-dated scan event ingested; 110 future rows now present. | E14 |

## Hypotheses considered
- **SUPPORTED**: The 11:40 scan-ingestor deploy (commit e12688e3) mis-parses offset-bearing timestamps, writing future event_ts values.. The diff drops the timezone offset and forces UTC; future-dated rows appear only after the deploy (127 of 253 rows after vs 0 of 1390 before), and the DQ check fails on them. [E13] [E15] [E15]
- **REFUTED**: TrackHub sent genuinely future-dated event timestamps (bad source data).. Before the deploy no row had event_ts after ingest_ts; the future values start exactly at the first ingest after the deploy, pointing to our parser rather than the source. [E15] [E14]
- **REFUTED**: The DQ check no_future_event_ts itself is wrong (bad SQL/timezone handling).. The check passed on every run before the deploy and the raw table genuinely contains 110 rows with event_ts after the investigation clock. [E20] [E14]
- **INCONCLUSIVE**: A schema/contract change from the producer (naive timestamps) caused the failure.. The commit message references naive timestamps from the TrackHub sandbox, but no schema change is recorded for raw.scan_events since 2026-11-20 and the payload_version is uniformly 3.0, so a contract change is not demonstrated. [E11] [E14]

## Confidence and gaps
The commit diff, deploy time, and the sharp before/after split in future-dated rows line up exactly, and the DQ failure is explained by the same rows; the only gap is that the raw payloads were not inspected to confirm the offset values.

Missing evidence:
- Raw payload samples from raw.scan_events_dlq or the ingestor logs showing the original offset-bearing timestamp strings would confirm the exact offset magnitude.
- Confirmation of whether the TrackHub sandbox really emits naive timestamps (the stated motivation for the commit) was not available.

Playbooks used: application_code_defect, data_quality_source, schema_contract, sql_transformation

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'no_future_event_ts' failed in shipment_marts.dq_checks.
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E11** (describe_table {'table': 'raw.scan_events'})
  > 2026-11-20T13:30:00Z ADD COLUMN payload_version STRING
- **E13** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
- **E14** (query_warehouse {'sql': "SELECT COUNT(*) AS future_rows, MIN(event_ts) AS min_future, MAX(event_ts) AS max_future, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest, COUNT(DISTINCT facility) AS facilities, MIN(payload_version) AS pv_min, MAX(payload_version) AS pv_max FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13 13:30:00'"})
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12 | 2026-12-13 13:29:22
  > 2026-12-13 11:41:12
  > 2026-12-13 13:29:22
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00
  > 5 | 3.0 | 3.0
- **E15** (query_warehouse {'sql': "SELECT CASE WHEN ingest_ts >= TIMESTAMP '2026-12-13 11:40:00' THEN 'after_deploy' ELSE 'before_deploy' END AS phase, COUNT(*) AS rows, SUM(CASE WHEN event_ts > ingest_ts THEN 1 ELSE 0 END) AS event_after_ingest, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts, MAX(event_ts - ingest_ts) AS max_skew FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1"})
  > after_deploy | 253 | 127 | 2026-12-13 03:37:31 | 2026-12-13 21:23:00 | 7:57:50
  > before_deploy | 1390 | 0 | 2026-12-12 23:55:17 | 2026-12-13 11:34:49
- **E17** (query_warehouse {'sql': "SELECT COUNT(*) AS affected_shipments, SUM(CASE WHEN delivered_ts > TIMESTAMP '2026-12-13 13:30:00' THEN 1 ELSE 0 END) AS future_delivered, SUM(CASE WHEN on_time = FALSE THEN 1 ELSE 0 END) AS marked_late, MIN(last_scan_ts) AS min_last_scan, MAX(last_scan_ts) AS max_last_scan, MAX(updated_at) AS max_updated FROM mart.fct_shipments WHERE last_scan_ts > TIMESTAMP '2026-12-13 13:30:00' OR delivered_ts > TIMESTAMP '2026-12-13 13:30:00'"})
  > affected_shipments | future_delivered | marked_late | min_last_scan | max_last_scan | max_updated
- **E20** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE check_name = 'no_future_event_ts' ORDER BY run_ts DESC LIMIT 8"})
  > 2026-12-13 12:28:16 | no_future_event_ts | raw.scan_events | FAIL | 42.0 | 0.0
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0
- **E21** (query_warehouse {'sql': 'SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours, computed_at FROM mart.delivery_kpis ORDER BY kpi_hour DESC LIMIT 6'})
  > 2026-12-13 13:00:00 | 3374 | 2257 | 0.8883 | 27.78 | 2026-12-13 13:28:48

## Usage
LLM calls: 12, input tokens: 129519, output tokens: 12680, tool calls: 27 (triage 7), wall time: 49.4s.
