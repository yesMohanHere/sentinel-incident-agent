# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task load_manifest in DAG partner_manifest_load failed after 3 retries with a BigQuery 400 CSV header/schema mismatch: the 2026-12-15 manifest header has 'hs_tariff_code' where the table schema expects 'hs_code'. |
| **Why** | The partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812, unactioned). The 2026-12-15 drop carries the new header while our table schema and contract still declare 'hs_code', so the fixed-schema BigQuery load rejects the file. |
| **What to change** | Code change: Add a header-normalisation task to dags/partner_manifest_load.py that rewrites the producer's new 'hs_tariff_code' header to the canonical 'hs_code' in a copy under customs/normalized/, load that copy into raw.customs_manifest, and record the v2.1 rename in contracts/customs_manifest.yaml; then re-run the missed 2026-12-15 load and the marts. **(PROPOSED, NOT APPLIED)** |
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

Add a header-normalisation task to dags/partner_manifest_load.py that rewrites the producer's new 'hs_tariff_code' header to the canonical 'hs_code' in a copy under customs/normalized/, load that copy into raw.customs_manifest, and record the v2.1 rename in contracts/customs_manifest.yaml; then re-run the missed 2026-12-15 load and the marts. [E4] [E11] [E14]

Why this fixes it: The load fails because the 2026-12-15 file header no longer matches the fixed schema of raw.customs_manifest, so the reader must accept the new header and map it to the name downstream already uses. Normalising the header before the BigQuery load keeps the warehouse column, the contract's canonical name and sql/fct_shipments.sql unchanged, and leaves older files (which still carry hs_code) loadable, so the missed day can be replayed. The contract is updated alongside the reader so the producer change is recorded rather than silently absorbed.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/dags/partner_manifest_load.py
+++ b/dags/partner_manifest_load.py
@@ -4,6 +4,23 @@
 from airflow import DAG
 from airflow.providers.google.cloud.sensors.gcs import GCSObjectExistenceSensor
 from airflow.providers.google.cloud.transfers.gcs_to_bigquery import GCSToBigQueryOperator
+from airflow.operators.python import PythonOperator
+from airflow.providers.google.cloud.hooks.gcs import GCSHook
+
+# GlobalCustoms manifest v2.1 (MAIL-8812), effective 2026-12-15: header renamed.
+HEADER_ALIASES = {"hs_tariff_code": "hs_code"}
+
+
+def normalize_manifest_header(ds_nodash, **context):
+    hook = GCSHook()
+    src = f"customs/manifest_{ds_nodash}.csv"
+    dst = f"customs/normalized/manifest_{ds_nodash}.csv"
+    body = hook.download(bucket_name="nw-partner-drops", object_name=src).decode("utf-8")
+    lines = body.splitlines(keepends=True)
+    header = lines[0].rstrip("\r\n").split(",")
+    lines[0] = ",".join(HEADER_ALIASES.get(c, c) for c in header) + "\n"
+    hook.upload(bucket_name="nw-partner-drops", object_name=dst,
+                data="".join(lines), mime_type="text/csv")
 
 with DAG(
     dag_id="partner_manifest_load",
@@ -17,14 +34,18 @@
         object="customs/manifest_{{ ds_nodash }}.csv",
         timeout=3 * 3600,
     )
+    normalize = PythonOperator(
+        task_id="normalize_manifest_header",
+        python_callable=normalize_manifest_header,
+    )
     load = GCSToBigQueryOperator(
         task_id="load_manifest",
         bucket="nw-partner-drops",
-        source_objects=["customs/manifest_{{ ds_nodash }}.csv"],
+        source_objects=["customs/normalized/manifest_{{ ds_nodash }}.csv"],
         destination_project_dataset_table="raw.customs_manifest",
         schema_object="contracts/customs_manifest.schema.json",
         skip_leading_rows=1,
         write_disposition="WRITE_APPEND",
         autodetect=False,
     )
-    wait >> load
+    wait >> normalize >> load
--- a/contracts/customs_manifest.yaml
+++ b/contracts/customs_manifest.yaml
@@ -2,11 +2,14 @@
 dataset: raw
 table: customs_manifest
 producer: GlobalCustoms Partner SFTP -> gs://nw-partner-drops/customs/
-version: 2.0
+version: 2.1
+# 2026-12-15: producer manifest v2.1 (MAIL-8812) renames the file header
+# 'hs_code' -> 'hs_tariff_code'. Canonical name stays hs_code; mapped in
+# dags/partner_manifest_load.py before the BigQuery load.
 columns:
   - {name: manifest_date, type: DATE, required: true}
   - {name: tracking_id, type: STRING, required: true}
-  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
+  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code (producer header hs_tariff_code from 2026-12-15)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `dags/partner_manifest_load.py`: Adds the header-normalisation helper and its imports; the partner's original object is never modified and the copy is overwritten on re-run, so the task is safe to repeat.
- `dags/partner_manifest_load.py`: Runs the normaliser between the sensor and the load and points the load at the normalised copy; schema_object, autodetect=False and WRITE_APPEND are unchanged.
- `contracts/customs_manifest.yaml`: Records the producer's v2.1 rename in the contract while keeping the canonical column name that raw.customs_manifest and sql/fct_shipments.sql already use.

Confirm first:

- [ ] Confirm the DAG's service account can create objects under gs://nw-partner-drops/customs/normalized/ (or identify an internal landing bucket to use instead).
- [ ] Confirm contracts/customs_manifest.schema.json declares hs_code, since it is referenced by the DAG but absent from the repository at HEAD.
- [ ] Confirm no 2026-12-15 rows have landed in raw.customs_manifest before re-running the day.

### Steps for the engineer

1. Review the DAG edit: confirm the platform's service account can create objects under gs://nw-partner-drops/customs/normalized/ (or point the copy at an internal landing bucket if the partner bucket is write-restricted), and confirm contracts/customs_manifest.schema.json declares hs_code as the error message indicates.
2. Dry-run the normaliser against customs/manifest_20261215.csv and inspect the first line of the copy: header must read manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country with the row count unchanged.
3. Deploy the DAG and contract changes, then confirm SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' is 0 before reloading (all three attempts failed with a 400, so nothing should have landed; this guards against a double append under WRITE_APPEND).
4. Re-run the missed day: clear the failed task instance for run scheduled__2026-12-15T02:00:00Z (airflow tasks clear partner_manifest_load -t load_manifest -s 2026-12-15 -e 2026-12-15) or trigger a manual run with ds=2026-12-15; the sensor path is ds-derived so manifest_20261215.csv is found.
5. Verify the load: raw.customs_manifest has roughly 700 rows for 2026-12-15, hs_code is non-null on them, no duplicate tracking_id for that date, and MAX(manifest_date) = 2026-12-15.
6. Re-run shipment_marts for the affected day (fct_shipments rebuilds the last 96 hours, so a normal run picks the manifest rows up), then agg_delivery_kpis and publish_kpis in their existing order; confirm the 2026-12-15 shipments no longer carry NULL hs_code and that not_null_hs_code passes on real values.

### Impact of the change

The daily manifest load accepts the producer's v2.1 header while raw.customs_manifest keeps its hs_code column, so 2026-12-15 and later days load and the tier-1 marts stop carrying NULL hs_code for those shipments. Without the change the day stays missing (catchup=False means it never self-heals) and every subsequent day fails the same way, leaving manifest fields NULL in mart.fct_shipments and the delivery KPIs.

Components touched: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `gcs/nw-partner-drops`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The normaliser writes into the partner's bucket prefix and the DAG's service account may lack object-create permission there, failing the new task. | medium | Check terraform/storage.tf and IAM before release; if the bucket is write-restricted, write the copy to an internal landing bucket and point source_objects at it. |
| The producer changed more than the header (field order or types), so the normalised file still fails or lands misaligned columns. | low | Dry-run the normaliser on manifest_20261215.csv and compare the header and a few rows against the schema before clearing the task; stop and escalate to GlobalCustoms if anything else differs. |
| Re-running the day appends duplicate rows if any partial load had already landed under WRITE_APPEND. | low | Check the 2026-12-15 row count is 0 before the re-run, and check for duplicate tracking_id for that date afterwards. |
| The edited DAG has not been executed; a Python or import error in the new task would fail the run. | low | Run the DAG parse/import check and the dry run before deploying, and watch the first run's task log. |

### How to validate it

| Check | Expected |
|---|---|
| Dry run of normalize_manifest_header on manifest_20261215.csv | First line is manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country and the line count equals the source file's. |
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' before the re-run | 0 rows. |
| After the re-run: SELECT COUNT(*), COUNT(hs_code) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' | Roughly 700 rows (comparable to the 723 on 2026-12-14) and hs_code non-null on all of them. |
| SELECT COUNT(*) FROM (SELECT tracking_id FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' GROUP BY tracking_id HAVING COUNT(*) > 1) | 0 duplicate tracking_ids for the day. |
| ops.dq_results for not_null_hs_code after the mart re-run | PASS with the NULL share back under the 2% threshold, computed on the reloaded manifest rows. |

### Rollback

Revert the DAG and contract commit and stop re-running the day; the customs/normalized/ copies are inert and the partner's original objects were never modified. If the reloaded day is wrong, delete only the 2026-12-15 rows from raw.customs_manifest (manifest_date = DATE '2026-12-15') and re-run the marts.

Roll back when: The reloaded 2026-12-15 rows show misaligned columns (e.g. hs_code values that are not tariff codes), duplicate tracking_ids, or the load fails again after the normaliser ran.

### Alternatives not chosen

- Set autodetect=True or ignore_unknown_values=True on the load: The load would still fail or silently land hs_code = NULL for every new row, which is wrong data rather than a fix.
- Rename the warehouse column to hs_tariff_code and rewrite sql/fct_shipments.sql: It changes the mart's column name for consumers, breaks replay of the older files that still carry hs_code, and would require editing contracts/customs_manifest.schema.json, which is not in the repository.
- Ask GlobalCustoms to revert the rename: The rename is their announced WCO alignment and is already in the 2026-12-15 drop; recovery must not depend on their answer.

### Later

- Escalate: Tell GlobalCustoms the rename arrived with 7 days' notice against the 14-day change_policy in contracts/customs_manifest.yaml; recovery does not depend on their reply.
- Code change: Add a manifest freshness / row-count gate to sql/dq_checks.sql: none of the current checks tests raw.customs_manifest, which is why the missing day passed all DQ gates.
- Code change: Commit contracts/customs_manifest.schema.json to the repository (or generate it from the contract) so the load schema referenced by the DAG is reviewable.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.steps[4]: 700; recommendation.validation[2].expected: 700

## Root cause
The partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812, unactioned). The 2026-12-15 drop carries the new header while our table schema and contract still declare 'hs_code', so the fixed-schema BigQuery load rejects the file. [E11] [E8] [E18]

**Trigger:** Partner GlobalCustoms manifest file format v2.1 effective 2026-12-15 (column hs_code renamed to hs_tariff_code), announced in MAIL-8812

**Failure observed directly:** [E8] [E4]

## Detection
A scheduled tier-2 load is broken by a partner schema change, the day's manifest data is missing from raw and therefore from the tier-1 marts, and a manual fix plus rerun is required. [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed all three attempts and was never made good: raw.customs_manifest still ends at 2026-12-14 while the new file sits in the bucket, and the DAG has catchup=False so the missed day will not self-heal. [E15] [E8] [E14]

## Impact
The 2026-12-15 customs manifest (approx. 700 rows/day based on prior days) was never loaded: raw.customs_manifest stops at 2026-12-14. Downstream tier-1 marts keep running but LEFT JOIN the manifest, so 2026-12-15 shipments (37 rows so far) carry NULL hs_code/declared_value, and DQ checks still report PASS because none tests manifest freshness. With catchup=False the missed day will not be retried automatically. [E15] [E18] [E19]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 daily ingestion is broken and the tier-1 marts (fct_shipments, delivery_kpis) are being served with the manifest fields NULL for 2026-12-15; the day's manifest data is missing and will not self-heal without intervention, though the blast radius is limited to one day's manifest enrichment and no customer-facing outage is shown. [E3] [E15] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing, P4) on a downstream Cloud Run service; unrelated to the manifest schema mismatch and no causal link. |

## Causal chain
1. Partner announces manifest format v2.1 renaming hs_code to hs_tariff_code effective 2026-12-15; the notice is never acted on. (2026-12-08T22:20:00Z) [E11] [E11]
2. The 2026-12-15 manifest is dropped into the bucket with the new header; all earlier files still carry hs_code. (2026-12-15T01:25:17Z) [E8] [E8]
3. The DAG loads the file with autodetect=False against the unchanged raw.customs_manifest schema (hs_code), so BigQuery rejects the header. (2026-12-15T02:01:11Z) [E14] [E9] [E4]
4. All three attempts fail identically and the task instance ends in state failed, firing the alert. (2026-12-15T02:11:43Z) [E5] [E1]
5. raw.customs_manifest receives no 2026-12-15 rows; the tier-1 marts keep running and LEFT JOIN the manifest, leaving manifest fields NULL for the day. (2026-12-15T02:29:22Z) [E15] [E18] [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice that hs_code will be renamed hs_tariff_code from 2026-12-15; ticket stays new/unactioned. | E11 |
| 2026-12-14T01:33:12Z | Last manifest with the old header (hs_code) is dropped. | E8 |
| 2026-12-15T01:25:17Z | First manifest with the new header (hs_tariff_code) is dropped. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with the CSV header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third and final attempt fails; task instance ends failed. | E5 |
| 2026-12-15T02:12:43Z | Composer on_failure_callback alert ALR-12150212-034 fires. | E1 |
| 2026-12-15T02:29:22Z | DQ checks still report PASS while raw.customs_manifest has no 2026-12-15 rows. | E19 |

## Hypotheses considered
- **SUPPORTED**: The partner renamed the manifest column hs_code -> hs_tariff_code effective 2026-12-15, breaking the load against our fixed schema.. The 2026-12-15 drop header carries hs_tariff_code while all earlier files carry hs_code, the partner notice announced exactly this, and the BigQuery error names the mismatch. [E8] [E11] [E4]
- **REFUTED**: Our own code, contract or table schema changed first and broke a previously valid file.. raw.customs_manifest has no schema change history, the contract still declares hs_code with no commits in 14 days, and the DAG is unchanged; the only change is in the incoming file. [E9] [E10] [E18]
- **REFUTED**: Transient BigQuery/provider failure; retries would have succeeded.. No provider incidents overlap the window and the identical deterministic 400 error recurs on all three attempts. [E7] [E4]
- **REFUTED**: The pipeline machinery itself stalled (scheduler/worker) with a healthy source.. The scheduler ran the task and the source file arrived on time; the failure is a data-contract mismatch in the payload, not a stalled stage. [E8] [E5]

## Confidence and gaps
The header change is visible in the drop file, the partner notice announces it, the BigQuery error names the exact mismatch, and our schema/contract/code are shown unchanged; provider and transient causes are excluded.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 700

Playbooks used: schema_contract, application_code_defect, gcp_service, data_pipeline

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
  > Task partner_manifest_load.load_manifest (try 2/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > try_number=3 | state=failed | duration_s=17
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z size=47672B
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > gs://nw-partner-drops/customs/manifest_20261214.csv created=2026-12-14T01:33:12Z size=46392B
- **E9** (describe_table {'table': 'raw.customs_manifest'})
  > hs_code VARCHAR
  > schema change history:
  (none recorded)
- **E10** (repo_log {'path': 'contracts/customs_manifest.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E11** (search_tickets {'query': 'customs manifest hs_tariff_code schema', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
  > [GlobalCustoms] Manifest file format v2.1 - effective 2026-12-15
- **E14** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json",
  > catchup=False,
  > autodetect=False,
- **E15** (query_warehouse {'sql': "SELECT 'raw' AS src, CAST(manifest_date AS VARCHAR) AS dt, COUNT(*) AS n FROM raw.customs_manifest WHERE manifest_date >= DATE '2026-12-12' GROUP BY 1,2 ORDER BY 2"})
  > raw | 2026-12-14 | 723
- **E16** (query_warehouse {'sql': "SELECT CAST(first_scan_ts AS DATE) AS dt, COUNT(*) AS n FROM mart.fct_shipments WHERE first_scan_ts >= TIMESTAMP '2026-12-12 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 | 37
- **E18** (repo_grep {'pattern': 'hs_code|hs_tariff_code|customs_manifest'})
  > - {name: hs_code, type: STRING, required: true
  > LEFT JOIN raw.customs_manifest m USING (tracking_id)
- **E19** (query_warehouse {'sql': "SELECT check_name, status, COUNT(*) AS n, MAX(run_ts) AS last_run FROM ops.dq_results WHERE run_ts >= TIMESTAMP '2026-12-14 00:00:00' GROUP BY 1,2 ORDER BY 1,2"})
  > not_null_hs_code | PASS | 27 | 2026-12-15 02:29:22

## Usage
LLM calls: 12, input tokens: 133277, output tokens: 18531, tool calls: 24 (triage 7), wall time: 77.4s.
