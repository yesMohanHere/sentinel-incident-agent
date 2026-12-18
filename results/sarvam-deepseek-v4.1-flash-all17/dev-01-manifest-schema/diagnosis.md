# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-752 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The partner GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced 2026-12-08, only 7 days vs the contract's 14-day breaking-change policy). Our DAG loads with an explicit schema_object and autodetect=False against a contract that still declares hs_code, so the new header fails the BigQuery load on every retry. [E7] [E10] [E11]

**Trigger:** GlobalCustoms manifest file format v2.1 (MAIL-8812, effective 2026-12-15): column 'hs_code' renamed to 'hs_tariff_code' in daily manifest files

## Detection
The 02:00Z run of partner_manifest_load failed all three retries with a deterministic BigQuery schema mismatch (CSV header 'hs_tariff_code' vs schema field 'hs_code'), and raw.customs_manifest still ends at manifest_date 2026-12-14. The failure will repeat daily until the contract/schema is updated, so impact is ongoing and the system will not self-recover. [E3] [E12] [E4]

## Impact
The 2026-12-15 customs manifest (47,672 B, ~thousands of rows) was not loaded: raw.customs_manifest max manifest_date is 2026-12-14 and last load 2026-12-14T02:02:57Z. Because mart.fct_shipments LEFT JOINs raw.customs_manifest on tracking_id and exposes hs_code, today's shipments in the tier-1 mart carry no customs tariff enrichment; shipment_marts tasks continue to succeed hourly and ops.dq_results shows not_null_hs_code PASS, so the gap is not being flagged. If unaddressed, every subsequent daily manifest will fail the same way and the customs enrichment will stay stale.

Affected components: `composer/partner_manifest_load`, `gcs/nw-partner-drops`, `bq/raw.customs_manifest`, `bq/mart.fct_shipments`, `composer/shipment_marts`

Severity rationale: Tier-2 DAG partner_manifest_load is broken and tier-1 mart.fct_shipments (via shipment_marts) loses its customs hs_code enrichment for 2026-12-15; the mart itself still runs hourly, so this is a degraded tier-1 data set with SLA at risk rather than a full outage.

## Causal chain
1. Partner GlobalCustoms renames the manifest column hs_code -> hs_tariff_code effective 2026-12-15, announced 2026-12-08 with 7 days notice against a 14-day contract policy. (2026-12-08T22:20:00Z) [E10] [E9]
2. The 2026-12-15 manifest file lands in gs://nw-partner-drops/customs/ with the new header hs_tariff_code. (2026-12-15T01:25:17Z) [E7]
3. The DAG loads with an explicit schema_object and autodetect=False, and the contract still declares hs_code, so BigQuery rejects the CSV header. (2026-12-15T02:01:11Z) [E11] [E9] [E3]
4. All three retries fail and the task instance ends in state failed, firing the Composer on_failure_callback alert. (2026-12-15T02:11:43Z) [E4] [E1]
5. raw.customs_manifest stays at manifest_date 2026-12-14, so mart.fct_shipments (LEFT JOIN on tracking_id) has no customs hs_code for 2026-12-15. (2026-12-15T02:40:00Z) [E12] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice MAIL-8812: hs_code renamed to hs_tariff_code effective 2026-12-15 (7 days notice). | E10 |
| 2026-12-14T01:33:12Z | Last manifest with the old hs_code header (manifest_20261214.csv) is dropped and loaded successfully. | E7 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv arrives with header hs_tariff_code. | E7 |
| 2026-12-15T02:01:11Z | First load attempt fails: CSV header 'hs_tariff_code' does not match schema field 'hs_code'. | E3 |
| 2026-12-15T02:11:43Z | Third and final retry fails; task instance marked failed. | E4 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback alert ALR-12150212-752 fires. | E1 |
| 2026-12-15T02:29:22Z | ops.dq_results still shows not_null_hs_code PASS and row_count_fct PASS; no check covers manifest freshness. | E17 |

## Hypotheses considered
- **SUPPORTED**: Partner changed the structure of the customs manifest CSV (hs_code renamed to hs_tariff_code), breaking the load into raw.customs_manifest.. The 2026-12-15 file is the first with the new header, the error names the exact header/schema mismatch, the contract still declares hs_code, and the partner notice MAIL-8812 announces the rename effective that date. [E7] [E3] [E10]
- **REFUTED**: Our own change (DAG, contract or table schema edit) altered the expected schema so a valid partner file no longer matches.. No schema change history on raw.customs_manifest, the contract and DAG are unchanged at HEAD, and the only changes in the window are an unrelated secret rotation, a mart dataViewer IAM grant and an eta-api deploy. [E8] [E5] [E11]
- **REFUTED**: Transient GCS/BigQuery platform fault caused the load failure.. No status-page incidents overlap the window, and the error is a deterministic schema mismatch reproduced identically on all three retries. [E6] [E3]
- **SUPPORTED**: Monitoring gap: no DQ check on raw.customs_manifest freshness/row count, so the missing daily manifest was not flagged by dq_checks.. ops.dq_results only checks raw.scan_events and mart.fct_shipments; not_null_hs_code and row_count_fct still PASS despite the missing manifest. [E17] [E17]

## Confidence and gaps
The error message names the exact header/schema mismatch, the dropped file shows the header change on exactly the failing date, the contract and DAG confirm the explicit schema with autodetect off, and the partner notice announces the rename. Our-change and provider-fault alternatives are refuted by audit/schema history and status pages.

Missing evidence:
- Exact row count of the 2026-12-15 manifest and the resulting null hs_code rate in mart.fct_shipments (my per-date query failed on a wrong column name and was not retried).
- Confirmation from GlobalCustoms that the rename is final and whether a mapping/alias is acceptable, which determines whether the fix is a contract update or a header-mapping change.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > CSV table references column position 2, but line starting at position:0 contains a header field 'hs_tariff_code'
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
- **E4** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > try_number=3 | state=failed | duration_s=17
- **E5** (list_changes {'start': '2026-12-13T14:12:43Z'})
  > [deploy] cloudrun/eta-api by cloudbuild@nw-data-prod
- **E6** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E7** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z
- **E8** (describe_table {'table': 'raw.customs_manifest'})
  > schema change history:
  (none recorded)
- **E9** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > Producer must give 14 days notice for breaking changes (rename/remove/type change).
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
- **E10** (search_tickets {'query': 'customs manifest hs_code hs_tariff_code schema change'})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E11** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json"
  > autodetect=False,
- **E12** (query_warehouse {'sql': "SELECT max(manifest_date) AS max_date, max(_load_ts) AS last_load, count(*) FILTER (WHERE manifest_date >= DATE '2026-12-13') AS rows_since_13 FROM raw.customs_manifest"})
  > 2026-12-14 | 2026-12-14 02:02:57 | 1463
- **E14** (repo_grep {'pattern': 'customs_manifest'})
  > HEAD:sql/fct_shipments.sql:27:LEFT JOIN raw.customs_manifest m USING (tracking_id)
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 8'})
  > 2026-12-15 02:29:22 | not_null_hs_code | mart.fct_shipments | PASS | 0.0 | 0.02
  > 2026-12-15 02:29:22 | row_count_fct | mart.fct_shipments | PASS | 3454.0 | 3476.0

## Usage
LLM calls: 7, input tokens: 76448, output tokens: 5865, tool calls: 17 (triage 6), wall time: 26.8s.
