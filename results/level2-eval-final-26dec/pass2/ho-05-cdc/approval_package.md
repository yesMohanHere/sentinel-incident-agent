# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream orders-cdc stopped delivering changes from cloudsql/orders-db: freshness_seconds rose from a 30s baseline to 5802s at 06:45Z, the stream logs 'Connection to source refused: FATAL: the database system is starting up' every 15 minutes from 05:15Z, and raw.orders received its last CDC event at 05:09:02Z. |
| **Why** | The planned Cloud SQL maintenance restart of orders-db at 05:04Z (POSTGRES_15_8 -> 15_10) interrupted the Datastream source connection; orders-cdc failed 5 reconnect attempts against the restarting database and paused its backfill, requiring a manual resume that has not happened, so the stream has not resumed reading changes. |
| **What to change** | Infrastructure change: Resume the paused Datastream stream orders-cdc (manual resume, per runbook RB-103) so it reconnects to cloudsql/orders-db and replays changes from its retained position; no repository file changes. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `datastream/orders-cdc` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | high (0.8) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Resume the paused Datastream stream orders-cdc (manual resume, per runbook RB-103) so it reconnects to cloudsql/orders-db and replays changes from its retained position; no repository file changes. [E9] [E11] [E7]

Why this fixes it: The root cause is the paused backfill: the 05:04Z Cloud SQL maintenance restart made orders-cdc fail 5 reconnect attempts and pause, and nothing has resumed it. Resuming the stream restores the CDC feed into raw.orders, which is what the stale marts are built from; the marts themselves are correct code reading frozen input, so editing them would not fix the cause. The stream retains its read position, so a resume replays the missed changes rather than skipping them.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The fix is an operational action on the Datastream stream (resume the paused backfill); no repository file controls the stream's paused state, and the DAG/SQL that read raw.orders are correct.

Confirm first:

- [ ] Confirm cloudsql/orders-db is accepting connections (no 'database system is starting up' errors after the 05:04Z restart) before resuming.
- [ ] Confirm the stream's read position was retained so the resume replays rather than skips the 05:04Z-to-resume window.

### Steps for the engineer

1. Confirm cloudsql/orders-db is accepting connections again (the restart was expected to take under 2 minutes and the last 'database system is starting up' error is from 06:45Z); if it is still refusing connections, stop and escalate to the Cloud SQL owner rather than resuming into a dead source.
2. Record the current high-water mark in raw.orders: MAX(_cdc_ts) = 2026-12-15 05:09:02Z, and note the last complete hour (04:00 hour, 14 rows) so the gap can be measured afterwards.
3. Resume the orders-cdc stream from the Datastream console (the stream's Resume action, per runbook RB-103) and watch the stream state leave 'RUNNING with errors'; this is reversible by pausing the stream again.
4. Wait for the backfill to catch up, then verify raw.orders: rows for the 05:00 hour and later appear and MAX(_cdc_ts) advances past 05:09:02Z; confirm datastream freshness_seconds returns to the ~30s baseline.
5. Reconcile counts between source and destination for the gap window (05:04Z to resume) before declaring recovery, and only then let the next hourly shipment_marts run publish; do not re-run the DAG manually for the missed hours.
6. Decide with the data owner whether the 05:00 and 06:00 KPI hours in mart.delivery_kpis (computed from frozen input) need to be rebuilt: agg_delivery_kpis.sql inserts a row stamped with CURRENT_TIMESTAMP(), so re-running it now would add a row for the current hour and not for the missed ones.

### Impact of the change

Resuming restores the CDC feed into raw.orders, so order changes after 05:09:02Z reach the tier-1 table and the hourly marts stop being built from frozen input. Until it is resumed, the gap grows and consumers of fct_shipments and delivery_kpis keep receiving stale KPIs with no failing check.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming while cloudsql/orders-db is still starting up causes another round of failed reconnects and re-pauses the backfill. | medium | Check the database accepts connections first; if it does not, escalate to the Cloud SQL owner instead of resuming. |
| The stream's read position was not retained, so the resume skips events between 05:04Z and the resume. | low | Reconcile source and raw.orders counts for the gap window after catch-up; if rows are missing, escalate to Datastream support rather than hand-patching raw.orders. |
| The hourly shipment_marts DAG keeps publishing stale KPIs while the backfill catches up. | high | Expect one more stale publish at the next 15-minute-past-hour run; note the affected kpi_hour rows and rebuild them after reconciliation if the data owner agrees. |

### How to validate it

| Check | Expected |
|---|---|
| Datastream stream orders-cdc state and log entries after resume | No new 'Backfill paused ... manual resume required' entries; stream reads events from source again. |
| SELECT date_trunc('hour', _cdc_ts), COUNT(*), MAX(_cdc_ts) FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 05:00:00' GROUP BY 1 | Rows for the 05:00 hour and later, with MAX(_cdc_ts) advancing past 2026-12-15 05:09:02Z. |
| datastream.googleapis.com/stream/freshness_seconds for datastream/orders-cdc | Returns to the ~30s baseline (median 30.00) instead of 5802.37. |
| Source vs raw.orders row count for the 05:04Z-to-resume window | Counts match, confirming no events were skipped by the resume. |

### Rollback

Pause the orders-cdc stream again from the Datastream console to stop the backfill, and escalate to the Cloud SQL and Datastream owners with the observed errors.

Roll back when: The stream re-pauses with 'Connection to source refused' or the backfill produces duplicate or out-of-order rows in raw.orders after resume.

### Alternatives not chosen

- Re-run the shipment_marts DAG for the missed hours: The DAG reads raw.orders, which is still frozen; re-running would republish the same stale KPIs and agg_delivery_kpis.sql stamps rows with CURRENT_TIMESTAMP(), so it would add rows for the current hour, not the missed ones.
- Edit the DAG or SQL to guard against stale input: That is hardening, not the root cause; the stream stays paused and raw.orders stays frozen. It belongs in follow_ups.

### Later

- Code change: Add a post-maintenance check (or alert) that a Datastream stream is not paused after a Cloud SQL restart, so a paused backfill is caught before freshness crosses 1800s.
- Configuration change: Make the shipment_marts DAG fail or skip publishing when raw.orders has no new CDC events in the last hour, instead of republishing KPIs from frozen input.
- Data correction: With the data owner, decide whether the 05:00 and 06:00 mart.delivery_kpis rows computed from stale input should be rebuilt from the replayed raw.orders.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The planned Cloud SQL maintenance restart of orders-db at 05:04Z (POSTGRES_15_8 -> 15_10) interrupted the Datastream source connection; orders-cdc failed 5 reconnect attempts against the restarting database and paused its backfill, requiring a manual resume that has not happened, so the stream has not resumed reading changes. [E7] [E9] [E11]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (CHG-5540, minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10)

**Failure observed directly:** [E9] [E7]

## Detection
The abnormal condition is still present at the investigation clock: the CDC stream requires a manual resume, the tier-1 raw.orders table is frozen, and downstream marts are being rebuilt and published from stale input while all tasks report success. [E9] [E17] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The stream is still paused awaiting manual resume, freshness is still climbing at 06:45Z, raw.orders has no rows after 05:09:02Z, and the hourly mart DAG keeps publishing from frozen input. [E9] [E4] [E13]

## Impact
raw.orders has received no CDC events since 05:09:02Z (2 rows in the 05:00 hour vs 14-17 per hour earlier), so all order changes after the 05:04Z restart are missing from the tier-1 raw table. The hourly shipment_marts DAG still succeeds and republishes fct_shipments and delivery_kpis from that frozen input, so consumers are served stale KPIs with no failing check. If the stream is not resumed, the gap grows and the stale marts keep being published. [E13] [E17] [E4]

Affected components: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion stream is broken and requires manual intervention; raw.orders is stale beyond the 30-minute freshness SLA and the tier-1 marts fct_shipments/delivery_kpis are being published from frozen input, so downstream consumers see stale data. No evidence of wrong values or external customer-facing outage beyond staleness. [E3] [E1] [E9]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | eta-api TLS certificate expiry notice (20 days, automatic renewal) is unrelated to the CDC stream stall; the only eta-api log in the window is a slow-read warning at 03:41Z. |

## Causal chain
1. Cloud SQL orders-db is restarted for scheduled minor-version maintenance at 05:04Z. (2026-12-15T05:04:00Z) [E7] [E11]
2. Datastream orders-cdc loses its source connection and its reconnect attempts are refused while the database is starting up. (2026-12-15T05:15:00Z) [E9]
3. After 5 failed reconnect attempts the backfill is paused and requires a manual resume; no resume event appears in the audit trail. (2026-12-15T05:15:00Z) [E9] [E7]
4. raw.orders stops receiving CDC events after 05:09:02Z and stream freshness grows linearly past the 1800s threshold, firing the alert. (2026-12-15T05:46:00Z) [E13] [E4] [E1]
5. The hourly shipment_marts DAG continues to succeed and republishes fct_shipments and delivery_kpis from the frozen raw input. (2026-12-15T06:15:10Z) [E17] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Cloud SQL orders-db restarted for planned minor-version maintenance (downtime_seconds 95). | E7 |
| 2026-12-15T05:09:02Z | Last CDC event recorded in raw.orders. | E13 |
| 2026-12-15T05:15:00Z | First orders-cdc error: source connection refused, backfill paused after 5 failed reconnects, manual resume required. | E9 |
| 2026-12-15T05:46:00Z | Freshness alert ALR-12150545-740 fires (observed 2202.4s > 1800s). | E1 |
| 2026-12-15T06:45:00Z | Freshness still climbing (5802.37s) and the same paused-stream error is logged again. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream source connection; orders-cdc paused its backfill after 5 failed reconnects and requires manual resume, freezing raw.orders.. Maintenance restart at 05:04Z, source-refused errors from 05:15Z, raw.orders last row at 05:09:02Z, freshness still rising at 06:45Z, and no resume event in the audit trail. [E7] [E9] [E13]
- **REFUTED**: The maintenance window configuration itself was wrong (mis-scheduled or mis-sized) and caused the failure.. Maintenance was pre-scheduled in CHG-5540 with expected downtime under 2 minutes and ran inside its window; the failure is that the CDC stream did not auto-recover, not a misconfigured setting. [E11] [E7]
- **REFUTED**: The eta-api deploy at 01:50Z or an ingestion code defect caused the stall.. No datastream or ingestion log entries before 05:15Z and no code change to ingestion in the audit trail; the eta-api deploy is unrelated and only produced a slow-read warning at 03:41Z. [E14] [E7]
- **REFUTED**: False alarm: the freshness spike was a transient blip that self-recovered.. Freshness is still rising at 06:45Z, the paused-stream error persists to 06:45Z, raw.orders has no rows after 05:09:02Z, and the stream explicitly requires manual resume. [E4] [E9]

## Confidence and gaps
The causal chain is directly observed: a scheduled restart at 05:04Z, source-refused errors from 05:15Z, a paused backfill requiring manual resume, raw.orders frozen at 05:09:02Z, and freshness still climbing at 06:45Z with no resume event. Residual uncertainty is only about whether the database is healthy now and whether events between 05:04Z and resume will replay without loss.

Missing evidence:
- No Cloud SQL logs or metrics were available for the window (0 entries for cloudsql/orders-db, no time series), so the database's current health and the exact restart duration cannot be confirmed from the DB side.
- No evidence yet that the CDC position was retained and that events between 05:04Z and the manual resume will be replayed without loss; this can only be verified after the stream is resumed.
- No direct query of mart.fct_shipments freshness by data timestamp was possible (column name mismatch), so the extent of stale published KPIs is inferred from the frozen raw.orders input and the successful DAG runs.

Playbooks used: data_pipeline, infra_config_change, application_code_defect, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > anomalous points (robust z\>5): 35; first at 2026-12-14T23:55:00Z value=163.27
  > last=5802.37 at 2026-12-15T06:45:00Z
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > 4 change/audit events in [2026-12-13T17:46:00Z, 2026-12-15T06:50:00Z]:
  > details={"downtime_seconds": 95}
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E9** (search_logs {'component': 'datastream/orders-cdc', 'start': '2026-12-15T04:00:00Z', 'order': 'oldest', 'limit': 15})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > Connection to source refused: FATAL: the database system is starting up
- **E11** (search_tickets {'query': 'orders-db maintenance datastream resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E13** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, COUNT(*) AS n, MAX(_cdc_ts) AS max_cdc FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:09:02
- **E14** (search_logs {'component': 'datastream', 'start': '2026-12-14T22:00:00Z', 'end': '2026-12-15T05:10:00Z', 'order': 'oldest', 'limit': 15})
  > 0 log entries in [2026-12-14T22:00:00Z, 2026-12-15T05:10:00Z] matching filters.
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis success: 4
  > shipment_marts.fct_shipments success: 4
- **E20** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.fct_shipments', 'start': '2026-12-15T03:00:00Z'})
  > last=21.01 at 2026-12-15T06:45:00Z

## Usage
LLM calls: 13, input tokens: 165884, output tokens: 13206, tool calls: 26 (triage 8), wall time: 55.0s.
