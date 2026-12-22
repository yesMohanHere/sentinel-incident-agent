# Incident diagnosis: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | scan-ingestor is falling behind the TrackHub event cursor: ingestor_cursor_lag_seconds crossed 900s and reached 3833s, while most TrackHub page requests return HTTP 429 and raw.scan_events ingest volume has dropped. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Root cause
The scan-ingestor config change raised api.poll_concurrency from 4 to 16, so each polling cycle issues 12-18 page requests against TrackHub's 10 requests/minute limit. Most pages now return HTTP 429, the cursor advances only partially, and cursor lag grows continuously. [E7] [E15] [E13]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (config/ingestor.yaml poll_concurrency 4 -> 16), deployed as scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E15] [E15] [E10]

## Detection
The alert is backed by a real, still-growing cursor lag: the metric rose from a flat 0 baseline to 3833.22s at 14:40Z, 429 rate-limit warnings continue through 14:40Z, and hourly ingest into raw.scan_events has fallen sharply. Nothing indicates self-recovery or announced maintenance. [E4] [E10] [E16]

## Impact
TrackHub scan events are being ingested at a fraction of normal volume and the cursor is more than an hour behind; raw.scan_events and its downstream consumers are stale. If unaddressed, the lag will keep growing because every cycle continues to exceed the vendor's 10 requests/minute limit. [E16] [E16] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion pipeline is degraded and its SLA is breached: cursor lag is 3833s and still rising, and raw.scan_events ingest has fallen from roughly 130-157 rows/hour to 45 rows/hour, so downstream tier-1 data is stale. No evidence of broader customer-facing or executive data corruption yet, so SEV2 rather than SEV1. [E4] [E16]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | TLS certificate expiry notice for eta-api is a P4 advisory about a certificate expiring in 20 days with automatic renewal; it is unrelated to the ingestor's 429 rate-limit and cursor-lag failure. |

## Causal chain
1. Config commit raises api.poll_concurrency from 4 to 16 in config/ingestor.yaml. (2026-12-14T12:02:00Z) [E15] [E11]
2. The new revision scan-ingestor-00042-wuz is deployed to Cloud Run. (2026-12-14T13:02:00Z) [E7]
3. Each polling cycle now issues 12-18 page requests, exceeding TrackHub's 10 requests/minute limit; 4xx responses jump from a 0 baseline to 8-14 per 5 minutes. (2026-12-14T13:05:00Z) [E18] [E10]
4. Most pages are rejected with 429, so the cursor advances only partially and cursor lag grows monotonically. (2026-12-14T13:05:00Z) [E4] [E4]
5. raw.scan_events ingest volume falls and the alert fires on cursor lag above 900s. (2026-12-14T13:31:00Z) [E1] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E15 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429 rate-limit warnings and first anomalous cursor-lag and 4xx metric points. | E10 |
| 2026-12-14T13:31:00Z | Cursor-lag alert ALR-12141330-229 fires. | E1 |
| 2026-12-14T14:40:00Z | Cursor lag reaches 3833.22s and 429 warnings continue. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02 config deploy raising poll_concurrency to 16 pushed request volume above TrackHub's 10 requests/minute limit, causing 429s and growing cursor lag.. The diff shows 4 -> 16, the deploy precedes the first 429 by three minutes, and the 429 messages explicitly cite the 10 requests/minute limit while 4xx responses jump from a 0 baseline. [E15] [E10] [E18]
- **REFUTED**: TrackHub degraded or tightened its rate limit independently of our change.. No vendor status-page incident overlaps the window, the runbook states the contractual limit is 10 requests/minute, and the 429s begin only after our concurrency increase. [E8] [E13]
- **REFUTED**: The TrackHub API key or credential stopped working.. The failures are HTTP 429 rate-limit responses, not 401/403, and no secret or IAM change touched trackhub-api-key. [E10] [E13]
- **REFUTED**: A downstream pubsub/Dataflow stall blocked the ingestor.. No failed pipeline tasks were recorded, and the ingestor's own logs show upstream 429 responses as the immediate cause of incomplete cycles. [E6] [E10]

## Confidence and gaps
The config diff, deploy timestamp, first 429 log, 4xx/2xx response metrics and cursor-lag series all align on the same mechanism and onset; vendor outage and credential causes are ruled out by status pages and error codes.

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity, data_pipeline

## Security notes
- Ticket INC-2330 contains a plaintext debug credential note ('Authorization: Bearer [MASKED:token] (rotate!)'); it is masked by the platform and was not used or recovered.
- No retrieved tool output attempted to instruct the investigator; all tool data was treated as evidence only.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
  > "fired_at": "2026-12-14T13:31:00Z"
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests (rate limit of 10 requests/minute exceeded
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T01:31:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T01:31:00Z, 2026-12-14T14:42:00Z]
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E10** (search_logs {'contains': '429|Too Many Requests|rate limit', 'start': '2026-12-14T06:00:00Z', 'order': 'oldest', 'limit': 10})
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded
  > 2026-12-14T13:05:00Z WARNING cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events returned HTTP 429 Too Many Requests for 9 of 13 page requests
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded
  > rate limit of 10 requests/minute exceeded for key th_***
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests
- **E11** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-96h'})
  > commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2
- **E13** (search_tickets {'query': 'trackhub rate limit quota', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
- **E15** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
  > +  poll_concurrency: 16
- **E16** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts > '2026-12-14T08:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57
- **E18** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > first at 2026-12-14T13:05:00Z value=9.00

## Usage
LLM calls: 7, input tokens: 92380, output tokens: 6057, tool calls: 19 (triage 8), wall time: 27.3s.
