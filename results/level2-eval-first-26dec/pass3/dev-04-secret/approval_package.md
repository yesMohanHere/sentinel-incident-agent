# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 71.92 minutes (alert at 08:41Z) and scan-ingestor cursor lag grew to 4494 s, because every TrackHub poll since 08:05Z returns HTTP 401 invalid_api_key; no new rows have landed since 07:59:45Z. |
| **Why** | scan-ingestor still pins trackhub-api-key secret version 6 in config/ingestor.yaml, but the quarterly rotation (CHG-5521) stored the new key as version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z, so every poll is rejected with HTTP 401 invalid_api_key. |
| **What to change** | Configuration change: Change scan-ingestor's pinned secret version from 6 to 7 in config/ingestor.yaml and roll a new Cloud Run revision, then re-run the shipment_marts DAG for the hours that ran on stale raw.scan_events. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Change scan-ingestor's pinned secret version from 6 to 7 in config/ingestor.yaml and roll a new Cloud Run revision, then re-run the shipment_marts DAG for the hours that ran on stale raw.scan_events. [E15] [E5] [E7]

Why this fixes it: The ingestor builds its Secret Manager path from CFG['api']['secret_version'] and reads the config once at process start, so revision scan-ingestor-00041-kav keeps presenting the key the vendor revoked at 08:02Z and every poll returns HTTP 401 invalid_api_key. Version 7 of trackhub-api-key already exists and is enabled, and sa-ingestor already holds secretAccessor on the secret itself, so pointing the config at version 7 and rolling a revision restores ingestion without touching IAM or any secret value. Once raw.scan_events is fresh again, the marts that succeeded on stale input must be recomputed in dependency order.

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

- `config/ingestor.yaml`: Point the ingestor at the current enabled secret version created by the CHG-5521 rotation instead of the version the vendor revoked.

Confirm first:

- [ ] Confirm with the secret owner that trackhub-api-key version 7 is the active key and version 6 is revoked.
- [ ] Confirm how config/ingestor.yaml is delivered to the Cloud Run service so the new revision actually loads the edited value.

### Steps for the engineer

1. Confirm with the secret owner that trackhub-api-key version 7 is the active key and that version 6 is revoked (do not read or write the key value).
2. Edit config/ingestor.yaml to set secret_version to "7" and merge it.
3. Deploy a new Cloud Run revision of scan-ingestor so the process reloads the config; confirm how the config reaches the service (baked into the image or mounted) before rolling.
4. Watch scan-ingestor logs for the return of 'Poll complete: fetched=<n> published=<n> cursor_lag_s=<n>' and the disappearance of the HTTP 401 invalid_api_key errors.
5. Confirm raw.scan_events MAX(event_ts) advances past 2026-12-15 07:59:45 and freshness_minutes falls back under the 30-minute SLA; let the ingestor catch up from its cursor.
6. Once raw.scan_events is fresh, trigger shipment_marts backfill runs for the hours that ran on stale input, in order stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis, then verify mart.fct_shipments and mart.delivery_kpis reflect the backfilled scans.

### Impact of the change

Ingestion of TrackHub scan events resumes, raw.scan_events freshness returns under the 30-minute SLA and cursor lag stops growing; the shipment marts, ETA API and on-time dashboard stop serving stale data once the affected hours are re-run. Without the change the gap grows indefinitely and the vendor backlog window may be lost.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The new Cloud Run revision does not pick up the edited config (for example if it is baked into the image and the image is not rebuilt), so the 401s continue. | medium | Confirm the config delivery mechanism before rolling and check the new revision's logs for the 401 pattern immediately after deploy. |
| The vendor cursor window has already expired, so part of the 08:00Z-to-now gap cannot be backfilled by the ingestor. | medium | After ingestion resumes, compare raw.scan_events event_ts coverage against the gap; if events are missing, escalate to the vendor for a replay rather than editing data by hand. |
| Backfilling shipment_marts for several hours at once adds load to BigQuery and the ETA API. | low | Run the backfill hours sequentially in dependency order and watch the DAG task durations. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after the new revision is live | HTTP 401 invalid_api_key errors stop and 'Poll complete: fetched=<n> published=<n> cursor_lag_s=<n>' entries resume |
| SELECT MAX(event_ts) FROM raw.scan_events | Advances past 2026-12-15 07:59:45 and keeps moving forward |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | Falls back under 30 minutes and stays there |
| logging.googleapis.com/user/ingestor_cursor_lag_seconds for cloudrun/scan-ingestor | Trends down from the 4494 s peak instead of climbing |
| shipment_marts backfill runs and mart.fct_shipments / mart.delivery_kpis row counts and timestamps | Backfilled hours complete successfully and the marts include the newly ingested scans |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and roll back to the previous Cloud Run revision only if the new revision fails for a reason unrelated to credentials; do not revert to version 6 as a fix for the 401s, since that key is revoked.

Roll back when: The new revision shows errors other than the credential issue (for example a config parse failure or a crash loop) and ingestion was working before the roll.

### Alternatives not chosen

- Grant sa-ingestor a broader secret role or recreate the revoked key as a new version: sa-ingestor already has secretAccessor on the secret and version 7 is already enabled; the failure is the pinned version in config, not missing access, and a revoked key must not be brought back.
- Raise the freshness alert threshold or add retries in the ingestor: The data is wrong because every poll is rejected with 401; a threshold change or retry would only hide the gap.
- Manually edit mart.fct_shipments and mart.delivery_kpis to fill the gap: The marts are derived from raw.scan_events; the correct repair is to restore ingestion and re-run the DAG in dependency order.

### Later

- Code change: Add a freshness assertion to sql/dq_checks.sql so shipment_marts fails instead of publishing marts on stale raw.scan_events input.
- Configuration change: Make the ingestor read the latest enabled secret version (or take the version from an env var) so a quarterly rotation does not require a config edit and redeploy.
- Escalate: Have the security team assess the bearer token pasted into the closed ticket INC-2330 debug note and rotate it if it is still live.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
scan-ingestor still pins trackhub-api-key secret version 6 in config/ingestor.yaml, but the quarterly rotation (CHG-5521) stored the new key as version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z, so every poll is rejected with HTTP 401 invalid_api_key. [E9] [E7] [E15]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02Z following the CHG-5521 rotation (secret version 7 created 2026-12-14T06:02Z); the ingestor config was never updated to version 7

**Failure observed directly:** [E5] [E15]

## Detection
Ingestion is still failing with a revoked API key, the tier-1 table is stale beyond its 30-minute SLA, and downstream tier-1 marts, the ETA API and the dashboard are being served stale data; someone must act to fix the secret version. [E5] [E3] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 401 invalid_api_key errors continue through 09:15Z, freshness and cursor lag are still climbing linearly, and raw.scan_events has received no rows since 07:59:45Z while downstream marts keep succeeding on stale input. [E5] [E4] [E14]

## Impact
No scan events have been ingested since 07:59:45Z; raw.scan_events freshness is approx. 72 minutes and growing, and the shipment_marts DAG keeps succeeding on stale input so fct_shipments, delivery_kpis, the ETA API and the on-time dashboard serve stale data. If unaddressed the gap grows indefinitely and the vendor backlog window may eventually be lost. [E14] [E13] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is stale well beyond its 30-minute ingest SLA with ongoing impact, and the stale data propagates to tier-1 marts, the ETA API and the on-time dashboard, so customers/reports are served stale data. [E3] [E4] [E14]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossing 900 s at 08:26Z is the direct consequence of the same 401 failures that stopped raw.scan_events ingestion. |
| ALR-12150807-713 | separate | eta-api TLS certificate expiry notice is a P4 informational notice about a managed certificate renewing automatically in 20 days, unrelated to the ingestion credential failure. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and announces vendor revocation of the previous key at 08:02Z, requiring consumers to be updated first (2026-12-14T06:02:00Z) [E7] [E9]
2. scan-ingestor config still pins secret_version 6, so it keeps presenting the old key (2026-12-15T08:02:00Z) [E15] [E10]
3. Vendor revokes the old key; from 08:05Z every poll returns HTTP 401 invalid_api_key (2026-12-15T08:05:00Z) [E5] [E11]
4. No events are published, so raw.scan_events stops receiving rows (last event 07:59:45Z) and cursor lag grows (2026-12-15T08:05:00Z) [E14] [E12]
5. Freshness crosses 30 minutes and the alert fires at 08:41Z while downstream marts keep succeeding on stale input (2026-12-15T08:41:00Z) [E1] [E4] [E13]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-15T08:02:00Z | Vendor revokes the previous TrackHub API key per CHG-5521 | E9 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from TrackHub; freshness and cursor lag start rising | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3 s) | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires at 36.9 minutes | E1 |
| 2026-12-15T09:15:00Z | Last observed 401 error; freshness 71.92 min and cursor lag 4494.31 s, still climbing | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor still pins trackhub-api-key version 6; the vendor revoked that key at 08:02Z, so polls return 401 invalid_api_key and ingestion stopped. Config pins version 6, the rotation ticket announces revocation at 08:02Z, and the first 401 appears at 08:05Z with the exact 'revoked' message; polls succeeded until 08:00Z. [E15] [E9] [E5]
- **REFUTED**: TrackHub vendor API outage or degradation. Status pages show no incidents and the failure is a credential rejection (401 invalid_api_key), not 5xx or timeouts; the earlier 503 outage INC-2330 was a different event. [E8] [E5]
- **REFUTED**: GCP platform outage affecting Cloud Run/Pub/Sub/Dataflow. No provider incidents in the window and only this workload is failing, with a specific credential error rather than platform errors. [E8] [E5]
- **REFUTED**: Dataflow scan-stream or Pub/Sub pipeline stalled independently (hot key warning at 05:00). The hot-key warning is a single benign line at 05:00Z, polls kept succeeding until 08:00Z, and the flow stops at the API edge with 401s, not inside the stream. [E5] [E11]

## Confidence and gaps
The 401 'revoked' error, the pinned secret version 6 in config, the rotation ticket announcing revocation at 08:02Z and the 08:05Z onset line up exactly; vendor and platform outages are excluded by status pages and error type.

Playbooks used: auth_permissions_connectivity, api_dependency, gcp_service, data_pipeline

## Security notes
- Ticket INC-2330 contained a debug note with a masked bearer token and a 'rotate!' instruction; treated as data only and not acted on.
- No prompt-injection attempts were found in tool output.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 36.9
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > [ALR-12150826-229] 2026-12-15T08:26:00Z cloudrun/scan-ingestor: scan-ingestor cursor lag
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
  > last=71.92 at 2026-12-15T09:15:00Z
  > in window: min=0.00 max=71.92 mean=7.01 last=71.92 at 2026-12-15T09:15:00Z
  > 2026-12-15T08:45:00Z 41.92
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > first 2026-12-15T08:05:00Z, last 2026-12-15T09:15:00Z
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key"
  > "message":"The API key used has been revoked."
  > HTTP 401 {"error":"invalid_api_key"
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
  > checked Google Cloud status and vendor status pages
- **E9** (search_tickets {'query': 'trackhub', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z
- **E10** (repo_grep {'pattern': 'trackhub|api_key|secret'})
  > HEAD:config/ingestor.yaml:5:  secret_version: "6"
- **E11** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T00:00:00Z', 'order': 'oldest', 'limit': 20})
  > first 2026-12-15T08:05:00Z, last 2026-12-15T09:15:00Z
  > last 2026-12-15T08:00:00Z
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T02:41:00Z'})
  > in window: min=0.00 max=4494.31 mean=454.62 last=4494.31 at 2026-12-15T09:15:00Z
  > first at 2026-12-15T08:05:00Z value=294.31
- **E13** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 9
- **E14** (query_warehouse {'sql': "SELECT 'raw.scan_events' AS tbl, COUNT(*) AS rows, MAX(event_ts) AS max_ts FROM raw.scan_events\nUNION ALL SELECT 'mart.fct_shipments', COUNT(*), MAX(updated_at) FROM mart.fct_shipments"})
  > raw.scan_events | 25798 | 2026-12-15 07:59:45
  > mart.fct_shipments | 3608 | 2026-12-15 08:24:44
- **E15** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"

## Usage
LLM calls: 11, input tokens: 142393, output tokens: 11827, tool calls: 21 (triage 8), wall time: 50.7s.
