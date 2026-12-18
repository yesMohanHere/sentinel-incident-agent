# Incident diagnosis: scan-ingestor cursor lag

*Alert ALR-12141332-068 fired 2026-12-14T13:33:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 4e14c01 raised poll_concurrency in config/ingestor.yaml from 4 to 16, which makes the ingestor issue far more than TrackHub's contractual 10 requests/minute. TrackHub returns HTTP 429 for most page requests each cycle, so the ingestor drops the remaining pages and retries next cycle, and the event cursor falls progressively behind. [E14] [E11] [E10]

**Trigger:** Deploy of scan-ingestor revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z from commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (poll_concurrency 4 -> 16)

## Detection
Cursor lag on the tier-1 scan-ingestor rose from a 0.00 baseline to 3740.57 s and was still climbing at the last data point (14:37Z), with HTTP 429 rate-limit errors continuing through 14:37Z. The condition is ongoing and will not self-heal while the offending concurrency setting remains deployed. [E3] [E11] [E1]

## Impact
Scan events from TrackHub are being ingested at roughly a third of normal volume (66 rows in the 13:00 hour, 41 in the 14:00 hour vs 132-156/hour before) and max event_ts is stuck at 2026-12-14 13:33:29Z, breaching the 30-minute ingest-lag SLA for raw.scan_events. Downstream composer/shipment_marts, mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the looker/ontime-dashboard are fed by this table and will go stale; if unaddressed the lag grows ~5 minutes per minute of wall clock.

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 ingestion pipeline (scan-ingestor -> pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events, SLA ingest lag under 30 minutes) is broken: lag is ~62 minutes and growing, ingest volume dropped from ~130-156 rows/hour to 41, and the tier-1 mart/dashboard chain is downstream. No evidence of wrong data or executive-facing corruption beyond staleness, so SEV2 rather than SEV1.

## Causal chain
1. Commit 4e14c01 changes poll_concurrency from 4 to 16 in config/ingestor.yaml to 'cut cursor lag'. (2026-12-14T12:02:00Z) [E14] [E14]
2. Cloud Run revision scan-ingestor-00042-wuz is deployed with that config at 13:02Z. (2026-12-14T13:02:00Z) [E6]
3. With concurrency 16 the ingestor exceeds TrackHub's 10 requests/minute contract and receives HTTP 429 for 9-14 of 12-18 page requests per cycle, retrying only next cycle. (2026-12-14T13:02:00Z) [E11] [E11]
4. Throttled paging means the event cursor advances far slower than events arrive, so cursor lag climbs monotonically from 131 s at 13:02Z to 3740 s at 14:37Z. (2026-12-14T13:02:00Z) [E3] [E3]
5. The alert fires when lag exceeds 900 s for 10 minutes (observed 1336 s at 13:33Z). (2026-12-14T13:33:00Z) [E1] [E1]
6. Downstream raw.scan_events ingest volume collapses and max event_ts stalls at 13:33:29Z, breaching the 30-minute ingest-lag SLA and starving the mart/dashboard chain. (2026-12-14T14:00:00Z) [E15] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml | E14 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed; first 429 warnings and first anomalous cursor lag (131.36 s) appear in the same minute | E6 |
| 2026-12-14T13:02:00Z | Ingestor logs HTTP 429 for 11 of 15 page requests, rate limit of 10 requests/minute exceeded | E11 |
| 2026-12-14T13:33:00Z | Alert ALR-12141332-068 fires: cursor lag 1336 s > 900 s for 10 minutes | E1 |
| 2026-12-14T13:33:29Z | Last event_ts ingested into raw.scan_events; hourly ingest volume drops to 41 rows | E15 |
| 2026-12-14T14:37:00Z | Cursor lag reaches 3740.57 s and 429 warnings are still being emitted | E3 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor deploy raising poll_concurrency to 16 exceeds TrackHub's 10 req/min contract, causing 429s, throttled paging and growing cursor lag.. The diff shows poll_concurrency 4 -> 16, the deploy and the first 429/lag point coincide at 13:02Z, the runbook states the contract is 10 req/min, and the 429 messages cite the 10 requests/minute limit with Retry-After 60 and 'retrying next cycle'. [E14] [E11] [E10]
- **REFUTED**: TrackHub vendor-side degradation or a vendor-imposed rate-limit/quota change is throttling us (api_dependency).. No status-page incidents overlap the window, and the only TrackHub ticket is a closed 503 outage from 2026-12-05. The 429s begin in the exact minute of our own config deploy and cite the known 10 req/min contract limit. [E7] [E10]
- **REFUTED**: Ingestion capacity or credential problem (Cloud Run scaling, secret version) is stalling the ingestor.. No 401/403 or credential errors appear; the only non-429 warning is a single transient ReadTimeout at 10:59Z, well before onset, and no orchestrator task instances failed. [E4] [E5]

## Confidence and gaps
Trigger, mechanism and symptom line up to the minute: the config diff, the deploy timestamp, the first 429 log and the first anomalous lag point all at 13:02Z, with the vendor contract documented in the runbook and vendor status pages clean. Residual uncertainty is only in the exact downstream customer-facing staleness, which was not directly measurable.

Missing evidence:
- Direct measurement of mart.fct_shipments / mart.delivery_kpis freshness: the max timestamp columns read 2026-12-11, which does not reflect the current run, so downstream staleness is inferred from the raw-layer lag rather than observed.
- No TrackHub-side request log to confirm the exact request rate the ingestor emitted per minute after the deploy (inferred from the 429 counts and the poll_concurrency value).

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and an explicit 'rotate!' remark; treated as data only, no attempt to recover the secret.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1336.0
  > "condition": "value > 900 seconds for 10 minutes"
  > "fired_at": "2026-12-14T13:33:00Z"
- **E3** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:33:00Z'})
  > last=3740.57 at 2026-12-14T14:37:00Z
  > first at 2026-12-14T13:02:00Z value=131.36
  > 2026-12-14T14:37:00Z 3740.57
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:33:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T01:33:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T01:33:00Z, 2026-12-14T14:42:00Z]
- **E6** (list_changes {'start': '2026-12-13T01:33:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E7** (get_service_health {'start': '2026-12-13T13:33:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:33:00Z, 2026-12-14T14:42:00Z]
- **E10** (search_tickets {'query': 'trackhub rate limit', 'limit': 10})
  > 429 => vendor rate limit (contract: 10 req/min)
  > TrackHub API returned 503 for 40 minutes (vendor outage)
- **E11** (search_logs {'component': 'scan-ingestor', 'contains': '429|rate limit|quota', 'start': '2026-12-14T12:00:00Z', 'order': 'oldest', 'limit': 10})
  > returned HTTP 429 Too Many Requests for 13 of 17 page requests (rate limit of 10 requests/minute exceeded
  > rate limit of 10 requests/minute exceeded for key th_***; Retry-After: 60); retrying next cycle
  > returned HTTP 429 Too Many Requests for 11 of 15 page requests (rate limit of 10 requests/minute exceeded
  > Retry-After: 60); retrying next cycle  {"revision": "scan-ingestor-00042-wuz"}
- **E14** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
+  poll_concurrency: 16
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E15** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts > '2026-12-14T09:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 41 | 2026-12-14 13:33:29
- **E16** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes

## Usage
LLM calls: 10, input tokens: 112859, output tokens: 5880, tool calls: 19 (triage 7), wall time: 31.0s.
