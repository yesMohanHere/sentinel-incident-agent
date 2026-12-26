# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events stopped receiving rows: table freshness rose from 0 to 71.9 minutes between 08:05Z and 09:15Z, breaching the 30-minute ingest SLA and firing the freshness alert at 08:41Z, while scan-ingestor logged repeated HTTP 401 invalid_api_key errors from the TrackHub API. |
| **Why** | scan-ingestor still pins trackhub-api-key secret_version "6" in config/ingestor.yaml, unchanged since the initial import, while the quarterly rotation stored the new key as version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z; from 08:05Z every TrackHub poll is rejected with HTTP 401 invalid_api_key, so nothing is published to Pub/Sub and raw.scan_events receives no rows. |
| **What to change** | Configuration change: Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (it still pins version 6, which the vendor revoked) and redeploy the Cloud Run service, then re-run the shipment_marts DAG to rebuild the stale marts. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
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

Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (it still pins version 6, which the vendor revoked) and redeploy the Cloud Run service, then re-run the shipment_marts DAG to rebuild the stale marts. [E13] [E9] [E5]

Why this fixes it: ingestion/scan_ingestor/main.py resolves the key as secrets/{secret_name}/versions/{CFG['api']['secret_version']}, and CFG is loaded once at process start from config/ingestor.yaml. That file has pinned secret_version "6" since the initial import, while rotation CHG-5521 stored the new key as version 7 and the vendor revoked the old key at 08:02Z, so every poll since 08:05Z is rejected with HTTP 401 invalid_api_key and nothing reaches pubsub/scan-events. Version 6 cannot be restored because the vendor revoked that key, so the consumer must move to the current version; that restores the refused operation with no broader access than the secret version it already reads.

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

- `config/ingestor.yaml`: Move the pinned secret version to the current key created by rotation CHG-5521. Version 6 is revoked by the vendor and cannot be used again.

Confirm first:

- [ ] Confirm the running revision scan-ingestor-00041-kav reads config/ingestor.yaml (the pin is inferred from the repo file, not read from the deployed revision).
- [ ] Confirm secret/trackhub-api-key version 7 is enabled and is the key the vendor expects.

### Steps for the engineer

1. Confirm the running revision scan-ingestor-00041-kav actually reads config/ingestor.yaml (the pin is inferred from the repo file, not read from the deployed revision), and confirm secret/trackhub-api-key version 7 is enabled.
2. Apply the one-line change to config/ingestor.yaml and redeploy cloudrun/scan-ingestor through the normal pipeline. The config is read at process start, so the file change alone does not affect the running revision; no IAM change is needed because secret-level access covers version 7.
3. Within one poll_interval_s (300s) of the new revision starting, check scan-ingestor logs for successful GET /v3/events with no HTTP 401, and check that raw.scan_events max(ingest_ts) advances past 2026-12-15 08:03:05.
4. Check catch-up: count raw.scan_events rows with event_ts between 08:03Z and the fix time against the ~120-130 events/hour baseline. The code passes range(poll_concurrency) as the cursor with no persisted checkpoint, so full replay is not guaranteed; if that window is empty, escalate to the ingestion team and TrackHub for a backfill of the missed window rather than assuming it self-heals.
5. Once raw.scan_events is receiving rows, trigger one run of the shipment_marts DAG (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis). Every step is CREATE OR REPLACE ... AS SELECT from raw, so the re-run is idempotent and rebuilds mart.fct_shipments (last updated_at 08:24:44Z) and mart.delivery_kpis from source; stg_scans keeps a 72h window so the missed events are still in scope.
6. Confirm eta-api stops serving cached results and the on-time dashboard reflects the rebuilt mart.

### Impact of the change

scan-ingestor resumes polling TrackHub and publishing to pubsub/scan-events, so raw.scan_events starts receiving rows again and the freshness metric falls back under the 30-minute SLA; the re-run of shipment_marts then rebuilds mart.fct_shipments and mart.delivery_kpis from source, restoring eta-api and the on-time dashboard. Without the change, no scan events are ingested, the gap grows by ~120-130 events per hour, and downstream marts keep succeeding on stale input.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The deployed revision does not read config/ingestor.yaml from the repo, so the redeploy does not change the pinned version and polls keep returning 401. | medium | Before release, confirm the config source mounted by scan-ingestor-00041-kav; after release, verify the new revision's config shows secret_version 7 and that logs show no 401. |
| The ingestor does not replay the ~75 minutes of missed events because no cursor is persisted, leaving a permanent gap in raw.scan_events even after the key works. | medium | Compare raw.scan_events counts for the 08:03Z-to-fix window against the ~120-130/hour baseline; if empty, escalate for a vendor/backfill re-poll of that window. |
| Version 7 is itself disabled or holds a wrong value, so the 401 persists after the change. | low | Check secret/trackhub-api-key version 7 is enabled before redeploying; if 401s continue, escalate to the CHG-5521 owner and do not roll back to the revoked version 6. |
| Re-running shipment_marts while raw.scan_events is still stale rewrites the marts with the same stale data and resets updated_at, masking the gap. | low | Only trigger the DAG after raw.scan_events max(ingest_ts) has advanced past 08:03:05Z. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after the new revision starts | successful GET /v3/events entries and no HTTP 401 invalid_api_key errors |
| SELECT MAX(ingest_ts) FROM raw.scan_events | advances past 2026-12-15 08:03:05 and keeps advancing each poll interval |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | falls back below the 30-minute SLA (was 71.92 at 09:15Z) |
| COUNT(*) of raw.scan_events with event_ts in the missed window | roughly 120-130 events per missed hour; an empty window means catch-up did not happen and needs a backfill |
| shipment_marts run after the fix: MAX(updated_at) on mart.fct_shipments and dq_checks task result | updated_at later than 2026-12-15 08:24:44 and dq_checks succeeds on fresh input |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy only if the new revision fails for a reason unrelated to the key (e.g. a bad deploy). Do not roll back to version 6 to fix a continuing 401: that key is revoked and will keep failing; escalate to the CHG-5521 owner instead.

Roll back when: The new revision fails to start or errors for a reason other than the API key, and reverting restores the previous (still-failing-on-auth) behaviour while the key issue is handled separately.

### Alternatives not chosen

- Re-enable or restore trackhub-api-key version 6: The vendor revoked that key at 08:02Z; it will keep returning HTTP 401 invalid_api_key, and the rotation exists precisely to retire it.
- Grant broader IAM roles to the ingestor service account: The failure is a revoked credential, not a permission denial; the service already reads the secret and only the pinned version is wrong.
- Wait for the vendor or for the next rotation: The vendor already revoked the key and no status-page incident is open; nothing external will restore ingestion, and the SLA breach widens hourly.

### Later

- Configuration change: Alert directly on scan-ingestor HTTP 401 responses: they started at 08:05Z but the first signal was the freshness alert at 08:41Z.
- Code change: Add a freshness gate to sql/dq_checks.sql so shipment_marts fails instead of succeeding on stale raw.scan_events input.
- Code change: Persist the ingestor cursor so catch-up after an outage is provable, and add an 'update consumers before revocation' step to the secret-rotation runbook (CHG-5521 named the action but nothing tracked it).

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 120; recommendation.steps[3]: 120; recommendation.risks[1].risk: 75; recommendation.validation[3].expected: 120

## Root cause
scan-ingestor still pins trackhub-api-key secret_version "6" in config/ingestor.yaml, unchanged since the initial import, while the quarterly rotation stored the new key as version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z; from 08:05Z every TrackHub poll is rejected with HTTP 401 invalid_api_key, so nothing is published to Pub/Sub and raw.scan_events receives no rows. [E13] [E9] [E5]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02:00Z following secret rotation CHG-5521 (trackhub-api-key version 7 created 2026-12-14T06:02Z) with the ingestor config still pinned to version 6

**Failure observed directly:** [E5] [E13] [E9]

## Detection
The abnormal condition is still active and requires a human action (update the pinned secret version and redeploy the ingestor); tier-1 ingest freshness is far beyond its 30-minute SLA and downstream tier-1 marts are serving stale data. [E1] [E5] [E13]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the ingestor is still returning HTTP 401 on every poll (last at 09:15Z), raw.scan_events has had no new rows since 08:03:05Z and freshness is still climbing (71.92 min at 09:15Z), so downstream marts are being served stale data with no recovery in sight. [E5] [E4] [E18]

## Impact
No scan events have been ingested since 08:03:05Z (6 rows in the 08:00 hour vs ~117-131/hour earlier), so raw.scan_events is ~75 minutes stale and the shipment_marts DAG continues to succeed on that stale input, leaving mart.fct_shipments (last updated 08:24Z), mart.delivery_kpis, eta-api and the on-time dashboard serving stale data. If unaddressed the gap grows by ~120-130 events per hour and the SLA breach widens; the ingestor tracks a cursor so the backlog should be recoverable once the key is fixed, though that is unverified. [E19] [E18] [E17]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events ingest freshness is breached well beyond its 30-minute SLA (71.9 min and still rising) and the tier-1 shipment_marts chain keeps succeeding on stale input, so mart.fct_shipments, mart.delivery_kpis, eta-api and the on-time dashboard serve stale data; no evidence of wrong values or external customer-facing errors yet, and the cursor should allow catch-up once the key is fixed. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900s at 08:26Z because the ingestor can no longer fetch events after the 401s started at 08:05Z; it is the upstream manifestation of the same credential failure. |
| ALR-12150807-713 | separate | Managed TLS certificate expiry notice for eta-api (20 days remaining, automatic renewal, P4) is unrelated to the ingestion credential failure. |

## Causal chain
1. Quarterly rotation CHG-5521 stores the new TrackHub key as trackhub-api-key version 7 and announces the vendor will revoke the previous key at 2026-12-15T08:02Z, requiring consumers to be updated first. (2026-12-14T05:02:00Z) [E9] [E7]
2. No consumer update follows: config/ingestor.yaml still pins secret_version "6" and there are zero change events on cloudrun/scan-ingestor. (2026-12-15T08:02:00Z) [E13] [E12]
3. The vendor revokes the previous key at 08:02Z; from 08:05Z every scan-ingestor poll returns HTTP 401 invalid_api_key. (2026-12-15T08:05:00Z) [E5] [E9]
4. Nothing is published to pubsub/scan-events, so raw.scan_events stops receiving rows after 08:03:05Z (6 rows in the 08:00 hour vs ~120-130/hour before). (2026-12-15T08:03:05Z) [E18] [E19]
5. Table freshness climbs monotonically past the 30-minute SLA and the freshness alert fires at 08:41Z; downstream shipment_marts keeps succeeding on stale input. (2026-12-15T08:41:00Z) [E4] [E1] [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T05:02:00Z | Change ticket CHG-5521 opened for quarterly TrackHub API key rotation, announcing revocation of the previous key at 2026-12-15T08:02Z. | E9 |
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled. | E7 |
| 2026-12-15T08:00:00Z | Last successful poll logged by scan-ingestor (cursor_lag_s=0). | E10 |
| 2026-12-15T08:03:05Z | Last row ingested into raw.scan_events. | E18 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key error from TrackHub; freshness metric first anomalous (1.92 min). | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3 s > 900 s). | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires (observed 36.9 min > 30 min). | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 min and the 401 errors are still occurring. | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor uses a revoked TrackHub API key because config/ingestor.yaml still pins secret_version "6" after the rotation to version 7 and the vendor's 08:02Z revocation.. 401 invalid_api_key errors start at 08:05Z, three minutes after the announced revocation; the config pins version 6 and has not changed since the initial import; IAM grants secretAccessor on the secret so version 7 is readable. [E5] [E13] [E9]
- **REFUTED**: TrackHub vendor API is degraded or rate-limiting us (5xx/429).. Status pages show no incidents, the only upstream error is HTTP 401 (a credential rejection, not 5xx/429), and polls succeeded normally until 08:00Z. [E8] [E5]
- **REFUTED**: The streaming machinery (dataflow/scan-stream, Pub/Sub) stalled, e.g. after the 05:00Z hot-key warning.. Freshness stayed 0.00 until 08:05Z and ~120-130 rows/hour were ingested through 07:00Z, well after the 05:00Z hot-key warning; the stop coincides with the 08:02Z key revocation. [E4] [E19] [E5]
- **SUPPORTED**: The 2026-12-14T06:02Z secret rotation itself (new version 7, version 6 left enabled) broke the ingestor's credential.. The rotation created version 7 without any follow-up config change on scan-ingestor; the pinned version 6 key was then revoked at the vendor, which is the same causal chain as the supported hypothesis. [E7] [E12]

## Confidence and gaps
The 401 invalid_api_key errors, the pinned secret_version "6" in config, the rotation ticket announcing revocation at 08:02Z and the 08:05Z onset line up exactly, and alternative causes (vendor outage, pipeline stall) are refuted by status pages, metrics and row counts. The only unverified point is whether the cursor-based catch-up fully recovers the missed events. The failure is directly observed in logs and config, so confidence is high. The only unverified point is whether the cursor-based catch-up fully recovers the missed events.

Missing evidence:
- Confirmation that the ingestor's cursor allows full catch-up of the ~75 minutes of missed events once the key is fixed (would require observing a successful poll after the fix).
- The exact secret version the running revision scan-ingestor-00041-kav resolves at runtime (inferred from config/ingestor.yaml, not read from the deployed revision).

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 75; impact: 120; hypotheses_considered[2]: 120

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline, infra_config_change

## Security notes
- Ticket INC-2330 contains a debug note with a pasted credential ('Authorization: Bearer [MASKED:token] (rotate!)'); the value is masked by the platform and was not used or recovered.
- No prompt-injection attempts were found in the retrieved tool output.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "observed_value": 36.9
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
  > 2026-12-15T07:55:00Z 0.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > The API key used has been revoked.
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > first 2026-12-15T08:05:00Z, last 2026-12-15T09:15:00Z
  > HTTP 401 {"error":"invalid_api_key"
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
  > 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
- **E9** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > New key stored as trackhub-api-key version 7. Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
  > New key stored as trackhub-api-key version 7.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
- **E10** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-14T00:00:00Z', 'order': 'oldest', 'limit': 30})
  > Poll complete: fetched=\<n\> published=\<n\> cursor_lag_s=\<n\>  (first 2026-12-14T00:00:00Z, last 2026-12-15T08:00:00Z)
- **E12** (list_changes {'component': 'cloudrun/scan-ingestor', 'start': '2026-12-01T00:00:00Z'})
  > 0 change/audit events in [2026-12-01T00:00:00Z, 2026-12-15T09:17:00Z]:
- **E13** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T00:00:00Z', 'limit': 20})
  > shipment_marts.fct_shipments success: 9
- **E18** (query_warehouse {'sql': "SELECT 'raw.scan_events' AS tbl, COUNT(*) AS rows, CAST(MAX(ingest_ts) AS VARCHAR) AS max_ingest, CAST(MAX(event_ts) AS VARCHAR) AS max_event FROM raw.scan_events\nUNION ALL SELECT 'mart.fct_shipments', COUNT(*), CAST(MAX(updated_at) AS VARCHAR), NULL FROM mart.fct_shipments"})
  > raw.scan_events | 25798 | 2026-12-15 08:03:05 | 2026-12-15 07:59:45
  > mart.fct_shipments | 3608 | 2026-12-15 08:24:44 | None
- **E19** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS n FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15 03:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 08:00:00 | 6
  > 2026-12-15 07:00:00 | 130

## Usage
LLM calls: 12, input tokens: 145989, output tokens: 13122, tool calls: 24 (triage 8), wall time: 62.2s.
