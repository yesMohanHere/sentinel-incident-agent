# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in the hourly tier-1 DAG shipment_marts failed after 3 retries with BigQuery 500 internalError / 503 backendError from us-central1; the same run's agg_delivery_kpis also failed twice with the same errors, and publish_kpis ended upstream_failed. |
| **Why** | Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident opened 07:51Z and still ongoing), so our query jobs are rejected with 500/503 before executing any slots, failing the shipment_marts tasks. |
| **What to change** | Wait, no change: Do not change code: the failure is a Google-side BigQuery us-central1 degradation that is still ongoing and already being mitigated. Wait for the provider notice to clear, then re-run the failed 09:15 shipment_marts run (and any later hourly runs that fail the same way) so mart.delivery_kpis_latest and ops.dq_results are refreshed. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcp/bigquery` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `gcp/bigquery` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do not change code: the failure is a Google-side BigQuery us-central1 degradation that is still ongoing and already being mitigated. Wait for the provider notice to clear, then re-run the failed 09:15 shipment_marts run (and any later hourly runs that fail the same way) so mart.delivery_kpis_latest and ops.dq_results are refreshed. [E7] [E8] [E23]

Why this fixes it: Every failed task in the 09:15 run was rejected by BigQuery with 503 backendError / 500 internalError from us-central1 and total_slot_ms=0, i.e. the query never executed, and the provider status page names the same service, region, error codes and onset with 'Mitigation in progress; customers may retry failed jobs'. The DAG, SQL and IAM are unchanged since the last successful runs (only a DAG sync at 07:10 and an unrelated eta-api deploy), so there is no defect of ours to fix; the only thing that removes the cause is the provider finishing its mitigation, after which the failed run must be repeated to repair the stale published tables.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: No repository file is at fault: the DAG, SQL and IAM are unchanged since the last successful hourly runs, and the failed jobs were rejected by the provider before executing (total_slot_ms=0). Editing retries, thresholds or region would not remove a provider-side degradation.

Confirm first:

- [ ] Confirm the BigQuery us-central1 notice is still ongoing at the time of action; if it has cleared, proceed directly to re-running the failed runs.
- [ ] Confirm no later hourly run has already published a newer kpi_hour before re-running the 09:15 run.

### Steps for the engineer

1. Confirm the BigQuery us-central1 notice is still ongoing and watch it until it clears; do not edit dags/shipment_marts.py, sql/ or terraform/ while it is open.
2. If the notice does not cover our symptom (only sa-composer jobs failing, 503 backendError / 500 internalError, total_slot_ms=0), open a Google support case citing job ids bqjob_202612150923_00362, bqjob_202612150926_00363 and bqjob_202612150937_00367.
3. Once the notice clears, clear and re-run the failed run scheduled__2026-12-15T09:15:00Z in shipment_marts so stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all complete in order.
4. Check whether the 10:15 and later hourly runs also failed; if so, re-run them in chronological order, oldest first, so mart.delivery_kpis_latest ends on the newest kpi_hour.
5. Verify mart.delivery_kpis_latest and ops.dq_results now show the 09:00 hour (dq_results rows newer than 08:32:38) and that the dashboard and eta-api serve the refreshed KPIs.
6. If the degradation outlasts what the dashboard/eta-api consumers can bear (staleness beyond their SLA), escalate to the data platform lead to decide on a temporary region move; that is a separate, larger change.

### Impact of the change

No component changes now. Waiting costs continued staleness of mart.delivery_kpis_latest and ops.dq_results (still on the 08:15 run) for the duration of the provider degradation; acting on our own code would not help and risks breaking a healthy pipeline. Once the notice clears and the failed runs are repeated, the published KPIs return to the current hour.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Staleness grows hour by hour while the provider degradation continues, so the On-Time Delivery dashboard and eta-api keep serving the 08:15 KPIs. | high | Track the provider notice and re-run each failed hourly run as soon as it clears; notify dashboard/eta-api consumers of the known one-hour-plus lag. |
| Re-running the 09:15 run after a later run has already succeeded could publish an older kpi_hour over a newer one. | low | Re-run failed runs in chronological order, oldest first, and confirm mart.delivery_kpis_latest.kpi_hour is the newest hour afterwards. |
| The provider notice may not cover our exact symptom (only sa-composer jobs observed failing), so waiting could be the wrong call. | low | If the notice closes and our jobs still fail with 503/500 at total_slot_ms=0, escalate with the job ids instead of continuing to wait. |

### How to validate it

| Check | Expected |
|---|---|
| Provider status for BigQuery us-central1 | Notice no longer marked ongoing; no new backendError/internalError for query jobs in us-central1. |
| shipment_marts run scheduled__2026-12-15T09:15:00Z task states after re-run | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all success; no upstream_failed. |
| SELECT MAX(kpi_hour) FROM mart.delivery_kpis_latest and MAX(run_ts) FROM ops.dq_results | kpi_hour advances to the 09:00 hour and dq_results has rows newer than 2026-12-15 08:32:38. |
| BigQuery job history for sa-composer since the notice cleared | No 503 backendError or 500 internalError jobs; total_slot_ms greater than 0. |

### Rollback

No change is applied, so there is nothing to revert; if a re-run publishes an older kpi_hour than an already-successful later run, re-run the later run again so mart.delivery_kpis_latest points at the newest hour.

Roll back when: If after re-running, mart.delivery_kpis_latest.kpi_hour is older than the newest hour present in mart.delivery_kpis, or dq_checks fails again with a non-provider error.

### Alternatives not chosen

- Move the DAG and datasets to another BigQuery region: The degradation is 'elevated error rates' with mitigation in progress and the 08:15 run already succeeded on retry; a region move is a large, irreversible-ish change not justified by the current staleness.
- Raise retries or retry_delay in dags/shipment_marts.py: Retries do not remove a provider-side rejection; the 09:15 run already exhausted its retries and the fix is to repeat the run once the provider clears.
- Re-run the 09:15 run immediately while the notice is still ongoing: Jobs are still being rejected with total_slot_ms=0; repeating now would likely fail again and add noise. Repeat once the notice clears.

### Later

- Code change: Add an SLA-miss or staleness alert on mart.delivery_kpis_latest.kpi_hour and ops.dq_results freshness so a missed hourly publish is detected before consumers notice, rather than only via the task-failure callback.
- Configuration change: Review shipment_marts retry policy (currently retries=2, retry_delay=2 min) against provider-degradation windows so a transient 503/500 burst has a realistic chance to clear within the run.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.steps[3]: 10:15

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident opened 07:51Z and still ongoing), so our query jobs are rejected with 500/503 before executing any slots, failing the shipment_marts tasks. [E7] [E8] [E14]

**Trigger:** Google Cloud BigQuery us-central1 incident: elevated error rates for BigQuery jobs, opened 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E8] [E8]

## Detection
A provider-side BigQuery degradation in us-central1 is still ongoing and has left the tier-1 hourly shipment_marts run incomplete: dq_checks failed after all retries and publish_kpis was upstream_failed, so the published KPI table and DQ results are stale for the 09:15 hour and consumers (dashboard, eta-api) are served the previous hour's data. [E7] [E11] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 degradation is still marked ongoing at the investigation clock, the 09:15 shipment_marts run failed at dq_checks and publish_kpis ended upstream_failed, so mart.delivery_kpis_latest and ops.dq_results were not refreshed for that hour and downstream consumers are still on the 08:15 run's output. [E7] [E5] [E18]

## Impact
The 09:15 run of shipment_marts did not publish: mart.delivery_kpis_latest and ops.dq_results still hold the 08:15 run's results (last DQ rows at 08:32:38), so the On-Time Delivery dashboard and eta-api serve one-hour-stale KPIs. mart.fct_shipments did load (max updated_at 09:23:33) and mart.delivery_kpis has the 09:00 hour, so no data was lost or corrupted; if the provider degradation continues, each subsequent hourly run will fail the same way and staleness will grow. [E18] [E18] [E3]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 hourly pipeline shipment_marts is broken for the 09:15 run: dq_checks failed and publish_kpis was upstream_failed, so the published KPI table and DQ results are stale and the tier-1 dashboard and eta-api are served the previous hour's data. No wrong data was written and the provider incident is ongoing, so SLA is at risk/breached with limited external impact rather than confirmed SEV1. [E3] [E11] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal, P4) is a routine lifecycle notice with no causal link to BigQuery 5xx errors. |

## Causal chain
1. Google Cloud BigQuery in us-central1 begins returning elevated backendError/internalError for query jobs (provider incident opened 07:51Z). (2026-12-15T07:51:00Z) [E7]
2. The 08:15 shipment_marts run's stg_scans query is rejected with 503 backendError (total_slot_ms=0); the retry succeeds and the run completes. (2026-12-15T08:15:33Z) [E8] [E14]
3. In the 09:15 run, agg_delivery_kpis fails twice with 503 backendError then 500 internalError; stg_scans and fct_shipments had succeeded. (2026-12-15T09:23:51Z) [E8] [E14]
4. dq_checks fails all three tries with 500/500/503 from us-central1, so the task instance reaches state failed and the on_failure_callback fires the alert. (2026-12-15T09:37:11Z) [E5] [E1]
5. publish_kpis is marked upstream_failed, so mart.delivery_kpis_latest and ops.dq_results are not refreshed for the 09:15 hour and downstream consumers stay on the 08:15 output. (2026-12-15T09:39:18Z) [E11] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 (ongoing). | E7 |
| 2026-12-15T08:15:33Z | 08:15 run stg_scans BigQuery job rejected with 503 backendError (total_slot_ms=0); retry succeeded and the run completed. | E8 |
| 2026-12-15T08:32:38Z | Last successful ops.dq_results rows written by the 08:15 run. | E19 |
| 2026-12-15T09:23:51Z | 09:15 run agg_delivery_kpis BigQuery job fails with 503 backendError. | E8 |
| 2026-12-15T09:31:36Z | dq_checks BigQuery job fails with 500 internalError (first of three failed tries). | E8 |
| 2026-12-15T09:37:11Z | dq_checks try 3/3 fails with 503 backendError; task instance reaches state failed. | E5 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback fires alert ALR-12150939-821 for shipment_marts.dq_checks. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 elevated backendError/internalError (provider incident since 07:51Z) is causing the shipment_marts task failures.. Provider status page reports an ongoing BigQuery us-central1 incident with exactly the 503 backendError / 500 internalError codes seen in our failed jobs, all in us-central1 with total_slot_ms=0, and the first failure (08:15 stg_scans) falls after the 07:51Z onset. [E7] [E8] [E14]
- **REFUTED**: The 07:10Z composer_dags_sync (build 4480) / commit 918d58f deployed a code or SQL change that broke dq_checks.. The only repo commit is a one-character comment-format change in sql/agg_delivery_kpis.sql, which cannot produce 5xx errors, and the failures are BigQuery service errors (500/503) rather than query or parse errors. [E13] [E8]
- **REFUTED**: Upstream source data is wrong or late, so dq_checks legitimately fails on bad data.. dq_checks did not fail on a data assertion: its BigQuery job was rejected with 500/503 before running, and every prior run's DQ checks passed, including the 08:15 run. [E19] [E5]
- **REFUTED**: The Dataflow scan-stream hot key / scan-ingestor retries stalled the pipeline machinery itself.. stg_scans and fct_shipments succeeded for the 09:15 run and mart.fct_shipments was loaded at 09:23:33, so the streaming/ingestion stages were not stalled; the only failures are BigQuery 5xx. [E18] [E11]

## Confidence and gaps
Provider status page names the exact service, region, error codes and onset; our failed jobs match all of them and are rejected with total_slot_ms=0, while code, data-quality and pipeline-stall alternatives are refuted by the diff, DQ history and successful upstream tasks. Residual uncertainty: only sa-composer jobs failed in our job history (one bi-looker adhoc job succeeded at 08:45), consistent with 'elevated error rates' rather than a full outage, and we cannot measure other workloads' failure rate.

Missing evidence:
- BigQuery job history for other principals/workloads in us-central1 to confirm the provider degradation is broader than our sa-composer jobs (the one bi-looker adhoc job at 08:45 succeeded).
- Provider ETA for resolution and confirmation that the 10:15 run clears, to determine whether staleness will exceed the dashboard SLA.

Playbooks used: gcp_service, application_code_defect, data_quality_source, data_pipeline

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > type: composer_dag
  tier: 1
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > shipment_marts.dq_checks failed: 1
  > start=2026-12-15T09:37:11Z | end=2026-12-15T09:38:18Z | dag_id=shipment_marts | task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
- **E8** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans
  > created=2026-12-15T09:23:51Z | job_id=bqjob_202612150923_00362 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis
  > created=2026-12-15T09:31:36Z | job_id=bqjob_202612150931_00365 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=dq_checks
  > Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T06:00:00Z', 'limit': 40})
  > shipment_marts.publish_kpis upstream_failed: 1
  > shipment_marts.stg_scans success: 4
- **E13** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E14** (search_logs {'contains': 'backendError|internalError|unavailable|deadline exceeded', 'severity_min': 'ERROR', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E18** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, CAST(MAX(kpi_hour) AS VARCHAR) AS max_ts, COUNT(*) AS n FROM mart.delivery_kpis\nUNION ALL SELECT 'fct_shipments', CAST(MAX(updated_at) AS VARCHAR), COUNT(*) FROM mart.fct_shipments\nUNION ALL SELECT 'dq_results', CAST(MAX(run_ts) AS VARCHAR), COUNT(*) FROM ops.dq_results"})
  > dq_results | 2026-12-15 08:32:38 | 355
  > fct_shipments | 2026-12-15 09:23:33 | 3493
- **E19** (query_warehouse {'sql': 'SELECT dag_run_id, status, COUNT(*) AS n, MIN(run_ts) AS first_ts, MAX(run_ts) AS last_ts\nFROM ops.dq_results GROUP BY 1,2 ORDER BY last_ts DESC LIMIT 12'})
  > scheduled__2026-12-15T08:15:00Z | PASS | 5 | 2026-12-15 08:32:38 | 2026-12-15 08:32:38
- **E23** (get_service_health {'start': 'now-3h'})
  > Mitigation in progress; customers may retry failed jobs.

## Usage
LLM calls: 11, input tokens: 143638, output tokens: 12949, tool calls: 25 (triage 7), wall time: 56.6s.
