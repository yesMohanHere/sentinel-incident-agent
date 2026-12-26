# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream stream orders-cdc stopped delivering changes from cloudsql/orders-db: freshness_seconds rose from a 30 s baseline to 5802 s by 06:45Z, crossing the 1800 s threshold and firing ALR-12150545-740 at 05:46Z; raw.orders has no rows newer than 05:09:02Z. |
| **Why** | The planned Cloud SQL maintenance restart of orders-db at 05:04Z took the source database down briefly; Datastream's orders-cdc stream failed to reconnect (5 attempts refused with 'the database system is starting up') and paused its backfill, requiring a manual resume, so no CDC events have been read since 05:09:02Z. |
| **What to change** | Infrastructure change: Resume the paused Datastream stream orders-cdc (per runbook RB-103) once Cloud SQL orders-db is confirmed accepting connections, then re-run shipment_marts so the marts recompute on the backfilled raw.orders. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `datastream/orders-cdc` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `datastream/orders-cdc` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Resume the paused Datastream stream orders-cdc (per runbook RB-103) once Cloud SQL orders-db is confirmed accepting connections, then re-run shipment_marts so the marts recompute on the backfilled raw.orders. [E5] [E10] [E18]

Why this fixes it: The stream's backfill is paused after 5 refused reconnects during the planned orders-db maintenance restart, so it reads no events and raw.orders is frozen at 05:09:02Z. Resuming the stream restarts CDC from its recorded source position, which is the only thing that restores the flow; the stale marts are a consequence and are repaired by re-running the DAG after catch-up. No repository file configures this stream, so there is nothing to edit.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The stream's state and reconnect behaviour are Datastream service settings, not repository files; repo_grep for datastream|orders-cdc|freshness found only an unrelated comment in sql/dq_checks.sql. The fix is an operational resume of the paused stream.

Confirm first:

- [ ] Cloud SQL orders-db is confirmed RUNNABLE and accepting connections; Cloud SQL metrics and logs were unavailable in this investigation, so this must be checked directly before resuming.
- [ ] Confirm the stream's recorded position is at or before 2026-12-15 05:09:02Z so the resume does not skip the gap.

### Steps for the engineer

1. Confirm Cloud SQL orders-db is healthy before touching the stream: instance state RUNNABLE and a trivial connection succeeds. The 15-minute error line is the paused stream's cached last error, so it does not prove the DB is still down; if the DB is still refusing connections, stop and escalate to the Cloud SQL owner instead of resuming.
2. Resume orders-cdc per runbook RB-103 (Datastream console or streams.patch state=RUNNING). Datastream resumes from its recorded position in the source log, so the gap since 05:09:02Z should be backfilled without skipping.
3. Watch datastream.googleapis.com/stream/freshness_seconds fall back toward its ~30 s baseline and confirm the 'no events read from source in the last 15 min' error stops recurring.
4. Reconcile before declaring recovery: compare change volume in orders-db for the 05:09Z-to-resume window against rows landed in raw.orders for the same window, and check the backfilled range for duplicate primary keys (Datastream is at-least-once); dedupe by key and _cdc_ts if duplicates appear, never truncate raw.orders.
5. Once raw.orders has caught up, re-run shipment_marts for the affected interval so stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis recompute on complete input; the 04:15Z run predates the break and needs no repeat.

### Impact of the change

Resuming restores CDC delivery into raw.orders and lets the marts be recomputed on complete data; until then freshness keeps climbing (~300 s per 5 min) and mart.fct_shipments and mart.delivery_kpis serve stale figures while dq_checks pass without flagging it.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming while orders-db is still not accepting connections fails again and leaves the stream paused with more error noise. | medium | Confirm instance state RUNNABLE and a successful connection first; if it fails, stop and escalate to Cloud SQL rather than retrying. |
| Backfill lands duplicate rows in raw.orders because Datastream delivery is at-least-once. | medium | Check for duplicate primary keys in the backfilled range after catch-up and dedupe by key and _cdc_ts; do not truncate the table. |
| Re-running shipment_marts produces unexpected KPI swings in mart.delivery_kpis. | low | Hold publish_kpis and compare the recomputed output against the 04:15Z run before publishing. |

### How to validate it

| Check | Expected |
|---|---|
| datastream.googleapis.com/stream/freshness_seconds for orders-cdc | Falls from 5802 s back toward the ~30 s baseline and stays below the 1800 s threshold. |
| SELECT MAX(_cdc_ts), COUNT(*) FILTER (WHERE _cdc_ts >= TIMESTAMP '2026-12-15 05:10:00') FROM raw.orders | max _cdc_ts advances past 2026-12-15 05:09:02 and rows_after_0510 is greater than 0. |
| Datastream logs for orders-cdc | The 'RUNNING with errors; no events read from source in the last 15 min' entry stops recurring and stream state is RUNNING without errors. |
| shipment_marts re-run task states and mart freshness | All five tasks succeed and mart.fct_shipments and mart.delivery_kpis reflect the backfilled orders. |

### Rollback

Pause the orders-cdc stream again (state=PAUSED) and hold publish_kpis so no further stale or duplicated data is published, then escalate to the Datastream and Cloud SQL owners.

Roll back when: The resume fails again with a connection error, or the backfill produces duplicate keys or KPI swings that cannot be reconciled against the 04:15Z run.

### Alternatives not chosen

- Wait for the stream to auto-resume: It has been paused since 05:15Z and freshness is still climbing at 06:45Z; the log states manual resume is required.
- Rebuild raw.orders from scratch: Unnecessary and destructive; resuming from the recorded position backfills the gap without dropping data.
- Raise the freshness alert threshold: That hides the symptom; raw.orders would still receive no rows.

### Later

- Code change: Add an orders freshness gate to sql/dq_checks.sql (it currently checks only raw.scan_events freshness) so shipment_marts fails loudly instead of publishing stale marts.
- Configuration change: Add a pause/resume step around Cloud SQL maintenance windows to the CHG-5540 checklist and review the stream's reconnect policy so a >2 min restart does not leave orders-cdc paused.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 300

## Root cause
The planned Cloud SQL maintenance restart of orders-db at 05:04Z took the source database down briefly; Datastream's orders-cdc stream failed to reconnect (5 attempts refused with 'the database system is starting up') and paused its backfill, requiring a manual resume, so no CDC events have been read since 05:09:02Z. [E7] [E10] [E5]

**Trigger:** Planned Cloud SQL maintenance restart of cloudsql/orders-db (POSTGRES_15_8 -> POSTGRES_15_10, 95 s downtime) at 2026-12-15T05:04:00Z, ticket CHG-5540

**Failure observed directly:** [E5] [E5] [E18]

## Detection
The freshness breach is not a self-healing blip: the Datastream stream reports it is RUNNING with errors and that backfill is paused pending manual resume, freshness keeps rising linearly, and raw.orders has had zero new rows since 05:09:02Z. Someone must act (resume the stream) and data is currently stale downstream. [E5] [E4] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the stream is still paused awaiting manual resume, freshness is still climbing (5802 s at 06:45Z), and raw.orders has received no CDC rows since 05:09:02Z, so downstream marts are serving stale data. [E5] [E4] [E18]

## Impact
raw.orders is frozen at 6775 rows with max _cdc_ts 2026-12-15 05:09:02Z; shipment_marts runs at 05:15 and 06:15 succeeded but computed on stale input, so mart.fct_shipments and mart.delivery_kpis are stale and dq_checks pass without flagging freshness. If the stream is not resumed, staleness grows ~300 s per 5 min and all downstream reporting stays stale. [E18] [E15] [E4]

Affected components: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion (datastream/orders-cdc -> bq/raw.orders) is broken and has delivered nothing for over 1.5 hours, so tier-1 marts (mart.fct_shipments, mart.delivery_kpis) are stale while their DAG runs still report success; the stream requires manual resume, so the SLA is breached and will keep degrading until someone acts. No evidence of wrong data or external customer-facing errors yet, so SEV2 rather than SEV1. [E3] [E5] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | eta-api TLS certificate expiry notice (20 days to expiry, automatic renewal, P4) is a routine certificate lifecycle warning on a downstream Cloud Run service; it is not caused by the orders-db restart or the Datastream stall and has no causal link to the freshness breach. |

## Causal chain
1. Planned Cloud SQL maintenance restarts orders-db for a minor version upgrade (95 s downtime). (2026-12-15T05:04:00Z) [E7] [E10]
2. Datastream's orders-cdc stream loses its source connection; reconnects are refused while the database is starting up. (2026-12-15T05:09:02Z) [E5] [E18]
3. After 5 failed reconnect attempts the stream pauses backfill and requires manual resume, so it stays RUNNING with errors and reads no events. (2026-12-15T05:15:00Z) [E5] [E9]
4. raw.orders receives no new CDC rows, so freshness_seconds climbs past 1800 s and the alert fires; downstream marts run on stale input. (2026-12-15T05:46:00Z) [E1] [E4] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db (minor version upgrade, 95 s downtime). | E7 |
| 2026-12-15T05:09:02Z | Last CDC event lands in raw.orders; no rows after this point. | E18 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, backfill paused after 5 failed reconnects, manual resume required. | E5 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires on freshness_seconds > 1800 for 10 minutes. | E1 |
| 2026-12-15T06:45:00Z | Freshness reaches 5802.37 s and the stream is still paused; error repeats every 15 min. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream source connection; the stream paused backfill and requires manual resume, leaving raw.orders stale.. Maintenance restart at 05:04Z, last CDC row at 05:09:02Z, first stream error at 05:15Z citing 'the database system is starting up' and 'manual resume required', freshness climbing linearly since; runbook RB-103 documents this exact pattern. [E7] [E5] [E10]
- **REFUTED**: Source database orders-db is still unavailable/unhealthy, so the stream cannot read even if resumed.. The refusal text is the transient 'database system is starting up' message from the restart window, and the stream's own state is RUNNING with backfill paused pending manual resume rather than a persistent source outage; no status-page incident and no ongoing DB errors were found. [E5] [E8]
- **REFUTED**: False alarm: transient freshness blip that self-recovered with no lasting damage.. Freshness is still rising at the investigation clock (5802 s at 06:45Z), the stream explicitly requires manual resume, and raw.orders has zero rows after 05:10Z. [E4] [E5] [E18]
- **REFUTED**: Our own code/config/permission change (deploy, IAM, secret rotation) broke ingestion.. No ingestion deploy or IAM/secret change touches orders-db or Datastream; the only deploy is eta-api at 01:50Z and the only secret rotation is looker-db-password, neither on the CDC path. [E7] [E7]

## Confidence and gaps
Timing, error text, stream state, table contents and the runbook all agree: maintenance restart at 05:04Z, last CDC row 05:09:02Z, first error 05:15Z, backfill paused pending manual resume, freshness still climbing. Residual uncertainty is only whether the failure to auto-resume is Datastream's default behaviour or a reconnect-policy misconfiguration, which does not change the diagnosis or the required action.

Missing evidence:
- Cloud SQL orders-db metrics were not available (list_metrics returned no time series), so the exact DB recovery time and current health could not be measured directly.
- No Datastream stream-state or reconnect-policy configuration was retrievable to confirm whether auto-resume is expected to be disabled by design.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 300

Playbooks used: data_pipeline, infra_config_change, auth_permissions_connectivity, other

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
  > 2026-12-15T06:40:00Z 5502.37
  > 2026-12-15T05:50:00Z 2502.37
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > Connection to source refused: FATAL: the database system is starting up
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
  > Rotated secret looker-db-password
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping
- **E9** (search_logs {'component': 'datastream', 'start': '2026-12-15T04:30:00Z', 'end': '2026-12-15T05:40:00Z', 'order': 'oldest', 'limit': 15})
  > 2026-12-15T05:15:00Z ERROR   datastream/orders-cdc: Stream orders-cdc is RUNNING with errors
- **E10** (search_tickets {'query': 'datastream orders-cdc resume backfill maintenance', 'limit': 8})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E15** (list_pipeline_runs {'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > start=2026-12-15T06:15:10Z | end=2026-12-15T06:18:30Z | dag_id=shipment_marts | task_id=stg_scans
- **E18** (query_warehouse {'sql': "SELECT MAX(_cdc_ts) AS max_cdc_ts, MAX(created_ts) AS max_created, COUNT(*) AS n, COUNT(*) FILTER (WHERE _cdc_ts >= TIMESTAMP '2026-12-15 05:10:00') AS rows_after_0510 FROM raw.orders"})
  > 2026-12-15 05:09:02 | 2026-12-15 05:08:17 | 6775 | 0
  > rows_after_0510

## Usage
LLM calls: 12, input tokens: 138207, output tokens: 12733, tool calls: 24 (triage 8), wall time: 67.5s.
