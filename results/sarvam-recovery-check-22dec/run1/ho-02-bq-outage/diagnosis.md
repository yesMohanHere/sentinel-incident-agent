# Incident diagnosis: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Cloud Composer task shipment_marts.dq_checks failed after all retries (run scheduled__2026-12-15T09:15:00Z) with BigQuery API errors 500 internalError and 503 backendError in us-central1; earlier in the same run agg_delivery_kpis also failed twice with the same errors, and publish_kpis ended upstream_failed. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `bq/raw.scan_events` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError (503) and internalError (500) rates for query jobs, so the shipment_marts BigQuery tasks fail after retries; the provider incident is still ongoing at the investigation clock. [E7] [E9] [E20]

**Trigger:** Google Cloud BigQuery us-central1 incident starting 2026-12-15T07:51:00Z (elevated backendError and internalError rates for query jobs)

**Failure observed directly:** [E7] [E9] [E9]

## Detection
A provider-side BigQuery degradation in us-central1 is still ongoing and has left the tier-1 shipment_marts DAG's 09:15 run incomplete: dq_checks failed after 3 tries and publish_kpis never ran, so the latest-KPI view read by eta-api and the on-time dashboard is stale at the 08:00 hour and ops.dq_results lacks the 09:00 verdict. This is not a self-healed blip and needs the provider incident to clear plus a re-run/backfill decision. [E7] [E5] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 incident is still marked ongoing at the investigation clock, the 09:15 run's dq_checks failed after all retries and publish_kpis was upstream_failed, so ops.dq_results has no verdict for the 09:00 hour and the mart.delivery_kpis_latest view consumed by eta-api and Looker still serves the 08:00 snapshot. [E7] [E5] [E16]

## Impact
The 09:15 hourly run of shipment_marts did not finish: agg_delivery_kpis eventually succeeded on try 3 and mart.delivery_kpis has the 09:00 row, but dq_checks failed all three tries so ops.dq_results stops at the 08:15 run and publish_kpis was upstream_failed, leaving the mart.delivery_kpis_latest view (read by eta-api and the on-time dashboard) at the 08:00 snapshot. If the provider incident continues, each subsequent hourly run risks the same partial failure and the staleness grows; no lost or duplicated rows were found. [E15] [E16] [E8]

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 shipment_marts DAG is degraded: the 09:15 run did not complete, so the tier-1 mart.delivery_kpis_latest view consumed by eta-api and the on-time delivery dashboard is stale by one hour and ops.dq_results has no 09:00 verdict. No data loss or duplication was found and the 08:15 blip self-healed, so this is a tier-1 degradation with SLA at risk rather than wrong customer-facing data. [E3] [E5] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | Cloud Run eta-api managed-certificate expiry notice (20 days out, auto-renewal) is a routine P4 notice with no causal link to BigQuery query-job errors; eta-api is downstream of the failing DAG and its own deploy at 05:11Z is unrelated to the 503/500 errors on sa-composer BigQuery jobs. |

## Causal chain
1. Google Cloud reports elevated backendError and internalError rates for BigQuery query jobs in us-central1 starting 07:51Z, still ongoing. (2026-12-15T07:51:00Z) [E7]
2. The 08:15 shipment_marts run's stg_scans query job fails with 503 backendError on try 1 and succeeds on try 2, so that run completes. (2026-12-15T08:15:33Z) [E12] [E13]
3. In the 09:15 run, agg_delivery_kpis query jobs fail with 503 then 500 before succeeding on try 3. (2026-12-15T09:23:51Z) [E9] [E20]
4. dq_checks query jobs fail with 500, 500 and 503 on all three tries, so the task reaches state failed and the on_failure_callback alert fires. (2026-12-15T09:38:18Z) [E20] [E5]
5. publish_kpis is marked upstream_failed, so ops.dq_results and the mart.delivery_kpis_latest view consumed by eta-api and Looker remain at the 08:00 hour. (2026-12-15T09:38:18Z) [E8] [E16] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud reports elevated backendError and internalError rates for BigQuery query jobs in us-central1; incident remains ongoing. | E7 |
| 2026-12-15T08:15:33Z | 08:15 run stg_scans query job fails with 503 backendError in us-central1. | E12 |
| 2026-12-15T08:19:19Z | stg_scans succeeds on try 2 and the 08:15 run completes through publish_kpis. | E13 |
| 2026-12-15T09:23:51Z | 09:15 run agg_delivery_kpis query job fails with 503 backendError. | E9 |
| 2026-12-15T09:26:28Z | agg_delivery_kpis retry fails with 500 internalError. | E9 |
| 2026-12-15T09:32:27Z | dq_checks try 1 fails with 500 internalError. | E20 |
| 2026-12-15T09:38:18Z | dq_checks try 3 fails with 503 backendError; task reaches state failed and the alert fires. | E20 |
| 2026-12-15T09:39:18Z | Alert ALR-12150939-821 fires for the failed dq_checks task. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 degradation (elevated backendError 503 / internalError 500 for query jobs) caused the shipment_marts task failures and the stale latest-KPI view.. Provider notice overlaps the onset and is still ongoing; all six failing BigQuery jobs carry 503 backendError or 500 internalError in us-central1, and the failures span several tasks of the DAG while other jobs in the same window succeeded. [E7] [E9] [E20]
- **REFUTED**: The 07:10Z composer_dags_sync (build 4480) introduced a code or SQL defect behind the dq_checks failure.. The only repo change is a one-character comment reformat in sql/agg_delivery_kpis.sql, the 07:15 run succeeded end-to-end after the sync, and every failure is a BigQuery API 503/500 rather than a SQL or parse error. [E11] [E12] [E20]
- **REFUTED**: A source-data quality problem made dq_checks fail legitimately while the jobs succeeded.. dq_checks never produced a FAIL verdict: the query itself errored out before writing results, and the last completed DQ run (08:15) passed all checks. [E16] [E9]
- **REFUTED**: The 05:11Z eta-api deploy or the looker-db-password rotation broke the downstream path and caused the alert.. eta-api is downstream of the failing task; the failures are upstream BigQuery job errors on sa-composer, and the eta-api TLS notice is an unrelated P4 auto-renewal notice. [E6] [E2]

## Confidence and gaps
Provider status notice matches the service, region and onset; every failing BigQuery job shows the same 503 backendError / 500 internalError in us-central1; the only recent change is a comment reformat and the run after it succeeded; the warehouse confirms the 09:00 KPI row landed but dq_results and the latest-KPI view are stale.

Playbooks used: gcp_service, application_code_defect, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
- **E6** (list_changes {'start': '2026-12-13T21:39:18Z'})
  > 2026-12-15T05:11:19Z [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod: Deployed eta-api revision eta-api-00213-qox
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
- **E8** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T05:00:00Z', 'limit': 40})
  > shipment_marts.publish_kpis upstream_failed: 1
- **E9** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T09:23:51Z | job_id=bqjob_202612150923_00362 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis
  > created=2026-12-15T09:26:28Z | job_id=bqjob_202612150926_00363 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > created=2026-12-15T09:37:11Z | job_id=bqjob_202612150937_00367 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=dq_checks
- **E11** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > start=2026-12-15T08:15:33Z | end=2026-12-15T08:17:02Z | dag_id=shipment_marts | task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=up_for_retry
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > start=2026-12-15T07:27:31Z | end=2026-12-15T07:28:47Z | dag_id=shipment_marts | task_id=dq_checks | run_id=scheduled__2026-12-15T07:15:00Z | try_number=1 | state=success
- **E13** (list_warehouse_jobs {'start': '2026-12-15T07:45:00Z', 'limit': 30})
  > created=2026-12-15T08:19:19Z | job_id=bqjob_202612150819_00355 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans
- **E15** (query_warehouse {'sql': "SELECT kpi_hour, COUNT(*) AS n FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15 04:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 09:00:00 | 1
- **E16** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 8'})
  > 2026-12-15 08:32:38 | freshness_scans | raw.scan_events | PASS | 13.4 | 30.0 | scheduled__2026-12-15T08:15:00Z
  > 2026-12-15 08:32:38 | row_count_fct | mart.fct_shipments | PASS | 3504.0 | 3441.0 | scheduled__2026-12-15T08:15:00Z
  > 2026-12-15 08:32:38 | unique_event_id | raw.scan_events | PASS | 0.0 | 0.0 | scheduled__2026-12-15T08:15:00Z
- **E18** (repo_read_file {'path': 'sql/publish_kpis.sql'})
  > CREATE OR REPLACE VIEW mart.delivery_kpis_latest AS
  > -- Publish latest KPI snapshot for the eta-api and Looker
- **E20** (search_logs {'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T07:45:00Z', 'limit': 15, 'order': 'oldest'})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > 2026-12-15T09:32:27Z ERROR   composer/shipment_marts: Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > 2026-12-15T09:38:18Z ERROR   composer/shipment_marts: Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError

## Usage
LLM calls: 10, input tokens: 150135, output tokens: 8949, tool calls: 20 (triage 7), wall time: 34.0s.
