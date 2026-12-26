# Approval package: Composer task failure: shipment_marts.dq_checks

*Alert ALR-12150939-821 fired 2026-12-15T09:39:18Z; investigated at 2026-12-15T09:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task dq_checks in DAG shipment_marts (run scheduled__2026-12-15T09:15:00Z) failed after 3 tries with BigQuery 500 internalError / 503 backendError in us-central1, firing the Composer on_failure alert; earlier in the same window stg_scans (08:15 run) and agg_delivery_kpis (09:15 run) also hit the same 5xx errors but succeeded on retry. |
| **Why** | Google Cloud BigQuery in us-central1 is experiencing elevated backendError and internalError rates for query jobs (provider incident declared 07:51Z, still ongoing). Our shipment_marts queries intermittently fail with 500/503 from BigQuery; the 09:15 run's dq_checks exhausted its three retries and the run failed. |
| **What to change** | Wait, no change: Do not change code: the failure is Google Cloud's ongoing BigQuery us-central1 incident (elevated backendError/internalError). Wait for the provider notice to clear, then re-run the failed shipment_marts run scheduled__2026-12-15T09:15:00Z once, and treat the 09:00 hour in ops.dq_results as a gap. **(PROPOSED, NOT APPLIED)** |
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

Do not change code: the failure is Google Cloud's ongoing BigQuery us-central1 incident (elevated backendError/internalError). Wait for the provider notice to clear, then re-run the failed shipment_marts run scheduled__2026-12-15T09:15:00Z once, and treat the 09:00 hour in ops.dq_results as a gap. [E7] [E7] [E5]

Why this fixes it: Every failed job in the window carries the provider's own error text (503 backendError / 500 internalError, location us-central1) and the provider notice is still ongoing, so the root cause is outside our repository and no edit to healthy code removes it. The DAG and SQL are unchanged since the last good run (no relevant change in the window), and the provider notice explicitly says customers may retry failed jobs. Re-running the failed run after recovery restores the missing dq_results row and republishes the KPI view; the only repair needed is that re-run, not a code change.

Component: `gcp/bigquery` (owner: vendor: Google Cloud). Urgency: today.

No file to edit: The root cause is a Google Cloud BigQuery us-central1 provider incident, not repository code; the DAG and SQL are healthy and unchanged, so there is no file to edit.

Confirm first:

- [ ] Confirm the BigQuery us-central1 incident notice is no longer ongoing before re-running.
- [ ] Confirm no repository change landed in the window that could explain the failures (the diagnosis found none).

### Steps for the engineer

1. Confirm the BigQuery us-central1 notice has cleared (get_service_health shows no ongoing incident) and that a small test query in us-central1 succeeds.
2. Re-run the failed run scheduled__2026-12-15T09:15:00Z of shipment_marts exactly once (clear the failed dq_checks task and let publish_kpis run); do not re-run earlier hours.
3. After the run succeeds, verify ops.dq_results has a new row with run_ts after 2026-12-15 08:32:38 and status PASS, and that mart.delivery_kpis_latest now serves the 09:00 kpi_hour.
4. Record the 09:00 hour as a gap in ops.dq_results if the re-run does not backfill it, and let the data-eng owner decide whether a separate backfill is warranted; do not repeat agg_delivery_kpis for missed hours, since it inserts a row stamped with CURRENT_TIMESTAMP() and would write for now, not for the missed period.
5. If the provider notice does not cover the symptom or the incident outlasts what the dashboard and eta-api consumers can bear, open a support case with the failing job ids (e.g. bqjob_202612150937_00367) and escalate to the cloud provider.

### Impact of the change

No repository change. Until the provider recovers and the 09:15 run is re-run, ops.dq_results has no row for the 09:00 hour and the On-Time Delivery dashboard and eta-api serve KPIs last published around 08:32. The cost of not acting is continued hourly failures while the incident lasts; the cost of acting too early is another failed run.

Components touched: `gcp/bigquery`, `composer/shipment_marts`, `bq/ops.dq_results`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-running the 09:15 run while the incident is still ongoing fails again and leaves the same gap. | high | Wait for the provider notice to clear and confirm a test query succeeds before re-running. |
| Re-running agg_delivery_kpis writes a row stamped with the current hour rather than the missed 09:00 hour, producing a duplicate or mis-stamped KPI row. | medium | Re-run the failed run once only, check mart.delivery_kpis for duplicate kpi_hour rows afterwards, and leave missed-hour backfill to the data-eng owner. |
| Downstream dashboard and eta-api keep serving KPIs last published around 08:32 until the re-run completes. | high | Notify consumers of the expected staleness window and re-run as soon as the provider recovers. |

### How to validate it

| Check | Expected |
|---|---|
| get_service_health for BigQuery us-central1 | no ongoing incident for us-central1 query jobs |
| SELECT MAX(run_ts), COUNT(*) FROM ops.dq_results | max run_ts later than 2026-12-15 08:32:38 and a new PASS row for the re-run |
| SELECT kpi_hour, COUNT(*) FROM mart.delivery_kpis GROUP BY 1 ORDER BY 1 DESC LIMIT 3 | one row per hour, no duplicate kpi_hour, latest hour present |
| shipment_marts run scheduled__2026-12-15T09:15:00Z task states | dq_checks success and publish_kpis success |

### Rollback

No code or config was changed, so there is nothing to revert; if the re-run writes a duplicate or mis-stamped kpi_hour row, stop further re-runs and have the data-eng owner remove only the row written by the re-run.

Roll back when: mart.delivery_kpis shows more than one row for the same kpi_hour, or ops.dq_results shows a FAIL row after the re-run.

### Alternatives not chosen

- Move the DAG or queries to another BigQuery region: The provider is actively mitigating and the outage has not yet outlasted what consumers can bear; a region move is a large change to healthy code and data.
- Increase retries or add retry logic in the DAG: Retries do not remove a provider-side 5xx root cause and would mask the incident; the provider notice already says to retry failed jobs.
- Backfill the missed 09:00 hour by re-running agg_delivery_kpis: agg_delivery_kpis stamps kpi_hour with CURRENT_TIMESTAMP(), so a repeat writes for now, not for the missed hour, and adds rows; the gap should be recorded and the backfill decided by the data-eng owner.

### Later

- Code change: Make agg_delivery_kpis idempotent for a given kpi_hour (MERGE or delete-then-insert for the target hour) so a re-run cannot create duplicate or mis-stamped rows.
- Code change: Add a check that alerts when ops.dq_results has no row for the current hour, so a missed DQ hour is detected without waiting for a task failure.
- Configuration change: Review retry/backoff settings for BigQuery tasks so a short provider blip does not fail a tier-1 run, without masking real data errors.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
Google Cloud BigQuery in us-central1 is experiencing elevated backendError and internalError rates for query jobs (provider incident declared 07:51Z, still ongoing). Our shipment_marts queries intermittently fail with 500/503 from BigQuery; the 09:15 run's dq_checks exhausted its three retries and the run failed. [E7] [E12] [E15]

**Trigger:** Google Cloud BigQuery us-central1 incident starting 2026-12-15T07:51:00Z (elevated backendError/internalError for query jobs)

**Failure observed directly:** [E7] [E12] [E12]

## Detection
A real provider-side incident (BigQuery us-central1 elevated backendError/internalError, declared 07:51Z and still ongoing) is breaking our tier-1 shipment_marts DAG: the 09:15 run's dq_checks exhausted its retries and publish_kpis was skipped, leaving the 09:00 hour unpublished to downstream consumers. This is not a self-healed blip and needs someone to re-run the failed run once the provider recovers. [E7] [E5] [E13]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The BigQuery us-central1 provider incident is still ongoing at the investigation clock, the 09:15 run's dq_checks failed after all retries and publish_kpis went upstream_failed, so ops.dq_results has no results for the 09:00 hour and the tier-1 KPI consumers were not republished. [E7] [E13] [E20]

## Impact
The 09:15 run of shipment_marts is failed: ops.dq_results has no rows for the 09:00 hour (last row 2026-12-15 08:32:38) and publish_kpis did not run, so the On-Time Delivery dashboard and eta-api are serving KPIs last published around 08:32 until the run is re-run. mart.delivery_kpis itself has one correct row per hour through 09:00 with no duplicates, and all 355 historical DQ rows are PASS, so no wrong or duplicated data was written. If unaddressed, each further hourly run will fail the same way while the provider incident lasts. [E20] [E16] [E13]

Affected components: `gcp/bigquery`, `composer/shipment_marts`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `looker/ontime-dashboard`, `cloudrun/eta-api`

Severity rationale: Tier-1 hourly DAG shipment_marts is broken for the 09:15 run: dq_checks failed and publish_kpis was skipped, so the tier-1 KPI tables consumed by looker/ontime-dashboard and cloudrun/eta-api are not refreshed for the 09:00 hour while the provider incident continues. No data corruption or duplication was found, and the trigger is an external provider incident, so SEV2 rather than SEV1. [E3] [E13] [E7]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150855-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice with no causal link to BigQuery 5xx errors. |

## Causal chain
1. Google Cloud reports elevated backendError/internalError rates for BigQuery query jobs in us-central1 starting 07:51Z, still ongoing. (2026-12-15T07:51:00Z) [E7]
2. shipment_marts BigQuery jobs begin failing with 503 backendError / 500 internalError in us-central1 (stg_scans at 08:17Z, agg_delivery_kpis at 09:24Z and 09:27Z, dq_checks at 09:32Z, 09:35Z, 09:38Z); failed jobs never start (total_slot_ms=0). (2026-12-15T08:17:02Z) [E12] [E12]
3. In the 09:15 run agg_delivery_kpis succeeds on try 3, but dq_checks fails all three tries and reaches state failed. (2026-12-15T09:38:18Z) [E13] [E5]
4. publish_kpis is marked upstream_failed, so the 09:00 hour is not published to mart.delivery_kpis_latest and ops.dq_results has no row after 08:32:38. (2026-12-15T09:38:36Z) [E13] [E20]
5. The Composer on_failure_callback fires alert ALR-12150939-821 for the failed dq_checks task. (2026-12-15T09:39:18Z) [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T07:05:00Z | Cosmetic SQL commit (one extra space in a comment line of sql/agg_delivery_kpis.sql) merged; no logic change. | E10 |
| 2026-12-15T07:10:00Z | dags/ and sql/ synced to the Composer environment bucket (build 4480). | E6 |
| 2026-12-15T07:51:00Z | Google Cloud BigQuery us-central1 incident begins: elevated backendError/internalError rates for query jobs. | E7 |
| 2026-12-15T08:17:02Z | 08:15 run: stg_scans try 1 fails with 503 backendError in us-central1; succeeds on try 2 and the run completes. | E11 |
| 2026-12-15T09:24:25Z | 09:15 run: agg_delivery_kpis try 1 fails with 503 backendError. | E15 |
| 2026-12-15T09:31:23Z | agg_delivery_kpis succeeds on try 3, so the 09:00 KPI row is written. | E13 |
| 2026-12-15T09:38:18Z | dq_checks try 3 fails with 503 backendError; task reaches state failed and publish_kpis is skipped. | E5 |
| 2026-12-15T09:39:18Z | Composer on_failure_callback fires alert ALR-12150939-821. | E1 |

## Hypotheses considered
- **SUPPORTED**: Google Cloud BigQuery us-central1 provider incident (elevated backendError/internalError) caused the shipment_marts task failures.. Provider notice matches service, region and error text; all six failed BigQuery jobs carry the same 503 backendError / 500 internalError in us-central1, and failures start after the 07:51Z notice. [E7] [E12] [E12]
- **REFUTED**: The 07:10Z DAG sync / 07:05Z SQL commit introduced a code defect that makes dq_checks fail.. The only commit is a one-character comment formatting change, and the 07:15 run after the sync succeeded end-to-end; failures are BigQuery 5xx, not query logic errors. [E10] [E11]
- **REFUTED**: Reservation prod-batch capacity or slot contention caused the failures.. Failed jobs have total_slot_ms=0 (never started) and successful jobs in the same window ran with normal durations and slot usage, so this is not saturation. [E12] [E17]
- **REFUTED**: Upstream source data quality problem made dq_checks fail.. All 355 rows in ops.dq_results have status PASS and the dq_checks task failed with a BigQuery 5xx, not a data-quality assertion. [E20] [E5]

## Confidence and gaps
Provider notice matches the exact service, region, error text and timing of every failed job, and alternative causes (code change, reservation capacity, source data) are directly refuted by the diff, slot metrics and DQ results. The only gap is that I could not read mart.delivery_kpis_latest to measure downstream staleness precisely.

Missing evidence:
- Direct read of mart.delivery_kpis_latest (table not present in the warehouse view, E19) to confirm the exact last published kpi_hour served to the dashboard and eta-api.
- Provider incident end time / recovery confirmation, since the notice is still ongoing at the investigation clock.

Playbooks used: gcp_service, application_code_defect, infra_config_change, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task dq_checks in DAG shipment_marts failed (run_id scheduled__2026-12-15T09:15:00Z).
  > "fired_at": "2026-12-15T09:39:18Z"
  > Composer task failure: shipment_marts.dq_checks
- **E3** (get_topology {'component': 'composer/shipment_marts', 'depth': 3})
  > - bq/mart.delivery_kpis (tier 1, bigquery_table)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T21:39:18Z', 'limit': 12})
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > try_number=3 | state=failed | duration_s=67 | bq_job_id=bqjob_202612150937_00367
  > error=google.api_core.exceptions: Error 503: The service is currently unavailable.
- **E6** (list_changes {'start': '2026-12-13T21:39:18Z'})
  > Synced dags/ and sql/ to Composer environment bucket (build 4480)
- **E7** (get_service_health {'start': '2026-12-14T09:39:18Z'})
  > [ONGOING] Google Cloud / BigQuery (us-central1) 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > Mitigation in progress; customers may retry failed jobs.
  > We are investigating elevated backendError and internalError rates for query jobs in us-central1.
  > 2026-12-15T07:51:00Z -\> ongoing: Elevated error rates for BigQuery jobs in us-central1
  > Elevated error rates for BigQuery jobs in us-central1
- **E10** (repo_show {'commit': '918d58f203ace58607afc4977940ab3b4b3c32e3'})
  > style(sql): format agg_delivery_kpis
  > +--  Hourly delivery KPIs consumed by the On-Time Delivery dashboard
- **E11** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T07:00:00Z', 'limit': 30})
  > try_number=1 | state=up_for_retry | duration_s=89 | bq_job_id=bqjob_202612150815_00354
  > task_id=dq_checks | run_id=scheduled__2026-12-15T07:15:00Z | try_number=1 | state=success
- **E12** (list_warehouse_jobs {'only_errors': True, 'start': '2026-12-15T07:00:00Z', 'limit': 25})
  > 6 BigQuery jobs in [2026-12-15T07:00:00Z, 2026-12-15T09:45:00Z]; durations: n/a
  > created=2026-12-15T08:15:33Z | job_id=bqjob_202612150815_00354
  > reservation=prod-batch | total_slot_ms=0 | error_result=Error 503: The service is currently unavailable.
  > x3 Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > x3 Error 500: An internal error occurred and the request could not be completed. reason: internalError
- **E13** (list_pipeline_runs {'start': '2026-12-15T09:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis upstream_failed: 1
  > task_id=dq_checks | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=failed
  > task_id=agg_delivery_kpis | run_id=scheduled__2026-12-15T09:15:00Z | try_number=3 | state=success
  > try_number=3 | state=success | duration_s=101 | bq_job_id=bqjob_202612150929_00364
- **E15** (search_logs {'contains': 'backendError|internalError|503|500', 'start': '2026-12-15T07:45:00Z', 'limit': 20})
  > Task shipment_marts.dq_checks (try 3/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.stg_scans (try 1/3) failed: Error 503: The service is currently unavailable. reason: backendError, location: us-central1
  > Task shipment_marts.agg_delivery_kpis (try 1/3) failed: Error 503: The service is currently unavailable.
- **E16** (query_warehouse {'sql': "SELECT 'delivery_kpis' AS t, kpi_hour AS hour, COUNT(*) AS rows FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15 04:00:00' GROUP BY 1,2 ORDER BY 2"})
  > delivery_kpis | 2026-12-15 09:00:00 | 1
- **E17** (list_warehouse_jobs {'start': '2026-12-15T07:45:00Z', 'limit': 25})
  > 15 BigQuery jobs in [2026-12-15T07:45:00Z, 2026-12-15T09:45:00Z]; durations: median=126s max=334s
- **E20** (query_warehouse {'sql': 'SUMMARIZE ops.dq_results'})
  > 2026-12-12 10:30:17 | 2026-12-15 08:32:38
  > status | VARCHAR | PASS | PASS | 1

## Usage
LLM calls: 11, input tokens: 155454, output tokens: 11306, tool calls: 26 (triage 7), wall time: 47.0s.
