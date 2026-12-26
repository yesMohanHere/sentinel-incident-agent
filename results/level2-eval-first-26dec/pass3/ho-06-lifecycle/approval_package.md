# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Cloud Composer task partner_manifest_load.load_manifest failed after 3 retries with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv, firing the Composer task-failure alert; the 2026-12-16 manifest was never loaded into raw.customs_manifest. |
| **Why** | A terraform apply on 2026-12-15T20:20Z changed the lifecycle rule of gs://nw-partner-drops from age 30 to age 0 (DPO-77 data minimisation). GCS Object Lifecycle Management therefore deleted the freshly uploaded manifest_20261216.csv at 2026-12-16T02:00:56Z, seconds after the existence sensor passed and before load_manifest read it, producing the 404 and the missing partition. |
| **What to change** | Infrastructure change: In terraform/storage.tf, change the nw-partner-drops lifecycle rule from condition { age = 0 } to condition { age = 7 } so GCS stops deleting each day's manifest before the load reads it, then have the partner re-deliver manifest_20261216.csv and re-run the 2026-12-16 load and the shipment marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Infrastructure change

**PROPOSED, NOT APPLIED**

In terraform/storage.tf, change the nw-partner-drops lifecycle rule from condition { age = 0 } to condition { age = 7 } so GCS stops deleting each day's manifest before the load reads it, then have the partner re-deliver manifest_20261216.csv and re-run the 2026-12-16 load and the shipment marts. [E6] [E11] [E4]

Why this fixes it: The terraform apply on 2026-12-15T20:20Z set the bucket lifecycle rule to age 0, so GCS Object Lifecycle Management deletes every object at the next sweep. That deleted manifest_20261216.csv at 2026-12-16T02:00:56Z, 12 seconds after wait_for_manifest passed and before load_manifest read it, producing the 404, the missing raw.customs_manifest partition and the NULL hs_code rows. Restoring a positive age in the file that manages the bucket removes the deletion mechanism itself; 7 days still tightens the previous 30-day retention for DPO-77 while covering the DAG's 3-hour sensor timeout, the 3 load retries and a partner re-delivery.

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

- `terraform/storage.tf`: Restore a positive lifecycle age on the partner_drops bucket so uploaded manifests survive long enough for the sensor, the load retries and a manual re-run or partner re-delivery. 7 days is the smallest value that covers the DAG's 3-hour sensor timeout plus a re-delivery, while still being a 4x tightening on the previous 30 days for DPO-77.

Confirm first:

- [ ] Confirm with the DPO-77 owner that 7 days is acceptable retention for partner drops; the floor is 1 day and anything under 24h re-creates the failure.
- [ ] Confirm the partner can re-deliver manifest_20261216.csv at the same path and filename, since the original object is permanently deleted.
- [ ] Confirm raw.customs_manifest has zero rows for manifest_date = '2026-12-16' before the single re-run, because the load is WRITE_APPEND.

### Steps for the engineer

1. Review the one-line change in terraform/storage.tf and run terraform plan: it must show only google_storage_bucket.partner_drops lifecycle_rule condition.age 0 -> 7.
2. Apply the terraform change first, before asking the partner for anything; a re-delivered file would otherwise be deleted again at the next lifecycle sweep.
3. Ask the partner (contact on INC-2304) to re-upload customs/manifest_20261216.csv to gs://nw-partner-drops at the same path and filename; the original object is permanently deleted and cannot be recovered.
4. Confirm with list_storage_objects (prefix customs/manifest_2026121) that manifest_20261216.csv exists and is not marked DELETED.
5. Confirm raw.customs_manifest still has zero rows for manifest_date = '2026-12-16' (the load is WRITE_APPEND, so a second run would duplicate the partition), then re-run partner_manifest_load for logical date 2026-12-16 once (clear load_manifest on run scheduled__2026-12-16T02:00:00Z, or trigger the DAG with ds=2026-12-16; catchup=False).
6. Re-run the shipment_marts DAG so mart.fct_shipments picks up hs_code for the 49 shipments first scanned on 2026-12-16. If the partner re-delivery slips past roughly 2026-12-20, stop and escalate: sql/fct_shipments.sql rebuilds only orders created in the last 96 hours, so those rows would age out of the window.

### Impact of the change

With age 7, uploaded manifests survive the sensor, the load retries and a partner re-delivery, so the daily load stops failing and raw.customs_manifest regains its 2026-12-16 partition; after the re-run, mart.fct_shipments hs_code for those 49 shipments returns to the ~13-15% NULL baseline. Cost of not acting: every future day's manifest is deleted before it is read, so the missing-partition and NULL hs_code damage repeats daily and tier-1 shipment reporting keeps understating customs attributes.

Components touched: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The DPO-77 owner rejects 7 days as insufficient minimisation and the rule is lowered again, re-creating the deletion. | medium | Get DPO sign-off on 7 days before applying; the floor is 1 day (anything under 24h re-creates this failure), and the value must be changed in terraform, never in the console, or the next apply reverts it. |
| The 2026-12-16 load is run twice and WRITE_APPEND duplicates the partition in raw.customs_manifest. | medium | Check that raw.customs_manifest has zero rows for manifest_date = '2026-12-16' immediately before the single re-run, and do not clear the task a second time. |
| The partner re-delivery arrives after the 96-hour window in sql/fct_shipments.sql, so the mart rebuild drops the 2026-12-16 orders instead of filling in hs_code. | medium | Track the re-delivery against roughly 2026-12-20; if it slips, escalate for a reviewed wider-window rebuild rather than hand-editing the mart. |
| The 2026-12-15 NULL hs_code spike (824 of 846) is mistaken for part of this incident and left uninvestigated. | medium | Keep it as a separate escalation; the 2026-12-15 manifest loaded with 0 NULL hs_code, so the lifecycle change does not explain it. |

### How to validate it

| Check | Expected |
|---|---|
| terraform plan after the edit | Exactly one change: google_storage_bucket.partner_drops lifecycle_rule condition.age 0 -> 7, no other resource touched. |
| list_storage_objects prefix customs/manifest_2026121 after the partner re-upload | manifest_20261216.csv present with no DELETED status. |
| query raw.customs_manifest for manifest_date = '2026-12-16' after the re-run | Roughly 740-760 rows, 0 with NULL hs_code, matching the 2026-12-09..2026-12-15 pattern. |
| query mart.fct_shipments for first_scan_ts on 2026-12-16 after the shipment_marts re-run | NULL hs_code drops from 49 of 49 to the ~13-15% baseline. |
| list_storage_objects prefix customs/manifest_2026121 on 2026-12-17 after 02:01Z | manifest_20261217.csv still present, proving the lifecycle sweep no longer deletes the day's file before the load. |

### Rollback

Revert the single line in terraform/storage.tf back to the previous value and re-apply through terraform; do not lower it to 0, since age 0 is the failure. If DPO-77 requires shorter retention, set age = 1 as the floor.

Roll back when: The DPO-77 owner rejects 7 days, or a manifest is still observed deleted before load_manifest reads it after the apply.

### Alternatives not chosen

- Restore age = 30 exactly as before the change.: It removes the root cause but abandons the DPO-77 data-minimisation goal that the change was made for; 7 days meets that goal while still covering the sensor timeout, retries and a re-delivery.
- Add retries or lengthen the sensor timeout in dags/partner_manifest_load.py.: Retries cannot read an object that lifecycle management has already deleted; the deletion mechanism is the root cause and must be fixed in terraform.
- Delete the lifecycle rule entirely.: Broader than the fix needs and drops the retention control the DPO change was meant to introduce; a positive age keeps the control.

### Later

- Code change: Add a plan-time guardrail (e.g. a terraform check or CI policy) that rejects a lifecycle age on any bucket feeding a DAG when it is shorter than that DAG's sensor timeout plus retry window.
- Configuration change: Add a freshness alert on raw.customs_manifest partitions so a missing day is caught by data rather than only by a Composer task failure.
- Escalate: Investigate the separate 2026-12-15 anomaly: raw.customs_manifest has 760 rows with 0 NULL hs_code for that day, yet 824 of 846 mart.fct_shipments rows first scanned that day have NULL hs_code (baseline 13-15%). This is not explained by the lifecycle deletion and is larger than the 12-16 damage.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.validation[2].expected: 740

## Root cause
A terraform apply on 2026-12-15T20:20Z changed the lifecycle rule of gs://nw-partner-drops from age 30 to age 0 (DPO-77 data minimisation). GCS Object Lifecycle Management therefore deleted the freshly uploaded manifest_20261216.csv at 2026-12-16T02:00:56Z, seconds after the existence sensor passed and before load_manifest read it, producing the 404 and the missing partition. [E6] [E11] [E12]

**Trigger:** terraform apply on gcs/nw-partner-drops changing lifecycle_rule condition.age 30 -> 0 (commit message 'storage: data minimisation for partner drops (DPO-77)')

**Failure observed directly:** [E11] [E8] [E17]

## Detection
A real failure with lasting harm: the daily manifest load failed permanently (404 on a file that existed and was then deleted), the 2026-12-16 partition is missing from raw.customs_manifest, and tier-1 mart.fct_shipments rows for 2026-12-16 have NULL hs_code. Nothing recovered on its own and someone must re-deliver the file and re-run the load. [E5] [E11] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-16 manifest was deleted by lifecycle management before the load could read it, the load task failed after all retries and no re-run has occurred, so raw.customs_manifest has no 2026-12-16 partition and downstream mart.fct_shipments rows for that day carry NULL hs_code. [E11] [E15] [E20]

## Impact
The 2026-12-16 customs manifest (46,328 B, ~49 shipments) was never loaded: raw.customs_manifest's latest partition is 2026-12-15, and mart.fct_shipments shows 49 of 49 shipments first scanned on 2026-12-16 with NULL hs_code (824 of 846 on 2026-12-15 also NULL vs ~13-15% baseline). The source object is permanently deleted, so the day cannot be recovered without the partner re-sending the file; until then tier-1 shipment/delivery reporting understates customs attributes for those shipments. [E15] [E20] [E11]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`

Severity rationale: A tier-2 ingestion DAG feeding tier-1 marts is broken: the daily customs manifest for 2026-12-16 was not loaded, leaving raw.customs_manifest without that partition and tier-1 mart.fct_shipments with NULL hs_code for all 49 shipments first scanned that day (plus a spike of NULLs on 2026-12-15). The tier-1 shipment_marts DAG still succeeds, so the gap is silent; no evidence of customer-facing outage, but tier-1 data is incomplete and the failed run is not made good. [E3] [E20] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is a routine P4 notice with no causal link to the GCS lifecycle deletion or the manifest load failure. |

## Causal chain
1. Terraform apply sets the nw-partner-drops lifecycle rule to age 0 (delete immediately), replacing age 30. (2026-12-15T20:20:00Z) [E6] [E17]
2. GCS Object Lifecycle Management deletes all existing manifests in customs/ (20261207-20261215) at the next sweep; those days were already loaded, so no historical loss. (2026-12-15T21:00:00Z) [E8]
3. The partner uploads manifest_20261216.csv as usual; the existence sensor passes at 02:00:50Z. (2026-12-16T01:28:44Z) [E11] [E12]
4. Lifecycle management deletes manifest_20261216.csv 12 seconds after the sensor passed, before load_manifest reads it. (2026-12-16T02:00:56Z) [E11]
5. load_manifest tries 1-3 fail with 404 Not found for the deleted URI; the task fails and the Composer failure alert fires. (2026-12-16T02:11:44Z) [E4] [E1]
6. raw.customs_manifest has no 2026-12-16 partition and mart.fct_shipments rows for that day have NULL hs_code. (2026-12-16T02:40:00Z) [E15] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:20:00Z | terraform apply changes nw-partner-drops lifecycle_rule condition.age 30 -> 0 (DPO-77) | E6 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes the manifests already in customs/ | E8 |
| 2026-12-16T01:28:44Z | partner uploads manifest_20261216.csv (46,328 B) | E11 |
| 2026-12-16T02:00:50Z | wait_for_manifest sensor succeeds | E12 |
| 2026-12-16T02:00:56Z | lifecycle management deletes manifest_20261216.csv | E11 |
| 2026-12-16T02:01:08Z | load_manifest try 1 fails with 404 Not found | E4 |
| 2026-12-16T02:11:44Z | load_manifest try 3 fails; task reaches failed state | E5 |
| 2026-12-16T02:12:44Z | Composer task-failure alert ALR-12160212-034 fires | E1 |

## Hypotheses considered
- **SUPPORTED**: The terraform apply set the nw-partner-drops lifecycle rule to age 0, so lifecycle management deleted manifest_20261216.csv before load_manifest read it.. The apply is logged at 20:20Z, the repo now shows age = 0, the object is recorded DELETED at 02:00:56Z by GCS Object Lifecycle Management, and the load failed with 404 on that exact URI. [E6] [E11] [E17]
- **REFUTED**: The partner did not deliver the 2026-12-16 manifest (late/missing source file, as in INC-2304).. The object was created at 2026-12-16T01:28:44Z with 46,328 B and the existence sensor passed; it was deleted afterwards by lifecycle management, not missing at source. [E11] [E12]
- **REFUTED**: An IAM/permission change on the bucket or service account broke the load (403 masked as 404).. The error is a genuine object-not-found from BigQuery, the only IAM change in the window is a dataViewer grant on dataset mart, and the object listing confirms the file was deleted by lifecycle management. [E5] [E6]

## Confidence and gaps
The trigger (terraform apply age 30 -> 0), the mechanism (lifecycle deletion of the exact object 12 seconds after the sensor passed), and the symptom (404 in load_manifest, missing partition, NULL hs_code downstream) are all directly evidenced and consistent in time.

Missing evidence:
- The exact lifecycle evaluation cadence that caused the sweep at 02:00:56Z is inferred from deletion timestamps, not from a lifecycle config log.
- The magnitude of downstream hs_code NULLs attributable solely to this manifest (vs other causes) is approximate; the 2026-12-15 spike of 824/846 NULLs is not fully explained by the 2026-12-16 deletion alone.

Playbooks used: infra_config_change, data_quality_source, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > "fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - bq/raw.customs_manifest (tier 2, bigquery_table)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > try_number=3 | state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
  > Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E11** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
- **E12** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': '2026-12-15T00:00:00Z', 'limit': 20})
  > try_number=3 | state=failed | duration_s=19
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > task_id=wait_for_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success
- **E15** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35 | 2026-12-15 02:02:35
- **E17** (repo_read_file {'path': 'terraform/storage.tf'})
  > condition { age = 0 }
- **E20** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS shipments, COUNT(*) FILTER (WHERE hs_code IS NULL) AS null_hs_code FROM mart.fct_shipments WHERE first_scan_ts >= '2026-12-13' GROUP BY 1 ORDER BY 1 DESC LIMIT 6"})
  > 2026-12-16 | 49 | 49

## Usage
LLM calls: 14, input tokens: 194169, output tokens: 16492, tool calls: 25 (triage 7), wall time: 72.2s.
