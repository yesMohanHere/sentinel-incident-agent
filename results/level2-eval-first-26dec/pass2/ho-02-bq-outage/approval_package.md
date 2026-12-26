# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in DAG shipment_marts (run scheduled__2026-12-15T09:15:00Z) failed after all 3 tries with BigQuery 503 backendError / 500 internalError in us-central1; the same 5xx errors also hit stg_scans (08:15 run, recovered on retry) and agg_delivery_kpis (09:15 run, recovered on try 3), and publish_kpis ended upstream_failed. |
| **Why** | Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident opened 07:51Z, still ongoing). Every failed shipment_marts task is a BigQuery query job that returned 503/500 with total_slot_ms=0, so the DAG's retries were exhausted on dq_checks. |
| **What to change** | Wait, no change: Do not change code: the shipment_marts failures are BigQuery us-central1 503/500 errors from an open Google Cloud incident. Wait for the notice to clear, then clear only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z so the 09:00 hour gets its DQ rows. **(PROPOSED, NOT APPLIED)** |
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

Do not change code: the shipment_marts failures are BigQuery us-central1 503/500 errors from an open Google Cloud incident. Wait for the notice to clear, then clear only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z so the 09:00 hour gets its DQ rows. [E7] [E11] [E19]

Why this fixes it: Every failed task is a BigQuery query job that returned 503 backendError or 500 internalError in us-central1 with total_slot_ms=0, i.e. the query never started, and the provider notice opened at 07:51Z is still ongoing with mitigation in progress and an explicit invitation to retry failed jobs. The only recent repository change is a comment-only whitespace edit to sql/agg_delivery_kpis.sql, and sql/dq_checks.sql is unchanged since the initial import, so no code, config or permission change removes the cause. The remaining damage is that ops.dq_results has no 09:00 entry while mart.delivery_kpis already holds the 09:00 row; re-running only the DQ gate and the view task after recovery closes that gap without touching the healthy upstream tasks.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: The root cause is an ongoing Google Cloud BigQuery us-central1 incident, not repository code. The only recent commit is a comment-only whitespace change to sql/agg_delivery_kpis.sql and sql/dq_checks.sql is unchanged since the initial import, so there is no file to edit; the repair is a targeted re-run of the failed tasks once the provider recovers.

Confirm first:

- [ ] The BigQuery us-central1 notice is resolved or 503/500 error rates for query jobs have stopped.
- [ ] mart.delivery_kpis holds exactly one row for kpi_hour 2026-12-15 09:00:00 and ops.dq_results has no row after 2026-12-15 08:32:38.
- [ ] The engineer clears only dq_checks and publish_kpis for run scheduled__2026-12-15T09:15:00Z, not the whole run.

### Steps for the engineer

1. Confirm the BigQuery us-central1 notice is resolved, or that 503 backendError / 500 internalError rates for query jobs have stopped; do not edit code while it is open.
2. Confirm mart.delivery_kpis currently holds exactly one row for kpi_hour 2026-12-15 09:00:00 and that ops.dq_results has no row after 2026-12-15 08:32:38.
3. In Composer, clear only the dq_checks task instance (and the downstream publish_kpis instance) for run scheduled__2026-12-15T09:15:00Z; leave stg_scans, fct_shipments and agg_delivery_kpis in success.
4. Do not clear and re-run the whole run: sql/agg_delivery_kpis.sql is an INSERT INTO mart.delivery_kpis keyed on TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), HOUR) with no dedupe, so a full re-run would add a second row for the current hour and delivery_kpis_latest would break the tie arbitrarily.
5. After the cleared tasks succeed, verify ops.dq_results gained 5 rows with a fresh run_ts and that mart.delivery_kpis still has exactly one 09:00 row.
6. If the incident outlasts what eta-api and the On-Time Delivery dashboard can bear, or the notice stops covering the symptom, open a support case citing the failing job ids bqjob_202612150815_00354, bqjob_202612150923_00362 and bqjob_202612150926_00363.

### Impact of the change

No code, config or data is edited. Once the provider recovers, the 09:00 hour regains its 5 ops.dq_results rows and publish_kpis is marked success, so the KPI snapshot is validated again. Until then the 09:00 row in mart.delivery_kpis stays published without a DQ gate and further hourly runs may fail, leaving delivery_kpis_latest stale at 09:00.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Clearing the whole scheduled__2026-12-15T09:15:00Z run instead of only dq_checks and publish_kpis re-executes the INSERT INTO mart.delivery_kpis and writes a duplicate row for the current hour. | medium | Clear only the dq_checks and publish_kpis task instances; leave stg_scans, fct_shipments and agg_delivery_kpis in success. |
| The BigQuery incident continues or recurs, so the cleared dq_checks fails again on 503/500 and ops.dq_results still has no 09:00 entry. | medium | Wait for the notice to clear before clearing the task; if it fails again on a 5xx, wait and retry rather than editing code. |
| The re-run DQ rows come back failing on real data rather than on a 503, meaning the already-published 09:00 KPI row is genuinely invalid. | low | Stop and escalate to #data-oncall; do not delete or patch the 09:00 row in mart.delivery_kpis on your own judgement. |
| If the 10:15 run also fails at agg_delivery_kpis, no 10:00 row is written and consumers keep seeing the 09:00 snapshot. | medium | Accept the stale-but-correct snapshot while the incident is open and tell dashboard consumers; escalate if the outage outlasts what they can bear. |

### How to validate it

| Check | Expected |
|---|---|
| Before clearing: SELECT COUNT(*) FROM mart.delivery_kpis WHERE kpi_hour = '2026-12-15 09:00:00' | 1 |
| Before clearing: SELECT MAX(run_ts) FROM ops.dq_results | 2026-12-15 08:32:38, with no later row |
| After the cleared tasks succeed: SELECT COUNT(*) FROM ops.dq_results WHERE run_ts > '2026-12-15 08:32:38' | 5 rows with a fresh run_ts |
| After the cleared tasks succeed: SELECT COUNT(*) FROM mart.delivery_kpis WHERE kpi_hour = '2026-12-15 09:00:00' | still 1 (no duplicate hour inserted) |
| Composer task state for run scheduled__2026-12-15T09:15:00Z | dq_checks success and publish_kpis success |

### Rollback

Nothing is edited, so there is nothing to revert; if the re-run produces failing DQ rows or a duplicate 09:00 row, stop, leave the data as is and escalate to #data-oncall rather than deleting rows.

Roll back when: The cleared dq_checks returns failing DQ rows on real data, or mart.delivery_kpis shows more than one row for kpi_hour 2026-12-15 09:00:00.

### Alternatives not chosen

- Change the DAG retries, retry_delay or location to work around the 503s.: The queries never started (total_slot_ms=0) because of a provider incident; raising retries or moving region does not fix wrong or missing data and the notice says failed jobs may simply be retried.
- Clear and re-run the whole scheduled__2026-12-15T09:15:00Z run.: agg_delivery_kpis is an INSERT keyed on the current hour with no dedupe, so a full re-run would duplicate the current hour in mart.delivery_kpis and make delivery_kpis_latest ambiguous.
- Delete the 09:00 row from mart.delivery_kpis until DQ passes.: Destructive and unnecessary: the row was computed by a task that succeeded, and the gap is the missing DQ entry, which the targeted re-run fills.

### Later

- Code change: publish_kpis only creates mart.delivery_kpis_latest as a live view over mart.delivery_kpis, so it does not gate exposure: the 09:00 row was visible to eta-api and Looker before dq_checks ran. If the DQ gate is meant to block publication, make the view filter on ops.dq_results or publish via a copy step after DQ passes.
- Code change: Make agg_delivery_kpis idempotent per hour (MERGE on kpi_hour, or delete-then-insert for the hour) so a task re-run cannot duplicate an hour in mart.delivery_kpis.
- Code change: sql/dq_checks.sql at HEAD contains only comments yet ops.dq_results receives 5 rows per hour; locate the DQ logic that actually executes and bring it under version control, and add an alert on missing ops.dq_results rows or a stale delivery_kpis_latest rather than only on task failure.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.risks[3].risk: 10:15; recommendation.risks[3].risk: 10:00

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError/internalError rates for query jobs (provider incident opened 07:51Z, still ongoing). Every failed shipment_marts task is a BigQuery query job that returned 503/500 with total_slot_ms=0, so the DAG's retries were exhausted on dq_checks. [E7] [E11] [E15]

**Trigger:** Google Cloud BigQuery us-central1 incident: elevated error rates for BigQuery jobs, opened 2026-12-15T07:51:00Z

**Failure observed directly:** [E7] [E11] [E11]

## Detection
The alerting failure is a genuine, still-unresolved break of the tier-1 shipment_marts pipeline caused by an ongoing provider incident; the failed run was not made good and the 09:00 KPI row was published without its data-quality gate, so someone must act (re-run the 09:15 run once BigQuery recovers). [E7] [E5] [E13]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 incident is still open at the investigation clock, the 09:15 shipment_marts run is failed with publish_kpis upstream_failed, and ops.dq_results has no entry after 08:32:38Z while mart.delivery_kpis already holds the 09:00 row, so the 09:00 KPI snapshot is published without the DQ gate having run. [E7] [E5] [E19]

## Impact
The 09:15 shipment_marts run is failed: ops.dq_results has no rows after 08:32:38Z, so the 09:00 KPI row already present in mart.delivery_kpis (and exposed via mart.delivery_kpis_latest to eta-api and the On-Time Delivery dashboard) was published without the data-quality gate. Earlier hours (05:00-08:00) completed with DQ results. If the BigQuery incident continues, subsequent hourly runs will also fail and the KPI snapshot will go stale. [E19] [E13] [E16]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 hourly pipeline shipment_marts is broken for the 09:15 run: dq_checks failed and publish_kpis was skipped, so the tier-1 mart.delivery_kpis snapshot for 09:00 is served to eta-api and the On-Time Delivery dashboard without its DQ gate having run; the provider incident is still ongoing, so the next hourly runs are at risk. No evidence of wrong customer-facing values, so SEV2 rather than SEV1. [E3] [E5] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 housekeeping item with no causal link to BigQuery 5xx errors in shipment_marts. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z (2026-12-15T07:51:00Z) [E7]
2. shipment_marts BigQuery query jobs start failing with 503/500 and total_slot_ms=0 (stg_scans 08:15 run, then agg_delivery_kpis and dq_checks in the 09:15 run) (2026-12-15T08:17:02Z) [E11] [E15]
3. dq_checks exhausts its 3 tries on 500/503 errors and is marked failed, firing the Composer on_failure_callback alert (2026-12-15T09:38:18Z) [E15] [E1]
4. publish_kpis is skipped as upstream_failed, so ops.dq_results has no 09:00 entry while mart.delivery_kpis already holds the 09:00 row (2026-12-15T09:38:18Z) [E12] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:51:00Z | Google Cloud opens a BigQuery us-central1 incident for elevated backendError/internalError on query jobs | E7 |
| 2026-12-15T08:17:02Z | stg_scans try 1 of the 08:15 run fails with BigQuery 503 backendError; try 2 succeeds at 08:22:48Z | E15 |
| 2026-12-15T09:24:25Z | agg_delivery_kpis try 1 of the 09:15 run fails with 503 backendError | E15 |
| 2026-12-15T09:27:23Z | agg_delivery_kpis try 2 fails with 500 internalError | E15 |
| 2026-12-15T09:32:27Z | dq_checks try 1 fails with 500 internalError | E15 |
| 2026-12-15T09:38:18Z | dq_checks try 3 fails with 503 backendError; task marked failed and the alert fires | E15 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback alert ALR-12150939-821 fires for shipment_marts.dq_checks | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 degradation (backendError/internalError) causes the shipment_marts task failures. Provider incident opened 07:51Z overlaps the first failure at 08:17Z; all six failed BigQuery jobs are sa-composer query jobs in us-central1 returning 503/500 with total_slot_ms=0, and the same errors hit three different tasks. [E7] [E11] [E15]
- **REFUTED**: The 07:10 Composer DAG sync (build 4480, commit 918d58f) introduced a code/SQL defect that makes dq_checks fail. The only commit in the window is a comment-whitespace change to sql/agg_delivery_kpis.sql, which cannot produce BigQuery 503/500 errors; the 07:15 run after the sync succeeded end-to-end. [E10] [E12]
- **REFUTED**: A source data-quality problem makes dq_checks fail legitimately. dq_checks never evaluated any data: its BigQuery jobs failed at the API layer with 503/500 and total_slot_ms=0, and ops.dq_results shows no failed check rows, only the absence of the 09:00 run. [E11] [E19]

## Confidence and gaps
Provider status page, BigQuery job error records and Composer task logs all agree on the same 503/500 backendError/internalError in us-central1, the only recent change is a comment-only SQL edit, and the failure mechanism (query jobs erroring with zero slot time) is directly observed. Residual uncertainty is only about how far the unvalidated 09:00 KPI row has propagated to eta-api/Looker.

Missing evidence:
- No direct query of eta-api or Looker access logs to confirm whether the 09:00 KPI row was actually served to consumers before the DQ gate ran.

Playbooks used: gcp_service, application_code_defect, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > type: composer_dag
  tier: 1
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > shipment_marts.dq_checks failed: 1
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > Elevated error rates for BigQuery jobs in us-central1
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > Mitigation in progress; customers may retry failed jobs.
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
- **E10** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E11** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T06:00:00Z', 'limit': 20})
  > total_slot_ms=0 | error_result=Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > 6 BigQuery jobs in [2026-12-15T06:00:00Z, 2026-12-15T09:45:00Z]
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354
  > Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > label=dq_checks | destination=ops.dq_results | reservation=prod-batch | total_slot_ms=0
- **E12** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > shipment_marts.publish_kpis upstream_failed: 1
  > task_id=dq_checks | run_id=scheduled__2026-12-15T07:15:00Z | try_number=1 | state=success
- **E13** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, MAX(kpi_hour) AS max_hour, COUNT(*) AS n FROM mart.delivery_kpis UNION ALL SELECT 'dq_results', MAX(run_ts), COUNT(*) FROM ops.dq_results"})
  > delivery_kpis | 2026-12-15 09:00:00 | 109
- **E15** (search_logs {'severity_min': 'ERROR', 'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T06:00:00Z', 'limit': 30})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 2/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
  > Task shipment_marts.dq_checks (try 1/3) failed: Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E16** (repo_read_file {'path': 'sql/publish_kpis.sql'})
  > CREATE OR REPLACE VIEW mart.delivery_kpis_latest AS
- **E19** (query_warehouse {'sql': "SELECT 'kpis' AS src, CAST(kpi_hour AS VARCHAR) AS bucket, COUNT(*) AS n FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-15 05:00:00' GROUP BY 1,2 UNION ALL SELECT 'dq', CAST(CAST(run_ts AS TIMESTAMP) AS VARCHAR), COUNT(*) FROM ops.dq_results WHERE run_ts >= '2026-12-15 05:00:00' GROUP BY 1,2 ORDER BY 1,2"})
  > dq | 2026-12-15 08:32:38 | 5
  > kpis | 2026-12-15 09:00:00 | 1

## Usage
LLM calls: 13, input tokens: 165966, output tokens: 16138, tool calls: 24 (triage 7), wall time: 69.7s.
