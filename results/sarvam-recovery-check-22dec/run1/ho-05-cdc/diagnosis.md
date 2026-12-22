# Incident diagnosis: orders CDC freshness

*Alert ALR-12150545-740 fired 2026-12-15T05:46:00Z; investigated at 2026-12-15T06:50:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Datastream orders-cdc stopped delivering changes from orders-db: freshness_seconds ramped from 30s to 5802s by 06:45Z, crossing the 1800s threshold and firing ALR-12150545-740 at 05:46Z; the stream logs 'Connection to source refused: FATAL: the database system is starting up' and reports backfill paused pending manual resume. |
| **First affected component** | `cloudsql/orders-db` |
| **Alerts in this incident** | 1 |
| **Failure domain** | data_pipeline |
| **Root-cause component** | `datastream/orders-cdc` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The planned Cloud SQL maintenance restart of orders-db at 05:04Z left the Datastream orders-cdc stream unable to reconnect; after 5 failed reconnect attempts the stream paused backfill and requires a manual resume, so no events have been delivered since 05:09Z. The restart itself was expected, but the streaming machinery did not recover on its own. [E7] [E9] [E10]

**Trigger:** Planned Cloud SQL maintenance restart of orders-db (POSTGRES_15_8 -> POSTGRES_15_10) at 2026-12-15T05:04:00Z, ticket CHG-5540

**Failure observed directly:** [E10] [E12]

## Detection
The abnormal condition is not over: the CDC stream requires a manual resume, no events have been delivered since 05:09Z, and downstream tier-1 marts were recomputed at 06:23-06:25Z from stale raw.orders, so consumers are served stale KPIs. [E10] [E20] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The stream is still paused and logging the same reconnect failure at 06:45Z, freshness is still climbing (5802s), and raw.orders has received no events since 05:09Z while the hourly marts keep republishing stale KPIs. [E10] [E4] [E12]

## Impact
No order/shipment change events have reached raw.orders since 05:09:02Z (2 rows in the 05:00 hour vs ~14/hour normally), so approx. 1h40m of CDC data is missing at the investigation clock. The hourly shipment_marts DAG still succeeds and republished mart.fct_shipments and mart.delivery_kpis at 06:23-06:25Z from stale raw.orders, so consumers see fresh-looking but stale KPIs. If unaddressed the gap grows and the marts keep publishing stale figures. [E12] [E14] [E20]

Affected components: `datastream/orders-cdc`, `cloudsql/orders-db`, `bq/raw.orders`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 CDC ingestion into raw.orders is broken and requires manual intervention, breaching the freshness SLA (5802s vs 1800s threshold); tier-1 marts fct_shipments and delivery_kpis keep succeeding on stale input, so downstream KPIs are silently stale. No evidence of external customer-facing outage yet, so SEV2 rather than SEV1. [E3] [E4] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150511-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice with no causal link to the CDC stream stall. |

## Causal chain
1. Google-scheduled maintenance restarts cloudsql/orders-db at 05:04Z (POSTGRES_15_8 -> POSTGRES_15_10, ~95s downtime), pre-announced in CHG-5540. (2026-12-15T05:04:00Z) [E7] [E9]
2. Datastream orders-cdc loses its source connection; the last CDC event lands in raw.orders at 05:09:02Z. (2026-12-15T05:09:02Z) [E12]
3. Reconnect attempts fail with 'Connection to source refused: FATAL: the database system is starting up'; after 5 failures the stream pauses backfill and requires manual resume. (2026-12-15T05:15:00Z) [E10]
4. Freshness_seconds ramps linearly past the 1800s threshold and ALR-12150545-740 fires at 05:46Z. (2026-12-15T05:46:00Z) [E1] [E4]
5. Hourly shipment_marts runs keep succeeding and republish mart.fct_shipments / mart.delivery_kpis from stale raw.orders, so downstream KPIs are stale without any failed task. (2026-12-15T06:23:59Z) [E14] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T05:04:00Z | Planned Cloud SQL maintenance restarts orders-db (POSTGRES_15_8 -> POSTGRES_15_10, ~95s downtime). | E7 |
| 2026-12-15T05:09:02Z | Last CDC event ingested into raw.orders; only 2 rows in the 05:00 hour vs ~14/hour normally. | E12 |
| 2026-12-15T05:15:00Z | First Datastream error: source connection refused, backfill paused after 5 failed reconnect attempts, manual resume required. | E10 |
| 2026-12-15T05:46:00Z | Alert ALR-12150545-740 fires on freshness_seconds > 1800 for 10 minutes. | E1 |
| 2026-12-15T06:23:59Z | shipment_marts run succeeds and recomputes mart.fct_shipments from stale raw.orders. | E20 |
| 2026-12-15T06:45:00Z | Stream still logging the same reconnect failure; freshness at 5802.37s. | E4 |

## Hypotheses considered
- **SUPPORTED**: Planned Cloud SQL maintenance restart of orders-db broke the Datastream CDC connection; the stream paused backfill after 5 failed reconnects and requires manual resume, leaving raw.orders stale.. Maintenance at 05:04Z, last CDC event at 05:09:02Z, first stream error at 05:15Z citing the database starting up and manual resume, freshness ramping to 5802s, and runbook RB-103 explicitly says the stream may need resume after a DB restart. [E7] [E10] [E9]
- **REFUTED**: A Google Cloud platform outage or degradation on Cloud SQL or Datastream caused the connection refusal.. No status-page incidents overlap the window, and the only platform event is the pre-announced planned maintenance on orders-db; the error is a source-refused reconnect after that restart, not a provider 5xx. [E8] [E9]
- **REFUTED**: The eta-api deploy at 01:50Z or the mart IAM change caused the freshness alert.. Both changes are unrelated to ingestion: eta-api is downstream of orders-cdc and its only warning is a single slow BigQuery read, and the IAM grant is on dataset mart; the stream failure starts after the 05:04Z DB restart. [E7] [E5]
- **REFUTED**: False alarm: transient freshness blip that self-recovered.. Freshness is still climbing at 06:45Z (5802s), the stream still logs the reconnect failure at 06:45Z, and raw.orders has no events after 05:09:02Z. [E4] [E10]

## Confidence and gaps
Timing, error text, metric ramp, warehouse gap and runbook all align on the maintenance restart leaving the stream paused pending manual resume. Residual uncertainty is only about the current state of orders-db itself, which has no logs or metrics available.

Missing evidence:
- Cloud SQL instance status/logs for orders-db after 05:04Z (component returned 0 log entries and no metrics), so we cannot confirm the DB is fully up and accepting connections now.
- Exact count of missed CDC events/rows in raw.orders since 05:09:02Z, which would require a source-side count or post-resume backfill comparison.

Playbooks used: data_pipeline, gcp_service, application_code_defect, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 2202.4
  > Datastream orders-cdc has not delivered changes for over 30 minutes.
  > "fired_at": "2026-12-15T05:46:00Z"
- **E3** (get_topology {'component': 'datastream/orders-cdc', 'depth': 3})
  > - bq/raw.orders (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'datastream.googleapis.com/stream/freshness_seconds', 'resource': 'datastream/orders-cdc', 'start': '2026-12-14T23:46:00Z'})
  > last=5802.37 at 2026-12-15T06:45:00Z
  > anomalous points (robust z\>5): 35; first at 2026-12-14T23:55:00Z value=163.27
  > 2026-12-15T05:40:00Z 1902.37
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T01:46:00Z', 'limit': 25})
  > Slow BigQuery read for /v1/eta (1420ms); serving cached result
- **E7** (list_changes {'start': '2026-12-13T17:46:00Z'})
  > Planned maintenance: orders-db restarted for minor version upgrade (POSTGRES_15_8 -\> POSTGRES_15_10)
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E8** (get_service_health {'start': '2026-12-14T05:46:00Z'})
  > No status-page incidents overlapping [2026-12-14T05:46:00Z, 2026-12-15T06:50:00Z]
- **E9** (search_tickets {'query': 'orders-db maintenance datastream resume', 'limit': 10})
  > Stream may need resume after DB restart.
  > Google-scheduled maintenance at 2026-12-15T05:04:00Z. Expected downtime \< 2 min.
- **E10** (search_logs {'component': 'datastream', 'order': 'oldest', 'start': '2026-12-15T04:30:00Z', 'limit': 15})
  > Backfill paused after 5 failed reconnect attempts; manual resume required
  > Stream orders-cdc is RUNNING with errors; no events read from source in the last 15 min
  > Connection to source refused: FATAL: the database system is starting up. Backfill paused after 5 failed reconnect attempts; manual resume required
  > first 2026-12-15T05:15:00Z, last 2026-12-15T06:45:00Z
- **E12** (query_warehouse {'sql': "SELECT date_trunc('hour', _cdc_ts) AS hr, COUNT(*) AS n, MAX(_cdc_ts) AS max_cdc FROM raw.orders WHERE _cdc_ts >= '2026-12-15T00:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 05:00:00 | 2 | 2026-12-15 05:09:02
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T03:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 4
- **E20** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, MAX(updated_at) AS max_ts, COUNT(*) AS n FROM mart.fct_shipments UNION ALL SELECT 'delivery_kpis', MAX(computed_at), COUNT(*) FROM mart.delivery_kpis"})
  > fct_shipments | 2026-12-15 06:23:59 | 3450
  > delivery_kpis | 2026-12-15 06:25:51 | 109

## Usage
LLM calls: 10, input tokens: 134800, output tokens: 7147, tool calls: 20 (triage 8), wall time: 27.2s.
