# Incident diagnosis: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-767 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `bq-reservation/prod-batch` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident declared 07:51Z, ongoing). Every BigQuery job submitted by the shipment_marts DAG intermittently fails with 503/500 before doing any work (total_slot_ms=0), which exhausted dq_checks retries and blocked publish_kpis. [E18] [E7] [E7]

**Trigger:** Google Cloud BigQuery us-central1 incident: elevated error rates for BigQuery jobs, declared 2026-12-15T07:51:00Z

## Detection
The alert is a genuine task failure: dq_checks exhausted all three retries and failed at 09:38Z with a BigQuery 503, and the downstream publish_kpis task went upstream_failed, so the 09:15Z cycle never published. The underlying Google Cloud BigQuery us-central1 incident is still marked ONGOING at investigation time, so the system will not recover on its own without a re-run. [E4] [E6]

## Impact
The 09:15Z shipment_marts run did not complete: agg_delivery_kpis needed three attempts, dq_checks failed all three, and publish_kpis was skipped (upstream_failed). ops.dq_results last written 08:32Z and mart.delivery_kpis last written 09:31Z (from the 08:15 cycle), so the On-Time Delivery dashboard and eta-api are serving roughly one-hour-stale KPIs. mart.fct_shipments did land at 09:23Z. If unaddressed, staleness grows by one cycle per hour until the BigQuery incident clears and the run is re-triggered.

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 shipment_marts DAG is broken for the 09:15Z cycle: dq_checks failed after all retries and publish_kpis was skipped, leaving ops.dq_results and mart.delivery_kpis stale since the 08:15 cycle. Downstream tier-1 consumers (looker/ontime-dashboard, cloudrun/eta-api) serve ~1h-stale KPIs, so SLA is at risk/breached with limited external impact; no data corruption and recovery is a re-run once the provider incident clears.

## Causal chain
1. Google Cloud BigQuery us-central1 begins returning elevated backendError/internalError for query jobs (incident declared 07:51Z, ongoing). (2026-12-15T07:51:00Z) [E6] [E18]
2. shipment_marts BigQuery jobs start failing at submission with 503/500 (total_slot_ms=0): stg_scans try 1 at 08:17Z, then agg_delivery_kpis and dq_checks in the 09:15Z run. (2026-12-15T08:17:02Z) [E10] [E7]
3. dq_checks fails all three attempts (500, 500, 503) and reaches state failed after retries are exhausted. (2026-12-15T09:38:18Z) [E4] [E10]
4. publish_kpis is skipped as upstream_failed, so the 09:15Z cycle never writes ops.dq_results or refreshes mart.delivery_kpis, and the on_failure_callback fires the alert. (2026-12-15T09:39:18Z) [E15] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud declares elevated backendError/internalError rates for BigQuery query jobs in us-central1 (still ongoing at 09:45Z). | E6 |
| 2026-12-15T08:17:02Z | shipment_marts.stg_scans try 1 fails with BigQuery 503 backendError; succeeds on try 2 at 08:22Z. | E15 |
| 2026-12-15T08:32:38Z | Last successful write to ops.dq_results (08:15Z cycle completes, publish_kpis succeeds). | E14 |
| 2026-12-15T09:24:25Z | 09:15Z run: agg_delivery_kpis try 1 fails with 503 backendError. | E10 |
| 2026-12-15T09:27:23Z | agg_delivery_kpis try 2 fails with 500 internalError; succeeds on try 3. | E10 |
| 2026-12-15T09:32:27Z | dq_checks try 1 fails with 500 internalError. | E10 |
| 2026-12-15T09:38:18Z | dq_checks try 3 fails with 503 backendError; task reaches state failed after all retries. | E4 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback fires alert ALR-12150939-767; publish_kpis is upstream_failed. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 elevated backendError/internalError (provider incident from 07:51Z) caused the shipment_marts task failures and the dq_checks alert.. Provider status page shows an ongoing BigQuery us-central1 incident for exactly these error codes; all six failing warehouse jobs are 503/500 with total_slot_ms=0, and the first failure (08:17Z) postdates the 07:51Z declaration. [E18] [E7] [E15]
- **REFUTED**: The 07:10Z Composer DAG sync (build 4480) introduced a SQL/DAG defect that broke dq_checks.. The only commit in the window is a comment-only whitespace edit to sql/agg_delivery_kpis.sql, and the failures are provider 500/503 API errors rather than SQL or assertion errors. [E9] [E8]
- **REFUTED**: Upstream source data quality caused the dq_checks assertions to fail.. dq_checks never evaluated assertions: all three attempts died at the BigQuery API with 500/503 and total_slot_ms=0, and the 08:15Z dq_checks run passed. [E7] [E15]
- **REFUTED**: False alarm or transient self-recovered blip with no lasting impact.. The provider incident is still ongoing, dq_checks exhausted all retries and failed, publish_kpis was skipped, and ops.dq_results has not been written since 08:32Z. [E6] [E14]

## Confidence and gaps
Provider status page names the exact service, region and error codes; every failing job shows those codes with zero slot usage; timing (first failure 08:17Z after 07:51Z declaration) and the absence of any relevant code/config change corroborate. Residual uncertainty is only about how long the provider incident lasts and the exact SLA breach duration.

Missing evidence:
- Google's ETA for resolution of the BigQuery us-central1 incident, needed to predict how many more hourly cycles will be missed.
- Confirmation of whether other DAGs/principals in us-central1 are also failing (only shipment_marts jobs were inspected), which would size the blast radius beyond this DAG.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
- **E4** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > try_number=3 | state=failed | duration_s=67 | bq_job_id=bqjob_202612150937_00367
- **E6** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -> ongoing
- **E7** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 25})
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > label=agg_delivery_kpis | destination=mart.delivery_kpis | reservation=prod-batch | total_slot_ms=0
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > label=dq_checks | destination=ops.dq_results | reservation=prod-batch | total_slot_ms=0
- **E8** (repo_log {'since': '2026-12-14T00:00:00Z', 'limit': 15})
  > style(sql): format agg_delivery_kpis
- **E9** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > --  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E10** (search_logs {'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E14** (query_warehouse {'sql': "SELECT 'dq_results' AS t, CAST(MAX(run_ts) AS VARCHAR) AS latest FROM ops.dq_results UNION ALL SELECT 'fct_shipments', CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments UNION ALL SELECT 'delivery_kpis', CAST(MAX(computed_at) AS VARCHAR) FROM mart.delivery_kpis"})
  > dq_results | 2026-12-15 08:32:38
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T08:00:00Z', 'limit': 20})
  > shipment_marts.publish_kpis upstream_failed: 1
  > start=2026-12-15T08:15:33Z | end=2026-12-15T08:17:02Z | dag_id=shipment_marts | task_id=stg_scans
  > task_id=dq_checks | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=success
- **E18** (get_service_health {'service': 'BigQuery', 'start': '2026-12-15T06:00:00Z', 'end': '2026-12-15T09:45:00Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.

## Usage
LLM calls: 9, input tokens: 117321, output tokens: 9371, tool calls: 18 (triage 6), wall time: 40.2s.
