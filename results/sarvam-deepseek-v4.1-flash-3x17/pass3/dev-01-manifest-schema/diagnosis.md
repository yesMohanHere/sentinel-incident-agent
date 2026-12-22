# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | The daily Cloud Composer task partner_manifest_load.load_manifest failed after all retries with a BigQuery 400 error: the CSV header field 'hs_tariff_code' does not match the provided schema field 'hs_code' for raw.customs_manifest. The alert fired at 2026-12-15T02:12:43Z; raw.customs_manifest still ends at manifest_date 2026-12-14. |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream producer GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced only 7 days ahead in MAIL-8812, against a 14-day change policy). Our data contract and raw.customs_manifest schema still expect hs_code and the DAG loads with autodetect=False, so the 2026-12-15 file fails to load with a header/schema mismatch. [E11] [E9] [E12]

**Trigger:** GlobalCustoms manifest file format v2.1: column 'hs_code' renamed to 'hs_tariff_code' effective 2026-12-15 (MAIL-8812, 2026-12-08T22:20:00Z)

**Failure observed directly:** [E8] [E4]

## Detection
The load task failed deterministically on all three retries with a header/schema mismatch, and the failure is not self-healing: the 2026-12-15 manifest is still unloaded and the next attempt is only the next scheduled 02:00Z run, while tier-1 marts continue publishing without today's customs data. [E4] [E16] [E19]

## Impact
The 2026-12-15 customs manifest (approx. 740 rows based on prior days) is not loaded into raw.customs_manifest; the table's latest manifest_date is 2026-12-14. shipment_marts keeps succeeding hourly, so mart.fct_shipments and mart.delivery_kpis are published without today's customs data (row_count_fct already 3454 vs 3476 expected) and DQ checks still pass because thresholds are not yet breached. Impact is silent and will persist until the schema is aligned and the day is backfilled. [E16] [E19] [E17]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG is broken and tier-1 marts (mart.fct_shipments, mart.delivery_kpis) are being published without the 2026-12-15 customs manifest, so tier-1 data is stale/degraded with ongoing impact and no automatic recovery; no evidence of customer-facing outage or executive data wrong beyond the missing day, so SEV2 rather than SEV1. [E3] [E16] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days remaining, auto-renewal) is a P4 advisory on an unrelated component; no causal link to the customs manifest schema mismatch. |

## Causal chain
1. GlobalCustoms announces a breaking rename of hs_code to hs_tariff_code effective 2026-12-15, giving 7 days' notice against a 14-day contract policy. (2026-12-08T22:20:00Z) [E11] [E9]
2. The 2026-12-15 manifest is dropped into gs://nw-partner-drops/customs with the new header hs_tariff_code; all earlier files had hs_code. (2026-12-15T01:25:17Z) [E8] [E8]
3. The 02:00Z DAG run loads the file with autodetect=False against the unchanged contract/table schema expecting hs_code, so BigQuery rejects the header on all three tries. (2026-12-15T02:01:11Z) [E12] [E4] [E14]
4. The task reaches failed after retries and the on_failure_callback alert fires; raw.customs_manifest remains at 2026-12-14 while shipment_marts keeps publishing without today's customs data. (2026-12-15T02:12:43Z) [E1] [E16] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice MAIL-8812: hs_code renamed to hs_tariff_code effective 2026-12-15. | E11 |
| 2026-12-14T02:02:57Z | Last successful load: raw.customs_manifest has 723 rows for manifest_date 2026-12-14. | E16 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv uploaded with header hs_tariff_code. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third attempt fails; task instance ends in state failed. | E14 |
| 2026-12-15T02:12:43Z | Alert ALR-12150212-034 fires from the Composer on_failure_callback. | E1 |
| 2026-12-15T02:29:22Z | shipment_marts DQ checks pass with row_count_fct 3454 vs 3476 expected, showing the marts ran without today's customs data. | E19 |

## Hypotheses considered
- **SUPPORTED**: The producer renamed the manifest column hs_code to hs_tariff_code and our contract/table schema still expects hs_code (schema_contract break).. The 2026-12-15 file header shows hs_tariff_code while all earlier files show hs_code; the contract still lists hs_code; the load error names exactly that mismatch; the producer notice MAIL-8812 announces the rename effective 2026-12-15. [E8] [E9] [E11]
- **REFUTED**: Our own DAG or contract change renamed the expected column and broke the load (application_code_defect).. No commits to dags/partner_manifest_load.py in 14 days, the DAG still loads with autodetect=False against the contract, and no change/audit event touches this path. [E10] [E12] [E6]
- **REFUTED**: A transient BigQuery/GCS platform error caused the load failure (gcp_service).. No provider status incidents overlap the window, and the same deterministic header/schema error recurs on all three retries rather than being transient. [E7] [E14]
- **REFUTED**: Other alerts/changes in the window (eta-api TLS expiry notice, eta-api deploy, mart IAM grant, looker secret rotation) contributed to the failure.. Those events concern unrelated components (eta-api, mart IAM, looker secret) and none touches the customs manifest path or its schema. [E2] [E6]

## Confidence and gaps
The structural difference is visible in the data (new header hs_tariff_code vs hs_code in all prior files), matches the exact BigQuery error, and the producer notice announces the rename for exactly this date; our code and contract are unchanged and no provider incident exists.

Missing evidence:
- The actual schema file used by the load (contracts/customs_manifest.schema.json referenced in the DAG) does not exist at HEAD, so the exact schema object applied to raw.customs_manifest could not be inspected directly; the table schema is inferred from the contract and the error message.

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-15T02:12:43Z"
- **E2** (list_alerts {})
  > cloudrun/eta-api: TLS certificate expiry notice
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
- **E6** (list_changes {'start': '2026-12-13T14:12:43Z'})
  > 3 change/audit events in [2026-12-13T14:12:43Z, 2026-12-15T02:40:00Z]:
  > Deployed eta-api revision eta-api-00213-qox
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs'})
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z
  > preview: manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
- **E9** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
  > Producer must give 14 days notice for breaking changes (rename/remove/type change).
- **E10** (repo_log {'path': 'dags/partner_manifest_load.py', 'since': 'now-14d'})
  > (no commits match)
- **E11** (search_tickets {'query': 'customs manifest hs_code hs_tariff_code schema change'})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E12** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > autodetect=False,
- **E14** (list_pipeline_runs {'dag_id': 'partner_manifest_load', 'start': 'now-72h', 'limit': 15})
  > try_number=3 | state=failed
  > try_number=2 | state=up_for_retry
- **E16** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MAX(_load_ts) AS last_load_ts FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 4'})
  > 2026-12-14 | 723 | 2026-12-14 02:02:57
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': 'now-30h', 'limit': 15})
  > shipment_marts.fct_shipments success: 30
- **E19** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 8'})
  > row_count_fct | mart.fct_shipments | PASS | 3454.0 | 3476.0

## Usage
LLM calls: 8, input tokens: 99231, output tokens: 6738, tool calls: 19 (triage 7), wall time: 30.4s.
