# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Data-quality check 'unique_event_id' on raw.scan_events failed in ops.dq_results: duplicate event_ids rose from 34 at the 10:30Z run to 115 at the 11:29Z run, raising alert ALR-12131031-860. |
| **Why** | TrackHub (the scan-event vendor) is internally reprocessing a subset of events and re-delivering them with the same event_id; the replayed copies land in raw.scan_events tagged payload_version '3.0-replay', creating duplicate event_ids that trip the unique_event_id DQ gate. |
| **What to change** | Escalate: Escalate to TrackHub for an ETA and confirmation that the replayed events are identical re-deliveries, and wait: no repository, config or data change is needed because staging already deduplicates on event_id and the marts are correct. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Escalate

**PROPOSED, NOT APPLIED**

Escalate to TrackHub for an ETA and confirmation that the replayed events are identical re-deliveries, and wait: no repository, config or data change is needed because staging already deduplicates on event_id and the marts are correct. [E7] [E19] [E20]

Why this fixes it: The duplicate event_ids are TrackHub's own re-delivery during its internal reprocessing (status notice at 09:35Z, replay rows tagged 3.0-replay from 09:40:20Z). The only place the duplicates exist is raw.scan_events; staging.stg_scans already keeps one row per event_id, so the marts and the DQ task are unaffected and no re-run is required. The root cause is at the vendor, so the action is to get them to finish and confirm the replay payloads, not to edit our pipeline or raw data.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: today.

No file to edit: The root cause is the vendor's event re-delivery, not our code. Staging already deduplicates on event_id and the marts are correct, so no repository file should change.

Confirm first:

- [ ] Confirm the 3.0-replay payload_version is set by TrackHub's API response and not stamped by our own ingestor.
- [ ] Confirm the replayed copies are identical re-deliveries (same tracking_id, event_type, facility) before treating the marts as correct.
- [ ] Get an ETA from TrackHub for the reprocessing to finish.

### Steps for the engineer

1. Open or escalate a ticket with TrackHub referencing the 09:35Z status notice, asking for an ETA for the reprocessing to finish and confirmation that replayed copies carry the same tracking_id, event_type and facility as the originals.
2. Confirm the 3.0-replay tag comes from TrackHub's payload (parser copies payload_version from the API response) and is not stamped by our own poller; if our ingestor is labelling re-polls, stop and re-diagnose.
3. Compare the non-key columns of the 115 duplicated event_ids between their 3.0 and 3.0-replay rows; if any business field differs, hold the marts and get TrackHub to state which copy is authoritative before rebuilding staging.stg_scans and mart.fct_shipments.
4. Leave the unique_event_id gate and alert ALR-12131031-860 as they are; do not raise the threshold, silence the alert, or delete 3.0-replay rows from raw.scan_events.
5. Do not re-run or backfill shipment_marts: the hourly runs already produced correct marts, and agg_delivery_kpis adds rows and uses the current time, so a repeat would write wrong rows for the current period.
6. After TrackHub confirms the replay has stopped, verify ops.dq_results returns to PASS for unique_event_id once the duplicated rows leave the 24h window, and that fct_shipments row count still equals distinct tracking_id count.

### Impact of the change

No change to our components: staging.stg_scans, mart.fct_shipments and mart.delivery_kpis keep producing correct results and all shipment_marts task instances continue to succeed. The cost of not acting is that the unique_event_id gate and alert ALR-12131031-860 stay red and the duplicate count in raw.scan_events keeps growing until TrackHub finishes.

Components touched: `ext/trackhub-api`, `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The unique_event_id gate and alert ALR-12131031-860 stay red for roughly 24h after the last replay row, and the duplicate count may keep growing while TrackHub reprocesses. | high | Treat the gate as a replay-volume signal, not a data error; keep the ticket open with TrackHub and re-check ops.dq_results after their ETA. |
| The replayed payloads may differ from the originals in business fields, in which case staging's latest-wins dedup would silently prefer the replay copy. | medium | Compare non-key columns of the 115 duplicated event_ids between 3.0 and 3.0-replay before closing; if they differ, hold the marts and rebuild from the authoritative version. |
| Someone may be tempted to delete the 3.0-replay rows from raw.scan_events or raise the DQ threshold to clear the alert. | medium | Explicitly do neither: raw is the landing zone, dedup belongs on read in staging, and raising the threshold would hide a real replay signal. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM mart.fct_shipments vs COUNT(DISTINCT tracking_id) | Equal counts (3401 and 3401 at the last check), confirming no duplication reached the mart. |
| SELECT status, observed FROM ops.dq_results WHERE check_name = 'unique_event_id' ORDER BY run_ts DESC LIMIT 1 | PASS with observed 0 once the replay has stopped and the duplicated rows have left the 24h window. |
| list_pipeline_runs for shipment_marts over the last 6h | All task instances success, including dq_checks and publish_kpis. |
| Compare non-key columns of duplicated event_ids between payload_version 3.0 and 3.0-replay | Identical tracking_id, event_type and facility for every duplicated event_id. |

### Rollback

No change is applied, so there is nothing to roll back; if the comparison shows differing business fields, stop the marts and rebuild staging.stg_scans and mart.fct_shipments from the authoritative copy.

Roll back when: Duplicated event_ids show a different event_ts or different business fields, or any shipment_marts task starts failing, or fct_shipments row count diverges from distinct tracking_id count.

### Alternatives not chosen

- Delete the 3.0-replay rows from raw.scan_events to clear the gate.: Destructive edit of the landing zone; the duplicates are the vendor's re-delivery and staging already deduplicates on read, so deleting raw rows removes evidence without fixing anything.
- Raise the unique_event_id threshold or silence the alert.: Hides a real source-data signal and does not address the vendor's re-delivery; the gate is currently the only measure of replay volume.
- Re-run or backfill shipment_marts to repair the marts.: The marts are already correct (fct_shipments 3401 rows for 3401 distinct tracking_ids, all tasks success), and agg_delivery_kpis adds rows using the current time, so a repeat would write wrong rows for the current period.

### Later

- Configuration change: Decide with the data-quality owner whether unique_event_id belongs on staging.stg_scans (post-dedup) or should stay on raw.scan_events as a replay-volume signal, since the vendor contract permits duplicate event_ids on re-delivery.
- Code change: Have the ingestor record the vendor's replay indicator or a first-seen timestamp so a re-delivery episode is visible without a DQ failure.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
TrackHub (the scan-event vendor) is internally reprocessing a subset of events and re-delivering them with the same event_id; the replayed copies land in raw.scan_events tagged payload_version '3.0-replay', creating duplicate event_ids that trip the unique_event_id DQ gate. [E7] [E20] [E11]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on its status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E7] [E12]

## Detection
The DQ gate is genuinely failing on real duplicate rows in the raw table, the vendor reprocessing is still ongoing, and the gate will stay red until someone acts (dedup at ingest or waiting out the replay), so this is not a false alarm. [E4] [E7] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: none. Duplicate event_ids are still being re-delivered into raw.scan_events (last replay row at 11:19:29Z, DQ gate still FAIL at 11:29:01Z with 115 duplicates), but staging deduplicates on event_id and the marts show no duplication or failed runs. [E15] [E20] [E14]

## Impact
115 event_ids are duplicated in raw.scan_events (payload_version 3.0 and 3.0-replay), and the unique_event_id gate stays FAIL while TrackHub's reprocessing continues. Downstream is protected: staging.stg_scans deduplicates by event_id, mart.fct_shipments has 3401 rows for 3401 distinct tracking_ids, and no task instance failed. If the replay continues, the duplicate count and the red gate will grow until the vendor finishes or ingest dedup is added. [E12] [E14] [E19]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Contained data-quality issue in a tier-1 raw table: the DQ gate is red and the vendor replay is ongoing, but no pipeline run failed, staging deduplicates on event_id, and mart row counts and other DQ checks still pass, so there is no customer-facing wrong data or SLA breach. [E5] [E19] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | Cloud Run eta-api TLS certificate expiry notice (20 days, auto-renewing) is unrelated to duplicate scan events; the eta-api deploy at 08:17Z is a feature change with no link to raw.scan_events. |

## Causal chain
1. TrackHub begins internal reprocessing and re-delivers a subset of events with the same event_id (status page notice at 09:35Z). (2026-12-13T09:35:00Z) [E7] [E7]
2. Replayed copies land in raw.scan_events with payload_version '3.0-replay', first at 09:40:20Z, alongside the original '3.0' rows with identical event_ts. (2026-12-13T09:40:20Z) [E20] [E11]
3. Duplicate event_ids accumulate in raw.scan_events (24 in the 09:00 ingest hour, 61 in 10:00, 30 in 11:00). (2026-12-13T10:00:00Z) [E10] [E10]
4. The shipment_marts DQ task counts duplicates and fails unique_event_id (34 at 10:30Z, 115 at 11:29Z), raising the alert. (2026-12-13T10:30:23Z) [E4] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:40:20Z | First '3.0-replay' duplicate row lands in raw.scan_events | E20 |
| 2026-12-13T09:27:46Z | Last passing unique_event_id DQ run before the duplicates | E15 |
| 2026-12-13T10:30:23Z | DQ check unique_event_id fails with 34 duplicates | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires | E1 |
| 2026-12-13T11:29:01Z | DQ check still failing with 115 duplicates | E15 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub is re-delivering duplicate scan events during its announced reprocessing, so raw.scan_events contains duplicate event_ids and the unique_event_id gate fails.. Status page announces duplicate re-delivery at 09:35Z; duplicates carry payload_version '3.0-replay', first landed 09:40:20Z, and the DQ gate fails on exactly those duplicates. [E7] [E12] [E20]
- **REFUTED**: Our own ingestion/streaming code introduced duplicate writes into raw.scan_events.. No ingestion change near the onset (only an eta-api feature deploy and an unrelated IAM grant), no failed runs, and the duplicates are explicitly tagged '3.0-replay' matching the vendor's announced re-delivery. [E6] [E5] [E12]
- **REFUTED**: The DQ check mis-computes duplicates (false positive).. Direct query on raw.scan_events shows 115 event_ids each appearing twice with identical event_ts, so the duplicates are real. [E11] [E12]
- **REFUTED**: Duplicate rows propagated into shipment marts and corrupted downstream metrics.. staging.stg_scans deduplicates by event_id, mart.fct_shipments has 3401 rows for 3401 distinct tracking_ids, and row_count_fct/not_null_hs_code/freshness_scans all PASS. [E19] [E14] [E15]

## Confidence and gaps
Vendor status page, payload_version tagging, first-landed timestamps and the DQ failure all line up; the only residual uncertainty is whether any mart model other than fct_shipments/delivery_kpis could be affected by the duplicates.

Missing evidence:
- No direct inspection of every mart model's SQL to confirm none of them reads raw.scan_events without going through staging.stg_scans.
- No confirmation from TrackHub of when the reprocessing will end, so the final duplicate count is unknown.

Playbooks used: data_quality_source, application_code_defect, sql_transformation, data_pipeline

## Security notes
- Ticket INC-2330 and INC-2291 contained masked credentials/personal data ([MASKED:token], [MASKED:email], [MASKED:phone]); these were treated as data only and not used.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E6** (list_changes {'start': '2026-12-11T22:31:23Z'})
  > 2026-12-13T08:17:31Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > Event re-delivery during internal reprocessing
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
  > Clients may receive duplicate events with the same id.
- **E10** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS ingest_hr, COUNT(*) AS rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts FROM raw.scan_events GROUP BY 1 ORDER BY 1 DESC LIMIT 30", 'max_rows': 40})
  > 2026-12-13 10:00:00 | 183 | 122 | 61 | 2026-12-13 09:55:15 | 2026-12-13 10:54:21
  > 2026-12-13 09:00:00 | 135 | 111 | 24 | 2026-12-13 08:55:01 | 2026-12-13 09:54:04
- **E11** (query_warehouse {'sql': 'SELECT event_id, COUNT(*) AS n, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest, COUNT(DISTINCT event_ts) AS distinct_ts, COUNT(DISTINCT payload_version) AS versions, MIN(payload_version) AS pv FROM raw.scan_events GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY n DESC, first_ingest LIMIT 20', 'max_rows': 25})
  > evt-041517-3 | 2 | 2026-12-13 09:40:20 | 2026-12-13 09:41:27 | 1 | 2 | 3.0
- **E12** (query_warehouse {'sql': 'WITH d AS (SELECT event_id FROM raw.scan_events GROUP BY 1 HAVING COUNT(*)>1) SELECT payload_version, COUNT(*) AS rows, COUNT(DISTINCT event_id) AS ids FROM raw.scan_events WHERE event_id IN (SELECT event_id FROM d) GROUP BY 1 ORDER BY 1', 'max_rows': 20})
  > 3.0-replay | 115 | 115
  > 3.0 | 115 | 115
- **E14** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, COUNT(*) AS rows, COUNT(DISTINCT tracking_id) AS distinct_tracking, MAX(updated_at) AS max_ts FROM mart.fct_shipments UNION ALL SELECT 'delivery_kpis', COUNT(*), COUNT(DISTINCT kpi_hour), MAX(computed_at) FROM mart.delivery_kpis UNION ALL SELECT 'dq_results', COUNT(*), COUNT(DISTINCT check_name), MAX(run_ts) FROM ops.dq_results UNION ALL SELECT 'scan_events_dlq', COUNT(*), COUNT(DISTINCT error), MAX(ingest_ts) FROM raw.scan_events_dlq", 'max_rows': 20})
  > fct_shipments | 3401 | 3401 | 2026-12-13 11:25:31
- **E15** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= '2026-12-13T06:00:00Z' ORDER BY run_ts DESC, check_name LIMIT 40", 'max_rows': 45})
  > 2026-12-13 11:29:01 | unique_event_id | raw.scan_events | FAIL | 115.0 | 0.0
  > 2026-12-13 11:29:01 | row_count_fct | mart.fct_shipments | PASS | 3398.0 | 3392.0
  > 2026-12-13 09:27:46 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
- **E19** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
  > -- Staging: deduplicated scan events for the last 72h
- **E20** (query_warehouse {'sql': "SELECT payload_version, COUNT(*) AS rows, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest, COUNT(DISTINCT event_id) AS ids FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T09:00:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 20})
  > 3.0-replay | 115 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29 | 115

## Usage
LLM calls: 14, input tokens: 171699, output tokens: 13103, tool calls: 24 (triage 7), wall time: 60.2s.
