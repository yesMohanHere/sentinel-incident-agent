# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | No new rows landing in tier-1 table raw.scan_events: ingest freshness exceeded the 30-minute SLA and reached 70.2 minutes at 17:15Z, with rows_inserted at 0 from 16:05Z onward and the newest ingest_ts at 16:04:48Z. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
scan-ingestor is still configured to read secret trackhub-api-key version 6 (config/ingestor.yaml secret_version: "6", unchanged since the monorepo import), while the quarterly rotation created version 7 and the vendor revoked the previous key at 16:02Z; the ingestor's upstream calls therefore fail and it publishes nothing. The exact HTTP status of the refusal is inferred, not seen, because the ingestor's log-based metrics stop at 15:40Z and its last visible log entry is 15:30Z during the Cloud Logging us-central1 degradation. [E22] [E25] [E7]

**Trigger:** Quarterly TrackHub API key rotation (CHG-5521): new key stored as trackhub-api-key version 7, previous key revoked by the vendor at 2026-12-13T16:02:00Z while the consumer config still pinned version 6

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
Freshness of raw.scan_events rose monotonically from 0.2 min at 16:05Z to 70.2 min at 17:15Z and is still climbing; rows_inserted has been 0 since 16:05Z and the newest ingest_ts is 16:04:48Z, so the table is genuinely starved and will not self-heal while the ingestor cannot authenticate. [E4] [E21] [E19]

## Impact
Scan events from the carrier API have not been ingested since 16:04:48Z (approx. 70 minutes of missing rows against a ~12 rows/5 min baseline), so raw.scan_events is stale and every tier-1 dependent (shipment marts, delivery KPIs, DQ results, ETA API, on-time dashboard) is being fed stale data. If unaddressed the gap grows until the ingestor is pointed at the valid key version; the cursor is preserved so backfill should be possible once fixed. [E19] [E21] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 table raw.scan_events is past its 30-minute ingest-lag SLA with ongoing impact (freshness 70.2 min and rising, zero inserts for approx. 70 min), starving the tier-1 downstream chain composer/shipment_marts -> mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard; no evidence yet of wrong data or external customer-facing errors, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, auto-renewing, P4) is unrelated to the ingestion stall; the certificate has not expired and no eta-api errors appear. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and schedules vendor revocation of the old key at 16:02Z; the ingestor config still pins secret_version "6" and was never updated (2026-12-12T14:02:00Z) [E7] [E22] [E26]
2. After the 16:02Z revocation the ingestor's TrackHub calls are refused (inferred 401/403), so it stops publishing to pubsub/scan-events (2026-12-13T16:02:00Z) [E25] [E12]
3. With nothing published, the stream is starved: pubsub backlog stays 0, Dataflow system_lag stays normal, and BigQuery rows_inserted drops to 0 from 16:05Z (2026-12-13T16:05:00Z) [E16] [E15] [E21]
4. raw.scan_events freshness climbs past the 30-minute SLA and the P1 alert fires (2026-12-13T16:41:00Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T13:02:00Z | Change ticket CHG-5521 opened for the quarterly rotation, warning consumers to move to the new version before vendor revocation | E25 |
| 2026-12-12T14:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log (fetched=18 published=18, cursor_lag_s=0); no ingestor log entries appear after this point | E27 |
| 2026-12-13T15:42:00Z | Google Cloud reports delayed or missing Cloud Run log entries and log-based metrics in us-central1 | E8 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events | E19 |
| 2026-12-13T16:05:00Z | rows_inserted falls to 0 and freshness starts climbing (0.2 min) | E21 |
| 2026-12-13T16:41:00Z | P1 alert ALR-12131640-202 fires: freshness 35.2 min > 30 for 10 minutes | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 minutes, still rising; no inserts since 16:05Z | E4 |

## Hypotheses considered
- **SUPPORTED**: Credential failure: ingestor still pinned to trackhub-api-key version 6, which the vendor revoked at 16:02Z after the quarterly rotation to version 7. Config pins secret_version "6" and has not changed since the monorepo import, the rotation ticket states the previous key is revoked at 16:02Z and that consumers must be updated, and the stall begins immediately after (last row 16:04:48Z, zero inserts from 16:05Z). The exact 401/403 response is not visible because log-based metrics stop at 15:40Z and no ingestor log entries appear after 15:30Z. [E22] [E25] [E19]
- **REFUTED**: Vendor-side outage or rate limiting at TrackHub (5xx / 429) stopped the ingestor. No TrackHub status-page incident overlaps the window, and the 4xx/5xx response series show no anomalous points before they stop at 15:40Z; the only announced vendor action is the scheduled key revocation, not an outage or limit. [E23] [E14] [E25]
- **REFUTED**: Streaming machinery stalled: dataflow/scan-stream or pubsub/scan-events stopped processing while the source kept producing. Pub/Sub undelivered messages stay at 0 and Dataflow system_lag stays within baseline through 17:15Z, so nothing is queued or lagging; the flow stops upstream at the ingestor, and no pipeline runs failed. [E16] [E15] [E6]
- **REFUTED**: Cloud provider platform event (Cloud Logging us-central1 degradation from 15:42Z) caused the missing rows, or the alert is a monitoring artefact. The provider event only affects log entries and log-based metrics for Cloud Run; it explains why ingestor metrics stop at 15:40Z and logs at 15:30Z, but not the real absence of rows in BigQuery (rows_inserted 0, max ingest_ts 16:04:48Z), which is measured independently of logging. [E8] [E21] [E19]

## Confidence and gaps
Timing (revocation 16:02Z vs last row 16:04:48Z), the pinned secret_version "6" unchanged since the monorepo import, and the rotation ticket all point to the revoked key; the vendor-outage, streaming-stall and provider/artefact hypotheses are refuted by independent metrics and the clean TrackHub status page. Confidence stays at medium because the ingestor's own 401/403 response and logs after 15:30Z are not retrievable (Cloud Logging us-central1 degradation), so the failure mechanism is inferred rather than observed.

Missing evidence:
- scan-ingestor logs and ingestor_upstream_responses 4xx/2xx series after 15:40Z (lost in the Cloud Logging us-central1 degradation) would show the 401/403 from TrackHub and confirm the credential refusal directly.
- Cloud Run request/error metrics for scan-ingestor (non-log-based) after 16:00Z to confirm the service is still being invoked and failing on auth rather than not running.
- A TrackHub vendor notice confirming the key revocation at 16:02Z (the status page shows no incident; the revocation is only documented in our own change ticket CHG-5521).

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: api_dependency, data_pipeline, gcp_service, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and personal contact details (masked); treated as data only, not used or recovered.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
  > SLA: ingest lag under 30 minutes
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-13T16:05:00Z value=0.2
  > 2026-12-13T16:35:00Z 30.20
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T04:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-13T04:41:00Z, 2026-12-13T17:17:00Z]
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E16** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E19** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(ingest_ts) AS max_ingest, max(event_ts) AS max_event FROM raw.scan_events WHERE ingest_ts > '2026-12-13 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 16:00:00 | 18 | 2026-12-13 16:04:48 | 2026-12-13 15:59:33
- **E21** (get_metric {'metric': 'bigquery.googleapis.com/storage/rows_inserted', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T14:00:00Z'})
  > 2026-12-13T17:15:00Z 0.00
  > 2026-12-13T16:05:00Z 0.00
  > in window: min=0.00 max=22.00 mean=8.93 last=0.00 at 2026-12-13T17:15:00Z
- **E22** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E23** (get_service_health {'service': 'trackhub', 'start': '2026-12-12T16:41:00Z'})
  > No status-page incidents overlapping [2026-12-12T16:41:00Z, 2026-12-13T17:17:00Z]
- **E25** (search_tickets {'query': 'revoke OR rotation OR "rate limit" OR notice OR maintenance', 'limit': 12})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
  > 429 =\> vendor rate limit (contract: 10 req/min). 5xx =\> vendor outage, check TrackHub status page.
- **E26** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-45d', 'limit': 10})
  > Initial import of data-platform monorepo
- **E27** (search_logs {'start': '2026-12-13T15:30:00Z', 'order': 'oldest', 'limit': 10})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0

## Usage
LLM calls: 8, input tokens: 143302, output tokens: 12227, tool calls: 27 (triage 8), wall time: 42.5s.
