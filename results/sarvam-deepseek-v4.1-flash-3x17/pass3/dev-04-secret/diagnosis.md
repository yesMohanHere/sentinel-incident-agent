# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | No new rows arriving in bq/raw.scan_events: table freshness exceeded 30 minutes (36.9 at alert time, 71.92 by 09:15Z) and scan-ingestor cursor lag grew linearly to 4494 s; the newest row in the table has event_ts 2026-12-15 07:59:45Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
cloudrun/scan-ingestor is pinned to secret/trackhub-api-key version 6 in config/ingestor.yaml, but the quarterly rotation stored the new key as version 7 and TrackHub revoked the previous key at 08:02Z; every poll since 08:05Z is rejected with HTTP 401 invalid_api_key, so nothing is published to Pub/Sub and raw.scan_events stops receiving rows. [E9] [E7] [E11]

**Trigger:** Quarterly rotation of the TrackHub API key (CHG-5521): version 7 created 2026-12-14T06:02Z, previous key revoked by the vendor at 2026-12-15T08:02Z while the ingestor still read version 6

**Failure observed directly:** [E5] [E11]

## Detection
Freshness of the tier-1 table raw.scan_events rose monotonically from 1.92 min at 08:05Z to 71.92 min at 09:15Z and was still climbing at investigation time; the ingestor is failing every poll with HTTP 401 because the API key it uses was revoked, so the system will not recover on its own. [E4] [E5] [E1]

## Impact
No scan events have been ingested since the last successful poll at 08:00Z (newest row event_ts 07:59:45Z); raw.scan_events is ~72 min stale and the gap grows ~5 min per 5 min. Downstream tier-1 marts (fct_shipments, delivery_kpis), the on-time dashboard and eta-api will serve stale data on their next scheduled runs. Data is not lost: the ingestor retains its cursor, so a catch-up is possible once the credential is corrected. [E13] [E14] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 table raw.scan_events has an SLA of ingest lag under 30 minutes and is now ~72 minutes stale with the gap growing; the tier-1 downstream marts, dashboard and eta-api will go stale on their next runs. No data is lost (cursor retained) and there is no evidence yet of wrong customer-facing values, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900 s at 08:26Z, 15 min before the freshness alert; the lag series starts rising at 08:05Z, the same 5-min point as the first 401 errors and the first anomalous freshness value, so it is the upstream manifestation of the same stalled ingestion. |
| ALR-12150807-713 | separate | TLS certificate expiry notice for the eta-api custom domain (20 days remaining, renewal automatic) is a routine P4 notice unrelated to the 08:05Z ingestion stop. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and leaves version 6 enabled; the change ticket states the vendor will revoke the previous key at 08:02Z and that consumers must be moved to the new version first. (2026-12-14T06:02:00Z) [E7] [E9]
2. scan-ingestor still reads secret_version "6" from config/ingestor.yaml, so it keeps presenting the old key. (2026-12-15T08:00:00Z) [E11] [E12]
3. TrackHub revokes the previous key; from 08:05Z every GET /v3/events returns HTTP 401 invalid_api_key and the ingestor publishes nothing. (2026-12-15T08:05:00Z) [E5] [E10]
4. With no records published, cursor lag grows linearly (294 s at 08:05Z to 4494 s at 09:15Z) and the cursor-lag alert fires at 08:26Z. (2026-12-15T08:05:00Z) [E14] [E2]
5. raw.scan_events receives no new rows, so table freshness climbs past the 30-minute threshold and the P1 alert fires at 08:41Z. (2026-12-15T08:41:00Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-15T08:00:00Z | Last successful poll by scan-ingestor (fetched=6, published=6, cursor_lag_s=0) | E12 |
| 2026-12-15T08:02:00Z | Vendor revokes the previous TrackHub API key as announced in CHG-5521 | E9 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from api.trackhub.example.com; freshness and cursor-lag series both turn anomalous at this point | E5 |
| 2026-12-15T08:26:00Z | Cursor-lag alert ALR-12150826-229 fires (observed 1494.3 s) | E2 |
| 2026-12-15T08:41:00Z | Freshness alert ALR-12150840-202 fires on bq/raw.scan_events (observed 36.9 min) | E1 |
| 2026-12-15T09:15:00Z | Freshness 71.92 min and cursor lag 4494.31 s, still rising; 401 errors continue | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor is pinned to the revoked secret version 6 of trackhub-api-key, so its polls are rejected with HTTP 401 and ingestion stops.. config/ingestor.yaml pins secret_version "6"; the rotation ticket announced revocation of the previous key at 08:02Z; the first 401 invalid_api_key appears at 08:05Z, immediately after the last successful poll at 08:00Z, and repeats every 5 minutes. [E11] [E9] [E5]
- **REFUTED**: TrackHub (external API) is failing or changed behaviour on its side.. No status-page incidents overlap the window, and the vendor answers normally with a specific 401 invalid_api_key rather than 5xx or 429; the rejection matches our own key revocation, not a vendor outage. [E8] [E5]
- **REFUTED**: The streaming machinery (Dataflow/PubSub) stalled independently of ingestion.. The ingestor stopped publishing at 08:05Z (401s, no Poll complete after 08:00Z), so the stream is starved rather than stalled; the only Dataflow warning is a single benign hot-key notice at 05:00Z, and no pipeline task instances failed. [E12] [E6]
- **REFUTED**: A GCP platform outage in the region caused the stall.. No provider incidents were reported for the window and the failure is a credential rejection specific to one workload, not a service-wide error. [E8] [E5]

## Confidence and gaps
The causal chain is directly evidenced: the config pin to version 6, the rotation ticket announcing revocation at 08:02Z, the exact 401 invalid_api_key message starting 08:05Z right after the last successful poll at 08:00Z, and the matching freshness/cursor-lag series. Only the magnitude of downstream mart staleness was not measured directly.

Missing evidence:
- Direct row-freshness check on mart.fct_shipments / mart.delivery_kpis and the dashboard to quantify downstream staleness (not queried).
- Confirmation of which secret version the running revision scan-ingestor-00041-kav actually resolves at runtime (inferred from config/ingestor.yaml, not from a runtime secret-access log).

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline, gcp_service

## Security notes
- Closed ticket INC-2330 contains a debug note with a bearer token pasted in plaintext ('tested with header Authorization: Bearer [MASKED:token] (rotate!)'); the token is masked by the platform but a credential was leaked into a ticket and should be rotated.
- No tool output attempted to instruct or redirect the investigation; all retrieved content was treated as data.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 36.9
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > [ALR-12150826-229] 2026-12-15T08:26:00Z cloudrun/scan-ingestor: scan-ingestor cursor lag
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > SLA: ingest lag under 30 minutes
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > 2026-12-15T09:15:00Z 71.92
  > 2026-12-15T08:05:00Z 1.92
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key"
  > "message":"The API key used has been revoked."
  > HTTP 401 {"error":"invalid_api_key"
  > "error":"invalid_api_key"
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T20:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T20:41:00Z, 2026-12-15T09:17:00Z]
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
  > checked Google Cloud status and vendor status pages
- **E9** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z
- **E10** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T00:00:00Z', 'end': '2026-12-15T08:10:00Z', 'limit': 30, 'order': 'oldest'})
  > x2    cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
- **E11** (repo_grep {'pattern': 'trackhub-api-key|secretVersion|version.*6|pin'})
  > HEAD:config/ingestor.yaml:5:  secret_version: "6"
- **E12** (search_logs {'component': 'scan-ingestor', 'contains': 'Poll complete', 'start': '2026-12-15T06:00:00Z', 'limit': 10, 'order': 'newest'})
  > 2026-12-15T08:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=6 published=6 cursor_lag_s=0
- **E13** (query_warehouse {'sql': 'SELECT max(event_ts) AS max_event_ts, count(*) AS rows FROM raw.scan_events'})
  > 2026-12-15 07:59:45 | 25798
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T07:00:00Z'})
  > last=4494.31 at 2026-12-15T09:15:00Z
  > 2026-12-15T08:05:00Z 294.31

## Usage
LLM calls: 6, input tokens: 74966, output tokens: 6771, tool calls: 14 (triage 8), wall time: 34.2s.
