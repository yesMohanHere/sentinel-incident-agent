# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 70.2 minutes and crossed the 30-minute SLA threshold; no new rows have landed since 16:04:48Z, while the downstream Dataflow job and Pub/Sub subscription show no backlog, indicating the flow stopped at the ingestion edge. |
| **Why** | Inferred: the TrackHub API key rotation (CHG-5521) revoked the old key at 16:02Z, but scan-ingestor's runtime config still pins secret_version "6" and the code reads that pinned version from Secret Manager, so the ingestor's upstream calls are probably being refused and it has stopped publishing; the ingestor's own logs and log-based metrics are also missing, consistent with the ongoing Cloud Logging degradation in us-central1. |
| **What to change** | Configuration change: Point scan-ingestor at the current TrackHub API key by changing secret_version from "6" to "7" in config/ingestor.yaml, then redeploy/restart the Cloud Run service so the new revision loads it, and re-run the shipment marts for the gap. **(PROPOSED, NOT APPLIED)** |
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

Point scan-ingestor at the current TrackHub API key by changing secret_version from "6" to "7" in config/ingestor.yaml, then redeploy/restart the Cloud Run service so the new revision loads it, and re-run the shipment marts for the gap. [E22] [E23] [E18]

Why this fixes it: The ingestor builds its Secret Manager resource name from the pinned secret_version in config/ingestor.yaml at process start, so it keeps authenticating with version 6, which the vendor revoked at 16:02Z under CHG-5521. Version 7 already exists and is enabled, so moving the pin to 7 restores the credential the refused upstream calls need, without re-enabling or restoring the revoked key and without widening any access. The stall is at the ingestion edge (Pub/Sub and Dataflow are idle, no vendor outage), so the pin is the root cause rather than a symptom.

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

- `config/ingestor.yaml`: Move the pinned secret version to the current, enabled TrackHub API key version created by CHG-5521; the ingestor reads this value at startup to build the Secret Manager resource name.

Confirm first:

- [ ] Confirm how config/ingestor.yaml is delivered to the Cloud Run service (baked into the image vs mounted, and the value of INGESTOR_CONFIG), since no deploy event for scan-ingestor appears in the audit trail.
- [ ] Confirm the scan-ingestor service account can read version 7 of trackhub-api-key (check terraform/iam.tf for a version-scoped secretAccessor binding).
- [ ] Confirm the upstream refusal is 401/403 rather than 429 or 5xx, from ingestor_upstream_responses{code_class=4xx} once logging recovers or from one controlled call with the version 7 key.
- [ ] Confirm the current scan-ingestor revision is running rather than crash-looping, since an unhandled raise_for_status() would exit the poll loop.

### Steps for the engineer

1. Confirm how config/ingestor.yaml reaches the service (baked into the image vs mounted, and whether INGESTOR_CONFIG points elsewhere) and that the scan-ingestor service account can read version 7 of trackhub-api-key (check terraform/iam.tf around secret_id = "trackhub-api-key" for a version-scoped binding).
2. Confirm the refusal is really 401/403 rather than 429 or 5xx: read ingestor_upstream_responses{code_class=4xx} once Cloud Logging recovers, or make one controlled call to /v3/events with the version 7 key without printing it. If the code class is 429 or 5xx, stop and do not apply this change.
3. Edit config/ingestor.yaml: secret_version "6" -> "7".
4. Rebuild the image if the config is baked in, then deploy a new scan-ingestor revision (or restart the service if the config is mounted) so the process re-reads the file; confirm the new revision is healthy and not crash-looping.
5. Verify raw.scan_events max(ingest_ts) advances past 2026-12-13 16:04:48 and ingestor_cursor_lag_seconds returns to 0; confirm the 16:04Z-to-now window is replayed by the cursor, and if the vendor API does not replay that far back, request an export from TrackHub for the gap instead of hand-editing rows.
6. Once the replayed rows have drained through dataflow/scan-stream, re-run composer/shipment_marts for the affected hours in dependency order: stg_scans, fct_shipments, agg_delivery_kpis, publish_kpis, so mart.fct_shipments, mart.delivery_kpis, the ETA API and the on-time dashboard pick up the backfilled scans.

### Impact of the change

Restores carrier scan ingestion so raw.scan_events stops aging past its 30-minute SLA and the downstream marts, ETA API and on-time dashboard receive current data. Without it the gap keeps growing and every downstream consumer stays stale.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The config edit has no effect because the file is baked into the image or INGESTOR_CONFIG points to another path, so the service keeps using version 6. | medium | Confirm the delivery mechanism before release and check the new revision's startup config; verify raw.scan_events max(ingest_ts) actually advances after deploy. |
| The service account's secretAccessor binding is scoped to version 6, so reading version 7 fails with a permission error. | medium | Check terraform/iam.tf for a version-scoped binding before deploying; if present, grant accessor on version 7 only. |
| The real failure is not a credential refusal (e.g. 429 rate limit or a vendor 5xx), so the change does not restore publishing. | low | Confirm the 4xx code class from ingestor_upstream_responses or a controlled call before applying; the TrackHub status page shows no outage in the window. |
| The ingestor process is crash-looping because raise_for_status() propagates out of the poll loop, so a config change alone does not bring it back. | medium | Check the current revision's health and restart count before and after deploy; a new revision with the corrected pin should start cleanly. |

### How to validate it

| Check | Expected |
|---|---|
| query_warehouse: SELECT max(ingest_ts) FROM raw.scan_events | max(ingest_ts) advances beyond 2026-12-13 16:04:48 after the new revision starts |
| get_metric ingestor_events_published on cloudrun/scan-ingestor | series resumes near its baseline of about 12 per 5 minutes once Cloud Logging recovers |
| get_metric custom.googleapis.com/table/freshness_minutes on bq/raw.scan_events | freshness falls back under the 30-minute SLA |
| get_metric ingestor_cursor_lag_seconds on cloudrun/scan-ingestor | returns to 0, showing the cursor caught up over the gap |
| Re-run of composer/shipment_marts for the affected hours | stg_scans, fct_shipments, agg_delivery_kpis and publish_kpis complete with no failed tasks and mart rows cover the gap window |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the previous revision. Do not re-enable or restore the revoked version 6 key as a fix; if the flow does not resume with version 7, roll back the config change to stop churn and escalate to the CHG-5521 owners.

Roll back when: raw.scan_events max(ingest_ts) still does not advance and ingestor_upstream_responses shows no successful 2xx calls after the new revision is healthy, or the new revision fails to start or reports permission errors reading version 7.

### Alternatives not chosen

- Grant the service account access to version 6 or re-enable the old key: Version 6 was revoked by the vendor on purpose under CHG-5521; restoring a revoked credential does not fix the refusal and undoes a security rotation.
- Wait for the Cloud Logging degradation to clear before acting: Logging being degraded only hides the 401 evidence; it does not cause the stall, and waiting lets the freshness gap and downstream staleness keep growing.
- Add retries or raise the freshness threshold: Retries cannot make a revoked key authenticate and a higher threshold would only mask wrong, stale data.

### Later

- Code change: Wrap run_once in exception handling with retry/alerting so a 401 ends a poll rather than killing the while True loop, and surface the failure as a metric.
- Configuration change: Alert on absence of the ingestor_events_published series (missing points, not just a drop to zero), since this outage was invisible while log-based metrics were suppressed.
- Escalate: Have the owners of CHG-5521 record the consumer update and clean the bearer token left in the INC-2330 debug note; confirm nothing else still authenticates with the revoked version 6 key.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

## Root cause
Inferred: the TrackHub API key rotation (CHG-5521) revoked the old key at 16:02Z, but scan-ingestor's runtime config still pins secret_version "6" and the code reads that pinned version from Secret Manager, so the ingestor's upstream calls are probably being refused and it has stopped publishing; the ingestor's own logs and log-based metrics are also missing, consistent with the ongoing Cloud Logging degradation in us-central1. [E18] [E23] [E26]

**Trigger:** TrackHub API key rotation CHG-5521: vendor revocation of the previous key at 2026-12-13T16:02:00Z while config/ingestor.yaml pins secret_version "6"

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness breach is not a blip: the last row in the tier-1 table is from 16:04:48Z, the ingestor's own telemetry is silent after 15:40Z, and nothing has recovered. The likely trigger is the vendor revocation of the old TrackHub API key at 16:02Z while config/ingestor.yaml still pins secret_version "6". [E18] [E22] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. raw.scan_events has received no new rows since 16:04:48Z and freshness is still climbing (70.2 min at 17:15Z), so the tier-1 table remains stale beyond its 30-minute SLA and nothing has recovered by the investigation clock. [E4] [E17] [E3]

## Impact
No carrier scan events have been ingested since 16:04:48Z, so raw.scan_events is stale and downstream tier-1 marts, the ETA API and the on-time dashboard are being fed stale data; if unaddressed the gap grows until the ingestor is pointed at the new key version. [E17] [E3] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is stale beyond its 30-minute SLA and the stall is ongoing, putting the tier-1 marts (fct_shipments, delivery_kpis), eta-api and the on-time dashboard at risk of serving stale data; no evidence yet of wrong data or broad customer-facing outage. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days out, auto-renewing, P4) is unrelated to the scan ingestion stall. |

## Causal chain
1. TrackHub API key rotation CHG-5521 schedules revocation of the previous key at 16:02Z and asks the ingestion team to move consumers to version 7. (2026-12-12T13:02:00Z) [E18]
2. config/ingestor.yaml still pins secret_version "6" and the ingestor code reads that pinned version from Secret Manager, so it keeps authenticating with the key that is revoked at 16:02Z. (2026-12-13T16:02:00Z) [E22] [E23]
3. scan-ingestor stops publishing: its last visible published-events point is 15:40Z and its last visible log entry is 15:30Z, while the last row lands in raw.scan_events at 16:04:48Z. (2026-12-13T16:04:48Z) [E12] [E17]
4. With no new messages, Pub/Sub and Dataflow drain and stay idle (no undelivered messages, normal system lag), so the stall is at the ingestion edge, not in the pipeline. (2026-12-13T17:15:00Z) [E16] [E15]
5. raw.scan_events freshness climbs past the 30-minute SLA and the alert fires. (2026-12-13T16:41:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T13:02:00Z | Change ticket CHG-5521 opened for quarterly TrackHub API key rotation; vendor will revoke the old key at 16:02Z on 12-13. | E18 |
| 2026-12-12T14:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled. | E7 |
| 2026-12-13T15:30:00Z | Last scan-ingestor log entry visible (Poll complete, fetched=18 published=18). | E10 |
| 2026-12-13T15:40:00Z | Last visible ingestor_events_published metric point; no data afterwards. | E12 |
| 2026-12-13T15:42:00Z | Google Cloud reports ongoing Cloud Logging degradation for Cloud Run in us-central1 (missing log entries and log-based metrics). | E8 |
| 2026-12-13T16:02:00Z | Vendor revokes the previous TrackHub API key (version 6) per CHG-5521. | E18 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events; no rows since. | E17 |
| 2026-12-13T16:41:00Z | Freshness alert ALR-12131640-202 fires (observed 35.2 min). | E1 |

## Hypotheses considered
- **SUPPORTED**: Credential/rotation failure: the TrackHub key revocation at 16:02Z broke scan-ingestor because config/ingestor.yaml still pins secret_version "6".. The revocation time matches the last ingested row (16:04:48Z) and the ingestor's silence; the code reads the pinned secret version from Secret Manager, the runbook maps 401/403 to that pin, and the config still pins version 6. Direct 401 evidence is missing because the ingestor's log-based metrics stop at 15:40Z during the Cloud Logging degradation. [E18] [E23] [E26]
- **REFUTED**: Dataflow/Pub/Sub pipeline machinery stalled.. Pub/Sub has zero undelivered messages and Dataflow system lag stays at baseline through 17:15Z, so the pipeline is idle rather than backed up; the stop is upstream at the ingestor. [E16] [E15]
- **REFUTED**: TrackHub vendor outage or rate limiting.. No vendor status-page incident overlaps the window, and the ingestor's 4xx/5xx upstream response metrics were flat at zero before they went missing; the only vendor event is the announced key revocation. [E19] [E13]
- **INCONCLUSIVE**: GCP platform event (Cloud Logging degradation in us-central1) caused the ingestion stop.. The degradation explains the missing ingestor logs and log-based metrics after 15:40Z, but it is a logging-only notice and does not by itself explain why no rows reached BigQuery; it is treated as a telemetry confounder, not the root cause. [E8] [E17]

## Confidence and gaps
Timing (revocation 16:02Z vs last row 16:04:48Z), the pinned secret_version "6" in config, the code reading that pinned version, the runbook mapping 401/403 to that pin and the idle downstream pipeline all point to the revoked key; but the ingestor's own 4xx/401 evidence is missing because its log-based metrics stop at 15:40Z during the Cloud Logging degradation, so the mechanism is inferred rather than observed.

Missing evidence:
- scan-ingestor application logs and upstream_responses 4xx/401 metric points after 15:40Z (lost to the Cloud Logging degradation in us-central1) to confirm the refusal directly
- Cloud Run request/error metrics for scan-ingestor after 16:02Z to show failed invocations
- Confirmation of whether the ingestor deployment reads secret_version from config/ingestor.yaml at runtime or from an env var

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: data_pipeline, api_dependency, auth_permissions_connectivity, gcp_service, infra_config_change

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, no action taken.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
  > - composer/shipment_marts (tier 1, composer_dag)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > 2026-12-13T17:15:00Z 70.20
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E10** (search_logs {'component': 'scan-ingestor', 'start': 'now-6h', 'order': 'oldest', 'limit': 30})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': 'now-6h'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E13** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': 'now-6h'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': 'now-6h'})
  > last=8.46 at 2026-12-13T17:15:00Z
- **E16** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': 'now-6h'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E17** (query_warehouse {'sql': "SELECT max(ingest_ts) AS max_ingest, max(event_ts) AS max_event, count(*) AS n FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-13 12:00:00'"})
  > 2026-12-13 16:04:48 | 2026-12-13 15:59:33 | 644
- **E18** (search_tickets {'query': 'scan-ingestor OR trackhub OR vendor OR carrier API', 'limit': 15})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
- **E19** (get_service_health {'service': 'trackhub', 'start': 'now-12h'})
  > No status-page incidents overlapping [2026-12-13T05:17:00Z, 2026-12-13T17:17:00Z]
- **E22** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E23** (repo_grep {'pattern': 'secret_version|trackhub-api-key|SECRET_VERSION'})
  > name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
  > return sm.access_secret_version(name=name).payload.data.decode()
  > secret_version: "6"
- **E26** (search_tickets {'query': 'CHG-5521 OR key rotation OR revocation OR secret version', 'limit': 10})
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)

## Usage
LLM calls: 13, input tokens: 198470, output tokens: 18489, tool calls: 32 (triage 8), wall time: 77.1s.
