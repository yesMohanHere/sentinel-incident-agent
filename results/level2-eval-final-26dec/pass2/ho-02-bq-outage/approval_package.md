# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in DAG shipment_marts failed after all retries (run scheduled__2026-12-15T09:15:00Z) with BigQuery 503 backendError / 500 internalError in us-central1; earlier in the same run agg_delivery_kpis failed twice and stg_scans failed once at 08:15 before succeeding on retry. |
| **Why** | Google Cloud BigQuery in us-central1 is experiencing elevated backendError (503) and internalError (500) rates for query jobs, an ongoing provider incident opened at 07:51Z; our shipment_marts tasks run as sa-composer in us-central1 and their query jobs are being rejected with those errors before executing. |
| **What to change** | Wait, no change: Wait for the ongoing Google Cloud BigQuery us-central1 incident to clear, then re-run only the dq_checks and publish_kpis tasks of run scheduled__2026-12-15T09:15:00Z once. No repository change is needed. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcp/bigquery` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `gcp/bigquery` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Wait for the ongoing Google Cloud BigQuery us-central1 incident to clear, then re-run only the dq_checks and publish_kpis tasks of run scheduled__2026-12-15T09:15:00Z once. No repository change is needed. [E7] [E8] [E5]

Why this fixes it: Every failure is a provider rejection before execution (503 backendError / 500 internalError, location us-central1, total_slot_ms=0) from sa-composer, matching the open Google Cloud notice that mitigation is in progress and customers may retry failed jobs. The code is healthy, so the root cause disappears when the provider recovers; the only remaining work is to repeat the two tasks that never completed. agg_delivery_kpis must not be repeated because it inserts a row stamped with the current hour, and mart.delivery_kpis already holds the 09:00 row.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: The root cause is a provider-side BigQuery degradation in us-central1; no repository file is wrong, so nothing should be edited. The repair is a single re-run of the unfinished tasks after recovery.

Confirm first:

- [ ] Confirm the BigQuery us-central1 incident is resolved or that a sa-composer query job in us-central1 has succeeded since the notice.
- [ ] Confirm ops.dq_results has 0 rows for dag_run_id scheduled__2026-12-15T09:15:00Z before clearing dq_checks.
- [ ] Confirm sql/dq_checks.sql writes rows keyed by dag_run_id and is safe to run once (the repository copy contains only comments).

### Steps for the engineer

1. Wait until the BigQuery us-central1 incident clears: confirm the notice is resolved or that a sa-composer query job in us-central1 succeeds. The 10:15 run will attempt on its own; if it fails the same way, apply the same handling.
2. Before re-running, check SELECT COUNT(*) FROM ops.dq_results WHERE dag_run_id = 'scheduled__2026-12-15T09:15:00Z' and expect 0. If it is not 0, stop and escalate instead of re-running.
3. Clear only dq_checks and publish_kpis for run_id scheduled__2026-12-15T09:15:00Z (e.g. airflow tasks clear shipment_marts -t dq_checks -t publish_kpis -r scheduled__2026-12-15T09:15:00Z) and let them run once. Do not re-run agg_delivery_kpis or the whole DAG.
4. Verify ops.dq_results now has one complete set of checks for dag_run_id = 'scheduled__2026-12-15T09:15:00Z' with all statuses passing, and that mart.delivery_kpis still has exactly one row per kpi_hour (no duplicate 10:00 row).
5. Confirm mart.delivery_kpis_latest returns the newest kpi_hour and that the 09:00 hour row (computed 2026-12-15 09:31:23) is unchanged.
6. If the re-run leaves duplicate ops.dq_results rows for that dag_run_id, do not delete them; hand to data-eng for a targeted correction.

### Impact of the change

No component changes until the provider recovers. After the single re-run, ops.dq_results gains the 09:15 run's checks and the run finishes green; mart.delivery_kpis and mart.delivery_kpis_latest are unchanged because the 09:00 hour is already present. If nothing is done, ops.dq_results stays stale at the 08:15 run and each hourly run keeps failing while the incident lasts.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-running dq_checks appends a second set of rows for the same dag_run_id if any rows were already written. | low | Step 2 checks the count for that dag_run_id is 0 before clearing; if not 0, escalate instead of re-running. |
| The 10:15 run also fails while the incident is open, leaving the 10:00 KPI hour missing because agg_delivery_kpis stamps the current hour. | medium | Wait for the notice to resolve before acting; if the 10:00 hour is missed, record it as a gap for the data-eng owner rather than re-running agg_delivery_kpis. |
| Clearing the wrong tasks (e.g. agg_delivery_kpis) would insert a duplicate row for the current hour into mart.delivery_kpis. | low | Clear only dq_checks and publish_kpis by task name for run_id scheduled__2026-12-15T09:15:00Z. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM ops.dq_results WHERE dag_run_id = 'scheduled__2026-12-15T09:15:00Z' before the re-run | 0 |
| SELECT status, COUNT(*) FROM ops.dq_results WHERE dag_run_id = 'scheduled__2026-12-15T09:15:00Z' GROUP BY status after the re-run | one complete set of checks, all status passing |
| SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY 1 HAVING COUNT(*) > 1 | no rows (no duplicate kpi_hour, including 10:00) |
| SELECT MAX(kpi_hour) FROM mart.delivery_kpis | 2026-12-15 09:00:00 or later, with the 09:00 row still computed at 2026-12-15 09:31:23 |

### Rollback

No code or config was changed, so there is nothing to revert. If the re-run produces duplicate ops.dq_results rows for dag_run_id scheduled__2026-12-15T09:15:00Z, stop and hand the targeted correction to data-eng; do not delete rows yourself.

Roll back when: The post-run check shows more than one set of checks for dag_run_id scheduled__2026-12-15T09:15:00Z, or mart.delivery_kpis shows more than one row for any kpi_hour.

### Alternatives not chosen

- Move the DAG or its BigQuery jobs to another region: The provider is already mitigating and the notice says customers may retry failed jobs; a region move is a large change not justified by a short outage, and the 09:00 KPI hour is already published.
- Re-run the whole scheduled__2026-12-15T09:15:00Z DAG: agg_delivery_kpis inserts a row stamped with the current hour, so a full re-run would duplicate the current hour in mart.delivery_kpis and still not repair anything.
- Open a support case now: The public notice already covers the exact error codes, region and timing; escalate only if the notice does not cover the symptom or the outage outlasts what consumers can bear.

### Later

- Code change: Make agg_delivery_kpis idempotent per kpi_hour (MERGE or partition overwrite) so a missed hour can be rebuilt without duplicating the current hour.
- Configuration change: Increase retry_delay / use exponential backoff for shipment_marts tasks so provider blips do not exhaust retries within minutes.
- Configuration change: Add an alert on ops.dq_results staleness (no rows for the latest dag_run_id) so a skipped DQ run is noticed without waiting for a task failure.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[0]: 10:15; recommendation.steps[3]: 10:00; recommendation.risks[1].risk: 10:15; recommendation.risks[1].risk: 10:00; recommendation.risks[1].mitigation: 10:00; recommendation.validation[2].expected: 10:00

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError (503) and internalError (500) rates for query jobs, an ongoing provider incident opened at 07:51Z; our shipment_marts tasks run as sa-composer in us-central1 and their query jobs are being rejected with those errors before executing. [E7] [E8] [E19]

**Trigger:** Google Cloud BigQuery us-central1 incident opened 2026-12-15T07:51:00Z (elevated backendError/internalError rates for query jobs)

**Failure observed directly:** [E7] [E8] [E13]

## Detection
A provider-side BigQuery degradation in us-central1 is still ongoing and has broken the tier-1 hourly shipment_marts run: dq_checks exhausted its retries and publish_kpis was upstream_failed, leaving the 09:00 KPI hour unpublished and DQ results stale. Someone must re-run the failed run once the provider recovers. [E7] [E5] [E9]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 incident is still open at the investigation clock, the 09:15 run's dq_checks failed after all retries and publish_kpis was skipped, so ops.dq_results still ends at the 08:15 run and the 09:00 KPI hour was never published. [E7] [E5] [E17]

## Impact
The 09:15 shipment_marts run did not complete: ops.dq_results was last written by the 08:15 run (08:32:38Z) and publish_kpis never ran, so the 09:00 KPI hour is missing from the published KPIs consumed by the ETA API and the On-Time Delivery dashboard. mart.delivery_kpis itself does contain the 09:00 hour because agg_delivery_kpis succeeded on its third try. Failing jobs never executed (total_slot_ms=0) and all completed DQ checks passed, so no wrong or duplicated data is evident. If unaddressed, each subsequent hourly run will keep failing while the provider incident lasts. [E17] [E9] [E18]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 hourly shipment_marts pipeline is broken for the 09:15 run: dq_checks failed and publish_kpis was skipped, so the 09:00 KPI hour is not published to the tier-1 downstream eta-api and ontime-dashboard, breaching the hourly SLA; no evidence of wrong data, and the provider incident is ongoing. [E3] [E9] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | ETA API TLS certificate expiry notice (20 days to expiry, automatic renewal, P4) is unrelated to BigQuery 5xx errors and predates the incident by 44 minutes with no causal link. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z. (2026-12-15T07:51:00Z) [E7]
2. The 08:15 shipment_marts run's stg_scans query job is rejected with 503 backendError (total_slot_ms=0) and succeeds only on try 2. (2026-12-15T08:15:33Z) [E13] [E12]
3. In the 09:15 run, agg_delivery_kpis query jobs fail twice with 503 then 500 before succeeding on the third try. (2026-12-15T09:23:51Z) [E8] [E8]
4. dq_checks query jobs fail on all three tries (500, 500, 503) and the task instance ends in state failed at 09:38:18Z. (2026-12-15T09:37:11Z) [E5] [E8]
5. publish_kpis is marked upstream_failed, so the 09:00 KPI hour is not published and ops.dq_results stays at the 08:15 run; the Composer on_failure_callback raises ALR-12150939-821. (2026-12-15T09:39:18Z) [E9] [E17] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud opens a BigQuery us-central1 incident for elevated backendError/internalError rates on query jobs. | E7 |
| 2026-12-15T08:15:33Z | stg_scans query job for the 08:15 run fails with 503 backendError (total_slot_ms=0). | E13 |
| 2026-12-15T08:32:38Z | Last successful dq_checks write to ops.dq_results (08:15 run). | E18 |
| 2026-12-15T09:23:51Z | agg_delivery_kpis query job in the 09:15 run fails with 503 backendError. | E8 |
| 2026-12-15T09:31:36Z | First dq_checks query job failure (500 internalError). | E8 |
| 2026-12-15T09:38:18Z | dq_checks task instance fails after try 3, ending the 09:15 run's DQ step. | E5 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback fires alert ALR-12150939-821 for shipment_marts.dq_checks. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 degradation (503 backendError / 500 internalError) is causing shipment_marts task failures.. Provider incident opened 07:51Z matches the exact error strings and region in our BigQuery job error_results and Composer task logs, and the failures start after it. [E7] [E8] [E5]
- **REFUTED**: The 07:10Z DAG/sql sync (commit 918d58f) introduced a code defect in shipment_marts.. The only recent commit changes a single space in a SQL comment, and the failures are BigQuery 5xx errors with total_slot_ms=0, not code exceptions. [E11] [E8]
- **REFUTED**: Upstream source data caused dq_checks to fail on a data-quality condition.. All completed DQ checks passed (including at 08:32:38Z) and the failure is a BigQuery 503/500 error before the query executed, not a check failure. [E18] [E5]
- **REFUTED**: Reservation prod-batch saturation or a configuration change caused the failures.. No config changes in the window, failing jobs consumed total_slot_ms=0, and a bi-looker ad-hoc query on the same reservation succeeded at 08:45 during the incident. [E13] [E8]

## Confidence and gaps
Provider incident notice matches the exact error codes, region and timing of our BigQuery job failures; alternative causes (code change, source data, reservation/config) are directly refuted by evidence. Residual uncertainty is only about the exact consumer-visible staleness because mart.delivery_kpis_latest is not visible in the query mirror.

Missing evidence:
- Direct read of mart.delivery_kpis_latest (publish_kpis destination) to confirm the 09:00 KPI hour is absent for consumers; the table is not visible in the query mirror.
- Provider status page resolution time, to confirm when the incident ends and whether the 10:15 run catches up.

Playbooks used: gcp_service, application_code_defect, data_quality_source, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > composer/shipment_marts
  type: composer_dag
  tier: 1
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > shipment_marts.dq_checks failed: 1
  > start=2026-12-15T09:37:11Z | end=2026-12-15T09:38:18Z | dag_id=shipment_marts | task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Mitigation in progress; customers may retry failed jobs.
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
- **E8** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T09:23:51Z | job_id=bqjob_202612150923_00362 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis | destination=mart.delivery_kpis | reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T09:31:36Z | job_id=bqjob_202612150931_00365 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=dq_checks | destination=ops.dq_results | reservation=prod-batch | total_slot_ms=0 | error_result=Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > created=2026-12-15T09:26:28Z | job_id=bqjob_202612150926_00363 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=agg_delivery_kpis | destination=mart.delivery_kpis | reservation=prod-batch | total_slot_ms=0 | error_result=Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > created=2026-12-15T09:37:11Z | job_id=bqjob_202612150937_00367 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=dq_checks | destination=ops.dq_results | reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E9** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T05:00:00Z', 'limit': 40})
  > shipment_marts.publish_kpis upstream_failed: 1
- **E11** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=up_for_retry
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=2 | state=success
- **E13** (list_warehouse_jobs {'start': '2026-12-15T07:51:00Z', 'limit': 40})
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354 | job_type=QUERY | principal=sa-composer@nw-data-prod.iam.gserviceaccount.com | label=stg_scans | destination=staging.stg_scans | reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > created=2026-12-15T08:45:00Z | job_id=bqjob_202612150845_00386 | job_type=QUERY | principal=bi-looker@nw-data-prod.iam.gserviceaccount.com | label=adhoc | reservation=prod-batch | duration_s=24
- **E17** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, CAST(MAX(kpi_hour) AS VARCHAR) AS latest, COUNT(*) AS n FROM mart.delivery_kpis UNION ALL SELECT 'dq_results', CAST(MAX(run_ts) AS VARCHAR), COUNT(*) FROM ops.dq_results"})
  > dq_results | 2026-12-15 08:32:38 | 355
- **E18** (query_warehouse {'sql': 'SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results ORDER BY run_ts DESC LIMIT 12'})
  > 2026-12-15 08:32:38 | freshness_scans | raw.scan_events | PASS | 13.4 | 30.0 | scheduled__2026-12-15T08:15:00Z
  > 2026-12-15 08:32:38 | row_count_fct | mart.fct_shipments | PASS | 3504.0 | 3441.0 | scheduled__2026-12-15T08:15:00Z
- **E19** (repo_read_file {'path': 'dags/shipment_marts.py'})
  > location="us-central1",

## Usage
LLM calls: 14, input tokens: 187379, output tokens: 15914, tool calls: 24 (triage 7), wall time: 63.4s.
