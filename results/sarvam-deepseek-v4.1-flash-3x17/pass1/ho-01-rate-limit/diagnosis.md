# Incident diagnosis: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | scan-ingestor cursor lag exceeded 900s for 10 minutes (1198.9s at alert time) and kept growing to 3833s; the ingestor's page requests to TrackHub are mostly rejected with HTTP 429, so scan events are published at a reduced, flat rate and raw.scan_events ingestion has dropped sharply. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 4e14c01 raised poll_concurrency in config/ingestor.yaml from 4 to 16 and was deployed to scan-ingestor at 13:02Z; the resulting burst of concurrent page requests exceeds TrackHub's contractual 10 requests/minute limit, so most page requests get HTTP 429 and the cursor falls behind. [E15] [E15] [E7]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (poll_concurrency 4 -> 16), deployed as revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E14] [E16] [E19]

## Detection
Cursor lag on the tier-1 scan-ingestor rose from a flat 0 baseline to 3833s and was still climbing at 14:40Z, with 429s continuing through 14:40Z; the system will not recover on its own while poll_concurrency stays at 16. [E4] [E1] [E14]

## Impact
Scan events from TrackHub are being ingested at roughly a third of normal volume: raw.scan_events received 69 rows in the 13:00 hour and 45 in the 14:00 hour versus 130-157 in prior hours, and the newest event ingested in the 14:00 hour is 13:35:47, so downstream shipment/scan data is about an hour stale at 14:42Z. Cursor lag is still increasing (3833s at 14:40Z) and will keep growing until poll_concurrency is reduced, widening the staleness gap. [E20] [E20] [E17]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion pipeline (scan-ingestor -> pubsub/scan-events -> dataflow/scan-stream -> bq/raw.scan_events) is degraded and the cursor lag is still growing past the 15-minute SLA threshold; raw.scan_events hourly volume fell from ~130-157 rows to 69 and 45 with the newest event at 13:35:47, so downstream shipment data is roughly an hour stale. No evidence of external customer-facing or executive reporting impact yet. [E3] [E20] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (P4, 20 days out, auto-renewing) is a routine notice on a downstream service with no causal link to the ingestor's 429 throttling. |

## Causal chain
1. Commit 4e14c01 changes poll_concurrency in config/ingestor.yaml from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E15] [E12]
2. The config change is deployed to Cloud Run as revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. With 16 concurrent page requests per cycle the ingestor exceeds TrackHub's 10 requests/minute limit and most page requests return HTTP 429 with Retry-After: 60. (2026-12-14T13:05:00Z) [E14] [E11]
4. 4xx responses jump from 0 to 8-14 per interval while 2xx requests rise from 4 to 8, and events published per cycle drop from ~12 to a flat 5. (2026-12-14T13:05:00Z) [E16] [E17]
5. Cursor lag grows monotonically from 162s at 13:05Z to 3833s at 14:40Z, crossing the 900s threshold and firing the alert. (2026-12-14T13:31:00Z) [E4] [E1]
6. raw.scan_events ingestion falls to 69 rows (13:00 hour) and 45 rows (14:00 hour) with the newest event at 13:35:47. (2026-12-14T14:00:00Z) [E20]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E12 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429 warnings from TrackHub (9 of 13 page requests) and first anomalous cursor lag point (162.27s). | E14 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires: cursor lag 1198.9s > 900s for 10 minutes. | E1 |
| 2026-12-14T14:40:00Z | Cursor lag reaches 3833.22s and 429s continue (14 of 18 page requests). | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02 config deploy raising poll_concurrency to 16 pushed our request rate above TrackHub's 10 req/min limit, causing 429s and growing cursor lag.. The diff shows poll_concurrency 4 -> 16, the deploy is at 13:02Z, and the first 429s and first anomalous lag/4xx points are at 13:05Z on revision scan-ingestor-00042-wuz; the 429 body cites the 10 req/min limit and the runbook confirms that contract. [E15] [E14] [E11]
- **REFUTED**: TrackHub (external API) degraded or tightened its rate limit independently of our change.. No status-page incidents overlap the window, the 429 message attributes the limit to our key exceeding the documented 10 req/min contract, and 4xx responses were flat at 0 for the entire 24h baseline before the 13:02 deploy. [E8] [E16]
- **REFUTED**: The ingestor machinery itself stalled (scheduler/worker/credential failure) so the cursor stopped advancing.. No failed pipeline tasks, no 401/403/5xx errors, and the ingestor is still running and publishing events (at a reduced flat rate) with 2xx responses rising from 4 to 8 per interval. [E6] [E19]

## Confidence and gaps
The mechanism is quantitatively consistent (16 concurrent page requests per cycle against a 10 req/min contract), the change, deploy, first 429, first 4xx/lag anomaly and warehouse volume drop all align at 13:02-13:05Z, and competing vendor-outage and pipeline-stall hypotheses are refuted by status page, error codes and job history.

Playbooks used: infra_config_change, api_dependency, data_pipeline

## Security notes
- Ticket INC-2330 contained a debug note with a masked bearer token (Authorization: Bearer [MASKED:token]) and a 'rotate!' remark; treated as data only, no attempt to recover the secret.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
  > "condition": "value \> 900 seconds for 10 minutes"
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - pubsub/scan-events (tier 1, pubsub_topic)
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > anomalous points (robust z\>5): 20; first at 2026-12-14T13:05:00Z value=162.27; last at 2026-12-14T14:40:00Z value=3833.22
  > 2026-12-14T14:40:00Z 3833.22
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27; last at 2026-12-14T14:40:00Z value=3833.22
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T01:31:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T01:31:00Z, 2026-12-14T14:42:00Z]
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E11** (search_tickets {'query': 'trackhub rate limit', 'limit': 10})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E12** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E14** (search_logs {'component': 'scan-ingestor', 'contains': '429|401|403|500|503|timeout|error', 'start': '2026-12-14T12:30:00Z', 'order': 'oldest', 'limit': 15})
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded
  > 2026-12-14T13:05:00Z WARNING cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events returned HTTP 429 Too Many Requests for 9 of 13 page requests
- **E15** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T10:00:00Z'})
  > 2026-12-14T13:05:00Z 9.00
  > baseline (24h before window start): median=0.00 MAD=0.00 n=288
- **E17** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T10:00:00Z'})
  > in window: min=3.00 max=20.00 mean=9.51 last=5.00 at 2026-12-14T14:40:00Z
  > 2026-12-14T13:05:00Z 5.00
- **E19** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=2xx', 'start': '2026-12-14T11:30:00Z'})
  > in window: min=4.00 max=8.00 mean=6.05 last=8.00 at 2026-12-14T14:40:00Z
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14T08:00:00Z' GROUP BY 1 ORDER BY 1", 'max_rows': 30})
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47

## Usage
LLM calls: 8, input tokens: 113350, output tokens: 6324, tool calls: 20 (triage 8), wall time: 22.8s.
