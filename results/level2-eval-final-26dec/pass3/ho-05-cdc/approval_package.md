# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream orders-cdc stopped delivering changes from orders-db: freshness_seconds rose from a ~30s baseline to 2202s at alert time and 5802s at 06:45Z, with the stream reporting 'RUNNING with errors' and no events read from source. |
| **Why** | The planned Cloud SQL maintenance restart of orders-db (05:04Z, POSTGRES_15_8 -> 15_10) briefly refused Datastream's source connection; orders-cdc exhausted its 5 reconnect attempts and paused the backfill, requiring a manual resume, so no changes have been read since 05:09Z. |
| **What to change** | Infrastructure change: Resume the paused Datastream stream orders-cdc (manual resume required after the Cloud SQL maintenance restart), then re-run the shipment_marts DAG once so the marts pick up the changes missed since 05:09:02Z. **(PROPOSED, NOT APPLIED)** |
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

Resume the paused Datastream stream orders-cdc (manual resume required after the Cloud SQL maintenance restart), then re-run the shipment_marts DAG once so the marts pick up the changes missed since 05:09:02Z. [E5] [E7] [E10]

Why this fixes it: The stream is not broken by code or config: it paused its backfill after 5 failed reconnects while orders-db was restarting for the planned minor version upgrade, and it will not read from source again until an operator resumes it. Resuming restores the CDC feed from its stored position, which removes the root cause (no events read from source) rather than masking the symptom; the stale marts then catch up on the next run.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The fix is an operational resume of the paused Datastream stream; no repository file controls the stream's paused state, and the DAG/SQL already handle the catch-up correctly once raw.orders is current.

Confirm first:

- [ ] Confirm orders-db is healthy and accepting connections after the 05:04:00Z maintenance restart (Cloud SQL metrics/logs were not observable in this environment).
- [ ] Confirm no second maintenance window is pending for orders-db.

### Steps for the engineer

1. Confirm orders-db is accepting connections again (the maintenance window ended; the restart was at 05:04:00Z with 95s downtime) and that no further maintenance is scheduled for orders-db.
2. Resume the orders-cdc stream (Datastream console or gcloud datastream streams resume) and confirm it leaves the 'RUNNING with errors' state and starts reading events from source.
3. Verify catch-up: datastream freshness_seconds for orders-cdc should fall back toward the ~30s baseline, and raw.orders should show rows with _cdc_ts after 2026-12-15 05:09:02Z.
4. Once raw.orders is current, trigger one run of the shipment_marts DAG (stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis) so mart.fct_shipments and mart.delivery_kpis reflect the orders missed during the pause. Do not backfill multiple runs: agg_delivery_kpis stamps kpi_hour with CURRENT_TIMESTAMP(), so repeated runs would write several rows for the current hour and none for the missed hours.
5. Reconcile counts between orders-db and raw.orders for the window after 05:09:02Z, and check ops.dq_results for the next dq_checks run before calling it recovered.

### Impact of the change

Resuming restores CDC delivery into raw.orders and lets the hourly marts serve current data again; until then freshness keeps climbing (5802s at 06:45Z) and every order created after 05:09:02Z is missing from mart.fct_shipments and mart.delivery_kpis.

Components touched: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming while orders-db is still restarting or unhealthy causes the stream to fail reconnects again and re-pause. | low | Confirm the DB accepts connections and the maintenance window has closed before resuming. |
| Re-running shipment_marts more than once writes duplicate mart.delivery_kpis rows for the current hour (agg_delivery_kpis uses CURRENT_TIMESTAMP()). | medium | Trigger exactly one run after raw.orders is current; treat the missed hours as a gap and let the data owner decide whether to rebuild them. |
| The resume replays or skips changes if the stream's stored position was lost. | low | Reconcile row counts between orders-db and raw.orders for the window after 05:09:02Z before declaring recovery. |

### How to validate it

| Check | Expected |
|---|---|
| datastream freshness_seconds for orders-cdc after resume | falls from 5802s back toward the ~30s baseline within a few minutes |
| SELECT max(_cdc_ts) FROM raw.orders | advances past 2026-12-15 05:09:02Z and keeps advancing |
| Datastream stream state / logs for orders-cdc | no further 'RUNNING with errors' or 'Backfill paused' entries |
| ops.dq_results after the next shipment_marts run | row_count_fct and freshness checks PASS with current data |

### Rollback

Pause the orders-cdc stream again (Datastream pause) to stop delivery while investigating; no data is destroyed by the resume itself.

Roll back when: The stream re-enters 'RUNNING with errors' / paused state, or raw.orders shows duplicate or out-of-order changes after resume.

### Alternatives not chosen

- Wait for the stream to resume on its own: The log states manual resume is required after 5 failed reconnect attempts; it has been paused since 05:15Z and freshness is still climbing.
- Rebuild raw.orders from source: Unnecessary and destructive; the stream's stored position is intact and a resume replays the missed changes.
- Edit the DAG or SQL to work around the stale input: The marts are correct given their input; the fault is the paused stream, not the pipeline code.

### Later

- Code change: Add a freshness gate on raw.orders (or a check that the CDC stream is not paused) to dq_checks.sql so the marts fail loudly instead of serving stale data when the stream stalls.
- Configuration change: Raise the Datastream stream's reconnect attempts / retry window so a sub-2-minute Cloud SQL restart does not pause the backfill and require manual resume.
- Configuration change: Add a post-maintenance step to the Cloud SQL maintenance runbook (RB-103) to check and resume orders-cdc after any orders-db restart.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The planned Cloud SQL maintenance restart of orders-db (05:04Z, POSTGRES_15_8 -> 15_10) briefly refused Datastream's source connection; orders-cdc exhausted its 5 reconnect attempts and paused the backfill, requiring a manual resume, so no changes have been read since 05:09Z. [E7] [E10] [E10]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, ticket CHG-5540)

**Failure observed directly:** [E5] [E5]

## Detection
The abnormal condition is ongoing and requires an operator to resume the paused Datastream backfill; raw.orders and the tier-1 marts are stale with no catch-up. [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The stream is still paused with errors at 06:45Z, freshness is still climbing (5802s), and raw.orders has received no rows since 05:09:02Z, so the marts are serving stale data and no one has resumed the stream. [E4] [E5] [E14]

## Impact
raw.orders has received no rows since _cdc_ts 05:09:02Z (approx. 100 minutes stale at the investigation clock), and shipment_marts keeps succeeding on that stale input, so mart.fct_shipments and mart.delivery_kpis are served stale with no DQ failure to flag it. If the stream is not resumed, staleness grows without bound and any orders created after 05:09Z are missing from the marts. [E14] [E15] [E17]

Affected components: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion stream orders-cdc is broken and paused, so tier-1 raw.orders and the mart.fct_shipments / mart.delivery_kpis marts are stale for ~100 minutes and growing; the DAG still reports success, so the staleness is silent to consumers. No evidence of wrong values, but SLA is breached and an operator must resume the stream. [E3] [E4] [E5]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | ETA API TLS certificate expiry notice (20 days, auto-renewal) is a P4 notice on a downstream cloudrun service with no causal link to the CDC stream pause. |

## Causal chain
1. Google-scheduled maintenance restarts orders-db at 05:04Z for a minor version upgrade (expected downtime < 2 min). (2026-12-15T05:04:00Z) [E7] [E10]
2. Datastream orders-cdc's connection to the restarting source is refused ('FATAL: the database system is starting up'); the last change is read at 05:09:02Z. (2026-12-15T05:09:02Z) [E5] [E14]
3. After 5 failed reconnect attempts the stream pauses the backfill and requires a manual resume; it keeps logging the error every 15 minutes. (2026-12-15T05:15:00Z) [E5] [E12]
4. Freshness grows linearly from ~102s at 05:10Z to 5802s at 06:45Z, crossing the 1800s threshold and firing ALR-12150545-740 at 05:46Z. (2026-12-15T05:46:00Z) [E4] [E4] [E1]
5. Downstream shipment_marts keeps succeeding on the stale raw.orders, so mart.fct_shipments and mart.delivery_kpis are served stale without a DQ failure. (2026-12-15T06:15:00Z) [E15] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db for minor version upgrade (downtime 95s). | E7 |
| 2026-12-15T05:09:02Z | Last change delivered into raw.orders (_cdc_ts). | E14 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, backfill paused, manual resume required. | E12 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires on freshness > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:45:00Z | Freshness reaches 5802.37s; stream error still repeating. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream CDC connection; the stream exhausted reconnect attempts, paused the backfill and needs a manual resume, leaving raw.orders and the marts stale.. Maintenance restart at 05:04Z, source-refused error from 05:15Z, last raw.orders row at 05:09:02Z, freshness climbing linearly to 5802s, and the runbook explicitly says the stream may need resume after a DB restart. [E7] [E5] [E10]
- **INCONCLUSIVE**: Cloud SQL orders-db is still down or degraded after maintenance, so the source itself is unavailable.. No Cloud SQL metrics or logs are exposed in this environment, so post-restart DB health could not be directly verified; however the maintenance ticket expected <2 min downtime, no provider status incident exists, and the stream is paused with no new reconnect attempts, so the repeated 'starting up' text is the cached last-attempt error. [E8] [E10] [E9]
- **REFUTED**: A credential, permission or connectivity change broke Datastream's access to the source.. The only credential/IAM changes were an unrelated looker-db-password rotation and a dataViewer grant on mart; the error is a connection refusal during DB startup, not an auth or permission refusal. [E7] [E7] [E5]
- **REFUTED**: False alarm: a freshness blip that recovered on its own with no data loss.. Freshness is still climbing at 06:45Z, raw.orders has no rows after 05:09:02Z, and the stream explicitly requires a manual resume. [E4] [E14] [E5]

## Confidence and gaps
The mechanism is directly observed: maintenance restart at 05:04Z, source-refused error from 05:15Z, last raw.orders row at 05:09:02Z, freshness climbing linearly, and the runbook documents this exact failure mode. The only gap is that Cloud SQL health after the restart could not be measured directly.

Missing evidence:
- Cloud SQL orders-db metrics/logs after 05:05Z are not exposed in this environment, so post-restart DB health is inferred from the maintenance ticket and absence of a status incident rather than measured.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 100; severity_rationale: 100

Playbooks used: data_pipeline, gcp_service, auth_permissions_connectivity, other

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
  > in window: min=30.00 max=5802.37 mean=757.46 last=5802.37 at 2026-12-15T06:45:00Z
  > 2026-12-15T05:40:00Z 1902.37
  > 2026-12-15T06:45:00Z 5802.37
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > Connection to source refused: FATAL: the database system is starting up
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Rotated secret looker-db-password
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E9** (search_logs {'component': 'cloudsql/orders-db', 'start': '2026-12-15T04:50:00Z', 'limit': 20, 'order': 'oldest'})
  > 0 log entries in [2026-12-15T04:50:00Z, 2026-12-15T06:50:00Z] matching filters.
- **E10** (search_tickets {'query': 'datastream orders-cdc resume maintenance', 'limit': 8})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
  > Expected downtime \< 2 min.
- **E12** (search_logs {'start': '2026-12-15T04:55:00Z', 'end': '2026-12-15T05:25:00Z', 'order': 'oldest', 'limit': 20})
  > 2026-12-15T05:15:00Z ERROR   datastream/orders-cdc: Stream orders-cdc is RUNNING with errors
- **E14** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '15 minutes', _cdc_ts) AS bucket, count(*) AS rows, max(_cdc_ts) AS max_cdc_ts FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:09:02
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 7
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 5'})
  > 2026-12-15 06:27:42 | freshness_scans | raw.scan_events | PASS | 8.4 | 30.0
  > 2026-12-15 06:27:42 | row_count_fct | mart.fct_shipments | PASS | 3450.0 | 3410.0

## Usage
LLM calls: 10, input tokens: 120825, output tokens: 10712, tool calls: 23 (triage 8), wall time: 46.1s.
