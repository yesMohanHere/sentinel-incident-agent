# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The daily partner_manifest_load.load_manifest task failed all 3 retries with a BigQuery 400 CSV header/schema mismatch (header 'hs_tariff_code' vs schema field 'hs_code'), so the 2026-12-15 manifest was never loaded into raw.customs_manifest. |
| **Why** | The partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812, never actioned), so the 2026-12-15 CSV header no longer matches our contract/schema field 'hs_code' and the BigQuery load fails. |
| **What to change** | Code change: Accept the partner's renamed column: update the customs_manifest contract and the load schema to field 'hs_tariff_code', rename raw.customs_manifest.hs_code to hs_tariff_code, and alias it back to hs_code in mart.fct_shipments so downstream names are unchanged. Then reload the 2026-12-15 manifest once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Accept the partner's renamed column: update the customs_manifest contract and the load schema to field 'hs_tariff_code', rename raw.customs_manifest.hs_code to hs_tariff_code, and alias it back to hs_code in mart.fct_shipments so downstream names are unchanged. Then reload the 2026-12-15 manifest once. [E4] [E10] [E8]

Why this fixes it: The load fails because the CSV header now says hs_tariff_code while the schema object the DAG passes to BigQuery still declares hs_code, so BigQuery rejects the file on every try and no 2026-12-15 rows ever reach raw.customs_manifest. Mapping the new header to the name downstream already uses removes the mismatch at the point where data is read, keeps the mart's hs_code column and the not_null_hs_code check intact, and lets the failed payload be reloaded without depending on the partner reverting anything.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: now.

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
+  - {name: hs_tariff_code, type: STRING, required: true, description: "Harmonized System tariff code (producer format v2.1, renamed from hs_code effective 2026-12-15)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
--- a/sql/fct_shipments.sql
+++ b/sql/fct_shipments.sql
@@ -20,7 +20,7 @@
   s.delivered_ts,
   o.promised_delivery_ts,
   s.delivered_ts IS NOT NULL AND s.delivered_ts <= o.promised_delivery_ts AS on_time,
-  m.hs_code,
+  m.hs_tariff_code AS hs_code,
   CURRENT_TIMESTAMP() AS updated_at
 FROM raw.orders o
 LEFT JOIN scans s USING (tracking_id)
````

- `contracts/customs_manifest.yaml`: Record the producer's v2.1 rename in the contract so the contract matches the files now arriving; the column stays required and in position 2.
- `sql/fct_shipments.sql`: Keep the mart column named hs_code so mart.delivery_kpis, publish_kpis and the not_null_hs_code check need no change; this is the only reader of raw.customs_manifest.hs_code in the repo.

Confirm first:

- [ ] Confirm the schema object referenced by schema_object="contracts/customs_manifest.schema.json" exists, is the file BigQuery actually reads, and currently declares hs_code as field 2 (STRING, REQUIRED).
- [ ] Confirm raw.customs_manifest has 0 rows for manifest_date = 2026-12-15.
- [ ] Confirm raw.customs_manifest.hs_code is REQUIRED in the live table and that no reader outside this repository selects it.

### Steps for the engineer

1. Locate the schema object referenced by schema_object="contracts/customs_manifest.schema.json" (check the repo, then gs://nw-partner-drops/contracts/). Confirm field 2 is currently hs_code with type STRING and mode REQUIRED, and rename it to hs_tariff_code, leaving the other five fields and the field order unchanged.
2. Confirm raw.customs_manifest has zero rows for manifest_date = 2026-12-15 before doing anything else; if it is not zero, stop and escalate, because the load is WRITE_APPEND and a second run would duplicate rows.
3. Apply the two repository edits (contracts/customs_manifest.yaml, sql/fct_shipments.sql) and the schema-object rename together, and confirm the DAG's schema_object path resolves to the edited file.
4. Run ALTER TABLE raw.customs_manifest RENAME COLUMN hs_code TO hs_tariff_code; (metadata-only, reversible, keeps the column REQUIRED and all historical values).
5. Trigger exactly one run of partner_manifest_load for ds=2026-12-15 (clear/rerun the failed instance scheduled__2026-12-15T02:00:00Z). Do not repeat it.
6. Verify the reload, then let the next hourly shipment_marts run rebuild mart.fct_shipments (CREATE OR REPLACE, 96-hour window covers 2026-12-14 and 2026-12-15) or trigger just the fct_shipments task. Do not re-run agg_delivery_kpis for the missed hours: it appends rows and stamps the current time, so repeating it would write several rows for now and none for the missed periods; the mart owner decides whether those hours are rebuilt or annotated.

### Impact of the change

After the change the daily manifest load accepts the partner's v2.1 header and the 2026-12-15 manifest lands in raw.customs_manifest, restoring hs_code coverage in mart.fct_shipments for 2026-12-15 (currently 0 of 37) and for 2026-12-14 (currently 28 of 875). Downstream column names, mart.delivery_kpis and the DQ checks are unchanged. Without it, every subsequent daily load fails the same way and hs_code stays null for all new shipments in the tier-1 marts.

Components touched: `composer/partner_manifest_load`, `gcs/nw-partner-drops`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The schema object is edited in the wrong place or not at all, so the load keeps failing with the same 400 header mismatch. | medium | Confirm the DAG's schema_object path resolves to the edited file and that field 2 reads hs_tariff_code before triggering the run. |
| The 2026-12-15 manifest is loaded twice, duplicating rows in raw.customs_manifest and inflating mart.fct_shipments joins. | medium | Check the row count for manifest_date = 2026-12-15 is 0 before the run and trigger exactly one run; the load is WRITE_APPEND. |
| Renaming raw.customs_manifest.hs_code breaks a reader outside this repository that still selects hs_code. | low | Repo grep shows sql/fct_shipments.sql is the only reader; confirm with the data platform owners that no external query or dashboard selects raw.customs_manifest.hs_code before the ALTER. |
| Historical files (pre-2026-12-15) still carry the hs_code header and would fail against the new schema if replayed. | low | Do not backfill old files with the v2.1 schema; a backfill would need a per-file schema, and none is planned here. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-15' before the run | 0 rows, so the reload cannot duplicate |
| After the single reload: SELECT COUNT(*), COUNT(hs_tariff_code) FROM raw.customs_manifest WHERE manifest_date = '2026-12-15' | ~700+ rows with hs_tariff_code non-null, comparable to the 723 rows for 2026-12-14 |
| After the next shipment_marts run: hs_code coverage in mart.fct_shipments by first_scan_ts date | 2026-12-15 coverage rises from 0 of 37 and 2026-12-14 from 28 of 875 back to near the pre-incident level (2026-12-14 was 847 of 875) |
| Next scheduled partner_manifest_load run for 2026-12-16 | load_manifest succeeds with no 400 header mismatch in composer/partner_manifest_load logs |

### Rollback

Revert the two repository edits and the schema-object rename, then ALTER TABLE raw.customs_manifest RENAME COLUMN hs_tariff_code TO hs_code; no historical data is dropped or rewritten, so the rollback is clean. If the 2026-12-15 rows were already loaded, leave them in place and escalate rather than deleting them.

Roll back when: The reloaded 2026-12-15 rows have null or misaligned hs_tariff_code values, or a reader outside this repository fails because raw.customs_manifest.hs_code no longer exists.

### Alternatives not chosen

- Add a nullable hs_tariff_code column, relax hs_code to NULLABLE, and COALESCE in the mart instead of renaming: More moving parts across the table, the loader and the mart, and it fails outright if hs_code is REQUIRED in the live table; the rename is metadata-only and reversible.
- Ask GlobalCustoms to revert the header to hs_code: The rename is their announced WCO alignment and recovery should not depend on their answer; accepting the new header and mapping it back is the smaller change.
- Re-run agg_delivery_kpis for the missed hours to fill the gap: It appends rows and stamps the current time, so repeating it would write several rows for the current period and none for the missed ones; the gap is for the mart owner to decide.

### Later

- Code change: Fix the not_null_hs_code gate: it reported PASS at 0.0 hs_code coverage for 2026-12-15, so the check or its denominator is wrong and it did not catch this outage.
- Escalate: Raise with GlobalCustoms that the v2.1 rename was announced on 2026-12-08 for 2026-12-15, shorter than the 14-day notice the contract's change_policy requires, and ask for a standing notification path for format changes.
- Code change: Add a pre-release check that the schema object's field names match the contract file, so a contract/schema drift like this is caught before a load fails.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: dags/partner_manifest_load.py adds rows each time it runs; sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.validation[1].expected: 700

## Root cause
The partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812, never actioned), so the 2026-12-15 CSV header no longer matches our contract/schema field 'hs_code' and the BigQuery load fails. [E10] [E8] [E19]

**Trigger:** GlobalCustoms manifest file format v2.1, effective 2026-12-15: column 'hs_code' renamed to 'hs_tariff_code'

**Failure observed directly:** [E8] [E4]

## Detection
A real schema mismatch broke the daily load; the run failed after all retries, the day's manifest is absent from raw.customs_manifest, and downstream mart.fct_shipments already shows hs_code coverage dropping from 725/862 to 0/37. Someone must update the contract/loader to the new column name. [E4] [E14] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed all three retries and no 2026-12-15 rows exist in raw.customs_manifest, so the day's customs data is still missing and the mart's hs_code coverage has already collapsed to 0 for 2026-12-15. [E5] [E14] [E17]

## Impact
The 2026-12-15 customs manifest (approx. 47 KB, ~700+ rows by recent daily volume) is not in raw.customs_manifest, so mart.fct_shipments has no hs_code for 2026-12-15 shipments (0 of 37 so far) and 2026-12-14 coverage already dropped to 28 of 875. If unaddressed, every subsequent daily load will fail the same way and hs_code will stay null for all new shipments in the tier-1 marts. [E14] [E17] [E18]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

Severity rationale: A tier-2 ingestion DAG feeding tier-1 marts (mart.fct_shipments, mart.delivery_kpis) is broken: the 2026-12-15 manifest is missing and hs_code coverage in the tier-1 fact table has already fallen to 0 for that date, with the DQ gate not catching it. No evidence of customer-facing outage yet, so SEV2 rather than SEV1. [E3] [E17] [E5]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal) is unrelated to the customs manifest CSV schema mismatch and has no causal link to the Composer task failure. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15; the notice is never actioned. (2026-12-08T22:20:00Z) [E10]
2. The 2026-12-15 manifest is dropped into gcs/nw-partner-drops with the new header hs_tariff_code. (2026-12-15T01:25:17Z) [E8]
3. partner_manifest_load.load_manifest loads the CSV against the unchanged contract/schema expecting hs_code and BigQuery rejects it with a 400 header mismatch on all 3 tries. (2026-12-15T02:01:11Z) [E4] [E19]
4. The task ends failed after retries and the Composer on_failure_callback raises ALR-12150212-034. (2026-12-15T02:12:43Z) [E1] [E5]
5. No 2026-12-15 rows reach raw.customs_manifest, so mart.fct_shipments hs_code coverage falls to 0 for that date while the DQ gate still reports PASS. (2026-12-15T02:29:22Z) [E14] [E17] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice that hs_code will be renamed hs_tariff_code from 2026-12-15 | E10 |
| 2026-12-14T01:33:12Z | Last manifest with the old hs_code header is delivered | E8 |
| 2026-12-15T01:25:17Z | First manifest with the new hs_tariff_code header is delivered | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with BigQuery 400 header/schema mismatch | E4 |
| 2026-12-15T02:11:43Z | Third and final retry fails; task instance ends failed | E5 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback fires ALR-12150212-034 | E1 |
| 2026-12-15T02:29:22Z | shipment_marts DQ run reports PASS on not_null_hs_code despite 0 hs_code coverage for 2026-12-15 | E16 |

## Hypotheses considered
- **SUPPORTED**: The partner changed the manifest CSV header (hs_code -> hs_tariff_code), breaking the load against our unchanged contract.. The 2026-12-15 object preview shows the new header, the BigQuery error names exactly that mismatch, and the partner announced the rename for 2026-12-15. [E8] [E4] [E10]
- **REFUTED**: Our own change to the DAG or contract renamed the expected column and broke the load.. No repo commits touched the DAG or contract in the last 72h, the contract still expects hs_code, and the table schema has no recorded change history. [E9] [E19] [E11]
- **REFUTED**: Transient BigQuery load error or provider degradation; retries would have succeeded.. All three retries failed with the identical deterministic header mismatch and no provider status-page incident overlapped the window. [E4] [E7]

## Confidence and gaps
The new header is visible in the delivered object, the BigQuery error names the exact field mismatch, the partner notice announces the rename for the same date, and our contract/schema and repo history are unchanged.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 700

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
  > "fired_at": "2026-12-15T02:12:43Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > error=google.api_core.exceptions.BadRequest: 400 Error while reading data
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > preview: manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > manifest_20261215.csv created=2026-12-15T01:25:17Z
  > manifest_20261214.csv created=2026-12-14T01:33:12Z
- **E9** (repo_log {'since': 'now-72h', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E10** (search_tickets {'query': 'customs manifest hs_tariff_code schema change partner', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E11** (describe_table {'table': 'raw.customs_manifest'})
  > schema change history:
- **E14** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS tbl, CAST(manifest_date AS VARCHAR) AS d, COUNT(*) AS rows FROM raw.customs_manifest WHERE manifest_date >= DATE '2026-12-12' GROUP BY 1,2 ORDER BY 2"})
  > raw.customs_manifest | 2026-12-14 | 723
- **E16** (query_warehouse {'sql': "SELECT run_ts, check_name, table_name, status, observed, threshold, dag_run_id FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-14 00:00:00' ORDER BY run_ts DESC LIMIT 20"})
  > 2026-12-15 02:29:22 | not_null_hs_code | mart.fct_shipments | PASS | 0.0 | 0.02
- **E17** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS d, COUNT(*) AS shipments, COUNT(hs_code) AS with_hs_code, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs FROM mart.fct_shipments WHERE first_scan_ts >= TIMESTAMP '2026-12-12 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 | 875 | 28 | 847
  > 2026-12-15 | 37 | 0 | 37
- **E18** (query_warehouse {'sql': "SELECT CAST(f.first_scan_ts AS DATE) AS d, COUNT(*) AS n, COUNT(f.hs_code) AS with_hs, COUNT(r.tracking_id) AS matched_in_raw, COUNT(CASE WHEN r.tracking_id IS NOT NULL AND f.hs_code IS NULL THEN 1 END) AS raw_match_but_null FROM mart.fct_shipments f LEFT JOIN raw.customs_manifest r ON r.tracking_id = f.tracking_id WHERE f.first_scan_ts >= TIMESTAMP '2026-12-12 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 | 875 | 28 | 28 | 0
- **E19** (repo_grep {'pattern': 'hs_code|customs_manifest|not_null_hs_code'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}

## Usage
LLM calls: 11, input tokens: 125812, output tokens: 18089, tool calls: 25 (triage 7), wall time: 76.6s.
