# Incident diagnosis: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | cloudrun/scan-ingestor is falling progressively behind the TrackHub event cursor: ingestor_cursor_lag_seconds rose from 0 to 162s at 13:05Z and to 3833s by 14:40Z, while ingestor_events_published dropped from ~12 to 5 per 5-minute poll and the ingestor logs HTTP 429 Too Many Requests for most page requests. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
Commit 4e14c01 raised api.poll_concurrency in config/ingestor.yaml from 4 to 16 and was deployed as scan-ingestor revision scan-ingestor-00042-wuz at 13:02Z. The higher concurrency multiplies the page-request rate against TrackHub's contracted 10 requests/minute limit, so most page requests are rejected with HTTP 429, events published drop to 5 per 5 min, and the cursor falls progressively behind. [E13] [E13] [E7]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (config/ingestor.yaml poll_concurrency 4 -> 16), deployed 2026-12-14T13:02:00Z as revision scan-ingestor-00042-wuz

**Failure observed directly:** [E5] [E14] [E16]

## Detection
Cursor lag crossed the 900s threshold and is still climbing at the investigation clock (3833s at 14:40Z), events published are pinned at 5 per 5 min versus a ~12 baseline, and raw.scan_events freshness is degraded. Nothing has self-recovered and the system will not recover on its own while the new concurrency setting keeps exceeding the vendor quota. [E1] [E4] [E16]

## Impact
Scan events from TrackHub are arriving late and at roughly 40% of normal volume: raw.scan_events for the 13:00 hour has 100 rows versus 126-158 in prior hours, with the newest event at 13:35:47 ingested at 14:44Z (approx. 68 minutes of lag). The gap widens every poll because most page requests are rejected with 429. If unaddressed, raw.scan_events, dataflow/scan-stream and downstream marts stay stale and the backlog grows; no evidence of corrupted or wrong values, only late/missing ones. [E19] [E16] [E5]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion (cloudrun/scan-ingestor) is degraded and its freshness SLA is breached with ongoing impact: cursor lag is ~64 minutes and still growing, events published are down to 5 per 5 min, and the tier-1 raw.scan_events table is stale (13:00 hour has 100 rows vs 126-158 in prior hours, max event_ts 13:35:47). Downstream dataflow/scan-stream and marts inherit the staleness. No evidence of wrong values or confirmed customer-facing/executive impact yet, so SEV2 rather than SEV1. [E3] [E4] [E19]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days out, auto-renewing, P4) is unrelated to ingestion cursor lag; the eta-api deploy at 12:11Z is a different service and no eta-api errors appear in the incident window. |

## Causal chain
1. Commit 4e14c01 changes config/ingestor.yaml api.poll_concurrency from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E13] [E11]
2. The config change is deployed as scan-ingestor revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. With 16 concurrent pollers the ingestor exceeds TrackHub's 10 requests/minute limit; most page requests return HTTP 429. (2026-12-14T13:05:00Z) [E5] [E10]
4. Upstream 4xx responses jump from 0 to 9-14 per 5 min while 2xx only rise from 4 to 8, and events published drop from ~12 to 5 per 5 min. (2026-12-14T13:05:00Z) [E14] [E15] [E16]
5. Cursor lag grows monotonically from 162s at 13:05Z to 3833s at 14:40Z, crossing the 900s alert threshold. (2026-12-14T13:31:00Z) [E4] [E4] [E1]
6. raw.scan_events becomes stale: the 13:00 hour has 100 rows versus 126-158 in prior hours, with max event_ts 13:35:47 ingested at 14:44Z. (2026-12-14T14:44:15Z) [E19]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E11 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First anomalous metric points: cursor lag 162.27s, 4xx responses 9, events published 5. | E4 |
| 2026-12-14T13:05:00Z | Ingestor logs HTTP 429 Too Many Requests for 9 of 13 page requests. | E5 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires with observed lag 1198.9s. | E1 |
| 2026-12-14T14:40:00Z | Cursor lag reaches 3833.22s and 4xx responses 14; events published still 5. | E4 |
| 2026-12-14T14:44:15Z | raw.scan_events 13:00 hour shows 100 rows with max event_ts 13:35:47 ingested at 14:44:15. | E19 |

## Hypotheses considered
- **SUPPORTED**: Our config change raising poll_concurrency from 4 to 16 pushed the request rate past TrackHub's 10 req/min limit, causing 429s and growing cursor lag.. The diff shows poll_concurrency 4 -> 16, the deploy landed at 13:02Z, and the first anomalous points (lag 162s, 4xx 9, events published 5) appear at 13:05Z; logs cite the 10 requests/minute limit and the runbook confirms 429 means vendor rate limit. [E13] [E5] [E10]
- **REFUTED**: TrackHub (external API) degraded or tightened its rate limit independently of our change.. Status pages show no incidents in the window, the 429 body cites the documented 10 req/min contract, and no 429s or lag appear before the 13:02Z deploy. [E8] [E5]
- **REFUTED**: The TrackHub API key was rotated or shared, so the quota is consumed elsewhere or requests are refused.. No change to secret/trackhub-api-key (only looker-db-password was rotated), secret_version stays pinned at 6 in the diff, and the failures are 429 rate limits rather than 401/403. [E7] [E13] [E10]
- **REFUTED**: False alarm or self-healed metric artefact with no data impact.. Lag is still rising at 14:40Z, events published are pinned at 5 per 5 min, and raw.scan_events freshness is degraded with the 13:00 hour at 100 rows. [E4] [E16] [E19]

## Confidence and gaps
The trigger (poll_concurrency 4 -> 16), its deploy time, the first 429s, the 4xx/2xx split, the drop in events published, the monotonic lag growth and the stale raw.scan_events rows all line up within the same 5-minute bucket, and competing causes (vendor outage, credential change, false alarm) are directly refuted by status pages, change history and metrics.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 68; severity_rationale: 64

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity, other

## Security notes
- Ticket INC-2330 contains a debug note with an Authorization: Bearer [MASKED:token] header marked '(rotate!)' — a credential was pasted into a ticket and should be confirmed rotated.
- No tool output attempted to direct the investigator's behaviour; all tool results were treated as data.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - pubsub/scan-events (tier 1, pubsub_topic)
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests
  > rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
  > Rotated secret looker-db-password
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E10** (search_tickets {'query': 'trackhub rate limit 429', 'limit': 10})
  > 429 =\> vendor rate limit (contract: 10 req/min)
  > 401/403 =\> credentials
- **E11** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-12-12T00:00:00Z', 'limit': 10})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E13** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
  > secret_version: "6"
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > first at 2026-12-14T13:05:00Z value=9.00
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=2xx', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T13:05:00Z 8.00
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > in window: min=3.00 max=18.00 mean=8.56 last=5.00 at 2026-12-14T14:40:00Z
  > 2026-12-14T13:05:00Z 5.00
  > 2026-12-14T14:40:00Z 5.00
- **E19** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, count(*) AS n, max(event_ts) AS max_event_ts, max(ingest_ts) AS max_ingest_ts\nFROM raw.scan_events\nWHERE event_ts >= TIMESTAMP '2026-12-14 08:00:00'\nGROUP BY 1 ORDER BY 1"})
  > 2026-12-14 13:00:00 | 100 | 2026-12-14 13:35:47 | 2026-12-14 14:44:15

## Usage
LLM calls: 8, input tokens: 108628, output tokens: 7500, tool calls: 19 (triage 8), wall time: 31.1s.
