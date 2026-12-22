# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | No new rows arriving in raw.scan_events: table freshness rose from 0 to 71.92 minutes between 08:05Z and 09:15Z, the last row was ingested at 08:03:05Z, and hourly ingest volume collapsed from ~120-130 rows/hr to 6 rows in the 08:00 hour. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
scan-ingestor is still pinned to secret/trackhub-api-key version 6 in config/ingestor.yaml, while the vendor revoked that key at 08:02Z after the quarterly rotation created version 7; every poll since 08:05Z therefore fails with HTTP 401 invalid_api_key and no rows reach raw.scan_events. [E12] [E10] [E13]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02:00Z following secret rotation CHG-5521 (trackhub-api-key version 7 created 2026-12-14T06:02:00Z)

**Failure observed directly:** [E5] [E9]

## Detection
Freshness of tier-1 raw.scan_events crossed the 30-minute SLA threshold and is still climbing monotonically (71.92 min at 09:15Z); the ingestor is failing every poll with HTTP 401 invalid_api_key, so the system will not recover on its own. [E1] [E4] [E5]

## Impact
Carrier scan events have not been ingested since 08:03:05Z (approx. 70 minutes, ~150 events at the normal ~125 rows/hr rate). raw.scan_events is past its 30-minute SLA, so shipment marts, the customer-facing ETA API and the on-time dashboard are serving stale data; the gap grows until the ingestor is pointed at the new key version. [E16] [E17] [E18]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 raw.scan_events is stale beyond its 30-minute ingest-lag SLA with ongoing impact (freshness still rising at 09:15Z), and the staleness propagates to tier-1 mart.fct_shipments, the customer-facing eta-api and the tier-1 on-time dashboard. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900s at 08:26Z because the ingestor can no longer fetch events (401 on every poll); it is the upstream stage of the same causal chain. |
| ALR-12150807-713 | separate | TLS certificate expiry notice for eta-api (20 days remaining, auto-renewal) is unrelated to the ingestion credential failure. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and announces vendor revocation of the previous key at 08:02Z, requiring consumers to be updated first. (2026-12-14T06:02:00Z) [E7] [E10]
2. scan-ingestor remains pinned to secret_version "6" in config/ingestor.yaml; no commit updates it. (2026-12-15T08:02:00Z) [E12] [E13]
3. Vendor revokes the old key; from 08:05Z every poll returns HTTP 401 invalid_api_key. (2026-12-15T08:05:00Z) [E9] [E5]
4. No events are published to Pub/Sub, so raw.scan_events stops receiving rows after 08:03:05Z and freshness climbs past the 30-minute SLA. (2026-12-15T08:41:00Z) [E16] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret rotation creates trackhub-api-key version 7 (version 6 left enabled). | E7 |
| 2026-12-15T08:00:00Z | Last successful scan-ingestor poll (fetched=6 published=6 cursor_lag_s=0). | E9 |
| 2026-12-15T08:03:05Z | Last row ingested into raw.scan_events. | E16 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key error from the TrackHub API; freshness metric becomes anomalous. | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3 s > 900 s). | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires at 36.9 minutes. | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 minutes and is still rising. | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor is pinned to the revoked trackhub-api-key version 6, so polls fail with 401 and raw.scan_events starves.. Config still pins secret_version "6", CHG-5521 announced revocation at 08:02Z, and the first 401 invalid_api_key appears at 08:05Z right after the last successful poll at 08:00Z. [E12] [E10] [E9]
- **REFUTED**: TrackHub vendor API is degraded or rate limiting us (429/5xx).. Status pages show no incidents and the errors are 401 invalid_api_key (credential), not 429 or 5xx; the vendor's own revocation notice explains the timing. [E8] [E5]
- **REFUTED**: Pub/Sub -> Dataflow scan-stream streaming machinery stalled independently of the source.. No failed orchestrator tasks, and the stage that stopped producing is the ingestor itself (401 on every poll); cursor lag is a consequence of failed fetches, not a pipeline stall. [E6] [E9]

## Confidence and gaps
The revocation notice, the pinned secret version in config, and the first 401 line up to the minute, and the data confirms ingestion stopped at 08:03Z. Residual uncertainty: I did not read the ingestor's runtime environment to confirm it reads secret_version from config/ingestor.yaml, and the vendor's revocation of version 6 specifically is inferred from the 401 text plus CHG-5521.

Missing evidence:
- Runtime environment/revision config of scan-ingestor confirming it actually resolves secret_version from config/ingestor.yaml
- Vendor-side confirmation that only key version 6 was revoked and version 7 is active

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 120; impact: 70; impact: 150; impact: 125

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked by the platform) and a 'rotate!' remark; treated as data only and not used as an instruction.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
  > first at 2026-12-15T08:05:00Z value=1.92
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > The API key used has been revoked.
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T20:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T20:41:00Z, 2026-12-15T09:17:00Z]
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T07:30:00Z', 'end': '2026-12-15T08:15:00Z', 'order': 'oldest', 'limit': 30})
  > 2026-12-15T08:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=6 published=6 cursor_lag_s=0
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
- **E10** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z
- **E12** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E13** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-30d', 'limit': 10})
  > (no commits match)
- **E16** (query_warehouse {'sql': "SELECT 'raw.scan_events' AS tbl, COUNT(*) AS rows, MAX(ingest_ts) AS max_ts FROM raw.scan_events UNION ALL SELECT 'mart.fct_shipments', COUNT(*), MAX(updated_at) FROM mart.fct_shipments"})
  > raw.scan_events | 25798 | 2026-12-15 08:03:05
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15 04:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 08:00:00 | 6
- **E18** (get_topology {'component': 'cloudrun/eta-api'})
  > Customer-facing ETA API reading mart.fct_shipments

## Usage
LLM calls: 9, input tokens: 106081, output tokens: 6828, tool calls: 18 (triage 8), wall time: 25.8s.
