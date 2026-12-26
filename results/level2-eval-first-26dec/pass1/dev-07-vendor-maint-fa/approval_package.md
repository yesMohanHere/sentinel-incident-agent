# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness climbed from 0.95 to 30.95 minutes between 03:00Z and 03:30Z, crossing the 30-minute SLA threshold, while scan-ingestor cursor lag rose to 2035 seconds; no rows were ingested between 03:00Z and 03:34Z. |
| **Why** | The external TrackHub Events API returned HTTP 503 during its announced scheduled maintenance window (03:00Z-03:35Z), so scan-ingestor could not fetch events and its cursor lagged until the vendor resumed serving retained events. |
| **What to change** | Wait, no change: No code or config change: the freshness breach was the announced TrackHub maintenance window (CHG-5534), the ingestor replayed every retained event from its cursor by 03:39Z, and the 04:15 shipment_marts run rebuilt the marts. The only residue is one understated hourly KPI row (mart.delivery_kpis, kpi_hour 03:00) that should be corrected by re-running the aggregation, not by editing code. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | NONE |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

No code or config change: the freshness breach was the announced TrackHub maintenance window (CHG-5534), the ingestor replayed every retained event from its cursor by 03:39Z, and the 04:15 shipment_marts run rebuilt the marts. The only residue is one understated hourly KPI row (mart.delivery_kpis, kpi_hour 03:00) that should be corrected by re-running the aggregation, not by editing code. [E8] [E15] [E11]

Why this fixes it: The root cause was external and self-clearing: the vendor's Events API returned 503 from 03:00Z to 03:35Z and served retained events afterwards, so the ingestor's cursor lag and raw.scan_events freshness returned to 0.00 without intervention. Nothing in the repository caused or can prevent a vendor maintenance window, and the replay is complete and duplicate-free (rows equal distinct_events in every minute from 03:35Z, with event_ts spanning 02:56Z-03:30Z). The only lasting damage is a derived artifact: mart.delivery_kpis is append-only (INSERT INTO, keyed by kpi_hour), so the 03:15 run's 03:00 row was computed at 03:26 from data still missing the replayed events and is understated (delivered 2267 vs 2298 at 04:00). That is repaired by recomputing the row, not by a code change.

Component: `bq/raw.scan_events` (owner: ingestion). Urgency: planned.

No file to edit: The failure was an external vendor maintenance window that has already ended and been fully caught up; no repository file caused it or needs to change. The remaining damage is a single derived KPI row, which is repaired by re-running the aggregation rather than by editing SQL.

Confirm first:

- [ ] Confirm the TrackHub maintenance window is closed and no further 503s are being logged by scan-ingestor.
- [ ] Confirm the 04:15 shipment_marts run completed all tasks successfully and the 04:28 dq_checks run passed before correcting the KPI row.

### Steps for the engineer

1. Confirm the vendor window is closed and the ingestor is current: ingestor_cursor_lag_seconds at 0.00 and raw.scan_events freshness under the 30-minute threshold (it was 9.6 at the 04:28 DQ run).
2. Confirm the replay is complete and duplicate-free: for ingest_ts >= 2026-12-15T03:35:00Z, rows equal distinct event_id in every minute, and no event_ts gap remains inside 03:00Z-03:35Z.
3. Confirm mart.fct_shipments and mart.stg_scans were fully rebuilt by the 04:15 run (both are CREATE OR REPLACE, so the replayed events are already in the marts) and that the 04:28 dq_checks run passed.
4. Repair the stale derived row: recompute the kpi_hour 03:00 row of mart.delivery_kpis from the current mart.fct_shipments (replace that single row, or re-run the agg_delivery_kpis task for the 03:15 run) so the hourly series no longer carries the understated snapshot.
5. Verify mart.delivery_kpis_latest still resolves to the 04:00 row and that the On-Time Delivery dashboard shows no dip at 03:00 after the correction.
6. Close the alert as a false alarm linked to CHG-5534, and note the corrected KPI row in the incident record.

### Impact of the change

No production change is proposed. Ingestion and the marts are already correct and current; the only user-visible residue is the understated 03:00 hourly KPI row, which the correction step removes. The cost of not acting is a permanently wrong point in the hourly delivery KPI series that any historical report over 2026-12-15 will include.

Components touched: `bq/raw.scan_events`, `cloudrun/scan-ingestor`, `dataflow/scan-stream`, `pubsub/scan-events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 03:00 KPI row stays understated and a dashboard or report reading the hourly series shows a false dip in delivered shipments and on-time rate. | medium | Correct the kpi_hour 03:00 row from the rebuilt mart.fct_shipments as described in the steps; delivery_kpis_latest is unaffected because it selects the newest kpi_hour. |
| A second, unannounced vendor outage is mistaken for the same planned window and left to self-heal when it will not. | low | Check the TrackHub status page and the 503 error text before treating any future freshness alert as benign; escalate to the vendor if no maintenance window is posted. |
| Re-running the aggregation writes a second row for kpi_hour 03:00 because the table is append-only, leaving two conflicting snapshots for the same hour. | medium | Replace the existing kpi_hour 03:00 row rather than appending, and verify exactly one row exists for that hour afterwards. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_cursor_lag_seconds for cloudrun/scan-ingestor over 2026-12-15T03:35:00Z onward | 0.00 at every point, no return above baseline |
| raw.scan_events freshness_minutes and the latest ops.dq_results freshness_scans row | well under the 30.0 minute threshold (9.6 at the 04:28 run) |
| count(*) vs count(DISTINCT event_id) in raw.scan_events for ingest_ts >= 2026-12-15T03:35:00Z | equal in every minute; no duplicate event_ids |
| mart.delivery_kpis rows for kpi_hour 2026-12-15 03:00:00 after the correction | exactly one row, with delivered and shipments consistent with the rebuilt mart.fct_shipments (delivered near the 2298 seen at 04:00, not 2267) |
| mart.delivery_kpis_latest | resolves to the kpi_hour 04:00 row |

### Rollback

No code or config is changed, so there is nothing to revert; if the KPI correction is wrong, restore the previous kpi_hour 03:00 row value (shipments 3392, delivered 2267, on_time_rate 0.906, avg_transit_hours 27.68) from the pre-correction snapshot.

Roll back when: The corrected 03:00 row disagrees with a recomputation from mart.fct_shipments, or the dashboard shows a new anomaly at 03:00 after the correction.

### Alternatives not chosen

- Add retry/backoff or raise the freshness threshold in the ingestor to ride out vendor maintenance.: The 503s were a planned vendor window and the ingestor already resumed from its cursor and caught up; retries would not shorten a maintenance window and raising the threshold would hide real freshness breaches.
- Re-run the whole 03:15 shipment_marts DAG to repair the marts.: The marts are already correct: stg_scans and fct_shipments are CREATE OR REPLACE and were rebuilt by the 04:15 run with the replayed events. Only the append-only KPI row needs correcting.

### Later

- Code change: Make mart.delivery_kpis idempotent per kpi_hour (MERGE or DELETE+INSERT for the hour) instead of append-only INSERT, so a re-run after a late-arriving replay corrects the row rather than leaving a stale snapshot beside it.
- Configuration change: Suppress or annotate the raw.scan_events freshness and cursor-lag alerts during announced vendor maintenance windows (CHG-5534 already predicted this exact alert), so a planned window does not page on-call.
- Escalate: Ask TrackHub whether future maintenance windows can be shorter or announced with a maintenance flag in the API response, so the ingestor can distinguish planned downtime from an outage.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
The external TrackHub Events API returned HTTP 503 during its announced scheduled maintenance window (03:00Z-03:35Z), so scan-ingestor could not fetch events and its cursor lagged until the vendor resumed serving retained events. [E15] [E18] [E8]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (CHG-5534)

**Failure observed directly:** [E5] [E8]

## Detection
The freshness breach was the announced, expected consequence of a vendor scheduled maintenance window (CHG-5534 warned of exactly this alert); the ingestor paused at its cursor and caught up automatically, with no lost or duplicated events and no failed runs. [E15] [E8] [E16]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor maintenance window ended at 03:35Z, the ingestor replayed all retained events from its cursor, and freshness and cursor lag returned to 0.00 with no duplicate event_ids and all downstream DQ checks passing. [E8] [E11] [E13]

## Impact
Transient ~30-minute delay in raw.scan_events ingestion (03:00Z-03:35Z) and a corresponding delay in the 03:15Z shipment_marts run; all events were replayed by 03:39Z, the 04:15Z run rebuilt the marts with them, and DQ checks pass. No data lost, duplicated or wrong; no consumer left on stale data. [E10] [E17] [E16]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: No lasting business impact: the tier-1 table's freshness SLA was breached for roughly 30 minutes during an announced vendor maintenance window, the ingestor replayed all retained events automatically, no duplicates or gaps exist, and downstream marts and DQ checks passed after the replay. [E15] [E13] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag grew linearly from 03:00Z to 03:30Z because the vendor 503s stopped the ingestor from advancing its cursor; it is the upstream manifestation of the same maintenance window. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is unrelated to the ingestion edge and its timing (02:48Z) does not match the vendor window. |

## Causal chain
1. TrackHub announces a scheduled maintenance window for the Events API on 2026-12-15T03:00Z, warning that the ingestor will resume from its cursor and a freshness alert should be expected. (2026-12-12T03:00:00Z) [E15]
2. At 03:00Z the TrackHub Events API starts returning HTTP 503 (scheduled maintenance); scan-ingestor logs repeated fetch failures through 03:30Z. (2026-12-15T03:00:00Z) [E5] [E18]
3. With no events fetched, scan-ingestor cursor lag grows linearly from 235s to 2035s and raw.scan_events freshness rises from 0.95 to 30.95 minutes; no rows are ingested between 03:00Z and 03:34Z. (2026-12-15T03:30:00Z) [E11] [E4] [E10]
4. The freshness alert fires at 03:31Z (observed 30.9 min) and the cursor-lag alert at 03:21Z, both consequences of the vendor outage. (2026-12-15T03:31:00Z) [E1] [E2]
5. The maintenance window ends at 03:35Z; the ingestor replays the retained events (rows at 03:35Z-03:39Z carry event_ts from 02:56Z to 03:30Z), and cursor lag and freshness return to 0.00. (2026-12-15T03:35:00Z) [E8] [E10] [E11]
6. The 04:15Z shipment_marts run rebuilds the marts with the replayed events and all DQ checks pass (unique_event_id 0, freshness_scans 9.6 min). (2026-12-15T04:28:28Z) [E17] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | TrackHub maintenance notice CHG-5534 created, announcing Events API downtime on 2026-12-15T03:00Z and warning of a freshness alert. | E15 |
| 2026-12-15T03:00:00Z | First scan-ingestor ERROR: TrackHub Events API returns HTTP 503 (scheduled maintenance). | E5 |
| 2026-12-15T03:21:00Z | Cursor-lag alert ALR-12150321-229 fires (observed 1435.0 s). | E2 |
| 2026-12-15T03:30:00Z | Last 503 error logged; cursor lag peaks at 2035.03 s and freshness at 30.95 min. | E11 |
| 2026-12-15T03:31:00Z | Freshness alert ALR-12150330-202 fires on raw.scan_events (observed 30.9 min). | E1 |
| 2026-12-15T03:35:00Z | Vendor maintenance window ends; replay begins and cursor lag returns to 0.00. | E8 |
| 2026-12-15T03:35:00Z | Replay rows land in raw.scan_events with event_ts from 02:58Z to 03:22Z. | E10 |
| 2026-12-15T04:28:28Z | shipment_marts DQ checks pass after the 04:15Z run (freshness_scans 9.6 min, unique_event_id 0). | E16 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API returned 503 during an announced scheduled maintenance window; scan-ingestor paused at its cursor and replayed all retained events, so the freshness breach was transient and fully caught up.. Vendor status page and advance notice match the 03:00Z-03:35Z 503 errors exactly; replay rows carry event_ts from the window, cursor lag and freshness return to 0.00, and no duplicates or gaps exist. [E8] [E5] [E13]
- **REFUTED**: The streaming pipeline itself broke (ingestor cursor stuck, Dataflow hot key) leaving a permanent gap or duplicates in raw.scan_events and downstream marts.. Event_ts coverage is continuous through the window, there are zero duplicate event_ids, Dataflow system_lag stayed within baseline, and all shipment_marts tasks succeeded. [E13] [E20] [E17]
- **REFUTED**: A recent change (eta-api deploy 01:48Z, mart IAM grant, looker secret rotation) caused the freshness breach.. All three changes are downstream of the ingestion edge or unrelated, and the first abnormal event is the vendor 503 at 03:00Z, not any of them. [E7] [E5]

## Confidence and gaps
Vendor status page, advance maintenance notice, matching 503 error logs, replay rows with in-window event_ts, zero duplicates, and passing downstream DQ all agree; the only external claim (events retained) is independently corroborated by the replayed rows.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 03:34; causal_chain[2]: 03:34

Playbooks used: api_dependency, data_pipeline, application_code_defect

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only and not used.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > 2026-12-15T03:00:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance window. The Events API returns 503; events are retained and served after the window.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Maintenance completed.
- **E10** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS rows, count(DISTINCT event_id) AS distinct_events, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15T02:30:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 130})
  > 2026-12-15 03:35:00 | 8 | 8 | 2026-12-15 02:58:26 | 2026-12-15 03:22:57
  > 2026-12-15 02:59:00 | 1 | 1 | 2026-12-15 02:52:56 | 2026-12-15 02:52:56
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T02:00:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > last at 2026-12-15T03:30:00Z value=2035.03; peak=2035.03
  > 2026-12-15T03:30:00Z 2035.03
- **E13** (query_warehouse {'sql': "SELECT count(*) AS total_rows, count(DISTINCT event_id) AS distinct_event_ids, (SELECT count(*) FROM (SELECT event_id FROM raw.scan_events GROUP BY 1 HAVING count(*) > 1)) AS dup_event_ids, (SELECT count(*) FROM (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15T03:30:00Z' GROUP BY 1 HAVING count(*) > 1)) AS dup_since_replay FROM raw.scan_events"})
  > 25279 | 25279 | 0 | 0
- **E15** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
- **E16** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 20'})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 12})
  > start=2026-12-15T04:15:09Z | end=2026-12-15T04:18:00Z | dag_id=shipment_marts | task_id=stg_scans
  > shipment_marts.dq_checks success: 2
- **E18** (search_logs {'component': 'scan-ingestor', 'severity_min': 'ERROR', 'start': '2026-12-15T03:30:00Z', 'order': 'oldest', 'limit': 10})
  > 2026-12-15T03:30:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E20** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-15T02:30:00Z'})
  > no anomalous points vs baseline (robust z\>5)

## Usage
LLM calls: 14, input tokens: 219677, output tokens: 14272, tool calls: 26 (triage 8), wall time: 64.4s.
