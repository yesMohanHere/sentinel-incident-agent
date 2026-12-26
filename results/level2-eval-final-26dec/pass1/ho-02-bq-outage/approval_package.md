# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in the hourly shipment_marts DAG failed after 3 attempts with BigQuery 503 backendError / 500 internalError from us-central1; the same errors hit stg_scans (08:15 run, recovered on retry) and agg_delivery_kpis (09:15 run, recovered on retry 3), and publish_kpis was skipped as upstream_failed. |
| **Why** | Google Cloud BigQuery in us-central1 is experiencing elevated backendError and internalError rates for query jobs (provider incident opened 07:51Z and still ongoing), so the shipment_marts BigQuery tasks intermittently fail with 503/500; the 09:15 run exhausted its retries at dq_checks. |
| **What to change** | Wait, no change: Do nothing to the code: the BigQuery us-central1 backendError/internalError incident is provider-side and still being mitigated. Once the notice clears, re-run only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z so ops.dq_results gets its five rows; do not repeat agg_delivery_kpis. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcp/bigquery` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `gcp/bigquery` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s), 4 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Wait, no change

**PROPOSED, NOT APPLIED**

Do nothing to the code: the BigQuery us-central1 backendError/internalError incident is provider-side and still being mitigated. Once the notice clears, re-run only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z so ops.dq_results gets its five rows; do not repeat agg_delivery_kpis. [E7] [E7] [E20]

Why this fixes it: The root cause is Google Cloud's elevated backendError/internalError rate for BigQuery query jobs in us-central1, opened 07:51Z and still ongoing with mitigation in progress; every failing job (stg_scans 08:15, agg_delivery_kpis x2, dq_checks x3) carries the matching 503/500 from us-central1 and no recent repo change is implicated. Nothing we change in the DAG or SQL would stop the provider errors, so the fix is to wait for the notice to clear and then repeat only the tasks that did not complete. mart.delivery_kpis is complete through the 09:00 hour and mart.delivery_kpis_latest is a view over the newest kpi_hour, so the only damage is the missing ops.dq_results rows for the 09:15 run and the skipped publish_kpis.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: The failure is a provider-side BigQuery degradation in us-central1; the DAG, SQL and Terraform are healthy and no repository edit removes the root cause.

Confirm first:

- [ ] Confirm the BigQuery us-central1 notice has cleared or the 503/500 rate for our jobs has dropped before clearing any task.
- [ ] Confirm ops.dq_results has 0 rows for dag_run_id = scheduled__2026-12-15T09:15:00Z and mart.delivery_kpis has one row per kpi_hour with the newest at 2026-12-15 09:00:00.
- [ ] Confirm with data-eng that the deployed dq_checks query appends five rows per run, since the repository copy of sql/dq_checks.sql contains only comments.

### Steps for the engineer

1. Wait until the Google Cloud BigQuery us-central1 notice clears (or the 503/500 rate for our jobs visibly drops); do not edit the DAG, the SQL or the retry settings while mitigation is in progress.
2. Confirm ops.dq_results has 0 rows for dag_run_id = scheduled__2026-12-15T09:15:00Z and that mart.delivery_kpis has exactly one row per kpi_hour with the newest at 2026-12-15 09:00:00.
3. Clear only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z (clear dq_checks with downstream, or clear both tasks). Do not clear the whole run: agg_delivery_kpis is an INSERT that stamps TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR), so repeating it would append a duplicate row for the current hour and none for 09:00.
4. Let the cleared tasks run once; dq_checks appends five rows per run, so run it exactly once and do not clear it a second time.
5. Watch the next scheduled 10:15 run complete normally; if the provider incident is still active and that run also fails, escalate rather than improvising a backfill.
6. If the notice does not cover our symptom or persists past the next scheduled run, open a support case citing job ids bqjob_202612150815_00354, bqjob_202612150923_00362 and bqjob_202612150926_00363 plus the three failed dq_checks jobs, principal sa-composer@nw-data-prod, reservation prod-batch, location us-central1.

### Impact of the change

No component changes until the provider recovers. After the re-run, ops.dq_results regains its five rows for the 09:15 run and the DAG run leaves failed state; mart.delivery_kpis and mart.delivery_kpis_latest are already correct through the 09:00 hour, so eta-api and the On-Time Delivery dashboard keep serving the 09:00 snapshot. If nothing is done, the DQ gate for the 09:15 run stays unrecorded and each further provider failure pushes the published KPI hour further behind.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Clearing the whole 09:15 run instead of just dq_checks and publish_kpis re-runs agg_delivery_kpis, which inserts a second row for the current hour and leaves the 09:00 hour unchanged. | medium | Clear only dq_checks (with downstream) and publish_kpis for run scheduled__2026-12-15T09:15:00Z; verify mart.delivery_kpis still has one row per kpi_hour afterwards. |
| The provider incident continues, so the re-run of dq_checks fails again and the 10:15 run also fails, leaving the 10:00 KPI hour missing. | medium | Wait for the notice to clear before clearing tasks; if the next scheduled run also fails, escalate to Google Cloud support with the job ids rather than retrying repeatedly. |
| dq_checks is cleared twice, appending ten rows for the same dag_run_id in ops.dq_results. | low | Check the row count for dag_run_id = scheduled__2026-12-15T09:15:00Z before and after; if it exceeds five, stop and hand it to data-eng instead of deleting rows. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM ops.dq_results WHERE dag_run_id = 'scheduled__2026-12-15T09:15:00Z' | 5 rows, covering unique_event_id, not_null_hs_code, row_count_fct and freshness_scans |
| SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY kpi_hour HAVING COUNT(*) > 1 | no rows (one row per kpi_hour, newest at 2026-12-15 09:00:00) |
| Airflow task states for run scheduled__2026-12-15T09:15:00Z | dq_checks success and publish_kpis success; the DAG run no longer failed |
| Next scheduled shipment_marts run at 10:15 | all five tasks success and a new 10:00 kpi_hour row in mart.delivery_kpis |

### Rollback

No code or config was changed, so there is nothing to revert; if the re-run misbehaves, stop clearing tasks and hand the run to data-eng. Do not delete rows from ops.dq_results or mart.delivery_kpis.

Roll back when: ops.dq_results shows more than five rows for dag_run_id = scheduled__2026-12-15T09:15:00Z, or mart.delivery_kpis gains a duplicate kpi_hour row.

### Alternatives not chosen

- Move the DAG or the queries to another BigQuery region: The outage is short and the provider is actively mitigating; a region move changes datasets, reservations and consumers for a transient provider event.
- Raise retries or retry_delay in dags/shipment_marts.py: Retries do not fix wrong or missing data and the 09:15 run already exhausted its retries; this belongs in follow_ups, not in the repair.
- Re-run the whole 09:15 DAG run: agg_delivery_kpis is an INSERT stamped with the current hour, so repeating it would duplicate the current hour and still not produce the 09:00 hour.

### Later

- Code change: Make agg_delivery_kpis idempotent for a given hour (merge on kpi_hour, or take the logical hour as a parameter instead of CURRENT_TIMESTAMP()) so a missed hour can be rebuilt and a run can be safely repeated.
- Configuration change: Increase retries/retry_delay on shipment_marts (currently retries=2, retry_delay=2 minutes, about 6 minutes of tolerance) so short provider blips do not fail a tier-1 hourly run.
- Code change: Confirm the deployed sql/dq_checks.sql matches the repository: the file contains only comments, so its append behaviour was inferred from ops.dq_results having no key and a dag_run_id column.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[4]: 10:15; recommendation.risks[1].risk: 10:15; recommendation.risks[1].risk: 10:00; recommendation.validation[3].check: 10:15; recommendation.validation[3].expected: 10:00

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError and internalError rates for query jobs (provider incident opened 07:51Z and still ongoing), so the shipment_marts BigQuery tasks intermittently fail with 503/500; the 09:15 run exhausted its retries at dq_checks. [E7] [E9] [E19]

**Trigger:** Google Cloud BigQuery us-central1 elevated error rates for query jobs, provider incident starting 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E9] [E20]

## Detection
A provider-side BigQuery degradation in us-central1 (backendError/internalError) is still active and has now caused a tier-1 hourly run to fail permanently at dq_checks, leaving the DQ results for the 09:15 run unwritten and the published KPI snapshot one hour stale for eta-api and the On-Time Delivery dashboard. [E7] [E15] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 backendError/internalError event is still ongoing at the investigation clock, the 09:15 shipment_marts run failed at dq_checks after all retries so publish_kpis was skipped, and ops.dq_results has no rows for that run while mart.delivery_kpis_latest still points at the 09:00 snapshot. [E7] [E5] [E16]

## Impact
The 09:15 hourly run of shipment_marts did not complete: ops.dq_results has no rows for scheduled__2026-12-15T09:15:00Z (last rows are from the 08:15 run) and publish_kpis was skipped, so mart.delivery_kpis_latest still exposes the 09:00 KPI snapshot to eta-api and the On-Time Delivery dashboard. mart.fct_shipments and mart.delivery_kpis were refreshed up to 09:23/09:31, and raw.scan_events kept arriving, so no source data is lost; if the provider event continues, subsequent hourly runs will also fail and the published KPIs will fall further behind. [E16] [E16] [E21]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 hourly shipment marts pipeline is broken for the 09:15 run (dq_checks failed, publish_kpis skipped) and the provider event is still ongoing, so the tier-1 mart.delivery_kpis_latest snapshot served to eta-api and the On-Time Delivery dashboard is stale by one hour and the 09:15 DQ results are missing; no evidence of wrong values in already-published data, so limited external impact rather than SEV1. [E15] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api is a P4 informational notice about a certificate expiring in 20 days with automatic renewal; it has no causal link to BigQuery 5xx errors in the shipment_marts DAG. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z, still ongoing. (2026-12-15T07:51:00Z) [E7]
2. The 08:15 shipment_marts run's stg_scans query fails with 503 backendError from us-central1 and succeeds on retry 2, so that run completes. (2026-12-15T08:17:02Z) [E12] [E12]
3. In the 09:15 run, agg_delivery_kpis fails twice (503 then 500) before succeeding on try 3, delaying dq_checks. (2026-12-15T09:24:25Z) [E15] [E15]
4. dq_checks then fails three times in a row (500, 500, 503) and reaches state failed, firing the Composer on_failure_callback alert. (2026-12-15T09:38:18Z) [E15] [E1]
5. publish_kpis is skipped as upstream_failed, so ops.dq_results gets no rows for the 09:15 run and mart.delivery_kpis_latest stays at the 09:00 snapshot. (2026-12-15T09:38:36Z) [E15] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud opens a BigQuery us-central1 incident for elevated backendError/internalError rates on query jobs. | E7 |
| 2026-12-15T08:17:02Z | stg_scans of the 08:15 run fails with 503 backendError from us-central1 (succeeds on retry 2). | E20 |
| 2026-12-15T09:24:25Z | agg_delivery_kpis of the 09:15 run fails with 503 backendError. | E20 |
| 2026-12-15T09:27:23Z | agg_delivery_kpis retry 2 fails with 500 internalError. | E20 |
| 2026-12-15T09:32:27Z | dq_checks try 1 fails with 500 internalError. | E20 |
| 2026-12-15T09:35:05Z | dq_checks try 2 fails with 500 internalError. | E20 |
| 2026-12-15T09:38:18Z | dq_checks try 3 fails with 503 backendError; task reaches failed and the alert fires. | E20 |
| 2026-12-15T09:39:18Z | Cloud Composer on_failure_callback alert ALR-12150939-821 fires for shipment_marts.dq_checks. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 elevated backendError/internalError rates (provider incident from 07:51Z) caused the shipment_marts task failures.. Provider status page reports the ongoing us-central1 BigQuery incident; every failing task error is a BigQuery 503 backendError or 500 internalError from us-central1, the first failure (08:17Z) follows the incident start (07:51Z), and retries succeed intermittently as expected under a provider degradation. [E7] [E9] [E20]
- **REFUTED**: The 07:10Z composer_dags_sync (dags/ and sql/ build 4480) or commit 918d58f introduced a code/SQL defect making dq_checks fail.. The only repo change is a whitespace-only comment edit in sql/agg_delivery_kpis.sql, and the failures are BigQuery 503/500 provider errors rather than parse or logic errors; the 08:15 run completed successfully after the sync. [E11] [E15] [E12]
- **REFUTED**: Data pipeline machinery (scheduler/streaming) stalled independently, e.g. dataflow hot key or scan-stream lag, leaving data incomplete.. raw.scan_events kept arriving every hour through 09:00Z, stg_scans and fct_shipments succeeded in the 09:15 run, and the only dataflow message is a throughput warning; the failures are BigQuery query errors, not a stalled stage. [E21] [E15] [E4]
- **REFUTED**: False alarm: transient blip fully recovered by retries with no stale or lost data.. The provider incident is still ongoing, the 09:15 run's dq_checks failed permanently, publish_kpis was skipped, and ops.dq_results has no rows for that run, so the published KPI snapshot is stale. [E7] [E15] [E16]

## Confidence and gaps
Provider status page names the exact service, region and error types; all six failing BigQuery jobs carry matching 503 backendError/500 internalError from us-central1; the first failure follows the incident start; our only recent changes are a comment edit and a DAG sync, and the 08:15 run succeeded after them; source data kept flowing.

Playbooks used: gcp_service, application_code_defect, data_pipeline, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T05:39:18Z', 'limit': 25})
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > shipment_marts.dq_checks failed: 1
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > Mitigation in progress; customers may retry failed jobs.
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
- **E8** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T04:00:00Z', 'limit': 40})
  > shipment_marts.publish_kpis upstream_failed: 1
- **E9** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T04:00:00Z', 'limit': 20})
  > Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E11** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=up_for_retry
  > task_id=stg_scans | run_id=scheduled__2026-12-15T08:15:00Z | try_number=2 | state=success
  > task_id=dq_checks | run_id=scheduled__2026-12-15T08:15:00Z | try_number=1 | state=success
- **E15** (list_pipeline_runs {'start': '2026-12-15T09:10:00Z', 'limit': 20})
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > ts | task_id=publish_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=0 | state=upstream_f
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=1 | state=up_for_retry
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=success
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > task_id=fct_shipments | run_id=scheduled__2026-12-15T09:15:00Z | try_number=1 | state=success
- **E16** (query_warehouse {'sql': "SELECT 'delivery_kpis_by_hour' AS chk, CAST(kpi_hour AS VARCHAR) AS k, CAST(COUNT(*) AS VARCHAR) AS v, CAST(MAX(computed_at) AS VARCHAR) AS extra FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15 05:00:00' GROUP BY 1,2\nUNION ALL\nSELECT 'dq_results_by_run', dag_run_id, CAST(COUNT(*) AS VARCHAR), CAST(MAX(run_ts) AS VARCHAR) FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-15 05:00:00' GROUP BY 1,2\nUNION ALL\nSELECT 'fct_shipments_max', 'updated_at', CAST(COUNT(*) AS VARCHAR), CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments\nORDER BY 1,2"})
  > dq_results_by_run | scheduled__2026-12-15T08:15:00Z | 5 | 2026-12-15 08:32:38
  > delivery_kpis_by_hour | 2026-12-15 09:00:00 | 1 | 2026-12-15 09:31:23
- **E19** (list_warehouse_jobs {'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > ERROR PATTERNS:
  x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
- **E20** (search_logs {'contains': 'backendError|internalError|500|503', 'start': '2026-12-15T06:00:00Z', 'limit': 20})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Task shipment_marts.dq_checks (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E21** (query_warehouse {'sql': "SELECT 'kpis' AS src, CAST(kpi_hour AS VARCHAR) AS k, CAST(shipments AS VARCHAR) AS a, CAST(delivered AS VARCHAR) AS b, CAST(on_time_rate AS VARCHAR) AS c FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15 06:00:00'\nUNION ALL\nSELECT 'scan_events_hour', CAST(date_trunc('hour', event_ts) AS VARCHAR), CAST(COUNT(*) AS VARCHAR), CAST(COUNT(DISTINCT tracking_id) AS VARCHAR), '' FROM raw.scan_events WHERE event_ts >= TIMESTAMP '2026-12-15 06:00:00' GROUP BY 1,2\nORDER BY 1,2"})
  > scan_events_hour | 2026-12-15 09:00:00 | 92 | 92

## Usage
LLM calls: 12, input tokens: 158015, output tokens: 15144, tool calls: 25 (triage 7), wall time: 66.3s.
