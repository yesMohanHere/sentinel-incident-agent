# Incident diagnosis: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Task dq_checks in DAG shipment_marts failed after 3 retries (run scheduled__2026-12-15T09:15:00Z) with BigQuery 500 internalError / 503 backendError from us-central1; publish_kpis was skipped as upstream_failed, leaving the 09:15Z KPI cycle unpublished. |
| **First affected component** | `bq/raw.scan_events` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `bq/raw.scan_events` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError and internalError rates for query jobs (provider incident opened 07:51Z, still ongoing). Our shipment_marts queries were rejected at the API with 503/500 before executing (total_slot_ms=0), so retries failed and dq_checks exhausted its three attempts. [E7] [E12] [E15]

**Trigger:** Google Cloud BigQuery us-central1 incident: elevated backendError and internalError rates for query jobs, opened 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E9] [E9]

## Detection
The alert is a genuine task failure: dq_checks exhausted all three retries and the 09:15Z run's publish_kpis was marked upstream_failed, so the hourly tier-1 mart was not published. The underlying provider incident is still listed as ongoing, so the system has not self-recovered. [E5] [E7] [E19]

## Impact
The 09:15Z hourly cycle did not publish: ops.dq_results has no rows after 08:32:38Z and publish_kpis was skipped, so mart.delivery_kpis (latest kpi_hour 09:00:00Z) and the On-Time Delivery dashboard / eta-api are one cycle behind. The last successful dq_checks run showed all checks within threshold, so no bad data was published; if the provider degradation continues, further hourly cycles will also be missed. [E17] [E18] [E19]

Affected components: `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 hourly pipeline shipment_marts is broken for the 09:15Z cycle: dq_checks failed and publish_kpis was skipped, so the published KPIs consumed by the tier-1 On-Time Delivery dashboard and eta-api are one cycle stale. The provider incident is still ongoing, so the next cycle is at risk; external impact is limited to stale KPIs with no wrong data observed. [E3] [E19] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice with no causal link to BigQuery 5xx errors in us-central1. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 (incident opened 07:51Z, ongoing). (2026-12-15T07:51:00Z) [E7]
2. BigQuery rejects shipment_marts query jobs at the API with 503 backendError / 500 internalError before execution (total_slot_ms=0), starting with stg_scans at 08:15Z. (2026-12-15T08:15:33Z) [E9] [E12]
3. In the 09:15Z run agg_delivery_kpis fails twice (503, 500) and succeeds on try 3, then dq_checks fails all three attempts (500, 500, 503). (2026-12-15T09:23:51Z) [E19] [E19]
4. dq_checks reaching state failed after all retries triggers the Composer on_failure_callback alert and leaves publish_kpis upstream_failed, so the 09:15Z KPI cycle is not published. (2026-12-15T09:39:18Z) [E1] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:05:00Z | Only repo change in the window: comment-only reformat of sql/agg_delivery_kpis.sql (commit 918d58f). | E10 |
| 2026-12-15T07:10:00Z | DAG/sql sync (build 4480) to Composer; the 07:15Z run completed successfully afterwards. | E6 |
| 2026-12-15T07:51:00Z | Google Cloud opens an incident for elevated backendError/internalError rates for BigQuery query jobs in us-central1. | E7 |
| 2026-12-15T08:15:33Z | First failing BigQuery job: stg_scans query rejected with 503 backendError, total_slot_ms=0. | E9 |
| 2026-12-15T08:32:38Z | Last successful dq_checks write to ops.dq_results; all checks within threshold. | E17 |
| 2026-12-15T09:23:51Z | 09:15Z run: agg_delivery_kpis fails with 503 then 500, succeeds on try 3. | E19 |
| 2026-12-15T09:38:18Z | dq_checks fails on try 3 with 503 backendError; publish_kpis marked upstream_failed. | E5 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback alert ALR-12150939-821 fires. | E1 |

## Hypotheses considered
- **SUPPORTED**: BigQuery us-central1 provider degradation (elevated backendError/internalError) caused the shipment_marts task failures.. Provider incident opened 07:51Z for the same service and region is still ongoing; all six failing jobs carry 503 backendError / 500 internalError with total_slot_ms=0, and retries succeeded intermittently (stg_scans 08:19Z, agg_delivery_kpis try 3). [E7] [E9] [E19]
- **REFUTED**: The 07:10Z DAG/sql sync (build 4480) or the 07:05Z commit introduced a code/SQL defect behind the dq_checks failure.. The only commit is a one-character comment reformat in sql/agg_delivery_kpis.sql, and the 07:15Z run after the sync completed successfully; the failures are API 5xx from BigQuery, not query or assertion errors. [E10] [E11] [E12]
- **REFUTED**: An upstream data-quality problem (late/duplicate scans, null hs_code) made dq_checks fail on an assertion.. The last successful dq_checks run at 08:32:38Z shows all checks within threshold (unique_event_id 0.0, not_null_hs_code 0.0, freshness 13.4 vs 30.0), and the failure is a BigQuery 503/500 API error, not a check violation. [E17] [E5]
- **REFUTED**: False alarm or self-healed monitoring artefact.. dq_checks reached state failed after all retries, publish_kpis was skipped as upstream_failed, and the provider incident is still ongoing at 09:45Z. [E5] [E7]

## Confidence and gaps
Provider notice matches service, region and error text and overlaps the onset; all failing jobs show 503/500 with total_slot_ms=0; our only change is a comment edit and the post-sync run succeeded; retries succeeded intermittently, consistent with provider degradation. Residual uncertainty is only whether the next hourly cycle recovers, which depends on GCP's mitigation.

Playbooks used: gcp_service, application_code_defect, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - bq/mart.delivery_kpis (tier 1, bigquery_table)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > shipment_marts.dq_checks failed: 1
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > start=2026-12-15T09:37:11Z | end=2026-12-15T09:38:18Z | dag_id=shipment_marts | task_id=dq_checks
- **E6** (list_changes {'start': '2026-12-13T21:39:18Z'})
  > Synced dags/ and sql/ to Composer environment bucket (build 4480)
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > Mitigation in progress; customers may retry failed jobs.
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing
- **E9** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354 | job_type=QUERY
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E10** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > style(sql): format agg_delivery_kpis
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T05:00:00Z', 'limit': 40})
  > shipment_marts.dq_checks success: 4
- **E12** (search_logs {'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T07:30:00Z', 'order': 'oldest', 'limit': 20})
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > 2026-12-15T08:17:02Z ERROR   composer/shipment_marts: Task shipment_marts.stg_scans (try 1/3) failed: Error 503
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E15** (list_warehouse_jobs {'start': '2026-12-15T07:30:00Z', 'limit': 40})
  > ERROR PATTERNS:
  x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E17** (query_warehouse {'sql': 'SELECT run_ts, table_name, check_name, observed, threshold FROM ops.dq_results ORDER BY run_ts DESC LIMIT 8'})
  > 2026-12-15 08:32:38 | mart.fct_shipments | row_count_fct | 3504.0 | 3441.0
  > 2026-12-15 08:32:38 | raw.scan_events | freshness_scans | 13.4 | 30.0
- **E18** (query_warehouse {'sql': 'SELECT CAST(MAX(kpi_hour) AS VARCHAR) AS max_kpi_hour, COUNT(*) AS n FROM mart.delivery_kpis'})
  > 2026-12-15 09:00:00 | 109
- **E19** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T09:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis upstream_failed: 1
  > start=2026-12-15T09:37:11Z | end=2026-12-15T09:38:18Z | dag_id=shipment_marts | task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > start=2026-12-15T09:23:51Z | end=2026-12-15T09:24:25Z | dag_id=shipment_marts | task_id=agg_delivery_kpis
  > try_number=1 | state=up_for_retry | duration_s=33 | bq_job_id=bqjob_202612150923_00362 | error=google.api_core.exceptions: Error 503
  > try_number=3 | state=failed | duration_s=67 | bq_job_id=bqjob_202612150937_00367 | error=google.api_core.exceptions: Error 503
  > try_number=3 | state=success | duration_s=101 | bq_job_id=bqjob_202612150929_00364

## Usage
LLM calls: 8, input tokens: 117036, output tokens: 7515, tool calls: 19 (triage 7), wall time: 33.2s.
