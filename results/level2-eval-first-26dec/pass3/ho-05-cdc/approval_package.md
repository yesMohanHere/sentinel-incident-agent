# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream orders-cdc freshness exceeded 1800s (2202.4s at alert time) and kept rising to 5802s by 06:45Z; the stream reports no events read from source and raw.orders has had no new CDC rows since 05:09:02Z. |
| **Why** | The planned Cloud SQL maintenance restart of cloudsql/orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) probably took the source database offline long enough that Datastream orders-cdc's reconnect attempts were refused; after 5 failed attempts the stream paused backfill and now requires a manual resume, so no CDC events have been delivered since 05:09:02Z. The database's current state is inferred, not directly observed: no Cloud SQL logs or metrics exist in this environment. |
| **What to change** | Infrastructure change: Once cloudsql/orders-db is confirmed accepting connections, resume the paused backfill on datastream/orders-cdc from the Datastream console (per runbook RB-103). No repository file changes: the stream is not managed by this repo, and the hourly shipment_marts DAG rebuilds the marts from the backfilled raw.orders on its own. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Once cloudsql/orders-db is confirmed accepting connections, resume the paused backfill on datastream/orders-cdc from the Datastream console (per runbook RB-103). No repository file changes: the stream is not managed by this repo, and the hourly shipment_marts DAG rebuilds the marts from the backfilled raw.orders on its own. [E23] [E7] [E11]

Why this fixes it: The stream paused backfill after 5 failed reconnect attempts during the 05:04Z Cloud SQL maintenance restart and explicitly requires a manual resume; it will not recover on its own, so freshness keeps climbing and raw.orders stays stale. Resuming the existing stream restores CDC delivery from the source's replication position, which fills the gap in raw.orders; the marts are CREATE OR REPLACE over raw.orders within a 96-hour window, so the next hourly run picks the backfilled rows up without any code change.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The Datastream stream is not defined in the platform repository (repo_grep for datastream|orders-cdc|orders_cdc returns no matches), so there is no file to restore or edit; the fix is an operational resume of the paused stream.

Confirm first:

- [ ] Confirm cloudsql/orders-db is RUNNABLE and accepting connections (instance state, uptime starting around the 05:04Z maintenance restart, connection test); there are no Cloud SQL logs or metrics in this environment to confirm it remotely.
- [ ] Confirm the 'database system is starting up' message is not a current failure: if the database is still down, escalate to Cloud SQL / Google support instead of resuming.
- [ ] Confirm the stream is still in the paused-backfill state and has not been resumed by someone else since 2026-12-15T06:45:00Z.

### Steps for the engineer

1. Confirm cloudsql/orders-db is actually up and accepting connections: instance state RUNNABLE, uptime starting around the 05:04Z maintenance restart, and a successful connection test. There are no Cloud SQL logs or metrics in this environment, so this must be checked directly in the console.
2. If the database is still not accepting connections, stop here and escalate to Cloud SQL / Google support: the minor-version upgrade may not have completed, and a resume would fail again.
3. With the database confirmed up, resume the paused backfill on datastream/orders-cdc using the Resume control in the Datastream console, following runbook RB-103. This resumes the existing stream from its stored position; it does not delete, recreate or truncate the stream, and it can be paused again from the same console if it misbehaves.
4. Watch the stream for the next 15 minutes: freshness_seconds should start falling and the 'no events read from source' error should stop repeating.
5. Confirm raw.orders catches up: max(_cdc_ts) advances past 2026-12-15 05:09:02 and the backfill covers the whole gap (roughly 25-40 order changes at the recent 14-25 rows/hour rate).
6. No manual mart re-run is needed: let the next hourly shipment_marts run (at :15) rebuild fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis from the backfilled raw.orders; if the backfill is still running at that tick, the following run corrects it.

### Impact of the change

Resuming the stream restores CDC delivery into raw.orders, ending the gap that started at 2026-12-15 05:09:02Z; mart.fct_shipments and mart.delivery_kpis then include every order created or updated after that time on the next hourly run. Without acting, freshness keeps climbing past 5802s, the gap grows, and shipment/delivery reporting stays stale while all DQ checks still pass.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 'database system is starting up' message is cached from the last failed reconnect attempt and the database is actually healthy, so the resume succeeds but the diagnosis of the trigger is only inferred. | medium | Confirm the database is accepting connections before resuming; if the resume succeeds and freshness falls, the inference is confirmed. |
| The database is genuinely still down after the minor-version upgrade, so the resume fails again and the stream re-pauses. | medium | Check instance state and a connection test first; if the resume re-errors with a connection failure while the DB is confirmed up, stop and escalate to Cloud SQL support rather than retrying. |
| The Postgres restart invalidated the logical replication slot Datastream depends on, so the resume cannot read from the source position. | low | If the resume fails with a replication-slot error, escalate to a DBA / Google support; do not re-create the stream without guidance. |
| The next hourly shipment_marts run fires while the backfill is still in progress and builds fct_shipments from partial data. | low | The following hourly run rebuilds the table from the complete raw.orders; the marts stay at most one hour behind and self-heal. |

### How to validate it

| Check | Expected |
|---|---|
| datastream.googleapis.com/stream/freshness_seconds for datastream/orders-cdc | Falls below 1800s within ~15 minutes of the resume (was 5802.37 at 2026-12-15T06:45:00Z). |
| SELECT max(_cdc_ts) FROM raw.orders | Advances past 2026-12-15 05:09:02 and the backfill covers the whole gap. |
| datastream/orders-cdc logs | The 'no events read from source ... Backfill paused' error stops repeating after the resume. |
| Next hourly shipment_marts run: mart.fct_shipments updated_at and row count | updated_at is after backfill completion and rows include orders created after 2026-12-15 05:09:02. |

### Rollback

Pause the stream again from the Datastream console (the same control used to resume it); no data is deleted and raw.orders rows already delivered are kept, so the stream can be resumed again once the cause is understood.

Roll back when: The resume does not reduce freshness_seconds within ~15 minutes, or the stream re-errors with a connection failure while cloudsql/orders-db is confirmed accepting connections.

### Alternatives not chosen

- Wait for the stream to recover on its own: The stream explicitly reports backfill paused with manual resume required and has repeated the same error every 15 minutes for 90 minutes; it will not resume itself.
- Re-create the Datastream stream: Unnecessary and riskier: the existing stream holds the replication position, and re-creating it could lose or duplicate CDC events; a resume is the documented step in RB-103.
- Manually re-run the shipment_marts DAG now: Does not fix the cause: the marts would rebuild from the same stale raw.orders; the hourly run will pick up the backfill once the stream is resumed.

### Later

- Code change: Add a freshness/CDC-lag check on raw.orders to sql/dq_checks.sql so a stalled stream fails a data-quality check instead of only a monitoring alert; the gap was silent to DQ monitoring and the marts kept refreshing from other inputs.
- Configuration change: Add a post-maintenance step to Cloud SQL maintenance windows (CHG-5540 style): check Datastream stream state after the restart, since a paused backfill needs a manual resume and will not recover on its own.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

Figures not found in the evidence: recommendation.alternatives[0].why_not: 90

## Root cause
The planned Cloud SQL maintenance restart of cloudsql/orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) probably took the source database offline long enough that Datastream orders-cdc's reconnect attempts were refused; after 5 failed attempts the stream paused backfill and now requires a manual resume, so no CDC events have been delivered since 05:09:02Z. The database's current state is inferred, not directly observed: no Cloud SQL logs or metrics exist in this environment. [E7] [E23] [E11]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (CHG-5540, minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10)

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The abnormal condition has not ended on its own: the Datastream stream is paused and explicitly needs a manual resume, and tier-1 raw.orders has been stale for over an hour, so someone must act and data is still missing. [E23] [E4] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing (5802s at 06:45Z), the stream reports backfill paused with manual resume required, and raw.orders has received no CDC events since 05:09:02Z, so the gap is still open. [E4] [E23] [E12]

## Impact
raw.orders has received no CDC events since 05:09:02Z (approx. 1h40m gap at the investigation clock), so mart.fct_shipments and mart.delivery_kpis are missing every order created or updated after that time; the marts still refresh from other inputs (updated_at 06:23:59Z, freshness_minutes 21.01 at 06:45Z) and all DQ checks pass, so the gap is silent to data-quality monitoring. If the stream is not resumed the gap keeps growing and downstream shipment/delivery reporting stays stale. [E12] [E21] [E26]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion stream orders-cdc is broken and paused, leaving tier-1 raw.orders stale for over an hour and starving the tier-1 marts (fct_shipments, delivery_kpis) of all order changes since 05:09Z; SLA is breached and recovery requires manual intervention, though no customer-facing wrong data has been observed yet. [E3] [E23] [E12]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a P4 advisory unrelated to the Datastream/Cloud SQL path; the eta-api deploy at 01:50Z and its slow-read warning have no causal link to the CDC stall. |

## Causal chain
1. Planned Cloud SQL maintenance restarts cloudsql/orders-db at 05:04Z for a minor version upgrade (95s downtime). (2026-12-15T05:04:00Z) [E7] [E11]
2. Datastream orders-cdc loses its source connection; the last CDC event lands in raw.orders at 05:09:02Z. (2026-12-15T05:09:02Z) [E12] [E23]
3. After 5 failed reconnect attempts the stream pauses backfill and requires a manual resume; the error repeats every 15 minutes through 06:45Z. (2026-12-15T05:15:00Z) [E23] [E5]
4. Freshness grows past the 1800s threshold and the alert fires at 05:46Z; it keeps rising to 5802s by 06:45Z. (2026-12-15T05:46:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db for a minor version upgrade (95s downtime). | E7 |
| 2026-12-15T05:09:02Z | Last CDC event observed in raw.orders before the gap. | E12 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, backfill paused after 5 failed reconnects, manual resume required. | E23 |
| 2026-12-15T05:46:00Z | Freshness alert ALR-12150545-740 fires at 2202.4s. | E1 |
| 2026-12-15T06:45:00Z | Freshness still climbing (5802.37s) and the stream error is still repeating. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db at 05:04Z broke the Datastream source connection; after 5 failed reconnects backfill paused and requires manual resume, leaving raw.orders stale.. The only change near the onset is the 05:04Z maintenance restart; the stream errors begin right after it, cite the source connection, and the runbook confirms a resume may be needed after a DB restart. [E7] [E23] [E11]
- **REFUTED**: The Datastream stream machinery itself stalled independently of the source database.. The stream's own error message points at the source connection being refused, and the stall starts immediately after the 05:04Z DB restart rather than from an internal stream fault. [E23] [E7]
- **INCONCLUSIVE**: A GCP platform incident or a still-down source database is the cause.. No status-page incident overlaps the window and the change record reports 95s downtime, but there are no Cloud SQL logs or metrics in this environment to prove the DB is accepting connections again; the repeated 'starting up' text is probably the cached last-attempt message from the paused stream. [E8] [E14] [E7]
- **REFUTED**: False alarm: a transient freshness blip that self-recovered with no lasting damage.. Freshness is still rising at 06:45Z, raw.orders has no events since 05:09:02Z, and the stream explicitly requires a manual resume. [E4] [E23] [E12]

## Confidence and gaps
The trigger (05:04Z maintenance restart), the stream's source-connection error, the paused backfill and the raw.orders gap all line up, but the root fault is inferred from timing and the stream's error text: there are no Cloud SQL logs or metrics to show the database's state directly, and the repeated 'starting up' message may be cached from the last reconnect attempt.

Missing evidence:
- Cloud SQL logs or uptime/connection metrics for cloudsql/orders-db after 05:04Z to confirm the database is back up and accepting connections (no cloudsql time series or logs were available).
- A fresh Datastream reconnect/resume test or stream state detail showing whether the 'database system is starting up' message is current or cached from the last failed attempt.
- Confirmation of the exact number of order changes missed between 05:09:02Z and the resume, to size the backfill.

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E22, E23, E24, E25, E26.

Playbooks used: infra_config_change, data_pipeline, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2202.4
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > x7    datastream/orders-cdc ERROR: Stream orders-cdc is RUNNING with errors
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > details={"downtime_seconds": 95}
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E11** (search_tickets {'query': 'orders-db maintenance restart datastream backfill resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E12** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, count(*) AS n, max(_cdc_ts) AS last_cdc FROM raw.orders GROUP BY 1 ORDER BY 1 DESC LIMIT 14"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:09:02
- **E14** (list_metrics {'resource': 'cloudsql'})
  > Available time series (metric | resource):
- **E21** (query_warehouse {'sql': 'SELECT max(updated_at) AS last_updated, max(delivered_ts) AS last_delivered, count(*) AS rows_total FROM mart.fct_shipments'})
  > 2026-12-15 06:23:59 | 2026-12-15 06:12:34 | 3450
- **E23** (search_logs {'component': 'datastream/orders-cdc', 'start': '2026-12-15T04:50:00Z', 'order': 'oldest', 'limit': 30})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > no events read from source in the last 15 min: Connection to source refused
  > Connection to source refused: FATAL: the database system is starting up. Backfill paused after 5 failed reconnect attempts; manual resume required
  > Connection to source refused: FATAL: the database system is starting up
- **E26** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.fct_shipments', 'start': '2026-12-15T03:00:00Z'})
  > last=21.01 at 2026-12-15T06:45:00Z

## Usage
LLM calls: 18, input tokens: 260813, output tokens: 21002, tool calls: 31 (triage 8), wall time: 85.2s.
