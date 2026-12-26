# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Table freshness for raw.scan_events rose monotonically from 0.2 min at 16:05Z to 70.2 min at 17:15Z, breaching the 30-minute ingest SLA; the table's newest ingest_ts is 16:04:48Z. |
| **Why** | The scan-ingestor stopped publishing to Pub/Sub at 16:04:48Z, right after the TrackHub vendor revoked the previous API key at 16:02Z; the ingestor's config still pins secret_version "6" (the version left enabled at rotation), so its upstream calls are probably being rejected (401/403) and no events reach the topic. Inferred from the pinned config, the rotation ticket and the timing, since the ingestor's log-based metrics and logs go dark after 15:40Z. |
| **What to change** | Configuration change: Point the scan-ingestor at the current TrackHub API key version: change api.secret_version in config/ingestor.yaml from "6" to "7" and redeploy the scan-ingestor Cloud Run service, then let the ingestor catch up and re-run the shipment_marts DAG. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.68) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point the scan-ingestor at the current TrackHub API key version: change api.secret_version in config/ingestor.yaml from "6" to "7" and redeploy the scan-ingestor Cloud Run service, then let the ingestor catch up and re-run the shipment_marts DAG. [E21] [E7] [E24]

Why this fixes it: The ingestor authenticates by reading the secret version pinned in config/ingestor.yaml (main.py builds the Secret Manager version name from CFG['api']['secret_version']). Version 7 was created and enabled during the quarterly rotation, but the config still pins version 6, which the vendor revoked at 16:02Z; that is why publishing stopped at 16:04:48Z while Pub/Sub and Dataflow stayed idle and healthy. Moving the consumer to the current version restores authentication without touching the revoked credential or any secret value.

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

- `config/ingestor.yaml`: Pin the ingestor to the current, enabled trackhub-api-key version 7 created by the rotation, instead of the version the vendor revoked.

Confirm first:

- [ ] Vendor or CHG-5521 owner confirms trackhub-api-key version 6 was revoked at 2026-12-13T16:02:00Z and version 7 is the active key.
- [ ] ingestor_upstream_responses (or any available ingestor log) shows 401/403 rather than 429 or 5xx after 16:02Z; if not, follow RB-102 instead.
- [ ] Confirm the scan-ingestor Cloud Run service reads config/ingestor.yaml from the deployed image/config (INGESTOR_CONFIG default) so the edit takes effect on redeploy.

### Steps for the engineer

1. Confirm with the TrackHub vendor (or the CHG-5521 owner) that version 6 was revoked at 2026-12-13T16:02:00Z and that version 7 is the active key, and confirm the ingestor's service account still holds roles/secretmanager.secretAccessor on trackhub-api-key (it does in terraform/iam.tf).
2. Before release, check the ingestor's upstream response metric by code class (ingestor_upstream_responses) for 401/403 after 16:02Z; if it shows 429 or 5xx instead, stop and follow RB-102 for rate limit or vendor outage rather than this change.
3. Apply the edit to config/ingestor.yaml (secret_version "6" -> "7") and redeploy the scan-ingestor Cloud Run service so the new config is loaded.
4. Watch the ingestor logs for 'Poll complete: fetched=<n> published=<n>' resuming and confirm new rows land in raw.scan_events with ingest_ts after the deploy.
5. Once ingestion is flowing, let the ingestor drain its cursor backlog, then re-run the shipment_marts DAG (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so mart.fct_shipments, mart.delivery_kpis and the ETA API reflect the missed scans; the 17:15 run is still in stg_scans and should be superseded by a fresh run after catch-up.
6. Confirm the freshness alert clears and raw.scan_events freshness returns under the 30-minute SLA.

### Impact of the change

Restores carrier scan ingestion so raw.scan_events and the downstream marts, ETA API and on-time dashboard stop being stale; without it the freshness SLA breach keeps widening and the scan backlog grows.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Version 7 is not actually the active key (e.g. rotation was incomplete or the vendor revoked a different version), so the ingestor keeps failing after the change. | low | Confirm with the vendor/CHG-5521 owner before release, and check ingestor_upstream_responses for 401/403 after deploy; roll back if errors persist. |
| The ingestor's service account lacks access to version 7, causing a Secret Manager permission error on startup. | low | terraform/iam.tf grants secretAccessor on the secret (not a specific version), so version 7 is covered; verify the deploy logs show no permission denied. |
| Catch-up publishes a large backlog at once and the downstream DAG run overlaps with the still-running 17:15 stg_scans task. | medium | Let the ingestor drain first, then trigger a single fresh shipment_marts run and confirm the 17:15 run has finished before starting it. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after redeploy | 'Poll complete: fetched=<n> published=<n>' entries resume with published > 0 |
| SELECT max(ingest_ts) FROM raw.scan_events | advances past 2026-12-13 16:04:48 to within a few minutes of the current time |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | falls back under 30 minutes and the alert clears |
| shipment_marts DAG run after catch-up | stg_scans, fct_shipments, agg_delivery_kpis, dq_checks and publish_kpis all succeed and mart.fct_shipments row counts for the 16:00-17:00 window match the recovered scans |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the scan-ingestor service (note: version 6 is revoked, so this only restores the prior failing state; the real alternative is to escalate to the vendor/rotation owner).

Roll back when: ingestor_upstream_responses still shows 401/403 after the redeploy, or the ingestor fails to start with a Secret Manager permission error on version 7.

### Alternatives not chosen

- Re-enable or restore secret version 6: The vendor revoked that key on purpose as part of the quarterly rotation; bringing back a revoked credential is not a fix and would not authenticate.
- Wait for the vendor or the logging incident to resolve: TrackHub shows no status-page incident and the ingestion stop is on our side (pinned version), so waiting only widens the SLA breach and the backlog.

### Later

- Configuration change: Make the rotation runbook (CHG-5521) require updating config/ingestor.yaml and redeploying the ingestor before the vendor revokes the old key, and add a check that the pinned secret_version matches the enabled version.
- Code change: Add an alert on ingestor_upstream_responses 401/403 and on ingestor_events_published dropping to zero, so a credential failure is caught even when Cloud Logging is degraded.
- Escalate: Ask the Cloud Logging us-central1 incident owner for the scan-ingestor request logs from 15:40Z onward to confirm the 401/403 mechanism and close the evidence gap.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

## Root cause
The scan-ingestor stopped publishing to Pub/Sub at 16:04:48Z, right after the TrackHub vendor revoked the previous API key at 16:02Z; the ingestor's config still pins secret_version "6" (the version left enabled at rotation), so its upstream calls are probably being rejected (401/403) and no events reach the topic. Inferred from the pinned config, the rotation ticket and the timing, since the ingestor's log-based metrics and logs go dark after 15:40Z. [E24] [E21] [E21]

**Trigger:** TrackHub revoked the previous trackhub-api-key version at 2026-12-13T16:02:00Z (CHG-5521 quarterly rotation; new version 7 created 2026-12-12T14:02:00Z)

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness metric is not a monitoring artefact: the warehouse itself shows ingestion stopped at 16:04:48Z (18 rows in the 16:00 hour vs ~150-180 normally), while Pub/Sub and Dataflow are healthy and idle, so the break is at the ingestion edge and is still ongoing. [E20] [E13] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. raw.scan_events has received no rows since 16:04:48Z and freshness is still climbing (70.2 min at 17:15Z), so the tier-1 table is stale beyond its 30-minute SLA with no catch-up. [E20] [E4] [E3]

## Impact
Carrier scan events have not been ingested since 16:04:48Z (approx. 72 minutes at the investigation clock), so raw.scan_events and everything downstream (fct_shipments, delivery_kpis, ETA API, on-time dashboard) are stale; if unaddressed the backlog of scans keeps growing and the SLA breach widens. [E20] [E3] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw table is stale beyond its 30-minute SLA and still not recovering, which starves the tier-1 marts, ETA API and on-time dashboard; no evidence yet of wrong data reaching customers, so SEV2 rather than SEV1. [E3] [E3] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api 20 days ahead with automatic renewal; unrelated to the ingestion edge and not explained by the ingestion stop. |

## Causal chain
1. Quarterly rotation created trackhub-api-key version 7 while version 6 stayed enabled; config/ingestor.yaml still pins secret_version "6" and the ingestor was not updated to the new version. (2026-12-12T14:02:00Z) [E7] [E24]
2. TrackHub revoked the previous key at 16:02Z, so the ingestor's pinned credential stopped authenticating. (2026-12-13T16:02:00Z) [E21]
3. scan-ingestor stopped publishing: last rows ingested 16:04:48Z, and Pub/Sub shows zero undelivered messages while Dataflow lag stays at baseline. (2026-12-13T16:04:48Z) [E20] [E13] [E12]
4. raw.scan_events freshness grows past the 30-minute SLA and the alert fires. (2026-12-13T16:41:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | trackhub-api-key version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor log entry: a normal poll (fetched=18 published=18 cursor_lag_s=0) | E23 |
| 2026-12-13T15:40:00Z | Last visible point of the ingestor's log-based metrics (events_published, upstream_responses, cursor_lag); values missing, not zero, afterwards | E14 |
| 2026-12-13T15:42:00Z | Google Cloud reports ongoing missing log entries / log-based metrics for Cloud Run in us-central1 | E8 |
| 2026-12-13T16:02:00Z | TrackHub revokes the previous API key per CHG-5521 | E21 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events; only 18 rows in the 16:00 hour | E20 |
| 2026-12-13T16:05:00Z | Freshness metric leaves baseline and starts climbing | E4 |
| 2026-12-13T16:41:00Z | Alert ALR-12131640-202 fires (freshness > 30 min for 10 min) | E1 |

## Hypotheses considered
- **SUPPORTED**: The scan-ingestor lost its TrackHub credential when the old API key was revoked at 16:02Z, stopping publication to Pub/Sub.. config/ingestor.yaml still pins secret_version "6" (the version left enabled at rotation), the rotation ticket states the old key would be revoked at 16:02Z and that 401/403 means credentials pinned in config/ingestor.yaml; ingestion stopped at 16:04:48Z with Pub/Sub empty and Dataflow healthy. [E24] [E21] [E20]
- **REFUTED**: The freshness ramp is a monitoring artefact of the ongoing Cloud Logging incident in us-central1 (missing log entries / log-based metrics for Cloud Run).. The logging incident explains why the ingestor's log-based metrics stop at 15:40Z, but the warehouse itself shows rows stopped at 16:04:48Z, so the table really is stale. [E8] [E20]
- **REFUTED**: The streaming machinery (Pub/Sub or Dataflow) stalled, starving the table.. Pub/Sub has zero undelivered messages and Dataflow system_lag stays within baseline, so the pipeline is idle because nothing is being published, not stuck. [E13] [E12]
- **REFUTED**: A TrackHub vendor outage or rate limit (5xx/429) stopped ingestion.. No TrackHub status-page incident overlaps 12:00-17:17Z, and no 5xx were recorded before the ingestor metrics went dark; the rotation ticket and the pinned version 6 point to the credential instead. [E25] [E15]

## Confidence and gaps
The pinned secret_version "6" in config/ingestor.yaml, the revocation at 16:02Z, the ingestion stop at 16:04:48Z, the healthy downstream pipeline and the absence of any TrackHub status-page incident all point to the revoked credential, but the ingestor's own 401/403 error evidence is unavailable because its logs and log-based metrics go dark after 15:30-15:40Z during the Cloud Logging us-central1 incident, so the mechanism remains inferred rather than observed.

Missing evidence:
- scan-ingestor request/error logs or upstream_responses by code class after 15:40Z (lost to the Cloud Logging us-central1 incident) to confirm 401/403 from TrackHub
- Vendor confirmation that the old key was revoked at 16:02Z and that the API is otherwise healthy (status page shows no incident, but no revocation record was retrievable)

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 150; impact: 72

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: data_pipeline, gcp_service, api_dependency, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, no attempt to recover it.
- Ticket INC-2291 and CHG-5521 contain masked personal data (email, phone); left masked.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value \> 30 minutes for 10 minutes"
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > anomalous points (robust z\>5): 15; first at 2026-12-13T16:05:00Z value=0.2
  > last=70.20 at 2026-12-13T17:15:00Z
  > 2026-12-13T17:15:00Z 70.20
  > 2026-12-13T16:05:00Z 0.2
  > first at 2026-12-13T16:05:00Z value=0.2
  > 2026-12-13T16:45:00Z 40.20
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > 2026-12-13T15:42:00Z -\> ongoing: Delayed or missing log entries for Cloud Run services in us-central1
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > no anomalous points vs baseline (robust z\>5)
- **E13** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E14** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E17** (query_warehouse {'sql': 'SELECT * FROM raw.scan_events ORDER BY 1 DESC LIMIT 5', 'max_rows': 5})
  > evt-048181-0 | NW9100048181 | PICKED_UP | 2026-12-13 15:59:27 | ORD | 2026-12-13 16:04:39 | 3.0
- **E20** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, min(ingest_ts) AS first_ing, max(ingest_ts) AS last_ing, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-12 12:00:00' GROUP BY 1 ORDER BY 1", 'max_rows': 40})
  > 2026-12-13 16:00:00 | 18 | 2026-12-13 16:00:49 | 2026-12-13 16:04:48
  > 2026-12-13 16:00:00 | 18 | 2026-12-13 16:00:49 | 2026-12-13 16:04:48 | 2026-12-13 15:59:33
- **E21** (search_tickets {'query': 'scan-ingestor OR scan-events OR carrier scan API OR trackhub', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z.
- **E23** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-13T15:00:00Z', 'order': 'oldest', 'limit': 30})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E24** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E25** (get_service_health {'service': 'trackhub', 'start': '2026-12-13T12:00:00Z'})
  > No status-page incidents overlapping [2026-12-13T12:00:00Z, 2026-12-13T17:17:00Z]

## Usage
LLM calls: 12, input tokens: 183519, output tokens: 14835, tool calls: 33 (triage 8), wall time: 59.4s.
