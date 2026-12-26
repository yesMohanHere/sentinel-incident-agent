# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task partner_manifest_load.load_manifest failed after 3 retries with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv, firing the Composer task-failure alert; the 2026-12-16 customs manifest never reached raw.customs_manifest. |
| **Why** | The terraform apply of commit 5d0c990 (DPO-77 data minimisation) changed the lifecycle rule on bucket nw-partner-drops from condition age = 30 to age = 0 with action Delete, so GCS Object Lifecycle Management deleted the partner drop objects — including customs/manifest_20261216.csv, created 01:28:44Z and deleted 02:00:56Z — before the 02:00Z DAG could read them. |
| **What to change** | Infrastructure change: Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 2 so partner drops survive the 02:00Z load window, then have the partner re-send the 2026-12-16 customs manifest and re-run partner_manifest_load for that date. **(PROPOSED, NOT APPLIED)** |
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

Change the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to age = 2 so partner drops survive the 02:00Z load window, then have the partner re-send the 2026-12-16 customs manifest and re-run partner_manifest_load for that date. [E11] [E10] [E6]

Why this fixes it: The terraform apply of commit 5d0c990 set the bucket lifecycle rule to age = 0 with a Delete action, so GCS Object Lifecycle Management deleted customs/manifest_20261216.csv at 02:00:56Z, twelve seconds before the DAG's first load attempt, and will delete every future drop the same way. Restoring a retention that outlives the load window removes the cause; the DPO-77 minimisation goal is kept by using 2 days instead of the old 30. The already-deleted manifest cannot be recovered from our side, so the partner must re-send it and the load must be re-run.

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

- `terraform/storage.tf`: GCS age is counted in whole days from object creation. The partner drops the manifest around 01:28Z and the DAG's GCSObjectExistenceSensor starts at 02:00Z with a 3-hour timeout, and INC-2304 shows a drop arriving as late as 05:10Z. age = 2 keeps every drop at least 48h, covering the load, a late arrival inside the sensor window and one manual re-run, while still cutting retention from 30 days to 2 for DPO-77.

Confirm first:

- [ ] Confirm with the DPO-77 owner that 2-day retention on nw-partner-drops is acceptable before merging.
- [ ] Confirm the partner still holds a copy of the 2026-12-16 manifest and can re-send it; the deleted object cannot be recovered from our side.

### Steps for the engineer

1. Review the one-line change to terraform/storage.tf and confirm with the DPO-77 owner that 2-day retention on nw-partner-drops is acceptable (age = 1 is the floor that still works; anything below 1 is not viable).
2. Merge and let the normal terraform pipeline (platform-infra-ci) apply it; do not edit the bucket lifecycle by hand, so state and file agree.
3. Confirm the rule on the bucket before anything else: gcloud storage buckets describe gs://nw-partner-drops shows the lifecycle condition age = 2.
4. Ask the partner (contact on INC-2304) to re-send customs/manifest_20261216.csv; the original was permanently deleted and the bucket has no versioning, so it cannot be recovered from our side.
5. Re-run partner_manifest_load for logical date 2026-12-16 (clear/retry load_manifest on run scheduled__2026-12-16T02:00:00Z, or trigger a manual run with ds=2026-12-16); the wait_for_manifest sensor blocks until the re-sent object appears.
6. Let the next hourly shipment_marts run rebuild mart.fct_shipments: sql/fct_shipments.sql is a full CREATE OR REPLACE over the last 96 hours of raw.orders, so hs_code for 2026-12-16 repopulates without a manual backfill. This must happen within four days of the incident, before 2026-12-16 orders fall out of that 96-hour window; if the partner cannot re-send in time, record 2026-12-16 as a permanent known gap.

### Impact of the change

Partner drops in nw-partner-drops are kept 2 days instead of being deleted immediately, so the 02:00Z load and a late arrival inside the sensor window can read them; retention still drops from 30 days to 2 for DPO-77. The 2026-12-16 customs manifest is restored to raw.customs_manifest and hs_code repopulates in mart.fct_shipments. Without acting, every future daily drop is deleted before the load and customs data is lost each day.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The DPO-77 owner rejects 2-day retention as insufficient minimisation and the change is reverted to age = 0, deleting drops again. | medium | Agree the value with them before merge; age = 1 is the minimum that still outlives the 3-hour sensor window, and the rationale (load happens after landing) should be recorded on the ticket. |
| The partner cannot or will not re-send the 2026-12-16 manifest, leaving that day permanently without customs data. | medium | Contact the partner immediately after the apply; if no re-send arrives within four days of the incident, record 2026-12-16 as a known permanent gap and note it on the incident. |
| The re-run is started before the terraform apply lands, so the re-sent file is deleted again within minutes. | low | Verify the bucket shows age = 2 before asking for the re-send or triggering the run. |
| The 2026-12-16 reload lands after the 96-hour window in sql/fct_shipments.sql, so mart.fct_shipments never picks up the hs_code values. | low | Complete the re-send and re-run within four days of the incident; check fct_shipments hs_code coverage for 2026-12-16 after the next hourly run. |

### How to validate it

| Check | Expected |
|---|---|
| gcloud storage buckets describe gs://nw-partner-drops after the apply | lifecycle condition age = 2 with Delete action |
| list objects under customs/ the morning after the apply | the new day's manifest_<date>.csv is still present at 02:00Z and is not marked DELETED by GCS Object Lifecycle Management |
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-16' after the re-run | about 760 rows, matching the 2026-12-15 partition of 760 rows |
| SELECT COUNT(*), COUNT(hs_code) FROM mart.fct_shipments WHERE CAST(first_scan_ts AS DATE) = '2026-12-16' after the next hourly shipment_marts run | hs_code populated for the 2026-12-16 rows, back to the coverage seen on 2026-12-14 (765 of 894) |

### Rollback

Revert the one-line change in terraform/storage.tf and let the terraform pipeline apply it; do not set age back to 0, since that re-creates the deletion.

Roll back when: The DPO-77 owner rejects 2-day retention, or the next day's drop is still deleted or still 404 after the rule shows age = 2 (in which case the cause is upstream, not the bucket).

### Alternatives not chosen

- Restore the previous age = 30: It removes the deletion but throws away the DPO-77 data-minimisation goal that commit 5d0c990 was meant to achieve; 2 days meets both.
- Set age = 1: It works (24h outlives the 3-hour sensor window) but leaves no room for a late drop plus a next-day manual re-run; keep it only if the DPO-77 owner insists on tighter retention.
- Add retries or lengthen the sensor timeout in the DAG: The object is deleted before the first attempt, so retries cannot help; the lifecycle rule is the cause.

### Later

- Code change: Add a completeness/freshness check on raw.customs_manifest per manifest_date (row count and non-null hs_code) so a missing day fails DQ instead of passing silently, as it did for 2026-12-16.
- Configuration change: Alert on GCS Object Lifecycle Management deletions in nw-partner-drops, or enable object versioning/soft-delete on the bucket as a guard against a repeat of this deletion.
- Escalate: Investigate the separate 2026-12-15 mart.fct_shipments hs_code coverage drop (22/846) that this change does not address.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The terraform apply of commit 5d0c990 (DPO-77 data minimisation) changed the lifecycle rule on bucket nw-partner-drops from condition age = 30 to age = 0 with action Delete, so GCS Object Lifecycle Management deleted the partner drop objects — including customs/manifest_20261216.csv, created 01:28:44Z and deleted 02:00:56Z — before the 02:00Z DAG could read them. [E11] [E6] [E10]

**Trigger:** terraform apply at 2026-12-15T20:20:00Z of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (storage: data minimisation for partner drops (DPO-77))

**Failure observed directly:** [E10] [E8]

## Detection
A failed run was not made good and the day's customs manifest is permanently gone from GCS; the misconfigured lifecycle rule is still in place, so the failure recurs daily and needs human action (revert rule, partner re-send, backfill). [E11] [E4] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 customs manifest was deleted by GCS lifecycle seconds before the load, the task failed after all retries, raw.customs_manifest has no 2026-12-16 partition, and the lifecycle rule (age = 0) will delete every future drop before the 02:00Z run until someone reverts it. [E10] [E5] [E14]

## Impact
The 2026-12-16 customs manifest (~760 rows expected, based on prior days) was deleted from GCS before loading and is absent from raw.customs_manifest; mart.fct_shipments for 2026-12-16 has 49 rows with 0 populated hs_code (vs 765/894 on 2026-12-14). DQ checks pass, so the gap is silent. If unaddressed, every subsequent daily drop will be deleted at ~02:00Z before the 02:00Z load, permanently losing customs data each day. [E14] [E19] [E10]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: A tier-2 ingestion DAG is broken and its tier-1 downstream (mart.fct_shipments) is degraded: the 2026-12-16 customs manifest is lost, leaving 0 of 49 rows with hs_code for that date, and the rule will break the daily load again until fixed. No evidence of customer-facing or executive data being wrong beyond SLA, so SEV2 rather than SEV1. [E3] [E19] [E11]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | Cloud Run eta-api managed-certificate expiry notice (20 days out, auto-renewal) on a different component; no causal link to the GCS lifecycle deletion or the manifest 404. |

## Causal chain
1. Commit 5d0c990 changes the nw-partner-drops lifecycle rule from age = 30 to age = 0 with Delete action. (2026-12-15T20:00:00Z) [E11] [E9]
2. Terraform apply lands the rule on gcs/nw-partner-drops. (2026-12-15T20:20:00Z) [E6]
3. GCS Object Lifecycle Management deletes all existing customs/ drops (manifest_20261207..20261215) at 21:00Z; those days were already loaded into raw.customs_manifest. (2026-12-15T21:00:00Z) [E8] [E14]
4. Partner delivers customs/manifest_20261216.csv at 01:28:44Z; with age = 0 it is deleted 12 seconds before the DAG's first load attempt. (2026-12-16T02:00:56Z) [E10] [E10]
5. load_manifest fails 3/3 with 404 Not found for the deleted URI, firing the Composer task-failure alert. (2026-12-16T02:11:44Z) [E4] [E1]
6. raw.customs_manifest has no 2026-12-16 partition and mart.fct_shipments for that date has 0 of 49 rows with hs_code. (2026-12-16T02:27:29Z) [E14] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:00:00Z | Commit 5d0c990 changes partner_drops lifecycle condition age 30 -> 0 (DPO-77). | E11 |
| 2026-12-15T20:20:00Z | Terraform apply lands the lifecycle change on gcs/nw-partner-drops. | E6 |
| 2026-12-15T21:00:00Z | GCS lifecycle deletes the existing customs/ manifest objects. | E8 |
| 2026-12-16T01:28:44Z | Partner delivers customs/manifest_20261216.csv (46328B). | E10 |
| 2026-12-16T02:00:56Z | GCS lifecycle deletes manifest_20261216.csv, 12 seconds before the DAG's first load attempt. | E10 |
| 2026-12-16T02:01:08Z | First load_manifest attempt fails with 404 Not found. | E4 |
| 2026-12-16T02:11:44Z | Third and final attempt fails; task instance ends in state failed. | E4 |
| 2026-12-16T02:12:44Z | Composer task-failure alert ALR-12160212-034 fires. | E1 |

## Hypotheses considered
- **SUPPORTED**: The terraform apply on gcs/nw-partner-drops (lifecycle age 30 -> 0) caused GCS lifecycle to delete the partner drop objects, including manifest_20261216.csv, before the 02:00Z load.. The apply is logged, the diff shows age = 0, and the object listing shows manifest_20261216.csv created 01:28:44Z and DELETED at 02:00:56Z by GCS Object Lifecycle Management, matching the 404 at 02:01:08Z. [E6] [E10] [E11]
- **REFUTED**: The partner did not deliver the 2026-12-16 manifest (late/missing source delivery).. The object listing shows manifest_20261216.csv was delivered at 01:28:44Z (46328B) and then deleted by GCS lifecycle, so delivery was normal. [E10] [E10]
- **REFUTED**: A change to the DAG code or contract made the loader look for a wrong file name/path.. Only terraform/storage.tf changed in the last 7 days; the 404 URI matches the partner's actual naming convention seen in prior days' objects. [E9] [E8]
- **REFUTED**: An IAM/permission or connectivity problem blocked the read (404 masking a permission error).. The only IAM change was a dataViewer grant on dataset mart, and the object is confirmed DELETED by lifecycle management, so the not-found is genuine. [E6] [E10]

## Confidence and gaps
The causal chain is directly observed: the terraform apply and diff show age 30 -> 0, the object listing shows the manifest created and then deleted by GCS Object Lifecycle Management 12 seconds before the first 404, and the warehouse confirms the missing 2026-12-16 partition. Residual uncertainty is only about the separate 2026-12-15 hs_code coverage anomaly, which does not affect this diagnosis.

Missing evidence:
- No direct GCS lifecycle audit log entry was retrieved; the deletion is evidenced by the object listing status rather than a lifecycle event log.
- The 2026-12-15 mart.fct_shipments hs_code coverage drop (22/846) was not explained within budget and may be a separate issue.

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
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:21Z
- **E9** (repo_log {'since': 'now-7d', 'limit': 15})
  > storage: data minimisation for partner drops (DPO-77)
  > terraform/storage.tf | 2 +-
- **E10** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_20261216'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > created=2026-12-16T01:28:44Z size=46328B
- **E11** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > +    condition { age = 0 }
- **E14** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E19** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS rows, COUNT(hs_code) AS with_hs_code FROM mart.fct_shipments WHERE first_scan_ts >= '2026-12-13' GROUP BY 1 ORDER BY 1 DESC"})
  > 2026-12-16 | 49 | 0

## Usage
LLM calls: 17, input tokens: 209691, output tokens: 17094, tool calls: 24 (triage 7), wall time: 73.6s.
