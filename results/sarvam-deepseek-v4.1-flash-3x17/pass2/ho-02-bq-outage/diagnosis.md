# Incident diagnosis: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | The hourly tier-1 DAG shipment_marts (run scheduled__2026-12-15T09:15:00Z) failed: agg_delivery_kpis and dq_checks hit BigQuery 503 backendError / 500 internalError on every retry, dq_checks failed after try 3/3, and publish_kpis ended upstream_failed, so the 09:15 hour's KPIs were not published. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `bq/raw.scan_events` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident ongoing since 07:51Z). Every shipment_marts task that issues a BigQuery query failed with 503/500 from the service, exhausting retries and failing dq_checks. [E7] [E8] [E11]

**Trigger:** Google Cloud BigQuery us-central1 incident: elevated error rates for BigQuery jobs, opened 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E8] [E8]

## Detection
The alert is a genuine task failure: dq_checks in shipment_marts exhausted all 3 retries and failed at 09:38:18Z with a BigQuery 503 backendError, and the provider's BigQuery us-central1 degradation is still marked ONGOING at investigation time, so the system will not recover on its own. [E5] [E7]

## Impact
The 09:15Z hourly run of shipment_marts did not publish KPIs: mart.delivery_kpis' latest kpi_hour is 09:00:00 and ops.dq_results' latest run_ts is 08:32:38, so the On-Time Delivery dashboard and eta-api are serving data one hour stale. The 08:15 run recovered only after retries. If the BigQuery us-central1 degradation continues, subsequent hourly runs will keep failing and staleness will grow. [E21] [E21] [E10]

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: shipment_marts is a tier-1 DAG feeding tier-1 mart tables and the On-Time Delivery dashboard; the 09:15 run failed and the 08:15 run only completed via retries, so the hourly SLA is breached/at risk for the current hour. Impact is limited to one hour of KPI publication with no evidence of wrong data or external customer-facing outage, hence SEV2 rather than SEV1. [E3] [E5]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice with no causal link to BigQuery 503/500 job errors. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z and still ongoing. (2026-12-15T07:51:00Z) [E7]
2. shipment_marts BigQuery query jobs start failing with 503 backendError / 500 internalError (stg_scans at 08:17Z, then agg_delivery_kpis and dq_checks in the 09:15 run). (2026-12-15T08:17:02Z) [E11] [E8]
3. In the 09:15 run, agg_delivery_kpis fails on tries 1 and 2 and dq_checks fails on all three tries, so publish_kpis is marked upstream_failed and the hour's KPIs are not published. (2026-12-15T09:38:18Z) [E11] [E10]
4. The Airflow on_failure_callback fires the Composer task-failure alert for shipment_marts.dq_checks. (2026-12-15T09:39:18Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud opens a BigQuery us-central1 incident for elevated backendError/internalError rates on query jobs. | E7 |
| 2026-12-15T08:17:02Z | First observed pipeline failure: stg_scans try 1 fails with BigQuery 503 backendError in us-central1. | E11 |
| 2026-12-15T08:32:38Z | Last successful dq_checks write to ops.dq_results (08:15 run completed after retries). | E21 |
| 2026-12-15T09:24:25Z | 09:15 run: agg_delivery_kpis try 1 fails with 503 backendError. | E11 |
| 2026-12-15T09:27:23Z | agg_delivery_kpis try 2 fails with 500 internalError. | E11 |
| 2026-12-15T09:38:18Z | dq_checks try 3/3 fails with 503 backendError; task reaches failed state. | E11 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback alert ALR-12150939-821 fires for shipment_marts.dq_checks. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 degradation (elevated backendError/internalError) caused the shipment_marts task failures.. Provider incident opened 07:51Z and still ongoing; all six failing BigQuery jobs in the window carry 503 backendError / 500 internalError with location us-central1, and the same errors appear in Composer task logs across stg_scans, agg_delivery_kpis and dq_checks. [E7] [E8] [E11]
- **REFUTED**: The 07:10Z composer_dags_sync (dags/ + sql/ build 4480) introduced a code/SQL defect that makes dq_checks fail.. The only repo change since 2026-12-14 is a one-character comment whitespace edit in sql/agg_delivery_kpis.sql, which cannot cause failures; the observed errors are provider 503/500 responses, not logic or parse errors, and the 08:15 run succeeded after retries. [E18] [E5]
- **REFUTED**: Upstream source data (scan_events/orders/customs_manifest) is bad and makes dq_checks fail on data quality.. dq_checks never evaluated data: its BigQuery jobs failed at the service level with 503/500 and total_slot_ms=0, and the same provider errors hit stg_scans and agg_delivery_kpis, so no data-quality verdict was produced. [E8] [E11]
- **REFUTED**: The 2026-12-14T22:45Z IAM change on bq/mart (dataViewer for finance-analytics) broke pipeline access.. The change only added a read role for a finance group, and the failures are 503/500 provider errors rather than 403/permission denied; the pipeline's own jobs succeeded earlier in the same window. [E6] [E8]

## Confidence and gaps
Provider status page names the exact service, region and error types, the incident window (07:51Z onward) brackets the first pipeline failure (08:17Z), and every failing BigQuery job and Composer task log shows the matching 503 backendError / 500 internalError. Competing causes (our code change, IAM change, source data) are refuted by the diff, the error types and the zero-slot failed jobs.

Missing evidence:
- No direct measurement of other unrelated BigQuery workloads in us-central1 beyond our own jobs, so the 'multiple workloads affected' check rests on the provider notice rather than our telemetry.
- The provider incident has no published end time, so recovery and catch-up of the missed 09:15 hour cannot yet be confirmed.

Playbooks used: gcp_service, application_code_defect, data_quality_source, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > shipment_marts.dq_checks failed: 1
- **E6** (list_changes {'start': '2026-12-13T21:39:18Z'})
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
- **E8** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 25})
  > 6 BigQuery jobs in [2026-12-15T06:00:00Z, 2026-12-15T09:45:00Z]
  > created=2026-12-15T09:23:51Z | job_id=bqjob_202612150923_00362
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > label=dq_checks | destination=ops.dq_results | reservation=prod-batch | total_slot_ms=0 | error_result=Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E10** (list_pipeline_runs {'start': '2026-12-15T08:00:00Z', 'limit': 30})
  > shipment_marts.publish_kpis upstream_failed: 1
- **E11** (search_logs {'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E18** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E21** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, CAST(MAX(kpi_hour) AS VARCHAR) AS max_ts, COUNT(*) AS n FROM mart.delivery_kpis UNION ALL SELECT 'dq_results', CAST(MAX(run_ts) AS VARCHAR), COUNT(*) FROM ops.dq_results"})
  > delivery_kpis | 2026-12-15 09:00:00 | 109
  > dq_results | 2026-12-15 08:32:38 | 355

## Usage
LLM calls: 8, input tokens: 118555, output tokens: 6132, tool calls: 21 (triage 7), wall time: 28.5s.
