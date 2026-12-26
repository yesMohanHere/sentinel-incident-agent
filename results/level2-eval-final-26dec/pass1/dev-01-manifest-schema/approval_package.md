# Approval package: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-034 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Task load_manifest in DAG partner_manifest_load failed after 3 retries with a BigQuery 400 header/schema mismatch: the 2026-12-15 manifest CSV header field 'hs_tariff_code' does not match the provided schema field 'hs_code' for raw.customs_manifest. |
| **Why** | The customs partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08, not acted on). Our contract still declares hs_code and the loader runs with autodetect=False against an explicit schema, so BigQuery rejects the new header on every retry. |
| **What to change** | Code change: Accept the partner's renamed column: point the loader's schema at hs_tariff_code, add a nullable hs_tariff_code column to raw.customs_manifest, and have fct_shipments read COALESCE(hs_tariff_code, hs_code) so the mart column name is unchanged; then load the one failed 2026-12-15 manifest and rebuild fct_shipments. **(PROPOSED, NOT APPLIED)** |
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

Accept the partner's renamed column: point the loader's schema at hs_tariff_code, add a nullable hs_tariff_code column to raw.customs_manifest, and have fct_shipments read COALESCE(hs_tariff_code, hs_code) so the mart column name is unchanged; then load the one failed 2026-12-15 manifest and rebuild fct_shipments. [E4] [E11] [E18]

Why this fixes it: The load fails because the CSV header now says hs_tariff_code while the explicit schema and table still declare hs_code, and autodetect is off. Renaming the schema field and adding the column to the table lets the new file load, while keeping hs_code in the table and coalescing in the mart preserves the 5,133 historical rows and every downstream consumer of mart.fct_shipments.hs_code. The 2026-12-15 rows were never written, so the repair is one targeted run of the date-templated DAG plus a CREATE OR REPLACE rebuild of the mart.

Component: `composer/partner_manifest_load` (owner: data-eng). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/sql/fct_shipments.sql
+++ b/sql/fct_shipments.sql
@@ -20,7 +20,7 @@
   s.delivered_ts,
   o.promised_delivery_ts,
   s.delivered_ts IS NOT NULL AND s.delivered_ts <= o.promised_delivery_ts AS on_time,
-  m.hs_code,
+  COALESCE(m.hs_tariff_code, m.hs_code) AS hs_code,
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
+  - {name: hs_tariff_code, type: STRING, required: true, description: "Harmonized System tariff code (renamed from hs_code by GlobalCustoms format v2.1, effective 2026-12-15; raw.customs_manifest keeps hs_code for rows loaded before that date)"}
   - {name: declared_value_usd, type: FLOAT64, required: true}
   - {name: origin_country, type: STRING, required: true}
   - {name: dest_country, type: STRING, required: true}
````

- `sql/fct_shipments.sql`: Read the new column for rows loaded from 2026-12-15 onward and fall back to the old column for the 5,133 historical rows, keeping the mart column name hs_code so no downstream query changes.
- `contracts/customs_manifest.yaml`: Record the producer's v2.1 rename in the contract so the declared schema matches the files now arriving.

Confirm first:

- [ ] Confirm the schema JSON the DAG resolves as contracts/customs_manifest.schema.json in the Composer bucket currently declares hs_code as the third field, and that it is the file the operator reads.
- [ ] Confirm raw.customs_manifest has no 2026-12-15 rows before the manual run.
- [ ] Confirm the mart owner accepts that the 2026-12-15 period in mart.delivery_kpis will be a gap rather than a re-run.

### Steps for the engineer

1. Locate the schema JSON the DAG resolves as contracts/customs_manifest.schema.json (Composer bucket / DAG sync source) and confirm it currently declares hs_code as the third field; rename that field to hs_tariff_code, keeping position, type STRING and required, and change nothing else.
2. Confirm raw.customs_manifest has zero rows with manifest_date = '2026-12-15' and that its columns are manifest_date, tracking_id, hs_code, declared_value_usd, origin_country, dest_country, _load_ts.
3. Add a nullable column: ALTER TABLE raw.customs_manifest ADD COLUMN hs_tariff_code STRING. Do not rename or drop hs_code; the historical rows keep their values there.
4. Apply the two repository edits (sql/fct_shipments.sql COALESCE, contracts/customs_manifest.yaml version 2.1) and release the updated schema JSON together with them.
5. Trigger partner_manifest_load once for logical date 2026-12-15 (ds_nodash=20261215) so it loads customs/manifest_20261215.csv. Do not re-run any other day: the task uses WRITE_APPEND and would duplicate rows.
6. Let the next shipment_marts run rebuild mart.fct_shipments (CREATE OR REPLACE, safe to repeat) and confirm the 2026-12-15 shipments now have hs_code; treat the 2026-12-15 period in mart.delivery_kpis as a gap for the mart owner to decide on, because agg_delivery_kpis appends rows stamped with the current time and must not simply be re-run.

### Impact of the change

Once released, the daily manifest load accepts the partner's v2.1 header and the 2026-12-15 customs data lands in raw.customs_manifest; mart.fct_shipments stops carrying NULL hs_code for 2026-12-15 shipments while its column name and the historical rows are unchanged. If nothing is done, every subsequent daily drop fails the same way and the customs enrichment stays missing and silent, because the dq gate only documents the not_null_hs_code threshold.

Components touched: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `gcs/nw-partner-drops`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The schema JSON edited in the Composer bucket is not the file the DAG resolves, so the load keeps failing with the same 400 header mismatch. | medium | Before the manual run, confirm the resolved path and that the JSON has 6 fields in the same order with hs_tariff_code third; the first manual run is the proof. |
| A historical manifest file (header hs_code) is reloaded after the schema change and is rejected. | low | Do not reload pre-2026-12-15 days; keep the v2.0 schema alongside if a historical reload is ever needed. |
| Re-running partner_manifest_load for more than the 2026-12-15 date duplicates rows, because the task uses WRITE_APPEND. | medium | Trigger exactly one manual run for ds_nodash=20261215 and verify the row count for that manifest_date afterwards. |
| Re-running agg_delivery_kpis to 'catch up' writes rows for the current period and leaves 2026-12-15 missing in mart.delivery_kpis. | medium | Do not re-run it as part of the repair; record the 2026-12-15 period as a gap and let the mart owner decide on a targeted backfill. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date = '2026-12-15' after the manual run | roughly 700-790 rows (historical daily volume), with hs_tariff_code non-null on those rows |
| SELECT COUNT(*) FROM raw.customs_manifest WHERE manifest_date < '2026-12-15' AND hs_code IS NULL | unchanged from before the change; historical rows still populated via hs_code |
| SELECT COUNT(*) FROM mart.fct_shipments WHERE hs_code IS NULL after the next shipment_marts run | drops from 1292 toward 0 for 2026-12-15 shipments; the not_null_hs_code gate (<= 2%) passes |
| SELECT column_name FROM information_schema.columns WHERE table_name = 'customs_manifest' | both hs_code and hs_tariff_code present; no column dropped or renamed |

### Rollback

Revert the schema JSON field back to hs_code, revert the COALESCE line in sql/fct_shipments.sql and the contract version, and redeploy; the added nullable hs_tariff_code column is inert and can stay.

Roll back when: The manual 2026-12-15 run still fails with the same 400 header/schema mismatch, or mart.fct_shipments shows hs_code NULL for rows that previously had a value.

### Alternatives not chosen

- Turn on autodetect=True in the loader so BigQuery infers the header.: It would silently change the table schema on every drop and still leave the mart reading a column named hs_code; it hides the contract break instead of recording it.
- Rename the hs_code column in raw.customs_manifest to hs_tariff_code.: It rewrites 5,133 historical rows and breaks every consumer of mart.fct_shipments.hs_code; an additive column plus COALESCE is smaller and reversible.
- Ask GlobalCustoms to revert the rename.: The rename is their announced v2.1 format and is already in the 2026-12-15 file; recovery must not depend on their answer.

### Later

- Code change: Keep contracts/customs_manifest.schema.json in the repository so the loader's schema and the declared contract cannot drift apart again.
- Code change: Add a header-vs-contract check (or a dq gate that fails on NULL hs_code above the 2% threshold) so a partner column rename fails loudly instead of silently producing NULLs in mart.fct_shipments.
- Escalate: Ask GlobalCustoms to confirm no further v2.1 changes and to honour the 14-day notice in the contract's change_policy (notice for this rename was 7 days); do not make recovery depend on their answer.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: dags/partner_manifest_load.py adds rows each time it runs; sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.validation[0].expected: 700

## Root cause
The customs partner GlobalCustoms renamed the manifest column 'hs_code' to 'hs_tariff_code' effective 2026-12-15 (announced in MAIL-8812 on 2026-12-08, not acted on). Our contract still declares hs_code and the loader runs with autodetect=False against an explicit schema, so BigQuery rejects the new header on every retry. [E11] [E8] [E12]

**Trigger:** GlobalCustoms manifest file format v2.1: column 'hs_code' renamed to 'hs_tariff_code' effective 2026-12-15 (MAIL-8812), first seen in manifest_20261215.csv

**Failure observed directly:** [E8] [E4] [E18]

## Detection
A real, unrecovered failure: the partner's renamed column breaks the daily load, the 2026-12-15 manifest is not in raw.customs_manifest, and downstream mart.fct_shipments is being built with NULL hs_code for the new day. [E4] [E13] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 manifest load failed all three retries and no 2026-12-15 rows exist in raw.customs_manifest, so the day's customs enrichment is still missing and the same header mismatch will recur on every subsequent drop until the contract is updated. [E5] [E13] [E8]

## Impact
The 2026-12-15 customs manifest (~700-790 rows/day historically) was not loaded into raw.customs_manifest; the last loaded manifest_date is 2026-12-14. Downstream shipment_marts still runs successfully, so mart.fct_shipments is built with NULL hs_code for 2026-12-15 shipments (1292 NULL hs_code rows overall) and ops.dq_results reports no failing checks, making the gap silent. Without a contract/schema update the same failure will repeat on every daily drop. [E13] [E20] [E18]

Affected components: `gcs/nw-partner-drops`, `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

Severity rationale: A tier-2 daily ingestion DAG is broken (all retries failed) and the tier-1 marts downstream (mart.fct_shipments, mart.delivery_kpis) are degraded: the 2026-12-15 customs manifest is absent from raw.customs_manifest and fct_shipments carries NULL hs_code for the new day. Impact is internal/analytics rather than direct customer-facing, and the failure will recur daily until the contract is updated. [E3] [E5] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150136-713 | separate | Cloud Run eta-api TLS certificate expiry notice (20 days out, automatic renewal) is unrelated to the customs manifest CSV header mismatch; no causal link and no shared component. |

## Causal chain
1. GlobalCustoms announces manifest format v2.1: hs_code renamed to hs_tariff_code effective 2026-12-15; no action taken on our side. (2026-12-08T22:20:00Z) [E11]
2. The 2026-12-15 drop manifest_20261215.csv arrives in gs://nw-partner-drops with the new header hs_tariff_code (all earlier files still had hs_code). (2026-12-15T01:25:17Z) [E8] [E8]
3. The DAG loads with an explicit schema object and autodetect=False, while contracts/customs_manifest.yaml and raw.customs_manifest still expect hs_code. (2026-12-15T02:01:00Z) [E12] [E18] [E9]
4. BigQuery rejects the CSV with 400 header/schema mismatch on all three attempts; the task ends failed and the alert fires. (2026-12-15T02:11:43Z) [E4] [E5] [E1]
5. raw.customs_manifest has no 2026-12-15 rows; shipment_marts still succeeds and fct_shipments LEFT JOINs the manifest, leaving hs_code NULL for the new day. (2026-12-15T02:25:33Z) [E13] [E18] [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-08T22:20:00Z | GlobalCustoms emails notice MAIL-8812: hs_code renamed to hs_tariff_code effective 2026-12-15. | E11 |
| 2026-12-14T02:02:57Z | Last successful load: manifest_date 2026-12-14 loaded into raw.customs_manifest. | E13 |
| 2026-12-15T01:25:17Z | manifest_20261215.csv uploaded to gs://nw-partner-drops with header hs_tariff_code. | E8 |
| 2026-12-15T02:01:11Z | First load attempt fails with 400 header/schema mismatch. | E4 |
| 2026-12-15T02:11:43Z | Third attempt fails; task instance ends in state failed. | E5 |
| 2026-12-15T02:12:43Z | Alert ALR-12150212-034 fires from the Composer on_failure_callback. | E1 |
| 2026-12-15T02:25:33Z | shipment_marts run completes; fct_shipments updated with NULL hs_code for the new day. | E20 |

## Hypotheses considered
- **SUPPORTED**: The customs partner renamed the manifest column hs_code -> hs_tariff_code, breaking our unchanged contract/schema (schema_contract).. The 2026-12-15 file is the first with the new header, the partner announced it in MAIL-8812, our contract still declares hs_code, and the BigQuery error names exactly that mismatch. [E8] [E11] [E4]
- **REFUTED**: Our own code or contract change renamed the expected column or altered the loader (application_code_defect).. No repo commit in the last 10 days touches the loader or contract (only terraform retention and README docs), and the contract still declares hs_code, matching the table schema. [E10] [E18] [E9]
- **REFUTED**: A BigQuery/platform fault altered the table schema or load behaviour (gcp_service).. No status-page incidents overlap the window, the table schema has no recorded change, and only this one workload fails while other BigQuery jobs succeed. [E7] [E9] [E17]
- **REFUTED**: Downstream shipment_marts also broke and propagated the failure (data_pipeline).. All shipment_marts tasks succeeded through the 02:15Z run; the failure is confined to the manifest load, though the mart silently carries NULL hs_code. [E17] [E20]

## Confidence and gaps
The partner notice, the first file with the new header, the unchanged contract/schema and the exact BigQuery error all line up; no competing change or provider event exists.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 700

Playbooks used: schema_contract, application_code_defect, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Task load_manifest in DAG partner_manifest_load failed (run_id scheduled__2026-12-15T02:00:00Z).
  > "fired_at": "2026-12-15T02:12:43Z"
- **E3** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/partner_manifest_load
  type: composer_dag
  tier: 2
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'
  > Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data
  > Task partner_manifest_load.load_manifest (try 3/3) failed: 400 Error while reading data
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > partner_manifest_load.load_manifest failed: 1
  > error=google.api_core.exceptions.BadRequest: 400 Error while reading data
  > try_number=3 | state=failed | duration_s=17
- **E7** (get_service_health {'start': '2026-12-14T02:12:43Z'})
  > No status-page incidents overlapping [2026-12-14T02:12:43Z, 2026-12-15T02:40:00Z]
- **E8** (list_storage_objects {'bucket': 'nw-partner-drops'})
  > manifest_date,tracking_id,hs_tariff_code,declared_value_usd,origin_country,dest_country
  > gs://nw-partner-drops/customs/manifest_20261215.csv created=2026-12-15T01:25:17Z
- **E9** (describe_table {'table': 'raw.customs_manifest'})
  > hs_code VARCHAR
  > schema change history:
  (none recorded)
- **E10** (repo_log {'since': 'now-10d', 'limit': 20})
  > terraform: extend logs archive retention to 400d
- **E11** (search_tickets {'query': 'customs manifest hs_code hs_tariff_code partner schema', 'limit': 10})
  > from 2026-12-15 the column 'hs_code' in daily manifest files will be renamed to 'hs_tariff_code'
- **E12** (repo_read_file {'path': 'dags/partner_manifest_load.py'})
  > autodetect=False,
  > schema_object="contracts/customs_manifest.schema.json"
- **E13** (query_warehouse {'sql': 'SELECT manifest_date, COUNT(*) AS rows, MAX(_load_ts) AS last_load FROM raw.customs_manifest GROUP BY 1 ORDER BY 1 DESC LIMIT 12'})
  > 2026-12-14 | 723 | 2026-12-14 02:02:57
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T00:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 27
- **E18** (repo_grep {'pattern': 'hs_code|hs_tariff_code|customs_manifest'})
  > - {name: hs_code, type: STRING, required: true, description: "Harmonized System tariff code"}
  > LEFT JOIN raw.customs_manifest m USING (tracking_id)
- **E20** (query_warehouse {'sql': "SELECT 'fct_shipments' AS chk, COUNT(*) AS rows, MAX(updated_at) AS latest, SUM(CASE WHEN hs_code IS NULL THEN 1 ELSE 0 END) AS null_hs FROM mart.fct_shipments\nUNION ALL\nSELECT 'dq_results_latest', COUNT(*), MAX(run_ts), SUM(CASE WHEN status <> 'PASS' THEN 1 ELSE 0 END) FROM ops.dq_results\nUNION ALL\nSELECT 'delivery_kpis_latest', COUNT(*), MAX(computed_at), 0 FROM mart.delivery_kpis"})
  > fct_shipments | 3454 | 2026-12-15 02:25:33 | 1292
  > dq_results_latest | 360 | 2026-12-15 02:29:22 | 0

## Usage
LLM calls: 12, input tokens: 143747, output tokens: 14037, tool calls: 25 (triage 7), wall time: 60.9s.
