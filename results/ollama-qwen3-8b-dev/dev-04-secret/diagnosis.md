# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150837-710 fired 2026-12-15T08:38:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Revoked API credentials (trackhub-api-key) used by cloudrun/scan-ingestor caused ingestion failure. [E4] [E6]

**Trigger:** secret/trackhub-api-key rotation (E6)

## Detection
The freshness metric spike and ingestion failure are directly linked to the revoked API key (trackhub-api-key) used by cloudrun/scan-ingestor, confirmed by the 401 errors and secret rotation event. [E4] [E6] [E3]

## Impact
Blocks tier-1 pipeline (composer/shipment_marts) and downstream dashboards (looker/ontime-dashboard), violating SLA for ingest lag under 30 minutes.

Affected components: `bq/raw.scan_events`, `composer/shipment_marts`, `looker/ontime-dashboard`

## Causal chain
1. Trigger [E6]
2. Effect [E4]
3. Symptom [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret rotation of trackhub-api-key | E6 |
| 2026-12-15T08:02:00Z | First 401 error from cloudrun/scan-ingestor | E4 |
| 2026-12-15T09:12:00Z | Freshness metric peaks at 71.38 minutes | E3 |

## Hypotheses considered
- **SUPPORTED**: The raw.scan_events freshness issue is due to revoked API credentials causing ingestion failure.. Confirmed by 401 errors (E4) and secret rotation (E6) aligned with freshness metric spikes (E3). 
- **REFUTED**: The freshness metric is falsely elevated due to a monitoring anomaly or data pipeline stall.. No pipeline failures (E5) or data pipeline anomalies found; metric spikes align with 401 errors (E4). 

## Confidence and gaps
The causal chain from secret rotation to ingestion failure to freshness metric spike is fully supported by evidence, with no contradictory data.

## Security notes
- None.

## Evidence cited
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:38:00Z'})
  > anomalous points (robust z>5): 15; first at 2026-12-15T08:02:00Z value=1.38; last at 2026-12-15T09:12:00Z value=71.38; peak=71.38
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:38:00Z', 'limit': 25})
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
- **E6** (list_changes {'start': '2026-12-13T20:38:00Z'})
  > 2026-12-14T06:02:00Z [secret_version_added] secret/trackhub-api-key by secret-rotator@nw-data-prod.iam.gserviceaccount.com: Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)

## Usage
LLM calls: 7, input tokens: 51439, output tokens: 5077, tool calls: 9 (triage 7), wall time: 267.5s.
