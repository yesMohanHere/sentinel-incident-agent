# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in DAG shipment_marts (run scheduled__2026-12-15T09:15:00Z) failed after 3 tries with BigQuery 503 backendError / 500 internalError in us-central1; earlier tasks in the same run (stg_scans, fct_shipments) succeeded, agg_delivery_kpis needed 3 tries, and publish_kpis was left upstream_failed. |
| **Why** | Google Cloud BigQuery in us-central1 is returning elevated backendError (503) and internalError (500) responses for query jobs; every failed task in shipment_marts failed on such a BigQuery job error, not on our SQL or data. |
| **What to change** | Wait, no change: Do not change any code: the 09:15 shipment_marts failure is caused by the ongoing Google Cloud BigQuery us-central1 incident (503 backendError / 500 internalError). Wait for the provider mitigation, then re-run the failed 09:15 run so dq_checks and publish_kpis complete. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcp/bigquery` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `gcp/bigquery` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do not change any code: the 09:15 shipment_marts failure is caused by the ongoing Google Cloud BigQuery us-central1 incident (503 backendError / 500 internalError). Wait for the provider mitigation, then re-run the failed 09:15 run so dq_checks and publish_kpis complete. [E7] [E5] [E10]

Why this fixes it: Every failed task instance in the window failed on a BigQuery job error from the provider (503 backendError / 500 internalError in us-central1), and the provider status page names the same service, region and error types as an open incident with mitigation in progress. Our SQL and DAG code are unchanged and healthy (the only repo change in the window is a comment whitespace edit), so there is no root cause in the repository to remove. The provider is already acting; the only remaining work is to repeat the failed run once the incident clears, which restores ops.dq_results and the serving KPI view for the 09:00 hour.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: The root cause is a Google Cloud BigQuery us-central1 provider incident, not repository code; the DAG and SQL files are healthy and unchanged in the window, so no file edit removes the cause.

Confirm first:

- [ ] Confirm the Google Cloud BigQuery us-central1 incident is still the active cause and that no repository change other than the comment whitespace edit occurred in the window.
- [ ] Confirm the 09:00 hour in mart.delivery_kpis already has exactly one row before clearing any task instances, so the re-run does not duplicate it.

### Steps for the engineer

1. Confirm the BigQuery us-central1 incident is still open and watch the provider notice for the mitigation/resolution update (do not edit dags/shipment_marts.py or the SQL files).
2. Once the provider reports the incident mitigated or resolved, verify a small BigQuery query job in us-central1 succeeds (e.g. a SELECT 1 job) before re-running anything.
3. Re-run the failed run scheduled__2026-12-15T09:15:00Z of shipment_marts (clear the failed dq_checks and the upstream_failed publish_kpis, or trigger a manual run for the 09:15 logical date) so dq_checks writes the 09:00 rows to ops.dq_results and publish_kpis refreshes mart.delivery_kpis_latest.
4. Confirm the 10:15 scheduled run completes normally; if the incident is still open at that time, expect the same 503/500 failures and re-run again after recovery rather than changing code.
5. If the provider notice does not cover our symptom (query jobs failing with backendError/internalError in us-central1) or the incident outlasts what the dashboard/ETA API consumers can bear, open a support case with the failing job ids bqjob_202612150937_00367, bqjob_202612150923_00362 and bqjob_202612150926_00363.

### Impact of the change

No repository or infrastructure change is made. Waiting and then re-running the 09:15 run restores the 09:00 hour in ops.dq_results and refreshes mart.delivery_kpis_latest for the On-Time Delivery dashboard and ETA API. The cost of not acting is continued staleness of the tier-1 serving KPIs for each hour the incident persists.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The provider incident continues past the 10:15 run, so staleness of the On-Time Delivery dashboard and ETA API grows and the re-run fails again. | medium | Monitor the provider notice and the 10:15 run; re-run only after a test query succeeds, and escalate to Google Cloud support if the incident outlasts consumer tolerance. |
| Re-running the 09:15 run while the incident is still active produces another failed dq_checks and leaves publish_kpis upstream_failed again. | medium | Gate the re-run on a successful test BigQuery query in us-central1 and on the provider notice showing mitigation. |
| The 09:00 hour in mart.delivery_kpis was already written by the successful agg_delivery_kpis retry, so a full re-run of the 09:15 run could insert a duplicate 09:00 row if agg_delivery_kpis is cleared and re-executed. | low | Clear only the failed dq_checks and the upstream_failed publish_kpis (not the successful agg_delivery_kpis), or verify mart.delivery_kpis has one row for kpi_hour 2026-12-15 09:00:00 after the re-run. |

### How to validate it

| Check | Expected |
|---|---|
| Provider status for Google Cloud BigQuery us-central1 | Incident no longer listed as ongoing, or mitigation reported complete. |
| Test BigQuery query job in us-central1 before re-running | Job succeeds with no 503 backendError / 500 internalError. |
| SELECT MAX(run_ts) FROM ops.dq_results after the re-run | A row with run_ts after 2026-12-15 09:32:38Z for the 09:15 run. |
| SELECT MAX(kpi_hour), COUNT(*) FROM mart.delivery_kpis WHERE kpi_hour = TIMESTAMP '2026-12-15 09:00:00' | One row for 2026-12-15 09:00:00 with computed_at refreshed by the re-run. |
| shipment_marts task states for run scheduled__2026-12-15T09:15:00Z | dq_checks and publish_kpis both success; no upstream_failed. |

### Rollback

No code or infrastructure was changed, so there is nothing to revert; if the re-run produces a duplicate 09:00 row in mart.delivery_kpis, remove the extra row for kpi_hour 2026-12-15 09:00:00 and re-run publish_kpis.

Roll back when: If mart.delivery_kpis shows more than one row for kpi_hour 2026-12-15 09:00:00 or the re-run fails again with the same 503/500 errors.

### Alternatives not chosen

- Move the DAG or BigQuery jobs to another region: The provider incident is expected to be mitigated; moving region is only justified when the outage outlasts what consumers can bear, and it would change healthy infrastructure.
- Increase retries or retry_delay in dags/shipment_marts.py: Retries do not fix the provider error and the task already exhausted its retries; this is a symptom treatment, not a root-cause fix.
- Edit the SQL to work around the errors: The SQL is healthy and the failures are provider 503/500 job errors, not SQL or data errors.

### Later

- Code change: Add an SLA/freshness check on mart.delivery_kpis_latest and ops.dq_results (e.g. an Airflow SLA or a freshness DQ check) so a missed hourly publish is detected independently of the task-failure alert.
- Configuration change: Review retry policy for BigQuery tasks in shipment_marts (currently retries=2, retry_delay=2 min) so transient provider 503/500 errors get a longer backoff window before a run is marked failed.
- Escalate: If the BigQuery us-central1 incident continues past the next hourly run, escalate to Google Cloud support with the failing job ids and the affected DAG run.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.steps[3]: 10:15; recommendation.risks[0].risk: 10:15; recommendation.risks[0].mitigation: 10:15

## Root cause
Google Cloud BigQuery in us-central1 is returning elevated backendError (503) and internalError (500) responses for query jobs; every failed task in shipment_marts failed on such a BigQuery job error, not on our SQL or data. [E7] [E5] [E11]

**Trigger:** Google Cloud incident: elevated error rates for BigQuery jobs in us-central1, starting 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E11] [E11]

## Detection
A tier-1 hourly DAG lost its 09:15 run to BigQuery 503/500 errors while the provider incident is still open; the failed run was not made good and downstream serving data is stale, so someone must act (retry/re-run once the provider recovers). [E7] [E5] [E10]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 incident is still listed as ongoing at the investigation clock, the 09:15 run's dq_checks failed after all retries and publish_kpis was left upstream_failed, so ops.dq_results and the serving KPIs were not refreshed for that hour. [E7] [E5] [E14]

## Impact
The 09:15 run of shipment_marts did not complete: ops.dq_results has no rows after 08:32:38Z and publish_kpis last succeeded at 08:32:45Z, so the tier-1 delivery KPI serving table and the On-Time Delivery dashboard (and the ETA API reading it) are stale for the 09:00 hour. mart.delivery_kpis itself did receive the 09:00 hour from the successful agg_delivery_kpis retry. If the provider incident continues, the 10:15 run will fail the same way and staleness will grow. [E14] [E16] [E14]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 hourly pipeline shipment_marts is degraded: the 09:15 run failed at dq_checks and publish_kpis was upstream_failed, leaving the tier-1 mart.delivery_kpis serving path and the On-Time Delivery dashboard used by operations leadership without the 09:00-hour refresh; the provider incident is ongoing so the next run is also at risk. No evidence of wrong data, only staleness, so SEV2 rather than SEV1. [E18] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | ETA API TLS certificate expiry notice (20 days out, automatic renewal, P4) has no causal link to BigQuery 503/500 job errors; it is a routine expiry reminder on a downstream service. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z. (2026-12-15T07:51:00Z) [E7]
2. The 08:15 run's stg_scans BigQuery job fails with 503 backendError and succeeds on retry; the 08:15 run completes. (2026-12-15T08:15:33Z) [E10] [E10]
3. In the 09:15 run, agg_delivery_kpis fails twice (503 then 500) before succeeding on try 3. (2026-12-15T09:23:51Z) [E12] [E12]
4. dq_checks fails three times in a row (500, 500, 503) on its BigQuery job and reaches state failed after all retries. (2026-12-15T09:37:11Z) [E12] [E5]
5. publish_kpis is left upstream_failed, so ops.dq_results and the serving KPI table are not refreshed for the 09:00 hour and the on_failure_callback raises the alert. (2026-12-15T09:39:18Z) [E10] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud incident begins: elevated backendError/internalError rates for BigQuery jobs in us-central1. | E7 |
| 2026-12-15T08:15:33Z | stg_scans BigQuery job fails with 503 backendError; succeeds on try 2 at 08:19:19Z. | E10 |
| 2026-12-15T08:32:38Z | Last successful dq_checks write to ops.dq_results (08:15 run). | E14 |
| 2026-12-15T09:23:51Z | agg_delivery_kpis try 1 fails with 503 backendError in the 09:15 run. | E12 |
| 2026-12-15T09:31:36Z | dq_checks try 1 fails with 500 internalError. | E12 |
| 2026-12-15T09:37:11Z | dq_checks try 3 fails with 503 backendError; task reaches state failed. | E5 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback fires alert ALR-12150939-821. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 degradation (elevated backendError/internalError) caused the shipment_marts task failures.. Provider status page reports the incident from 07:51Z and is still ongoing; all six errored BigQuery jobs in the window are 503 backendError / 500 internalError in us-central1, and the failures span three different tasks of the DAG. [E7] [E11] [E11]
- **REFUTED**: The 07:10Z DAG sync (build 4480) of dags/ and sql/ introduced a code/SQL defect that makes dq_checks fail.. The only commit in the window is a whitespace change inside a SQL comment; the failures are BigQuery 503/500 job errors, not parse, column or assertion errors, and the same SQL succeeded at 08:31Z. [E15] [E13] [E5]
- **REFUTED**: A source data-quality problem (bad/late/missing scan_events or orders) caused dq_checks to fail legitimately.. dq_checks never produced a verdict: its BigQuery job itself errored with 503/500 before evaluating data, and the preceding tasks in the same run succeeded. [E5] [E16]
- **REFUTED**: False alarm: transient blip that recovered with no lasting damage.. The provider incident is still ongoing, the 09:15 run's dq_checks failed after all retries and publish_kpis was left upstream_failed, so ops.dq_results and the serving KPI table were not refreshed for that hour. [E7] [E10] [E14]

## Confidence and gaps
Provider status page names the exact service, region and error types, the incident window brackets every failure, and every failed task failed on a BigQuery 503/500 job error; our only change in the window is a comment whitespace edit. Residual uncertainty is only about the exact SLA threshold and whether the provider incident will end before the 10:15 run.

Missing evidence:
- SLA threshold for shipment_marts / mart.delivery_kpis freshness was not retrieved, so the exact SLA breach point is not confirmed.
- No direct measurement of the serving table behind publish_kpis (mart.delivery_kpis_latest was not queryable in the warehouse catalog), so staleness of the dashboard's serving layer is inferred from publish_kpis not running at 09:32Z.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 10:15; confidence.rationale: 10:15

Playbooks used: gcp_service, application_code_defect, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > shipment_marts.dq_checks failed: 1
  > try_number=3 | state=failed | duration_s=67 | bq_job_id=bqjob_202612150937_00367
  > start=2026-12-15T09:37:11Z | end=2026-12-15T09:38:18Z | dag_id=shipment_marts | task_id=dq_checks
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable.
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > Mitigation in progress; customers may retry failed jobs.
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1)
- **E10** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > shipment_marts.publish_kpis upstream_failed: 1
  > start=2026-12-15T08:15:33Z | end=2026-12-15T08:17:02Z | dag_id=shipment_marts | task_id=stg_scans
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=up_for_retry
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=2 | state=success
- **E11** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T07:30:00Z', 'limit': 30})
  > total_slot_ms=0 | error_result=Error 503: The service is currently unavailable.
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E12** (list_pipeline_runs {'state': 'up_for_retry', 'start': '2026-12-15T07:00:00Z', 'limit': 20})
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=2 | state=up_for_retry
  > start=2026-12-15T09:23:51Z | end=2026-12-15T09:24:25Z | dag_id=shipment_marts | task_id=agg_delivery_kpis
  > start=2026-12-15T09:31:36Z | end=2026-12-15T09:32:27Z | dag_id=shipment_marts | task_id=dq_checks
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=1 | state=up_for_retry
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=1 | state=up_for_retry
- **E13** (repo_log {'since': '2026-12-14T12:00:00Z', 'limit': 15})
  > style(sql): format agg_delivery_kpis
- **E14** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS tbl, MAX(kpi_hour) AS max_ts, COUNT(*) AS n FROM mart.delivery_kpis UNION ALL SELECT 'dq_results', MAX(run_ts), COUNT(*) FROM ops.dq_results"})
  > dq_results | 2026-12-15 08:32:38 | 355
  > delivery_kpis | 2026-12-15 09:00:00 | 109
- **E15** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E16** (list_warehouse_jobs {'start': '2026-12-15T07:45:00Z', 'limit': 30})
  > created=2026-12-15T08:32:45Z | job_id=bqjob_202612150832_00359 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=publish_kpis
  > created=2026-12-15T09:15:27Z | job_id=bqjob_202612150915_00360 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans
- **E18** (get_topology {'component': 'looker/ontime-dashboard'})
  > On-Time Delivery dashboard used by operations leadership

## Usage
LLM calls: 11, input tokens: 144422, output tokens: 12596, tool calls: 24 (triage 7), wall time: 54.1s.
