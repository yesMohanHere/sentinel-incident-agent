# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Composer task partner_manifest_load.load_manifest failed after 3 retries with a BigQuery 400 CSV header/schema mismatch (hs_tariff_code vs hs_code); the 2026-12-15 manifest was not loaded into raw.customs_manifest. |
| **Why** | The partner GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08), but our contract/schema still expects hs_code, so the BigQuery load rejects the file header and the DAG fails. |
| **What to change** | Code change: Accept the partner's v2.1 manifest header (hs_tariff_code) in the load schema and raw.customs_manifest, map it back to hs_code in sql/fct_shipments.sql so downstream names are unchanged, update the data contract, then reload the 2026-12-15 manifest and rebuild the marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Accept the partner's v2.1 manifest header (hs_tariff_code) in the load schema and raw.customs_manifest, map it back to hs_code in sql/fct_shipments.sql so downstream names are unchanged, update the data contract, then reload the 2026-12-15 manifest and rebuild the marts. [E4] [E10] [E14]

Why this fixes it: The load fails because the CSV header no longer matches the schema object the DAG passes to BigQuery (hs_tariff_code vs hs_code). The rename is permanent (WCO alignment), so the fix is to accept the new header at the read boundary and alias it to the name downstream already uses, rather than reverting the producer. Renaming the raw column and aliasing in fct_shipments keeps mart.fct_shipments, the KPIs and the DQ checks working, and the re-run of the failed day plus the hourly mart rebuild repairs the 1292 NULL hs_code rows already published.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: now.

Proposed patch (proposed, not applied):

````diff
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
+  - {name: hs_tariff_code, type: STRING, required: true, description: "Harmonized System tariff code (renamed from hs_code in producer format v2.1, effective 2026-12-15)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `sql/fct_shipments.sql`: Read the renamed raw column and expose it under the existing name so mart.fct_shipments, agg_delivery_kpis and the DQ checks are unchanged.
- `contracts/customs_manifest.yaml`: Record the accepted producer format v2.1 in the data contract alongside the reader change.

Confirm first:

- [ ] Read gs://nw-partner-drops/contracts/customs_manifest.schema.json and confirm it declares hs_code as STRING in position 2 before editing it.
- [ ] Confirm raw.customs_manifest has 5133 rows and max(manifest_date) = 2026-12-14 before the ALTER, so the rename can be verified against a known count.
- [ ] Confirm no other query or dashboard reads raw.customs_manifest.hs_code directly (repo_grep shows only sql/fct_shipments.sql).

### Steps for the engineer

1. Read gs://nw-partner-drops/contracts/customs_manifest.schema.json and confirm it declares hs_code as a STRING field in position 2; rename that field to hs_tariff_code (same type, same order, still required).
2. Pause the shipment_marts DAG (or accept one skipped hourly run) so the mart does not query the old column name between the DDL and the SQL deploy.
3. Run ALTER TABLE raw.customs_manifest RENAME COLUMN hs_code TO hs_tariff_code; then confirm raw.customs_manifest still has 5133 rows and max(manifest_date) = 2026-12-14.
4. Deploy the sql/fct_shipments.sql and contracts/customs_manifest.yaml edits, then resume shipment_marts.
5. Clear/retry the failed run scheduled__2026-12-15T02:00:00Z of partner_manifest_load so customs/manifest_20261215.csv loads into raw.customs_manifest.
6. Re-run shipment_marts (fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so the mart is rebuilt and the NULL hs_code rows are filled by the existing LEFT JOIN.

### Impact of the change

The daily manifest load succeeds again and raw.customs_manifest gains the 2026-12-15 rows; mart.fct_shipments and mart.delivery_kpis keep their hs_code column name and stop serving NULL tariff codes for the day's shipments. Without this, every subsequent daily load fails the same way and the tariff-code field stays empty downstream.

Components touched: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `gcs/nw-partner-drops`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The schema object in the bucket differs from what the error implies (extra fields, different order), so the load still fails after the rename. | medium | Read the object first and diff it against the 2026-12-15 header before editing; the error names position 2 and the exact field pair. |
| The hourly shipment_marts run fires between the raw column rename and the fct_shipments.sql deploy and fails on the missing hs_code column. | medium | Pause shipment_marts for the window, or deploy the SQL edit immediately after the ALTER and re-run the failed hourly task. |
| Some of the 1292 NULL hs_code rows are not explained by the missing 2026-12-15 manifest (e.g. tracking_ids absent from the manifest), so the rebuild does not clear them. | medium | After the rebuild, list remaining NULL rows and check their tracking_ids against raw.customs_manifest before treating the incident as closed. |
| A backfill of pre-2026-12-15 manifest files fails because the schema object now expects hs_tariff_code while those files carry hs_code. | low | Do not backfill old drops with the new schema; version the schema object as a follow-up. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT max(manifest_date), count(*) FILTER (WHERE manifest_date = DATE '2026-12-15') FROM raw.customs_manifest | max_date = 2026-12-15 and a non-zero 2026-12-15 row count |
| SELECT count(*) FILTER (WHERE hs_code IS NULL) FROM mart.fct_shipments | drops from 1292 toward 0; any remainder is tracking_ids genuinely absent from raw.customs_manifest |
| Spot-check tracking_ids from customs/manifest_20261215.csv against mart.fct_shipments.hs_code | values match the hs_tariff_code in the file |
| Next scheduled 02:00 run of partner_manifest_load | load_manifest succeeds on the first try with no 400 header/schema error |

### Rollback

Revert the sql/fct_shipments.sql and contracts/customs_manifest.yaml edits, restore the schema object field to hs_code, and run ALTER TABLE raw.customs_manifest RENAME COLUMN hs_tariff_code TO hs_code; nothing is dropped, so the rename is reversible.

Roll back when: The load still fails with a header/schema mismatch after the schema object edit, or mart.fct_shipments / agg_delivery_kpis fail on the hs_code column after the deploy.

### Alternatives not chosen

- Ask GlobalCustoms to revert the column name to hs_code: The rename is a permanent WCO-alignment change effective 2026-12-15; recovery must not depend on the producer's answer.
- Set autodetect=True or skip the schema object in the load: Autodetect would create hs_tariff_code in raw and break the existing hs_code readers and the contract; the explicit schema plus an alias is the smaller, reviewable change.
- Drop and recreate raw.customs_manifest with the new schema: Destructive and unnecessary: the 5133 existing rows are valid and a column rename preserves them.

### Later

- Code change: Fix or verify the not_null_hs_code gate: ops.dq_results recorded observed 0.0 / PASS at 2026-12-15 02:29:22 while 1292 of 3454 mart.fct_shipments rows had NULL hs_code, and sql/dq_checks.sql at HEAD contains only comments.
- Code change: Add a gate that fails when the latest manifest_date in raw.customs_manifest is older than yesterday, and a header/schema-drift check on the drop before the load.
- Escalate: Raise with partner-integrations/GlobalCustoms that MAIL-8812 gave 7 days notice against the contract's 14-day change_policy, and version the load schema (v2.0 for <=2026-12-14, v2.1 for >=2026-12-15) so historical drops stay reloadable.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The partner GlobalCustoms renamed the manifest column hs_code to hs_tariff_code effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08), but our contract/schema still expects hs_code, so the BigQuery load rejects the file header and the DAG fails. [E10] [E11] [E8]

**Trigger:** GlobalCustoms manifest file format v2.1 effective 2026-12-15 (column hs_code renamed to hs_tariff_code)

**Failure observed directly:** [E8] [E4]

## Detection
A real schema break at the source: the partner renamed hs_code to hs_tariff_code in the 2026-12-15 drop, the load failed after all retries, the day's manifest is missing from raw and the tier-1 mart is already serving rows with NULL hs_code. [E4] [E8] [E14]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed on all three retries and raw.customs_manifest still has no 2026-12-15 rows, while mart.fct_shipments already carries 1292 rows with NULL hs_code that the DQ check passed because its threshold is 2%. [E14] [E21] [E19]

## Impact
The 2026-12-15 customs manifest is not in raw.customs_manifest (max manifest_date 2026-12-14), so the day's shipments are missing from the tier-1 marts; mart.fct_shipments already shows 1292 of 3454 rows with NULL hs_code and the DQ check does not catch it. If unaddressed, every subsequent daily load will fail the same way and the tariff-code field stays empty downstream. [E14] [E17] [E19]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`

Severity rationale: Tier-2 ingestion DAG is broken and the tier-1 mart.fct_shipments is already serving 1292 rows with NULL hs_code (approx. 37% of the day's rows) while the DQ check passes at a 2% threshold; the day's manifest is missing from raw, so tier-1 KPIs are degraded and the SLA is at risk. [E3] [E21] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days left, automatic renewal) is unrelated to the customs manifest schema break. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1: hs_code renamed to hs_tariff_code effective 2026-12-15. (2026-12-08T22:20:00Z) [E10]
2. The 2026-12-15 drop arrives with the new header hs_tariff_code. (2026-12-15T01:25:17Z) [E8]
3. Our contract and load still expect hs_code, so BigQuery rejects the CSV header with a 400 schema mismatch on all three tries. (2026-12-15T02:01:11Z) [E4] [E11]
4. The task fails after retries and the Composer failure callback raises ALR-12150212-034; raw.customs_manifest has no 2026-12-15 rows. (2026-12-15T02:12:43Z) [E1] [E14]
5. Downstream mart.fct_shipments already carries 1292 NULL hs_code rows and the DQ check passes at a 2% threshold. (2026-12-15T02:29:22Z) [E21] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice of manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15. | E10 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv lands in gs://nw-partner-drops/customs with the new hs_tariff_code header. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with BigQuery 400 header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third and final attempt fails; task instance ends in state failed. | E5 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback fires ALR-12150212-034. | E1 |
| 2026-12-15T02:29:22Z | DQ check not_null_hs_code passes at 0.0 against a 0.02 threshold while mart.fct_shipments has 1292 NULL hs_code rows. | E19 |

## Hypotheses considered
- **SUPPORTED**: The upstream partner renamed the manifest column (hs_code -> hs_tariff_code), breaking our schema contract.. The 2026-12-15 drop header shows hs_tariff_code, the load error names the mismatch, and the partner announced the change for 2026-12-15. [E8] [E4] [E10]
- **REFUTED**: Our own code or schema definition changed first (DAG/contract deploy renamed the expected column).. The contract still declares hs_code at version 2.0 and the DAG still loads with autodetect=False against the contract schema; no repo commit or change event touched the manifest contract or DAG. [E11] [E15] [E9]
- **REFUTED**: A transient BigQuery/GCS platform error caused the load failure.. No provider incidents overlap the window and the same deterministic 400 header mismatch repeated on all three attempts. [E7] [E4]

## Confidence and gaps
The new header is visible in the drop, the error names the exact field mismatch, the partner notice matches the date, and our contract/DAG are unchanged; the only gap is that the referenced schema JSON file is not in the repo at HEAD.

Missing evidence:
- contracts/customs_manifest.schema.json referenced by the DAG does not exist at HEAD, so the exact schema object BigQuery was given could not be read directly.

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > error=google.api_core.exceptions.BadRequest: 400 Error while reading data
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z | dag_id=partner_manifest_load | task_id=load_manifest
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops', 'prefix': 'customs'})
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
- **E9** (repo_log {'since': 'now-14d', 'limit': 15})
  > terraform: extend logs archive retention to 400d
- **E10** (search_tickets {'query': 'customs manifest hs_tariff_code OR hs_code OR schema change', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
- **E11** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
- **E14** (query_warehouse {'sql': "SELECT 'raw.customs_manifest' AS t, max(manifest_date) AS max_date, count(*) FILTER (WHERE manifest_date = DATE '2026-12-15') AS rows_1215, count(*) AS total FROM raw.customs_manifest"})
  > raw.customs_manifest | 2026-12-14 | 0 | 5133
- **E15** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json"
- **E17** (query_warehouse {'sql': 'SELECT CAST(updated_at AS DATE) AS d, count(*) AS rows, count(*) FILTER (WHERE hs_code IS NULL) AS null_hs_code FROM mart.fct_shipments GROUP BY 1 ORDER BY 1 DESC LIMIT 5'})
  > 2026-12-15 | 3454 | 1292
- **E19** (query_warehouse {'sql': 'SELECT check_name, table_name, status, observed, threshold, run_ts FROM ops.dq_results ORDER BY run_ts DESC LIMIT 12'})
  > not_null_hs_code | mart.fct_shipments | PASS | 0.0 | 0.02 | 2026-12-15 02:29:22
- **E21** (query_warehouse {'sql': 'SELECT count(*) AS rows, count(*) FILTER (WHERE hs_code IS NULL) AS null_hs, count(*) FILTER (WHERE hs_code IS NULL AND delivered_ts IS NOT NULL) AS null_hs_delivered, count(*) FILTER (WHERE hs_code IS NULL AND on_time IS NOT NULL) AS null_hs_on_time FROM mart.fct_shipments'})
  > 3454 | 1292 | 361 | 1292

## Usage
LLM calls: 11, input tokens: 116697, output tokens: 16000, tool calls: 26 (triage 7), wall time: 85.4s.
