# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Task partner_manifest_load.load_manifest failed on all 3 tries with 404 Not found for gs://nw-partner-drops/customs/manifest_20261216.csv; raw.customs_manifest has no 2026-12-16 partition (max manifest_date 2026-12-15). |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The terraform apply at 2026-12-15T20:20Z (commit 5d0c990, DPO-77 data minimisation) changed the lifecycle rule on gs://nw-partner-drops from age=30 to age=0, so GCS Object Lifecycle Management deletes each partner manifest almost immediately after upload. manifest_20261216.csv was uploaded at 01:28:44Z and deleted at 02:00:56Z, 56 seconds after the 02:00Z DAG run started, so load_manifest could not read it. [E15] [E6] [E13]

**Trigger:** terraform apply 2026-12-15T20:20:00Z of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (DPO-77) setting lifecycle condition age 30 -> 0

**Failure observed directly:** [E9] [E8]

## Detection
The Composer task failed after all retries with a 404 on the manifest object, and the object was deleted by GCS Object Lifecycle Management 56 seconds after the run started. The lifecycle rule (age=0) is still in place, so the loss is not self-healing and tomorrow's manifest will be deleted the same way. [E1] [E9] [E15]

## Impact
The 2026-12-16 customs manifest (46,328 B, uploaded 01:28:44Z) was deleted before it could be loaded, so raw.customs_manifest stops at manifest_date 2026-12-15 and the customs attributes (hs_code) for that day are missing from mart.fct_shipments (1,282 of 3,500 rows null hs_code) while ops.dq_results still reports PASS. All historical manifests 20261207-20261215 were also purged from the bucket. If the age=0 rule stays, every future daily drop will be deleted within minutes of upload. [E9] [E12] [E8]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-2 ingestion DAG is broken and the 2026-12-16 customs manifest is permanently lost from the bucket; the tier-1 marts (mart.fct_shipments, mart.delivery_kpis) still run but now carry 1,282 of 3,500 rows with null hs_code and all DQ checks still PASS, so the gap is silent downstream. Ongoing until the lifecycle rule is corrected. [E3] [E19] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | Cloud Run eta-api TLS certificate expiry notice (20 days left, auto-renew) is a routine P4 notice on a different component; the causal chain (GCS lifecycle deletion of the partner manifest) does not explain it. |

## Causal chain
1. Commit 5d0c990 (DPO-77) changes the partner_drops bucket lifecycle rule from age=30 to age=0 and is applied by terraform-ci at 2026-12-15T20:20Z. (2026-12-15T20:20:00Z) [E15] [E6]
2. GCS Object Lifecycle Management purges the existing manifests (20261207-20261215) at 21:00Z. (2026-12-15T21:00:00Z) [E8]
3. Partner uploads manifest_20261216.csv at 01:28:44Z; the 02:00Z DAG run starts and the object is deleted at 02:00:56Z, before the load reads it. (2026-12-16T02:00:56Z) [E9]
4. All three load_manifest tries fail with 404 notFound and the task reaches state failed, firing the alert. (2026-12-16T02:11:44Z) [E4] [E5]
5. raw.customs_manifest has no 2026-12-16 partition; shipment_marts still succeeds, leaving 1,282 of 3,500 fct_shipments rows with null hs_code while DQ checks PASS. (2026-12-16T02:27:29Z) [E12] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:00:00Z | Commit 5d0c990 'storage: data minimisation for partner drops (DPO-77)' changes lifecycle age 30 -> 0 | E13 |
| 2026-12-15T20:20:00Z | Terraform apply of the lifecycle rule change on gs://nw-partner-drops | E6 |
| 2026-12-15T21:00:00Z | GCS lifecycle management deletes the historical customs manifests | E8 |
| 2026-12-16T01:28:44Z | Partner uploads customs/manifest_20261216.csv (46,328 B) | E9 |
| 2026-12-16T02:00:56Z | GCS lifecycle management deletes manifest_20261216.csv, 56 s after the DAG run started | E9 |
| 2026-12-16T02:01:08Z | First load_manifest try fails with 404 notFound | E4 |
| 2026-12-16T02:11:44Z | Third try fails; task reaches failed state | E4 |
| 2026-12-16T02:12:44Z | Alert ALR-12160212-034 fires | E1 |

## Hypotheses considered
- **SUPPORTED**: Terraform lifecycle rule age=0 on gs://nw-partner-drops deletes the manifest before the DAG reads it. The diff shows age 30 -> 0, the apply is logged at 20:20Z, and the object listing shows manifest_20261216.csv created 01:28:44Z and deleted by lifecycle management at 02:00:56Z, matching the 404s. [E15] [E9]
- **REFUTED**: Partner did not deliver the manifest or delivered it late. The object exists in the bucket listing with a normal upload time and size; it was deleted after upload, not missing. [E9]
- **REFUTED**: DAG or contract code points at the wrong object path/name. The 404 URI matches the partner's actual upload path customs/manifest_20261216.csv, and no code change to the DAG or contract appears in the change list. [E4] [E9]
- **REFUTED**: Google Cloud / GCS outage caused the 404. No status-page incidents overlap the window, and the deletion is explicitly attributed to our bucket's lifecycle management. [E7] [E9]

## Confidence and gaps
The terraform diff, the apply event, the object creation/deletion timestamps and the 404 error messages line up exactly; the only gap is whether the partner can re-send the lost manifest.

Missing evidence:
- No ticket or notice found announcing that DPO-77 would break the 02:00Z load; whether the partner can re-send manifest_20261216.csv is unknown.
- No direct measurement of the lifecycle rule's current state beyond the terraform apply record and the observed deletions.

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
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv
  > URI gs://nw-partner-drops/customs/manifest_20261216.csv
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > state=failed | duration_s=19
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E7** (get_service_health {'start': '2026-12-15T02:12:44Z'})
  > No status-page incidents overlapping
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E9** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_20261216'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > created=2026-12-16T01:28:44Z size=46328B uploader=[MASKED:email] status=DELETED at 2026-12-16T02:00:56Z
  > created=2026-12-16T01:28:44Z size=46328B
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z
  > by GCS Object Lifecycle Management
- **E12** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS tbl, max(manifest_date) AS max_date, count(*) AS rows, max(_load_ts) AS last_load FROM raw.customs_manifest"})
  > raw.customs_manifest | 2026-12-15 | 5203 | 2026-12-15 02:02:35
- **E13** (repo_log {'path': 'terraform', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > storage: data minimisation for partner drops (DPO-77)
- **E15** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > +    condition { age = 0 }
  > -    condition { age = 30 }
+    condition { age = 0 }
- **E19** (query_warehouse {'sql': "SELECT 'dq' AS src, check_name AS k, status AS v, count(*) AS n, max(run_ts) AS ts FROM ops.dq_results WHERE run_ts > '2026-12-15T00:00:00Z' GROUP BY 1,2,3 UNION ALL SELECT 'fct', 'rows_with_null_hs_code', CAST(count(*) AS VARCHAR), count(*), max(updated_at) FROM mart.fct_shipments WHERE hs_code IS NULL UNION ALL SELECT 'fct', 'total_rows', CAST(count(*) AS VARCHAR), count(*), max(updated_at) FROM mart.fct_shipments", 'max_rows': 30})
  > fct | rows_with_null_hs_code | 1282 | 1282 | 2026-12-16 02:23:49
  > dq | not_null_hs_code | PASS | 27 | 2026-12-16 02:27:29

## Usage
LLM calls: 9, input tokens: 114679, output tokens: 6851, tool calls: 19 (triage 7), wall time: 28.8s.
