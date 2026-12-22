# Incident diagnosis: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Datastream stream orders-cdc stopped delivering changes from cloudsql/orders-db: freshness_seconds rose from a ~30s baseline to 5802s by 06:45Z, the stream logs 'RUNNING with errors; no events read from source in the last 15 min' with 'Connection to source refused: FATAL: the database system is starting up', and the newest _cdc_ts in raw.orders is 05:09:02Z (only 2 rows in the 05:00 hour). |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The Google-scheduled Cloud SQL maintenance restart of cloudsql/orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, ~95s downtime) probably dropped the Datastream source connection; orders-cdc exhausted its 5 reconnect attempts while the database was starting up, paused backfill and now requires a manual resume, so CDC delivery stopped. This mechanism is inferred from the maintenance record, the stream's own error text and the runbook; the database's current state could not be measured because no Cloud SQL metrics or logs exist in this environment. [E7] [E16] [E10]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db (CHG-5540) at 2026-12-15T05:04:00Z, minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
Not a transient blip: freshness is still climbing linearly at the investigation clock (5802s at 06:45Z), raw.orders holds no _cdc_ts later than 05:09:02Z, and the stream itself reports that backfill is paused and a manual resume is required, so it will not recover on its own. [E4] [E16] [E21]

## Impact
Orders changes after 05:09:02Z are not in raw.orders (2 rows in the 05:00 hour vs ~14/hour earlier), so mart.fct_shipments and mart.delivery_kpis are stale for all orders after that point while the DAG keeps succeeding on stale input (no failed task instances, all shipment_marts tasks succeeded). If unaddressed, staleness grows without bound until the stream is resumed and the gap backfilled. [E21] [E14] [E26]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion (orders-cdc -> raw.orders) is broken and will not self-heal: backfill is paused pending manual resume, so the tier-1 marts fct_shipments and delivery_kpis keep being recomputed (all shipment_marts tasks succeeded at 06:15Z) from data whose newest _cdc_ts is 05:09:02Z, breaching freshness SLA with ongoing impact. No evidence of wrong values reaching external customers beyond staleness, so SEV2 rather than SEV1. [E3] [E16] [E26]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | P4 notice that the eta-api managed certificate expires in 20 days with automatic renewal; a routine expiry warning on an unrelated component, not explained by the orders-db restart or the CDC pause. |

## Causal chain
1. Google-scheduled maintenance restarts cloudsql/orders-db for a minor version upgrade (POSTGRES_15_8 -> POSTGRES_15_10), with ~95s downtime. (2026-12-15T05:04:00Z) [E7] [E10]
2. Datastream orders-cdc loses its source connection and its reconnect attempts are refused while the database is starting up. (2026-12-15T0515:00Z) [E16]
3. After 5 failed reconnect attempts the stream pauses backfill and requires a manual resume, so it does not recover by itself. (2026-12-15T05:15:00Z) [E16] [E10]
4. raw.orders receives no further changes (newest _cdc_ts 05:09:02Z; only 2 rows in the 05:00 hour) and freshness_seconds grows monotonically to 5802s. (2026-12-15T06:45:00Z) [E21] [E14] [E4]
5. The freshness policy fires: value > 1800s for 10 minutes (observed 2202.4s). (2026-12-15T05:46:00Z) [E1] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Cloud SQL maintenance restarts orders-db for minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10 (~95s downtime). | E7 |
| 2026-12-15T05:09:02Z | Newest _cdc_ts present in raw.orders; no later change timestamp is in the table. | E21 |
| 2026-12-15T05:15:00Z | orders-cdc first logs 'RUNNING with errors ... Connection to source refused: FATAL: the database system is starting up. Backfill paused after 5 failed reconnect attempts; manual resume required'. | E16 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires: freshness 2202.4s > 1800s for 10 minutes. | E1 |
| 2026-12-15T06:18:45Z | shipment_marts run scheduled__2026-12-15T06:15:00Z executes fct_shipments successfully on the stale raw.orders input. | E26 |
| 2026-12-15T06:45:00Z | Freshness still rising (5802.37s) and the stream still reports the paused backfill; no self-recovery. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream connection; the stream exhausted reconnect attempts, paused backfill and needs a manual resume, leaving raw.orders stale.. The maintenance event at 05:04Z is recorded, the stream's own error text names the restarting database and the paused backfill, raw.orders has no _cdc_ts after 05:09:02Z, freshness rises monotonically, and the runbook for this stream says it may need resume after a DB restart. [E7] [E16] [E10]
- **INCONCLUSIVE**: The source database is still unhealthy/restarting, so the CDC failure is a symptom of an ongoing Cloud SQL problem rather than a paused stream.. No Cloud SQL metrics or logs exist in this environment (empty metric list, zero cloudsql log entries) and orders-db has only one dependent, orders-cdc, so there is no independent probe of DB health; the repeated 'database system is starting up' text is the stream's last cached reconnect error from a paused stream, not proof of a 100-minute outage. [E23] [E24] [E22]
- **REFUTED**: A change of ours (eta-api deploy, mart IAM grant, looker secret rotation) or a credential/permission problem caused the ingestion stop.. No 401/403/permission errors appear; the only refusal is a connection refused because the database is starting up, which coincides with the 05:04Z restart. The eta-api deploy (01:50Z), mart IAM change and looker secret rotation are unrelated to ingestion. [E16] [E7]
- **REFUTED**: False alarm / expected behaviour that will self-heal without action.. Freshness is still rising at 06:45Z, raw.orders has no _cdc_ts after 05:09:02Z, and the stream explicitly requires a manual resume, so there is no self-recovery. [E4] [E16]

## Confidence and gaps
The trigger (scheduled maintenance restart), the stream's paused-backfill state and the resulting staleness are directly evidenced and mutually consistent, and the runbook confirms the expected failure mode. Confidence stays at medium because the root fault itself is inferred: no Cloud SQL metrics or logs exist in this environment to confirm the database's state after 05:04Z, and the stream's repeated error text is a cached message from a paused stream.

Missing evidence:
- Cloud SQL orders-db metrics (connections, CPU, uptime) and database logs after 05:04Z to confirm the restart completed and the DB is accepting connections now — not available: list_metrics returns no orders-db series and search_logs returns 0 cloudsql entries.
- Datastream stream state/API detail (backfill pause reason, last successful read position) to confirm the stream is paused rather than still retrying — no such tool/telemetry is exposed here.
- Whether the 05:09:02Z newest _cdc_ts reflects the true stop of source activity or just the last row delivered before the pause — raw.orders has no ingestion timestamp column (only _cdc_ts), so delivery time cannot be separated from change time.

Returned to investigation:
- Loop 1: confidence is only medium (0.72). Diagnosis revised with the new evidence. New evidence: E22, E23, E24, E25, E26.

Playbooks used: data_pipeline, gcp_service, auth_permissions_connectivity, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "observed_value": 2202.4
  > "condition": "value \> 1800 seconds for 10 minutes"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E10** (search_tickets {'query': 'orders-db maintenance datastream resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E14** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, COUNT(*) AS rows FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2
- **E16** (search_logs {'contains': 'database system|orders-db|reconnect|resume', 'start': '2026-12-15T04:55:00Z', 'order': 'oldest', 'limit': 30})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Connection to source refused: FATAL: the database system is starting up
  > manual resume required
- **E21** (query_warehouse {'sql': "SELECT 'mart.fct_shipments' AS tbl, MAX(updated_at) AS max_ts, COUNT(*) AS rows FROM mart.fct_shipments UNION ALL SELECT 'mart.delivery_kpis', MAX(computed_at), COUNT(*) FROM mart.delivery_kpis UNION ALL SELECT 'raw.orders', MAX(_cdc_ts), COUNT(*) FROM raw.orders"})
  > raw.orders | 2026-12-15 05:09:02 | 6775
- **E22** (get_topology {'component': 'cloudsql/orders-db', 'depth': 2})
  > - datastream/orders-cdc (tier 1, datastream)
- **E23** (list_metrics {})
  > Available time series (metric | resource):
- **E24** (search_logs {'component': 'cloudsql', 'start': 'now-24h', 'limit': 20, 'order': 'oldest'})
  > 0 log entries in [2026-12-14T06:50:00Z, 2026-12-15T06:50:00Z] matching filters.
- **E26** (list_pipeline_runs {'dag_id': 'shipment_marts', 'state': 'success', 'start': '2026-12-15T04:00:00Z', 'limit': 10})
  > start=2026-12-15T06:18:45Z | end=2026-12-15T06:23:59Z | dag_id=shipment_marts | task_id=fct_shipments
  > shipment_marts.fct_shipments success: 3

## Usage
LLM calls: 13, input tokens: 193275, output tokens: 12889, tool calls: 26 (triage 8), wall time: 54.1s.
