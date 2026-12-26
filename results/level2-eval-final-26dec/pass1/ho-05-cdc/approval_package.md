# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream stream orders-cdc stopped delivering changes from orders-db: freshness_seconds rose from a 30s baseline to 5802s at 06:45Z, breaching the >1800s alert, with repeated 'Connection to source refused: FATAL: the database system is starting up' errors and backfill paused. |
| **Why** | The Google-scheduled Cloud SQL maintenance restart of cloudsql/orders-db at 05:04:00Z (POSTGRES_15_8 -> 15_10, 95s downtime) refused the Datastream CDC connection while the database was starting up; orders-cdc exhausted 5 reconnect attempts, paused backfill and now requires a manual resume, leaving raw.orders frozen. |
| **What to change** | Infrastructure change: Resume the paused Datastream stream orders-cdc (per runbook RB-103) so CDC from orders-db flows into raw.orders again, then re-run the hourly shipment_marts DAG once to rebuild the stale marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Resume the paused Datastream stream orders-cdc (per runbook RB-103) so CDC from orders-db flows into raw.orders again, then re-run the hourly shipment_marts DAG once to rebuild the stale marts. [E9] [E7] [E10]

Why this fixes it: The stream is not broken by code or config: it paused itself after 5 failed reconnects while orders-db was restarting for Google-scheduled maintenance, and it now requires a manual resume. Resuming the stream removes the root cause (no events read from source) and lets Datastream replay the backlog from its own position; the stale marts are a consequence and are repaired by one re-run of the DAG, not by a code change. Nothing in the repository manages the stream (no datastream/orders-cdc references), so there is no file to edit.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The Datastream stream is a managed GCP resource; the repository contains no reference to datastream/orders-cdc (repo_grep returned no matches), so the fix is an operational resume of the stream, not a file edit.

Confirm first:

- [ ] Confirm orders-db is RUNNABLE and accepting connections (the maintenance restart completed).
- [ ] Confirm the stream is still in the paused/backfill-paused state and has not already been resumed.

### Steps for the engineer

1. Confirm orders-db is up and accepting connections (Cloud SQL instance state RUNNABLE, no further maintenance in progress) before touching the stream.
2. In the Datastream console or via gcloud, resume stream orders-cdc (start/resume the paused backfill) as described in runbook RB-103.
3. Watch datastream.googleapis.com/stream/freshness_seconds for orders-cdc until it returns to the ~30s baseline, and confirm raw.orders MAX(_cdc_ts) advances past 2026-12-15 05:09:02.
4. Once raw.orders has caught up, trigger exactly one manual run of the shipment_marts DAG (stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis) so mart.fct_shipments and mart.delivery_kpis are rebuilt from complete order data.
5. Do not re-run shipment_marts more than once: agg_delivery_kpis.sql inserts a row per run keyed on CURRENT_TIMESTAMP(), so repeated runs add duplicate kpi_hour rows for the current hour and none for the missed hours; the missed 05:15Z and 06:15Z KPI hours are a gap for the data owner to decide whether to backfill.
6. Record the resume and the single DAG re-run in the incident ticket, and note that the 05:15Z/06:15Z mart snapshots published stale order data.

### Impact of the change

Order changes from orders-db flow into raw.orders again and the hourly marts are rebuilt from complete data; until then tier-1 marts and the On-Time Delivery dashboard keep serving stale order data and the gap grows.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming the stream replays a backlog of order changes into raw.orders, which may briefly raise load on the warehouse and on downstream queries. | medium | Resume outside a peak window if possible and watch freshness_seconds and raw.orders row counts until they settle. |
| The single shipment_marts re-run inserts a new mart.delivery_kpis row for the current hour while the 05:15Z and 06:15Z hours remain missing, so the KPI series has a gap. | high | Accept the gap and hand the decision on backfilling those two hours to the data owner; do not re-run the DAG repeatedly. |
| If the stream resumes but the source connection is still refused, the stream may pause again after its retry budget. | low | Verify orders-db is accepting connections before resuming, and re-check the Datastream error logs after resume. |

### How to validate it

| Check | Expected |
|---|---|
| datastream.googleapis.com/stream/freshness_seconds for orders-cdc after resume | returns to the ~30s baseline (well under the 1800s alert threshold) within a few minutes |
| SELECT MAX(_cdc_ts) FROM raw.orders | advances past 2026-12-15 05:09:02 and keeps moving |
| Datastream logs for orders-cdc after resume | no further 'Connection to source refused' or 'Backfill paused' entries |
| shipment_marts DAG run after catch-up | all five tasks succeed and mart.fct_shipments / mart.delivery_kpis reflect the caught-up order data |

### Rollback

Pause the orders-cdc stream again in Datastream if the resume causes errors or unexpected load; the marts can be left as-is until the stream is healthy.

Roll back when: The stream pauses again with source connection errors, or freshness_seconds does not fall below 1800s within 15 minutes of resume.

### Alternatives not chosen

- Wait for Datastream to resume on its own: The stream is paused and explicitly requires a manual resume; it will not recover without action and the gap keeps growing.
- Change the shipment_marts DAG or SQL to handle stale data: That treats the symptom; the root cause is the paused CDC stream, and the marts will be correct once raw.orders catches up.
- Re-run shipment_marts repeatedly to fill the missed hours: agg_delivery_kpis.sql inserts a row per run using CURRENT_TIMESTAMP(), so repeated runs duplicate the current hour and still do not fill the missed hours.

### Later

- Configuration change: Add a post-maintenance step to the Cloud SQL maintenance procedure (CHG-5540 class) that checks and resumes Datastream streams after any orders-db restart, so a paused backfill is not left for the freshness alert to find.
- Code change: Make shipment_marts fail or flag when raw.orders MAX(_cdc_ts) is older than a threshold, so dq_checks cannot pass silently on stale order data.
- Code change: Make agg_delivery_kpis idempotent for a given kpi_hour (delete-then-insert or MERGE on kpi_hour) so a re-run does not duplicate KPI rows.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The Google-scheduled Cloud SQL maintenance restart of cloudsql/orders-db at 05:04:00Z (POSTGRES_15_8 -> 15_10, 95s downtime) refused the Datastream CDC connection while the database was starting up; orders-cdc exhausted 5 reconnect attempts, paused backfill and now requires a manual resume, leaving raw.orders frozen. [E7] [E10] [E9]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (CHG-5540, minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10)

**Failure observed directly:** [E9] [E9] [E14]

## Detection
A tier-1 CDC stream is stalled with backfill paused and requiring manual resume; order data in raw.orders is frozen and downstream tier-1 marts are being served stale order data, so someone must act. [E9] [E14] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The stream is still paused awaiting manual resume, freshness is still climbing (5802s at 06:45Z), and raw.orders has received no CDC events since 05:09:02Z while downstream marts keep publishing. [E9] [E4] [E14]

## Impact
raw.orders has received no CDC events since 05:09:02Z (only 2 rows after 05:00Z), so all order changes since then are missing from the warehouse. shipment_marts runs at 05:15Z and 06:15Z succeeded and published mart.fct_shipments / mart.delivery_kpis from stale order data, and dq_checks passed, so the staleness is silent. If the stream is not resumed, the gap grows and tier-1 marts and KPIs remain wrong. [E14] [E16] [E20]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

Severity rationale: Tier-1 ingestion (orders-cdc -> raw.orders -> mart.fct_shipments / mart.delivery_kpis) has been frozen for approx. 100 minutes with the stream paused and requiring manual resume; freshness is far beyond the 1800s threshold and downstream tier-1 marts are publishing stale order data, though no failed runs or external customer-facing errors were observed. [E3] [E4] [E9]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewing) on a downstream service; unrelated to the Cloud SQL restart and CDC stall. |

## Causal chain
1. Google-scheduled Cloud SQL maintenance restarts orders-db at 05:04:00Z for a minor version upgrade (95s downtime). (2026-12-15T05:04:00Z) [E7] [E10]
2. Datastream orders-cdc loses its source connection; the database refuses connections with 'FATAL: the database system is starting up'. (2026-12-15T05:15:00Z) [E9]
3. After 5 failed reconnect attempts the stream pauses backfill and requires manual resume; it stays in this state through 06:45Z. (2026-12-15T05:15:00Z) [E9]
4. raw.orders stops receiving CDC events (last _cdc_ts 05:09:02Z) and freshness_seconds grows linearly to 5802s, firing the freshness alert. (2026-12-15T06:45:00Z) [E14] [E4] [E1]
5. Downstream shipment_marts runs continue to succeed and publish mart.fct_shipments / mart.delivery_kpis from stale order data, with dq_checks passing. (2026-12-15T06:15:00Z) [E16] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Cloud SQL maintenance restarts orders-db for minor version upgrade | E7 |
| 2026-12-15T05:09:02Z | Last CDC event ingested into raw.orders | E14 |
| 2026-12-15T05:15:00Z | First Datastream error: connection refused, backfill paused after 5 failed reconnects, manual resume required | E9 |
| 2026-12-15T05:46:00Z | Freshness alert ALR-12150545-740 fires (observed 2202.4s) | E1 |
| 2026-12-15T06:15:00Z | shipment_marts run succeeds and publishes marts from stale order data | E16 |
| 2026-12-15T06:45:00Z | Freshness reaches 5802.37s; stream still paused | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream connection; the stream paused backfill and requires manual resume, freezing raw.orders.. Maintenance restart at 05:04Z, first Datastream error at 05:15Z citing 'the database system is starting up', backfill paused, last CDC event 05:09:02Z, freshness climbing linearly. [E7] [E9] [E14]
- **REFUTED**: Datastream streaming machinery stalled independently of the source (data_pipeline defect).. No Datastream errors before 05:15Z and the stream delivered normally until 05:09Z, right after the 05:04Z DB restart; the pause is a consequence of the source refusal, not an independent machinery fault. [E9] [E9]
- **REFUTED**: Unplanned Google Cloud platform degradation affecting Datastream/Cloud SQL in the region.. No status-page incidents overlap the window; the restart was Google-scheduled maintenance already tracked in CHG-5540. [E8] [E10]
- **REFUTED**: Credential/permission or network-path failure preventing Datastream from connecting to orders-db.. The error is a server-side startup refusal, not 401/403/permission denied; the only secret rotation (looker-db-password) was ~20h earlier and unrelated to orders-cdc. [E9] [E7]

## Confidence and gaps
Direct log evidence ties the stream failure to the database startup refusal immediately after the documented maintenance restart, and warehouse queries confirm the frozen raw.orders and stale downstream marts.

Missing evidence:
- Cloud SQL server-side logs for orders-db during the restart were not available (0 entries for that component), so the exact reconnect timeline on the DB side is inferred from Datastream logs.
- No confirmation yet that the stream has been resumed or that raw.orders caught up after 06:45Z.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 100

Playbooks used: infra_config_change, data_pipeline, gcp_service, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
  > baseline (24h before window start): median=30.00 MAD=1.50 n=288
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Rotated secret looker-db-password
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E9** (search_logs {'component': 'datastream', 'start': '2026-12-14T23:00:00Z', 'order': 'oldest', 'limit': 20})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Connection to source refused: FATAL: the database system is starting up
  > 7 log entries in [2026-12-14T23:00:00Z, 2026-12-15T06:50:00Z]
  > first 2026-12-15T05:15:00Z, last 2026-12-15T06:45:00Z
- **E10** (search_tickets {'query': 'orders-db maintenance datastream backfill resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E14** (query_warehouse {'sql': "SELECT MAX(_cdc_ts) AS max_cdc_ts, COUNT(*) AS n, COUNT(*) FILTER (WHERE _cdc_ts > TIMESTAMP '2026-12-15 05:00:00') AS n_after_0500 FROM raw.orders"})
  > 2026-12-15 05:09:02 | 6775 | 2
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 7
  > run_id=scheduled__2026-12-15T06:15:00Z
- **E20** (query_warehouse {'sql': "SELECT (SELECT MAX(last_scan_ts) FROM mart.fct_shipments) AS fct_max_scan_ts, (SELECT COUNT(*) FROM mart.fct_shipments WHERE last_scan_ts > TIMESTAMP '2026-12-15 05:00:00') AS fct_rows_after_0500, (SELECT COUNT(*) FROM mart.fct_shipments) AS fct_rows"})
  > 2026-12-15 06:14:49 | 148 | 3450

## Usage
LLM calls: 10, input tokens: 128635, output tokens: 11869, tool calls: 26 (triage 8), wall time: 54.2s.
