# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 70.2 minutes between 16:05Z and 17:15Z and rows_inserted dropped to 0 from 16:05Z onward; the alert fired at 16:41Z. |
| **Why** | The scan-ingestor still reads the TrackHub API key from the pinned Secret Manager version 6 (config/ingestor.yaml secret_version: "6"), while the rotation created version 7 and the vendor revoked the previous key at 16:02Z; the ingestor's polls therefore stopped producing events and raw.scan_events went empty. The mechanism is inferred: the ingestor's own log/metric stream goes dark at 15:40Z, consistent with the ongoing Cloud Logging us-central1 degradation, so the 401 responses themselves were not visible. |
| **What to change** | Configuration change: Point the scan-ingestor at the current TrackHub API key version: change secret_version from "6" to "7" in config/ingestor.yaml and roll the Cloud Run service so the running revision loads it. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point the scan-ingestor at the current TrackHub API key version: change secret_version from "6" to "7" in config/ingestor.yaml and roll the Cloud Run service so the running revision loads it. [E19] [E18] [E7]

Why this fixes it: The ingestor builds the Secret Manager resource name from CFG['api']['secret_version'], which is pinned to version 6, while the rotation created version 7 and the vendor revoked the previous key at 16:02Z. Moving the consumer to the current version restores the credential the polls need; the existing secretAccessor binding is on the secret, not a version, so no permission change is required and no secret value is written.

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

- `config/ingestor.yaml`: Move the ingestor from the revoked key version 6 to the current version 7 created by the rotation; this is the only line that pins the credential.

Confirm first:

- [ ] Confirm upstream_responses shows 401/403 (credential refusal) rather than 429 or 5xx, using Cloud Run request logs or the vendor's key-usage view while Cloud Logging us-central1 is degraded.
- [ ] Confirm version 7 of trackhub-api-key is enabled and is the key the vendor now expects per CHG-5521.
- [ ] Confirm how config/ingestor.yaml is delivered to the Cloud Run service (mounted file vs baked into the image) so the correct release action is taken.

### Steps for the engineer

1. Confirm first that the failure is credential refusal, not a vendor outage or rate limit: check ingestor_upstream_responses by code class (401/403 vs 429 vs 5xx) once Cloud Logging us-central1 recovers, or read Cloud Run request logs / the TrackHub key-usage view. If it is 429 or 5xx, stop and do not apply this change.
2. Confirm version 7 of trackhub-api-key is enabled and is the key the vendor now expects (CHG-5521), and confirm how config/ingestor.yaml reaches the Cloud Run service (mounted file vs baked into the image); if baked in, rebuild the image rather than only editing the file.
3. Apply the one-line edit to config/ingestor.yaml and deploy a new revision of the scan-ingestor Cloud Run service so the process re-reads CFG at start.
4. Verify rows_inserted for bq/raw.scan_events returns to roughly 12 per 5 minutes and table freshness_minutes falls back under 30 minutes.
5. Check whether the missed window (from 16:05Z onward) can be re-fetched: run_once keeps no persisted cursor, so do not assume automatic catch-up. Ask TrackHub whether the v3 events endpoint can be queried for the gap; replay it if possible, otherwise request a vendor backfill.
6. Once the raw rows are present, trigger shipment_marts for each affected hour in order stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis (the DAG is catchup=False, so missed hourly runs will not fire on their own).

### Impact of the change

Restores TrackHub polling so scan events flow into raw.scan_events again and the tier-1 shipment marts, DQ results and on-time dashboard stop being fed stale data. Without it, rows_inserted stays at 0 and the freshness gap keeps growing past the 30-minute SLA.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 401/403 refusal was never directly observed because the ingestor's logs and log-based metrics go dark at 15:40Z during the Cloud Logging incident, so the cause is inferred from config, rotation notice and timing. | medium | Confirm upstream_responses code class (401/403) before release; if it shows 429 or 5xx, do not apply this change. |
| If config/ingestor.yaml is baked into the container image, editing the file alone leaves the running revision on version 6. | medium | Confirm the config delivery mechanism before release and rebuild the image if needed. |
| The missed window may not replay automatically, leaving a permanent gap in raw.scan_events and stale marts. | medium | Check for a persisted cursor; if none, replay from the vendor endpoint or request a backfill, then re-run shipment_marts for the affected hours. |
| Re-running shipment_marts for the wrong intervals could double-count or leave hours stale, since the DAG is catchup=False and the mart SQL was not inspected. | low | Confirm whether each mart task rebuilds from raw over a window or is incremental by hour before triggering the affected hours. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses by code class after the new revision is live | No 401/403 responses; successful 2xx responses resume. |
| bigquery.googleapis.com/storage/rows_inserted for bq/raw.scan_events | Returns to roughly 12 rows per 5-minute interval instead of 0.00. |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | Falls back below the 30-minute threshold. |
| shipment_marts run for the affected hours | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis succeed and the on-time dashboard reflects the backfilled hours. |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the previous revision; do not attempt to use any other key version or write a secret value.

Roll back when: upstream_responses still shows 401/403 after the new revision is live, or the vendor reports the new key as invalid.

### Alternatives not chosen

- Grant broader Secret Manager access or re-enable version 6: The existing secretAccessor binding already covers version 7, and version 6 is revoked by the vendor; widening access or restoring a revoked key does not fix the credential.
- Raise the freshness threshold or add retries: The data is missing because the credential is refused; a threshold or retry change would only hide the symptom.
- Wait for the Cloud Logging incident to clear: Logging degradation hides the evidence but does not cause the missing rows; the ingestor will keep failing until it reads the current key version.

### Later

- Configuration change: Add the 'update consumers before revocation' step to the key-rotation runbook, or have the ingestor read the latest secret version so a rotation cannot strand it.
- Code change: Alert on ingestor_events_published going to zero or missing; the metric went dark at 15:40Z without raising anything.
- Permission change: Rotate the bearer token pasted into INC-2330's debug note; it was treated as data only here.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

## Root cause
The scan-ingestor still reads the TrackHub API key from the pinned Secret Manager version 6 (config/ingestor.yaml secret_version: "6"), while the rotation created version 7 and the vendor revoked the previous key at 16:02Z; the ingestor's polls therefore stopped producing events and raw.scan_events went empty. The mechanism is inferred: the ingestor's own log/metric stream goes dark at 15:40Z, consistent with the ongoing Cloud Logging us-central1 degradation, so the 401 responses themselves were not visible. [E19] [E18] [E7]

**Trigger:** TrackHub revoked the previous API key at 2026-12-13T16:02:00Z after the 2026-12-12T14:02:00Z rotation to trackhub-api-key version 7, while config/ingestor.yaml still pins secret_version "6"

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness metric genuinely crossed its threshold and the condition is still worsening: no rows have landed in raw.scan_events since 16:05Z, the ingestor's own telemetry stops at 15:40Z, and the cause (a pinned, now-revoked API key version) requires a human to update the config. [E4] [E16] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing (70.2 min at 17:15Z) and rows_inserted has been 0 since 16:05Z, so raw.scan_events is still receiving nothing and downstream marts are starved. [E4] [E16] [E1]

## Impact
No new carrier scan events have been ingested since 16:05Z (approx. 70 minutes of missing data at the investigation clock), so raw.scan_events is stale beyond its 30-minute SLA and the tier-1 shipment marts, DQ results and on-time dashboard are being fed stale data; the gap will keep growing until the ingestor is pointed at the new key version. [E16] [E3] [E18]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `looker/ontime-dashboard`

Severity rationale: Tier-1 raw.scan_events has breached its 30-minute ingest SLA and is still not receiving data, starving tier-1 marts (fct_shipments, delivery_kpis) and the on-time dashboard; no evidence of wrong data, but the pipeline is broken and needs human action. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days out, auto-renewing) is unrelated to the ingestion stall; eta-api is only a downstream consumer of the starved marts. |

## Causal chain
1. Secret trackhub-api-key is rotated: version 7 created and enabled, version 6 left enabled; the change ticket requires consumers to move to the new version before revocation. (2026-12-12T14:02:00Z) [E7] [E18]
2. config/ingestor.yaml still pins secret_version "6" and the ingestor reads that exact version, so no consumer was updated. (2026-12-13T16:02:00Z) [E19] [E19]
3. TrackHub revokes the previous key at 16:02Z; the ingestor's polls stop producing events (its last visible poll log is 15:30Z and its published-events metric ends at 15:40Z, with the log stream itself degraded by the Cloud Logging incident). (2026-12-13T16:02:00Z) [E18] [E14] [E8]
4. No rows are inserted into raw.scan_events from 16:05Z onward, so table freshness climbs past the 30-minute threshold and the alert fires at 16:41Z. (2026-12-13T16:41:00Z) [E16] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log (fetched=18 published=18) | E9 |
| 2026-12-13T15:40:00Z | Last data point for ingestor_events_published; ingestor log-based metrics go missing afterwards | E14 |
| 2026-12-13T15:42:00Z | Google Cloud reports delayed or missing Cloud Run log entries in us-central1 | E8 |
| 2026-12-13T16:02:00Z | TrackHub revokes the previous API key version | E18 |
| 2026-12-13T16:05:00Z | rows_inserted into raw.scan_events drops to 0 and freshness starts climbing | E16 |
| 2026-12-13T16:41:00Z | Freshness alert ALR-12131640-202 fires | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 minutes, still rising | E4 |

## Hypotheses considered
- **SUPPORTED**: The ingestor still uses the pinned, now-revoked TrackHub API key version 6, so its polls are refused and no events reach raw.scan_events (auth_permissions_connectivity). Config pins secret_version "6" and the code reads exactly that version while version 7 was created and the vendor revoked the old key at 16:02Z, matching the 16:05Z stop of inserts; the runbook maps 401/403 to credentials. The 401 responses themselves are not visible because the ingestor's log stream is degraded. [E19] [E27] [E18]
- **REFUTED**: The streaming machinery (Pub/Sub -> Dataflow) stalled, e.g. stuck workers or growing backlog (data_pipeline). Pub/Sub has zero undelivered messages and Dataflow system_lag stays at its normal baseline, so nothing is queued or stuck downstream; the flow stops at the ingestor, not in the pipeline. [E11] [E12]
- **REFUTED**: TrackHub vendor outage or rate limiting (api_dependency). No 5xx responses were recorded before the telemetry gap and the only vendor event in the tickets is the planned key revocation, not an outage; the runbook distinguishes 429/5xx from credential refusals. [E13] [E18]
- **REFUTED**: The Cloud Logging us-central1 degradation is the cause of the missing data (gcp_service). The provider event only affects log entries and log-based metrics for Cloud Run; the BigQuery rows_inserted metric independently shows zero rows from 16:05Z, so data really stopped flowing rather than just telemetry being lost. [E8] [E16]

## Confidence and gaps
The pinned secret version, the rotation and the vendor revocation line up exactly with the 16:05Z stop of inserts, and the pipeline/vendor/provider alternatives are refuted by metrics. But the actual 401/403 refusal was never observed because the ingestor's log-based metrics and logs go dark at 15:40Z during the Cloud Logging incident, so the mechanism is inferred from config, notice and timing.

Missing evidence:
- The scan-ingestor's own error logs or upstream_responses 4xx metric after 15:40Z, which would show the 401/403 refusal directly; they are missing due to the Cloud Logging us-central1 degradation and would be obtainable once logging recovers or from Cloud Run request logs in another region.
- Confirmation of which secret version the running revision scan-ingestor-00041-kav actually loaded (e.g. Secret Manager access audit logs), to prove version 6 rather than 7 was in use.
- A warehouse query on raw.scan_events (ingest_ts column) to quantify the exact missing row window and confirm no partial/late rows arrived.

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: data_pipeline, auth_permissions_connectivity, api_dependency, gcp_service, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and an instruction to rotate it; treated as data only, not acted upon.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 35.2
  > "condition": "value \> 30 minutes for 10 minutes"
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > SLA: ingest lag under 30 minutes
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > anomalous points (robust z\>5): 15; first at 2026-12-13T16:05:00Z value=0.2
  > last=70.20 at 2026-12-13T17:15:00Z
  > 2026-12-13T16:05:00Z 0.2
  > 2026-12-13T16:45:00Z 40.20
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > 2026-12-13T15:42:00Z -\> ongoing: Delayed or missing log entries for Cloud Run services in us-central1
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-13T14:00:00Z', 'limit': 30, 'order': 'oldest'})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E11** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=8.41 max=24.86 mean=16.24 last=8.46 at 2026-12-13T17:15:00Z
- **E13** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E16** (get_metric {'metric': 'bigquery.googleapis.com/storage/rows_inserted', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=22.00 mean=8.93 last=0.00 at 2026-12-13T17:15:00Z
  > 2026-12-13T16:05:00Z 0.00
- **E18** (search_tickets {'query': 'trackhub OR scan-ingestor OR scan_events OR carrier API', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
  > Action for ingestion team: update consumers to the new version before revocation.
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
  > 429 =\> vendor rate limit (contract: 10 req/min). 5xx =\> vendor outage, check TrackHub status page.
- **E19** (repo_grep {'pattern': 'trackhub|secret_version|version.*secret|pin'})
  > HEAD:config/ingestor.yaml:5:  secret_version: "6"
  > versions/{CFG['api']['secret_version']}
- **E27** (repo_read_file {'path': 'ingestion/scan_ingestor/main.py'})
  > versions/{CFG['api']['secret_version']}

## Usage
LLM calls: 13, input tokens: 194510, output tokens: 17185, tool calls: 32 (triage 8), wall time: 69.7s.
