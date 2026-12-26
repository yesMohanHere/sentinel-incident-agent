# Approval package: DQ gate failed: no_future_event_ts

*Alert ALR-12131229-370 fired 2026-12-13T12:29:16Z; investigated at 2026-12-13T13:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality check no_future_event_ts on raw.scan_events failed (42 future-dated rows vs threshold 0) in the 12:15Z shipment_marts run, and future-dated timestamps have since appeared in mart.fct_shipments and mart.delivery_kpis. |
| **Why** | Commit e12688e changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the input to 19 characters and stamp it as UTC, discarding the TrackHub offset; timestamps with a non-UTC offset are therefore stored shifted forward by that offset, producing future-dated event_ts in raw.scan_events that flow into the marts. |
| **What to change** | Code change: Restore offset-aware UTC conversion in scan_ingestor/parser.py so TrackHub timestamps with a non-UTC offset are converted instead of truncated and labelled UTC, then redeploy scan-ingestor and rebuild the contaminated raw and mart data. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Restore offset-aware UTC conversion in scan_ingestor/parser.py so TrackHub timestamps with a non-UTC offset are converted instead of truncated and labelled UTC, then redeploy scan-ingestor and rebuild the contaminated raw and mart data. [E10] [E10] [E11]

Why this fixes it: The deployed commit replaced `datetime.fromisoformat(value).astimezone(timezone.utc)` with `datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc)`, which drops the offset and stores the wall-clock time as UTC. That is the sole source of the future-dated event_ts rows (up to 7h57m50s ahead of ingest_ts) that flow through staging.stg_scans into mart.fct_shipments and mart.delivery_kpis. Restoring the offset-aware conversion removes the root cause; the naive-timestamp tolerance the commit intended is kept by only applying the UTC default when the parsed value has no tzinfo, so the sandbox case still works without shifting offset-aware payloads.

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

- `ingestion/scan_ingestor/parser.py`: Restore offset-aware conversion to UTC while keeping the commit's purpose: naive timestamps from the TrackHub sandbox are still accepted and treated as UTC, but offset-aware values are converted rather than truncated and mislabelled.

Confirm first:

- [ ] Confirm the TrackHub payloads that produced the future-dated rows actually carry a non-UTC offset (raw payloads were not inspected; the shift is inferred from the code comment).
- [ ] Confirm whether raw TrackHub payloads are retained so the 110 affected raw.scan_events rows can be re-ingested rather than hand-corrected.

### Steps for the engineer

1. Review the parser.py edit and confirm the naive-timestamp case (no offset) still yields a UTC ISO string, while an offset-bearing value such as 2026-12-15T06:12:00+05:30 converts to 2026-12-15T00:42:00+00:00.
2. Deploy the corrected scan-ingestor revision (new Cloud Run revision) and confirm the deploy event in the change log.
3. Verify new ingests: query raw.scan_events for rows with ingest_ts after the deploy and confirm none have event_ts > ingest_ts and the no_future_event_ts DQ check returns observed=0.0.
4. Repair already-damaged raw data: identify raw.scan_events rows ingested since 2026-12-13T11:41:12Z whose event_ts was shifted by the dropped offset (event_ts > ingest_ts, max lead 7:57:50), and re-ingest them from the source TrackHub payloads with the corrected parser rather than editing timestamps by hand; if the raw payloads are not retained, escalate to the ingestor owner to decide on a rebuild from the vendor feed.
5. Once raw.scan_events is clean, re-run the shipment_marts DAG once (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so mart.fct_shipments and mart.delivery_kpis are recomputed from clean staging; do not re-run agg_delivery_kpis repeatedly, since it inserts a row per run keyed on CURRENT_TIMESTAMP and would add duplicate kpi_hour rows.
6. Confirm mart.fct_shipments has no last_scan_ts or delivered_ts after the investigation clock and that mart.delivery_kpis_latest reflects the corrected snapshot; note the 12:00 and 13:00 kpi rows computed from contaminated data as a gap for the dashboard owner to decide whether to rebuild.

### Impact of the change

New TrackHub events will carry correct UTC event_ts, stopping the future-dated rows at the source; the marts and the On-Time Delivery dashboard will be recomputed from clean data. If not acted on, every hourly run keeps ingesting shifted timestamps and mart.fct_shipments and mart.delivery_kpis stay wrong.

Components touched: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Naive timestamps from the TrackHub sandbox are now parsed with fromisoformat without truncation; if the sandbox sends a non-ISO string that previously survived the [:19] slice, parsing could raise. | low | Test parse_ts against a sample sandbox payload before deploy; the commit message says the sandbox sends naive ISO timestamps, which fromisoformat handles. |
| Re-running shipment_marts after the fix recomputes marts from staging that still contains the 110 future-dated raw rows if raw repair is skipped. | medium | Repair or re-ingest the affected raw.scan_events rows before re-running the DAG, and verify no_future_event_ts observed=0.0 first. |
| agg_delivery_kpis inserts a new row per run using CURRENT_TIMESTAMP, so repeated runs create duplicate kpi_hour rows and the latest view may pick a partial snapshot. | medium | Run the DAG once after the fix; if a re-run is needed, coordinate with the dashboard owner on deduplicating mart.delivery_kpis by kpi_hour. |

### How to validate it

| Check | Expected |
|---|---|
| Unit check of parse_ts on '2026-12-15T06:12:00+05:30' and on a naive '2026-12-15T06:12:00' | Offset value converts to 2026-12-15T00:42:00+00:00; naive value is stamped 2026-12-15T06:12:00+00:00. |
| Query raw.scan_events for rows ingested after the deploy with event_ts > ingest_ts | 0 rows. |
| ops.dq_results for no_future_event_ts on the next shipment_marts run | PASS with observed=0.0. |
| Query mart.fct_shipments for MAX(last_scan_ts) and MAX(delivered_ts) | No timestamp later than the investigation clock (2026-12-13T13:30:00Z). |
| Query mart.delivery_kpis_latest | One row for the latest kpi_hour with on_time_rate and avg_transit_hours consistent with clean fct_shipments. |

### Rollback

Redeploy the previous scan-ingestor revision (scan-ingestor-00042-pex) and revert the parser.py edit.

Roll back when: New ingests start failing to parse or the ingestor error rate rises after the deploy, or the naive-timestamp sandbox case breaks.

### Alternatives not chosen

- Revert commit e12688e entirely to the previous parse_ts: That would drop the intended tolerance for naive timestamps from the TrackHub sandbox, reintroducing the failure the commit was meant to fix.
- Raise the no_future_event_ts threshold or add retries: The data is wrong, not merely noisy; a threshold change hides the defect and leaves future-dated rows in the marts.
- Only rebuild the marts without fixing the parser: The ingestor keeps writing shifted timestamps, so the marts would be contaminated again on the next hourly run.

### Later

- Code change: Add a unit test for parse_ts covering an offset-bearing timestamp (e.g. +05:30) and a naive timestamp, so the truncation regression cannot recur.
- Code change: Make publish_kpis depend on dq_checks succeeding (or gate publication on the DQ result) so a failed no_future_event_ts check cannot publish contaminated marts; confirm the intended DAG design first.
- Data correction: Decide with the dashboard owner whether the 12:00 and 13:00 mart.delivery_kpis rows computed from contaminated data should be rebuilt or annotated as a gap.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
Commit e12688e changed parse_ts in ingestion/scan_ingestor/parser.py to truncate the input to 19 characters and stamp it as UTC, discarding the TrackHub offset; timestamps with a non-UTC offset are therefore stored shifted forward by that offset, producing future-dated event_ts in raw.scan_events that flow into the marts. [E10] [E6] [E8]

**Trigger:** commit e12688e3c74effadaf4f1b39c11d7d3f5329a2e8, deployed as scan-ingestor-00042-pex at 2026-12-13T11:40:00Z

**Failure observed directly:** [E10] [E10] [E11]

## Detection
The DQ gate failure is not a blip: the parser change deployed at 11:40Z is still writing future-dated event_ts into raw.scan_events, the contamination has reached the tier-1 mart tables, and the DQ gate did not stop publication, so someone must act. [E4] [E13] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Future-dated rows are still being ingested (last bad ingest 13:29:22Z, 38 s before the clock) and the wrong timestamps have already propagated into mart.fct_shipments and mart.delivery_kpis, with no fix or backfill in evidence. [E11] [E16] [E19]

## Impact
Approx. 110 rows in raw.scan_events carry event_ts after the investigation clock (max 21:23:00Z) and 127 of 253 rows ingested since 11:41Z have event_ts later than ingest_ts (max lead approx. 7h58m); this has propagated to 100 shipments with future last_scan_ts and 26 with future delivered_ts in mart.fct_shipments, and the 12:00 and 13:00 delivery_kpis rows were computed from contaminated data. If unaddressed, every subsequent hourly run keeps ingesting shifted timestamps and the marts stay wrong. [E11] [E13] [E16]

Affected components: `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: A tier-1 pipeline (composer/shipment_marts) is producing wrong timestamps in tier-1 tables raw.scan_events and mart.fct_shipments and in the published delivery_kpis, the DQ gate is failing and publication was not blocked; impact is contained to internal marts with no evidence of customer-facing or executive reporting yet, so SEV2 rather than SEV1. [E3] [E16] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131159-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal, P4) has no causal link to the scan_events timestamp corruption; it only shares upstream components. |

## Causal chain
1. Commit e12688e replaces offset-aware UTC conversion with value[:19] + tzinfo=UTC in scan_ingestor/parser.py, so any non-UTC offset is dropped and the wall-clock time is labelled UTC. (2026-12-13T08:40:00Z) [E10] [E8]
2. The change is deployed as scan-ingestor revision scan-ingestor-00042-pex. (2026-12-13T11:40:00Z) [E6]
3. From 11:41:12Z onward raw.scan_events receives rows whose event_ts is later than ingest_ts, up to approx. 7h58m ahead. (2026-12-13T11:41:12Z) [E11] [E13]
4. The 12:15Z shipment_marts run's dq_checks task finds 42 future-dated rows and fails the no_future_event_ts gate, firing ALR-12131229-370. (2026-12-13T12:28:16Z) [E4] [E18]
5. publish_kpis still succeeded 38 s after the FAIL, so the contaminated timestamps reached mart.fct_shipments and mart.delivery_kpis. (2026-12-13T12:28:54Z) [E17] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T08:40:00Z | Commit e12688e 'fix(parser): tolerate naive timestamps from TrackHub sandbox' changes parse_ts to drop the offset. | E8 |
| 2026-12-13T11:28:46Z | Last passing no_future_event_ts DQ check (observed 0.0) before the deploy. | E18 |
| 2026-12-13T11:40:00Z | scan-ingestor revision scan-ingestor-00042-pex deployed. | E6 |
| 2026-12-13T11:41:12Z | First future-dated row ingested into raw.scan_events. | E11 |
| 2026-12-13T12:28:16Z | dq_checks fails no_future_event_ts with observed=42.0. | E4 |
| 2026-12-13T12:28:54Z | publish_kpis succeeds despite the failed DQ gate. | E17 |
| 2026-12-13T12:29:16Z | Alert ALR-12131229-370 fires on the DQ gate failure. | E1 |
| 2026-12-13T13:29:22Z | Last future-dated row ingested before the investigation clock; contamination still ongoing. | E11 |

## Hypotheses considered
- **SUPPORTED**: The parser change in commit e12688e (deployed 11:40Z) discards the TrackHub offset and stores shifted timestamps, creating future-dated event_ts.. The diff replaces offset-aware conversion with value[:19] + tzinfo=UTC; the first bad ingest is 72 s after the deploy, DQ passed 12 minutes before it, and 127 of 253 rows ingested since then have event_ts after ingest_ts. [E10] [E11] [E18]
- **REFUTED**: TrackHub (upstream vendor) changed its payload or sent out-of-range timestamps, independent of our deploy.. The same feed passed the DQ check at 11:28:46Z, the first bad row appears 72 s after our deploy, and the commit itself strips the offset that the code comment says TrackHub sends. [E18] [E10]
- **REFUTED**: A Google Cloud / BigQuery or Composer platform problem caused the DQ failure.. No status-page incidents overlap the window and every shipment_marts task instance in the period succeeded. [E7] [E15]
- **SUPPORTED**: The DQ gate did not block publication, so contaminated data reached the marts.. publish_kpis succeeded 38 s after dq_checks failed, and mart.fct_shipments now holds 100 shipments with future last_scan_ts. [E17] [E16]

## Confidence and gaps
The diff, deploy time, first bad ingest time and the forward-shifted timestamps all point to the same mechanism, and the vendor and provider alternatives are refuted by the passing DQ check before the deploy and the clean status pages.

Missing evidence:
- Per-carrier offset distribution of the affected TrackHub payloads (raw payloads not inspected), so the exact shift per record is inferred from the code comment rather than measured.
- The DAG definition of shipment_marts was not read, so whether publish_kpis is meant to depend on dq_checks (design gap vs. second bug) is unconfirmed.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 38; causal_chain[4]: 38; hypotheses_considered[3]: 38

Playbooks used: application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-13T12:29:16Z"
- **E3** (get_topology {'component': 'bq/ops.dq_results', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T08:29:16Z', 'limit': 25})
  > DQ check no_future_event_ts on raw.scan_events FAILED: observed=42.0 threshold=0.0
- **E6** (list_changes {'start': '2026-12-12T00:29:16Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-pex
  > 2026-12-13T11:40:00Z [deploy] cloudrun/scan-ingestor by cloudbuild@nw-data-prod: Deployed scan-ingestor revision scan-ingestor-00042-pex
- **E7** (get_service_health {'start': '2026-12-12T12:29:16Z'})
  > No status-page incidents overlapping [2026-12-12T12:29:16Z, 2026-12-13T13:30:00Z]
- **E8** (repo_log {'since': '2026-12-12T00:00:00Z', 'limit': 15})
  > fix(parser): tolerate naive timestamps from TrackHub sandbox
  > Date: 2026-12-13T08:40:00+00:00
- **E10** (repo_show {'commit': 'e12688e3c74effadaf4f1b39c11d7d3f5329a2e8'})
  > +    return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()
  > -    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
  > # TrackHub sends ISO-8601 with offset, e.g. 2026-12-15T06:12:00+05:30
- **E11** (query_warehouse {'sql': "SELECT COUNT(*) AS n_future, MIN(event_ts) AS min_future, MAX(event_ts) AS max_future, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE event_ts > TIMESTAMP '2026-12-13T13:30:00Z'"})
  > 110 | 2026-12-13 13:30:13 | 2026-12-13 21:23:00 | 2026-12-13 11:41:12 | 2026-12-13 13:29:22
- **E13** (query_warehouse {'sql': "SELECT COUNT(*) AS n, MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts, COUNT(*) FILTER (WHERE event_ts > ingest_ts) AS n_after_ingest, MAX(event_ts - ingest_ts) AS max_lead FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13T11:41:00Z'"})
  > 253 | 2026-12-13 03:37:31 | 2026-12-13 21:23:00 | 127 | 7:57:50
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-13T10:00:00Z', 'limit': 30})
  > shipment_marts.fct_shipments success: 4
- **E16** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, COUNT(*) AS n_future, MAX(last_scan_ts) AS max_ts FROM mart.fct_shipments WHERE last_scan_ts > TIMESTAMP '2026-12-13T13:30:00Z' UNION ALL SELECT 'fct_delivered', COUNT(*), MAX(delivered_ts) FROM mart.fct_shipments WHERE delivered_ts > TIMESTAMP '2026-12-13T13:30:00Z'"})
  > fct_shipments | 100 | 2026-12-13 21:13:07
  > fct_delivered | 26 | 2026-12-13 20:57:42
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'task_id': 'publish_kpis', 'start': '2026-12-13T12:00:00Z', 'limit': 10})
  > start=2026-12-13T12:28:23Z | end=2026-12-13T12:28:54Z | dag_id=shipment_marts | task_id=publish_kpis
  > task_id=publish_kpis | run_id=scheduled__2026-12-13T12:15:00Z | try_number=1 | state=success
- **E18** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE check_name = 'no_future_event_ts' ORDER BY 1 DESC LIMIT 8"})
  > 2026-12-13 12:28:16 | no_future_event_ts | raw.scan_events | FAIL | 42.0 | 0.0
  > 2026-12-13 11:28:46 | no_future_event_ts | raw.scan_events | PASS | 0.0 | 0.0
- **E19** (query_warehouse {'sql': 'SELECT * FROM mart.delivery_kpis ORDER BY 1 DESC LIMIT 6'})
  > 2026-12-13 13:00:00 | 3374 | 2257 | 0.8883 | 27.78 | 2026-12-13 13:28:48

## Usage
LLM calls: 13, input tokens: 141086, output tokens: 16452, tool calls: 25 (triage 7), wall time: 60.3s.
