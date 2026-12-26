# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to a peak of 30.95 minutes at 03:30Z (alert fired 03:31Z), with scan-ingestor cursor lag peaking at 2035 seconds over the same 03:00-03:35Z window; both returned to 0 at 03:35Z. |
| **Why** | TrackHub's Events API (api.trackhub.example.com/v3/events) was unavailable during its scheduled maintenance window 03:00-03:35Z, returning HTTP 503 to scan-ingestor; the ingestor could not fetch events, so cursor lag and raw.scan_events freshness grew until the vendor restored service and the retained events were replayed from the cursor. |
| **What to change** | Wait, no change: No change is needed: the freshness alert was caused by TrackHub's pre-announced Events API maintenance window (03:00-03:35Z), the ingestor replayed the retained events from its cursor, and all metrics, marts and DQ checks are back to normal. **(PROPOSED, NOT APPLIED)** |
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

No change is needed: the freshness alert was caused by TrackHub's pre-announced Events API maintenance window (03:00-03:35Z), the ingestor replayed the retained events from its cursor, and all metrics, marts and DQ checks are back to normal. [E9] [E8] [E23]

Why this fixes it: The root cause was an external, scheduled vendor outage that the vendor had announced in advance (CHG-5534) and that explicitly predicted this alert. The ingestor kept its cursor, so the missed events were fetched and written once the API returned; the 03:00Z hour bucket holds 109 rows with 109 distinct event_ids and the 04:15Z shipment_marts run recomputed mart.delivery_kpis with every DQ check PASS. Nothing in our repository or configuration caused the gap, so no edit would remove a cause that is already gone.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: none.

No file to edit: The failure was an external vendor maintenance window that has already ended and whose data was fully caught up automatically; there is no repository, config, infrastructure or permission change that would remove it.

Confirm first:

- [ ] TrackHub status page still shows the maintenance completed and no 503s after 03:35Z
- [ ] No new alert or failed task instance for shipment_marts or scan-ingestor since 03:35Z

### Steps for the engineer

1. Confirm the TrackHub status page still shows the 03:00-03:35Z maintenance as completed and that no new 503 entries appear in cloudrun/scan-ingestor logs after 03:35Z.
2. Confirm raw.scan_events freshness and scan-ingestor cursor lag are both 0 (last points at 04:30Z) and that the 03:00Z hour bucket has 109 rows with 109 distinct event_ids.
3. Confirm the 04:15Z shipment_marts run completed with all ops.dq_results checks PASS and that mart.delivery_kpis has one row per hour with no duplicate kpi_hour.
4. Close the alert as a false alarm linked to CHG-5534; do not re-run shipment_marts or agg_delivery_kpis, since agg_delivery_kpis inserts a new row for the current hour on every run.
5. No data repair is needed; if any consumer reports a gap, check raw.scan_events for the 02:56-03:30Z event_ts range before considering anything further.

### Impact of the change

No action changes anything for consumers: raw.scan_events, mart.fct_shipments and mart.delivery_kpis already contain the complete data for the window. Acting unnecessarily (re-running the marts) would add a duplicate KPI row; not acting costs nothing.

Components touched: `ext/trackhub-api`, `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A real ingestion failure is dismissed as part of the maintenance window. | low | Verify freshness and cursor lag are 0 after 03:35Z and that the 03:00Z bucket has 109 rows with 109 distinct event_ids before closing. |
| Someone re-runs shipment_marts or agg_delivery_kpis to 'repair' the gap and inserts a duplicate mart.delivery_kpis row for the current hour. | medium | State in the incident that no re-run is needed and that agg_delivery_kpis is not safe to repeat. |

### How to validate it

| Check | Expected |
|---|---|
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events at the latest point | 0.00, with no anomalous points after 03:30Z |
| logging.googleapis.com/user/ingestor_cursor_lag_seconds for cloudrun/scan-ingestor at the latest point | 0.00, with no anomalous points after 03:30Z |
| SELECT count(*), count(DISTINCT event_id) FROM raw.scan_events WHERE event_ts >= '2026-12-15T03:00:00Z' AND event_ts < '2026-12-15T04:00:00Z' | 109 rows and 109 distinct event_ids |
| ops.dq_results for the 04:15Z shipment_marts run | freshness_scans, unique_event_id, no_future_event_ts, row_count_fct and not_null_hs_code all PASS |
| SELECT kpi_hour, count(*) FROM mart.delivery_kpis GROUP BY 1 HAVING count(*) > 1 | no rows |

### Rollback

Nothing is changed, so there is nothing to roll back; if a later check shows missing or duplicated rows, reopen the incident and investigate raw.scan_events before any re-run.

Roll back when: Freshness or cursor lag rises again after 03:35Z, or the 03:00Z bucket shows fewer than 109 distinct event_ids.

### Alternatives not chosen

- Re-run the 03:15Z shipment_marts run to recompute the 03:00Z KPI hour: The 03:15Z run already completed with all DQ checks PASS and mart.delivery_kpis already has the 03:00Z row; agg_delivery_kpis inserts a new row for the current hour, so a re-run would duplicate the 04:00Z row rather than repair anything.
- Add retries or raise the freshness threshold in the ingestor or alert policy: The 503s were a scheduled vendor maintenance that the ingestor already handled by resuming from its cursor; retries would not have shortened the window and a higher threshold would hide real gaps.

### Later

- Code change: Add a maintenance-window suppression or annotation to the raw.scan_events freshness alert policy so pre-announced vendor windows do not page as P1.
- Configuration change: Make agg_delivery_kpis idempotent per kpi_hour (delete-and-insert or MERGE on kpi_hour) so a re-run cannot add a duplicate row for the current hour.
- Escalate: Ask TrackHub to include the maintenance window in a machine-readable feed or to notify the on-call channel ahead of time, so the alert can be muted automatically.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
TrackHub's Events API (api.trackhub.example.com/v3/events) was unavailable during its scheduled maintenance window 03:00-03:35Z, returning HTTP 503 to scan-ingestor; the ingestor could not fetch events, so cursor lag and raw.scan_events freshness grew until the vendor restored service and the retained events were replayed from the cursor. [E9] [E5] [E8]

**Trigger:** TrackHub scheduled maintenance of the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (CHG-5534)

**Failure observed directly:** [E5] [E8] [E8]

## Detection
The freshness threshold was genuinely crossed (peak 30.95 min at 03:30Z), but only inside a pre-announced TrackHub scheduled maintenance window (CHG-5534, status page 03:00-03:35Z) that explicitly predicted this alert and stated no action was needed. The ingestor resumed from its cursor, the gap was fully backfilled, no duplicates or wrong values were found, and all downstream marts and DQ checks are green. [E9] [E8] [E4]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor 503 window ended at 03:35Z, the ingestor replayed the retained events from its cursor (60 rows backfilled in the 03:35Z bucket), both lag and freshness metrics returned to 0, and the 04:15Z shipment_marts run recomputed the KPIs with all DQ checks passing and no duplicate event_ids. [E8] [E13] [E14]

## Impact
A ~35-minute ingestion gap (02:55Z-03:35Z) in raw.scan_events; 60 rows covering event_ts 02:56-03:30Z were backfilled at 03:35Z, 65 events inside the window are all present with distinct ids, and the 04:15Z shipment_marts run recomputed mart.delivery_kpis with all DQ checks PASS. No consumer was left with missing, wrong or duplicated data. [E13] [E14] [E17]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: No lasting business impact: the 30-minute freshness threshold was crossed only during an announced vendor maintenance window, the gap was fully backfilled within the same minute the vendor returned, and downstream marts, DQ checks and KPIs were recomputed correctly. [E9] [E17] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag crossed 900s at 03:21Z because the vendor Events API returned 503 from 03:00Z; the lag series rises and falls exactly with the freshness series (0 -> 2035s at 03:30Z -> 0 at 03:35Z). |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is unrelated to the ingestion gap and fired 43 minutes before it. |

## Causal chain
1. TrackHub begins scheduled maintenance on its Events API and returns HTTP 503 to scan-ingestor from 03:00Z. (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor cannot fetch events, so its cursor lag grows from 0 to 2035s by 03:30Z. (2026-12-15T03:30:00Z) [E10]
3. No new rows reach raw.scan_events, so table freshness rises to 30.95 min and the alert fires at 03:31Z. (2026-12-15T03:31:00Z) [E4] [E1]
4. The vendor restores the API at 03:35Z; the ingestor replays retained events from its cursor (60 rows backfilled) and both metrics return to 0. (2026-12-15T03:35:00Z) [E8] [E13] [E4]
5. The 04:15Z shipment_marts run recomputes mart.delivery_kpis and all DQ checks pass, confirming no lasting data damage. (2026-12-15T04:28:28Z) [E17] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | CHG-5534 created announcing TrackHub Events API maintenance for 2026-12-15T03:00Z and predicting a raw.scan_events freshness alert. | E9 |
| 2026-12-15T03:00:00Z | TrackHub maintenance window opens; scan-ingestor starts receiving HTTP 503 and cursor lag begins to rise. | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (observed 1435s). | E2 |
| 2026-12-15T03:30:00Z | Freshness peaks at 30.95 min and cursor lag at 2035s. | E4 |
| 2026-12-15T03:31:00Z | raw.scan_events ingest freshness alert ALR-12150330-202 fires. | E1 |
| 2026-12-15T03:35:00Z | Vendor maintenance completes; 60 retained rows are backfilled and freshness/lag return to 0. | E13 |
| 2026-12-15T04:28:28Z | shipment_marts DQ checks pass (freshness_scans 9.6 min, unique_event_id 0) after the 04:15Z run. | E17 |

## Hypotheses considered
- **SUPPORTED**: Upstream vendor TrackHub Events API was unavailable (HTTP 503) during its announced scheduled maintenance 03:00-03:35Z, so scan-ingestor could not fetch events and freshness/lag rose until the retained events were replayed.. Vendor status page and CHG-5534 confirm the maintenance window; the only ingestor errors are vendor 503s; both metrics are 0 outside 03:00-03:35Z and the gap was backfilled at 03:35Z. [E8] [E5] [E9]
- **REFUTED**: Our own streaming machinery (scan-ingestor / Dataflow scan-stream) stalled or was throttled independently (hot key, autoscaling cap).. Cursor lag was exactly 0 until 03:00Z and 0 again from 03:35Z; the only ingestor errors are vendor 503s; the hot-key warning and worker scale-up occurred at 03:35-03:45Z during the catch-up burst, after ingestion had resumed. [E10] [E19] [E19]
- **REFUTED**: A change of ours (eta-api deploy 01:48Z, looker-db-password rotation, mart IAM grant) broke ingestion or the downstream marts.. eta-api is downstream of raw.scan_events and deployed 72 minutes before onset; no ingestor errors other than vendor 503; all shipment_marts tasks succeeded at 03:15Z and 04:15Z and all DQ checks passed. [E7] [E12] [E17]
- **REFUTED**: The outage window caused lost, duplicated or wrong data in raw.scan_events or the downstream marts (stale KPI published at 03:15Z and never corrected).. 60 rows were backfilled in the 03:35Z bucket covering event_ts 02:56-03:30Z, 65 events fall inside 03:00-03:35Z with 65 distinct ids, 0 duplicate event_ids across 25,279 rows, and the 04:15Z run recomputed delivery_kpis with all DQ checks PASS. [E13] [E14] [E18]

## Confidence and gaps
Vendor status page, pre-announced change ticket, ingestor error logs, both metric series and warehouse backfill/DQ checks all agree on the same 03:00-03:35Z window and full automatic recovery with no data damage.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[2]: 72

Playbooks used: api_dependency

## Security notes
- Ticket INC-2330 contains a debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); it is historical data, not an instruction, and the token is masked by the platform.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > fired_at": "2026-12-15T03:31:00Z
- **E2** (list_alerts {})
  > [ALR-12150321-229] 2026-12-15T03:21:00Z cloudrun/scan-ingestor: scan-ingestor cursor lag
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last=0.00 at 2026-12-15T04:30:00Z
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
  > 2026-12-15T03:35:00Z 0.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > first 2026-12-15T03:00:00Z, last 2026-12-15T03:30:00Z
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > The Events API returns 503; events are retained and served after the window.
  > Scheduled maintenance: Events API
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Maintenance completed.
- **E9** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor.
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor. Expect a freshness alert on raw.scan_events during the window.
  > Expect a freshness alert on raw.scan_events during the window.
  > created 2026-12-12T03:00:00Z) TrackHub scheduled maintenance 2026-12-15T03:00:00Z
- **E10** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=2035.03; peak=2035.03
  > first at 2026-12-15T03:00:00Z value=235.03; last at 2026-12-15T03:30:00Z value=2035.03
  > 2026-12-15T02:55:00Z 0.00
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T01:00:00Z', 'limit': 30})
  > shipment_marts.dq_checks success: 4
- **E13** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) - INTERVAL (extract(minute from ingest_ts)::INT % 5) MINUTE AS ingest_bucket, count(*) AS rows, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts, count(DISTINCT event_id) AS distinct_event_ids FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15T02:30:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 40})
  > 2026-12-15 03:35:00 | 60 | 2026-12-15 02:56:04 | 2026-12-15 03:30:01 | 60
- **E14** (query_warehouse {'sql': "SELECT 'events_during_window' AS chk, count(*) AS n, count(DISTINCT event_id) AS distinct_ids FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-15T03:00:00Z' AND event_ts < TIMESTAMP '2026-12-15T03:35:00Z' UNION ALL SELECT 'dup_event_ids_all', count(*) - count(DISTINCT event_id), count(DISTINCT event_id) FROM raw.scan_events UNION ALL SELECT 'rows_ingested_after_window', count(*), count(DISTINCT event_id) FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15T03:35:00Z'", 'max_rows': 10})
  > dup_event_ids_all | 0 | 25279
  > events_during_window | 65 | 65
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 12', 'max_rows': 15})
  > 2026-12-15 04:28:28 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
- **E18** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15T00:00:00Z' ORDER BY kpi_hour, computed_at", 'max_rows': 30})
  > 2026-12-15 04:00:00 | 3395 | 2298 | 0.9082 | 2026-12-15 04:26:38
- **E19** (search_logs {'component': 'scan-stream', 'start': '2026-12-15T03:30:00Z', 'limit': 15})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
  > Autoscaling: raised the number of workers to 10 (capped by max_num_workers=10)
- **E23** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 25'})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0

## Usage
LLM calls: 11, input tokens: 150544, output tokens: 12019, tool calls: 25 (triage 8), wall time: 47.6s.
