# Incident diagnosis: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | The hourly tier-1 shipment_marts DAG failed: BigQuery query jobs for stg_scans, agg_delivery_kpis and dq_checks returned 503 backendError / 500 internalError in us-central1, exhausting retries; dq_checks failed on try 3/3 and publish_kpis was skipped as upstream_failed, so the 09:15Z run did not publish KPIs. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `bq/raw.scan_events` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident ongoing since 07:51Z). Our shipment_marts query jobs hit these 503/500 errors, exhausted retries and failed the DAG; our code, SQL and configuration were unchanged. [E7] [E9] [E20]

**Trigger:** Google Cloud BigQuery us-central1 elevated error rates incident starting 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E9] [E9]

## Detection
The alert is a genuine task failure after all retries, and the underlying cause is an ongoing Google Cloud BigQuery degradation in us-central1 that is still active at investigation time; the 09:15Z run of the tier-1 shipment_marts DAG failed and its downstream publish_kpis task was skipped as upstream_failed, so the system has not recovered on its own. [E1] [E7] [E21]

## Impact
The 09:15Z hourly run of shipment_marts did not complete: mart.delivery_kpis and ops.dq_results were not updated for that hour and publish_kpis was skipped, so the On-Time Delivery dashboard and eta-api serve data one hour stale. If the BigQuery us-central1 degradation continues, subsequent hourly runs will fail the same way and staleness will grow; no incorrect values have been observed (all completed dq_checks runs passed). [E21] [E16] [E3]

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 shipment_marts DAG is broken for the 09:15Z run: mart.delivery_kpis was not refreshed and publish_kpis was skipped, putting the tier-1 On-Time Delivery dashboard and eta-api on stale data; the provider event is ongoing so the next hourly run is also at risk. No evidence of wrong data, only staleness, so SEV2 rather than SEV1. [E3] [E21] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice unrelated to BigQuery backend errors. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z. (2026-12-15T07:51:00Z) [E7]
2. The 08:15Z shipment_marts run's stg_scans query job fails with 503 backendError; the retry succeeds and the run completes. (2026-12-15T08:15:33Z) [E13] [E14]
3. In the 09:15Z run, agg_delivery_kpis fails with 503 then 500 on retries and dq_checks fails with 500, 500 and finally 503 on try 3/3. (2026-12-15T09:23:51Z) [E14] [E14]
4. dq_checks reaches state failed after all retries, firing the Composer on_failure_callback alert, and publish_kpis is skipped as upstream_failed. (2026-12-15T09:39:18Z) [E1] [E21]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud status page reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 (ongoing). | E7 |
| 2026-12-15T08:15:33Z | stg_scans query job for the 08:15Z run fails with 503 backendError; retry succeeds and the run completes. | E13 |
| 2026-12-15T09:23:51Z | agg_delivery_kpis query job for the 09:15Z run fails with 503 backendError. | E9 |
| 2026-12-15T09:38:18Z | dq_checks try 3/3 fails with 503 backendError; task reaches failed state. | E14 |
| 2026-12-15T09:38:36Z | publish_kpis is skipped as upstream_failed for the 09:15Z run. | E21 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback alert ALR-12150939-821 fires for shipment_marts.dq_checks. | E1 |

## Hypotheses considered
- **SUPPORTED**: BigQuery us-central1 provider degradation (elevated backendError/internalError) caused the shipment_marts task failures.. Provider status page reports an ongoing BigQuery us-central1 incident starting 07:51Z; all six failed query jobs carry 503 backendError / 500 internalError with location us-central1, and the same DAG ran cleanly at 06:15Z and 07:15Z before the event. [E7] [E9] [E10]
- **REFUTED**: The 07:10Z Composer DAG/SQL sync (build 4480) or the 07:05Z SQL commit introduced a code defect causing the failures.. The only SQL commit in the window is a comment-whitespace change to agg_delivery_kpis.sql, dags/shipment_marts.py has no commits, and the 07:15Z run after the sync completed successfully; failures are provider 5xx, not query/parse errors. [E20] [E11] [E10]
- **REFUTED**: Upstream source data quality problem (late/missing/duplicate scan_events or orders) made dq_checks fail.. dq_checks failed with BigQuery 500/503 backendError before producing results, not with a data-quality assertion; all completed dq_checks runs in ops.dq_results passed with zero non-pass checks. [E14] [E16]
- **REFUTED**: Reservation capacity/quota contention on bq-reservation/prod-batch caused the job failures.. Failed jobs show total_slot_ms=0 (never started executing) and errors are provider backendError/internalError, not quotaExceeded; successful jobs in the same reservation ran with normal durations before and during the window. [E9] [E13]

## Confidence and gaps
Provider status page names the exact service, region and error types; all failed jobs carry matching 503/500 us-central1 errors; our changes in the window are a comment-only SQL edit and a DAG sync after which a run succeeded; alternative causes (data quality, quota, code) are contradicted by evidence.

Missing evidence:
- No direct measurement of how long the provider event will last or whether the 10:15Z run will succeed; would need the status page to close and the next run's job history.

Playbooks used: gcp_service, application_code_defect, data_quality_source, infra_config_change

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > - bq/mart.delivery_kpis (tier 1, bigquery_table)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > Mitigation in progress; customers may retry failed jobs.
- **E9** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 25})
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T09:23:51Z | job_id=bqjob_202612150923_00362 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis
  > reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable.
- **E10** (list_warehouse_jobs {'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > created=2026-12-15T07:29:06Z | job_id=bqjob_202612150729_00353 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=publish_kpis
  > created=2026-12-15T07:27:31Z | job_id=bqjob_202612150727_00352 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=dq_checks
- **E11** (repo_log {'path': 'dags/shipment_marts.py', 'since': '2026-12-10T00:00:00Z'})
  > (no commits match)
- **E13** (list_warehouse_jobs {'start': '2026-12-15T08:00:00Z', 'limit': 20})
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans
  > created=2026-12-15T09:15:27Z | job_id=bqjob_202612150915_00360 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | duration_s=191
- **E14** (search_logs {'contains': 'backendError|internalError|unavailable', 'start': '2026-12-15T06:00:00Z', 'limit': 20})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable.
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable.
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable.
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed.
- **E16** (query_warehouse {'sql': "SELECT dag_run_id, COUNT(*) AS checks, MIN(run_ts) AS first_ts, MAX(run_ts) AS last_ts, SUM(CASE WHEN status <> 'PASS' THEN 1 ELSE 0 END) AS non_pass FROM ops.dq_results GROUP BY dag_run_id ORDER BY last_ts DESC LIMIT 8"})
  > scheduled__2026-12-15T08:15:00Z | 5 | 2026-12-15 08:32:38 | 2026-12-15 08:32:38 | 0
- **E20** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > style(sql): format agg_delivery_kpis
  > --- Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E21** (list_pipeline_runs {'state': 'upstream_failed', 'start': '2026-12-15T09:00:00Z', 'limit': 10})
  > shipment_marts.publish_kpis upstream_failed: 1

## Usage
LLM calls: 6, input tokens: 76372, output tokens: 7037, tool calls: 21 (triage 7), wall time: 25.1s.
