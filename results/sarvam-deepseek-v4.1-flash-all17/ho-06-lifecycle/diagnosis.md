# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-752 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A Terraform apply on gs://nw-partner-drops changed the bucket lifecycle rule condition.age from 30 to 0 (DPO-77 data minimisation). With age 0, GCS Object Lifecycle Management deleted every object in customs/ at the next sweep, including manifest_20261216.csv at 02:00:56Z — six seconds after the GCSObjectExistenceSensor succeeded and four seconds before load_manifest started — so the BigQuery load got 404 notFound on all three attempts. [E5] [E11] [E3]

**Trigger:** terraform_apply on gcs/nw-partner-drops at 2026-12-15T20:20:00Z: lifecycle_rule condition.age 30 -> 0 (commit 'storage: data minimisation for partner drops (DPO-77)')

## Detection
The alert is a genuine task failure: load_manifest exhausted all 3 retries with a 404 on the day's manifest object, and the object was deleted by GCS Object Lifecycle Management seconds after the existence sensor passed. The day's data is missing from raw.customs_manifest and the source file no longer exists, so the system will not self-recover. [E4] [E11] [E14]

## Impact
raw.customs_manifest has no rows for manifest_date 2026-12-16 (latest is 2026-12-15, 760 rows), so today's shipments lack customs manifest attributes in mart.fct_shipments and mart.delivery_kpis. All historical manifest files (2026-12-07 through 2026-12-15) were also deleted from gs://nw-partner-drops, so the raw load cannot be replayed from the drop bucket. Downstream shipment_marts tasks still report success, so the data gap is not surfaced by DQ.

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-2 ingestion DAG partner_manifest_load is broken and its tier-1 downstream (shipment_marts -> mart.fct_shipments, mart.delivery_kpis) is now missing the 2026-12-16 customs manifest data while still reporting success, so the gap is silent. The source object was deleted, so recovery requires operator action (restore lifecycle retention and re-deliver the file); no evidence of broad customer-facing outage beyond the missing day's manifest attributes.

## Causal chain
1. Terraform apply sets the partner drop bucket lifecycle rule age from 30 to 0, making all objects immediately eligible for deletion. (2026-12-15T20:20:00Z) [E5] [E5]
2. GCS Object Lifecycle Management deletes all historical customs manifest objects (20261207-20261215) at the 21:00Z sweep. (2026-12-15T21:00:00Z) [E7]
3. Partner uploads manifest_20261216.csv at 01:28:44Z; the GCSObjectExistenceSensor sees it and succeeds at 02:00:50Z. (2026-12-16T02:00:50Z) [E11] [E12]
4. Lifecycle management deletes manifest_20261216.csv at 02:00:56Z, between sensor success and load start. (2026-12-16T02:00:56Z) [E11]
5. load_manifest tries 1-3 fail with 404 notFound on the deleted URI; task reaches failed after retries. (2026-12-16T02:11:44Z) [E3] [E4]
6. raw.customs_manifest has no 2026-12-16 partition; downstream shipment_marts still succeeds, leaving a silent gap in tier-1 marts. (2026-12-16T02:23:49Z) [E14] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:20:00Z | Terraform apply on gcs/nw-partner-drops changes lifecycle_rule condition.age 30 -> 0 (DPO-77). | E5 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes all customs manifest objects 20261207-20261215. | E7 |
| 2026-12-16T01:28:44Z | Partner uploads customs/manifest_20261216.csv (46,328 B). | E11 |
| 2026-12-16T02:00:50Z | wait_for_manifest GCS sensor succeeds. | E12 |
| 2026-12-16T02:00:56Z | Lifecycle management deletes manifest_20261216.csv. | E11 |
| 2026-12-16T02:01:08Z | load_manifest try 1/3 fails with 404 notFound. | E3 |
| 2026-12-16T02:11:44Z | load_manifest try 3/3 fails; task state failed. | E4 |
| 2026-12-16T02:12:44Z | Alert ALR-12160212-752 fires from Composer on_failure_callback. | E1 |

## Hypotheses considered
- **SUPPORTED**: Terraform lifecycle rule change (age 30 -> 0) on gs://nw-partner-drops caused GCS Object Lifecycle Management to delete the manifest between sensor success and load, producing the 404.. The apply is logged at 20:20Z, the object is recorded as deleted by GCS Object Lifecycle Management at 02:00:56Z, and the load errors are 404 notFound on that exact URI. [E5] [E11] [E3]
- **REFUTED**: Partner (GlobalCustoms) failed to deliver the 2026-12-16 manifest, as in the prior SFTP outage INC-2304.. The object was created at 01:28:44Z and the existence sensor succeeded at 02:00:50Z; it was deleted by lifecycle management, not never delivered. [E11] [E12]
- **REFUTED**: A schema/data-contract change or bad values in the manifest broke the load.. The failure is a 404 notFound on the object URI, not a parse or schema error, and the object preview shows the expected header matching the contract. [E4] [E11]
- **REFUTED**: A GCP platform incident or IAM/permission change on the bucket prevented reading the object.. No status-page incidents overlap the window, and no IAM change on the bucket appears in the change log; the object was deleted by lifecycle management. [E6] [E11]

## Confidence and gaps
The trigger (terraform apply age 30 -> 0), the deletion event (GCS Object Lifecycle Management at 02:00:56Z), the sensor/load timing gap, and the 404 errors all line up with exact timestamps and the same object URI. The only gaps are the terraform source location and the approval record for DPO-77, which do not affect the causal mechanism.

Missing evidence:
- The Terraform source defining the partner_drops lifecycle rule is not in the platform repo (repo_grep found no lifecycle_rule/partner_drops), so the exact config diff could not be inspected.
- No ticket approving DPO-77 was found in the ticket store, so the change's authorisation is unverified.
- No DQ check appears to have flagged the missing 2026-12-16 manifest partition in raw.customs_manifest, so the silent downstream gap could not be confirmed via DQ results.

## Security notes
- None.

## Evidence cited
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found
- **E4** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > try_number=3 | state=failed | duration_s=19
- **E5** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -> 0
  > lifecycle_rule condition.age 30 -> 0
  > storage: data minimisation for partner drops (DPO-77)
- **E6** (get_service_health {'start': '2026-12-15T02:12:44Z'})
  > No status-page incidents overlapping [2026-12-15T02:12:44Z, 2026-12-16T02:40:00Z]
- **E7** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E11** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
  > manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country
- **E12** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': '2026-12-14T00:00:00Z', 'limit': 20})
  > task_id=wait_for_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success
- **E14** (query_warehouse {'sql': 'SELECT manifest_date, count(*) AS rows, max(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 8'})
  > 2026-12-15 | 760 | 2026-12-15 02:02:35
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T20:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 7

## Usage
LLM calls: 6, input tokens: 71981, output tokens: 5931, tool calls: 17 (triage 6), wall time: 26.9s.
