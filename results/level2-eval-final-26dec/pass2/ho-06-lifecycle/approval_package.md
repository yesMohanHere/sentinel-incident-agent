# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The daily partner_manifest_load DAG failed: load_manifest retried three times and failed with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv, firing the Composer task-failure alert ALR-12160212-034. |
| **Why** | The terraform change for DPO-77 set the nw-partner-drops bucket lifecycle rule from age=30 to age=0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv seconds after the existence sensor passed and before the load task read it, producing the 404 and the failed run. |
| **What to change** | Infrastructure change: Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 7 so delivered manifests survive the 02:00 load, then have the partner re-deliver manifest_20261216.csv and re-run the failed load_manifest task once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 7 so delivered manifests survive the 02:00 load, then have the partner re-deliver manifest_20261216.csv and re-run the failed load_manifest task once. [E16] [E10] [E4]

Why this fixes it: The age = 0 rule made every object immediately eligible for deletion, so GCS Object Lifecycle Management removed manifest_20261216.csv seconds after the existence sensor passed and before load_manifest read it, producing the 404 and the failed run. Restoring a positive age in the file that manages the bucket removes the cause and survives the next terraform apply; the DPO-77 goal (data minimisation) is kept because retention drops from 30 days to 7. The already-deleted object cannot be restored, so the day's file must come from the partner and the failed load repeated once.

Component: `gcs/nw-partner-drops` (owner: partner-integrations). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/terraform/storage.tf
+++ b/terraform/storage.tf
@@ -3,7 +3,7 @@
   name     = "nw-partner-drops"
   location = "US-CENTRAL1"
   lifecycle_rule {
-    condition { age = 0 }
+    condition { age = 7 }
     action    { type = "Delete" }
   }
 }
````

- `terraform/storage.tf`: Restore a positive retention age on the partner_drops bucket so a delivered manifest is not deleted before the 02:00 load reads it. 7 days keeps the DPO-77 minimisation goal (down from 30) while leaving a re-run window for late or failed loads; the exact number is a DPO decision and must be at least 2 days.

Confirm first:

- [ ] Confirm the DPO owner accepts age = 7 (or names a value of at least 2 days) for nw-partner-drops.
- [ ] Confirm the partner can re-deliver customs/manifest_20261216.csv to the same path.
- [ ] Confirm raw.customs_manifest still has no manifest_date = '2026-12-16' rows before re-running load_manifest.

### Steps for the engineer

1. Confirm with the DPO owner that 7 days satisfies DPO-77 (minimum viable is 2 days; age = 0 is never viable) and that no other prefix in nw-partner-drops needs longer retention.
2. Open a change against terraform/storage.tf setting condition { age = 7 } on google_storage_bucket.partner_drops; review terraform plan and confirm it shows only the lifecycle age change on that bucket.
3. Apply through the normal pipeline (platform-infra-ci) and confirm the bucket lifecycle rule now reports age = 7 before the next nightly drop.
4. Ask the partner (contact in INC-2304) to re-deliver customs/manifest_20261216.csv to the same path; lifecycle deletion is permanent so the object cannot be restored from GCS.
5. Once the file is present, confirm raw.customs_manifest has no manifest_date = '2026-12-16' rows, then clear and re-run only the failed load_manifest task instance of run_id scheduled__2026-12-16T02:00:00Z. Do not re-run the DAG before the file is back and do not repeat the load: it uses WRITE_APPEND.
6. Verify the loaded row count for 2026-12-16 matches the data rows in the re-delivered file, then let the next hourly shipment_marts run rebuild mart.fct_shipments (CREATE OR REPLACE over 96 hours) and check 2026-12-16 is no longer at 49 rows.

### Impact of the change

The bucket keeps delivered manifests for 7 days instead of deleting them immediately, so the nightly partner_manifest_load can read the file and the 2026-12-16 partition can be loaded. Without the change the next drop is deleted again and every following day fails the same way; with it, only 2026-12-16 needs the partner re-delivery and one re-run.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The re-delivered manifest is incomplete or wrong and the append load writes bad rows into raw.customs_manifest for 2026-12-16. | low | Compare the re-delivered file's row count and header against the contract before running load_manifest; if it is wrong, do not run the load and have the partner re-send. |
| load_manifest is run more than once and duplicates 2026-12-16 rows because it uses WRITE_APPEND. | medium | Check raw.customs_manifest has zero manifest_date = '2026-12-16' rows before clearing the task, and run the task exactly once. |
| The DPO rejects age = 7 as insufficient minimisation and the rule is set back to 0. | low | Agree the value with the DPO before applying; if a shorter period is required, use the smallest value that still exceeds the load window (at least 2 days), never 0. |
| The partner cannot re-deliver 2026-12-16, leaving that day permanently missing from raw.customs_manifest and the marts. | medium | Escalate to the partner contact from INC-2304 and record 2026-12-16 as a known gap in mart.fct_shipments and mart.delivery_kpis if the file is not supplied. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan / bucket lifecycle rule after apply | Only google_storage_bucket.partner_drops lifecycle condition age changes to 7; no other resource changes. |
| list objects under gs://nw-partner-drops/customs/ after the next nightly drop (around 02:30Z on 2026-12-17) | manifest_20261217.csv is still present and not marked DELETED by GCS Object Lifecycle Management. |
| SELECT manifest_date, count(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-16' | One row for 2026-12-16 with a row count matching the data rows in the re-delivered file. |
| SELECT count(*) FROM mart.fct_shipments for 2026-12-16 after the next hourly shipment_marts run | 2026-12-16 rises from 49 rows to the full day's shipments (comparable to 846 on 2026-12-15) with non-null hs_code. |

### Rollback

Revert the terraform change to the previous value and re-apply through the pipeline; do not set age = 0 again. If the re-delivered file proves wrong after the load, stop and have the 2026-12-16 rows removed from raw.customs_manifest before any further load.

Roll back when: The DPO rejects age = 7, or the next nightly manifest is still deleted before the load reads it, or the re-delivered 2026-12-16 file is found to be wrong after load_manifest has run.

### Alternatives not chosen

- Revert the lifecycle rule to age = 30: It removes the cause but discards the DPO-77 data-minimisation goal that the change was made for; a shorter positive age meets both.
- Remove the lifecycle rule entirely: Leaves partner manifests with no retention limit, which is the opposite of the DPO-77 requirement.
- Re-run the whole partner_manifest_load DAG for 2026-12-16: The sensor would pass only if the file is back, and the load is append-only, so a repeated run risks duplicate rows; clear only the failed load_manifest task once.

### Later

- Data correction: mart.delivery_kpis is append-only and uses the current time, so the 2026-12-16 KPI rows written from the 49-shipment partial day stay understated and a re-run would only write a row for now. The mart owner must decide whether to backfill 2026-12-16 with a one-off date-parameterised recompute.
- Configuration change: Scope the lifecycle rule to the customs/ prefix (or move the landing copy outside the lifecycle-managed prefix) so the sensor and load are not racing deletion, and check whether other prefixes in nw-partner-drops need different retention.
- Code change: Add a check that the manifest object still exists immediately before load_manifest reads it, so a lifecycle or delivery problem fails with a clear message instead of a 404 after three retries.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.validation[1].check: 02:30

## Root cause
The terraform change for DPO-77 set the nw-partner-drops bucket lifecycle rule from age=30 to age=0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv seconds after the existence sensor passed and before the load task read it, producing the 404 and the failed run. [E16] [E16] [E6]

**Trigger:** terraform apply at 2026-12-15T20:20:00Z of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (storage: data minimisation for partner drops (DPO-77))

**Failure observed directly:** [E10] [E8]

## Detection
A real failure with lasting harm: the source object was destroyed by a misconfigured lifecycle rule, the load run failed and was not made good, and the tier-1 mart is short of the day's data; someone must revert the rule and re-obtain the file. [E5] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 manifest was deleted by the new age=0 lifecycle rule before it could be loaded, the load task failed after all retries and no 2026-12-16 partition exists in raw.customs_manifest, so the tier-1 marts are still missing that day's shipments. [E10] [E20] [E13]

## Impact
raw.customs_manifest has no 2026-12-16 partition, so mart.fct_shipments and mart.delivery_kpis are missing that day's shipments (49 rows for 2026-12-16 vs 846 for 2026-12-15). The source file was deleted and all earlier manifests (20261207-20261215) were also purged from the bucket, so the day's manifest must be re-requested from the partner; without reverting the age=0 rule the next nightly drop will be deleted again. [E13] [E19] [E10]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG feeding tier-1 marts (mart.fct_shipments, mart.delivery_kpis) is broken for the day: the 2026-12-16 manifest is gone and the failed run was not made good, so tier-1 shipment data is incomplete (49 rows for 2026-12-16 vs 846 for 2026-12-15). No evidence of customer-facing outage, but the daily SLA is breached and the same failure will repeat nightly until the rule is reverted. [E3] [E19] [E10]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) on a downstream Cloud Run service; unrelated to the GCS lifecycle deletion and the manifest load failure. |

## Causal chain
1. Terraform apply of commit 5d0c990 (DPO-77) changes the nw-partner-drops lifecycle rule from age=30 to age=0. (2026-12-15T20:20:00Z) [E6] [E16]
2. The next lifecycle sweep deletes all existing customs manifests, including the 2026-12-15 file. (2026-12-15T21:00:00Z) [E8]
3. The partner delivers customs/manifest_20261216.csv on time and the existence sensor passes. (2026-12-16T01:28:44Z) [E10] [E20]
4. With age=0 the object is immediately eligible and GCS Object Lifecycle Management deletes manifest_20261216.csv. (2026-12-16T02:00:56Z) [E10]
5. load_manifest retries three times and fails with 404 Not found for the deleted URI, firing the Composer task-failure alert. (2026-12-16T02:11:44Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:20:00Z | Terraform apply sets nw-partner-drops lifecycle rule age 30 -> 0 (DPO-77). | E6 |
| 2026-12-15T21:00:00Z | Lifecycle sweep deletes the existing customs manifests (20261207-20261215). | E8 |
| 2026-12-16T01:28:44Z | Partner delivers customs/manifest_20261216.csv (46328B). | E10 |
| 2026-12-16T02:00:50Z | wait_for_manifest existence sensor succeeds. | E20 |
| 2026-12-16T02:00:56Z | GCS Object Lifecycle Management deletes manifest_20261216.csv. | E10 |
| 2026-12-16T02:01:08Z | First load_manifest attempt fails with 404 Not found. | E4 |
| 2026-12-16T02:11:44Z | Third attempt fails; task instance reaches state failed. | E5 |
| 2026-12-16T02:12:44Z | Composer task-failure alert ALR-12160212-034 fires. | E1 |

## Hypotheses considered
- **SUPPORTED**: The DPO-77 terraform apply set the nw-partner-drops lifecycle rule to age=0, so the manifest was deleted before the load task read it.. The diff shows age 30 -> 0, the apply is logged at 20:20Z, the object is recorded as DELETED by GCS Object Lifecycle Management at 02:00:56Z, and the load then failed with notFound. [E16] [E10] [E4]
- **REFUTED**: The partner never delivered manifest_20261216.csv (late or missing drop).. The object exists in the bucket listing with a creation time of 01:28:44Z and the existence sensor passed at 02:00:50Z; it was deleted afterwards by lifecycle management. [E10] [E20]
- **REFUTED**: The DAG or contract looks for the wrong object path or filename.. The DAG template resolves to customs/manifest_{{ ds_nodash }}.csv, the same name the sensor matched and the partner delivered; no code change is in the change list. [E11] [E10]
- **REFUTED**: A permission or connectivity problem on the bucket surfaced as a 404.. The error is notFound (not permission denied), the bucket IAM was not changed, and the object is explicitly recorded as deleted by lifecycle management. [E4] [E10]

## Confidence and gaps
The change diff, the apply event, the object deletion record and the 404 error line up in time and mechanism; alternative causes (partner non-delivery, path bug, permissions, provider outage) are each contradicted by direct evidence.

Playbooks used: infra_config_change, data_quality_source, application_code_defect, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > "fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > (reason: notFound)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > try_number=3 | state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E10** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
- **E11** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > object="customs/manifest_{{ ds_nodash }}.csv"
- **E13** (query_warehouse {'sql': 'SELECT manifest_date, count(*) AS rows, min(_load_ts) AS first_load, max(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 10'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E16** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > +    condition { age = 0 }
  > -    condition { age = 30 }
- **E19** (query_warehouse {'sql': "SELECT max(CAST(first_scan_ts AS DATE)) AS max_scan_date, count(*) FILTER (WHERE CAST(first_scan_ts AS DATE) = DATE '2026-12-16') AS rows_1216, count(*) FILTER (WHERE CAST(first_scan_ts AS DATE) = DATE '2026-12-15') AS rows_1215 FROM mart.fct_shipments"})
  > 2026-12-16 | 49 | 846
- **E20** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > try_number=3 | state=failed | duration_s=19
  > task_id=wait_for_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success

## Usage
LLM calls: 13, input tokens: 167611, output tokens: 15589, tool calls: 25 (triage 7), wall time: 66.6s.
