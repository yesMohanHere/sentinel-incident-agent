# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | Cloud Composer task partner_manifest_load.load_manifest (run scheduled__2026-12-15T02:00:00Z) failed after 3 retries with a BigQuery 400: the CSV header field 'hs_tariff_code' does not match the provided schema field 'hs_code' for raw.customs_manifest. |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The upstream producer GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' in the 2026-12-15 daily file (format v2.1, WCO alignment). Our data contract (v2.0) and the fixed BigQuery load schema still expect 'hs_code' with autodetect disabled, so the load fails with a header/schema mismatch. The producer announced the change in MAIL-8812 on 2026-12-08 (7 days' notice vs. our 14-day policy) and the ticket was never actioned. [E11] [E14] [E20]

**Trigger:** GlobalCustoms manifest file format v2.1 effective 2026-12-15: column 'hs_code' renamed to 'hs_tariff_code' (announced in MAIL-8812, first seen in manifest_20261215.csv)

**Failure observed directly:** [E8] [E4]

## Detection
The 02:00Z daily manifest load failed all three retries with a deterministic BigQuery schema/header mismatch, and the 2026-12-15 manifest is still not loaded (raw.customs_manifest stops at 2026-12-14). Nothing self-heals: the producer's new header will keep failing every day until our contract/schema is updated. [E4] [E15]

## Impact
The 2026-12-15 customs manifest (~47 KB, ~740 rows/day typical) is not loaded: raw.customs_manifest still ends at manifest_date 2026-12-14. shipment_marts keeps succeeding hourly, but mart.fct_shipments rows for 2026-12-15 have 0 of 37 populated hs_code values, so the tier-1 shipment mart and delivery KPIs are missing customs enrichment for the new day. If unaddressed, every subsequent daily manifest will fail the same way and the gap will grow. [E15] [E17] [E8]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: Tier-2 ingestion is broken and the tier-1 mart.fct_shipments is silently missing customs enrichment for 2026-12-15 (0 of 37 rows have hs_code), so tier-1 data is incomplete and the daily SLA is breached; no customer-facing outage or wrong values beyond the missing enrichment, hence SEV2 rather than SEV1. [E3] [E17] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, auto-renewing) fired 36 min earlier; unrelated to the customs manifest schema mismatch and no eta-api change is in the causal chain. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1: 'hs_code' renamed to 'hs_tariff_code' effective 2026-12-15 (ticket left in status 'new'). (2026-12-08T22:20:00Z) [E11] [E11]
2. The 2026-12-15 manifest is dropped with the new header; all earlier files still carry 'hs_code'. (2026-12-15T01:25:17Z) [E8] [E8]
3. The 02:00Z DAG loads the file with autodetect=False against the v2.0 contract schema, which still declares 'hs_code'. (2026-12-15T02:00:00Z) [E20] [E14]
4. BigQuery rejects the load with a 400 header/schema mismatch on all three attempts; the task fails and the alert fires. (2026-12-15T02:11:43Z) [E4] [E5]
5. raw.customs_manifest stays at manifest_date 2026-12-14, so mart.fct_shipments rows for 2026-12-15 have no hs_code enrichment. (2026-12-15T02:25:33Z) [E15] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice MAIL-8812: hs_code renamed to hs_tariff_code from 2026-12-15; ticket remains status 'new'. | E11 |
| 2026-12-14T01:33:12Z | Last manifest with the old 'hs_code' header is dropped. | E8 |
| 2026-12-15T01:25:17Z | First manifest with the new 'hs_tariff_code' header is dropped. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with the header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third and final attempt fails; task instance ends in state failed. | E5 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback alert ALR-12150212-034 fires. | E1 |
| 2026-12-15T02:25:33Z | shipment_marts run completes successfully but mart.fct_shipments for 2026-12-15 has 0 of 37 rows with hs_code. | E17 |

## Hypotheses considered
- **SUPPORTED**: Upstream producer renamed the CSV header hs_code -> hs_tariff_code (format v2.1), breaking our v2.0 contract and fixed load schema.. The 2026-12-15 file is the first with the new header, the producer notice MAIL-8812 announced exactly this rename, our contract still declares hs_code, and all three retries failed with the identical header/schema mismatch. [E8] [E11] [E4]
- **REFUTED**: Our own change (DAG, contract or table schema) renamed or retyped the expected column.. No commits to contracts/customs_manifest.yaml in 14 days, no schema change history on raw.customs_manifest, and the recent changes (looker secret rotation, mart dataViewer grant, eta-api deploy) do not touch the manifest load. [E9] [E10] [E6]
- **REFUTED**: Transient BigQuery/platform error that would self-heal on retry.. No status-page incidents in the window, and the error is a deterministic 400 header/schema mismatch reproduced identically on all three attempts. [E7] [E4]

## Confidence and gaps
The structural difference is visible in the data (manifest_20261215.csv header), matches the BigQuery error verbatim, the producer notice explains it, and our contract/schema are demonstrably unchanged. The only gap is that the schema object referenced by the DAG (contracts/customs_manifest.schema.json) is not in the repo, so its exact contents were not read; the error message itself confirms it expects hs_code.

Missing evidence:
- The load schema file contracts/customs_manifest.schema.json referenced by the DAG is not present in the repo (path does not exist in HEAD), so its exact column list could not be inspected; the BigQuery error confirms it expects hs_code.
- No record of anyone triaging MAIL-8812 (ticket still status 'new'), so the internal handling gap is inferred from ticket state only.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 47

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
  > "fired_at": "2026-12-15T02:12:43Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 2/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > try_number=3 | state=failed | duration_s=17
  > Provided Schema does not match Table nw-data-prod:raw.customs_manifest.
- **E6** (list_changes {'start': '2026-12-13T14:12:43Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs'})
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z size=47672B
  > gs://nw-partner-drops/customs/manifest_20261214.csv created=2026-12-14T01:33:12Z
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country / 2026-12-14
- **E9** (repo_log {'path': 'contracts/customs_manifest.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E10** (describe_table {'table': 'raw.customs_manifest'})
  > schema change history:
  (none recorded)
- **E11** (search_tickets {'query': 'customs manifest hs_tariff_code schema change', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E14** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
- **E15** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS tbl, CAST(MAX(manifest_date) AS VARCHAR) AS max_date, COUNT(*) AS rows, CAST(MAX(_load_ts) AS VARCHAR) AS last_load FROM raw.customs_manifest\nUNION ALL SELECT 'mart.fct_shipments', CAST(MAX(CAST(first_scan_ts AS DATE)) AS VARCHAR), COUNT(*), CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments"})
  > raw.customs_manifest | 2026-12-14 | 5133 | 2026-12-14 02:02:57
- **E17** (query_warehouse {'sql': 'SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS rows, COUNT(hs_code) AS with_hs FROM mart.fct_shipments GROUP BY 1 ORDER BY 1 DESC LIMIT 4'})
  > 2026-12-15 | 37 | 0
- **E20** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > autodetect=False,
  > schema_object="contracts/customs_manifest.schema.json"

## Usage
LLM calls: 11, input tokens: 140008, output tokens: 8145, tool calls: 20 (triage 7), wall time: 51.1s.
