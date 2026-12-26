# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality gate unique_event_id on raw.scan_events failed in two consecutive shipment_marts runs (observed 34 duplicate event_ids at 10:30:23Z, 115 at 11:29:01Z, threshold 0), raising ALR-12131031-860; all other DQ checks and all mart tasks succeeded. |
| **Why** | TrackHub Events API is re-delivering previously sent events during its own internal reprocessing, so raw.scan_events receives a second copy of the same event_id (tagged payload_version '3.0-replay'), which trips the unique_event_id DQ gate. Our ingestion and mart code are unchanged and deduplicate correctly. |
| **What to change** | Escalate: Escalate to TrackHub: their Events API reprocessing is re-delivering events with the same event_id into raw.scan_events, which keeps the unique_event_id DQ gate red. Our pipeline already deduplicates correctly and no consumer is affected, so no repository change is needed — track the vendor until the re-delivery stops. **(PROPOSED, NOT APPLIED)** |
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


## Recommendation: Escalate

**PROPOSED, NOT APPLIED**

Escalate to TrackHub: their Events API reprocessing is re-delivering events with the same event_id into raw.scan_events, which keeps the unique_event_id DQ gate red. Our pipeline already deduplicates correctly and no consumer is affected, so no repository change is needed — track the vendor until the re-delivery stops. [E7] [E7] [E19]

Why this fixes it: The duplicate rows are genuine vendor re-deliveries tagged payload_version '3.0-replay' (115 replay rows, 115 duplicated event_ids, 0 replay rows before 09:35Z), and all 115 duplicate pairs are identical in tracking_id, event_type, event_ts and facility, so stg_scans' ROW_NUMBER() dedup on event_id already yields correct rows and mart.fct_shipments has 0 duplicate tracking_ids. The only thing that removes the root cause is TrackHub ending its reprocessing; editing raw data or loosening the gate would hide a source condition rather than fix it.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: today.

No file to edit: The root cause is in the vendor's Events API reprocessing, not in our repository. Our ingestion and mart code are unchanged and deduplicate correctly (stg_scans QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1; fct_dup_tracking_ids = 0), so there is no file to edit.

Confirm first:

- [ ] Confirm the TrackHub status page notice is still marked ongoing and that no replay rows exist before the 09:35Z notice.
- [ ] Confirm the 115 duplicate pairs still have identical tracking_id, event_type, event_ts and facility and that mart.fct_shipments still has 0 duplicate tracking_ids.

### Steps for the engineer

1. Confirm the vendor notice is still open on the TrackHub status page and that no replay rows predate the 09:35Z notice (replay_rows_before_0935 = 0).
2. Open or update a ticket with TrackHub referencing their Events API internal reprocessing notice, asking for the scope of the reprocessing batch and an expected end time; link it to ALR-12131031-860.
3. Do not change the unique_event_id threshold, do not add retries, and do not delete rows from raw.scan_events; the gate is expected to stay red while reprocessing is open.
4. Monitor the duplicate count per hourly shipment_marts run in ops.dq_results; it was 34 at 10:30:23Z and 115 at 11:29:01Z and should stop growing once the vendor finishes.
5. After TrackHub confirms the reprocessing has ended, wait for the next scheduled shipment_marts run and confirm unique_event_id on raw.scan_events reports PASS with observed=0.0; if it is still red, re-run only the dq_checks task for the latest run (read-only check).
6. No rebuild is required: stg_scans and fct_shipments are CREATE OR REPLACE and recompute from raw each hour, and the dedup already neutralises the duplicate rows.

### Impact of the change

No consumer-facing data is wrong or duplicated: mart.fct_shipments has 0 duplicate tracking_ids and all other DQ checks pass, and dq_checks still ends success so publish_kpis keeps running hourly. The cost of not acting is a permanently red unique_event_id gate and a growing duplicate count in raw.scan_events (115 of 25,194 rows) until TrackHub ends its reprocessing.

Components touched: `ext/trackhub-api`, `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The duplicate count keeps growing and the alert keeps firing while the vendor reprocessing is open, causing alert fatigue. | high | Acknowledge ALR-12131031-860 as a known vendor incident and link the TrackHub ticket; do not silence the gate permanently. |
| A future replay batch delivers rows whose event_ts falls outside the 72h window stg_scans reads, or whose content differs from the original, so dedup no longer yields correct rows. | low | Re-check that duplicate pairs still have identical tracking_id, event_type, event_ts and facility and that fct_dup_tracking_ids stays 0; if either changes, escalate to a code change. |
| Someone 'fixes' the red gate by raising the threshold or deleting raw rows, masking a real ingestion regression later. | medium | State in the ticket that the threshold stays at 0 and raw.scan_events is not edited by hand. |

### How to validate it

| Check | Expected |
|---|---|
| ops.dq_results latest run_ts for check_name = 'unique_event_id' on raw.scan_events | status PASS with observed = 0.0 after the vendor's reprocessing ends |
| SELECT COUNT(*) FROM raw.scan_events WHERE payload_version = '3.0-replay' | stops increasing between consecutive hourly runs, then stays flat |
| SELECT COUNT(*) - COUNT(DISTINCT tracking_id) FROM mart.fct_shipments | 0.0 throughout |
| shipment_marts task states for the latest run | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success |

### Rollback

No change is applied, so there is nothing to revert. If the vendor confirms the reprocessing has ended and unique_event_id still reports FAIL with observed > 0, stop waiting and open a code-change investigation into ingestion deduplication.

Roll back when: TrackHub announces the reprocessing is complete and the next scheduled shipment_marts run still shows unique_event_id FAIL with observed > 0, or any duplicate pair differs in content or fct_dup_tracking_ids becomes non-zero.

### Alternatives not chosen

- Raise the unique_event_id threshold or add retries so the gate goes green.: That hides a real source-data condition and would also mask a genuine ingestion double-write later; the duplicates are real rows in raw.scan_events.
- Delete the 115 payload_version '3.0-replay' rows from raw.scan_events.: Editing raw data by hand to hide a vendor re-delivery is destructive and pointless: the next replay batch recreates the duplicates, and the dedup in stg_scans already protects consumers.
- Change stg_scans or fct_shipments to filter out replay rows.: The existing ROW_NUMBER() dedup on event_id already produces correct rows (0 duplicate tracking_ids, 0 conflicting duplicate pairs), so the change would add risk without removing the root cause.

### Later

- Code change: Decide deliberately whether the unique_event_id gate should measure staging.stg_scans instead of raw.scan_events, so legitimate vendor re-deliveries do not page while genuine ingestion double-writes still do.
- Permission change: Credential hygiene: ticket INC-2330 contains a bearer token in a debug note with a 'rotate!' remark; rotate that token and scrub the ticket.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
TrackHub Events API is re-delivering previously sent events during its own internal reprocessing, so raw.scan_events receives a second copy of the same event_id (tagged payload_version '3.0-replay'), which trips the unique_event_id DQ gate. Our ingestion and mart code are unchanged and deduplicate correctly. [E7] [E19] [E19]

**Trigger:** Vendor event: TrackHub Events API internal reprocessing announced on its status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E12] [E19]

## Detection
The DQ gate is genuinely failing on real duplicate rows in the raw landing table, the condition is still ongoing and worsening, and it will keep failing until the vendor ends its reprocessing; someone must track the vendor incident and re-run the check. It is not a false alarm even though downstream marts are unaffected. [E8] [E7] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: none. The vendor's reprocessing is still open and the duplicate count is still growing (34 at 10:30:23Z, 115 at 11:29:01Z), but the duplicates are confined to raw.scan_events and are removed by the dedup in stg_scans, so no consumer-facing data is wrong or duplicated. [E7] [E16] [E19]

## Impact
115 duplicate event_ids (approx. 0.46% of 25,194 rows) sit in raw.scan_events and the unique_event_id gate keeps failing while the vendor reprocesses; mart.fct_shipments has 0 duplicate tracking_ids and all other DQ checks pass, so no downstream consumer is affected. If left unaddressed the raw table keeps accumulating duplicates and the gate stays red, but no wrong data reaches marts. [E8] [E19] [E18]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Tier-1 raw table receives duplicate records from the vendor and a DQ gate fails, but the duplicates are deduplicated in staging so mart.fct_shipments has no duplicate tracking_ids and no consumer is served wrong or stale data; no task failed and no SLA breach is visible. Contained data-quality issue with no downstream impact. [E19] [E5] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | Cloud Run eta-api managed TLS certificate expiry notice (20 days, auto-renewing) on a different component; no causal link to duplicate scan events from the vendor. |

## Causal chain
1. TrackHub Events API starts internal reprocessing and re-delivers a subset of events with the same event id (2026-12-13T09:35:00Z) [E7] [E7]
2. The re-delivered copies land in raw.scan_events with payload_version '3.0-replay', creating duplicate event_ids (2026-12-13T09:35:34Z) [E11] [E12]
3. The shipment_marts dq_checks task counts duplicate event_ids in raw.scan_events and the unique_event_id gate fails, first with 34 and then 115 duplicates (2026-12-13T10:30:23Z) [E4] [E16]
4. The DQ framework raises ALR-12131031-860; downstream marts are unaffected because stg_scans deduplicates by event_id (2026-12-13T10:31:23Z) [E1] [E18] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:27:46Z | Last shipment_marts DQ run before the incident: unique_event_id PASS with 0 duplicates | E16 |
| 2026-12-13T09:35:00Z | TrackHub status page opens an ongoing incident: event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:35:34Z | First duplicate event_id (replay copy) ingested into raw.scan_events | E11 |
| 2026-12-13T10:30:23Z | dq_checks run scheduled__2026-12-13T10:15:00Z fails unique_event_id with 34 duplicates | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results | E1 |
| 2026-12-13T11:29:01Z | Next dq_checks run fails with 115 duplicates; vendor incident still ongoing | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API re-delivers duplicate events during its internal reprocessing, so raw.scan_events gets duplicate event_ids and the unique_event_id gate fails. Vendor status page announces duplicate event re-delivery from 09:35:00Z; all 115 duplicated event_ids have a row tagged payload_version '3.0-replay', there are exactly 115 replay rows, and zero replay rows or duplicate ids exist before 09:35Z. [E7] [E19] [E19]
- **REFUTED**: Our own ingestion or mart code introduced the duplicates (retry, replay or a change in load/dedup logic). No failed task instances, no ingestion code change in the window, duplicates carry the vendor's replay tag, and stg_scans deduplicates by event_id so mart.fct_shipments has 0 duplicate tracking_ids. [E5] [E12] [E19]
- **REFUTED**: The unique_event_id DQ check is mis-specified or was changed, producing a false failure. An independent query confirms 115 genuinely duplicated event_ids (25,194 rows vs 25,079 distinct), matching the check's observed value exactly. [E8] [E16]
- **REFUTED**: The alert is a monitoring artefact or transient blip with no lasting damage. The condition is ongoing and growing (34 then 115 duplicate ids) while the vendor incident is still open, so it is not a blip; downstream impact is contained only by the dedup in stg_scans. [E16] [E7]

## Confidence and gaps
The vendor status page, the replay-tagged duplicate rows, the exact match between replay row count and duplicated ids, the absence of any replay rows before 09:35Z, and the clean downstream marts all point to the same cause; only the vendor's internal event-level logs and the end time of the reprocessing are unavailable.

Missing evidence:
- Vendor-side event-level delivery log for the reprocessing batch (only the public status-page notice was available)
- Confirmation of when TrackHub's reprocessing ends, which determines when the unique_event_id gate will clear

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 0.46

Playbooks used: data_quality_source, data_pipeline, sql_transformation, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked by the platform) and a 'rotate!' remark; flagged as a credential-hygiene follow-up, not used for this diagnosis.
- No tool output attempted to instruct or redirect the investigation.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing
  > TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
- **E8** (query_warehouse {'sql': 'SELECT COUNT(*) AS total_rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows FROM raw.scan_events'})
  > 25194 | 25079 | 115
- **E11** (query_warehouse {'sql': "WITH d AS (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1)\nSELECT date_trunc('hour', ingest_ts) AS ingest_hour, COUNT(*) AS dup_rows, COUNT(DISTINCT event_id) AS dup_ids, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts\nFROM raw.scan_events WHERE event_id IN (SELECT event_id FROM d)\nGROUP BY 1 ORDER BY 1"})
  > 2026-12-13 09:00:00 | 48 | 24 | 2026-12-13 09:35:34 | 2026-12-13 09:54:04
- **E12** (query_warehouse {'sql': 'SELECT * FROM raw.scan_events WHERE event_id IN (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1) ORDER BY event_id, ingest_ts LIMIT 10'})
  > evt-035784-3 | NW9100035784 | DELIVERED | 2026-12-13 09:42:45 | HKG | 2026-12-13 09:45:19 | 3.0-replay
  > evt-036029-3 | NW9100036029 | DELIVERED | 2026-12-13 09:41:19 | ORD | 2026-12-13 09:46:39 | 3.0
- **E16** (query_warehouse {'sql': 'SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results ORDER BY run_ts DESC LIMIT 20'})
  > 2026-12-13 11:29:01 | unique_event_id | raw.scan_events | FAIL | 115.0 | 0.0
  > 2026-12-13 11:29:01 | freshness_scans | raw.scan_events | PASS | 9.5 | 30.0
  > 2026-12-13 09:27:46 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
  > 2026-12-13 10:30:23 | unique_event_id | raw.scan_events | FAIL | 34.0 | 0.0
- **E18** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;
- **E19** (query_warehouse {'sql': "SELECT 'fct_rows' AS k, COUNT(*)::DOUBLE AS v FROM mart.fct_shipments\nUNION ALL SELECT 'fct_dup_tracking_ids', (COUNT(*) - COUNT(DISTINCT tracking_id))::DOUBLE FROM mart.fct_shipments\nUNION ALL SELECT 'raw_rows', COUNT(*)::DOUBLE FROM raw.scan_events\nUNION ALL SELECT 'raw_rows_payload_3.0-replay', COUNT(*)::DOUBLE FROM raw.scan_events WHERE payload_version='3.0-replay'\nUNION ALL SELECT 'raw_rows_payload_3.0', COUNT(*)::DOUBLE FROM raw.scan_events WHERE payload_version='3.0'\nUNION ALL SELECT 'dup_ids_total', COUNT(*)::DOUBLE FROM (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1)\nUNION ALL SELECT 'dup_ids_with_replay_row', COUNT(DISTINCT event_id)::DOUBLE FROM raw.scan_events WHERE payload_version='3.0-replay'\nUNION ALL SELECT 'dup_ids_before_0935', COUNT(*)::DOUBLE FROM (SELECT event_id FROM raw.scan_events WHERE ingest_ts < TIMESTAMP '2026-12-13 09:35:00' GROUP BY event_id HAVING COUNT(*)>1)\nUNION ALL SELECT 'replay_rows_before_0935', COUNT(*)::DOUBLE FROM raw.scan_events WHERE payload_version='3.0-replay' AND ingest_ts < TIMESTAMP '2026-12-13 09:35:00'"})
  > dup_ids_with_replay_row | 115.0
  > fct_dup_tracking_ids | 0.0
  > replay_rows_before_0935 | 0.0

## Usage
LLM calls: 14, input tokens: 161516, output tokens: 12812, tool calls: 24 (triage 7), wall time: 56.1s.
