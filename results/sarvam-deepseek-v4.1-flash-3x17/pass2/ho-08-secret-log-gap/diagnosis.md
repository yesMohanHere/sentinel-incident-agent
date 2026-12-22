# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | No new rows landing in raw.scan_events: table freshness climbed past the 30-minute SLA threshold and kept rising (70.2 min at 17:15), with the newest ingest_ts at 16:04:48. Downstream, the scan-ingestor stopped publishing to Pub/Sub and the Dataflow job is idle (system lag normal, 2 workers, no Pub/Sub backlog, no DLQ rows). |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The scan-ingestor is still pinned to secret trackhub-api-key version 6 (config/ingestor.yaml secret_version: "6", and main.py builds the Secret Manager resource name from that config value) while the quarterly rotation created version 7 and the vendor revoked the previous key at 16:02; the ingestor has therefore been unable to authenticate to the TrackHub API since ~16:02 and stopped publishing. The exact HTTP status is inferred: the ingestor's log-based metrics and logs go dark after 15:40 because of the ongoing Cloud Logging incident, so the 401/403 itself was not observed. [E22] [E24] [E26]

**Trigger:** Quarterly rotation of the TrackHub API key (CHG-5521): new version 7 created 2026-12-12T14:02, previous key revoked by the vendor at 2026-12-13T16:02:00Z while consumers were not updated

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness metric for the tier-1 table raw.scan_events rose monotonically from 0.2 min at 16:05 to 70.2 min at 17:15 and was still climbing at the investigation clock; the newest row in the table was ingested at 16:04:48, so ingestion has genuinely stopped and will not self-recover while the ingestor is pinned to a revoked credential. [E4] [E11] [E1]

## Impact
Carrier scan events have not been ingested since 16:04:48, so raw.scan_events is stale beyond its 30-minute SLA and the tier-1 shipment marts, delivery KPIs, on-time dashboard and eta-api are being fed stale data. If unaddressed the gap grows at approx. 10 min per 10 min of wall clock; the events are still held upstream (cursor-based polling) so recovery should be possible without loss once the ingestor can authenticate again. [E11] [E4] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: Tier-1 table raw.scan_events has breached its 30-minute ingest-lag SLA and is still stale and growing (70.2 min at 17:15), which starves the tier-1 marts (mart.fct_shipments, mart.delivery_kpis), the on-time dashboard and eta-api. No evidence yet of wrong data delivered downstream, and the backlog is recoverable via the ingestor cursor once the credential is fixed, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days to expiry, automatic renewal, P4) is unrelated to the ingestion stop; eta-api is a downstream consumer and its certificate has nothing to do with the missing rows. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and schedules vendor revocation of the old key at 16:02 (2026-12-12T14:02:00Z) [E7] [E26]
2. scan-ingestor runtime config still pins secret_version "6" and the code resolves the secret version from that config, so it keeps authenticating with the key about to be revoked [E22] [E24] [E26]
3. After the 16:02 revocation the ingestor can no longer poll TrackHub; the last visible poll log is 15:30 and the last rows land in raw.scan_events at 16:04:48 (2026-12-13T16:02:00Z) [E18] [E11]
4. With nothing published, Pub/Sub has no backlog and the Dataflow job stays idle at 2 workers with normal system lag, so the stall is at the ingestion edge, not in the streaming machinery [E12] [E15]
5. raw.scan_events freshness grows past 30 minutes and the alert fires at 16:41, continuing to 70.2 min at 17:15 (2026-12-13T16:41:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log (fetched=18 published=18, cursor_lag_s=0); ingestor logs go dark after 15:40 | E18 |
| 2026-12-13T15:42:00Z | Google Cloud Cloud Logging incident begins in us-central1: delayed or missing log entries for Cloud Run services | E8 |
| 2026-12-13T16:02:00Z | Vendor revokes the previous TrackHub API key (per CHG-5521) | E26 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events | E11 |
| 2026-12-13T16:05:00Z | Freshness metric leaves baseline and starts climbing | E4 |
| 2026-12-13T16:41:00Z | Alert ALR-12131640-202 fires (freshness 35.2 min > 30 for 10 min) | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 minutes and is still rising | E4 |

## Hypotheses considered
- **SUPPORTED**: H1: scan-ingestor cannot authenticate to the TrackHub API because it still uses the rotated-out key version 6, so it stopped publishing. Config pins secret_version "6" and main.py resolves the secret version from that config; CHG-5521 says the previous key is revoked at 16:02 and consumers must be updated first; the last row lands at 16:04:48 and freshness starts climbing at 16:05, matching the revocation. The 401/403 itself is inferred because ingestor log-based metrics stop at 15:40 during the Cloud Logging incident. [E22] [E26] [E11]
- **REFUTED**: H2: the streaming machinery (Pub/Sub or Dataflow scan-stream) stalled while the source was healthy. Pub/Sub has zero undelivered messages throughout, Dataflow system lag stays in its normal 8-25 s band with 2 workers, and the DLQ is empty; the pipeline is starved rather than stuck, so the stop is upstream at the ingestor. [E12] [E15] [E16]
- **REFUTED**: H3: a GCP platform event in us-central1 (Cloud Run / Pub/Sub / Dataflow) blocked ingestion. The only provider notice is a Cloud Logging incident about missing log entries for Cloud Run, which explains the dark log-based metrics after 15:40 but not the absence of rows; the warehouse query shows real rows stopped at 16:04:48 and the Dataflow job is healthy. [E8] [E11] [E15]
- **REFUTED**: H4: false alarm / monitoring artefact — the freshness metric is derived from Cloud Run logs that are being dropped, while rows still land. A direct warehouse query shows the newest ingest_ts is 16:04:48 with only 18 rows since 16:00, so the table really is stale; the log gap after 15:40 is a visibility loss, not the cause of the alert. [E11] [E13]

## Confidence and gaps
The mechanism is strongly indicated by the pinned secret_version "6" resolved at runtime from config, the CHG-5521 revocation notice at 16:02 and the row-level stop at 16:04:48, and all other layers (Pub/Sub, Dataflow, DLQ, provider) are excluded by measurement. It is not high because the ingestor's own 401/403 evidence is unavailable: its log-based metrics and logs go dark after 15:40 due to the Cloud Logging incident, so the authentication failure is inferred from config, notice and timing rather than observed.

Missing evidence:
- scan-ingestor application logs / ingestor_upstream_responses 4xx series after 16:02 (would show the 401/403 directly); currently lost to the Cloud Logging us-central1 incident
- Confirmation from the TrackHub vendor status page or support that the old key was revoked at 16:02 and that the new key version 7 is valid (status page shows only a resolved 2026-12-12 latency event)
- Confirmation of which secret version the running scan-ingestor revision actually resolves at runtime (config file and code show "6", but the deployed revision's env/secret binding was not read)
- Whether the ingestor's cursor position is preserved so the missed events can be backfilled without loss

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: api_dependency, data_pipeline, gcp_service, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and an instruction to rotate it; treated as data only, no credential was used or recovered.
- Secret rotation events in list_changes were masked by the platform ([MASKED:secret]); no attempt was made to recover them.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 35.2
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - bq/mart.delivery_kpis (tier 1, bigquery_table)
  > SLA: ingest lag under 30 minutes
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-13T16:05:00Z value=0.2
  > 2026-12-13T17:15:00Z 70.20
  > first at 2026-12-13T16:05:00Z value=0.2
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E11** (query_warehouse {'sql': "SELECT MAX(ingest_ts) AS max_ingest, MAX(event_ts) AS max_event_ts, COUNT(*) AS rows_total, COUNT(*) FILTER (WHERE ingest_ts > TIMESTAMP '2026-12-13 15:00:00+00') AS rows_since_15, COUNT(*) FILTER (WHERE ingest_ts > TIMESTAMP '2026-12-13 16:00:00+00') AS rows_since_16 FROM raw.scan_events"})
  > 2026-12-13 16:04:48 | 2026-12-13 15:59:33 | 25252 | 198 | 18
  > max_ingest | max_event_ts | rows_total | rows_since_15 | rows_since_16
- **E12** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E13** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=8.41 max=24.86 mean=16.24 last=8.46 at 2026-12-13T17:15:00Z
  > no anomalous points vs baseline (robust z\>5)
- **E16** (get_metric {'metric': 'custom.googleapis.com/table/dlq_rows', 'resource': 'bq/raw.scan_events_dlq', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E18** (search_logs {'contains': 'scan-ingestor|scan-stream|trackhub|carrier', 'start': '2026-12-13T15:30:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E22** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E24** (repo_grep {'pattern': 'trackhub-api-key|secret_version|secretVersion'})
  > versions/{CFG['api']['secret_version']}
- **E26** (search_tickets {'query': 'revocation OR unauthorized OR 401 OR "key version" OR rotation', 'limit': 15})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
  > Action for ingestion team: update consumers to the new version before revocation.

## Usage
LLM calls: 9, input tokens: 156855, output tokens: 12362, tool calls: 27 (triage 8), wall time: 48.3s.
