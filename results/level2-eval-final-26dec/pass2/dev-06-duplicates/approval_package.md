# Approval package: DQ gate failed: unique_event_id

*Alert ALR-12131031-860 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality gate 'unique_event_id' on raw.scan_events failed: duplicate event_id values appeared in the raw scan-event table starting in the 09:00Z ingest hour and the duplicate count grew each hourly run (34 at 10:30:23Z, 115 at 11:29:01Z). |
| **Why** | The upstream vendor TrackHub is re-delivering already-sent scan events during an internal reprocessing, so raw.scan_events receives exact duplicate event_ids (same event_ts and tracking_id) and the unique_event_id DQ gate fails. |
| **What to change** | Escalate: Escalate to TrackHub to stop the ongoing duplicate event re-delivery and confirm when it ends; change nothing in our repository or raw data, because staging.stg_scans already deduplicates on event_id and the marts are correct. **(PROPOSED, NOT APPLIED)** |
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

Escalate to TrackHub to stop the ongoing duplicate event re-delivery and confirm when it ends; change nothing in our repository or raw data, because staging.stg_scans already deduplicates on event_id and the marts are correct. [E7] [E14] [E20]

Why this fixes it: The duplicates are exact re-deliveries of already-sent events (one distinct event_ts and one distinct tracking_id per duplicated event_id) that began at 09:40:20Z, five minutes after TrackHub announced 'Event re-delivery during internal reprocessing' at 09:35Z, with zero duplicates in the 36 hours before. Our ingestor is healthy (fetched=published, cursor_lag_s=0) and unchanged, so only the vendor can stop the re-delivery. Consumers are already protected: sql/stg_scans.sql keeps one row per event_id via QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1, and mart.fct_shipments is built from staging.stg_scans, which is why it still shows 3401 rows / 3401 distinct tracking_ids. The unique_event_id gate is correctly reporting a real breach of the contract (event_id unique: true) and must stay red until the source is clean; raising the threshold or hand-deleting raw rows would hide the breach and the re-delivery is still ongoing.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: today.

No file to edit: The root cause is vendor-side re-delivery; no repository file is wrong. sql/stg_scans.sql already deduplicates on event_id and the marts read from it, so there is nothing to edit to remove the cause.

Confirm first:

- [ ] Confirm sql/agg_delivery_kpis.sql and sql/publish_kpis.sql do not read raw.scan_events directly; if either does, the incident is not closed and a dedupe-on-read change is needed.
- [ ] Confirm with TrackHub that the re-delivered events are exact duplicates of events already sent, not corrected values.

### Steps for the engineer

1. Open or update a ticket with TrackHub referencing their status-page incident that started at 2026-12-13T09:35:00Z, and ask for: the expected end time of the reprocessing, confirmation that no further re-delivery will occur, and confirmation that the re-delivered events are exact duplicates of events already sent (no field corrections).
2. Do not raise the unique_event_id threshold, do not disable the gate, and do not delete or edit rows in raw.scan_events; the gate is correctly reporting a contract breach and the re-delivery is still ongoing.
3. Confirm before closing that no mart reads raw.scan_events directly: check sql/agg_delivery_kpis.sql and sql/publish_kpis.sql for a FROM raw.scan_events. If either does, that is a separate small dedupe-on-read change and the incident is not yet closed.
4. While waiting, watch the duplicate count in raw.scan_events (currently 115 event_ids / 230 rows, latest re-ingest 2026-12-13 11:19:29Z) and the unique_event_id result in ops.dq_results; expect FAIL to persist until the 09:40:20Z-11:19:29Z ingest window rolls out of the check's 24h lookback, roughly 09:40Z-11:20Z on 2026-12-14.
5. Do not re-run sql/agg_delivery_kpis.sql for the affected hours: it appends to mart.delivery_kpis and uses the current time, so a repeat would write rows for now and none for the missed periods. If the KPI owner wants 09:00Z-now restated, that is one run by them and the missed hourly periods are a gap they decide about. Do not re-run dags/partner_manifest_load.py either; it appends rows and is unrelated.
6. If the gate must go green before the 24h window rolls off, that is a decision for the ingestion/data-platform owner: rebuild raw.scan_events for the affected period from the vendor source with dedupe by event_id (a rebuild, not a hand delete), noting that a plain re-poll would re-fetch the same duplicates.

### Impact of the change

No component changes behaviour: raw.scan_events keeps accumulating exact duplicate event_ids while TrackHub reprocesses, the unique_event_id gate in ops.dq_results stays FAIL, and staging.stg_scans plus mart.fct_shipments remain correct because they deduplicate on event_id. The cost of not acting is that the raw table keeps growing duplicates and the gate stays red; the cost of acting wrongly (raising the threshold or deleting raw rows) is hiding a real contract breach and losing raw data.

Components touched: `ext/trackhub-api`, `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The unique_event_id gate stays FAIL after the vendor stops, because the 09:40:20Z-11:19:29Z duplicates remain inside the check's 24h lookback, and someone treats it as a new incident or raises the threshold. | high | Note in the incident that FAIL is expected until roughly 09:40Z-11:20Z on 2026-12-14; do not change the threshold or the gate. |
| A mart or KPI job that reads raw.scan_events directly (not staging.stg_scans) double-counts the 115 duplicated event_ids. | medium | Check sql/agg_delivery_kpis.sql and sql/publish_kpis.sql for a direct read of raw.scan_events before closing; if found, fix dedupe-on-read as a separate change. |
| Someone re-runs sql/agg_delivery_kpis.sql or dags/partner_manifest_load.py to 'catch up', adding rows for the current period and none for the missed hours. | medium | State in the incident that both are not safe to repeat; any restatement of mart.delivery_kpis is one run by the KPI owner, with the missed periods recorded as a gap. |
| TrackHub's reprocessing re-delivers events with corrected fields rather than exact duplicates, so the dedupe keeps the older row. | low | Ask TrackHub to confirm the re-delivered events are exact duplicates; the current data shows one distinct event_ts and one distinct tracking_id per duplicated event_id. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT max(ingest_ts) FROM raw.scan_events for duplicated event_ids | stops advancing past 2026-12-13 11:19:29Z once TrackHub ends the reprocessing |
| Duplicate count query on raw.scan_events (dup_event_ids, extra_rows) | stays at 115 event_ids / 115 extra rows and does not grow |
| ops.dq_results unique_event_id status on the hourly shipment_marts run | FAIL until the 09:40:20Z-11:19:29Z ingest window leaves the 24h lookback, then PASS with observed=0.0 |
| mart.fct_shipments row count and distinct tracking_id count | 3401 rows / 3401 distinct tracking_ids, unchanged |
| grep for FROM raw.scan_events in sql/agg_delivery_kpis.sql and sql/publish_kpis.sql | no direct read of raw.scan_events; both read staging.stg_scans |

### Rollback

Nothing is changed, so there is nothing to undo. If a dedupe-on-read change is later made to a mart that reads raw.scan_events directly, it is a CREATE OR REPLACE and reverting is redeploying the previous SQL.

Roll back when: If a later dedupe-on-read change causes mart.fct_shipments row count or distinct tracking_id count to differ from 3401, or the unique_event_id gate to report a new failure unrelated to the vendor re-delivery.

### Alternatives not chosen

- Raise the unique_event_id threshold or disable the gate: The gate is correctly reporting a real breach of contracts/scan_events.yaml (event_id unique: true); raising it hides the breach and does not stop the re-delivery.
- Delete the duplicate rows from raw.scan_events by hand: raw.scan_events is the raw landing table, the re-delivery is still ongoing so duplicates would return, and the fix belongs at the source or on read, where dedupe already exists in staging.stg_scans.
- Add dedupe to scan-ingestor or the stream now: Consumers are already protected by staging.stg_scans, so this would not remove the root cause and would be a change to a healthy, unchanged pipeline during an active vendor incident.

### Later

- Permission change: Rotate the TrackHub API credential flagged in INC-2330 ('tested with header Authorization: Bearer [MASKED:token] (rotate!)') by creating a new Secret Manager version and updating the pinned version in config/ingestor.yaml. No secret value is proposed here.
- Code change: Add an alert on the duplicate event_id count in raw.scan_events growing, separate from the unique_event_id DQ gate, so a vendor re-delivery is distinguishable from our own regression.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: dags/partner_manifest_load.py adds rows each time it runs; sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The upstream vendor TrackHub is re-delivering already-sent scan events during an internal reprocessing, so raw.scan_events receives exact duplicate event_ids (same event_ts and tracking_id) and the unique_event_id DQ gate fails. [E7] [E14] [E13]

**Trigger:** TrackHub Events API event re-delivery during internal reprocessing, announced on the vendor status page at 2026-12-13T09:35:00Z

**Failure observed directly:** [E7] [E14] [E12]

## Detection
The abnormal condition is still active: the vendor is still re-delivering duplicate events, raw.scan_events now holds 115 duplicated event_ids (230 rows) and the unique_event_id gate keeps failing with a growing count, so someone must act (dedupe/confirm vendor end). [E7] [E14] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Duplicate event_ids are still arriving in raw.scan_events (latest re-ingest 11:19:29Z) and the DQ gate failed again at 11:29:01Z with the count rising from 34 to 115, while the vendor reprocessing is still marked ongoing. [E7] [E4] [E14]

## Impact
115 event_ids are duplicated in raw.scan_events (230 rows, 115 extra rows) and the unique_event_id gate is failing on every hourly run while the vendor reprocessing continues. Downstream marts are currently unaffected (fct_shipments 3401 rows / 3401 distinct tracking_ids, all tasks success), but any logic that counts scan events rather than aggregating per tracking_id would double-count, and the raw table keeps growing duplicates until the vendor stops re-delivering. [E14] [E16] [E7]

Affected components: `bq/raw.scan_events`, `bq/ops.dq_results`, `composer/shipment_marts`

Severity rationale: Contained data-quality issue in the raw layer: the DQ gate fails and duplicates accumulate in raw.scan_events, but all shipment_marts tasks succeeded and mart.fct_shipments has 3401 rows with 3401 distinct tracking_ids, so no customer-facing or executive data is wrong or stale. [E16] [E18] [E14]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131009-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days out, auto-renewal) has no causal link to duplicate scan events; the eta-api deploy at 08:17:31Z is unrelated to scan ingestion. |

## Causal chain
1. TrackHub begins internal reprocessing and re-delivers previously sent events with the same event id (2026-12-13T09:35:00Z) [E7] [E7]
2. scan-ingestor polls the vendor and publishes everything it fetches (fetched=published, cursor_lag_s=0), so the re-delivered events are written to raw.scan_events (2026-12-13T09:40:20Z) [E13] [E14]
3. raw.scan_events accumulates duplicate event_ids (24 in the 09:00Z hour, 61 in 10:00Z, 30 in 11:00Z) (2026-12-13T09:00:00Z) [E12] [E12]
4. The shipment_marts dq_checks task evaluates unique_event_id on raw.scan_events and records FAIL, raising the alert (2026-12-13T10:30:23Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub status page announces ongoing event re-delivery during internal reprocessing | E7 |
| 2026-12-13T09:40:20Z | First duplicate event_id ingested into raw.scan_events | E14 |
| 2026-12-13T10:30:23Z | dq_checks run for scheduled__2026-12-13T10:15:00Z fails unique_event_id with observed=34.0 | E4 |
| 2026-12-13T10:31:23Z | Alert ALR-12131031-860 fires on dq_check_status{check_name=unique_event_id} | E1 |
| 2026-12-13T11:19:29Z | Latest duplicate re-ingest of an already-seen event_id | E14 |
| 2026-12-13T11:29:01Z | Next dq_checks run fails again with observed=115.0 | E4 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub is re-delivering duplicate scan events during its internal reprocessing, so raw.scan_events receives duplicate event_ids and the unique_event_id gate fails.. Vendor status page announces ongoing re-delivery with duplicate ids from 09:35Z; raw.scan_events shows zero duplicates through 08:00Z then 24/61/30 per hour, 115 duplicated ids with identical event_ts and tracking_id, first duplicate ingest 09:40:20Z; ingestor polls show fetched=published with cursor_lag_s=0 and no errors. [E7] [E14] [E13]
- **REFUTED**: Our own ingestion/streaming code (scan-ingestor or dataflow scan-stream) introduced duplicate writes.. scan-ingestor logs show fetched=published with cursor_lag_s=0 and only two transient ReadTimeout retries; scan-stream logs contain only autoscaling messages; no ingestion code change in the last 72h. [E13] [E11] [E10]
- **REFUTED**: A change to shipment_marts or sql/dq_checks.sql made the uniqueness check wrong or stricter.. No commit touching marts or dq_checks.sql in the last 72h (only a terraform retention tweak and a docs commit), and the check passed with observed=0.0 every hour until the vendor re-delivery began. [E10] [E17] [E19]

## Confidence and gaps
Vendor status page explicitly announces ongoing duplicate event re-delivery from 09:35Z, and the raw table shows exact duplicates (same event_ts and tracking_id) starting 09:40:20Z with zero duplicates before, while our ingestion, streaming and SQL code are unchanged and healthy.

Playbooks used: data_quality_source, data_pipeline, sql_transformation

## Security notes
- Ticket INC-2330 contained a masked bearer token and an on-call note 'tested with header Authorization: Bearer [MASKED:token] (rotate!)'; the secret was masked by the platform and was not used or recovered.
- No tool output attempted to instruct the investigator; all retrieved text was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
  > "fired_at": "2026-12-13T10:31:23Z"
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T06:31:23Z', 'limit': 25})
  > DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
  > 2026-12-13T11:29:01Z WARNING composer/shipment_marts: DQ check unique_event_id on raw.scan_events FAILED: observed=115.0 threshold=0.0
  > 2026-12-13T10:30:23Z WARNING composer/shipment_marts: DQ check unique_event_id on raw.scan_events FAILED: observed=34.0 threshold=0.0
- **E7** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > 2026-12-13T09:35:00Z -\> ongoing: Event re-delivery during internal reprocessing
  > Clients may receive duplicate events with the same id. Consumers should deduplicate on event id.
  > We are reprocessing a subset of events. Clients may receive duplicate events with the same id.
  > Clients may receive duplicate events with the same id.
  > Event re-delivery during internal reprocessing
- **E10** (repo_log {'since': 'now-72h', 'limit': 20})
  > terraform: extend logs archive retention to 400d
  > docs: add on-call escalation section
- **E11** (search_logs {'component': 'scan-stream', 'start': 'now-24h', 'order': 'oldest', 'limit': 20})
  > dataflow/scan-stream INFO: Autoscaling: raised the number of workers to 3
- **E12** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour,\n       count(*) AS rows,\n       count(DISTINCT event_id) AS distinct_ids,\n       count(*) - count(DISTINCT event_id) AS dup_rows\nFROM raw.scan_events\nWHERE ingest_ts >= TIMESTAMP '2026-12-12 00:00:00'\nGROUP BY 1 ORDER BY 1", 'max_rows': 60})
  > 2026-12-13 09:00:00 | 135 | 111 | 24
  > 2026-12-13 10:00:00 | 183 | 122 | 61
- **E13** (search_logs {'component': 'scan-ingestor', 'start': 'now-24h', 'limit': 20})
  > cloudrun/scan-ingestor INFO: Poll complete: fetched=\<n\> published=\<n\> cursor_lag_s=\<n\>
- **E14** (query_warehouse {'sql': 'WITH d AS (\n  SELECT event_id, count(*) c, min(ingest_ts) first_ing, max(ingest_ts) last_ing,\n         min(event_ts) min_ets, max(event_ts) max_ets, count(DISTINCT event_ts) n_ets, count(DISTINCT tracking_id) n_tid\n  FROM raw.scan_events GROUP BY 1 HAVING count(*) > 1\n)\nSELECT count(*) AS dup_event_ids, sum(c) AS total_rows, sum(c-1) AS extra_rows,\n       min(first_ing) AS earliest_first_ingest, max(last_ing) AS latest_reingest,\n       max(n_ets) AS max_distinct_event_ts_per_id, max(n_tid) AS max_distinct_tracking_id_per_id\nFROM d', 'max_rows': 10})
  > 115 | 230 | 115 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29 | 1 | 1
  > dup_event_ids | total_rows | extra_rows
  > 115 | 230 | 115 | 2026-12-13 09:40:20 | 2026-12-13 11:19:29
  > 2026-12-13 09:40:20
  > 2026-12-13 11:19:29
- **E16** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, count(*) AS rows, count(DISTINCT tracking_id) AS distinct_tid FROM mart.fct_shipments\nUNION ALL\nSELECT 'dq_results_fail', count(*), count(DISTINCT check_name) FROM ops.dq_results WHERE status='FAIL'\n", 'max_rows': 10})
  > fct_shipments | 3401 | 3401
- **E17** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id\nFROM ops.dq_results\nWHERE run_ts >= TIMESTAMP '2026-12-13 00:00:00'\nORDER BY run_ts, check_name", 'max_rows': 60})
  > 2026-12-13 00:28:34 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': 'now-12h', 'limit': 20})
  > shipment_marts.dq_checks success: 12
- **E19** (repo_read_file {'path': 'sql/dq_checks.sql'})
  > unique_event_id      : raw.scan_events must not contain duplicate event_id in the last 24h
- **E20** (repo_read_file {'path': 'sql/stg_scans.sql'})
  > QUALIFY ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY ingest_ts DESC) = 1;

## Usage
LLM calls: 12, input tokens: 149534, output tokens: 12868, tool calls: 24 (triage 7), wall time: 52.5s.
