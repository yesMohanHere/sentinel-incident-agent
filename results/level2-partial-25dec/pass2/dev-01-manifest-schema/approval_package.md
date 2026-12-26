# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task load_manifest in DAG partner_manifest_load failed after 3 retries with a BigQuery 400 CSV header/schema mismatch: the 2026-12-15 drop has header field 'hs_tariff_code' where the provided schema expects 'hs_code'. |
| **Why** | The producer GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced 2026-12-08, only 7 days ahead of the 14-day notice required by the contract, and never actioned). Our loader uses a static schema object with autodetect=False, so the first drop with the new header fails BigQuery's CSV header/schema validation on every retry. |
| **What to change** | Code change: Make the manifest loader accept the producer's renamed column: point the load at a schema object that declares hs_tariff_code (mapped into the existing hs_code column), update the recorded contract to v2.1, then re-run the 2026-12-15 load and rebuild the affected mart rows. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `gcs/nw-partner-drops` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Make the manifest loader accept the producer's renamed column: point the load at a schema object that declares hs_tariff_code (mapped into the existing hs_code column), update the recorded contract to v2.1, then re-run the 2026-12-15 load and rebuild the affected mart rows. [E4] [E11] [E16]

Why this fixes it: The load fails deterministically because the 2026-12-15 drop carries header field hs_tariff_code while the loader passes a static schema object with autodetect=False that declares hs_code, so BigQuery rejects the CSV header on every retry. The producer's rename is permanent (WCO alignment, effective 2026-12-15), so the reader must accept the new header and map it onto the column name downstream already uses (mart.fct_shipments selects m.hs_code). Updating the contract alongside the reader keeps the recorded agreement truthful, and re-running the failed day repairs the missing rows.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/dags/partner_manifest_load.py
+++ b/dags/partner_manifest_load.py
@@ -22,7 +22,7 @@
         bucket="nw-partner-drops",
         source_objects=["customs/manifest_{{ ds_nodash }}.csv"],
         destination_project_dataset_table="raw.customs_manifest",
-        schema_object="contracts/customs_manifest.schema.json",
+        schema_object="contracts/customs_manifest_v2_1.schema.json",
         skip_leading_rows=1,
         write_disposition="WRITE_APPEND",
         autodetect=False,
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
+  - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code (producer header field hs_tariff_code from 2026-12-15)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `dags/partner_manifest_load.py`: Point the load at a schema object that declares the new header field hs_tariff_code for the hs_code column. The referenced contracts/customs_manifest.schema.json does not exist in the repository (E20), so the schema object is supplied outside the repo; the new file must be added there with the same six fields, hs_tariff_code in position 3, and the column name kept as hs_code so raw.customs_manifest and mart.fct_shipments need no change. Keep the old object in place so pre-2026-12-15 files still load.
- `contracts/customs_manifest.yaml`: Record the producer's v2.1 format in the contract: the file header field is hs_tariff_code from 2026-12-15 while the table column stays hs_code, so the contract matches what the loader now accepts.

Confirm first:

- [ ] Confirm the schema object location used by schema_object is provisioned outside the repository and can be updated by the team.
- [ ] Confirm the producer's rename is permanent (MAIL-8812, effective 2026-12-15) and no further header changes are announced.
- [ ] Confirm raw.customs_manifest still has 0 rows for 2026-12-15 before re-running the load.

### Steps for the engineer

1. Review the two edits; confirm with the partner-integrations owner that the schema object is provisioned outside the repo and that the new object declares hs_tariff_code in position 3 mapped to column hs_code (same types, skip_leading_rows=1, WRITE_APPEND unchanged).
2. Add contracts/customs_manifest_v2_1.schema.json to the schema-object location with the six fields in order: manifest_date DATE, tracking_id STRING, hs_tariff_code STRING (column name hs_code), declared_value_usd FLOAT64, origin_country STRING, dest_country STRING. Leave the existing schema object in place.
3. Deploy the DAG change and contract update; verify a pre-2026-12-15 file still loads by checking that raw.customs_manifest row count for 2026-12-14 is unchanged (no new rows, no error) if you re-run that date in a scratch table.
4. Re-run the failed run scheduled__2026-12-15T02:00:00Z (or clear task load_manifest for 2026-12-15) so customs/manifest_20261215.csv loads into raw.customs_manifest.
5. Confirm raw.customs_manifest now has rows for 2026-12-15 and MAX(manifest_date) = 2026-12-15, then re-run shipment_marts for 2026-12-15 so mart.fct_shipments picks up hs_code for that day's shipments.
6. Ask GlobalCustoms (ticket MAIL-8812) to confirm no further header changes are coming and note the 7-day notice against the 14-day contract policy; do not block recovery on their reply.

### Impact of the change

The daily manifest load starts succeeding again and the 2026-12-15 manifest rows reach raw.customs_manifest, so mart.fct_shipments and mart.delivery_kpis get hs_code for that day's shipments instead of NULL. Without the change every subsequent daily run fails the same way and manifest-derived fields stay stale.

Components touched: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `gcs/nw-partner-drops`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The new schema object is not provisioned where the DAG expects it, so the load fails with a missing-object error instead of a header mismatch. | medium | Confirm the object exists and is readable by the Composer service account before deploying the DAG edit; keep the old object so rollback is a one-line revert. |
| The new schema object declares the column as hs_tariff_code rather than hs_code, which would create a second column and leave mart.fct_shipments.hs_code NULL. | medium | Check the object's field names before release: the third field must be named hs_code with the header field hs_tariff_code; verify with a SELECT of hs_code from raw.customs_manifest for 2026-12-15 after the re-run. |
| Re-running the 2026-12-15 load twice appends duplicate rows because write_disposition is WRITE_APPEND. | low | Check raw.customs_manifest row count for 2026-12-15 is 0 before clearing the task, and do not clear it again once rows are present. |
| Older manifest files stop loading if the old schema object is removed. | low | Keep the previous schema object in place; only the DAG's schema_object reference changes. |

### How to validate it

| Check | Expected |
|---|---|
| Before release: inspect the new schema object's field list. | Six fields in order, third named hs_code with header field hs_tariff_code, types unchanged. |
| After re-running load_manifest for 2026-12-15: SELECT COUNT(*), MAX(manifest_date) FROM raw.customs_manifest WHERE manifest_date = '2026-12-15'. | Row count matches the 47672B drop (non-zero) and MAX(manifest_date) = 2026-12-15. |
| After re-running shipment_marts: SELECT COUNT(*) FROM mart.fct_shipments WHERE DATE(first_scan_ts) = '2026-12-15' AND hs_code IS NULL. | Drops to the pre-incident baseline (no longer all NULL for the day). |
| Composer task history for partner_manifest_load.load_manifest. | The 2026-12-15 run reaches success with no 400 header/schema error. |

### Rollback

Revert the schema_object line in dags/partner_manifest_load.py to contracts/customs_manifest.schema.json and revert the contract version edit; the old schema object was left in place.

Roll back when: The load fails with a schema/object error after the change, or raw.customs_manifest shows a second hs_tariff_code column or NULL hs_code for 2026-12-15 rows after a successful load.

### Alternatives not chosen

- Set autodetect=True on the load task.: Autodetect would infer a new hs_tariff_code column and leave hs_code NULL, breaking mart.fct_shipments and the contract; it also changes types silently for every future drop.
- Ask GlobalCustoms to revert the rename to hs_code.: The rename is a deliberate WCO alignment effective 2026-12-15; recovery should not depend on the producer's answer.
- Rename the column in raw.customs_manifest and downstream SQL to hs_tariff_code.: Larger blast radius across raw, mart and DQ checks for no benefit; mapping the header to the existing column name is the smallest change.

### Later

- Code change: Add a DQ check that fails when raw.customs_manifest has no rows for the previous day, so a missing manifest day is not silent (the not_null_hs_code check passes on NULLs from the LEFT JOIN).
- Escalate: Raise the 7-day notice for a breaking rename against the 14-day change_policy in contracts/customs_manifest.yaml with the partner-integrations owner and GlobalCustoms.
- Code change: Commit the schema object JSON into the repository so the loader's schema_object path is version-controlled and reviewable.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The producer GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced 2026-12-08, only 7 days ahead of the 14-day notice required by the contract, and never actioned). Our loader uses a static schema object with autodetect=False, so the first drop with the new header fails BigQuery's CSV header/schema validation on every retry. [E11] [E13] [E16]

**Trigger:** GlobalCustoms manifest file format v2.1 effective 2026-12-15: column 'hs_code' renamed to 'hs_tariff_code' (MAIL-8812, 2026-12-08)

**Failure observed directly:** [E9] [E4]

## Detection
A deterministic schema mismatch broke the daily tier-2 manifest load; the run was not made good, the 2026-12-15 manifest rows are absent from raw.customs_manifest, and the next scheduled run will fail the same way unless someone updates the contract/schema and backfills. [E4] [E15] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed all three tries and no later successful load exists; raw.customs_manifest still has zero rows for 2026-12-15 while shipment_marts keeps succeeding, so the day's manifest data is missing where consumers read it. [E15] [E5] [E14]

## Impact
The 2026-12-15 customs manifest (47672B drop) was not loaded: raw.customs_manifest has 0 rows for 2026-12-15 and max manifest_date 2026-12-14. Downstream shipment_marts runs still succeed, so mart.fct_shipments / mart.delivery_kpis for 2026-12-15 shipments will have NULL hs_code (LEFT JOIN), and the not_null_hs_code DQ check still passes, so the gap is silent. If unaddressed, every subsequent daily run fails the same way and the manifest-derived fields stay stale. [E15] [E18] [E17]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 ingestion DAG is broken and its 2026-12-15 data is missing, which propagates into tier-1 mart.fct_shipments / mart.delivery_kpis via the LEFT JOIN on tracking_id (hs_code will be NULL for the day's shipments). The tier-1 DAG still succeeds and the DQ checks still pass, so external impact is limited and no customer-facing SLA breach is evidenced yet; the failure is ongoing and needs intervention. [E3] [E18] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | Cloud Run eta-api managed TLS certificate expiry notice (20 days, automatic renewal, P4) is unrelated to the customs manifest CSV schema mismatch; no causal link and no impact on the manifest load. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1: hs_code renamed to hs_tariff_code effective 2026-12-15 (7 days notice vs 14-day contract policy); the ticket stays new and the contract/schema are not updated. (2026-12-08T22:20:00Z) [E11] [E13]
2. The 2026-12-15 drop manifest_20261215.csv arrives in gs://nw-partner-drops/customs/ with the new header hs_tariff_code; all earlier drops still carry hs_code. (2026-12-15T01:25:17Z) [E9] [E9]
3. The 02:00Z DAG run loads the file with the static schema object and autodetect=False; BigQuery rejects the CSV header against the table schema. (2026-12-15T02:01:11Z) [E16] [E4]
4. All three tries fail identically and the task instance ends failed, firing the Composer on_failure_callback alert. (2026-12-15T02:11:43Z) [E4] [E1]
5. raw.customs_manifest has no 2026-12-15 rows; shipment_marts still succeeds, so mart.fct_shipments joins the manifest on tracking_id and gets NULL hs_code for the day's shipments. (2026-12-15T02:29:22Z) [E15] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice that hs_code will be renamed hs_tariff_code from 2026-12-15 (ticket MAIL-8812, still new). | E11 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv is dropped in gs://nw-partner-drops/customs/ with the new hs_tariff_code header. | E9 |
| 2026-12-15T02:01:11Z | First load_manifest try fails with BigQuery 400 CSV header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third try fails; task instance ends failed and the Composer failure alert fires. | E4 |
| 2026-12-15T02:29:22Z | shipment_marts DQ checks pass (not_null_hs_code 0.0, row_count_fct 3454 vs 3476), so the missing manifest is not flagged. | E17 |

## Hypotheses considered
- **SUPPORTED**: The producer renamed the manifest column hs_code -> hs_tariff_code, breaking the load against the existing table schema (schema_contract).. The 2026-12-15 drop header has hs_tariff_code while all earlier drops have hs_code, the error names exactly that mismatch, and the producer notice announced the rename for 2026-12-15. [E9] [E4] [E11]
- **REFUTED**: Our own change to the DAG, contract or table schema caused the mismatch.. No commits to the contract in 14 days, no recorded schema change on raw.customs_manifest, and the recent changes (secret rotation, mart dataViewer grant, eta-api deploy) do not touch the manifest load. [E8] [E10] [E6]
- **REFUTED**: A transient GCS/BigQuery platform error caused the failure and retries would have succeeded.. Status pages show no incidents, and the error is a deterministic schema-validation 400 repeated identically on all three tries. [E7] [E4]
- **REFUTED**: The cloudrun/eta-api TLS certificate expiry notice is part of this incident.. It is a P4 notice for a managed certificate expiring in 20 days with automatic renewal, on an unrelated downstream service. [E2]

## Confidence and gaps
The structural difference is visible in the drop file, matches the BigQuery error verbatim, the onset coincides exactly with the first payload carrying the new header, and the producer notice plus unchanged contract/schema explain the failure; alternative causes are excluded by clean status pages, no repo/schema changes and deterministic retries.

Playbooks used: schema_contract, infra_config_change, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
- **E2** (list_alerts {})
  > The managed certificate of the ETA API custom domain expires in 20 days. Renewal is automatic.
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 2/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > Provided Schema does not match Table nw-data-prod:raw.customs_manifest.
- **E6** (list_changes {'start': '2026-12-13T14:12:43Z'})
  > Deployed eta-api revision eta-api-00213-qox (feat: add carrier logo to ETA response)
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (repo_log {'path': 'contracts/customs_manifest.yaml', 'since': 'now-14d'})
  > (no commits match)
- **E9** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > manifest_date,tracking_id,hs_code,declared_value_usd,origin_country,dest_country
- **E10** (describe_table {'table': 'raw.customs_manifest'})
  > schema change history:
  (none recorded)
- **E11** (search_tickets {'query': 'customs manifest hs_code hs_tariff_code schema change', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
- **E13** (repo_read_file {'path': 'contracts/customs_manifest.yaml'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
  > Producer must give 14 days notice for breaking changes (rename/remove/type change).
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T00:00:00Z', 'limit': 20})
  > shipment_marts.fct_shipments success: 27
- **E15** (query_warehouse {'sql': "SELECT 'raw_max' AS k, CAST(MAX(manifest_date) AS VARCHAR) AS v FROM raw.customs_manifest UNION ALL SELECT 'raw_rows_20261215', CAST(COUNT(*) AS VARCHAR) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-15' UNION ALL SELECT 'raw_rows_20261214', CAST(COUNT(*) AS VARCHAR) FROM raw.customs_manifest WHERE manifest_date = DATE '2026-12-14'"})
  > raw_max | 2026-12-14
  > raw_rows_20261215 | 0
- **E16** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > schema_object="contracts/customs_manifest.schema.json"
  > autodetect=False
- **E17** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 15'})
  > not_null_hs_code | mart.fct_shipments | PASS | 0.0 | 0.02
- **E18** (repo_grep {'pattern': 'customs_manifest|hs_code'})
  > LEFT JOIN raw.customs_manifest m USING (tracking_id)

## Usage
LLM calls: 11, input tokens: 127160, output tokens: 13675, tool calls: 24 (triage 7), wall time: 73.0s.
