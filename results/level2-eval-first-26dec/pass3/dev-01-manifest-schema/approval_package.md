# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Cloud Composer task partner_manifest_load.load_manifest failed after 3 retries with a BigQuery 400 CSV header/schema mismatch: the 2026-12-15 manifest header field 'hs_tariff_code' does not match the provided schema field 'hs_code' for raw.customs_manifest. |
| **Why** | The producer GlobalCustoms renamed the manifest column hs_code to hs_tariff_code in the 2026-12-15 drop (announced only 7 days earlier, against the contract's 14-day notice policy). Our loader pins contracts/customs_manifest.schema.json with autodetect=False and the contract/table still define hs_code, so BigQuery rejects the file with a header/schema mismatch and the load fails. |
| **What to change** | Code change: Make the manifest loader accept the partner's renamed column: add a column map (hs_tariff_code -> hs_code) to the GCSToBigQueryOperator and update the recorded contract to v2.1, then re-run the 2026-12-15 load and rebuild the day's marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Make the manifest loader accept the partner's renamed column: add a column map (hs_tariff_code -> hs_code) to the GCSToBigQueryOperator and update the recorded contract to v2.1, then re-run the 2026-12-15 load and rebuild the day's marts. [E4] [E12] [E13]

Why this fixes it: The load fails because the CSV header now says hs_tariff_code while the pinned schema object and the raw.customs_manifest table still define hs_code, so BigQuery rejects every retry. Mapping the new header to the existing column name at the point of read lets the file load into the unchanged table, so downstream SQL (m.hs_code in fct_shipments) keeps working and older files with hs_code still load. Updating the contract keeps the recorded agreement in step with the reader. The partner's short notice is a separate matter to raise with them, but recovery does not depend on their answer.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/dags/partner_manifest_load.py
+++ b/dags/partner_manifest_load.py
@@ -26,5 +26,8 @@
         skip_leading_rows=1,
         write_disposition="WRITE_APPEND",
         autodetect=False,
+        # GlobalCustoms v2.1 (2026-12-15) renamed hs_code -> hs_tariff_code;
+        # map the new header onto the existing raw.customs_manifest column.
+        column_name_character_map="hs_tariff_code:hs_code",
     )
     wait >> load
--- a/contracts/customs_manifest.yaml
+++ b/contracts/customs_manifest.yaml
@@ -2,11 +2,11 @@
 dataset: raw
 table: customs_manifest
 producer: GlobalCustoms Partner SFTP -> gs://nw-partner-drops/customs/
-version: 2.0
+version: 2.1
 columns:
   - {name: manifest_date, type: DATE, required: true}
   - {name: tracking_id, type: STRING, required: true}
-  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
+  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code (producer field hs_tariff_code from v2.1, mapped on load)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `dags/partner_manifest_load.py`: Accept the renamed header field and land it in the existing hs_code column, so the table schema and downstream SQL stay unchanged and pre-2026-12-15 files still load.
- `contracts/customs_manifest.yaml`: Record that the producer's v2.1 format is now what we consume.
- `contracts/customs_manifest.yaml`: Document the producer-side rename in the contract so the reader and the recorded agreement match.

Confirm first:

- [ ] Confirm the installed Airflow Google provider / google-cloud-bigquery version supports column_name_character_map on GCSToBigQueryOperator.
- [ ] Confirm no 2026-12-15 rows already exist in raw.customs_manifest before re-running the load.

### Steps for the engineer

1. Review the DAG edit: confirm the installed google-cloud-bigquery / provider version supports the column_name_character_map argument on GCSToBigQueryOperator (it is passed through to the BigQuery load job); if it does not, stop and use the alternative below.
2. Deploy the updated dags/partner_manifest_load.py and contracts/customs_manifest.yaml.
3. Confirm the 2026-12-15 drop is still present in gs://nw-partner-drops/customs/ (manifest_20261215.csv) and re-run the failed partner_manifest_load run for 2026-12-15 (clear the load_manifest task for that logical date).
4. Verify raw.customs_manifest now has a 2026-12-15 partition with hs_code populated, and that a spot check of an older date (e.g. 2026-12-14) still shows its rows unchanged.
5. Re-run the shipment_marts DAG for the affected hours so mart.fct_shipments and mart.delivery_kpis are rebuilt from the now-complete raw data; confirm the 2026-12-15 rows have hs_code populated.
6. Re-run the dq_checks task and confirm not_null_hs_code reports PASS with the NULL hs_code count for 2026-12-15 back near zero.

### Impact of the change

The 2026-12-15 customs manifest loads and the day's fct_shipments/delivery_kpis regain hs_code enrichment (currently 1292 of 3454 rows NULL). Without the change every subsequent daily manifest fails the same way and the enrichment gap persists silently.

Components touched: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `gcs/nw-partner-drops`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The column_name_character_map argument is not supported by the installed provider version, so the DAG fails at parse or the load ignores the mapping. | medium | Check the provider version before release; if unsupported, fall back to a schema object that declares hs_tariff_code and a view/rename step, or ask the partner to re-emit with the old header. |
| Re-running the 2026-12-15 load appends duplicate rows if a partial load already landed. | low | Check raw.customs_manifest for 2026-12-15 rows before re-running; the failed job wrote nothing, so the partition should be empty. |
| The mapping is applied to all files, so a future file that reverts to hs_code could be mis-mapped. | low | The map only renames hs_tariff_code; files with hs_code are unaffected. Confirm with the 2026-12-14 spot check. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' | Non-zero, matching the row count of the 2026-12-15 drop file. |
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-14' | Unchanged from before the change (723 rows). |
| SELECT COUNT(*) FROM mart.fct_shipments WHERE CAST(updated_at AS DATE) = DATE '2026-12-15' AND hs_code IS NULL | Near zero, down from 1292. |
| ops.dq_results not_null_hs_code for mart.fct_shipments after the re-run | PASS with the NULL hs_code share for 2026-12-15 within the 2% threshold. |

### Rollback

Revert the DAG and contract edits to their previous versions and redeploy; the raw.customs_manifest table schema was never changed, so no data rollback is needed.

Roll back when: The load still fails with a header/schema mismatch after the change, or the 2026-12-14 spot check shows previously loaded rows altered or duplicated.

### Alternatives not chosen

- Ask GlobalCustoms to re-emit the 2026-12-15 file with the old hs_code header.: Recovery would depend on the partner's response time, and the rename is permanent from 2026-12-15, so the loader must accept the new header anyway.
- Change the raw.customs_manifest table schema to hs_tariff_code and update downstream SQL.: Larger blast radius: it breaks the existing hs_code column, the contract, and fct_shipments, and would require rewriting historical data.

### Later

- Escalate: Raise the 7-day notice against the contract's 14-day change policy with GlobalCustoms / partner-integrations, and ask them to confirm no further header changes are coming.
- Code change: Make the not_null_hs_code DQ check fail (or alert) when the customs manifest partition for the day is missing, so a silent NULL hs_code day cannot report PASS again.
- Code change: Add a schema-drift check on the manifest header (compare against the contract) that alerts before the load fails on all retries.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The producer GlobalCustoms renamed the manifest column hs_code to hs_tariff_code in the 2026-12-15 drop (announced only 7 days earlier, against the contract's 14-day notice policy). Our loader pins contracts/customs_manifest.schema.json with autodetect=False and the contract/table still define hs_code, so BigQuery rejects the file with a header/schema mismatch and the load fails. [E12] [E11] [E13]

**Trigger:** GlobalCustoms manifest file format v2.1 effective 2026-12-15: column 'hs_code' renamed to 'hs_tariff_code' (MAIL-8812, 2026-12-08T22:20:00Z)

**Failure observed directly:** [E8] [E4]

## Detection
The failure is deterministic and unresolved: the partner's renamed header is rejected by our pinned schema on every retry, the day's customs data never landed, and the downstream tier-1 mart silently carries NULL hs_code for the day while its DQ check reports PASS. Someone must act (fix schema/contract or have the partner re-emit) and re-run the partition. [E4] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed on all three retries and no 2026-12-15 partition exists in raw.customs_manifest, while the hourly tier-1 shipment_marts run kept succeeding with 1292 of 3454 fct_shipments rows for 2026-12-15 having NULL hs_code and the not_null_hs_code check still PASS. [E5] [E15] [E18]

## Impact
The 2026-12-15 customs manifest never loaded into raw.customs_manifest (latest manifest_date is 2026-12-14), so tier-1 mart.fct_shipments and mart.delivery_kpis for the day are computed without customs enrichment: approx. 1292 of 3454 fct_shipments rows have NULL hs_code and the not_null_hs_code DQ check still reports PASS, so the degradation is silent. If unaddressed, every subsequent daily manifest will fail the same way and the customs enrichment gap will persist. [E15] [E18] [E19]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

Severity rationale: A tier-2 ingestion DAG is broken and the day's customs manifest is missing, which propagates into tier-1 mart.fct_shipments and mart.delivery_kpis: approx. 1292 of 3454 rows for 2026-12-15 have NULL hs_code and the DQ guardrail still reports PASS, so tier-1 data is degraded and stale for the day with no automatic recovery. [E3] [E18] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) on a different component with no causal link to the customs manifest schema mismatch. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1: hs_code renamed to hs_tariff_code effective 2026-12-15, giving 7 days' notice against the 14-day contract policy. (2026-12-08T22:20:00Z) [E12] [E11]
2. The 2026-12-15 drop arrives with the new header hs_tariff_code; all earlier drops used hs_code. (2026-12-15T01:25:17Z) [E8]
3. The DAG loads with a pinned schema object and autodetect=False, and the contract/table still define hs_code, so BigQuery rejects the CSV header on all three tries. (2026-12-15T02:01:11Z) [E13] [E4] [E10]
4. The task fails after retries and the Composer on_failure_callback fires ALR-12150212-034. (2026-12-15T02:11:43Z) [E5] [E1]
5. No 2026-12-15 partition lands in raw.customs_manifest, while shipment_marts keeps succeeding and fct_shipments rows for the day carry NULL hs_code with the DQ check still PASS. (2026-12-15T02:29:22Z) [E15] [E18] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice that hs_code will be renamed hs_tariff_code from 2026-12-15 (MAIL-8812). | E12 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv lands in gs://nw-partner-drops/customs with the new hs_tariff_code header. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with BigQuery 400 header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third attempt fails; task instance ends in state failed. | E5 |
| 2026-12-15T02:12:43Z | Alert ALR-12150212-034 fires from the Composer on_failure_callback. | E1 |
| 2026-12-15T02:29:22Z | Latest shipment_marts DQ run reports not_null_hs_code PASS despite the missing customs data. | E19 |

## Hypotheses considered
- **SUPPORTED**: The producer renamed the manifest column hs_code -> hs_tariff_code and our pinned schema/contract was not updated, so the load fails on a header/schema mismatch.. The 2026-12-15 drop header shows hs_tariff_code while all earlier drops show hs_code, the error names exactly that mismatch, the contract still defines hs_code, and the producer notice announced the rename. [E8] [E4] [E11]
- **REFUTED**: Our own code or schema change renamed the expected column and broke a previously working load.. No relevant commits in the last 72h (only a terraform retention change and a docs change), raw.customs_manifest has no recorded schema change history, and the contract still lists hs_code. [E9] [E10]
- **REFUTED**: A transient BigQuery/GCS platform error caused the load failure.. No provider status incidents overlap the window and the error is a deterministic schema/header mismatch repeated identically on all three attempts. [E7] [E4]
- **SUPPORTED**: Downstream tier-1 mart is silently degraded: shipment_marts keeps succeeding while fct_shipments rows for 2026-12-15 have NULL hs_code and the DQ check still passes.. All 135 shipment_marts task instances succeeded, yet 1292 of 3454 fct_shipments rows for 2026-12-15 have NULL hs_code and not_null_hs_code reports PASS. [E16] [E18] [E19]

## Confidence and gaps
The structural difference is visible in the drop file, the BigQuery error names the exact field mismatch, the producer notice and the unchanged contract/schema/DAG close the loop, and the downstream NULL hs_code impact is measured. Only the precise SLA breach window for delivery_kpis was not verified.

Missing evidence:
- SLA definition/threshold for mart.delivery_kpis and whether the 2026-12-15 gap breaches it (no SLA metric or contract retrieved).
- Whether the partner can re-emit the 2026-12-15 file with the old header, or whether a schema update plus backfill is required (no partner response ticket).

Playbooks used: schema_contract, application_code_defect, gcp_service, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-15T02:12:43Z"
  > Composer task failure: partner_manifest_load.load_manifest
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Provided Schema does not match Table nw-data-prod:raw.customs_manifest.
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > error=google.api_core.exceptions.BadRequest: 400 Error while reading data
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z
  > state=failed | duration_s=17 | bq_job_id=bqjob_202612150211_00360
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs'})
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z
  > preview: manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
- **E9** (repo_log {'since': 'now-72h', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E10** (describe_table {'table': 'raw.customs_manifest'})
  > hs_code VARCHAR
  > schema change history:
- **E11** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > Producer must give 14 days notice for breaking changes (rename/remove/type change).
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
- **E12** (search_tickets {'query': 'customs manifest hs_tariff_code OR hs_code rename', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E13** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json"
- **E15** (query_warehouse {'sql': "SELECT 'raw' AS tbl, manifest_date AS d, COUNT(*) AS n FROM raw.customs_manifest GROUP BY 1,2 ORDER BY 2 DESC LIMIT 5"})
  > raw | 2026-12-14 | 723
- **E16** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T00:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 27
- **E18** (query_warehouse {'sql': "SELECT CAST(updated_at AS DATE) AS d, COUNT(*) AS rows, COUNT(hs_code) AS with_hs, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs FROM mart.fct_shipments WHERE updated_at >= '2026-12-13' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 | 3454 | 2162 | 1292
- **E19** (query_warehouse {'sql': "SELECT check_name, table_name, status, COUNT(*) AS n, MAX(run_ts) AS last_run FROM ops.dq_results WHERE run_ts >= '2026-12-14' GROUP BY 1,2,3 ORDER BY 1,3"})
  > not_null_hs_code | mart.fct_shipments | PASS | 27
  > not_null_hs_code | mart.fct_shipments | PASS | 27 | 2026-12-15 02:29:22

## Usage
LLM calls: 12, input tokens: 135282, output tokens: 14437, tool calls: 25 (triage 7), wall time: 62.9s.
