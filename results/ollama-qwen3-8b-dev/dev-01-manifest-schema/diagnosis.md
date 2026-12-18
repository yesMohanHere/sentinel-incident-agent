# Incident diagnosis: Composer task failure: partner_manifest_load.load_manifest

*Alert ALR-12150212-780 fired 2026-12-15T02:12:43Z; investigated at 2026-12-15T02:40:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `gcs/nw-partner-drops` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Root cause
The CSV data source for raw.customs_manifest contains a column named 'hs_tariff_code' instead of the expected 'hs_code', causing a schema mismatch. [E3] [E10]

**Trigger:** data source change

## Detection
The schema mismatch between the CSV data source and the expected schema for raw.customs_manifest caused the DAG task to fail. [E3] [E4]

## Impact
The DAG task failed, preventing data ingestion into bq/raw.customs_manifest and affecting downstream processes like bq/mart.fct_shipments.

Affected components: `composer/partner_manifest_load`, `bq/raw.customs_manifest`, `composer/shipment_marts`

## Causal chain
1. The CSV data source for raw.customs_manifest contains a column named 'hs_tariff_code' instead of the expected 'hs_code'. [E3]
2. The DAG task 'load_manifest' failed due to schema mismatch, preventing data ingestion into bq/raw.customs_manifest. [E4]
3. The failure in the DAG task disrupted downstream processes, including bq/mart.fct_shipments and bq/mart.delivery_kpis. [E2]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T02:00:00Z | DAG partner_manifest_load scheduled. | E4 |
| 2026-12-15T02:12:43Z | Task load_manifest failed due to schema mismatch. | E1 |

## Hypotheses considered
- **SUPPORTED**: The CSV data source for raw.customs_manifest has a schema mismatch with the expected 'hs_code' field, now containing 'hs_tariff_code' instead.. The error logs and schema description confirm the presence of 'hs_tariff_code' in the data source. 
- **REFUTED**: A recent code change introduced a SQL transformation error in the load_manifest task, causing schema mismatch.. No code changes were found in the DAG file, and the schema contract was not updated. 

## Confidence and gaps
The evidence from the error logs, schema description, and data source confirmation strongly supports the hypothesis that the data source has a schema mismatch. No contradictory evidence was found.

## Security notes
- None.

## Evidence cited
- **E2** (get_topology {'component': 'composer/partner_manifest_load', 'depth': 3})
  > composer/shipment_marts (tier 1, composer_dag)
- **E3** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T22:12:43Z', 'limit': 25})
  > 2026-12-15T02:01:11Z ERROR composer/partner_manifest_load: Task partner_manifest_load.load_manifest (try 1/3) failed: 400 Error while reading data, error message: CSV table references column position 2, but line starting at position:0 contains a header field 'hs_tariff_code' that does not match the provided schema
  > CSV table references column position 2, but line starting at position:0 contains a header field 'hs_tariff_code' that does not match the provided schema field 'hs_code'.
- **E4** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T14:12:43Z', 'limit': 12})
  > start=2026-12-15T02:11:26Z | end=2026-12-15T02:11:43Z | dag_id=partner_manifest_load | task_id=load_manifest | run_id=scheduled__2026-12-15T02:00:00Z | try_number=3 | state=failed
- **E10** (list_storage_objects {'bucket': 'nw-data-prod', 'prefix': 'raw/customs_manifest/'})
  > 0 object(s). Known buckets: ['nw-partner-drops']

## Usage
LLM calls: 10, input tokens: 60320, output tokens: 5772, tool calls: 11 (triage 6), wall time: 309.8s.
