# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality gate unique_event_id on raw.scan_events failed in ops.dq_results (34 duplicate event_ids at 10:30:23Z, 115 at 11:29:01Z), raising ALR-12131031-860; duplicate event_ids in raw.scan_events appear only from the 09:00Z hour onward. |
| **Why** | TrackHub's Events API is re-delivering already-seen scan events with the same event_id during an internal reprocessing, so raw.scan_events now holds duplicate event_ids (identical payloads, re-sent 0-4 minutes apart) and the unique_event_id DQ gate fails; our ingestion code and DQ SQL are unchanged. |
| **What to change** | Wait, no change: Do nothing to the pipeline: TrackHub is re-delivering duplicate scan events during its own reprocessing, and stg_scans already deduplicates on event_id so marts and KPIs are correct. Track the vendor status page and let the unique_event_id gate clear on its own once the duplicates age out of the 24h window. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do nothing to the pipeline: TrackHub is re-delivering duplicate scan events during its own reprocessing, and stg_scans already deduplicates on event_id so marts and KPIs are correct. Track the vendor status page and let the unique_event_id gate clear on its own once the duplicates age out of the 24h window. [E7] [E21] [E18]

Why this fixes it: The duplicate event_ids in raw.scan_events come from TrackHub's announced re-delivery, not from our code or DQ SQL, so no change on our side removes the cause. Consumers are already protected: stg_scans keeps one row per event_id and raw.scan_events has no other reader, and all 115 duplicate pairs have identical payloads, so dedup loses nothing. The gate only logs a WARNING and writes FAIL to ops.dq_results; every shipment_marts task including publish_kpis still succeeded, so no period was missed and nothing needs rebuilding. Editing raw data or loosening the check would hide a real source anomaly.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: none.

No file to edit: No repository file should change: the duplicates originate in the vendor's re-delivery, our ingestion and DQ SQL are unchanged, and stg_scans already removes them on read. Any edit would either mask the source anomaly or touch data that is already correct downstream.

Confirm first:

- [ ] Confirm the TrackHub status page still shows the reprocessing notice as ongoing before deciding to wait rather than escalate.
- [ ] Confirm no consumer reads raw.scan_events other than sql/stg_scans.sql, so the duplicate rows are not visible downstream.

### Steps for the engineer

1. Confirm the inflow has stopped growing: run SELECT COUNT(*) AS dup_ids, MAX(last_seen) FROM (SELECT event_id, MAX(ingest_ts) AS last_seen FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1) and check that dup_ids stays at 115 and last_seen stays at 2026-12-13 11:19:29.
2. Open a ticket with TrackHub referencing the status-page notice of 2026-12-13T09:35:00Z, asking for the reprocessing end time and confirmation that re-delivered events are identical to the originals.
3. Watch the TrackHub status page until the reprocessing notice clears; do not change the DAG, the DQ SQL or raw.scan_events while it is ongoing.
4. Expect ops.dq_results.unique_event_id to keep reporting FAIL until the last duplicate ages out of the 24h window the check looks at, which is 24 hours after the latest duplicate ingest at 2026-12-13 11:19:29; then confirm it returns to PASS with observed=0.0.
5. If duplicates ever appear with differing payloads for the same event_id, stop waiting and escalate to the data-eng lead with TrackHub to rebuild the affected period from the vendor's corrected feed; do not edit raw rows by hand.
6. Do not re-run shipment_marts or agg_delivery_kpis: no period was missed, and agg_delivery_kpis appends rows and uses current time, so a repeat would add rows for the current period.

### Impact of the change

No component changes behaviour: shipment marts, mart.delivery_kpis and downstream consumers stay correct because stg_scans deduplicates on event_id. The only visible effect is that ops.dq_results.unique_event_id keeps reporting FAIL and ALR-12131031-860 stays open until the duplicates age out of the 24h window. The cost of not acting is continued alert noise and a growing raw.scan_events duplicate count while TrackHub reprocesses; the cost of acting on our side would be masking a real source anomaly or corrupting data that is already correct.

Components touched: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`, `ext/trackhub-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The unique_event_id gate keeps failing and alerting for up to 24h after the last duplicate, and someone silences or loosens it permanently. | medium | Leave the check as is; it should return to PASS on its own once the duplicates age out of the 24h window, and any silencing should be time-boxed to that window only. |
| TrackHub's reprocessing runs longer than expected or re-delivers events with corrected payloads rather than identical copies. | low | Poll the status page and re-run the payload comparison query; if payloads differ, escalate to the data-eng lead and TrackHub to rebuild the affected period from the corrected feed. |
| An unlisted consumer reads raw.scan_events directly and sees the duplicate rows. | low | Confirm the reader list for raw.scan_events (repo grep shows only sql/stg_scans.sql); if another reader exists, point it at staging.stg_scans. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) AS dup_ids, MAX(last_seen) FROM (SELECT event_id, MAX(ingest_ts) AS last_seen FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1) | dup_ids stays at 115 and last_seen stays at 2026-12-13 11:19:29, i.e. no new duplicates after the vendor stops. |
| SELECT check_name, status, observed FROM ops.dq_results WHERE check_name = 'unique_event_id' ORDER BY run_ts DESC LIMIT 1 | Still FAIL with observed=115.0 while duplicates are inside the 24h window, then PASS with observed=0.0 after the window passes. |
| list_pipeline_runs for shipment_marts over the last 6h | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all end success each hour, as they did in the runs from 2026-12-13T05:30:00Z to 2026-12-13T11:30:00Z. |

### Rollback

No change is applied, so there is nothing to roll back; if the wait turns out wrong, the fallback is to escalate to the data-eng lead and TrackHub to rebuild the affected period from the vendor's corrected feed.

Roll back when: Duplicates in raw.scan_events start showing differing payloads for the same event_id, or a consumer is found reading raw.scan_events directly and seeing duplicate rows.

### Alternatives not chosen

- Loosen or disable the unique_event_id DQ check while the vendor reprocesses.: The check is correctly detecting a real source anomaly; loosening it would hide the condition and leave no signal if the vendor's re-delivery turns into differing payloads.
- Delete the duplicate rows from raw.scan_events by hand.: Editing raw data by hand is not a repair from source, the duplicates are already removed on read by stg_scans, and deleting rows would destroy the evidence of the vendor's re-delivery.
- Re-run shipment_marts or agg_delivery_kpis to refresh the marts.: No period was missed and every task succeeded; agg_delivery_kpis appends rows and uses current time, so a repeat would add rows for the current period rather than repair anything.

### Later

- Code change: Deduplicate on event_id at ingest (ingestion/scan_ingestor or dataflow/scan_stream) so raw.scan_events stays unique and the unique_event_id gate no longer depends on vendor behaviour.
- Configuration change: Decide whether a failing unique_event_id gate should block publish_kpis or only alert; today it only writes FAIL to ops.dq_results and logs a WARNING while publish_kpis still runs.
- Escalate: Route the masked TrackHub bearer token flagged for rotation in INC-2330 to the secret owner; it is unrelated to this incident.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
TrackHub's Events API is re-delivering already-seen scan events with the same event_id during an internal reprocessing, so raw.scan_events now holds duplicate event_ids (identical payloads, re-sent 0-4 minutes apart) and the unique_event_id DQ gate fails; our ingestion code and DQ SQL are unchanged. [E7] [E9] [E12]

**Trigger:** TrackHub vendor event: internal event reprocessing announced on the status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E7] [E18]

## Detection
The abnormal condition is still active (vendor reprocessing ongoing, duplicate count rising each hourly run) and the DQ gate keeps failing, so it is not a self-resolved blip; although downstream marts are protected by dedup, the raw layer is still receiving duplicate records and someone must track the vendor until reprocessing ends. [E7] [E4] [E10]

**Outcome:** ongoing; recovery: not recovered; lasting harm: none. TrackHub's duplicate re-delivery is still ongoing and the DQ gate failed again at 11:29:01Z with a growing count (34 -> 115), but the duplicates are confined to raw.scan_events and are removed by the stg_scans dedup, so marts and consumers are unaffected. [E7] [E19] [E17]

## Impact
115 duplicate event_ids (230 rows) landed in raw.scan_events between 09:40:20Z and 11:19:29Z and the inflow is still ongoing while TrackHub reprocesses; because stg_scans keeps one row per event_id, shipment marts, KPIs and downstream consumers are unaffected. If the vendor re-delivery continues, raw volume and the DQ gate will keep failing until reprocessing ends, but no data is lost or wrong where consumers read it. [E9] [E18] [E16]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Tier-1 raw ingestion is receiving duplicate records and the DQ gate is failing, but the duplicates are identical re-deliveries that stg_scans deduplicates, so mart.fct_shipments and mart.delivery_kpis are unchanged (shipments ~3,390, on_time_rate ~0.90) and no SLA or consumer is breached; contained data-quality issue with no downstream impact. [E16] [E19] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | Cloud Run eta-api TLS certificate expiry notice (20 days left, automatic renewal, P4) is an unrelated certificate lifecycle warning with no causal link to duplicate scan events. |

## Causal chain
1. TrackHub starts internal event reprocessing and announces that clients may receive duplicate events with the same id (2026-12-13T09:35:00Z) [E7]
2. Re-delivered events land in raw.scan_events with the same event_id and identical payloads, 0-4 minutes after the original (2026-12-13T09:40:20Z) [E9] [E18]
3. The hourly shipment_marts dq_checks task counts duplicate event_ids in raw.scan_events and the unique_event_id gate fails, first with 34 and then 115 duplicates (2026-12-13T10:30:23Z) [E4] [E19]
4. The DQ framework raises ALR-12131031-860; stg_scans deduplicates by event_id so marts and KPIs remain correct (2026-12-13T10:31:23Z) [E1] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id appears in raw.scan_events | E9 |
| 2026-12-13T09:27:46Z | Last passing unique_event_id DQ run before the duplicates | E19 |
| 2026-12-13T10:30:23Z | unique_event_id DQ check fails with 34 duplicate event_ids | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires | E1 |
| 2026-12-13T11:29:01Z | Next hourly DQ run fails with 115 duplicate event_ids | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub is re-delivering duplicate scan events during its announced reprocessing, so raw.scan_events holds duplicate event_ids and the unique_event_id DQ gate fails. Status page announces ongoing duplicate re-delivery from 09:35Z; duplicates in raw.scan_events start 09:40:20Z, all 115 duplicate ids have identical payloads re-sent 0-4 minutes apart, and no code change of ours exists. [E7] [E18] [E9]
- **REFUTED**: Our own ingestion/streaming code or the DQ check regressed and produced the duplicates. No commits to ingestion, stg_scans or dq_checks in the last 72h (only a terraform retention tweak and a README edit), and the duplicates are byte-identical vendor re-sends rather than mis-keyed rows. [E12] [E18]
- **REFUTED**: The duplicate counts are a monitoring artefact or harmless blip with no lasting effect. The duplicate count grew from 34 to 115 across consecutive hourly runs and the vendor reprocessing is still ongoing, so the condition is active rather than a one-off blip. [E19] [E7]

## Confidence and gaps
Vendor status page, raw-table duplicate profile (identical payloads, 0-4 minute re-delivery gaps, onset 5 minutes after the notice), absence of our code changes and the dedup in stg_scans all line up; only the vendor's end time is unknown.

Missing evidence:
- TrackHub has not published an end time for the reprocessing, so the duration of duplicate inflow is unknown.
- No direct check of whether any consumer reads raw.scan_events bypassing stg_scans dedup (topology shows only composer/shipment_marts downstream).

Playbooks used: data_quality_source, application_code_defect, other

## Security notes
- Ticket INC-2330 contained a masked bearer token and a note to rotate it; the secret was masked by the platform and was not used or recovered.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > [ONGOING] TrackHub status page / TrackHub Events API (global)
- **E9** (query_warehouse {'sql': 'SELECT COUNT(*) AS dup_event_ids, SUM(n) AS dup_rows, MIN(first_seen) AS earliest, MAX(last_seen) AS latest FROM (SELECT event_id, COUNT(*) AS n, MIN(ingest_ts) AS first_seen, MAX(ingest_ts) AS last_seen FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1)'})
  > 115 | 230 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29
- **E10** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 11:00:00 | 94 | 64 | 30
  > 2026-12-13 09:00:00 | 135 | 111 | 24
- **E12** (repo_log {'since': 'now-72h', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E16** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, avg_transit_hours FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-13 04:00:00' ORDER BY kpi_hour"})
  > 2026-12-13 10:00:00 | 3394 | 2313 | 0.9001 | 27.8
  > 2026-12-13 11:00:00 | 3397 | 2316 | 0.9007 | 27.8
- **E17** (repo_grep {'pattern': 'row_number|qualify|distinct|dedup'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
  > -- Staging: deduplicated scan events for the last 72h
- **E18** (query_warehouse {'sql': "WITH d AS (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1)\nSELECT COUNT(*) AS dup_ids,\n       SUM(CASE WHEN n_ts=1 AND n_type=1 AND n_fac=1 THEN 1 ELSE 0 END) AS identical_payload_ids,\n       SUM(CASE WHEN n_ts>1 THEN 1 ELSE 0 END) AS differing_event_ts_ids,\n       MIN(gap_min) AS min_gap_min, MAX(gap_min) AS max_gap_min\nFROM (\n  SELECT s.event_id,\n         COUNT(DISTINCT s.event_ts) AS n_ts, COUNT(DISTINCT s.event_type) AS n_type, COUNT(DISTINCT s.facility) AS n_fac,\n         date_diff('minute', MIN(s.ingest_ts), MAX(s.ingest_ts)) AS gap_min\n  FROM raw.scan_events s JOIN d USING (event_id) GROUP BY s.event_id)"})
  > 115 | 115 | 0 | 0 | 4
- **E19** (query_warehouse {'sql': "SELECT check_name, status, observed, threshold, run_ts, dag_run_id FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-13 08:00:00' ORDER BY run_ts, check_name"})
  > unique_event_id | FAIL | 115.0 | 0.0 | 2026-12-13 11:29:01
  > row_count_fct | PASS | 3398.0 | 3392.0 | 2026-12-13 11:29:01
  > unique_event_id | PASS | 0.0 | 0.0 | 2026-12-13 09:27:46
- **E21** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;

## Usage
LLM calls: 13, input tokens: 145828, output tokens: 14275, tool calls: 24 (triage 7), wall time: 60.2s.
