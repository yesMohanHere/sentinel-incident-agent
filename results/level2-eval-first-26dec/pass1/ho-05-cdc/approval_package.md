# Approval package: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Datastream stream orders-cdc stopped delivering changes from orders-db: freshness_seconds rose from a 30s baseline to 5802s by 06:45Z, the stream logs 'Connection to source refused: FATAL: the database system is starting up' and 'Backfill paused ... manual resume required', and raw.orders has no rows newer than 05:09:02Z (only 2 rows in the 05:00 hour vs 14-17 in prior hours). |
| **Why** | The planned Cloud SQL maintenance restart of orders-db at 05:04Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) is inferred to have broken the Datastream source connection; after 5 failed reconnect attempts the stream paused backfill and now requires a manual resume, so CDC ingestion has been stalled since 05:09Z. |
| **What to change** | Infrastructure change: Resume the paused Datastream stream orders-cdc (manual resume required after the 05:04Z Cloud SQL maintenance restart of orders-db), then confirm the backfill replays the gap from 05:09:02Z and re-run the shipment_marts DAG so the marts are rebuilt from complete input. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `datastream/orders-cdc` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Resume the paused Datastream stream orders-cdc (manual resume required after the 05:04Z Cloud SQL maintenance restart of orders-db), then confirm the backfill replays the gap from 05:09:02Z and re-run the shipment_marts DAG so the marts are rebuilt from complete input. [E23] [E23] [E7]

Why this fixes it: The stream itself is the stalled machinery: it is RUNNING with errors, has read no events since the source refused connections during the planned restart, and after 5 failed reconnect attempts it paused backfill and will not read again until an operator resumes it. Nothing in the repository controls this stream (no datastream/orders-cdc references in the repo), so the fix is an operational resume of the stream, not a file edit. Resuming from the stream's stored position is what closes the gap without skipping or duplicating rows; the marts then need a rebuild because they were refreshed hourly from frozen raw.orders.

Component: `datastream/orders-cdc` (owner: ingestion). Urgency: now.

No file to edit: The stalled component is a managed Datastream stream; the repository contains no Datastream resource, config or Terraform for orders-cdc (repo_grep for 'datastream|orders-cdc|resume' returned no matches), so the resume is an operational action in the Datastream console/API, not a file edit.

Confirm first:

- [ ] Confirm the Cloud SQL orders-db instance is running and accepting connections after the 05:04Z maintenance restart (no Cloud SQL logs or metrics were available in telemetry).
- [ ] Confirm the stream's last processed position so the resume neither skips nor repeats data.
- [ ] Confirm whether events in the 05:04-05:15Z window were lost and will be replayed by the backfill.

### Steps for the engineer

1. Confirm orders-db is up and accepting connections after the 05:04Z maintenance restart (Cloud SQL instance state and a read-only connection test); do not resume while the source still refuses connections.
2. Record the current high-water mark in raw.orders (MAX(_cdc_ts) = 2026-12-15 05:09:02) and the stream's last processed position, so the resume can be checked for neither gaps nor duplicates.
3. Resume the orders-cdc stream (Datastream console/API 'resume' on the paused backfill) per runbook RB-103, and watch the stream logs for the 'Connection to source refused' error to stop.
4. Wait for backfill to catch up, then reconcile: raw.orders should receive rows with _cdc_ts after 2026-12-15 05:09:02 and the hourly row counts should return to the 14-17/hour pattern; compare a source-side count of orders changed since 05:09:02 against the rows landed in raw.orders.
5. Once raw.orders is complete, re-run the shipment_marts DAG for the affected hours so mart.fct_shipments and mart.delivery_kpis are rebuilt from the full input rather than the frozen snapshot.
6. Confirm datastream freshness_seconds returns to the ~30s baseline and the alert ALR-12150545-740 clears.

### Impact of the change

Resuming restores CDC ingestion into raw.orders and ends the growing staleness of tier-1 orders data; the mart rebuild corrects mart.fct_shipments and mart.delivery_kpis that were silently refreshed from frozen input. Without action the gap grows indefinitely and must be replayed later, with consumers seeing stale shipment data and passing dq checks.

Components touched: `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Resuming while orders-db is still starting or refusing connections burns the reconnect attempts again and re-pauses the stream. | medium | Verify the instance accepts connections and the 'database system is starting up' error has stopped before resuming. |
| The backfill replays rows already in raw.orders, creating duplicates. | medium | Record MAX(_cdc_ts) before resume and reconcile counts/keys for the 05:09:02 onward window after catch-up; dedupe by primary key if the stream re-emits. |
| The marts stay stale because shipment_marts is not re-run after the gap is filled. | high | Re-run shipment_marts for the affected hours after raw.orders reconciliation passes, then check mart.fct_shipments freshness. |

### How to validate it

| Check | Expected |
|---|---|
| Datastream orders-cdc logs after resume | No further 'Connection to source refused' / 'Backfill paused' entries; stream reports events read from source. |
| SELECT COUNT(*), MAX(_cdc_ts) FROM raw.orders | MAX(_cdc_ts) advances past 2026-12-15 05:09:02 and hourly counts return to the 14-17 rows/hour pattern. |
| datastream.googleapis.com/stream/freshness_seconds for orders-cdc | Returns to the ~30s baseline and alert ALR-12150545-740 clears. |
| mart.fct_shipments / mart.delivery_kpis after re-running shipment_marts | Freshness and max timestamps advance to the current hour and reflect the replayed orders. |

### Rollback

If the resume causes duplicate rows or repeated reconnect failures, pause the stream again and reconcile raw.orders for the affected window before retrying.

Roll back when: The stream re-pauses with the same connection error, or reconciliation shows duplicated or missing rows in raw.orders for the 05:09:02 onward window.

### Alternatives not chosen

- Wait for the stream to recover on its own: The stream explicitly requires manual resume after 5 failed reconnect attempts; it will not read events without operator action.
- Edit repository code/config to fix the stream: No Datastream resource or config for orders-cdc exists in the repository, so there is nothing to edit.

### Later

- Code change: Add a freshness/row-count check on raw.orders (or a dq check that fails when MAX(_cdc_ts) is older than N minutes) so shipment_marts does not silently succeed on frozen input.
- Configuration change: Add a post-maintenance step to the Cloud SQL maintenance procedure (CHG-5540 class) that checks and resumes any paused Datastream streams after the instance restarts, as RB-103 describes.
- Escalate: Ask the Cloud SQL/Datastream owners to confirm whether any CDC events in the 05:04-05:15Z window were lost and whether the paused backfill will replay them on resume.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

## Root cause
The planned Cloud SQL maintenance restart of orders-db at 05:04Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, 95s downtime) is inferred to have broken the Datastream source connection; after 5 failed reconnect attempts the stream paused backfill and now requires a manual resume, so CDC ingestion has been stalled since 05:09Z. [E7] [E23] [E25]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (CHG-5540, POSTGRES_15_8 -> POSTGRES_15_10)

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness breach is not a blip: the Datastream stream paused backfill and requires manual resume, ingestion has been stalled since 05:09Z and the freshness metric is still rising at the investigation clock, leaving tier-1 raw.orders and the marts built from it stale. [E23] [E4] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The stream is still paused with 'manual resume required' and logs the same error through 06:45Z, freshness is still climbing (5802s at 06:45Z) and raw.orders has received no rows since 05:09:02Z, so tier-1 data remains stale and no one has acted. [E23] [E4] [E13]

## Impact
raw.orders has received no CDC rows since 05:09:02Z (approx. 100 minutes at the investigation clock) and the stream will not resume without manual action. The hourly shipment_marts DAG still succeeds, so mart.fct_shipments and mart.delivery_kpis are silently refreshed from frozen input and dq_checks pass, meaning consumers and reports see stale shipment data with no error. If unaddressed the staleness grows indefinitely and the backfill gap must be replayed. [E13] [E18] [E4]

Affected components: `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

Severity rationale: Tier-1 ingestion (datastream/orders-cdc -> bq/raw.orders) is broken and has been stalled for approx. 100 minutes, so tier-1 marts fct_shipments and delivery_kpis are being rebuilt from frozen input and are stale beyond their normal cadence; the stream requires manual resume, so the SLA breach will persist until someone acts. No evidence of wrong or duplicated data, and no customer-facing outage observed. [E3] [E23] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | eta-api TLS certificate expiry notice (20 days out, automatic renewal) on a downstream Cloud Run service; unrelated to the CDC stream stall and not explained by the Cloud SQL maintenance. |

## Causal chain
1. Cloud SQL orders-db is restarted for planned minor-version maintenance at 05:04Z (expected downtime < 2 min). (2026-12-15T05:04:00Z) [E7] [E25]
2. Datastream orders-cdc loses its source connection and logs 'Connection to source refused: FATAL: the database system is starting up'; the last CDC row lands in raw.orders at 05:09:02Z. (2026-12-15T05:09:02Z) [E23] [E13]
3. After 5 failed reconnect attempts the stream pauses backfill and requires manual resume, so no events are read from the source. (2026-12-15T05:15:00Z) [E23]
4. Stream freshness_seconds climbs monotonically from 102s at 05:10Z to 5802s at 06:45Z, crossing the 1800s threshold and firing ALR-12150545-740 at 05:46Z. (2026-12-15T05:46:00Z) [E4] [E4] [E1]
5. Downstream shipment_marts keeps succeeding hourly on frozen raw.orders, so mart.fct_shipments and mart.delivery_kpis are silently stale while dq_checks pass. (2026-12-15T06:23:59Z) [E18] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db for minor version upgrade (95s downtime). | E7 |
| 2026-12-15T05:09:02Z | Last CDC row arrives in raw.orders (max _cdc_ts). | E13 |
| 2026-12-15T05:10:00Z | Stream freshness begins climbing (102.37s). | E4 |
| 2026-12-15T05:15:00Z | First stream error: source connection refused, backfill paused after 5 failed reconnects, manual resume required. | E23 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires on freshness > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:45:00Z | Freshness still rising at 5802.37s and the stream is still logging the paused-backfill error. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream source connection; the stream paused backfill and requires manual resume, so CDC ingestion is stalled.. Maintenance at 05:04Z is the only change at onset, the stream's first error is a refused connection to the source database, backfill is paused pending manual resume, and raw.orders stops at 05:09:02Z while freshness climbs monotonically. [E7] [E23] [E13]
- **INCONCLUSIVE**: The source database is still down/restarting, so the source is genuinely unavailable rather than the stream being stuck in a paused state.. No Cloud SQL logs or metrics exist in this telemetry window (0 entries for cloudsql/orders-db and cloudsql), and the 'database system is starting up' text is emitted by the already-paused stream, so it may be stale; the instance's current health could not be verified. [E22] [E23]
- **REFUTED**: A GCP/vendor outage or one of our other changes (eta-api deploy, mart IAM grant, looker secret rotation) caused the ingestion stall.. Status pages show no incidents in the window, and the only change at the onset is the Cloud SQL maintenance; the other changes are hours earlier and unrelated to the CDC path. [E8] [E7]
- **REFUTED**: False alarm: transient freshness blips that self-recovered with no lasting impact.. Freshness is still rising at 06:45Z, the stream remains paused pending manual resume, and raw.orders has had no new rows since 05:09:02Z. [E4] [E23]

## Confidence and gaps
The mechanism is well supported: the maintenance restart is the only change at onset, the stream's own error is a refused connection to the source database, backfill is paused pending manual resume, and raw.orders stops at 05:09:02Z with freshness climbing monotonically. Confidence stays at medium because no Cloud SQL logs or metrics exist in this telemetry to confirm the instance's state after the restart, so the root fault is inferred from timing and the stream's error text.

Missing evidence:
- Cloud SQL orders-db instance status/logs after 05:04Z (search_logs for cloudsql/orders-db and cloudsql returned 0 entries) to confirm the restart completed and the instance is accepting connections.
- Datastream stream state/API detail showing the paused backfill and whether a resume has been attempted.
- Confirmation of whether any CDC events were lost during the approx. 5-minute window between the restart and the pause, and whether the backfill gap will be replayed on resume.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 100; severity_rationale: 100

Returned to investigation:
- Loop 1: confidence is only medium (0.72). Diagnosis revised with the new evidence. New evidence: E21, E22, E23, E24, E25.

Playbooks used: data_pipeline, infra_config_change, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2202.4
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > anomalous points (robust z\>5): 35; first at 2026-12-14T23:55:00Z value=163.27
  > last=5802.37 at 2026-12-15T06:45:00Z
  > baseline (24h before window start): median=30.00 MAD=1.50 n=288
  > 2026-12-15T05:10:00Z 102.37
  > 2026-12-15T06:45:00Z 5802.37
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E13** (query_warehouse {'sql': 'SELECT COUNT(*) AS n, MAX(_cdc_ts) AS max_cdc_ts, MAX(created_ts) AS max_created_ts FROM raw.orders'})
  > 6775 | 2026-12-15 05:09:02 | 2026-12-15 05:08:17
- **E17** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS src, COUNT(*) AS n, MAX(updated_at) AS max_updated, MAX(last_scan_ts) AS max_scan FROM mart.fct_shipments\nUNION ALL\nSELECT 'raw.orders', COUNT(*), MAX(_cdc_ts), MAX(created_ts) FROM raw.orders"})
  > mart.fct_shipments | 3450 | 2026-12-15 06:23:59 | 2026-12-15 06:14:49
- **E18** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.dq_checks success: 4
- **E22** (search_logs {'component': 'cloudsql', 'severity_min': 'INFO', 'start': '2026-12-15T04:00:00Z', 'limit': 20, 'order': 'oldest'})
  > 0 log entries in [2026-12-15T04:00:00Z, 2026-12-15T06:50:00Z] matching filters.
- **E23** (search_logs {'component': 'datastream/orders-cdc', 'severity_min': 'INFO', 'start': '2026-12-15T04:30:00Z', 'limit': 20, 'order': 'oldest'})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Connection to source refused: FATAL: the database system is starting up
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
- **E24** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, COUNT(*) AS rows, MIN(_cdc_ts) AS min_ts, MAX(_cdc_ts) AS max_ts FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:05:40 | 2026-12-15 05:09:02
- **E25** (search_tickets {'query': 'orders-db', 'limit': 10})
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.

## Usage
LLM calls: 15, input tokens: 229951, output tokens: 17984, tool calls: 31 (triage 8), wall time: 75.5s.
