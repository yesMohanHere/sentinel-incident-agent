# Incident diagnosis: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Datastream stream orders-cdc stopped delivering changes from Cloud SQL orders-db into BigQuery raw.orders; freshness_seconds rose from a 30s baseline to 5802s and the stream reports 'RUNNING with errors' with no events read from source. |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `cloudsql/orders-db` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The scheduled Cloud SQL minor-version maintenance restart of orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, recorded downtime 95s) took the source database down long enough that Datastream's orders-cdc stream exhausted its reconnect attempts ('Connection to source refused: FATAL: the database system is starting up') and paused backfill, requiring a manual resume. The stream therefore never re-established CDC and freshness grows linearly. [E23] [E11] [E11]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db at 2026-12-15T05:04:00Z (minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10, CHG-5540)

**Failure observed directly:** [E22] [E22] [E23]

## Detection
Not a transient blip: freshness has climbed monotonically since ~05:10Z to 5802s at 06:45Z, and Datastream logs repeat every 15 minutes that the stream is RUNNING with errors and that backfill is paused with manual resume required. The stream will not recover on its own, so impact is ongoing. [E4] [E22] [E1]

## Impact
No order changes have been replicated into raw.orders since the 05:00Z bucket (last rows at 05:00-05:15Z), so raw.orders and the downstream tier-1 marts fct_shipments and delivery_kpis are stale by roughly 1.5 hours and falling further behind. The shipment_marts DAG still runs successfully every hour, so it is publishing stale data rather than failing. Because the stream is paused pending manual resume, the gap will keep growing until someone resumes it; changes made in orders-db during the outage will need backfill. [E16] [E26] [E22]

Affected components: `cloudsql/orders-db`, `datastream/orders-cdc`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion path is broken: orders-cdc (tier 1) feeds raw.orders (tier 1) and the tier-1 marts fct_shipments/delivery_kpis. Freshness is ~97 minutes and growing, the stream requires manual resume, and no rows have landed in raw.orders since the 05:00Z bucket, so the SLA is breached with ongoing impact; no evidence yet of wrong customer-facing values. [E3] [E4] [E22]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | ETA API TLS certificate expiry notice (20 days remaining, automatic renewal) is a P4 advisory on cloudrun/eta-api, unrelated to the CDC stream stall; the only eta-api log is a slow BigQuery read at 03:41Z, before the maintenance. |

## Causal chain
1. Google-scheduled Cloud SQL maintenance restarts orders-db for a minor version upgrade (POSTGRES_15_8 -> POSTGRES_15_10) at 05:04Z with 95s of recorded downtime. (2026-12-15T05:04:00Z) [E23] [E23]
2. During the restart the source refuses connections ('the database system is starting up'), so the CDC stream reads no events; freshness begins climbing from its 30s baseline. (2026-12-15T05:10:00Z) [E4] [E22]
3. After 5 failed reconnect attempts Datastream pauses backfill and requires a manual resume, so the stream stays in 'RUNNING with errors' and never catches up. (2026-12-15T05:15:00Z) [E22] [E22]
4. No rows reach raw.orders after the 05:00Z bucket and freshness rises linearly to 5802s, breaching the >1800s-for-10-min policy and firing the alert. (2026-12-15T05:46:00Z) [E16] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Cloud SQL maintenance restarts orders-db for minor version upgrade POSTGRES_15_8 -> POSTGRES_15_10 (recorded downtime 95s). | E23 |
| 2026-12-15T05:10:00Z | orders-cdc freshness leaves baseline (102.37s) and starts climbing. | E4 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, backfill paused after 5 failed reconnects, manual resume required. | E22 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires on orders CDC freshness (observed 2202.4s). | E1 |
| 2026-12-15T06:45:00Z | Freshness reaches 5802.37s and the stream still reports RUNNING with errors; no recovery. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream CDC connection; the stream paused backfill after 5 failed reconnects and requires manual resume, so freshness grows linearly and never recovers.. Maintenance restart at 05:04Z with 95s downtime, first stream error at 05:15Z citing 'the database system is starting up', backfill paused with manual resume required, freshness rising linearly with no rows in raw.orders after the 05:00Z bucket, and the runbook for this stream explicitly says it may need resume after a DB restart. [E23] [E22] [E11]
- **INCONCLUSIVE**: orders-db itself is still down or degraded after the upgrade, so the source is genuinely unavailable rather than the stream being stuck.. The 'database system is starting up' message repeats through 06:45Z, but it is emitted by Datastream's reconnect attempts and there are no Cloud SQL logs or metrics for orders-db (no time series, 0 log entries), so DB health after the recorded 95s restart cannot be confirmed; the announced downtime (<2 min) and the recorded 95s argue against a prolonged DB outage, but do not prove it. [E22] [E9] [E10]
- **REFUTED**: A Google Cloud Datastream platform incident or Datastream-side defect caused the stall.. No status-page incidents overlap the window, and the error text points at the source database refusing connections rather than at Datastream internals; the onset coincides exactly with our scheduled maintenance. [E8] [E22]
- **REFUTED**: False alarm / transient freshness blip that self-recovers, like the smaller spikes earlier in the night.. Earlier spikes returned to 30s within one sample, whereas since 05:10Z freshness rises monotonically to 5802s and the stream logs a persistent paused-backfill error every 15 minutes through 06:45Z. [E4] [E4] [E22]

## Confidence and gaps
The trigger (scheduled maintenance restart at 05:04Z, 95s downtime), the mechanism (source connection refused, backfill paused after 5 failed reconnects, manual resume required) and the ongoing impact (no rows after the 05:00Z bucket, freshness 5802s, marts still succeeding on stale data) are all directly evidenced. Confidence stays at medium because no Cloud SQL telemetry exists for orders-db to confirm the instance is healthy now and that only the paused stream needs resuming, and because the 'starting up' message persisting to 06:45Z leaves open whether the DB restart was slower than announced.

Missing evidence:
- Cloud SQL orders-db metrics (availability, connections, CPU) and instance logs after 05:04Z: list_metrics returned no time series for cloudsql/orders-db and search_logs returned 0 entries, so DB health post-restart is unverified.
- Cloud SQL operations log for CHG-5540 confirming the maintenance completed successfully and the instance is accepting connections now.
- Datastream stream state detail (paused vs. failed) and the exact resume procedure; the runbook RB-103 should be consulted by the on-call engineer, and repo_grep found no resume automation in our repos.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 97

Returned to investigation:
- Loop 1: confidence is only medium (0.72). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: data_pipeline, infra_config_change, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "observed_value": 2202.4
  > "fired_at": "2026-12-15T05:46:00Z"
  > "condition": "value \> 1800 seconds for 10 minutes"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
  > baseline (24h before window start): median=30.00 MAD=1.50 n=288
  > 2026-12-15T05:10:00Z 102.37
  > 2026-12-15T05:30:00Z 1302.37
  > 2026-12-15T06:45:00Z 5802.37
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E9** (list_metrics {'resource': 'cloudsql/orders-db'})
  > Available time series (metric | resource):
- **E10** (search_logs {'component': 'cloudsql/orders-db', 'start': '2026-12-15T04:30:00Z', 'limit': 25, 'order': 'oldest'})
  > 0 log entries in [2026-12-15T04:30:00Z, 2026-12-15T06:50:00Z] matching filters.
- **E11** (search_tickets {'query': 'orders-cdc datastream resume maintenance', 'limit': 10})
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
  > Stream may need resume after DB restart.
- **E16** (query_warehouse {'sql': "SELECT time_bucket(INTERVAL '15 minutes', _cdc_ts) AS bucket, COUNT(*) AS rows FROM raw.orders WHERE _cdc_ts >= TIMESTAMP '2026-12-15 03:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2
- **E22** (search_logs {'component': 'datastream/orders-cdc', 'start': '2026-12-15T04:50:00Z', 'limit': 25, 'order': 'oldest'})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > 2026-12-15T05:15:00Z ERROR   datastream/orders-cdc
  > Connection to source refused: FATAL: the database system is starting up
- **E23** (list_changes {'component': 'cloudsql/orders-db', 'start': '2026-12-15T03:00:00Z'})
  > details={"downtime_seconds": 95}
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
- **E26** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 4

## Usage
LLM calls: 10, input tokens: 161468, output tokens: 11610, tool calls: 27 (triage 8), wall time: 49.1s.
