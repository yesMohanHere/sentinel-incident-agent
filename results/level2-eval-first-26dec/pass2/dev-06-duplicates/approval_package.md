# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The unique_event_id data-quality check on raw.scan_events failed in the 10:15 and 11:15 scheduled shipment_marts runs (observed 34 then 115 duplicate event_ids against threshold 0), raising ALR-12131031-860; all other DQ checks (freshness, no_future_event_ts, not_null_hs_code, row_count_fct) still pass. |
| **Why** | The upstream vendor TrackHub Events API re-delivered a subset of scan events with the same event_id during its internal reprocessing, and our ingestor wrote them into raw.scan_events as additional rows tagged payload_version '3.0-replay', so the unique_event_id DQ gate now fails. |
| **What to change** | Wait, no change: Do not change code: the duplicates come from TrackHub's ongoing re-delivery, and every mart consumer already deduplicates on event_id. Wait for the vendor to finish reprocessing, then re-run the shipment_marts DAG and confirm the unique_event_id gate clears. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **First affected component** | `ext/trackhub-api` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do not change code: the duplicates come from TrackHub's ongoing re-delivery, and every mart consumer already deduplicates on event_id. Wait for the vendor to finish reprocessing, then re-run the shipment_marts DAG and confirm the unique_event_id gate clears. [E7] [E12] [E22]

Why this fixes it: The 115 duplicate event_ids are all payload_version '3.0-replay' rows that arrived from 09:35 onward, matching the vendor's announced re-delivery; nothing in our pipeline or repository changed. The only consumer path, staging.stg_scans, already keeps one row per event_id (ROW_NUMBER ... PARTITION BY event_id ORDER BY ingest_ts DESC), and mart.fct_shipments shows no duplicated tracking_ids, so no customer-facing data is wrong. Editing raw.scan_events by hand or adding a second dedup layer would not stop the vendor from re-delivering and would mask the gate that is correctly reporting the source condition. The gate should stay red until the source is clean.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: planned.

No file to edit: The root cause is the vendor's ongoing re-delivery, not our code; the repository already deduplicates on event_id in sql/stg_scans.sql, so no file edit removes the cause.

Confirm first:

- [ ] Confirm on the TrackHub status page that the re-delivery is still ongoing and get their expected completion time.
- [ ] Confirm mart.fct_shipments still has zero duplicated tracking_ids and that only unique_event_id is failing in ops.dq_results.

### Steps for the engineer

1. Confirm with the TrackHub status page that the re-delivery is still ongoing and note when it is marked resolved; do not edit raw.scan_events in the meantime.
2. While waiting, verify consumers stay protected: re-run the duplicate check on raw.scan_events and confirm mart.fct_shipments still has zero duplicated tracking_ids and that only unique_event_id fails in ops.dq_results.
3. Once TrackHub marks the reprocessing complete, re-run the shipment_marts DAG for the affected window (the scheduled runs from the 10:15 run onward, i.e. the runs whose dq_checks failed) so staging.stg_scans, mart.fct_shipments and the KPI tables are rebuilt from the settled source.
4. Confirm the unique_event_id check returns to PASS with observed=0.0 in ops.dq_results and that the alert ALR-12131031-860 can be closed.
5. If the vendor's re-delivery continues past the next few scheduled runs, or the duplicate count keeps growing after they declare completion, escalate to the vendor with the 3.0-replay row counts rather than patching our side.

### Impact of the change

No change is applied to any component. The shipment_marts DQ gate stays red and ALR-12131031-860 stays open until TrackHub finishes re-delivering; downstream marts remain correct because staging.stg_scans deduplicates on event_id. The cost of acting now (editing raw data or loosening the gate) would be hiding a live source condition and risking over-counts for any consumer that reads raw.scan_events directly.

Components touched: `ext/trackhub-api`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Duplicate rows keep accumulating in raw.scan_events while waiting, and any new consumer that does not deduplicate on event_id would over-count scan events. | medium | Keep the unique_event_id gate red and visible; confirm before closing that no new consumer reads raw.scan_events directly without the stg_scans dedup. |
| The vendor's reprocessing ends without a clear signal, so the gate stays red and the alert is left open longer than needed. | medium | Poll the TrackHub status page and re-run the duplicate query; close the alert only after unique_event_id returns PASS with observed=0.0. |
| Someone 'fixes' the alert by raising the unique_event_id threshold or deleting rows from raw.scan_events, hiding a real source problem. | low | State explicitly in the incident that the threshold stays at 0 and raw data is not hand-edited; the gate is doing its job. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) - COUNT(DISTINCT event_id) FROM raw.scan_events | Stops growing once TrackHub marks the reprocessing complete; then 0 after the vendor's correction or after the agreed cleanup. |
| ops.dq_results for check_name='unique_event_id' on the next scheduled shipment_marts run | status PASS with observed=0.0 and threshold=0.0. |
| SELECT COUNT(*) - COUNT(DISTINCT tracking_id) FROM mart.fct_shipments | 0 throughout, confirming consumers stayed protected while the gate was red. |

### Rollback

No change is applied, so there is nothing to roll back; if a follow-up cleanup of the 115 '3.0-replay' rows is later approved, it is reversed by re-ingesting those events from the vendor feed.

Roll back when: Not applicable to this wait action; if a later cleanup is performed, undo it if the unique_event_id check or row counts in raw.scan_events diverge from the expected 25079 distinct event_ids.

### Alternatives not chosen

- Delete the 115 duplicate rows from raw.scan_events now.: The vendor is still re-delivering, so the rows would reappear, and hand-editing raw data is not a repair from source.
- Raise the unique_event_id threshold or add a second dedup in the ingestor.: That hides a real source condition and adds code for a problem the vendor is already correcting; staging.stg_scans already deduplicates.

### Later

- Code change: Add a check or alert on the count of payload_version='3.0-replay' rows in raw.scan_events so a vendor replay is visible before the unique_event_id gate trips.
- Escalate: Ask TrackHub to confirm whether re-delivered events will be re-sent with a stable event_id and whether they will stop re-delivering after reprocessing, and to state the expected end time.
- Data correction: After the vendor confirms completion, decide with the data owner whether the 115 '3.0-replay' rows should be left in raw.scan_events (dedup on read already handles them) or removed by a controlled, reviewed delete of exactly those rows; do not do this while re-delivery is ongoing.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The upstream vendor TrackHub Events API re-delivered a subset of scan events with the same event_id during its internal reprocessing, and our ingestor wrote them into raw.scan_events as additional rows tagged payload_version '3.0-replay', so the unique_event_id DQ gate now fails. [E7] [E12] [E9]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E12] [E11]

## Detection
The DQ gate failure is not a blip: raw.scan_events holds 115 duplicated event_ids, all arriving from 09:35 onward, and the vendor status page says re-delivery is still ongoing at the investigation clock. [E1] [E11] [E7]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Duplicate event_ids are still landing in raw.scan_events (115 at the 11:29 check, up from 34 at 10:30) while the vendor's reprocessing is still ongoing, and the duplicates are already in the raw table consumers read. [E21] [E7] [E9]

## Impact
115 duplicate event_ids (each exactly 2 copies, identical content) sit in raw.scan_events, all ingested from 09:35 onward; the vendor is still re-delivering, so the count is growing. Downstream mart.fct_shipments currently shows no duplicated tracking_ids and all other DQ checks pass, so no customer-facing data is wrong yet, but any consumer that counts scan events without deduplicating on event_id will over-count until the duplicates are removed or filtered. [E12] [E11] [E20]

Affected components: `ext/trackhub-api`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: The duplicate records are confined to the raw scan_events table (tier 1 source, but the mart is unaffected: fct_shipments has 3401 rows and 3401 distinct tracking_ids, no duplicates, and is still updating). No pipeline run failed, no SLA breach is visible, and the DQ gate is the only consumer flagging it, so this is a contained data-quality issue with no downstream impact yet. [E20] [E5] [E21]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | ETA API managed-certificate expiry notice (20 days out, auto-renewal) is unrelated to duplicate scan events; no dependency on raw.scan_events and no mechanism linking it to the DQ failure. |

## Causal chain
1. TrackHub Events API begins re-delivering previously sent scan events during internal reprocessing, announcing it on its status page. (2026-12-13T09:35:00Z) [E7]
2. The re-delivered events arrive with the same event_id and are ingested into raw.scan_events as extra rows carrying payload_version '3.0-replay'. (2026-12-13T09:35:34Z) [E12] [E11]
3. Duplicate event_ids accumulate in raw.scan_events (24 in the 09:00 hour, 61 in the 10:00 hour, 30 in the 11:00 hour; 115 total). (2026-12-13T11:14:30Z) [E11] [E9]
4. The shipment_marts DQ task runs the unique_event_id check and fails with observed=34, then observed=115 against threshold 0. (2026-12-13T10:30:23Z) [E4] [E21]
5. The DQ gate failure raises alert ALR-12131031-860 on bq/ops.dq_results. (2026-12-13T10:31:23Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:35:34Z | First duplicate event_id (event_ts) appears in the 09:00 ingest hour | E11 |
| 2026-12-13T09:27:46Z | Last passing unique_event_id check before the failure | E21 |
| 2026-12-13T10:30:23Z | DQ check unique_event_id fails with observed=34 in the 10:15 scheduled run | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results | E1 |
| 2026-12-13T11:29:01Z | Next DQ run fails with observed=115 duplicate event_ids | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub re-delivered duplicate scan events during its internal reprocessing, so raw.scan_events holds duplicate event_ids and the unique_event_id gate fails.. Vendor status page announces ongoing re-delivery with the same id from 09:35; all 115 duplicate event_ids are tagged payload_version '3.0-replay', are identical in content, and first appear at 09:35:34, matching the announcement. [E7] [E12] [E11]
- **REFUTED**: Our own ingestion (dataflow/scan-stream or datastream/orders-cdc) duplicated records through retries or restarts.. scan-stream logs show only routine autoscaling with no errors or restarts, and the duplicates carry a distinct payload_version '3.0-replay' that the vendor's re-delivery explains; no pipeline run failed. [E15] [E12] [E5]
- **REFUTED**: A code change to the DQ check or scan_events model changed the check's semantics and produces false duplicate counts.. No commit or deploy touched dq_checks or the ingestor in the window (only a secret rotation, an IAM grant on mart and an eta-api deploy), and the duplicates are real rows in raw.scan_events. [E6] [E9]
- **REFUTED**: The eta-api TLS certificate expiry notice is part of the same incident.. It is a 20-day-out expiry notice with automatic renewal on an unrelated service with no dependency on scan_events. [E2]

## Confidence and gaps
Vendor status page, the '3.0-replay' payload_version tag on exactly the 115 duplicate rows, the matching 09:35 onset, and the absence of any of our own changes or pipeline failures all point to the same cause.

Playbooks used: data_quality_source, data_pipeline, application_code_defect, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, not acted on.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E6** (list_changes {'start': '2026-12-11T22:31:23Z'})
  > 2026-12-13T08:17:31Z [deploy] cloudrun/eta-api
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id.
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
- **E9** (query_warehouse {'sql': 'SELECT COUNT(*) AS total_rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows, MIN(ingest_ts) AS min_ingest, MAX(ingest_ts) AS max_ingest, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts FROM raw.scan_events'})
  > 25194 | 25079 | 115
- **E11** (query_warehouse {'sql': "WITH d AS (\n  SELECT event_id, COUNT(*) c, MIN(ingest_ts) first_ing, MAX(ingest_ts) last_ing, MIN(event_ts) ev_ts, COUNT(DISTINCT event_ts) n_ev_ts, COUNT(DISTINCT facility) n_fac, COUNT(DISTINCT payload_version) n_pv\n  FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1\n)\nSELECT date_trunc('hour', first_ing) AS first_ingest_hour, COUNT(*) AS dup_event_ids, MAX(c) AS max_copies, SUM(CASE WHEN n_ev_ts=1 AND n_fac=1 THEN 1 ELSE 0 END) AS identical_content, MIN(ev_ts) AS min_event_ts, MAX(ev_ts) AS max_event_ts\nFROM d GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 09:00:00 | 24 | 2 | 24
  > 2026-12-13 10:00:00 | 61 | 2 | 61
  > 2026-12-13 09:00:00 | 24 | 2 | 24 | 2026-12-13 09:35:34
  > 2026-12-13 11:00:00 | 30 | 2 | 30
- **E12** (query_warehouse {'sql': 'SELECT payload_version, COUNT(*) AS rows, COUNT(DISTINCT event_id) AS ids FROM raw.scan_events GROUP BY 1 ORDER BY 1'})
  > 3.0-replay | 115 | 115
  > 3.0 | 25079 | 25079
- **E15** (search_logs {'component': 'dataflow/scan-stream', 'start': '2026-12-13T08:00:00Z', 'limit': 20})
  > Autoscaling: raised the number of workers to 5
- **E20** (query_warehouse {'sql': 'SELECT COUNT(*) AS rows, COUNT(DISTINCT tracking_id) AS distinct_tracking, COUNT(*) - COUNT(DISTINCT tracking_id) AS dup_tracking, MAX(updated_at) AS max_updated FROM mart.fct_shipments'})
  > rows | distinct_tracking | dup_tracking | max_updated
  > 3401 | 3401 | 0 | 2026-12-13 11:25:31
- **E21** (query_warehouse {'sql': "SELECT run_ts, check_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= '2026-12-13T08:00:00' ORDER BY run_ts, check_name"})
  > 2026-12-13 11:29:01 | unique_event_id | FAIL | 115.0 | 0.0
  > 2026-12-13 10:30:23 | unique_event_id | FAIL | 34.0 | 0.0
  > 2026-12-13 11:29:01 | freshness_scans | PASS | 9.5 | 30.0
  > 2026-12-13 09:27:46 | unique_event_id | PASS | 0.0 | 0.0
- **E22** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;

## Usage
LLM calls: 11, input tokens: 113277, output tokens: 8194, tool calls: 27 (triage 7), wall time: 35.0s.
