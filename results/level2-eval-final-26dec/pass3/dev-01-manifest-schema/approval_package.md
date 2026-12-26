# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Cloud Composer task partner_manifest_load.load_manifest failed after 3 retries with a BigQuery 400 CSV header/schema mismatch (header 'hs_tariff_code' vs schema field 'hs_code'), so the 2026-12-15 manifest was not loaded into raw.customs_manifest. |
| **Why** | The producer GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08, never actioned). Our loader uses an explicit schema object with autodetect=False and the contract still declares hs_code, so BigQuery rejects the new header and the load fails. |
| **What to change** | Code change: Update the manifest contract and the loader so the renamed producer column hs_tariff_code is accepted and mapped to the existing hs_code field, then re-run the failed 2026-12-15 load once and refresh the marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Update the manifest contract and the loader so the renamed producer column hs_tariff_code is accepted and mapped to the existing hs_code field, then re-run the failed 2026-12-15 load once and refresh the marts. [E4] [E11] [E22]

Why this fixes it: The load fails deterministically because the producer renamed hs_code to hs_tariff_code (MAIL-8812, effective 2026-12-15) while our contract still declares hs_code and the loader runs with autodetect=False. Accepting the new header and mapping it to hs_code at read time removes the mismatch for the 2026-12-15 file and every future file, while keeping the downstream column name unchanged so mart.fct_shipments and mart.delivery_kpis need no change. Older files (2026-12-08 to 2026-12-14) still carry hs_code and must keep loading, so the mapping must tolerate both headers.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: today.

Proposed patch (proposed, not applied):

````diff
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
+  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code (producer header hs_tariff_code from 2026-12-15)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `contracts/customs_manifest.yaml`: Record the producer's v2.1 rename in the contract so the declared schema matches what the files now contain; the warehouse column name stays hs_code so downstream SQL is unaffected.

Confirm first:

- [ ] Confirm where the schema object contracts/customs_manifest.schema.json is actually stored, since it is absent from the repository at HEAD.
- [ ] Confirm the baseline NULL hs_code rate in mart.fct_shipments before 2026-12-15, to verify the 1292 NULLs are caused by the missing manifest.
- [ ] Confirm the provider version of GCSToBigQueryOperator supports the header-mapping mechanism chosen, since no new operator arguments were verified against the repository.

### Steps for the engineer

1. Confirm with the partner-integrations owner where the schema object contracts/customs_manifest.schema.json is actually stored (it is absent from HEAD, E20) and read its current hs_code field definition.
2. In that schema object, keep the destination field name hs_code but make the reader accept the producer header hs_tariff_code for files from 2026-12-15 onward, while still accepting hs_code for the 2026-12-08..2026-12-14 files (e.g. a header-mapping/rename option on the load, or a schema that tolerates both headers). Do not enable autodetect.
3. Apply the contract edit in contracts/customs_manifest.yaml (version 2.1, hs_code description noting the producer header rename) so the recorded contract matches the reader.
4. Before release, dry-run the load against gs://nw-partner-drops/customs/manifest_20261215.csv into a scratch table and confirm the row count and that hs_code is populated; also dry-run manifest_20261214.csv to confirm the old header still loads.
5. Release the DAG change, then re-run the failed run scheduled__2026-12-15T02:00:00Z exactly once (the load is WRITE_APPEND, so a second run would duplicate the 2026-12-15 rows).
6. Once raw.customs_manifest has the 2026-12-15 rows, let the next hourly shipment_marts run rebuild mart.fct_shipments and mart.delivery_kpis; do not manually re-run agg_delivery_kpis, which appends rows stamped with the current time.

### Impact of the change

Once the reader accepts hs_tariff_code, the 2026-12-15 manifest loads into raw.customs_manifest and the hourly shipment_marts run repopulates hs_code in mart.fct_shipments and the customs attributes in mart.delivery_kpis. Without the change the 02:00 load fails every day, raw.customs_manifest stays missing 2026-12-15 onward, and the tier-1 marts keep serving NULL hs_code.

Components touched: `composer/partner_manifest_load`, `gcs/nw-partner-drops`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The schema object is not in the repository, so the edit may be applied to a stale copy and the deployed loader keeps failing. | medium | Locate the deployed schema object (Composer variable/secret or the bucket it is read from) before editing, and dry-run the 2026-12-15 file into a scratch table before release. |
| A schema that accepts both headers could silently accept a future rename or a malformed file. | low | Keep autodetect=False and the explicit column list; only add the hs_tariff_code alias, and verify the 2026-12-14 file still loads with the old header. |
| Re-running the load more than once duplicates the 2026-12-15 rows because write_disposition is WRITE_APPEND. | medium | Re-run the failed run exactly once and check the 2026-12-15 row count in raw.customs_manifest before and after. |
| The 1292 NULL hs_code rows in mart.fct_shipments may not all be caused by the missing manifest; the baseline NULL rate was never measured. | medium | Compare the NULL hs_code count in mart.fct_shipments before and after the backfill; treat any remaining NULLs as a separate investigation. |

### How to validate it

| Check | Expected |
|---|---|
| Dry-run the load of gs://nw-partner-drops/customs/manifest_20261215.csv into a scratch table with the updated schema object. | The job succeeds with no 'header field hs_tariff_code does not match schema field hs_code' error and the scratch table has hs_code populated for every row. |
| Dry-run the load of gs://nw-partner-drops/customs/manifest_20261214.csv with the updated schema object. | The old hs_code header still loads successfully, so the change is backward compatible. |
| After the single re-run of scheduled__2026-12-15T02:00:00Z, query raw.customs_manifest grouped by manifest_date. | A 2026-12-15 row appears with a row count comparable to the 2026-12-14 count of 723 and hs_code non-NULL for all of them; no duplicate 2026-12-15 rows. |
| After the next hourly shipment_marts run, query mart.fct_shipments for NULL hs_code. | The NULL hs_code count drops from the 1292 observed for fct_shipments_12_15 toward the pre-incident baseline. |
| Check the next scheduled partner_manifest_load run after the change. | load_manifest succeeds on the first try with no 400 schema mismatch in the Composer logs. |

### Rollback

Revert the schema object and contracts/customs_manifest.yaml to the previous hs_code-only definition and redeploy the DAG; the 2026-12-15 rows already loaded stay in raw.customs_manifest and can be left in place.

Roll back when: The 2026-12-14 or earlier manifest files start failing to load, or the 2026-12-15 load succeeds but hs_code is NULL for the loaded rows.

### Alternatives not chosen

- Enable autodetect=True on the load so BigQuery infers the header.: It would create a new hs_tariff_code column instead of hs_code, breaking mart.fct_shipments and mart.delivery_kpis, and it would silently accept any future producer change.
- Ask GlobalCustoms to revert the rename.: The rename is their announced WCO alignment (MAIL-8812) and is already live in the 2026-12-15 file; recovery should not depend on their answer.
- Rename the warehouse column to hs_tariff_code and update all downstream SQL.: A larger change than needed; mapping the header at read time keeps the existing column name and downstream queries untouched.

### Later

- Code change: Add a schema-contract check to CI that compares the producer header in the latest landed manifest against contracts/customs_manifest.yaml, so a rename announced by the partner fails the build instead of the 02:00 load.
- Code change: Add a dq_checks assertion that raw.customs_manifest has a row for the previous day and that hs_code is non-NULL for the loaded rows, so a missing manifest day is flagged rather than silently producing NULL hs_code in mart.fct_shipments.
- Escalate: Ask partner-integrations to confirm the schema object location and to record the MAIL-8812 notice against the contract change policy (14 days notice was given but never actioned).

Checks on this recommendation: passed after 3 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The producer GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08, never actioned). Our loader uses an explicit schema object with autodetect=False and the contract still declares hs_code, so BigQuery rejects the new header and the load fails. [E11] [E14] [E13]

**Trigger:** GlobalCustoms manifest file format v2.1: column 'hs_code' renamed to 'hs_tariff_code' effective 2026-12-15 (MAIL-8812)

**Failure observed directly:** [E8] [E4] [E5]

## Detection
The failure is not a blip: the load rejects the new header on every retry, the failed run was never made good, and downstream tier-1 tables are being served with missing customs attributes. Someone must act to align the schema and backfill. [E4] [E12] [E19]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed on all three tries with a deterministic schema mismatch and no later successful run exists; raw.customs_manifest still has no 2026-12-15 rows and the tier-1 mart shows NULL hs_code values. [E5] [E12] [E19]

## Impact
The 2026-12-15 customs manifest (approx. 47 KB, hundreds of shipments) is absent from raw.customs_manifest; mart.fct_shipments refreshed at 02:25:33Z carries 1292 of 3454 rows with NULL hs_code, and mart.delivery_kpis keeps publishing hourly without the customs attributes. The failure will repeat every day until the schema/contract is updated, and dq_checks passing means the gap is not flagged downstream. [E12] [E19] [E15]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG is broken and its tier-1 downstream marts (fct_shipments, delivery_kpis) are being served without today's customs data; the SLA is breached for the daily load and the gap is silent because dq_checks still pass. No evidence of customer-facing wrong output beyond the missing attributes, so SEV2 rather than SEV1. [E3] [E12] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | eta-api TLS certificate expiry notice (P4, 20 days out, automatic renewal) on an unrelated downstream component; no causal link to the manifest schema mismatch. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15; the notice is never actioned in our contract or loader. (2026-12-08T22:20:00Z) [E11] [E9]
2. The 2026-12-15 manifest lands in gs://nw-partner-drops with the new header hs_tariff_code. (2026-12-15T01:25:17Z) [E8]
3. The DAG loads with autodetect=False and the unchanged schema object, so BigQuery rejects the header on every attempt. (2026-12-15T02:01:11Z) [E13] [E4]
4. After 3 retries the task fails and the Composer failure callback raises ALR-12150212-034. (2026-12-15T02:12:43Z) [E1] [E5]
5. raw.customs_manifest has no 2026-12-15 rows and the tier-1 mart is refreshed with NULL hs_code values. (2026-12-15T02:25:33Z) [E12] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice of manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15. | E11 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv uploaded to gs://nw-partner-drops with the new hs_tariff_code header. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with the CSV header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third and final attempt fails; task instance ends in state failed. | E5 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback fires ALR-12150212-034. | E1 |
| 2026-12-15T02:25:33Z | mart.fct_shipments refreshed with 1292 of 3454 rows having NULL hs_code. | E19 |

## Hypotheses considered
- **SUPPORTED**: The producer renamed hs_code to hs_tariff_code in the manifest and our explicit-schema loader rejected it (schema_contract breach at source).. The 2026-12-15 object carries the new header, the error names exactly that mismatch, the contract still declares hs_code, and the producer notice announced the rename. [E8] [E4] [E11]
- **REFUTED**: Our own change to the contract, DAG or BigQuery table schema broke the load.. No commits to the contract in 14 days, no schema change history on raw.customs_manifest, and the contract still declares hs_code. [E9] [E10] [E14]
- **REFUTED**: A transient GCP/BigQuery service failure caused the 400.. No status-page incidents overlap the window and the same deterministic schema error recurs on all three attempts. [E7] [E4]
- **REFUTED**: The eta-api TLS expiry notice and the eta-api deploy are part of this incident.. The notice is a P4 automatic-renewal reminder 20 days out on an unrelated component, and the deploy is to eta-api, not the manifest path. [E2] [E6]

## Confidence and gaps
The structural difference is visible in the object header, the error names the exact field mismatch, the producer notice announces the rename, and our contract/loader are unchanged. The only unverified point is the baseline NULL hs_code rate in mart.fct_shipments.

Missing evidence:
- Baseline NULL hs_code rate in mart.fct_shipments before 2026-12-15, to confirm the 1292 NULLs are entirely caused by the missing manifest rather than pre-existing gaps.

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
  > "fired_at": "2026-12-15T02:12:43Z"
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > CSV table references column position 2, but line starting at position:0 contains a header field 'hs_tariff_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > google.api_core.exceptions.BadRequest: 400 Error while reading data
  > end=2026-12-15T02:11:43Z | dag_id=partner_manifest_load
  > try_number=3 | state=failed
- **E6** (list_changes {'start': '2026-12-13T14:12:43Z'})
  > Deployed eta-api revision eta-api-00213-qox
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > manifest_20261215.csv created=2026-12-15T01:25:17Z
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
- **E9** (repo_log {'path': 'contracts/customs_manifest.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E10** (describe_table {'table': 'raw.customs_manifest'})
  > schema change history:
  (none recorded)
- **E11** (search_tickets {'query': 'customs manifest hs_tariff_code schema change', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > Manifest file format v2.1 - effective 2026-12-15
- **E12** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS n, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-14 | 723 | 2026-12-14 02:02:57
- **E13** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json"
  > autodetect=False
- **E14** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T12:00:00Z', 'limit': 20})
  > shipment_marts.dq_checks success: 15
- **E19** (query_warehouse {'sql': "SELECT 'fct_shipments_12_15' AS chk, COUNT(*) AS rows_n, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs, CAST(MAX(updated_at) AS VARCHAR) AS latest FROM mart.fct_shipments WHERE updated_at >= TIMESTAMP '2026-12-15 00:00:00' UNION ALL SELECT 'fct_shipments_12_14', COUNT(*), SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END), CAST(MAX(updated_at) AS VARCHAR) FROM mart.fct_shipments WHERE updated_at >= TIMESTAMP '2026-12-14 00:00:00' AND updated_at < TIMESTAMP '2026-12-15 00:00:00' UNION ALL SELECT 'delivery_kpis_latest', COUNT(*), 0, CAST(MAX(kpi_hour) AS VARCHAR) FROM mart.delivery_kpis WHERE kpi_hour >= TIMESTAMP '2026-12-15 00:00:00'"})
  > fct_shipments_12_15 | 3454 | 1292 | 2026-12-15 02:25:33
- **E22** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs/manifest_2026121'})
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country

## Usage
LLM calls: 13, input tokens: 152638, output tokens: 16054, tool calls: 25 (triage 7), wall time: 68.8s.
