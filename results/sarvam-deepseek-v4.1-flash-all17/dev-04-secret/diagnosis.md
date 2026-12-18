# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150837-536 fired 2026-12-15T08:38:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The quarterly TrackHub API key rotation stored the new key as secret trackhub-api-key version 7, but scan-ingestor's runtime config still pins secret_version "6". When the vendor revoked the previous key at 2026-12-15T08:02Z, every poll to api.trackhub.example.com/v3/events began returning HTTP 401 invalid_api_key, so no scan events were published and raw.scan_events went stale. [E12] [E8] [E14]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02:00Z per change ticket CHG-5521, combined with scan-ingestor config still pinning secret version 6 (no consumer update was ever deployed).

## Detection
Freshness of tier-1 raw.scan_events rose monotonically from 1.38 min at 08:02Z to 71.38 min at 09:12Z and the alert fired at 08:38Z; scan-ingestor has been failing every poll with HTTP 401 invalid_api_key since 08:02Z and no rows have landed since 08:00:37Z, so the impact is ongoing and will not self-heal. [E3] [E4] [E15]

## Impact
No new carrier scan events have been ingested into raw.scan_events since 2026-12-15T08:00:37Z (only 2 rows after 08:00Z); ingest lag is 71+ minutes against a 30-minute SLA. Downstream composer/shipment_marts, mart.fct_shipments, mart.delivery_kpis, ops.dq_results, cloudrun/eta-api and the looker/ontime-dashboard will serve stale shipment/ETA data until ingestion resumes and the gap is backfilled.

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `cloudrun/eta-api`, `looker/ontime-dashboard`

Severity rationale: Tier-1 ingest path (raw.scan_events, SLA ingest lag under 30 minutes) is broken with ongoing impact: no rows for ~75 minutes and counting, SLA breached, and downstream tier-1 marts/ETA API/dashboard are at risk of stale data. Not SEV1 because no evidence yet of wrong customer-facing or executive data beyond staleness, and the fix is a known config change.

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and announces the old key will be revoked at 2026-12-15T08:02Z; the ingestion team is required to update consumers first. (2026-12-14T06:02:00Z) [E6] [E8]
2. No consumer update is made: config/ingestor.yaml still pins secret_version "6", and there are no commits to that file or changes to scan-ingestor in the window. (2026-12-14T06:02:00Z) [E12] [E19] [E11]
3. At 08:02Z the vendor revokes the previous key; scan-ingestor's first poll after revocation fails with HTTP 401 invalid_api_key and keeps failing every 5 minutes. (2026-12-15T08:02:00Z) [E14] [E4]
4. With no events fetched, nothing is published to pubsub/scan-events and raw.scan_events receives no new rows after 08:00:37Z. (2026-12-15T08:00:37Z) [E15] [E2]
5. Table freshness climbs past the 30-minute threshold and the alert fires at 08:38Z, continuing to 71.38 min by 09:12Z. (2026-12-15T08:38:00Z) [E1] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled (CHG-5521). | E6 |
| 2026-12-14T05:02:00Z | Change ticket CHG-5521 opened: vendor will revoke the previous key at 2026-12-15T08:02:00Z; ingestion team must update consumers first. | E8 |
| 2026-12-15T08:00:37Z | Last row ingested into raw.scan_events (max ingest_ts). | E15 |
| 2026-12-15T08:02:00Z | First scan-ingestor HTTP 401 invalid_api_key error (key revoked); repeats every 5 minutes through 09:12Z. | E14 |
| 2026-12-15T08:02:00Z | Freshness metric leaves baseline (1.38 min) and rises monotonically. | E3 |
| 2026-12-15T08:38:00Z | Alert ALR-12150837-536 fires: freshness 36.4 min > 30 min for 10 minutes. | E1 |
| 2026-12-15T09:12:00Z | Freshness reaches 71.38 min; 401 errors still ongoing. | E3 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor still pins the revoked TrackHub API key version 6 after the rotation to version 7, so polls return HTTP 401 and raw.scan_events goes stale (auth_permissions_connectivity).. config/ingestor.yaml pins secret_version "6", CHG-5521 states the old key would be revoked at 08:02Z, and 401 invalid_api_key errors start at exactly 08:02Z with no rows ingested after 08:00:37Z. [E12] [E8] [E14]
- **REFUTED**: TrackHub vendor outage or rate limiting (429/5xx) is stopping ingestion.. Status pages show no incidents in the window and the errors are 401 invalid_api_key, not 429 or 5xx. [E7] [E4]
- **REFUTED**: Dataflow scan-stream or Pub/Sub failure stalled the pipeline downstream of the ingestor.. No failed pipeline runs were recorded and the ingestor itself is failing at the source API before publishing anything; the failure is upstream of Dataflow. [E5] [E14]
- **REFUTED**: False alarm / monitoring artefact.. The freshness metric rises monotonically from the exact minute the 401 errors begin, and the table genuinely has no rows after 08:00:37Z. [E3] [E15]

## Confidence and gaps
The config pin (version 6), the announced revocation time (08:02Z), the first 401 error (08:02Z) and the last ingested row (08:00:37Z) align to the minute, and competing causes (vendor outage, pipeline failure, false alarm) are directly refuted by status pages, pipeline-run history and the error class.

Missing evidence:
- No direct confirmation from TrackHub that version 7 is the active key (would be obtained from the vendor portal or a test call with the new secret version).
- Downstream mart/DQ freshness could not be fully verified: mart.fct_shipments last updated_at is 2026-12-12 and no shipment_marts task instances or ops.dq_results rows appear in the last 9 hours, which may indicate a separate issue with the mart DAG.

## Security notes
- INC-2330 contains a debug note with a bearer token (masked by the platform) that should be treated as exposed and rotated; no prompt-injection attempts were found in tool output.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value > 30 minutes for 10 minutes"
- **E2** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - pubsub/scan-events (tier 1, pubsub_topic)
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:38:00Z'})
  > last=71.38 at 2026-12-15T09:12:00Z
  > 2026-12-15T09:12:00Z 71.38
  > first at 2026-12-15T08:02:00Z value=1.38
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:38:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > first 2026-12-15T08:02:00Z, last 2026-12-15T09:12:00Z
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T20:38:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T20:38:00Z, 2026-12-15T09:17:00Z]
- **E6** (list_changes {'start': '2026-12-13T20:38:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E7** (get_service_health {'start': '2026-12-14T08:38:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:38:00Z, 2026-12-15T09:17:00Z]
- **E8** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
  > Action for ingestion team: update consumers to the new version before revocation.
- **E11** (list_changes {'component': 'scan-ingestor', 'start': '2026-12-12T09:17:00Z'})
  > 0 change/audit events in [2026-12-12T09:17:00Z, 2026-12-15T09:17:00Z]:
- **E12** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E14** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T07:30:00Z', 'order': 'oldest', 'limit': 15})
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key"
  > 2026-12-15T08:02:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401
- **E15** (query_warehouse {'sql': "SELECT max(ingest_ts) AS last_ingest_ts, max(event_ts) AS last_event_ts, count(*) AS total_rows, sum(CASE WHEN ingest_ts > TIMESTAMP '2026-12-15 08:00:00' THEN 1 ELSE 0 END) AS rows_since_0800 FROM raw.scan_events"})
  > 2026-12-15 08:00:37 | 2026-12-15 07:55:18 | 25794 | 2
- **E19** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-12-01T00:00:00Z', 'limit': 10})
  > (no commits match)

## Usage
LLM calls: 7, input tokens: 74416, output tokens: 6265, tool calls: 19 (triage 7), wall time: 28.7s.
