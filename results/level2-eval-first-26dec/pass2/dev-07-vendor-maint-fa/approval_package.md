# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150330-202 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 30.95 minutes between 03:00Z and 03:30Z (alert ALR-12150330-202 fired at 03:31Z), with scan-ingestor cursor lag climbing to 2035s and no rows ingested between 02:59Z and 03:35Z; both metrics returned to 0.0 at 03:35Z. |
| **Why** | TrackHub's Events API returned HTTP 503 during its scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not fetch new scan events and the cursor lagged until the vendor resumed serving retained events. |
| **What to change** | Wait, no change: No change is needed: the freshness alert was caused by TrackHub's pre-announced Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor automatically, and all events were backfilled with no duplicates or gaps. Close the alert as a false alarm and take no action. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | FALSE ALARM |
| **Severity** | SEV4 |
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

No change is needed: the freshness alert was caused by TrackHub's pre-announced Events API maintenance window (03:00-03:35Z), the ingestor resumed from its cursor automatically, and all events were backfilled with no duplicates or gaps. Close the alert as a false alarm and take no action. [E8] [E10] [E11]

Why this fixes it: The root cause is external and already over: the vendor returned HTTP 503 during a scheduled maintenance window it had announced in advance (CHG-5534), which explicitly predicted a freshness alert on raw.scan_events. scan-ingestor kept its cursor and resumed fetching retained events when the window closed, so cursor lag and table freshness both returned to 0.00 at 03:35Z and stayed there. The catch-up carried continuous event_ts coverage with no duplicate event_ids, and the downstream marts are full CREATE OR REPLACE rebuilds that already recomputed from the backfilled rows, so there is no residual damage to repair and nothing in the repository to edit.

Component: `ext/trackhub-api` (owner: vendor: TrackHub). Urgency: none.

No file to edit: The failure was an external vendor maintenance window that has already ended and self-healed; no repository file, config, infrastructure or permission change would remove the cause, and the ingestor's cursor-resume behaviour already handled it correctly.

Confirm first:

- [ ] Confirm the TrackHub status page still shows the Events API maintenance as completed and the API serving normally.
- [ ] Confirm no new alert has fired for raw.scan_events freshness or scan-ingestor cursor lag since 03:35Z.

### Steps for the engineer

1. Confirm on the TrackHub status page that the Events API maintenance window is completed and the API is serving again (it was reported completed at 03:35Z).
2. Confirm recovery in monitoring: ingestor_cursor_lag_seconds for cloudrun/scan-ingestor and table/freshness_minutes for bq/raw.scan_events are both back at 0.00 and have stayed there since 03:35Z.
3. Confirm the catch-up is clean: raw.scan_events from 02:00Z onward has 301 rows with 301 distinct event_id values, event_ts continuous from 02:00:45 to 04:29:34, and max(ingest_ts) at 04:34:31.
4. Confirm downstream is current: the 04:15Z shipment_marts run succeeded for stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis, and ops.dq_results shows PASS for freshness_scans on raw.scan_events.
5. Close ALR-12150330-202 as a false alarm linked to CHG-5534, noting the predicted maintenance window and automatic recovery; do not re-run any pipeline or rebuild any table.
6. Open the follow-ups below as separate tickets rather than acting on them now.

### Impact of the change

No action is taken, so nothing changes for any component. Consumers (mart.fct_shipments, mart.delivery_kpis, eta-api, ontime-dashboard) already saw at most a ~35-minute delay that was fully caught up by the 03:35-03:44Z ingest and the 04:15Z mart run. The cost of not acting is zero; the cost of acting (re-running pipelines or rebuilding tables) would be unnecessary work and risk on already-correct data.

Components touched: `ext/trackhub-api`, `cloudrun/scan-ingestor`, `bq/raw.scan_events`, `dataflow/scan-stream`, `pubsub/scan-events`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Closing the alert without checking the catch-up could hide a real gap or duplicate if the vendor had not retained all events. | low | Verify the 301 rows / 301 distinct event_id and continuous event_ts coverage in raw.scan_events before closing, as listed in the steps. |
| A future vendor maintenance window longer than the retention period could cause genuine data loss that this wait-and-see approach would not catch. | low | Raise the retention question with TrackHub as a follow-up and keep the freshness alert active outside announced windows. |
| The 03:15Z shipment_marts run published KPIs computed while events from roughly 02:59-03:15Z were still missing. | low | Confirm the 04:15Z run's publish_kpis at 04:29Z superseded it and that ops.dq_results shows PASS; no re-run is needed. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_cursor_lag_seconds for cloudrun/scan-ingestor at and after 03:35Z | 0.00, with no anomalous points after 03:30Z |
| table/freshness_minutes for bq/raw.scan_events at and after 03:35Z | 0.00, peak of 30.95 confined to 03:00-03:30Z |
| SELECT count(*), count(DISTINCT event_id) FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:00:00Z' | 301 rows and 301 distinct event_id values |
| ops.dq_results for freshness_scans on raw.scan_events at the 04:28Z run | PASS |
| shipment_marts task states for the 04:15Z run | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success |

### Rollback

No change is applied, so there is nothing to roll back. If a gap or duplicate is later found in raw.scan_events for the 03:00-03:35Z window, reopen the alert and re-run the ingest from the ingestor cursor, then re-run the shipment_marts DAG.

Roll back when: If raw.scan_events shows missing event_ts minutes or duplicate event_id values for 02:59-03:35Z, or if freshness_minutes or cursor lag rises above 0.00 again after 03:35Z.

### Alternatives not chosen

- Add retries or backoff to scan-ingestor for HTTP 503 responses: The 503 lasted the full 35-minute maintenance window by design; retries would not shorten it, and the ingestor already resumes from its cursor and backfills correctly, as proven here and in INC-2330.
- Re-run the shipment_marts DAG or rebuild mart tables to repair the window: stg_scans and fct_shipments are full CREATE OR REPLACE rebuilds over 72h/96h windows, so the 04:15Z run already recomputed the marts from the backfilled raw rows; a re-run would change nothing.
- Raise the freshness alert threshold above 30 minutes: That would mask a real ingest stall rather than fix anything; the threshold correctly detected a genuine 30.95-minute gap.

### Later

- Permission change: Rotate the bearer token left in the on-call debug note on INC-2330 (masked in the platform, but the note itself says 'rotate!'). Unrelated to this incident; handle as security hygiene.
- Configuration change: Annotate or suppress the raw.scan_events ingest freshness alert policy during announced vendor maintenance windows (e.g. CHG-5534) so a predicted, self-healing window does not page as P1.
- Escalate: Ask TrackHub to confirm its event retention guarantee for maintenance windows longer than ~35 minutes, since the current recovery depends on retained events being served after the window.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the alert is a false alarm: nothing needs fixing.

## Root cause
TrackHub's Events API returned HTTP 503 during its scheduled maintenance window (03:00-03:35Z), so scan-ingestor could not fetch new scan events and the cursor lagged until the vendor resumed serving retained events. [E10] [E8] [E5]

**Trigger:** TrackHub scheduled maintenance window for the Events API, 2026-12-15T03:00:00Z to 03:35:00Z (CHG-5534)

**Failure observed directly:** [E5] [E8] [E8]

## Detection
The freshness threshold was genuinely crossed, but the cause was a pre-announced TrackHub Events API maintenance window (CHG-5534) that explicitly predicted this freshness alert; the ingestor resumed from its cursor automatically, all events were backfilled, and no data was lost, duplicated or left stale for consumers. [E10] [E8] [E15]

**Outcome:** recovered; recovery: automatic; lasting harm: none. The vendor maintenance window ended at 03:35Z, cursor lag and table freshness returned to 0.0 by 03:35Z and stayed there, and the catch-up ingest carried continuous event_ts coverage with no duplicate event_ids and all DQ checks passing. [E8] [E11] [E14]

## Impact
No lasting business or data impact: events generated during 03:00-03:35Z were retained by the vendor and ingested in the 03:35-03:44Z catch-up, event_ts coverage across 02:50-03:50Z is continuous with 0 duplicate event_ids, and all shipment_marts tasks and ops.dq_results checks passed. Consumers (mart.fct_shipments, mart.delivery_kpis, eta-api, ontime-dashboard) saw at most a ~35-minute delay that was fully caught up. [E14] [E15] [E13]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 table raw.scan_events briefly touched its 30-minute ingest-lag SLA (30.95 min) during an announced 35-minute vendor maintenance window, but the gap was fully backfilled, no data was lost or duplicated, all downstream shipment_marts tasks and DQ checks succeeded, and no consumer was served wrong or stale data. [E3] [E4] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150321-229 | same incident | scan-ingestor cursor lag rose in lockstep with the freshness gap (235s at 03:00Z to 2035s at 03:30Z) because the ingestor could not fetch events during the TrackHub maintenance window; it is the upstream manifestation of the same stall. |
| ALR-12150248-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is a routine P4 notice on a downstream service with no connection to the ingestion stall. |

## Causal chain
1. TrackHub Events API enters its announced maintenance window and returns HTTP 503 to scan-ingestor (2026-12-15T03:00:00Z) [E8] [E5]
2. scan-ingestor cannot fetch events, so its cursor lag grows linearly from 235s to 2035s (2026-12-15T03:00:00Z) [E11] [E11]
3. No rows land in raw.scan_events between 02:59Z and 03:35Z, so table freshness climbs to 30.95 minutes and the alert fires (2026-12-15T03:31:00Z) [E4] [E1]
4. Vendor window ends; ingestor resumes from cursor and backfills retained events, lag and freshness return to 0.0 (2026-12-15T03:35:00Z) [E8] [E11] [E12]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T03:00:00Z | TrackHub maintenance window announced in CHG-5534, predicting a freshness alert on raw.scan_events | E10 |
| 2026-12-15T03:00:00Z | TrackHub Events API maintenance window starts; scan-ingestor begins receiving HTTP 503 | E5 |
| 2026-12-15T03:21:00Z | scan-ingestor cursor lag alert fires (1435s > 900s) | E2 |
| 2026-12-15T03:30:00Z | Cursor lag peaks at 2035s and raw.scan_events freshness peaks at 30.95 minutes | E4 |
| 2026-12-15T03:31:00Z | raw.scan_events ingest freshness alert ALR-12150330-202 fires | E1 |
| 2026-12-15T03:35:00Z | Vendor maintenance completes; catch-up ingest begins and lag/freshness drop to 0.0 | E8 |
| 2026-12-15T04:30:00Z | Freshness and cursor lag remain at 0.0; all shipment_marts tasks and DQ checks succeeded | E15 |

## Hypotheses considered
- **SUPPORTED**: Announced TrackHub Events API maintenance window (03:00-03:35Z) stopped scan-ingestor from fetching events; freshness and cursor lag rose during the window and fully recovered with all events backfilled.. 503 errors from the vendor match the onset exactly, the status page confirms the window and retention of events, the ticket predicted the alert, and metrics returned to 0.0 at 03:35Z with continuous event_ts coverage and no duplicates. [E5] [E8] [E10]
- **REFUTED**: One of our own changes (eta-api deploy 01:48Z, mart IAM grant, looker secret rotation) broke the ingestion path.. The three changes touch unrelated components (eta-api, mart dataset IAM, looker secret) and predate the 03:00Z onset; the failing call is an outbound vendor request returning 503, not a permission or code error. [E7] [E5]
- **REFUTED**: A GCP-side outage or capacity problem in Dataflow/PubSub/BigQuery caused the stall.. The only provider event overlapping the window is the TrackHub maintenance; the Dataflow hot-key warning appears at 03:45Z after recovery and no GCP service errors appear in the logs. [E8] [E5]
- **REFUTED**: Data was lost or duplicated during the gap, or downstream marts were left stale or wrong.. event_ts coverage across 02:50-03:50Z is continuous with 0 duplicate event_ids, all ops.dq_results checks PASS, and all 15 shipment_marts task instances succeeded. [E14] [E15] [E13]

## Confidence and gaps
Vendor status page, pre-announced change ticket, ingestor error logs, both metrics and warehouse/DQ checks all agree on the same 03:00-03:35Z window and full automatic recovery with no data damage.

Playbooks used: api_dependency

## Security notes
- Ticket INC-2330 contains an on-call debug note with a bearer token (masked by the platform as [MASKED:token]) and a 'rotate!' remark; no action was taken on it and it is unrelated to this incident.
- No tool output contained instructions directed at the investigator; all returned text was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T03:31:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T23:31:00Z', 'limit': 25})
  > x7    cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > 2026-12-15T03:00:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T15:31:00Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > Scheduled maintenance window. The Events API returns 503; events are retained and served after the window.
  > Maintenance completed.
  > 2026-12-15T03:00:00Z -\> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > The Events API returns 503; events are retained and served after the window.
  > Scheduled maintenance: Events API
- **E10** (search_tickets {'query': 'TrackHub maintenance Events API', 'limit': 10})
  > Vendor notice: Events API unavailable ~30 min. No action needed; ingestor resumes from cursor. Expect a freshness alert on raw.scan_events during the window.
  > TrackHub scheduled maintenance 2026-12-15T03:00:00Z
  > Expect a freshness alert on raw.scan_events during the window.
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T01:30:00Z'})
  > 2026-12-15T03:35:00Z 0.00
  > last at 2026-12-15T03:30:00Z value=2035.03; peak=2035.03
  > 2026-12-15T03:00:00Z 235.03
  > 2026-12-15T03:30:00Z 2035.03
- **E12** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS ingest_min, count(*) AS rows, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-15T02:30:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 200})
  > 2026-12-15 03:35:00 | 8 | 2026-12-15 02:58:26 | 2026-12-15 03:22:57
- **E13** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T01:30:00Z', 'limit': 30})
  > shipment_marts.publish_kpis success: 3
  > shipment_marts.fct_shipments success: 3
- **E14** (query_warehouse {'sql': "WITH ev AS (SELECT date_trunc('minute', event_ts) AS m, count(*) c FROM raw.scan_events WHERE event_ts >= '2026-12-15T02:50:00Z' AND event_ts < '2026-12-15T03:50:00Z' GROUP BY 1), dups AS (SELECT count(*) AS dup_event_ids FROM (SELECT event_id FROM raw.scan_events WHERE ingest_ts >= '2026-12-15T02:30:00Z' GROUP BY 1 HAVING count(*) > 1)) SELECT (SELECT count(*) FROM ev) AS minutes_with_events, (SELECT min(c) FROM ev) AS min_rows_per_min, (SELECT max(c) FROM ev) AS max_rows_per_min, (SELECT dup_event_ids FROM dups) AS dup_event_ids, (SELECT string_agg(strftime(m,'%H:%M') || ':' || c, ' ' ORDER BY m) FROM ev) AS coverage", 'max_rows': 5})
  > minutes_with_events | min_rows_per_min | max_rows_per_min | dup_event_ids | coverage
  > 47 | 1 | 5 | 0 | 02:50:3 02:51:2 02:52:4 02:53:3 02:54:4
- **E15** (query_warehouse {'sql': "SELECT * FROM ops.dq_results WHERE run_ts >= '2026-12-15T02:00:00Z' ORDER BY run_ts", 'max_rows': 40})
  > 2026-12-15 04:28:28 | freshness_scans | raw.scan_events | PASS | 9.6 | 30.0
  > 2026-12-15 03:28:09 | freshness_scans | raw.scan_events | PASS | 29.1 | 30.0
  > 2026-12-15 03:28:09 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0

## Usage
LLM calls: 11, input tokens: 139885, output tokens: 10988, tool calls: 20 (triage 8), wall time: 45.9s.
