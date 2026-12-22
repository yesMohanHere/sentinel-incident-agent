# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | The daily 02:00Z partner_manifest_load DAG failed: task load_manifest could not read gs://nw-partner-drops/customs/manifest_20261216.csv (404 notFound) on all three attempts, so no 2026-12-16 rows were loaded into raw.customs_manifest and the tier-1 marts published shipments with NULL customs attributes. |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The terraform change for DPO-77 set the lifecycle rule on gs://nw-partner-drops to age = 0, so GCS Object Lifecycle Management deletes each partner manifest almost immediately after upload. manifest_20261216.csv was uploaded at 01:28:44Z and deleted at 02:00:56Z, twelve seconds before the 02:01:08Z load attempt read it, producing the 404 on all three retries. [E6] [E18] [E10]

**Trigger:** terraform apply 2026-12-15T20:20:00Z of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (DPO-77) changing lifecycle condition.age 30 -> 0

**Failure observed directly:** [E10] [E8] [E15]

## Detection
The alert is a genuine task failure: load_manifest exhausted all three retries with a 404 on the manifest object, and the underlying cause (a lifecycle rule of age=0 on the drop bucket) is still in place, so the failure will recur every day until it is reverted. Nothing self-healed and no data was recovered. [E4] [E15] [E10]

## Impact
The 2026-12-16 customs manifest was deleted before it could be loaded, so raw.customs_manifest has no 2026-12-16 rows (latest is 2026-12-15, 760 rows). shipment_marts still succeeded and published KPIs, so tier-1 mart.fct_shipments and mart.delivery_kpis carry shipments with NULL hs_code (49/49 on 2026-12-16; 824/846 on 2026-12-15 vs ~13-15% baseline). Because the bucket lifecycle rule remains age=0, every future daily drop will be deleted the same way unless the rule is reverted. [E12] [E20] [E13]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-1 data product is wrong: mart.fct_shipments (tier 1, fed by the tier-1 shipment_marts DAG) published 2026-12-16 shipments with 49/49 NULL hs_code, and 824/846 NULL for 2026-12-15 versus a ~13-15% baseline, while the jobs report success so the gap is silent. The lifecycle rule is still age=0, so the loss repeats daily until reverted. [E20] [E3] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | Cloud Run eta-api TLS certificate expiry notice (P4, 20 days out, automatic renewal) is a routine notice on a downstream service; it has no causal link to the GCS lifecycle deletion or the manifest 404. |

## Causal chain
1. Commit 5d0c990 (DPO-77) changes the partner_drops bucket lifecycle condition from age = 30 to age = 0. (2026-12-15T20:00:00Z) [E18] [E16]
2. Terraform applies the change to gcs/nw-partner-drops, setting the lifecycle rule to age 0. (2026-12-15T20:20:00Z) [E6]
3. GCS Object Lifecycle Management deletes the previously landed manifests (20261207-20261215) from the bucket. (2026-12-15T21:00:00Z) [E8]
4. The partner uploads manifest_20261216.csv; lifecycle deletes it 12 seconds before the load reads it. (2026-12-16T02:00:56Z) [E10] [E10]
5. load_manifest fails with 404 on all three tries and the task ends in state failed, firing the Composer alert. (2026-12-16T02:11:44Z) [E4] [E5]
6. raw.customs_manifest has no 2026-12-16 rows while shipment_marts still succeeds, so tier-1 marts publish shipments with NULL hs_code. (2026-12-16T02:23:49Z) [E12] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:00:00Z | Commit 5d0c990 'storage: data minimisation for partner drops (DPO-77)' changes lifecycle age 30 -> 0 in terraform/storage.tf. | E18 |
| 2026-12-15T20:20:00Z | Terraform apply on gcs/nw-partner-drops sets lifecycle_rule condition.age 30 -> 0. | E6 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes the earlier partner manifests (20261207-20261215). | E8 |
| 2026-12-16T01:28:44Z | Partner uploads customs/manifest_20261216.csv (46328B) to nw-partner-drops. | E10 |
| 2026-12-16T02:00:56Z | GCS Object Lifecycle Management deletes manifest_20261216.csv. | E10 |
| 2026-12-16T02:01:08Z | First load_manifest attempt fails with 404 notFound on the manifest URI. | E4 |
| 2026-12-16T02:11:44Z | Third and final attempt fails; task instance ends in state failed. | E5 |
| 2026-12-16T02:12:44Z | Composer on_failure_callback fires alert ALR-12160212-034. | E1 |

## Hypotheses considered
- **SUPPORTED**: Terraform apply at 2026-12-15T20:20Z (commit 5d0c990, DPO-77) set the nw-partner-drops lifecycle rule to age=0, so GCS Object Lifecycle Management deleted manifest_20261216.csv before the 02:00Z load read it, causing the 404 and the missing 2026-12-16 rows.. The apply event, the age 30 -> 0 diff, the object's creation and lifecycle deletion timestamps (01:28:44Z / 02:00:56Z, 12s before the first 404 at 02:01:08Z) and the absence of 2026-12-16 rows in raw.customs_manifest all line up. [E6] [E10] [E12]
- **REFUTED**: The partner did not deliver the 2026-12-16 manifest (upstream SFTP/vendor delay, as in INC-2304), so the file never existed.. The object exists in the bucket with a creation timestamp of 2026-12-16T01:28:44Z and a valid header and rows; it was deleted by lifecycle management, not never uploaded. [E10] [E10]
- **REFUTED**: A code or contract defect in the DAG or customs_manifest contract points at the wrong object path or filename.. The same naming convention loaded successfully through 2026-12-15 (760 rows), the DAG and contract were not changed in the window, and the object at the exact URI the task requested did exist until lifecycle deleted it. [E12] [E4]
- **REFUTED**: A GCS/BigQuery platform outage caused the notFound error.. No status-page incidents overlap the window and other GCS/BigQuery workloads (shipment_marts) ran successfully throughout. [E7] [E13]

## Confidence and gaps
The trigger (terraform apply age 30 -> 0), the mechanism (lifecycle deletion of the exact object 12 seconds before the first 404) and the downstream gap are each directly observed in evidence. One residual uncertainty: the 2026-12-15 null hs_code spike (824/846) is not fully explained by the 12-16 deletion alone and may indicate the mart reads the drop bucket directly; the shipment_marts SQL was not read.

Missing evidence:
- The shipment_marts SQL join to customs data was not inspected, so it is unconfirmed whether the 2026-12-15 hs_code null spike (824/846) comes from the same lifecycle deletion or a separate path.
- No metric series for bucket object counts or lifecycle deletions was retrieved; the deletion evidence is object metadata only.

Playbooks used: infra_config_change, api_dependency, application_code_defect, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-16T02:12:44Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > try_number=3 | state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E7** (get_service_health {'start': '2026-12-15T02:12:44Z'})
  > No status-page incidents overlapping [2026-12-15T02:12:44Z, 2026-12-16T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E10** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_20261216'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > created=2026-12-16T01:28:44Z size=46328B
- **E12** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS tbl, CAST(manifest_date AS VARCHAR) AS d, COUNT(*) AS n FROM raw.customs_manifest GROUP BY 1,2 ORDER BY 2 DESC LIMIT 6"})
  > raw.customs_manifest | 2026-12-15 | 760
- **E13** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > shipment_marts.publish_kpis success: 27
  > shipment_marts.fct_shipments success: 27
- **E15** (repo_read_file {'path': 'terraform/storage.tf'})
  > condition { age = 0 }
- **E16** (repo_log {'path': 'terraform/storage.tf', 'since': '2026-12-01T00:00:00Z', 'limit': 10})
  > storage: data minimisation for partner drops (DPO-77)
- **E18** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > -    condition { age = 30 }
- **E20** (query_warehouse {'sql': 'SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS n, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs FROM mart.fct_shipments GROUP BY 1 ORDER BY 1 DESC LIMIT 5'})
  > 2026-12-16 | 49 | 49
  > 2026-12-15 | 846 | 824

## Usage
LLM calls: 10, input tokens: 144530, output tokens: 11815, tool calls: 20 (triage 7), wall time: 52.9s.
