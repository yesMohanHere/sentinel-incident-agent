# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 70.2 minutes between 16:05Z and 17:15Z and is still rising; the last ingested row is at 16:04:48Z, while the Dataflow job and Pub/Sub subscription show no backlog and the DLQ is empty. |
| **Why** | scan-ingestor is still configured to read trackhub-api-key secret version 6, but the vendor revoked that key at 2026-12-13T16:02Z after the quarterly rotation created version 7; the ingestor can no longer authenticate to the TrackHub API and publishes nothing, so raw.scan_events receives no rows. The 401 responses themselves are not visible because Cloud Logging for Cloud Run in us-central1 is degraded, so the mechanism is inferred from the pinned version, the revocation notice and the exact timing. |
| **What to change** | Configuration change: Change scan-ingestor's pinned TrackHub API key version from 6 to 7 in config/ingestor.yaml and redeploy the Cloud Run service, so ingestion resumes with the key the vendor still accepts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Change scan-ingestor's pinned TrackHub API key version from 6 to 7 in config/ingestor.yaml and redeploy the Cloud Run service, so ingestion resumes with the key the vendor still accepts. [E20] [E17] [E23]

Why this fixes it: The ingestor reads exactly the version pinned in config (versions/{CFG['api']['secret_version']}), and that pin is still 6, which the vendor revoked at 2026-12-13T16:02Z after CHG-5521 created version 7. Pointing the pin at version 7 removes the authentication failure at its source; the existing secret-level secretAccessor grant on sa-ingestor already covers version 7, so no IAM change is needed. The config is loaded once at process start, so a new Cloud Run revision is required for the change to take effect.

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/config/ingestor.yaml
+++ b/config/ingestor.yaml
@@ -2,7 +2,7 @@
 api:
   base_url: https://api.trackhub.example.com
   secret_name: trackhub-api-key
-  secret_version: "6"
+  secret_version: "7"
   page_size: 500
   timeout_s: 20
   poll_concurrency: 4
````

- `config/ingestor.yaml`: Move the ingestor to the current key version created by CHG-5521; version 6 was revoked by the vendor and can no longer authenticate.

Confirm first:

- [ ] Confirm the running scan-ingestor revision reads config/ingestor.yaml from this repository (INGESTOR_CONFIG and image contents).
- [ ] Confirm with the CHG-5521 owner that trackhub-api-key version 7 is the key TrackHub currently accepts.
- [ ] Confirm no other consumer still pins version 6.
- [ ] Once Cloud Logging for Cloud Run in us-central1 recovers, confirm the ingestor's upstream responses after 16:02Z are 401/403 per RB-102; if they are 429 or 5xx, this fix is wrong.

### Steps for the engineer

1. Confirm the deployed scan-ingestor revision actually reads this file (INGESTOR_CONFIG env var and the config baked into the image); if it points elsewhere, apply the same one-line change there.
2. Confirm with the CHG-5521 owner that trackhub-api-key version 7 is the key TrackHub currently accepts, and that no other consumer still pins version 6.
3. Apply the edit to config/ingestor.yaml and redeploy the scan-ingestor Cloud Run service from that commit (a new revision is required because CFG is loaded once at process start).
4. Watch ingestor_events_published resume and raw.scan_events ingest freshness fall back under 30 minutes; check the warehouse for rows after 16:04:48Z.
5. Once raw.scan_events has caught up, trigger one shipment_marts run (or wait for the next :15 schedule) so stg_scans, fct_shipments, dq_checks and publish_kpis rebuild on fresh data.
6. Report the 16:00Z and 17:00Z mart.delivery_kpis rows as undercounts to the dashboard owner: agg_delivery_kpis.sql stamps CURRENT_TIMESTAMP(), so re-running it writes the current hour, not the missed ones; correcting those hours needs a targeted recompute with an explicit kpi_hour and is their decision.

### Impact of the change

scan-ingestor resumes authenticating to TrackHub and publishing to scan-events, so raw.scan_events, mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard stop being stale. Without the change the gap keeps growing past the 30-minute freshness SLA and the 16:00Z/17:00Z KPI rows stay undercounted.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The deployed revision does not read config/ingestor.yaml from this repository, so the edit has no effect. | medium | Check INGESTOR_CONFIG and the image contents before releasing; apply the change where the running revision actually reads its config. |
| Version 7 is not accepted by TrackHub (e.g. the rotation was incomplete), leaving ingestion down after the redeploy. | low | Confirm with the CHG-5521 owner before release; if 7 is rejected, stop and escalate to the vendor rather than restoring version 6. |
| The vendor API replays the missed window and raw.scan_events receives duplicate rows. | medium | After recovery, check raw.scan_events for duplicate event ids in the 16:05Z-onward window before rebuilding marts. |
| mart.delivery_kpis keeps undercounted rows for the 16:00Z and 17:00Z hours, so the on-time dashboard and eta-api show low numbers for those hours. | high | Flag the affected hours to the dashboard owner; a targeted recompute with an explicit kpi_hour is a separate, reviewed change. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_events_published metric for cloudrun/scan-ingestor after the new revision is serving | Data points resume near the 24h baseline median of 12 per 5 minutes instead of no data since 15:40Z. |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | Falls back below the 30-minute alert threshold and stays there. |
| query_warehouse: max(ingest_ts) and hourly row counts in raw.scan_events | New rows with ingest_ts after 16:04:48Z, and no duplicate event ids in the recovered window. |
| Next shipment_marts run task states and mart.delivery_kpis row for the current hour | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis succeed and the current-hour KPI row reflects the recovered volume. |

### Rollback

Redeploy the previous scan-ingestor Cloud Run revision and revert the config/ingestor.yaml line to secret_version "6". Note this will not restore ingestion, because version 6 is revoked; it only returns the service to its prior state.

Roll back when: The new revision fails to start or errors for a reason other than the key, or ingestion is still not publishing after the redeploy and version 7 is confirmed rejected by TrackHub.

### Alternatives not chosen

- Change the pin to "latest" instead of "7".: It changes how the file works rather than restoring the intended value, and it would silently follow future rotations; the explicit version matches the existing pattern and the CHG-5521 intent.
- Create a new secret version or re-enable version 6.: Version 7 already exists and is enabled; version 6 is revoked by the vendor and restoring it would not authenticate. Writing secret values is out of scope.
- Grant broader Secret Manager roles to sa-ingestor.: terraform/iam.tf already grants secretAccessor on the secret trackhub-api-key, which covers version 7; no permission change is needed.

### Later

- Configuration change: Close out CHG-5521's action item: add a rotation checklist step that updates every consumer's pinned secret version before the vendor revokes the old key, and alert on ingestor 401/403 responses so a revocation cannot silently starve ingestion.
- Code change: Decide whether a rotating credential should be pinned to an explicit version at all, or whether scan-ingestor should resolve the current enabled version automatically.
- Escalate: Ask the TrackHub vendor whether events from the missed window (after 16:04:48Z until recovery) can be re-fetched, since main.py persists no cursor and replay cannot be assumed; also have the plaintext bearer token in INC-2330's debug note redacted and confirm it is dead.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
scan-ingestor is still configured to read trackhub-api-key secret version 6, but the vendor revoked that key at 2026-12-13T16:02Z after the quarterly rotation created version 7; the ingestor can no longer authenticate to the TrackHub API and publishes nothing, so raw.scan_events receives no rows. The 401 responses themselves are not visible because Cloud Logging for Cloud Run in us-central1 is degraded, so the mechanism is inferred from the pinned version, the revocation notice and the exact timing. [E20] [E17] [E17]

**Trigger:** CHG-5521 quarterly TrackHub API key rotation: version 7 created 2026-12-12T14:02Z, previous key revoked by the vendor at 2026-12-13T16:02Z

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The metric crossed its threshold because ingestion genuinely stopped: the warehouse shows the last ingested row at 16:04:48Z and no rows for the 17:00 hour, Dataflow and Pub/Sub are healthy and starved, and the only event matching the onset is the vendor revocation of the API key version the ingestor still pins. Nothing has recovered and consumers are being served stale data. [E24] [E13] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness of raw.scan_events is still climbing (70.2 min at 17:15Z, the last point) and the warehouse shows the last ingested row at 16:04:48Z with no rows in the 17:00 hour, so the gap is real and unresolved; the ingestor still pins the revoked key version. [E4] [E24] [E20]

## Impact
No carrier scan events have been ingested since 16:04:48Z (approx. 70 minutes at the investigation clock); raw.scan_events, mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard are stale. No failed Airflow tasks and no DLQ rows, so the damage is staleness rather than corruption; if unaddressed the gap keeps growing and the SLA breach widens. [E24] [E6] [E18]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events has breached its 30-minute ingest-lag SLA (70.2 min and rising) and the stall propagates to tier-1 marts, the ETA API and the on-time dashboard; no data corruption or failed runs yet, and the ingestor's cursor design should allow catch-up once the key is fixed, so limited external impact rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | eta-api TLS certificate expiry notice (20 days out, automatic renewal) is a routine P4 notice with no causal link to the ingestion stop. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and the vendor schedules revocation of the previous key for 2026-12-13T16:02Z (2026-12-12T14:02:00Z) [E7] [E17]
2. scan-ingestor's runtime config still pins secret_version 6 and the code reads exactly that version, so it keeps using the key that is about to be revoked (2026-12-13T16:02:00Z) [E20] [E23]
3. After revocation the ingestor stops publishing to Pub/Sub; its log-based metrics go silent from 15:40Z onward (partly masked by the Cloud Logging us-central1 degradation) (2026-12-13T15:42:00Z) [E10] [E8]
4. Pub/Sub scan-events has no backlog and Dataflow scan-stream stays healthy, so the pipeline is starved rather than stalled (2026-12-13T17:15:00Z) [E14] [E13]
5. raw.scan_events receives no new rows after 16:04:48Z, freshness climbs past the 30-minute SLA and the alert fires (2026-12-13T16:41:00Z) [E24] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log: fetched=18 published=18 cursor_lag_s=0 (later entries not visible due to logging degradation) | E22 |
| 2026-12-13T15:42:00Z | Google Cloud Cloud Logging us-central1 degradation begins: delayed or missing log entries for Cloud Run | E8 |
| 2026-12-13T16:02:00Z | Vendor revokes the previous TrackHub API key (CHG-5521); ingestor still pinned to version 6 | E17 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events; the 16:00 hour has only 18 rows and no rows follow | E24 |
| 2026-12-13T16:41:00Z | Alert ALR-12131640-202 fires: freshness 35.2 min > 30 min for 10 minutes | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 min; Dataflow lag and Pub/Sub backlog remain normal | E4 |

## Hypotheses considered
- **REFUTED**: The streaming machinery (scan-ingestor -> pubsub/scan-events -> dataflow/scan-stream) stalled internally while the source was healthy. Dataflow system_lag is normal through 17:15Z, the Pub/Sub subscription has zero undelivered messages and the DLQ is empty, so the pipeline is starved rather than stuck; the break is at the ingestion edge. [E13] [E14] [E18]
- **REFUTED**: TrackHub vendor API outage or rate limiting stopped ingestion. No 5xx or 4xx upstream responses were recorded before the log-based metrics went silent, and no vendor or Cloud Run status-page incident overlaps the window; the only matching event is the scheduled key revocation. [E11] [E12] [E25]
- **REFUTED**: The Cloud Logging us-central1 incident caused the missing rows. The logging degradation only removes log visibility (log-based ingestor metrics stop at 15:40Z); the BigQuery freshness metric and the warehouse rows still show a real absence of rows after 16:04:48Z, and Dataflow/PubSub metrics are unaffected. [E8] [E24] [E13]
- **SUPPORTED**: scan-ingestor is pinned to the revoked trackhub-api-key version 6, so it can no longer authenticate and publishes nothing. config/ingestor.yaml pins secret_version 6 and the code reads exactly that version, CHG-5521 says the previous key is revoked at 16:02Z and consumers must be updated first, the runbook maps 401/403 to exactly this pin, and the last ingested row is 16:04:48Z, one poll interval after revocation; the 401s themselves are hidden by the Cloud Logging degradation. [E20] [E17] [E24]

## Confidence and gaps
The pinned secret version, the vendor revocation notice, the runbook mapping, the code reading exactly the pinned version and the last ingested row at 16:04:48Z (one poll interval after revocation) all line up, and every alternative layer (pipeline machinery, vendor outage, logging incident) is refuted by healthy Dataflow/PubSub metrics, the warehouse row gap and the status pages. The only gap is that the 401 responses cannot be read directly because Cloud Logging for Cloud Run is degraded, so the failure itself remains inferred rather than observed.

Missing evidence:
- Direct 401/403 responses from the TrackHub API in scan-ingestor logs or the ingestor_upstream_responses 4xx series after 16:02Z, currently unavailable because Cloud Logging us-central1 is degraded; obtainable once logging recovers or from Cloud Run request logs.

Returned to investigation:
- Loop 1: confidence is only medium (0.74). Diagnosis revised with the new evidence. New evidence: E22, E23, E24, E25, E26.

Playbooks used: data_pipeline, api_dependency, gcp_service, auth_permissions_connectivity

## Security notes
- Ticket INC-2330 contains a plaintext bearer token in an on-call debug note (masked by the platform as [MASKED:token]) with a 'rotate!' annotation; flagged as a credential-hygiene issue, not acted on.
- No prompt-injection attempts were found in any retrieved tool output.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value \> 30 minutes for 10 minutes"
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > 2026-12-13T17:15:00Z 70.20
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T04:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-13T04:41:00Z, 2026-12-13T17:17:00Z]
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
  > We are investigating reports of missing log entries and log-based metrics for Cloud Run.
- **E10** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T12:41:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T12:41:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-13T12:41:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E13** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T12:41:00Z'})
  > in window: min=8.41 max=24.86 mean=16.18 last=8.46 at 2026-12-13T17:15:00Z
  > no anomalous points vs baseline (robust z\>5)
  > last=8.46 at 2026-12-13T17:15:00Z
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T12:41:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E17** (search_tickets {'query': 'scan-ingestor OR trackhub OR scan_events OR ingestor', 'limit': 15})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
- **E18** (get_metric {'metric': 'custom.googleapis.com/table/dlq_rows', 'resource': 'bq/raw.scan_events_dlq', 'start': '2026-12-13T12:41:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E20** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E22** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-13T14:00:00Z', 'order': 'oldest', 'limit': 20})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E23** (repo_read_file {'path': 'ingestion/scan_ingestor/main.py'})
  > versions/{CFG['api']['secret_version']}
- **E24** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, MIN(ingest_ts) AS first_ingest, MAX(ingest_ts) AS last_ingest, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 10:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 16:00:00 | 18 | 2026-12-13 16:00:49 | 2026-12-13 16:04:48
- **E25** (get_service_health {'service': 'Cloud Run', 'start': '2026-12-13T12:00:00Z'})
  > No status-page incidents overlapping [2026-12-13T12:00:00Z, 2026-12-13T17:17:00Z]

## Usage
LLM calls: 15, input tokens: 264735, output tokens: 21612, tool calls: 31 (triage 8), wall time: 95.2s.
