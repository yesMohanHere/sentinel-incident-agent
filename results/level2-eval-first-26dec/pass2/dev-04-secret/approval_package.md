# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from 0 to 71.9 minutes between 08:05Z and 09:15Z and the alert fired at 08:41Z; scan-ingestor cursor lag grew in parallel to 4494 s, with repeated HTTP 401 invalid_api_key errors from the TrackHub API and no new rows in the table after the 07:00 hour. |
| **Why** | scan-ingestor is pinned to secret version 6 of trackhub-api-key in config/ingestor.yaml, which was never updated after the 2026-12-14 rotation created version 7; the vendor revoked the previous key at 08:02Z as announced in CHG-5521, so every poll from 08:05Z is rejected with HTTP 401 invalid_api_key and ingestion stopped. |
| **What to change** | Configuration change: Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (it is still pinned to the revoked version 6) and deploy a new Cloud Run revision, then re-run shipment_marts once the backlog has drained. **(PROPOSED, NOT APPLIED)** |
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

Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (it is still pinned to the revoked version 6) and deploy a new Cloud Run revision, then re-run shipment_marts once the backlog has drained. [E12] [E9] [E10]

Why this fixes it: The ingestor builds its Secret Manager path from CFG['api']['secret_version'], which is still "6"; the 2026-12-14 rotation created and enabled version 7 and the vendor revoked the old key at 08:02Z, so every poll since 08:05Z is rejected with HTTP 401 invalid_api_key. Moving the pin to the current version restores the credential the service already has access to (sa-ingestor holds secretAccessor on the secret itself, not a version), so polling resumes and the preserved cursor lets the ingestor catch up. The stale marts are a consequence of the missing rows, not a separate fault.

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

- `config/ingestor.yaml`: Move the pinned secret version from the revoked version 6 to the current version 7 created by the 2026-12-14 rotation. No other setting changes.

Confirm first:

- [ ] Confirm version 7 of trackhub-api-key is enabled and is the version the vendor activated for the new key.
- [ ] Confirm the Cloud Run deploy pipeline for scan-ingestor ships config/ingestor.yaml with the revision.

### Steps for the engineer

1. Review the one-line change to config/ingestor.yaml and confirm version 7 of trackhub-api-key is the enabled current version (do not read or copy the key value).
2. Deploy a new Cloud Run revision of scan-ingestor carrying the updated config/ingestor.yaml; the running revision scan-ingestor-00041-kav reads the file at start-up and will not pick it up otherwise.
3. Watch scan-ingestor logs for the next poll cycles: the HTTP 401 invalid_api_key entries should stop and no new 401/403 should appear.
4. Let the ingestor drain its backlog from the preserved cursor (cursor lag was 4494.31 s at 09:15Z, so expect roughly an hour of catch-up at the 300 s poll interval) and confirm raw.scan_events freshness returns under 30 minutes.
5. Once freshness is back to baseline, trigger one run of the shipment_marts DAG (stg_scans, fct_shipments, agg_delivery_kpis, dq_checks, publish_kpis) so mart.fct_shipments, mart.delivery_kpis, the ETA API and the on-time dashboard are rebuilt from the recovered raw.scan_events; the 08:15Z and 09:15Z runs succeeded on stale input.
6. Check raw.scan_events for a gap between 08:05Z and recovery; if the vendor feed does not retain that window, escalate to TrackHub for a backfill rather than editing data by hand.

### Impact of the change

Restores carrier scan ingestion so raw.scan_events stops aging past its 30-minute SLA and the hourly marts, ETA API and on-time dashboard stop serving stale shipment status. Until this lands, the gap widens every 5 minutes and the SLA breach continues.

Components touched: `cloudrun/scan-ingestor`, `secret/trackhub-api-key`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The new Cloud Run revision is deployed without the updated config/ingestor.yaml, so the service keeps using version 6 and the 401s continue. | medium | Confirm the deployed revision's config contains secret_version "7" before declaring the change done, and check the first poll after deploy for absence of 401. |
| Version 7 is not yet active or was also revoked on the vendor side, so the new revision still gets 401/403. | low | If 401/403 persists with version 7, stop and escalate to the vendor/security team; do not revert to version 6. |
| The vendor /v3/events feed does not retain the full 08:05Z-to-recovery window, leaving a permanent gap in raw.scan_events. | medium | After catch-up, compare hourly row counts in raw.scan_events against the 07:00 hour baseline and escalate to TrackHub for a backfill if hours are missing. |
| shipment_marts is re-run before the backlog has drained, so the marts are rebuilt from still-incomplete raw.scan_events. | medium | Wait until table/freshness_minutes for raw.scan_events is back under 30 and cursor lag is near 0 before triggering the DAG run. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after the new revision starts | No new HTTP 401 invalid_api_key entries; polls succeed. |
| logging.googleapis.com/user/ingestor_cursor_lag_seconds for cloudrun/scan-ingestor | Falls from 4494.31 s toward 0 as the backlog drains. |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | Returns below 30 minutes and stays at baseline. |
| Hourly row counts in raw.scan_events for the 08:00 and 09:00 hours | Rows present for the outage window, comparable to the 07:00 hour count of 124. |
| shipment_marts DAG run after catch-up | All tasks succeed, dq_checks passes, and mart.fct_shipments.updated_at is after the re-run. |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the previous Cloud Run revision; note this will not restore ingestion because version 6 is revoked, so rollback is only for containing an unexpected side effect of the new revision.

Roll back when: The new revision produces errors other than the expected 401/403 (for example crashes, publish failures or duplicate events in raw.scan_events) that were not present on revision scan-ingestor-00041-kav.

### Alternatives not chosen

- Grant sa-ingestor a broader secret role or create a new secret: sa-ingestor already has roles/secretmanager.secretAccessor on trackhub-api-key, which covers version 7; the failure is the pinned version, not missing access.
- Re-enable or restore secret version 6: Version 6 was revoked by the vendor at 08:02Z; it cannot authenticate and bringing back a revoked credential is not a fix.
- Manually backfill raw.scan_events rows for the outage window: The cursor is preserved and the ingestor can catch up on its own once the key works; manual row edits would duplicate or conflict with the replayed events.

### Later

- Configuration change: Add a check that alerts when a consumer's pinned secret version falls behind the latest enabled version, and make the rotation change ticket require consumer updates before the vendor revocation date.
- Code change: Decide whether scan-ingestor should read the latest secret version alias or whether the rotation job should open a change against config/ingestor.yaml, so a rotation cannot leave a consumer pinned to a revoked version.
- Permission change: Security: the closed ticket INC-2330 contains a bearer token in a debug note; have that token rotated if it is still valid.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
scan-ingestor is pinned to secret version 6 of trackhub-api-key in config/ingestor.yaml, which was never updated after the 2026-12-14 rotation created version 7; the vendor revoked the previous key at 08:02Z as announced in CHG-5521, so every poll from 08:05Z is rejected with HTTP 401 invalid_api_key and ingestion stopped. [E12] [E10] [E7]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02Z (CHG-5521), combined with the 2026-12-14T06:02Z secret rotation that created version 7 while the service stayed pinned to version 6

**Failure observed directly:** [E9] [E12] [E10]

## Detection
Ingestion from the carrier API has been failing with a revoked API key since 08:05Z, the tier-1 table raw.scan_events is stale well beyond its 30-minute SLA, and recovery requires someone to repoint the service to the new secret version. [E9] [E3] [E10]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 401s continue through the last visible log entry at 09:15Z, freshness is still climbing (71.92 min at 09:15Z) and no rows have landed in raw.scan_events since the 07:00 hour, so downstream marts and consumers are still being served stale data. [E4] [E9] [E14]

## Impact
No carrier scan events have been ingested since the 07:00 hour; raw.scan_events is stale by 71.9 minutes and growing, and shipment_marts tasks keep succeeding on that stale input, so fct_shipments, delivery_kpis, the ETA API and the on-time dashboard serve stale shipment status. The cursor is preserved so catch-up should be possible once the credential is fixed, but the SLA is breached and the gap widens every 5 minutes until then. [E14] [E15] [E16]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: A tier-1 table with a 30-minute ingest SLA has been stale for over 70 minutes with impact ongoing, and the stale data propagates to tier-1 marts, the ETA API and the on-time dashboard that customers and reports read. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed its threshold at 08:26Z, 15 minutes after the first 401; the lag series starts at 08:05Z and grows linearly with the failed polls, so it is the same ingestion stall. |
| ALR-12150807-713 | separate | eta-api managed certificate expiry notice 20 days out with automatic renewal; unrelated to the ingestion credential and no mechanism links it to the 401s. |

## Causal chain
1. The 2026-12-14 rotation created trackhub-api-key version 7 and left version 6 enabled, while scan-ingestor's config still pins secret_version 6. (2026-12-14T06:02:00Z) [E7] [E12]
2. CHG-5521 announced the vendor would revoke the previous key at 08:02Z and required consumers to be updated to version 7 first; that update was not made. (2026-12-15T08:02:00Z) [E10] [E10]
3. From 08:05Z every scan-ingestor poll to the TrackHub API returns HTTP 401 invalid_api_key (key revoked), so no scan events are published to Pub/Sub. (2026-12-15T08:05:00Z) [E9] [E9]
4. Ingestor cursor lag starts growing at 08:05Z and raw.scan_events freshness climbs linearly, with no rows after the 07:00 hour. (2026-12-15T08:05:00Z) [E16] [E4] [E14]
5. Freshness exceeds 30 minutes for 10 minutes and the P1 alert fires; downstream shipment_marts tasks keep succeeding on stale input. (2026-12-15T08:41:00Z) [E1] [E15]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-15T08:02:00Z | Announced vendor revocation time for the previous TrackHub API key (CHG-5521) | E10 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from scan-ingestor; freshness and cursor lag begin to rise | E9 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3 s) | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires at 36.9 minutes | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 minutes and cursor lag 4494.31 s; 401s still repeating | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor is pinned to a revoked TrackHub API key (secret version 6) after the rotation to version 7, causing 401s and stopping ingestion. Config pins secret_version 6, the rotation created version 7, CHG-5521 announced revocation at 08:02Z, and the 401 invalid_api_key errors begin at 08:05Z with freshness and cursor lag rising from the same minute. [E12] [E9] [E10]
- **REFUTED**: TrackHub vendor outage or rate limiting stalled the ingestion edge. Status pages show no incidents, and the error is a 401 invalid_api_key rather than 429 or 5xx; the runbook maps 401/403 to credentials. [E8] [E10]
- **REFUTED**: The streaming machinery (Dataflow/PubSub) stalled independently of the ingestor. Cursor lag and freshness both start rising at 08:05Z, exactly when the 401s begin, and no pipeline task failures were recorded; the only Dataflow message is a benign 05:00 hot-key warning. [E16] [E6]
- **REFUTED**: The 06:03 eta-api deploy or the mart IAM change broke the chain. eta-api is downstream of raw.scan_events and its deploy is after the onset; shipment_marts tasks continue to succeed, so nothing in that path explains the ingestion stop. [E7] [E15]

## Confidence and gaps
The 401 invalid_api_key message, the pinned secret_version 6 in config, the rotation to version 7 and the announced 08:02Z revocation line up exactly with the 08:05Z onset of freshness and cursor-lag growth; vendor outage and pipeline failure are excluded by status pages and error codes.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 70

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline, application_code_defect

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked by the platform as [MASKED:token]) and personal contact details (masked); treated as data only and not used.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "observed_value": 36.9
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
  > first at 2026-12-15T08:05:00Z value=1.92
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T20:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T20:41:00Z, 2026-12-15T09:17:00Z]
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
  > 7 created and enabled (version 6 left enabled)
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping
- **E9** (search_logs {'component': 'scan-ingestor', 'contains': '401|invalid_api_key|revoked|secret|version', 'start': '2026-12-15T06:00:00Z', 'order': 'oldest', 'limit': 15})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > The API key used has been revoked.
- **E10** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > New key stored as trackhub-api-key version 7.
  > Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml).
- **E12** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E14** (query_warehouse {'sql': "SELECT date_trunc('hour', event_ts) AS hr, count(*) AS rows FROM raw.scan_events WHERE event_ts >= '2026-12-15T03:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 07:00:00 | 124
- **E15** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T04:00:00Z', 'limit': 15})
  > shipment_marts.fct_shipments success: 5
  > shipment_marts.dq_checks success: 5
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T06:00:00Z'})
  > last=4494.31 at 2026-12-15T09:15:00Z
  > 2026-12-15T09:15:00Z 4494.31
  > first at 2026-12-15T08:05:00Z value=294.31

## Usage
LLM calls: 12, input tokens: 149738, output tokens: 11586, tool calls: 21 (triage 8), wall time: 50.8s.
