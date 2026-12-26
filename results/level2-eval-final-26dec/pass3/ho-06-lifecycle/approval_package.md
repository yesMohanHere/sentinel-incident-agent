# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Cloud Composer task partner_manifest_load.load_manifest failed after 3 retries with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv, firing ALR-12160212-034 at 02:12:44Z; the 2026-12-16 manifest was never loaded into raw.customs_manifest. |
| **Why** | The terraform apply at 2026-12-15T20:20Z (DPO-77 data minimisation) set the lifecycle_rule condition.age on gs://nw-partner-drops from 30 to 0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv at 02:00:56Z, six seconds after the existence sensor passed and before load_manifest started, producing the 404 on all three tries. |
| **What to change** | Infrastructure change: Revert the partner_drops lifecycle rule in terraform/storage.tf from age = 0 back to age = 30 (the value that worked until the DPO-77 apply), apply it, then have the partner re-drop manifest_20261216.csv and re-run the 2026-12-16 load once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Revert the partner_drops lifecycle rule in terraform/storage.tf from age = 0 back to age = 30 (the value that worked until the DPO-77 apply), apply it, then have the partner re-drop manifest_20261216.csv and re-run the 2026-12-16 load once. [E6] [E11] [E24]

Why this fixes it: The 404s are not a partner or DAG defect: the terraform apply at 2026-12-15T20:20Z set the bucket's lifecycle condition.age from 30 to 0, so GCS Object Lifecycle Management deleted manifest_20261216.csv at 02:00:56Z, six seconds after the existence sensor passed and before load_manifest started. Restoring age = 30 in the file that manages the bucket removes the cause and keeps the DPO-77 retention goal (objects still expire after 30 days, which is far longer than the ~1 day the loader needs); the deleted object itself cannot be recovered from GCS, so the partner must re-deliver it.

Component: `gcs/nw-partner-drops` (owner: partner-integrations). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/terraform/storage.tf
+++ b/terraform/storage.tf
@@ -3,7 +3,7 @@
   name     = "nw-partner-drops"
   location = "US-CENTRAL1"
   lifecycle_rule {
-    condition { age = 0 }
+    condition { age = 30 }
     action    { type = "Delete" }
   }
 }
````

- `terraform/storage.tf`: Restore the retention age that was in place before the DPO-77 apply. age = 0 deletes objects at the next lifecycle sweep, which is what removed the manifest before the load could read it; age = 30 still satisfies the data-minimisation goal while leaving the file available for the daily load.

Confirm first:

- [ ] Confirm with the DPO-77 owner that a 30-day retention on nw-partner-drops is acceptable (or agree the smallest age that exceeds the load window).
- [ ] Confirm the partner can re-deliver customs/manifest_20261216.csv and that no other manifest date is missing from raw.customs_manifest (last loaded date is 2026-12-15).
- [ ] Confirm the shipment_marts DAG can be re-run for the affected dates without duplicating rows in mart.fct_shipments (it is a CREATE OR REPLACE table build).

### Steps for the engineer

1. Review the one-line change in terraform/storage.tf and confirm with the DPO-77 owner that 30 days still meets the data-minimisation requirement (the loader only needs the object for about a day).
2. Run terraform plan for google_storage_bucket.partner_drops and confirm the only diff is lifecycle_rule condition.age 0 -> 30, then apply it; verify with a bucket describe that the rule now shows age 30.
3. Ask the partner contact (see INC-2304) to re-drop customs/manifest_20261216.csv into gs://nw-partner-drops; confirm the object exists and is not deleted by the next lifecycle sweep.
4. Trigger exactly one run of partner_manifest_load for the 2026-12-16 logical date (the DAG uses WRITE_APPEND, so a second run would duplicate the day's rows). Do not re-run the 2026-12-07..2026-12-15 dates: those manifests were already loaded into raw.customs_manifest and their source objects are gone.
5. After the load succeeds, re-run the shipment_marts DAG once so mart.fct_shipments is rebuilt with hs_code populated for the affected shipments; confirm mart.delivery_kpis is republished from the corrected mart.
6. Record the 2026-12-16 gap as closed and note that no other manifest date is missing from raw.customs_manifest (last loaded date was 2026-12-15).

### Impact of the change

Restoring age = 30 stops GCS from deleting freshly delivered manifests, so the daily partner_manifest_load can read the file and raw.customs_manifest regains its 2026-12-16 partition; mart.fct_shipments then gets hs_code for the ~824 shipments first scanned 2026-12-15 and the 49 from 2026-12-16. Without the change every future manifest is deleted within seconds of arrival and the customs attributes stay null while mart.delivery_kpis keeps publishing, so the degradation remains silent.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The partner re-drops the file but the lifecycle sweep deletes it again before the load runs, if the terraform apply has not landed first. | medium | Apply the terraform change and verify the bucket shows age 30 before asking for the re-drop; check the object still exists immediately before triggering the run. |
| Re-running partner_manifest_load more than once for 2026-12-16 duplicates rows in raw.customs_manifest because the operator uses WRITE_APPEND. | medium | Trigger exactly one run for the 2026-12-16 logical date; if a duplicate load happens, delete only the duplicated 2026-12-16 rows by manifest_date after confirming the count against the file. |
| The re-dropped file differs from the original (partner re-exports with changed rows), so the day's customs attributes do not match what was delivered at 01:28:44Z. | low | Ask the partner to re-send the same file and compare row count (~730-760 expected) and tracking_id range against the 2026-12-15 partition before accepting the load. |
| Reverting to age 30 is seen as undoing the DPO-77 data-minimisation commitment. | low | Confirm with the DPO-77 owner that 30 days satisfies the requirement; if a shorter retention is mandatory, pick the smallest age that still exceeds the load window (e.g. 2-7 days) rather than 0. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan / bucket describe on nw-partner-drops after apply | lifecycle_rule condition.age = 30, no other diff on the bucket |
| SELECT manifest_date, COUNT(*) FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 3 | a 2026-12-16 partition with roughly 730-760 rows, matching the 2026-12-15 count of 760 |
| SELECT COUNT(*) AS n, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS nulls FROM mart.fct_shipments WHERE CAST(first_scan_ts AS DATE) IN ('2026-12-15','2026-12-16') | hs_code nulls drop from 824/846 and 49/49 to the baseline of roughly 115-136 per day |
| partner_manifest_load task instances for run scheduled__2026-12-16T02:00:00Z after the manual run | load_manifest state=success, no 404 Not found for manifest_20261216.csv |
| list_storage_objects prefix customs/manifest_20261216 | object present and not marked DELETED by GCS Object Lifecycle Management |

### Rollback

Revert the terraform/storage.tf edit back to the previous value and apply, or set the age to the smallest value the DPO-77 owner accepts that is still longer than the load window; the change is a single bucket attribute and is reversible by re-apply.

Roll back when: If the DPO-77 owner states 30 days is not acceptable, or if after the apply the bucket shows an unexpected lifecycle rule or objects are still being deleted before the load runs.

### Alternatives not chosen

- Re-run the failed DAG without changing the lifecycle rule: The source object was permanently deleted by lifecycle management, so a re-run fails with the same 404 and every future manifest would be deleted again.
- Ask the partner to re-drop the file and load it while leaving age = 0: The file would be deleted at the next lifecycle sweep before or during the load, so the fix would not hold.
- Set age to 1 day instead of 30: It still risks deleting the object between delivery and the 02:00Z load window; 30 is the value known to work and still meets the retention goal.

### Later

- Code change: Add a guard so a lifecycle rule with age = 0 on a bucket that feeds a daily loader fails plan/CI, or require DPO review for age < 2 on nw-partner-drops.
- Code change: Add a DQ check that raw.customs_manifest has a partition for the current manifest_date and that mart.fct_shipments hs_code null rate stays near baseline, so this degradation is not silent.
- Configuration change: Consider a lifecycle rule scoped to a prefix or a noncurrent-version rule instead of a whole-bucket age, so retention can be tightened without deleting objects still awaiting load.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: dags/partner_manifest_load.py adds rows each time it runs; sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.risks[2].mitigation: 730; recommendation.validation[1].expected: 730

## Root cause
The terraform apply at 2026-12-15T20:20Z (DPO-77 data minimisation) set the lifecycle_rule condition.age on gs://nw-partner-drops from 30 to 0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv at 02:00:56Z, six seconds after the existence sensor passed and before load_manifest started, producing the 404 on all three tries. [E6] [E11] [E20]

**Trigger:** terraform apply on gcs/nw-partner-drops by platform-infra-ci: lifecycle_rule condition.age 30 -> 0 (commit message 'storage: data minimisation for partner drops (DPO-77)')

**Failure observed directly:** [E11] [E11] [E6]

## Detection
A tier-2 ingestion DAG failed permanently, the source object was irreversibly deleted by our own lifecycle rule, and the missing manifest has already propagated as null hs_code values into the tier-1 mart.fct_shipments; someone must fix the rule and have the partner re-drop the file. [E5] [E6] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 manifest was deleted by lifecycle management before it could be loaded, the DAG run failed all three tries and was not made good, and raw.customs_manifest still has no 2026-12-16 partition while mart.fct_shipments carries null hs_code for the affected shipments. [E11] [E14] [E18]

## Impact
raw.customs_manifest has no 2026-12-16 partition (last loaded date 2026-12-15, 760 rows; ~730-760 rows/day expected), so the day's customs manifest is absent. mart.fct_shipments shows hs_code NULL for 824 of 846 shipments first scanned 2026-12-15 and 49 of 49 for 2026-12-16 (baseline ~115-136/day), i.e. customs attributes are missing for those shipments. mart.delivery_kpis continues to publish (on_time_rate 0.8953 at 02:00Z vs 0.8966 baseline), so the degradation is silent. The source object was permanently deleted, so a DAG re-run cannot recover it: the partner must re-drop manifest_20261216.csv after the lifecycle rule is corrected. [E14] [E18] [E11]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: A tier-2 ingestion DAG is broken with no automatic recovery and the missing manifest has already degraded tier-1 mart.fct_shipments (hs_code null for 824 of 846 shipments scanned 2026-12-15 vs ~115-136/day baseline); mart.delivery_kpis still publishes so external impact is limited, but the data is wrong until the file is re-delivered. [E3] [E18] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewal) on a downstream Cloud Run service; no causal link to the GCS lifecycle deletion and no service degradation observed. |

## Causal chain
1. Terraform apply on gs://nw-partner-drops changes the lifecycle rule condition.age from 30 to 0 (DPO-77 data minimisation). (2026-12-15T20:20:00Z) [E6] [E6]
2. GCS Object Lifecycle Management deletes all objects under customs/ (manifests 20261207-20261215) at the next lifecycle sweep. (2026-12-15T21:00:00Z) [E8]
3. The partner delivers customs/manifest_20261216.csv on time at 01:28:44Z; the wait_for_manifest sensor succeeds at 02:00:50Z. (2026-12-16T01:28:44Z) [E11] [E10]
4. With age 0, lifecycle management deletes manifest_20261216.csv at 02:00:56Z, before load_manifest starts at 02:01:00Z. (2026-12-16T02:00:56Z) [E11] [E10]
5. load_manifest fails 3/3 with 404 Not found for the deleted URI and the on_failure_callback fires ALR-12160212-034. (2026-12-16T02:11:44Z) [E4] [E1]
6. raw.customs_manifest has no 2026-12-16 partition and mart.fct_shipments shows hs_code null for the affected shipments. (2026-12-16T02:23:49Z) [E14] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:20:00Z | terraform apply on gcs/nw-partner-drops sets lifecycle_rule condition.age 30 -> 0 (DPO-77) | E6 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes manifests 20261207-20261215 under customs/ | E8 |
| 2026-12-16T01:28:44Z | partner delivers customs/manifest_20261216.csv (46328B) | E11 |
| 2026-12-16T02:00:50Z | wait_for_manifest sensor succeeds | E10 |
| 2026-12-16T02:00:56Z | lifecycle management deletes manifest_20261216.csv | E11 |
| 2026-12-16T02:01:08Z | load_manifest try 1 fails with 404 Not found | E4 |
| 2026-12-16T02:11:44Z | load_manifest try 3 fails; task reaches state failed | E5 |
| 2026-12-16T02:12:44Z | ALR-12160212-034 fires from the Composer on_failure_callback | E1 |

## Hypotheses considered
- **SUPPORTED**: The terraform apply at 2026-12-15T20:20Z set the lifecycle_rule condition.age on gs://nw-partner-drops to 0, so lifecycle management deleted manifest_20261216.csv before load_manifest ran, causing the 404.. The apply record shows age 30 -> 0; the object listing shows the file was created at 01:28:44Z and deleted by GCS Object Lifecycle Management at 02:00:56Z, six seconds after the sensor succeeded and before the load started; the DAG then failed 3/3 with notFound. [E6] [E11] [E10]
- **REFUTED**: The partner never delivered manifest_20261216.csv (late or missing drop).. The object listing shows the file was delivered at 2026-12-16T01:28:44Z with a normal size and preview, and the existence sensor succeeded at 02:00:50Z. [E11] [E10]
- **REFUTED**: A permission or connectivity problem on the bucket surfaced as a 404.. No IAM change on the bucket appears in the change list, the error is a genuine notFound, and the sensor read the same object successfully seconds earlier. [E4] [E6]
- **REFUTED**: The DAG or contract expects a different object name or path than the partner delivers.. The DAG template customs/manifest_{{ ds_nodash }}.csv matches the delivered object name exactly, and the sensor found it. [E9] [E11]

## Confidence and gaps
The apply record, the object deletion timestamp, the sensor success and the 404 failures line up to the second, and the warehouse shows the missing partition and null hs_code propagation. The only unread item is the current terraform/storage.tf content, which does not change the causal chain.

Missing evidence:
- Current content of terraform/storage.tf at HEAD (only the grep hit on lifecycle_rule was retrieved) to confirm the age 0 rule is still in place and needs reverting.
- The SQL of mart.fct_shipments to confirm the exact join key linking manifest_date to first_scan_ts behind the hs_code null spike.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 730

Playbooks used: infra_config_change, data_quality_source, auth_permissions_connectivity, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - bq/raw.customs_manifest (tier 2, bigquery_table)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > try_number=3 | state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > lifecycle_rule condition.age 30 -\> 0
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
  > storage: data minimisation for partner drops (DPO-77)
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E9** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > object="customs/manifest_{{ ds_nodash }}.csv"
- **E10** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': '2026-12-15T12:00:00Z', 'limit': 30})
  > task_id=load_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
  > start=2026-12-16T02:00:20Z | end=2026-12-16T02:00:50Z | dag_id=partner_manifest_load | task_id=wait_for_manifest
  > task_id=wait_for_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success
  > start=2026-12-16T02:01:00Z | end=2026-12-16T02:01:08Z | dag_id=partner_manifest_load | task_id=load_manifest
- **E11** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
- **E14** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E18** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS n, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs, MAX(updated_at) AS max_upd FROM mart.fct_shipments WHERE first_scan_ts >= TIMESTAMP '2026-12-12 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 | 846 | 824 | 2026-12-16 02:23:49
- **E19** (query_warehouse {'sql': 'SELECT kpi_hour, shipments, delivered, on_time_rate, computed_at FROM mart.delivery_kpis ORDER BY kpi_hour DESC LIMIT 8'})
  > 2026-12-16 02:00:00 | 3497 | 2301 | 0.8953 | 2026-12-16 02:25:54
- **E20** (repo_grep {'pattern': 'partner_drops|lifecycle_rule|DPO-77'})
  > HEAD:terraform/storage.tf:5:  lifecycle_rule {
- **E24** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > -    condition { age = 30 }
+    condition { age = 0 }

## Usage
LLM calls: 14, input tokens: 190280, output tokens: 13151, tool calls: 26 (triage 7), wall time: 55.8s.
