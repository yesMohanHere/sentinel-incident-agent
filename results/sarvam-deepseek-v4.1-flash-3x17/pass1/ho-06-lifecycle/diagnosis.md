# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12160212-034 fired 2026-12-16T02:12:44Z; investigated at 2026-12-16T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | The daily 02:00Z Composer DAG partner_manifest_load failed: task load_manifest could not read gs://nw-partner-drops/customs/manifest_20261216.csv (404 notFound) on all three attempts, so raw.customs_manifest has no 2026-12-16 partition. |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s), 2 quote(s) re-aligned to source text |

## Root cause
The terraform apply of commit 5d0c990 (DPO-77 'data minimisation') changed the lifecycle rule on gcs/nw-partner-drops from condition age = 30 to age = 0 with action Delete. GCS Object Lifecycle Management therefore deleted the partner's manifest_20261216.csv at 2026-12-16T02:00:56Z, seconds after wait_for_manifest succeeded and before load_manifest read it, causing the 404 on all retries. [E12] [E6] [E11]

**Trigger:** terraform apply 2026-12-15T20:20:00Z of commit 5d0c99019e653ec561d4a7e325baee2917b91b0a (storage: data minimisation for partner drops (DPO-77))

**Failure observed directly:** [E11] [E12] [E6]

## Detection
The alert is a genuine task failure: load_manifest exhausted all 3 retries with 404 notFound on the day's manifest, and the object is permanently gone, so the pipeline cannot self-recover and the same failure will recur at the next 02:00Z run. [E1] [E5] [E11]

## Impact
raw.customs_manifest has no 2026-12-16 partition (latest is 2026-12-15, 760 rows; ~750 rows/day expected). shipment_marts keeps succeeding hourly and its DQ checks still PASS, so the gap is silent: mart.fct_shipments rows for 2026-12-16 (49 so far) carry no customs enrichment (hs_code null). The manifest object is permanently deleted, so the day's customs data cannot be re-loaded without the partner re-sending it, and the same deletion will recur at the next 02:00Z run unless the lifecycle rule is reverted. [E13] [E18] [E19]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG is broken and the tier-1 marts (mart.fct_shipments, mart.delivery_kpis) are missing the day's customs enrichment; the source object is permanently deleted so the day's data cannot be reloaded without the partner, and the failure will repeat daily until the lifecycle rule is reverted. External impact is limited so far, hence SEV2 rather than SEV1. [E3] [E11] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12160134-713 | separate | eta-api TLS certificate expiry notice (20 days left, automatic renewal) is a low-priority P4 notice on a component 4 hops downstream; it fired 38 min before the manifest failure and has no causal link to the missing GCS object. |

## Causal chain
1. Commit 5d0c990 changes the partner_drops bucket lifecycle condition from age = 30 to age = 0 with a Delete action. (2026-12-15T20:00:00Z) [E12] [E9]
2. Terraform apply lands the new lifecycle rule on gcs/nw-partner-drops. (2026-12-15T20:20:00Z) [E6]
3. GCS Object Lifecycle Management deletes all existing customs/ objects, including manifests 20261207-20261215. (2026-12-15T21:00:00Z) [E8]
4. The partner delivers manifest_20261216.csv on time; wait_for_manifest succeeds, then the object is deleted by lifecycle management at 02:00:56Z. (2026-12-16T01:28:44Z) [E11] [E11] [E16]
5. load_manifest tries 1-3 fail with 404 notFound on the deleted URI and the task reaches state failed, firing the alert. (2026-12-16T02:11:44Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T20:00:00Z | Commit 5d0c990 changes partner_drops lifecycle condition age 30 -> 0 (DPO-77). | E9 |
| 2026-12-15T20:20:00Z | Terraform apply lands the lifecycle rule on gcs/nw-partner-drops. | E6 |
| 2026-12-15T21:00:00Z | GCS Object Lifecycle Management deletes existing customs/ manifests. | E8 |
| 2026-12-16T01:28:44Z | Partner delivers manifest_20261216.csv (46,328 B, correct header). | E11 |
| 2026-12-16T02:00:56Z | manifest_20261216.csv deleted by GCS Object Lifecycle Management. | E11 |
| 2026-12-16T02:01:08Z | load_manifest try 1 fails with 404 notFound. | E4 |
| 2026-12-16T02:11:44Z | load_manifest try 3 fails; task reaches failed state. | E4 |
| 2026-12-16T02:12:44Z | Alert ALR-12160212-034 fires from the Composer on_failure_callback. | E1 |

## Hypotheses considered
- **SUPPORTED**: The 2026-12-15T20:20Z terraform apply set the partner-drops lifecycle condition.age to 0, so GCS deleted the day's manifest before load_manifest read it.. The diff shows age 30 -> 0, the apply is logged, the object listing shows manifest_20261216.csv created at 01:28:44Z and deleted at 02:00:56Z by GCS Object Lifecycle Management, and the 404s start at 02:01:08Z. [E12] [E11] [E4]
- **REFUTED**: The partner failed to deliver the 2026-12-16 manifest (late or missing drop).. The object exists in the bucket listing with a creation timestamp of 2026-12-16T01:28:44Z and a valid header, and wait_for_manifest succeeded before the deletion. [E11] [E16]
- **REFUTED**: The partner changed the file name or layout so the DAG looked for a path that no longer exists.. The object name matches the expected pattern and its header row matches the contract; the failure is a notFound on the exact expected URI, not a parse or column error. [E11] [E4]
- **REFUTED**: The eta-api TLS expiry notice and slow-BigQuery warnings are part of this incident.. The TLS notice is a P4 notice with automatic renewal on a component 4 hops downstream, and the slow-BQ warnings predate the manifest failure with no causal link; no status-page incidents were reported. [E2] [E7]

## Confidence and gaps
The causal chain is directly observed end to end: the diff shows age 30 -> 0, the apply is logged, the object listing shows the manifest created and then deleted by GCS Object Lifecycle Management 12 seconds before the first 404, and the DAG failure follows immediately. No competing cause is supported.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 750

Playbooks used: infra_config_change, data_quality_source, schema_contract, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-16T02:00:00Z).
  > "fired_at": "2026-12-16T02:12:44Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T22:12:44Z', 'limit': 25})
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
  > 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T14:12:44Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 404 Not found: URI gs://nw-partner-drops/customs/manifest_20261216.csv (reason: notFound)
- **E6** (list_changes {'start': '2026-12-14T14:12:44Z'})
  > storage: data minimisation for partner drops (DPO-77)
  > Apply: google_storage_bucket.partner_drops lifecycle_rule condition.age 30 -\> 0
- **E7** (get_service_health {'start': '2026-12-15T02:12:44Z'})
  > No status-page incidents overlapping [2026-12-15T02:12:44Z, 2026-12-16T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/'})
  > status=DELETED at 2026-12-15T21:00:00Z by GCS Object Lifecycle Management
- **E9** (repo_log {'path': 'terraform', 'since': 'now-72h', 'limit': 10})
  > storage: data minimisation for partner drops (DPO-77)
- **E11** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > status=DELETED at 2026-12-16T02:00:56Z by GCS Object Lifecycle Management
  > gs://nw-partner-drops/customs/manifest_20261216.csv created=2026-12-16T01:28:44Z size=46328B
  > preview: manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country
- **E12** (repo_show {'commit': '5d0c99019e653ec561d4a7e325baee2917b91b0a'})
  > -    condition { age = 30 }
  > +    condition { age = 0 }
- **E13** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS tbl, CAST(manifest_date AS VARCHAR) AS d, COUNT(*) AS n FROM raw.customs_manifest GROUP BY 1,2 ORDER BY 2 DESC LIMIT 6"})
  > raw.customs_manifest | 2026-12-15 | 760
- **E16** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': 'now-72h', 'limit': 15})
  > partner_manifest_load.load_manifest failed: 1
  > oad | task_id=wait_for_manifest | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success | durat
- **E18** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 12'})
  > row_count_fct | mart.fct_shipments | PASS | 3498.0 | 3509.0
- **E19** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS scan_day, COUNT(*) AS rows, COUNT(*) FILTER (WHERE hs_code IS NULL) AS hs_code_null, MAX(updated_at) AS max_updated FROM mart.fct_shipments WHERE first_scan_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1 DESC"})
  > 2026-12-16 | 49 | 49 | 2026-12-16 02:23:49

## Usage
LLM calls: 8, input tokens: 120717, output tokens: 8765, tool calls: 19 (triage 7), wall time: 30.6s.
