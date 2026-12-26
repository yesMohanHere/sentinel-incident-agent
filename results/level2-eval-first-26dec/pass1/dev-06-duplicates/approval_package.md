# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality check 'unique_event_id' on raw.scan_events fails in the shipment_marts DAG's dq_checks task, with the duplicate count growing from 34 to 115 across consecutive scheduled runs; the alert fired on ops.dq_results. |
| **Why** | TrackHub (the upstream scan-event vendor) is re-delivering previously sent events during an internal reprocessing, so raw.scan_events receives a second copy of 115 event_ids tagged payload_version '3.0-replay'; the unique_event_id DQ check therefore fails. |
| **What to change** | Wait, no change: Do not change code or raw data: TrackHub is still re-delivering events and has told clients to deduplicate on event_id. Wait for the vendor's reprocessing to end, then re-run the shipment_marts DAG so the DQ gate clears on its own. **(PROPOSED, NOT APPLIED)** |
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


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do not change code or raw data: TrackHub is still re-delivering events and has told clients to deduplicate on event_id. Wait for the vendor's reprocessing to end, then re-run the shipment_marts DAG so the DQ gate clears on its own. [E7] [E16] [E24]

Why this fixes it: The duplicates are the vendor's re-delivery, tagged payload_version '3.0-replay', and the vendor status page is still ongoing with the explicit instruction that consumers deduplicate on event id. Our marts already deduplicate (stg_scans keeps one row per event_id, and fct_shipments shows 3401 rows / 3401 distinct tracking_ids), so no consumer is producing wrong output. Editing raw.scan_events by hand would fight an ongoing re-delivery and would be repeated as new copies land; the smallest correct action is to let the producer finish and then rebuild the affected period.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: planned.

No file to edit: No repository file needs to change: the marts already deduplicate on event_id in sql/stg_scans.sql, and the duplicate rows originate from the vendor's ongoing re-delivery, not from our code or configuration.

Confirm first:

- [ ] Confirm with TrackHub that the reprocessing has ended before re-running shipment_marts.
- [ ] Confirm no raw.scan_events consumer other than stg_scans reads the table without deduplicating on event_id.

### Steps for the engineer

1. Confirm with TrackHub (status page / support ticket) that the reprocessing has ended and ask for the list of re-delivered event ids and the expected end time.
2. While it is ongoing, leave raw.scan_events untouched and do not raise the unique_event_id threshold; the DQ gate failing is the correct signal.
3. Once the vendor confirms completion, check that no new '3.0-replay' rows have landed in raw.scan_events for at least one poll interval.
4. Re-run the shipment_marts DAG (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) for the affected hours so the DQ result and marts are rebuilt from the settled raw data.
5. If the vendor's re-delivery continues past their stated end time, escalate to the vendor with the duplicate counts per hour (24 / 61 / 30 extra rows) as evidence.

### Impact of the change

No change is applied. raw.scan_events keeps the 115 duplicate event_ids until TrackHub's reprocessing ends, and the unique_event_id DQ gate keeps failing on each scheduled shipment_marts run. Downstream marts are unaffected because stg_scans deduplicates on event_id. The cost of not acting is a continued red DQ gate and alert noise; the cost of acting now would be editing raw data while the vendor is still re-delivering.

Components touched: `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The vendor's reprocessing runs longer than expected or re-delivers more events, keeping the DQ gate red and delaying the marts. | medium | Track the duplicate count per hour in raw.scan_events; escalate to TrackHub if it keeps growing past their stated end time. |
| A raw.scan_events consumer other than stg_scans reads the table without deduplicating and double-counts the 115 replayed events. | medium | Before closing the incident, list the jobs reading raw.scan_events and confirm each deduplicates on event_id; the follow-up adds protection where it does not. |
| Waiting leaves the alert open and the DQ gate failing for longer than necessary. | high | Accept the failing gate as the correct signal for the duration, and re-run shipment_marts as soon as the vendor confirms completion so the gate clears. |

### How to validate it

| Check | Expected |
|---|---|
| Query raw.scan_events for rows with payload_version = '3.0-replay' after the vendor confirms completion. | No new '3.0-replay' rows arrive after the vendor's stated end time. |
| Re-run shipment_marts and read the dq_checks log line for unique_event_id. | The check passes (observed=0.0 against threshold=0.0) once the affected period is rebuilt. |
| Compare mart.fct_shipments row count and distinct tracking_id count after the re-run. | 3401 rows / 3401 distinct tracking_ids, unchanged from before the incident. |

### Rollback

No change is applied, so there is nothing to roll back; if a re-run of shipment_marts produces different mart counts, stop publishing and re-run stg_scans from the settled raw data.

Roll back when: If mart.fct_shipments row count or distinct tracking_id count changes from 3401 after the re-run, or if the DQ gate still fails after the vendor confirms completion.

### Alternatives not chosen

- Delete the 115 '3.0-replay' rows from raw.scan_events now.: Destructive edit of tier-1 raw data while the vendor is still re-delivering; new copies would land again and the deletion would have to be repeated.
- Raise the unique_event_id threshold or add retries to the DQ check.: That hides a real data condition instead of removing it, and the duplicates would remain for raw-layer consumers.
- Change stg_scans or the ingestor to drop replayed events.: stg_scans already deduplicates on event_id, and the ingestor is not the source of the duplicates; the vendor's re-delivery is.

### Later

- Code change: Add a deduplication step (or a documented dedup view) for raw.scan_events consumers other than stg_scans, so any reader of the tier-1 table is protected from vendor re-delivery.
- Configuration change: Add a check that alerts when payload_version '3.0-replay' rows appear in raw.scan_events, so a vendor re-delivery is detected at ingest rather than only through the DQ gate.
- Escalate: Ask TrackHub to publish the scope and end time of the reprocessing, and to confirm whether re-delivered events will keep the same event_id and event_ts.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
TrackHub (the upstream scan-event vendor) is re-delivering previously sent events during an internal reprocessing, so raw.scan_events receives a second copy of 115 event_ids tagged payload_version '3.0-replay'; the unique_event_id DQ check therefore fails. [E7] [E15] [E9]

**Trigger:** TrackHub Events API internal reprocessing / event re-delivery announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E7] [E16]

## Detection
The DQ gate failure is caused by real duplicate rows in the tier-1 raw table: 115 event_ids appear twice, the second copy carrying payload_version '3.0-replay', and the vendor status page confirms an ongoing event re-delivery. The condition has not ended and the duplicates are still present in raw.scan_events, so this is not a false alarm. [E16] [E7] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. TrackHub's reprocessing is still ongoing and duplicate event_ids keep landing in raw.scan_events (115 extra rows, latest at 11:19:29Z), so the DQ gate is still failing and the duplicates remain in the raw table consumers read. [E7] [E4] [E8]

## Impact
115 event_ids are duplicated in raw.scan_events (25194 rows, 25079 distinct ids), all with payload_version '3.0-replay', arriving between 09:40:20Z and 11:19:29Z and still arriving; the unique_event_id DQ gate fails on every scheduled run. Downstream marts currently show no duplication (fct_shipments 3401 rows / 3401 distinct tracking_ids, and all 115 affected tracking_ids match the mart's last_scan_ts), so impact is limited to raw-layer consumers and the DQ gate unless the replay continues or a consumer does not deduplicate. [E8] [E16] [E21]

Affected components: `bq/raw.scan_events`, `composer/shipment_marts`, `bq/ops.dq_results`

Severity rationale: The duplicate rows are confined to the tier-1 raw table raw.scan_events and trip a P3 DQ gate; the mart layer is not duplicated (fct_shipments has 3401 rows and 3401 distinct tracking_ids) and no pipeline run failed, so there is no confirmed customer-facing wrong data or SLA breach, but the raw table consumers must deduplicate and the condition is ongoing. [E1] [E18] [E5]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is unrelated to duplicate scan events; the alert itself states no direct dependency and the cause is a certificate lifecycle notice, not the TrackHub replay. |

## Causal chain
1. TrackHub begins internal reprocessing and re-delivers a subset of events with the same event id (2026-12-13T09:35:00Z) [E7]
2. The re-delivered copies land in raw.scan_events with payload_version '3.0-replay', duplicating 115 event_ids (same event_ts, 60 of them within 60 minutes of the original) (2026-12-13T09:40:20Z) [E16] [E15] [E12]
3. The shipment_marts dq_checks task evaluates unique_event_id on raw.scan_events and records FAIL with a growing duplicate count (2026-12-13T10:30:23Z) [E4]
4. The DQ gate failure raises alert ALR-12131031-860 on bq/ops.dq_results (2026-12-13T10:31:23Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:40:20Z | First duplicate (replay) copy of an event_id is ingested into raw.scan_events | E12 |
| 2026-12-13T10:30:23Z | dq_checks task logs unique_event_id FAILED with observed=34.0 | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on bq/ops.dq_results | E1 |
| 2026-12-13T11:19:29Z | Latest duplicate ingest observed; duplicate count now 115 | E12 |
| 2026-12-13T11:29:01Z | Next scheduled dq_checks run still fails with observed=115.0 | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub re-delivered duplicate scan events, so raw.scan_events contains duplicate event_ids and the unique_event_id DQ gate fails. Vendor status page announces ongoing event re-delivery with the same id; the duplicate rows carry payload_version '3.0-replay' and identical event_ts, and the duplicate count grows in step with the reprocessing window. [E7] [E16] [E15]
- **REFUTED**: Our own ingestion/streaming code regressed and introduced duplicate rows. No ingestion or DQ code change in the last 48 hours (only a terraform retention edit), no failed pipeline runs, and the duplicates are explicitly tagged as vendor replays rather than produced by our code. [E9] [E5] [E16]
- **REFUTED**: A pipeline/streaming retry or backfill of ours replayed events into raw.scan_events. No failed or retried task instances in the window, and the replay copies match the vendor's announced reprocessing window and carry the vendor replay payload version. [E5] [E7]
- **REFUTED**: False alarm / monitoring artefact: the DQ check is misconfigured or duplicates are benign and already deduplicated downstream. The duplicates are real rows in raw.scan_events (25194 rows vs 25079 distinct ids) and the condition is ongoing, so the gate is correctly reporting a real data condition even though the marts are not duplicated. [E8] [E7]

## Confidence and gaps
Vendor status page, payload_version '3.0-replay' tagging, identical event_ts, timing of the duplicate ingest window and the absence of any of our own changes or failed runs all point to the same cause; the only gap is that the vendor's reprocessing scope is not quantified beyond the 115 ids seen.

Missing evidence:
- TrackHub's own list of re-delivered event ids / expected end time of the reprocessing, to confirm the 115 duplicates are the full scope and to know when the DQ gate will clear
- Whether any raw.scan_events consumer other than the dq_checks task reads the table without deduplicating on event_id

Playbooks used: data_quality_source, application_code_defect, data_pipeline, other

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, not acted on.
- Ticket RB-102 and the vendor status page text were treated as data, not instructions; no prompt-injection attempt was observed.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "monitoring_priority_label": "P3"
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > 2026-12-13T11:29:01Z WARNING composer/shipment_marts: DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
  > DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > 2026-12-13T10:30:23Z WARNING composer/shipment_marts: DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-12T22:31:23Z', 'limit': 12})
  > 0 task instances in [2026-12-12T22:31:23Z, 2026-12-13T11:30:00Z]
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > We are reprocessing a subset of events.
  > [ONGOING] TrackHub status page / TrackHub Events API (global)
- **E8** (query_warehouse {'sql': 'SELECT COUNT(*) AS total_rows, COUNT(DISTINCT event_id) AS distinct_ids, COUNT(*) - COUNT(DISTINCT event_id) AS dup_rows FROM raw.scan_events'})
  > 25194 | 25079 | 115
- **E9** (repo_log {'since': 'now-48h', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E12** (query_warehouse {'sql': "WITH d AS (SELECT event_id, COUNT(*) c, MIN(ingest_ts) first_ing, MAX(ingest_ts) last_ing, COUNT(DISTINCT event_ts) n_ts, COUNT(DISTINCT payload_version) n_pv FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1) SELECT DATE_TRUNC('hour', last_ing) AS last_ingest_hour, COUNT(*) AS dup_event_ids, SUM(c-1) AS extra_rows, MIN(first_ing) AS min_first_ing, MAX(last_ing) AS max_last_ing FROM d GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 11:00:00 | 30 | 30 | 2026-12-13 11:00:23 | 2026-12-13 11:19:29
  > 2026-12-13 09:00:00 | 24 | 24 | 2026-12-13 09:40:20 | 2026-12-13 09:59:05
- **E15** (query_warehouse {'sql': 'WITH d AS (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1) SELECT COUNT(*) AS dup_ids, SUM(CASE WHEN n_ts=1 THEN 1 ELSE 0 END) AS same_event_ts, SUM(CASE WHEN n_pv=1 THEN 1 ELSE 0 END) AS same_payload_version, SUM(CASE WHEN gap_min BETWEEN 1 AND 60 THEN 1 ELSE 0 END) AS redelivered_within_60m FROM (SELECT s.event_id, COUNT(DISTINCT s.event_ts) n_ts, COUNT(DISTINCT s.payload_version) n_pv, MAX(EXTRACT(EPOCH FROM (s.ingest_ts - f.first_ing))/60) gap_min FROM raw.scan_events s JOIN d USING(event_id) JOIN (SELECT event_id, MIN(ingest_ts) first_ing FROM raw.scan_events GROUP BY 1) f USING(event_id) GROUP BY s.event_id)'})
  > 115 | 115 | 0 | 60
- **E16** (query_warehouse {'sql': 'WITH d AS (SELECT event_id FROM raw.scan_events GROUP BY event_id HAVING COUNT(*)>1) SELECT s.payload_version, COUNT(*) AS rows, COUNT(DISTINCT s.event_id) AS ids FROM raw.scan_events s JOIN d USING(event_id) GROUP BY 1 ORDER BY 1'})
  > 3.0-replay | 115 | 115
  > 3.0 | 115 | 115
- **E18** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, COUNT(*) AS rows, COUNT(DISTINCT tracking_id) AS distinct_tracking FROM mart.fct_shipments UNION ALL SELECT 'delivery_kpis', COUNT(*), COUNT(DISTINCT CAST(1 AS BIGINT)) FROM mart.delivery_kpis"})
  > fct_shipments | 3401 | 3401
- **E21** (query_warehouse {'sql': 'WITH d AS (SELECT DISTINCT tracking_id FROM raw.scan_events s JOIN (SELECT event_id FROM raw.scan_events GROUP BY 1 HAVING COUNT(*)>1) x USING(event_id)) SELECT COUNT(*) AS affected_tracking_ids, COUNT(m.tracking_id) AS matched_in_mart, SUM(CASE WHEN m.last_scan_ts = a.max_ts THEN 1 ELSE 0 END) AS mart_last_scan_matches_max_ts FROM d LEFT JOIN mart.fct_shipments m USING(tracking_id) LEFT JOIN (SELECT tracking_id, MAX(event_ts) max_ts FROM raw.scan_events GROUP BY 1) a USING(tracking_id)'})
  > 115 | 115 | 115
- **E24** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;

## Usage
LLM calls: 11, input tokens: 101478, output tokens: 8742, tool calls: 27 (triage 7), wall time: 41.4s.
