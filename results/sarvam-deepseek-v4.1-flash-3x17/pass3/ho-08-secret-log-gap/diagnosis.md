# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | raw.scan_events ingest freshness ramped from 0 to 70.2 minutes starting ~16:05Z; the newest row has ingest_ts 16:04:48Z and nothing has landed since, while Dataflow system lag and Pub/Sub backlog stay normal (no data in flight). |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `secret/trackhub-api-key` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The scan-ingestor still authenticates to the TrackHub API with secret version 6 (config/ingestor.yaml pins secret_version: "6" and main.py builds the Secret Manager version name from that config), but the quarterly key rotation created version 7 and TrackHub revoked the previous key at 16:02Z; from then on the ingestor's polls probably fail and nothing is published, so raw.scan_events stops receiving rows. The mechanism is inferred: the ingestor's error logs and upstream-response metrics are missing because of the ongoing Cloud Logging us-central1 incident, so the 401/403 itself was not observed. [E22] [E19] [E25]

**Trigger:** Quarterly TrackHub API key rotation (CHG-5521): new key version 7 created 2026-12-12T14:02Z, previous key revoked by the vendor at 2026-12-13T16:02Z while the ingestor config still pins version 6

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
Freshness of tier-1 raw.scan_events crossed the 30-minute threshold and is still climbing (70.2 min at 17:15Z); the newest row has ingest_ts 16:04:48Z and no later row exists, so the pipeline has not self-recovered and the vendor revocation is permanent. [E1] [E4] [E12]

## Impact
No carrier scan events have been ingested since 16:04:48Z (approx. 72 minutes at investigation time), so raw.scan_events is stale past its 30-minute SLA and the tier-1 shipment marts, ETA API and on-time dashboard are missing the latest scans. If unaddressed the gap grows until the ingestor is repointed at the new key version; the vendor revocation is permanent, so it will not self-heal. [E12] [E4] [E19]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is stale beyond its 30-minute SLA with ongoing impact: the freshness ramp is still increasing and the downstream tier-1 marts (fct_shipments, delivery_kpis), eta-api and the on-time dashboard are starved of new scan events. No evidence of wrong data or broad external outage, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | ETA API TLS certificate expiry notice (20 days out, auto-renewing, P4) is unrelated to scan ingestion; the certificate has not expired and cannot stop rows entering raw.scan_events. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 while version 6 stays enabled; the ingestor config still pins secret_version "6" and the code resolves that pinned version at runtime (2026-12-12T14:02:00Z) [E24] [E22] [E25]
2. TrackHub revokes the previous key at 16:02Z; the ingestor's polls with version 6 probably start failing (inferred, error logs lost to the Cloud Logging incident) (2026-12-13T16:02:00Z) [E19] [E8]
3. No events are published to scan-events after the last successful poll; the last row lands in raw.scan_events at 16:04:48Z (2026-12-13T16:04:48Z) [E12] [E15]
4. raw.scan_events freshness ramps past 30 minutes and the alert fires (2026-12-13T16:41:00Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E24 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log: fetched=18 published=18 cursor_lag_s=0 | E18 |
| 2026-12-13T15:42:00Z | Cloud Logging us-central1 incident begins: delayed or missing log entries for Cloud Run services | E8 |
| 2026-12-13T16:02:00Z | TrackHub revokes the previous API key (version 6) | E19 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events | E12 |
| 2026-12-13T16:41:00Z | Freshness alert ALR-12131640-202 fires (observed 35.2 min) | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 minutes, still climbing | E4 |

## Hypotheses considered
- **SUPPORTED**: The ingestor still uses the revoked TrackHub API key version 6 after the 16:02Z vendor revocation, so its polls fail and nothing is published (credential/connectivity failure). Config pins secret_version "6" and main.py resolves exactly that version; the rotation ticket states the previous key is revoked at 16:02Z; rows stop at 16:04:48Z and freshness ramps from 16:05Z; Dataflow lag and Pub/Sub backlog are normal, so the break is at the ingestor's upstream call. The 401/403 itself is inferred because ingestor error logs and response metrics are missing after 15:40Z. [E22] [E19] [E12]
- **REFUTED**: The streaming machinery (Dataflow scan-stream or Pub/Sub scan-events) stalled, starving raw.scan_events. Dataflow system lag stays in its normal band through 17:15Z and the Pub/Sub subscription has zero undelivered messages throughout, so no backlog is stuck downstream; the flow stops before Pub/Sub. [E16] [E17]
- **REFUTED**: A TrackHub vendor outage (5xx) or rate limiting (429) stopped ingestion. No 5xx or 4xx upstream responses were recorded before the metric gap, the vendor status pages show no incident overlapping the window, and the runbook maps 401/403 to credentials rather than outage or rate limit. [E13] [E23] [E27]
- **REFUTED**: False alarm: the freshness ramp is a monitoring artefact while rows keep arriving. The warehouse shows the newest ingest_ts is 16:04:48Z, so rows really stopped; the ramp reflects a genuine gap. [E12]

## Confidence and gaps
Timing, config and ticket evidence line up tightly (pinned version 6, revocation at 16:02Z, rows stop 16:04:48Z, freshness ramps from 16:05Z, downstream stages healthy, no vendor status incident), but the actual 401/403 from TrackHub was never observed: ingestor error logs and upstream-response metrics are missing after 15:40Z because of the Cloud Logging us-central1 incident, so the mechanism is inferred rather than seen.

Missing evidence:
- scan-ingestor error logs between 15:40Z and 17:17Z (lost to the Cloud Logging us-central1 incident) would show the 401/403 from TrackHub directly
- ingestor_upstream_responses 4xx/5xx and ingestor_events_published points after 15:40Z are missing, not zero, so the failure code cannot be confirmed
- no runtime secret-access audit was retrievable to confirm which secret version the running scan-ingestor-00041-kav revision resolves (config and code both point to version 6)
- TrackHub status page shows no incident, but no direct vendor notice of the 16:02Z revocation was retrieved beyond internal ticket CHG-5521

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 72

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: api_dependency, data_pipeline, gcp_service, other

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, no action taken.
- Secret rotation events in list_changes were masked ([MASKED:secret]); no attempt was made to recover them.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-13T16:05:00Z value=0.2
  > first at 2026-12-13T16:05:00Z value=0.2
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E12** (query_warehouse {'sql': "SELECT MAX(ingest_ts) AS max_ingest, MAX(event_ts) AS max_event, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-13 12:00:00'"})
  > 2026-12-13 16:04:48 | 2026-12-13 15:59:33 | 644
- **E13** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T12:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T12:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E16** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T12:00:00Z'})
  > in window: min=8.41 max=24.86 mean=16.03 last=8.46 at 2026-12-13T17:15:00Z
  > no anomalous points vs baseline (robust z\>5)
- **E17** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T12:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E18** (search_logs {'start': '2026-12-13T15:30:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E19** (search_tickets {'query': 'scan-ingestor OR trackhub OR scan-events', 'limit': 15})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
- **E22** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E23** (get_service_health {'service': 'trackhub', 'start': '2026-12-13T06:00:00Z'})
  > No status-page incidents overlapping [2026-12-13T06:00:00Z, 2026-12-13T17:17:00Z]
- **E24** (list_changes {'component': 'secret/trackhub-api-key', 'start': '2026-12-06T00:00:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E25** (repo_read_file {'path': 'ingestion/scan_ingestor/main.py'})
  > name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
- **E27** (search_tickets {'query': 'revocation OR 401 OR credential OR unauthorized', 'limit': 10})
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)

## Usage
LLM calls: 7, input tokens: 122730, output tokens: 10691, tool calls: 27 (triage 8), wall time: 43.2s.
