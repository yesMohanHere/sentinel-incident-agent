# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Cloud Composer task partner_manifest_load.load_manifest failed after 3 retries with 404 notFound on gs://nw-partner-drops/customs/manifest_20261216.csv for run scheduled__2026-12-16T02:00:00Z, raising ALR-12160212-034. |
| **Why** | A terraform apply changed the lifecycle rule on gcs/nw-partner-drops from age 30 to age 0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv at 02:00:56Z, seconds after the 02:00Z DAG run started and after the existence sensor had passed, leaving the load task with a 404. |
| **What to change** | Infrastructure change: Restore the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to a retention that outlives the daily load (age = 30, the value that worked before DPO-77), apply it, then have the partner re-deliver the 2026-12-16 manifest and re-run the failed DAG run. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

Restore the nw-partner-drops lifecycle rule in terraform/storage.tf from age = 0 to a retention that outlives the daily load (age = 30, the value that worked before DPO-77), apply it, then have the partner re-deliver the 2026-12-16 manifest and re-run the failed DAG run. [E6] [E10] [E4]

Why this fixes it: The 404 is not a load bug: GCS Object Lifecycle Management deleted manifest_20261216.csv at 02:00:56Z, seconds after the 02:00Z run started, because the lifecycle rule was changed to age = 0. With age = 0 every object is eligible for deletion immediately, so the object is gone before the load task reads it and no retry or re-run can succeed. Restoring a positive age removes the cause: objects survive long enough for the 02:00Z load to read them, and the next terraform apply will not re-break the bucket. The DPO-77 goal (data minimisation) is still met by a bounded retention window rather than zero.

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
+    condition { age = 30 }
     action    { type = "Delete" }
   }
 }
````

- `terraform/storage.tf`: Restore the retention that was in place before commit 5d0c990 (DPO-77). age = 30 keeps each daily manifest for 30 days, which is far longer than the ~1 minute between delivery and the 02:00Z load, and still bounds retention for the data-minimisation goal. 30 days is the value that was working until 2026-12-15 and matches the bucket's previous behaviour; it is not derived from a measured requirement, so confirm with the DPO-77 owner that 30 days (or another positive value) satisfies the policy.

Confirm first:

- [ ] Confirm with the DPO-77 owner that a positive retention (30 days, or another value above the load window) satisfies the data-minimisation requirement.
- [ ] Confirm the partner can re-deliver customs/manifest_20261216.csv, since the original object was deleted and cannot be recovered from GCS.

### Steps for the engineer

1. Confirm with the DPO-77 owner (commit 5d0c990, Priya Raman) that a positive retention such as 30 days satisfies the data-minimisation requirement; if they need a shorter window, pick a value comfortably above the 02:00Z load time (hours, not minutes) and use that instead of 30.
2. Review the one-line change in terraform/storage.tf (age = 0 -> age = 30) and run terraform plan: expect exactly one change, google_storage_bucket.partner_drops lifecycle_rule condition.age 30, with no other resource touched.
3. Apply the plan and confirm the bucket's lifecycle configuration now shows age 30 (gcloud storage buckets describe gs://nw-partner-drops).
4. Ask the partner to re-deliver customs/manifest_20261216.csv to gs://nw-partner-drops (the original object was deleted at 02:00:56Z and cannot be recovered from GCS).
5. Once the object is present, clear the failed task and re-run the partner_manifest_load run scheduled__2026-12-16T02:00:00Z so raw.customs_manifest gets its 2026-12-16 partition; then let the next hourly shipment_marts run rebuild mart.fct_shipments for that day.
6. Confirm no other object under customs/ is still missing: the 2026-12-07..2026-12-15 objects were also deleted at 2026-12-15T21:00:00Z, but raw.customs_manifest already holds partitions through 2026-12-15, so no reload is needed for those days unless a replay from GCS is later required.

### Impact of the change

Restoring a positive lifecycle age stops GCS from deleting each daily manifest before the 02:00Z load reads it, so partner_manifest_load succeeds again and raw.customs_manifest regains its daily partition. Until the rule is fixed, every future daily drop is deleted within minutes of arrival and the load keeps failing; the 2026-12-16 customs enrichment stays absent from the tier-1 marts.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The partner cannot or will not re-deliver the 2026-12-16 manifest, leaving the 2026-12-16 partition permanently missing. | medium | Contact the partner as soon as the rule is fixed; if re-delivery is refused, escalate to the data owner to decide whether the day is accepted as a gap in raw.customs_manifest and the marts. |
| The DPO-77 owner rejects age = 30 as insufficient data minimisation and re-applies a short retention. | medium | Agree the value with them before applying; any positive age above the load window (hours) fixes the failure, so pick the shortest value they accept rather than insisting on 30. |
| Re-running scheduled__2026-12-16T02:00:00Z appends duplicate rows if the load partially succeeded before failing. | low | Check raw.customs_manifest for manifest_date = 2026-12-16 before the re-run; the table currently has partitions only through 2026-12-15, so the partition should be empty. |
| Other objects in the bucket (outside customs/) were also deleted by the age = 0 rule and are not covered by this fix. | low | List the bucket for other prefixes and confirm with the owning teams whether anything else needs re-delivery. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan after the edit | exactly one change: google_storage_bucket.partner_drops lifecycle_rule condition.age 30, no other resource |
| gcloud storage buckets describe gs://nw-partner-drops after apply | lifecycle rule shows age 30 with action Delete |
| list objects under gs://nw-partner-drops/customs/ after the partner re-delivers | manifest_20261216.csv present and not marked DELETED |
| partner_manifest_load task instance for run scheduled__2026-12-16T02:00:00Z after the re-run | load_manifest state=success, no 404 notFound in the task log |
| SELECT manifest_date, COUNT(*) FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 3 | a 2026-12-16 row with a row count in the range of the previous days (about 720-760 rows) |

### Rollback

Revert the one-line change in terraform/storage.tf back to age = 0 and apply, or set the agreed retention value instead; no data is destroyed by the revert itself.

Roll back when: The DPO-77 owner rejects the restored retention as non-compliant, or the bucket's lifecycle configuration after apply does not show the intended age.

### Alternatives not chosen

- Re-run the failed DAG run without changing the lifecycle rule: The object was deleted at 02:00:56Z and no longer exists, so the re-run fails with the same 404; and the next daily drop would be deleted again.
- Keep age = 0 and change the DAG to load the manifest before lifecycle deletion: Lifecycle deletion is asynchronous and can fire at any time after the object is eligible; the load cannot be made reliably faster than the deletion, so the race would remain.
- Move the manifest to a second bucket on arrival: Larger change than needed and still leaves the source bucket deleting objects before any copy runs; restoring the retention is the smallest fix.

### Later

- Code change: Add a check (e.g. a DQ check or a DAG task) that alerts when the nw-partner-drops lifecycle rule age is 0 or shorter than the load window, so a future retention edit is caught before the next daily drop is affected.
- Configuration change: Require review from the data platform owner for any terraform plan that modifies lifecycle_rule on gcs/nw-partner-drops, since a retention edit here breaks the daily load.
- Escalate: Raise with the DPO-77 owner that age = 0 is incompatible with the 02:00Z load and agree a documented retention value (and whether the partner should re-deliver the 2026-12-07..2026-12-15 objects for replay).

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.validation[4].expected: 720

## Root cause
A terraform apply changed the lifecycle rule on gcs/nw-partner-drops from age 30 to age 0, so GCS Object Lifecycle Management deleted the freshly delivered manifest_20261216.csv at 02:00:56Z, seconds after the 02:00Z DAG run started and after the existence sensor had passed, leaving the load task with a 404. [E6] [E11] [E10]

**Trigger:** terraform apply 2026-12-15T20:20:00Z of commit 5d0c990 (DPO-77) changing lifecycle_rule condition.age 30 -> 0

**Failure observed directly:** [E10] [E8] [E4]

## Detection
A real failure with lasting harm: the partner's 2026-12-16 manifest was delivered but destroyed by a lifecycle rule set to age 0, the load task failed all three attempts with 404, and the raw table has no 2026-12-16 rows; the object no longer exists so recovery needs the partner to re-deliver after the rule is fixed. [E4] [E11] [E15]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 manifest was deleted by lifecycle management before the load could read it, the DAG run failed after all retries, and raw.customs_manifest still has no 2026-12-16 partition, so the day's data is missing and a plain re-run cannot succeed because the source object is gone. [E10] [E5] [E15]

## Impact
The 2026-12-16 customs manifest (46,328 B, delivered 01:28:44Z) was deleted and never loaded: raw.customs_manifest has partitions only through 2026-12-15, so today's customs enrichment is absent from the tier-1 marts. The lifecycle rule also deleted the 2026-12-07..2026-12-15 objects at 2026-12-15T21:00:00Z, removing the ability to replay them from GCS. If unaddressed, every future daily drop will be deleted within minutes of arrival and the load will keep failing. [E10] [E15] [E8]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: A tier-2 ingestion DAG feeding tier-1 marts is broken and the day's customs-manifest data is missing from raw.customs_manifest, putting the tier-1 shipment_marts SLA at risk; the source object is deleted so recovery requires partner re-delivery, though the tier-1 marts themselves still run on other inputs. [E3] [E3] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days left, automatic renewal) is a routine P4 notice with no causal link to the GCS lifecycle deletion or the manifest load failure. |

## Causal chain
1. Terraform apply changes the nw-partner-drops lifecycle rule from age 30 to age 0 (DPO-77 data minimisation). (2026-12-15T20:20:00Z) [E6] [E11]
2. GCS Object Lifecycle Management deletes all existing customs/ manifests (20261207-20261215) under the new zero-age rule. (2026-12-15T21:00:00Z) [E8]
3. The partner delivers manifest_20261216.csv normally at 01:28:44Z; the 02:00Z DAG run starts and its existence sensor passes. (2026-12-16T01:28:44Z) [E10] [E18]
4. Lifecycle management deletes manifest_20261216.csv at 02:00:56Z, before the load task reads it. (2026-12-16T02:00:56Z) [E10]
5. load_manifest fails three times with 404 notFound and the task instance ends failed, firing ALR-12160212-034; raw.customs_manifest gets no 2026-12-16 partition. (2026-12-16T02:11:44Z) [E4] [E5] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:20:00Z | Terraform apply sets nw-partner-drops lifecycle_rule condition.age 30 -> 0 (DPO-77). | E6 |
| 2026-12-15T21:00:00Z | Lifecycle management deletes the existing customs/ manifests 20261207-20261215. | E8 |
| 2026-12-16T01:28:44Z | Partner delivers manifest_20261216.csv (46,328 B). | E10 |
| 2026-12-16T02:00:56Z | Lifecycle management deletes manifest_20261216.csv, seconds after the 02:00Z run starts. | E10 |
| 2026-12-16T02:01:08Z | First load_manifest attempt fails with 404 notFound. | E4 |
| 2026-12-16T02:11:44Z | Third attempt fails; task instance ends failed and the alert fires. | E5 |
| 2026-12-16T02:12:44Z | Alert ALR-12160212-034 fires from the Composer on_failure_callback. | E1 |

## Hypotheses considered
- **SUPPORTED**: The terraform lifecycle_rule change (age 30 -> 0) on gcs/nw-partner-drops caused GCS lifecycle management to delete the manifest before the load read it.. The apply is logged at 20:20Z, the object was created at 01:28:44Z and deleted by GCS Object Lifecycle Management at 02:00:56Z, and the load then failed with 404 notFound. [E6] [E10] [E4]
- **REFUTED**: The partner failed to deliver the 2026-12-16 manifest (late or missing source file).. manifest_20261216.csv was created at 2026-12-16T01:28:44Z with the usual daily size and cadence; it existed and was later deleted by lifecycle management. [E10] [E10]
- **REFUTED**: A DAG or contract code change points at the wrong object path/name.. No commits to the DAG or contract since 2026-12-14; the DAG path customs/manifest_{{ ds_nodash }}.csv matches the object that existed. [E18] [E9]
- **REFUTED**: An IAM/permission or connectivity problem prevents reading the object.. The error is 404 notFound rather than 403, and the only bucket change in the window is the lifecycle rule; no status-page incidents. [E4] [E7]

## Confidence and gaps
The trigger (terraform apply age 30 -> 0), the mechanism (GCS Object Lifecycle Management deletion of the object at 02:00:56Z), and the symptom (404 notFound, failed task, missing 2026-12-16 partition) are all directly evidenced and line up in time; alternative causes (late delivery, code change, permissions, provider outage) are refuted.

Playbooks used: infra_config_change, data_quality_source, application_code_defect, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > "fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - bq/raw.customs_manifest (tier 2, bigquery_table)
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > state=failed | duration_s=19 | bq_job_id=bqjob_202612160211_00360
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E7** (get_service_health {'start': '2026-12-15T02:12:44Z'})
  > No status-page incidents overlapping
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E9** (repo_log {'since': '2026-12-14T00:00:00Z', 'limit': 20})
  > storage: data minimisation for partner drops (DPO-77)
- **E10** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
- **E11** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > +    condition { age = 0 }
- **E15** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E18** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > object="customs/manifest_{{ ds_nodash }}.csv"

## Usage
LLM calls: 14, input tokens: 186169, output tokens: 13561, tool calls: 26 (triage 7), wall time: 58.2s.
