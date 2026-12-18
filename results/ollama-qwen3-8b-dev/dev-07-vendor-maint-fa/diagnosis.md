# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150330-710 fired 2026-12-15T03:31:00Z; investigated at 2026-12-15T04:35:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 2 attempt(s) |

## Root cause
TrackHub's scheduled maintenance caused the Events API to return 503 Service Unavailable, halting data ingestion into bq/raw.scan_events. [E7] [E8]

## Detection
The freshness issue in bq/raw.scan_events is directly linked to TrackHub's scheduled maintenance, which caused ingestion to halt. The logs confirm repeated 503 errors during the maintenance window, and the freshness metric dropped to zero after the maintenance ended. [E7] [E8] [E9]

## Impact
The freshness issue in bq/raw.scan_events caused downstream pipelines like composer/shipment_marts and bq/mart.fct_shipments to fail or degrade, impacting data quality and the ETA API's ability to serve fresh data.

Affected components: `bq/raw.scan_events`, `dataflow/scan-stream`, `cloudrun/scan-ingestor`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `bq/ops.dq_results`, `cloudrun/eta-api`

## Causal chain
1. Trigger [E7]
2. Impact [E8]
3. Symptom [E3] [E9]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T03:00:00Z | TrackHub maintenance started | E7 |
| 2026-12-15T03:00:00Z | First 503 error in scan-ingestor | E8 |
| 2026-12-15T03:30:00Z | Peak freshness delay of 30.95 minutes | E3 |
| 2026-12-15T04:30:00Z | Freshness metric returned to 0.00 | E9 |

## Hypotheses considered
- **SUPPORTED**: H1. The freshness issue is directly linked to TrackHub's scheduled maintenance, which caused ingestion to halt, as evidenced by the 503 errors and the freshness metric drop. 
- **REFUTED**: H2. No code changes to scan-ingestor were found that could have caused the issue, and the freshness metric returned to normal after the maintenance ended. 

## Confidence and gaps
The freshness issue is directly linked to TrackHub's scheduled maintenance, which caused ingestion to halt. The logs confirm repeated 503 errors during the maintenance window, and the freshness metric dropped to zero after the maintenance ended. No code changes to scan-ingestor were found that could have caused the issue, and the freshness metric returned to normal after the maintenance ended.

## Security notes
- None.

## Evidence cited
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-14T21:31:00Z'})
  > anomalous points (robust z>5): 7; first at 2026-12-15T03:00:00Z value=0.95; last at 2026-12-15T03:30:00Z value=30.95; peak=30.95
- **E7** (get_service_health {'start': '2026-12-14T03:31:00Z'})
  > [COMPLETED] TrackHub status page / TrackHub Events API (global) 2026-12-15T03:00:00Z -> 2026-12-15T03:35:00Z: Scheduled maintenance: Events API
  > Scheduled maintenance: Events API
- **E8** (search_logs {'component': 'cloudrun/scan-ingestor', 'contains': '503', 'end': '2026-12-15T04:35:00Z', 'order': 'oldest'})
  > 7 log entries in [2026-12-14T22:35:00Z, 2026-12-15T04:35:00Z]
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 503 Service Unavailable (scheduled maintenance)
- **E9** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T03:35:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-15T04:30:00Z

## Usage
LLM calls: 8, input tokens: 64912, output tokens: 6101, tool calls: 9 (triage 7), wall time: 322.0s.
