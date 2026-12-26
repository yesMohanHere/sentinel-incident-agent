# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task load_manifest in DAG partner_manifest_load failed on all three tries with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv, firing the Composer task-failure alert; the 2026-12-16 customs manifest was never loaded into raw.customs_manifest. |
| **Why** | Terraform commit 5d0c990 changed the lifecycle rule on bucket nw-partner-drops from age = 30 to age = 0, and the apply at 2026-12-15T20:20Z made GCS Object Lifecycle Management delete every object under customs/ immediately, including the freshly delivered manifest_20261216.csv at 02:00:56Z, so the 02:00Z load_manifest task found nothing to read. |
| **What to change** | Infrastructure change: Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 2 and apply it, so the next partner drop survives long enough for partner_manifest_load to read it; then have the partner re-deliver manifest_20261216.csv and load it once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 2 and apply it, so the next partner drop survives long enough for partner_manifest_load to read it; then have the partner re-deliver manifest_20261216.csv and load it once. [E17] [E6] [E9]

Why this fixes it: The 404s are not a load bug: the bucket's lifecycle rule deletes every customs/ object immediately, so the manifest is gone before the 02:00Z task reads it. Restoring a retention window that outlives the load (drop lands ~01:25Z, sensor waits up to 3h, retries to ~02:12Z, and INC-2304 shows a drop as late as 05:10Z) removes the cause for every future day; age = 2 keeps DPO-77's minimisation intent instead of reverting to 30. The already-deleted 12-16 object cannot be recovered from GCS, so the partner must re-deliver it and the load must be run exactly once because the operator uses WRITE_APPEND.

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
+    condition { age = 2 }
     action    { type = "Delete" }
   }
 }
````

- `terraform/storage.tf`: Restore a retention window on the partner_drops bucket that outlives the 02:00Z load and its retries, while keeping DPO-77's shorter-than-30-day minimisation goal. Only the partner_drops rule is touched; logs_archive stays at 400.

Confirm first:

- [ ] Confirm with the DPO-77 owner that a retention of 2 days (or any value >= 1 day) is acceptable; if not confirmed before the next drop, apply age = 30 instead.
- [ ] Confirm the partner can re-deliver customs/manifest_20261216.csv and that the 12-16 load will land before the 96-hour window in sql/fct_shipments.sql closes.

### Steps for the engineer

1. Confirm with the DPO-77 owner that age = 2 (or any value >= 1 day) is acceptable; if they cannot confirm before the next drop, apply age = 30 as the known-good value and revisit retention separately.
2. Edit terraform/storage.tf as above and merge; let platform-infra-ci / terraform-ci apply it (do not change the bucket by hand, or the next apply will revert it).
3. Verify the applied rule with gcloud storage buckets describe gs://nw-partner-drops and confirm condition.age is 2, not 0.
4. Ask the partner (contact on INC-2304) to re-deliver customs/manifest_20261216.csv to gs://nw-partner-drops; nothing in the warehouse can rebuild it.
5. Before loading, check SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-16' is 0; then trigger exactly one run for ds=2026-12-16 (e.g. airflow dags test partner_manifest_load 2026-12-16). Do not re-run if it partially succeeds — stop and have data-eng remove the duplicate 12-16 rows first, because load_manifest uses WRITE_APPEND.
6. Do not trigger the whole shipment_marts DAG by hand: sql/fct_shipments.sql is CREATE OR REPLACE and will pick up hs_code on the next hourly run, but sql/agg_delivery_kpis.sql appends rows stamped with the current time. If you want to confirm sooner, run only the fct_shipments task. The 12-16 orders leave fct_shipments 96 hours after created_ts, so the re-delivery and load must land before then.

### Impact of the change

With the rule at age = 2, the 2026-12-17 and later drops survive until partner_manifest_load reads them, ending the daily 404 and the growing hs_code gap in mart.fct_shipments. The 2026-12-16 day stays unenriched until the partner re-delivers and the single load runs; without the change every subsequent day fails the same way and the gap widens.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The partner cannot or will not re-deliver manifest_20261216.csv, leaving the 12-16 hs_code gap permanent. | medium | Escalate to the partner contact on INC-2304 immediately; if no re-delivery before the 96-hour window closes, record the 12-16 enrichment as permanently lost rather than fabricating rows. |
| The 12-16 load is run more than once and WRITE_APPEND duplicates ~760 rows in raw.customs_manifest. | medium | Check the 2026-12-16 row count is 0 before the single run and verify unique tracking_ids after; if duplicated, have data-eng delete the duplicate 12-16 rows before any retry. |
| Someone triggers the full shipment_marts DAG manually and agg_delivery_kpis appends a spurious current-period row to mart.delivery_kpis. | medium | Run only the fct_shipments task if an early check is needed; let the hourly schedule rebuild the mart. |
| age = 2 is shorter than the DPO-77 owner wants, or longer than they will accept. | low | Confirm the value with the owner before applying; any value >= 1 day keeps the load working, and 30 is the known-good fallback. |

### How to validate it

| Check | Expected |
|---|---|
| gcloud storage buckets describe gs://nw-partner-drops after the apply | lifecycle condition.age is 2 (not 0) |
| Next day's drop present at ~02:15Z and partner_manifest_load task state | customs/manifest_20261217.csv still exists and load_manifest succeeds |
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-16' after the single run | about 760 rows, matching prior days, with unique tracking_id |
| Next hourly fct_shipments run: SELECT COUNT(*) FROM mart.fct_shipments WHERE CAST(first_scan_ts AS DATE) = '2026-12-16' AND hs_code IS NULL | 0 (was 49) |

### Rollback

Revert the terraform/storage.tf change to the previous value and let terraform-ci apply it; do not hand-edit the bucket.

Roll back when: The DPO-77 owner rejects age = 2, or the next drop is still deleted before the load runs (which would mean the rule was not applied or another rule is deleting objects).

### Alternatives not chosen

- Restore age = 30 exactly as before: It removes the cause but discards DPO-77's data-minimisation goal; age = 2 meets both, and 30 remains the fallback if the owner cannot confirm.
- Re-run partner_manifest_load for 2026-12-16 now: The object is deleted from GCS, so the run would fail again with 404; the partner must re-deliver first.
- Trigger the whole shipment_marts DAG to refresh the mart: fct_shipments rebuilds on the next hourly run anyway, and agg_delivery_kpis appends a current-period row to mart.delivery_kpis.

### Later

- Configuration change: Record DPO-77's intended retention in the ticket and add a review guard on lifecycle-rule changes to buckets that feed DAGs.
- Code change: Make partner_manifest_load idempotent (partition-scoped truncate or MERGE) so a retry cannot duplicate rows in raw.customs_manifest.
- Escalate: Investigate the separate 2026-12-15 anomaly: only 22 of 846 mart.fct_shipments rows matched a manifest tracking_id versus 765 on 2026-12-14, despite a normal 760-row load; it predates the deletion window.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: dags/partner_manifest_load.py adds rows each time it runs; sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
Terraform commit 5d0c990 changed the lifecycle rule on bucket nw-partner-drops from age = 30 to age = 0, and the apply at 2026-12-15T20:20Z made GCS Object Lifecycle Management delete every object under customs/ immediately, including the freshly delivered manifest_20261216.csv at 02:00:56Z, so the 02:00Z load_manifest task found nothing to read. [E17] [E6] [E9]

**Trigger:** terraform apply of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (lifecycle_rule condition.age 30 -> 0, DPO-77) at 2026-12-15T20:20:00Z

**Failure observed directly:** [E9] [E8]

## Detection
A scheduled tier-2 load failed after all retries because its input object was deleted by a lifecycle rule applied the previous evening; the day's manifest is absent from raw.customs_manifest and downstream tier-1 mart rows lack customs enrichment, so someone must act (partner re-delivery and backfill). [E5] [E9] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 manifest was deleted from GCS by the lifecycle rule before it could be loaded, raw.customs_manifest has no 2026-12-16 partition, and the tier-1 mart rows for that day are missing hs_code enrichment; nothing has been re-delivered or re-run. [E9] [E13] [E19]

## Impact
The 2026-12-16 customs manifest (46,328 B, approx. 760 rows like prior days) was never loaded, so raw.customs_manifest has no 2026-12-16 partition and mart.fct_shipments rows for that day (49 so far) all have hs_code null; the source object is deleted, so the task cannot simply be re-run and the partner must re-deliver. If unaddressed, every subsequent day's drop will be deleted within minutes of arrival and the enrichment gap will persist. [E9] [E19] [E13]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 daily ingestion DAG is broken and its input is unrecoverable from GCS, so the tier-1 shipment_marts outputs for 2026-12-16 are served without customs enrichment (hs_code null for all 49 rows so far); the tier-1 pipeline itself still runs, so impact is limited but the SLA for complete shipment data is breached until re-delivery and backfill. [E3] [E19] [E5]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | eta-api TLS certificate expiry notice (20 days to expiry, automatic renewal) is unrelated to the manifest deletion and 404 failure. |

## Causal chain
1. Commit 5d0c990 changes the nw-partner-drops lifecycle rule from age = 30 to age = 0. (2026-12-15T20:00:00Z) [E17] [E17]
2. Terraform apply lands the new lifecycle rule on gcs/nw-partner-drops. (2026-12-15T20:20:00Z) [E6]
3. GCS Object Lifecycle Management deletes all existing customs/ objects, including manifests 20261207-20261215. (2026-12-15T21:00:00Z) [E8]
4. The partner delivers manifest_20261216.csv at 01:28:44Z; the 02:00Z DAG run starts and its existence sensor passes. (2026-12-16T01:28:44Z) [E9] [E10]
5. Lifecycle deletes manifest_20261216.csv at 02:00:56Z, so load_manifest's three attempts fail with 404 Not found. (2026-12-16T02:00:56Z) [E9] [E4]
6. The task reaches failed after all retries and the Composer on_failure_callback alert fires; raw.customs_manifest gets no 2026-12-16 partition and mart.fct_shipments rows for the day have hs_code null. (2026-12-16T02:12:44Z) [E1] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:00:00Z | Commit 5d0c990 changes partner_drops lifecycle condition age 30 -> 0 (DPO-77). | E15 |
| 2026-12-15T20:20:00Z | Terraform apply of the lifecycle change on gcs/nw-partner-drops. | E6 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes all customs/ manifests 20261207-20261215. | E8 |
| 2026-12-16T01:28:44Z | Partner delivers customs/manifest_20261216.csv (46,328 B). | E9 |
| 2026-12-16T02:00:56Z | Lifecycle deletes manifest_20261216.csv. | E9 |
| 2026-12-16T02:01:08Z | First load_manifest attempt fails with 404 Not found for the manifest URI. | E4 |
| 2026-12-16T02:11:44Z | Third and final attempt fails; task instance ends in state failed. | E5 |
| 2026-12-16T02:12:44Z | Composer task-failure alert ALR-12160212-034 fires. | E1 |

## Hypotheses considered
- **SUPPORTED**: Infra config change: the terraform lifecycle rule age 30 -> 0 on nw-partner-drops deleted the manifest before the load could read it.. The apply at 20:20Z set age to 0, lifecycle deleted the 02:00:56Z object 12 s after the run started, and the 404s follow immediately; the new value (age 0) quantitatively explains deletion of a file uploaded 32 minutes earlier. [E17] [E9] [E4]
- **REFUTED**: Source data problem: the partner never delivered manifest_20261216.csv (late or missing drop).. The object listing shows the file was created at 01:28:44Z and later deleted by GCS Object Lifecycle Management, so it did arrive. [E9] [E9]
- **REFUTED**: Application code defect: the DAG or contract points at the wrong object path or date pattern.. The DAG builds the path from ds_nodash exactly as the delivered object name, and the existence sensor found the object before the load ran; no code change is in the change list. [E10] [E9]

## Confidence and gaps
The trigger (terraform age 30 -> 0), the deletion timestamps from GCS Object Lifecycle Management, the 404 errors and the missing 2026-12-16 partition all line up; the only open question is whether immediate deletion of the current-day drop was intended by DPO-77, which does not change the mechanism.

Missing evidence:
- No ticket or approval record for DPO-77 confirming whether age = 0 was intended to purge already-ingested files rather than the pending current-day drop.
- Unexplained secondary anomaly: for 2026-12-15 only 22 of 846 mart.fct_shipments rows match a raw.customs_manifest tracking_id (vs 765 for 2026-12-14) although the 12-15 manifest loaded 760 rows normally; this predates the deletion window and needs a separate investigation.

Playbooks used: infra_config_change, data_quality_source, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > "fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > partner_manifest_load.load_manifest failed: 1
  > try_number=3 | state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E9** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
- **E10** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > object="customs/manifest_{{ ds_nodash }}.csv"
- **E13** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 8'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E15** (repo_log {'path': 'terraform', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > storage: data minimisation for partner drops (DPO-77)
- **E17** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > -    condition { age = 30 }
  > +    condition { age = 0 }
- **E19** (query_warehouse {'sql': 'SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS rows, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS missing_hs_code FROM mart.fct_shipments GROUP BY 1 ORDER BY 1 DESC LIMIT 5'})
  > 2026-12-16 | 49 | 49

## Usage
LLM calls: 14, input tokens: 182927, output tokens: 18270, tool calls: 25 (triage 7), wall time: 81.7s.
