# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Task partner_manifest_load.load_manifest (run scheduled__2026-12-15T02:00:00Z) failed after 3 tries with a BigQuery 400 error: the CSV header field 'hs_tariff_code' does not match the provided schema field 'hs_code' for raw.customs_manifest. The alert fired at 2026-12-15T02:12:43Z and no 2026-12-15 rows were loaded. |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The partner GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08). Our loader still uses a fixed schema_object expecting hs_code with autodetect=False, so the 2026-12-15 file is rejected by BigQuery with a header/schema mismatch and no rows load. [E11] [E14] [E12]

**Trigger:** Partner GlobalCustoms manifest file format v2.1: column 'hs_code' renamed to 'hs_tariff_code' effective 2026-12-15 (MAIL-8812, 2026-12-08T22:20:00Z)

**Failure observed directly:** [E8] [E4]

## Detection
The Composer task failed all three retries with a BigQuery 400 schema/header mismatch, and the 2026-12-15 manifest partition is absent from raw.customs_manifest while the file sits unloaded in the bucket. The DAG has catchup=False and loads only manifest_{{ ds_nodash }}.csv, so the gap will not self-heal and downstream tier-1 marts are already missing customs attributes for 2026-12-15 shipments. [E4] [E15] [E14]

## Impact
The 2026-12-15 customs manifest (47,672 B) is in the bucket but not loaded; raw.customs_manifest stops at 2026-12-14. Downstream shipment_marts runs still succeed, so mart.fct_shipments and mart.delivery_kpis silently lack hs_code/customs attributes for 2026-12-15 shipments (37 shipments first-scanned 2026-12-15 all have null hs_code). The not_null_hs_code DQ check still reports PASS, so the gap is not caught by monitoring, and the daily DAG will fail again tomorrow without a contract fix. [E19] [E18] [E8]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG is broken and its daily partition is missing, so the tier-1 marts mart.fct_shipments and mart.delivery_kpis are stale/incomplete for 2026-12-15 customs attributes (37 shipments with null hs_code). The failure will repeat daily until the contract is updated, putting tier-1 data freshness at risk; external customer impact is not yet demonstrated. [E3] [E19] [E14]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | Cloud Run eta-api TLS certificate expiry notice (20 days, auto-renewal) is a P4 advisory with no causal link to the manifest CSV header mismatch. |

## Causal chain
1. Partner GlobalCustoms announces manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15. (2026-12-08T22:20:00Z) [E11]
2. The 2026-12-15 manifest is dropped into nw-partner-drops with the new header hs_tariff_code. (2026-12-15T01:25:17Z) [E8]
3. The DAG loads the file with autodetect=False against a fixed schema_object/table schema that still expects hs_code. (2026-12-15T02:01:11Z) [E14] [E12]
4. BigQuery rejects the load with a 400 header/schema mismatch on all three retries; the task fails and the alert fires. (2026-12-15T02:11:43Z) [E4] [E1]
5. No 2026-12-15 partition lands in raw.customs_manifest, so downstream tier-1 marts lack customs attributes for those shipments. (2026-12-15T02:29:22Z) [E15] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | Partner email MAIL-8812 announces hs_code -> hs_tariff_code rename effective 2026-12-15. | E11 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv created in nw-partner-drops with the new hs_tariff_code header. | E8 |
| 2026-12-15T02:01:11Z | First load_manifest attempt fails with the BigQuery 400 header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third and final attempt fails; task instance reaches state failed. | E5 |
| 2026-12-15T02:12:43Z | Composer task-failure alert ALR-12150212-034 fires. | E1 |
| 2026-12-15T02:29:22Z | shipment_marts DQ checks pass while mart.fct_shipments has 37 shipments for 2026-12-15 with null hs_code. | E19 |

## Hypotheses considered
- **SUPPORTED**: Partner renamed the manifest column hs_code -> hs_tariff_code effective 2026-12-15; our fixed schema rejects the new header.. The 2026-12-15 file header shows hs_tariff_code while earlier files show hs_code, the partner notice announces the rename, and the BigQuery error names exactly that mismatch. [E8] [E11] [E4]
- **REFUTED**: Our own change to the DAG or contracts/customs_manifest.yaml renamed the expected field.. No commits to the DAG or contract in 14 days and no schema change history on raw.customs_manifest; the DAG still references the fixed schema_object. [E10] [E9] [E12]
- **REFUTED**: A malformed or wrong-version file was dropped by the partner rather than a deliberate contract change.. The rename is deliberate and pre-announced in MAIL-8812, and the new header matches the announced format v2.1. [E11] [E8]
- **REFUTED**: BigQuery service-side failure caused the load error.. The 400 is a client-side schema/header mismatch, no status-page incidents overlap, and only this workload fails. [E7] [E5]

## Confidence and gaps
The error text, the file header diff between 2026-12-14 and 2026-12-15, the partner notice, and the absence of our own code/schema changes all agree on the mechanism. Residual uncertainty is limited to the exact row-level downstream impact because the DQ check does not measure the missing partition.

Missing evidence:
- No direct query of mart.delivery_kpis to quantify how many KPI rows are affected by the missing 2026-12-15 customs attributes.
- No confirmation of whether any consumer has an SLA on raw.customs_manifest freshness that is now breached.

Playbooks used: schema_contract, application_code_defect, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-15T02:12:43Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > CSV table references column position 2, but line sta
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z | dag_id=partner_manifest_load
  > google.api_core.exceptions.BadRequest: 400 Error while reading data
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z size=47672B
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
- **E9** (repo_log {'path': 'contracts/customs_manifest.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E10** (repo_log {'path': 'dags/partner_manifest_load.py', 'since': 'now-14d'})
  > (no commits match)
- **E11** (search_tickets {'query': 'customs manifest hs_tariff_code schema change partner', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > Manifest file format v2.1 - effective 2026-12-15
- **E12** (describe_table {'table': 'raw.customs_manifest'})
  > hs_code VARCHAR
  > schema change history:
- **E14** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > catchup=False,
  > schema_object="contracts/customs_manifest.schema.json"
  > autodetect=False,
- **E15** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MIN(_load_ts) AS first_load, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 10'})
  > 2026-12-14 | 723 | 2026-12-14 02:02:57 | 2026-12-14 02:02:57
- **E18** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 15'})
  > not_null_hs_code | mart.fct_shipments | PASS | 0.0 | 0.02
- **E19** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS scan_date, COUNT(*) AS shipments, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs_code FROM mart.fct_shipments WHERE first_scan_ts >= TIMESTAMP '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1 DESC"})
  > 2026-12-15 | 37 | 37

## Usage
LLM calls: 9, input tokens: 120119, output tokens: 8024, tool calls: 20 (triage 7), wall time: 31.8s.
