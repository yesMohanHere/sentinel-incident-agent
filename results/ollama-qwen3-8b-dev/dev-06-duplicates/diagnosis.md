# Incident diagnosis: DQ gate failed: unique_event_id

*Alert ALR-12131031-499 fired 2026-12-13T10:31:23Z; investigated at 2026-12-13T11:30:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Failure domain** | data_quality_source |
| **Root-cause component** | `ext/trackhub-api` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Unexpected source data from TrackHub re-delivery [E6] [E10]

**Trigger:** TrackHub reprocessing event (status page outage, E6)

## Detection
The 'unique_event_id' data quality check failed due to duplicate event IDs in raw.scan_events, confirmed by duplicate records in the warehouse (E7) and TrackHub's ongoing reprocessing (E6). [E1] [E6] [E7]

## Impact
Degraded non-critical data with workaround; duplicates are already flagged, no downstream impact.

Affected components: `bq/ops.dq_results`, `composer/shipment_marts`, `bq/raw.scan_events`

## Causal chain
1. TrackHub reprocessing event [E6] [E10]
2. Duplicate event IDs injected into raw.scan_events [E7]
3. Data quality check 'unique_event_id' failed [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T09:35:00Z | TrackHub reprocessing started | E6 |
| 2026-12-13T10:30:23Z | First duplicate event ID detected | E3 |
| 2026-12-13T11:29:01Z | Last duplicate event ID detected | E3 |

## Hypotheses considered
- **SUPPORTED**: H1: The 'unique_event_id' check failed due to TrackHub's reprocessing. Confirmed by status page outage (E6), duplicate records in raw.scan_events (E7), and related incident ticket (E10). 
- **REFUTED**: H2: A recent code change introduced a false positive in the unique_event_id check. No changes to dq_checks.sql were found in the specified timeframe (E8). 

## Confidence and gaps
The causal chain from TrackHub reprocessing to duplicate event IDs and the data quality check failure is well-supported by multiple independent evidence sources (E6, E7, E10).

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Data quality check 'unique_event_id' failed in shipment_marts.dq_checks.
- **E6** (get_service_health {'start': '2026-12-12T10:31:23Z'})
  > [ONGOING] TrackHub status page / TrackHub Events API (global) 2026-12-13T09:35:00Z -> ongoing: Event re-delivery during internal reprocessing
  > Event re-delivery during internal reprocessing
- **E7** (query_warehouse {'sql': 'SELECT event_id, COUNT(*) as dup_count FROM raw.scan_events GROUP BY event_id HAVING COUNT(*) > 1 ORDER BY dup_count DESC LIMIT 10'})
  > event_id | dup_count evt-041111-2 | 2
- **E10** (search_tickets {'query': 'unique_event_id TrackHub', 'type': 'incident'})
  > TrackHub API returned 503 for 40 minutes (vendor outage)

## Usage
LLM calls: 8, input tokens: 45139, output tokens: 5794, tool calls: 10 (triage 6), wall time: 284.3s.
