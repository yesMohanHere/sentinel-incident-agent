# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream orders-cdc stopped delivering changes from cloudsql/orders-db: freshness_seconds rose from a 30s baseline to 5802s at 06:45Z, the stream logs 'Connection to source refused: FATAL: the database system is starting up' with the backfill paused pending manual resume, and raw.orders has received no rows since 05:09:02Z. |
| **Why** | The planned Cloud SQL maintenance restart of orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) probably made the source refuse connections while it came back up; Datastream orders-cdc exhausted its 5 reconnect attempts and paused its backfill pending manual resume, so the stream stopped reading changes and will not self-heal. Inferred from the maintenance notice, the timing and the Datastream error text: no Cloud SQL logs or metrics exist in this telemetry to show the restart taking effect or whether the instance is now accepting connections. |
| **What to change** | Infrastructure change: Resume the paused Datastream backfill for orders-cdc from its last processed position (after confirming cloudsql/orders-db is accepting connections), then re-run shipment_marts so the marts are rebuilt from the replayed rows. No repository file changes. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Resume the paused Datastream backfill for orders-cdc from its last processed position (after confirming cloudsql/orders-db is accepting connections), then re-run shipment_marts so the marts are rebuilt from the replayed rows. No repository file changes. [E25] [E7] [E24]

Why this fixes it: The stream stopped reading because Datastream exhausted its 5 reconnect attempts while orders-db was restarting for the planned minor-version upgrade and paused the backfill pending manual resume; it will not retry on its own. Resuming the backfill from the last position processed (raw.orders max _cdc_ts 2026-12-15 05:09:02Z) restores the missing changes without skipping or duplicating them, and re-running the hourly DAG afterwards replaces the marts that were silently refreshed from stale input. Raising thresholds or adding retries would not restore the missing rows.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The stalled machinery is a managed Datastream stream whose backfill is paused pending manual resume; the resume is a Datastream console/API action, and the repository holds no Datastream stream definition or resume job to edit.

Confirm first:

- [ ] Confirm from Cloud SQL logs/metrics or a test connection that cloudsql/orders-db has finished the 05:04Z restart and is accepting connections.
- [ ] Confirm from the Datastream console/API that orders-cdc backfill is still paused (not already resumed) and that the last successful read is 2026-12-15 05:09:02Z.
- [ ] Confirm the resume starts from the recorded last position so the gap window is neither skipped nor duplicated.

### Steps for the engineer

1. Confirm cloudsql/orders-db is accepting connections (Cloud SQL console / Cloud Logging operations log for the 05:04Z restart, or a test connection as the Datastream user). Do not resume while the source still refuses connections.
2. Record the last position processed: raw.orders max(_cdc_ts) = 2026-12-15 05:09:02Z and max(created_ts) = 2026-12-15 05:08:17Z, so the resume can be checked for neither gaps nor duplicates.
3. In the Datastream console, open the orders-cdc stream and use its Resume backfill control (per runbook RB-103) to continue from that recorded position; this is reversible by pausing the stream again if the replay misbehaves.
4. Watch datastream freshness_seconds return toward the 30s baseline and confirm new rows land in raw.orders with _cdc_ts after 05:09:02Z.
5. Once the gap is closed, trigger one shipment_marts run (stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis) so mart.fct_shipments and mart.delivery_kpis are rebuilt from the replayed raw.orders.
6. Reconcile counts between source and destination for the gap window (orders changed in cloudsql/orders-db since 05:09:02Z vs rows in raw.orders with _cdc_ts in that window) and check for duplicate keys before closing the incident.

### Impact of the change

Resuming the backfill restores the order changes created after 05:09:02Z to raw.orders and lets the marts be rebuilt from complete data; until then the gap grows by the minute and every consumer of mart.fct_shipments and mart.delivery_kpis sees stale shipment and delivery KPIs with no failed run to flag it.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming while orders-db is still starting up burns the reconnect attempts again and re-pauses the backfill. | medium | Confirm the instance accepts connections and the restart completed before resuming; if it still refuses, wait and re-check rather than resuming repeatedly. |
| The replay window (05:09:02Z onward) produces duplicate or late rows in raw.orders if the stream resumes from a position other than the last processed one. | medium | Resume from the recorded last position and reconcile counts and duplicate keys for the gap window before rebuilding the marts. |
| The marts are rebuilt before the backfill has caught up, leaving mart.fct_shipments and mart.delivery_kpis stale again. | low | Trigger the shipment_marts run only after raw.orders shows rows with _cdc_ts after 05:09:02Z and freshness is back near baseline. |

### How to validate it

| Check | Expected |
|---|---|
| Datastream stream orders-cdc state and backfill status after resume | Backfill running/resumed, no 'manual resume required' error in datastream logs |
| datastream.googleapis.com/stream/freshness_seconds for orders-cdc | Falls from 5802s back toward the 30s baseline within minutes of resume |
| SELECT max(_cdc_ts), count(*) FILTER (WHERE _cdc_ts >= TIMESTAMP '2026-12-15 05:10:00') FROM raw.orders | max(_cdc_ts) advances past 2026-12-15 05:09:02Z and rows_since_0510 is greater than 0 |
| Reconcile order changes in cloudsql/orders-db since 05:09:02Z against raw.orders rows in the same window | Counts match with no duplicate order keys |
| shipment_marts run after the gap closes; mart.fct_shipments max(last_scan_ts) | Run succeeds and max(last_scan_ts) advances past 2026-12-15 06:14:49Z |

### Rollback

Pause the orders-cdc stream backfill again from the Datastream console, then re-establish the last clean position (raw.orders max _cdc_ts 2026-12-15 05:09:02Z) and reconcile the gap window before any further resume; the marts can be re-run from the restored raw.orders once the stream is healthy.

Roll back when: Duplicate order keys appear in raw.orders for the gap window, freshness_seconds keeps climbing after the resume, or the stream logs 'manual resume required' again.

### Alternatives not chosen

- Wait for Datastream to self-heal: The backfill is paused pending manual resume after 5 failed reconnect attempts, so it will not retry on its own and the gap keeps growing.
- Raise the freshness threshold or add retries: That hides the alert without restoring the missing order changes; the root cause is the paused backfill.
- Rebuild raw.orders from a source dump: A full rebuild is far larger than the fix needs; resuming the paused backfill from the last processed position restores only the missing window.

### Later

- Code change: Add a freshness/row-count gate on raw.orders to shipment_marts (or a DQ check) so the DAG fails instead of silently publishing marts from stale input when the CDC stream is paused.
- Configuration change: Add a Cloud Monitoring alert on Datastream stream state / backfill paused (not only freshness) so a paused backfill pages immediately rather than after the 1800s freshness threshold.
- Escalate: Ask the Cloud SQL maintenance owners to sequence future minor-version restarts with the CDC stream (or confirm Datastream reconnect settings) so a <2 min restart does not exhaust the 5 reconnect attempts.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

## Root cause
The planned Cloud SQL maintenance restart of orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) probably made the source refuse connections while it came back up; Datastream orders-cdc exhausted its 5 reconnect attempts and paused its backfill pending manual resume, so the stream stopped reading changes and will not self-heal. Inferred from the maintenance notice, the timing and the Datastream error text: no Cloud SQL logs or metrics exist in this telemetry to show the restart taking effect or whether the instance is now accepting connections. [E7] [E25] [E22]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, CHG-5540)

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The alerting metric really crossed its threshold and the condition has not cleared: the CDC stream is paused pending manual resume, approx. 100 minutes of order changes are missing from raw.orders, and downstream tier-1 marts are being rebuilt on stale input with no failed run to flag it. [E4] [E25] [E24]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing to 5802s at 06:45Z, the stream still reports 'manual resume required' at 06:45Z, and raw.orders has received zero rows since 05:09:02Z, so the gap is still open and needs a human to resume the backfill. [E4] [E25] [E24]

## Impact
Order changes created in cloudsql/orders-db after 05:09:02Z are not in raw.orders (approx. 100 minutes of missing data at the investigation clock, zero rows ingested since 05:10Z) and the gap keeps growing; shipment_marts runs still succeed, so mart.fct_shipments and mart.delivery_kpis are silently refreshed from stale raw data (all 3450 mart rows carry updated_at after 05:10Z) and any consumer of those marts sees stale shipment/delivery KPIs. If the stream is not resumed, the gap widens indefinitely and the paused backfill must be replayed, with a risk of duplicate or late rows in the gap window. [E24] [E24] [E17]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion (datastream/orders-cdc -> bq/raw.orders) is broken with approx. 100 minutes of order changes missing and staleness still growing, and the tier-1 marts fct_shipments/delivery_kpis are being rebuilt on stale raw data; no failed run surfaces it and a manual resume is required, so SLA is breached with limited external impact so far. [E3] [E4] [E25]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal, P4) is unrelated to the CDC stream stall; the only eta-api events near the onset are an unrelated deploy and a slow-read warning. |

## Causal chain
1. Planned Cloud SQL maintenance restarts orders-db at 05:04Z for a minor version upgrade (announced downtime < 2 min). (2026-12-15T05:04:00Z) [E7] [E22]
2. While the database is starting up it refuses Datastream's connections ('FATAL: the database system is starting up'); the last change reaches raw.orders at 05:09:02Z. (2026-12-15T05:09:02Z) [E25] [E24]
3. After 5 failed reconnect attempts Datastream pauses the backfill and requires manual resume, so it stops retrying and no further events are read. (2026-12-15T05:15:00Z) [E25]
4. Stream freshness grows linearly (702s at 05:20Z to 5802s at 06:45Z) and crosses the 1800s threshold for 10 minutes, firing ALR-12150545-740 at 05:46Z. (2026-12-15T05:46:00Z) [E4] [E1]
5. Downstream shipment_marts keeps succeeding on the stale raw.orders, so mart.fct_shipments and mart.delivery_kpis are refreshed from data that stops at 05:09:02Z with no failed run to flag it. (2026-12-15T05:15:31Z) [E17] [E24]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db for minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10 (announced downtime < 2 min). | E7 |
| 2026-12-15T05:09:02Z | Last change ingested into raw.orders (_cdc_ts); zero rows in any later 10-minute bucket. | E24 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, database starting up, backfill paused after 5 failed reconnect attempts, manual resume required. | E25 |
| 2026-12-15T05:20:00Z | Freshness begins its monotonic climb (702.37s) and keeps rising every 5 minutes. | E4 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires: freshness 2202.4s > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:45:00Z | Last visible freshness point 5802.37s and last visible error log, still reporting the paused backfill. | E4 |

## Hypotheses considered
- **SUPPORTED**: The planned Cloud SQL maintenance restart of orders-db at 05:04Z broke Datastream's source connection; after 5 failed reconnects the backfill paused and requires manual resume, so the stream is stalled and will not self-heal.. Maintenance event at 05:04Z, last raw.orders row at 05:09:02Z, the same 'database system is starting up' / 'manual resume required' error repeated every 15 minutes from 05:15Z through 06:45Z, freshness rising linearly to 5802s, and the runbook explicitly notes the stream may need resume after a DB restart. [E7] [E25] [E11]
- **REFUTED**: A credential, permission or network change broke Datastream's connection to Cloud SQL.. The refusal is a PostgreSQL startup message, not 401/403 or a network error, and the only IAM/secret changes in the window are an unrelated looker-db-password rotation and a mart dataViewer grant. [E25] [E7]
- **REFUTED**: False alarm: a transient freshness blip that recovered on its own with no lasting data loss.. Freshness is still climbing at the last visible point, raw.orders has zero rows since 05:09:02Z, and the stream is paused pending manual resume, so nothing recovered. [E4] [E24]
- **INCONCLUSIVE**: The Cloud SQL maintenance restart itself did not complete normally (instance still in startup/recovery long after the announced < 2 min downtime), i.e. a provider-side platform failure rather than just a paused stream.. No Cloud SQL logs or metric series exist in this telemetry (0 entries for cloudsql/orders-db, no cloudsql time series), so I cannot tell whether the instance is now accepting connections or still starting up; the identical Datastream message repeated every 15 minutes may be a replayed last error while the stream is paused. [E9] [E12]

## Confidence and gaps
The mechanism (maintenance restart -> source refused connections -> backfill paused pending manual resume -> freshness grows, raw.orders gap, marts refreshed on stale input) is well supported by logs, the metric and table rows, and matches the runbook. Confidence stays at medium because the root fault itself is inferred from timing and the Datastream error text: there are no Cloud SQL logs or metrics to show the restart taking effect or whether the instance has since recovered, and the repeated error may be a replayed last message.

Missing evidence:
- Cloud SQL orders-db instance logs and metrics (operations log, uptime/connection metrics) for 05:04Z onward, to confirm the restart and whether the instance is now accepting connections; obtainable from the Cloud SQL console / Cloud Logging for cloudsql.googleapis.com.
- Datastream stream state and backfill status (paused vs. running) and the exact time of the last successful read, to confirm the pause is the reason no retries occur; obtainable from the Datastream API/console.
- A resume attempt result (or confirmation that the source is reachable) to distinguish a paused stream from a still-starting database.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 100; impact: 100; severity_rationale: 100

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E21, E22, E23, E24, E25.

Playbooks used: infra_config_change, data_pipeline, auth_permissions_connectivity, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > anomalous points (robust z\>5): 35; first at 2026-12-14T23:55:00Z value=163.27; last at 2026-12-15T06:45:00Z value=5802.37
  > last=5802.37 at 2026-12-15T06:45:00Z
  > baseline (24h before window start): median=30.00 MAD=1.50 n=288
  > 2026-12-15T05:20:00Z 702.37
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Rotated secret looker-db-password
- **E9** (search_logs {'component': 'cloudsql/orders-db', 'start': '2026-12-15T04:30:00Z', 'order': 'oldest', 'limit': 30})
  > 0 log entries in [2026-12-15T04:30:00Z, 2026-12-15T06:50:00Z] matching filters.
- **E11** (search_tickets {'query': 'orders-db maintenance datastream', 'limit': 10})
  > Stream may need resume after DB restart.
- **E12** (list_metrics {'resource': 'cloudsql/orders-db'})
  > Available time series (metric | resource):
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 20})
  > shipment_marts.fct_shipments success: 4
- **E22** (search_tickets {'component': 'cloudsql/orders-db', 'limit': 10})
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E24** (query_warehouse {'sql': "SELECT 'raw.orders' AS t, max(_cdc_ts) AS max_ingest_ts, max(created_ts) AS max_business_ts, count(*) FILTER (WHERE _cdc_ts >= TIMESTAMP '2026-12-15 05:10:00') AS rows_since_0510 FROM raw.orders UNION ALL SELECT 'mart.fct_shipments', max(updated_at), max(last_scan_ts), count(*) FILTER (WHERE updated_at >= TIMESTAMP '2026-12-15 05:10:00') FROM mart.fct_shipments", 'max_rows': 10})
  > raw.orders | 2026-12-15 05:09:02 | 2026-12-15 05:08:17 | 0
  > mart.fct_shipments | 2026-12-15 06:23:59 | 2026-12-15 06:14:49 | 3450
- **E25** (search_logs {'component': 'datastream', 'start': '2026-12-15T04:45:00Z', 'limit': 20})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > Connection to source refused: FATAL: the database system is starting up

## Usage
LLM calls: 16, input tokens: 255132, output tokens: 20945, tool calls: 31 (triage 8), wall time: 86.9s.
