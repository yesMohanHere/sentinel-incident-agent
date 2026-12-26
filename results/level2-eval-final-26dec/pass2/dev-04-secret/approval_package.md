# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness climbed from 0 to 71.9 minutes from 08:05Z onward and crossed the 30-minute threshold, because scan-ingestor stopped publishing new scan events; cursor lag on the ingestor rose in lockstep to 4494s. |
| **Why** | scan-ingestor still authenticates to TrackHub with Secret Manager version 6 of trackhub-api-key, which the vendor revoked at 08:02Z as announced in CHG-5521; config/ingestor.yaml pins secret_version "6" and was never updated to version 7, so every poll now returns HTTP 401 invalid_api_key and no events are published. |
| **What to change** | Configuration change: Update config/ingestor.yaml to pin secret_version "7" of trackhub-api-key (the version created by the CHG-5521 rotation) and redeploy scan-ingestor, so its polls stop returning HTTP 401 and ingestion resumes from the frozen cursor. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Update config/ingestor.yaml to pin secret_version "7" of trackhub-api-key (the version created by the CHG-5521 rotation) and redeploy scan-ingestor, so its polls stop returning HTTP 401 and ingestion resumes from the frozen cursor. [E9] [E10] [E11]

Why this fixes it: The ingestor reads the Secret Manager version named in config/ingestor.yaml (main.py builds the resource name from CFG['api']['secret_version']). Version 6 was revoked by the vendor at 08:02Z, so every poll fails with invalid_api_key and nothing is published. Pointing the config at version 7 — the version the rotation created and left enabled — restores the credential the refused call needs, without touching the revoked key or any secret value. The cursor is persisted, so the ingestor resumes from where it stopped rather than skipping the gap.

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

- `config/ingestor.yaml`: Pin the ingestor to the current, enabled version of trackhub-api-key created by the CHG-5521 rotation; version 6 was revoked by the vendor at 08:02Z.

Confirm first:

- [ ] Confirm version 7 of trackhub-api-key is the intended active key and is enabled in Secret Manager.
- [ ] Confirm no other consumer is pinned to version 6 (repo grep plus Secret Manager access audit).

### Steps for the engineer

1. Confirm with the secret owner that version 7 of trackhub-api-key is the intended active key and that no other consumer is still pinned to version 6 (grep the repo for secret_version / versions/).
2. Edit config/ingestor.yaml: secret_version "6" -> "7" and open the change for review.
3. Deploy the updated config to the scan-ingestor Cloud Run service (new revision) so the running service picks it up.
4. Watch the next poll in scan-ingestor logs: the HTTP 401 invalid_api_key errors should stop and 'Poll complete: fetched=<n> published=<n> cursor_lag_s=<n>' should resume.
5. Let the ingestor drain the backlog from its frozen cursor; confirm cursor_lag_s falls toward 0 and raw.scan_events ingest_ts rows resume.
6. Once raw.scan_events is current, re-run the shipment_marts DAG once (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so marts, dq_results, the dashboard and eta-api reflect the recovered data. Do not re-run agg_delivery_kpis more than once: it inserts a row per run keyed on CURRENT_TIMESTAMP(), so repeated runs would add duplicate kpi_hour rows for the current hour and none for the missed hours — the missed kpi_hour rows are a gap for the data-eng owner to decide on.

### Impact of the change

scan-ingestor resumes publishing scan events, so raw.scan_events ingest freshness returns under the 30-minute SLA and cursor lag drains; downstream marts, dq_results, the on-time dashboard and eta-api stop serving pre-08:00 data. Without the change, ingestion stays stopped, the gap grows ~2 rows/min, and the missed events may fall outside vendor retention.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Version 7 is not the key the vendor expects (e.g. rotation incomplete or a second key in play), so polls keep failing after the change. | low | Check the first poll after deploy; if 401 persists, revert the config and escalate to the secret owner rather than trying other versions. |
| Another consumer of trackhub-api-key is also pinned to version 6 and stays broken after this fix. | medium | Grep the repo and check Secret Manager IAM/audit for other readers of trackhub-api-key before closing the incident. |
| Re-running shipment_marts after recovery double-inserts mart.delivery_kpis rows for the current hour. | medium | Run the DAG exactly once after raw.scan_events is current; treat the missed kpi_hour rows as a documented gap for the data-eng owner. |
| The backlog replay exceeds the vendor's retention window and events are lost. | medium | Confirm retention with the vendor (follow-up) and compare raw.scan_events row counts per hour after catch-up against the normal 117-151 rows/hour. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after the new revision starts | No further 'HTTP 401 invalid_api_key' entries; 'Poll complete: fetched=<n> published=<n>' lines resume. |
| get_metric logging.googleapis.com/user/ingestor_cursor_lag_seconds on cloudrun/scan-ingestor | cursor lag falls from 4494s toward 0 over successive polls. |
| query_warehouse: hourly count(*) and max(event_ts) from raw.scan_events by ingest_ts | New rows appear for the current hour and max(event_ts) advances past 07:59:45; hourly counts return to the 117-151 range. |
| get_metric custom.googleapis.com/table/freshness_minutes on bq/raw.scan_events | Freshness drops back below the 30-minute SLA threshold. |
| shipment_marts run after recovery | stg_scans/fct_shipments/dq_checks/publish_kpis succeed and mart.fct_shipments max(updated_at) is current. |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the previous scan-ingestor revision.

Roll back when: Polls still return HTTP 401 invalid_api_key after the new revision is live, or the ingestor starts failing with a different auth/permission error.

### Alternatives not chosen

- Restore or re-enable the revoked version 6 key: The vendor revoked it on purpose as part of the rotation; bringing it back would not work and would undo a security change.
- Change main.py to always read the latest secret version: A larger change than needed to stop the outage; it belongs in follow-ups so the repair stays minimal and reviewable.
- Wait for the vendor or the rotator to fix it: The vendor has already revoked the key and the rotator only created version 7; nothing external will move the consumer, so the gap keeps growing.

### Later

- Configuration change: Make the rotation self-serving: have the ingestor read the latest enabled secret version (or have the rotator update config/ingestor.yaml as part of the rotation change) so a future CHG like CHG-5521 cannot leave a consumer pinned to a revoked key.
- Code change: Add a freshness/row-count check on raw.scan_events to the DQ suite so shipment_marts fails or flags instead of silently succeeding on stale data (currently 24/24 dq_checks succeed while the table is 70+ minutes stale).
- Escalate: Ask the TrackHub vendor for the event-retention window covering the 08:00Z-onward gap, to confirm the cursor replay will not lose events; if retention is shorter than the outage, the ingestion owner decides whether the gap must be rebuilt from another source.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.follow_ups[1].description: 70

## Root cause
scan-ingestor still authenticates to TrackHub with Secret Manager version 6 of trackhub-api-key, which the vendor revoked at 08:02Z as announced in CHG-5521; config/ingestor.yaml pins secret_version "6" and was never updated to version 7, so every poll now returns HTTP 401 invalid_api_key and no events are published. [E9] [E10] [E11]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02:00Z (announced in CHG-5521), combined with config/ingestor.yaml still pinning secret_version "6" after version 7 was created at 2026-12-14T06:02:00Z

**Failure observed directly:** [E5] [E9] [E10]

## Detection
Ingestion is stopped by a revoked API key, the tier-1 table is past its 30-minute SLA with lag still growing, and downstream marts/dashboard/eta-api are serving pre-08:00 data with no failing check to flag it; someone must act to move the ingestor to the new secret version. [E1] [E5] [E14]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The ingestor is still returning HTTP 401 on every poll at 09:15Z, cursor lag is still climbing (4494s), and raw.scan_events has received no rows since the 08:00 hour while downstream marts keep succeeding on stale data. [E5] [E15] [E16]

## Impact
No scan events have landed in raw.scan_events since the 08:00 hour (6 rows vs a normal 117-151 per hour, approx. 150 rows missing and growing at ~2 rows/min); the cursor is frozen at 4494s so nothing is being caught up. shipment_marts keeps succeeding on pre-08:00 data, so mart.fct_shipments, mart.delivery_kpis, ops.dq_results, looker/ontime-dashboard and cloudrun/eta-api serve stale KPIs with no failing check to flag it. If unaddressed the gap widens indefinitely and the missed events may fall outside the vendor's retention window. [E16] [E15] [E14]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is past its 30-minute ingest SLA (71.9 min and rising) with no recovery path without human action, and the stale data propagates to tier-1 marts, the on-time dashboard and the eta-api while every downstream task still reports success, so consumers are served wrong/stale data with ongoing impact. [E3] [E4] [E14]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900s at 08:26Z, the same onset (08:05Z) and the same mechanism: the ingestor cannot poll TrackHub with the revoked key, so its cursor freezes and lag grows linearly. |
| ALR-12150807-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewing, P4) is unrelated to ingestion credentials and has no causal link to the 401s or the freshness gap. |

## Causal chain
1. Quarterly rotation created trackhub-api-key version 7 and left version 6 enabled, with the vendor scheduled to revoke the old key at 08:02Z on 2026-12-15. (2026-12-14T06:02:00Z) [E11] [E10]
2. config/ingestor.yaml still pins secret_version "6" and the ingestor reads that pinned version, so no consumer was moved to version 7 before the revocation. (2026-12-15T08:02:00Z) [E9] [E9]
3. From 08:05Z every poll to TrackHub fails with HTTP 401 invalid_api_key (key revoked); the last successful poll was 08:00Z. (2026-12-15T08:05:00Z) [E5] [E12]
4. Nothing is published to pubsub/scan-events, so the ingestor cursor freezes and cursor lag grows linearly from 08:05Z. (2026-12-15T08:05:00Z) [E15] [E3]
5. raw.scan_events stops receiving rows (6 rows in the 08:00 hour, max event_ts 07:59:45) and ingest freshness climbs past the 30-minute SLA, firing the alert. (2026-12-15T08:41:00Z) [E16] [E4] [E1]
6. shipment_marts keeps running and succeeding on the stale table, so marts, dashboard and eta-api serve pre-08:00 data without any failing check. (2026-12-15T09:17:00Z) [E14] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E11 |
| 2026-12-14T05:02:00Z | Change ticket CHG-5521 opened for the quarterly rotation, warning the vendor revokes the old key at 08:02Z on 2026-12-15 | E10 |
| 2026-12-15T08:00:00Z | Last successful scan-ingestor poll (fetched/published, cursor_lag_s=0) | E12 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from TrackHub; freshness and cursor lag begin climbing | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3s > 900s) | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires at 36.9 minutes | E1 |
| 2026-12-15T09:15:00Z | Last observed 401 and metric point: freshness 71.92 min, cursor lag 4494.31s | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor is pinned to Secret Manager version 6 of trackhub-api-key, which the vendor revoked at 08:02Z as announced in CHG-5521, so every poll returns HTTP 401 and no rows reach raw.scan_events.. The 401 invalid_api_key errors start at 08:05Z, config/ingestor.yaml at HEAD still pins secret_version "6", the audit trail shows version 7 created with version 6 left enabled, and CHG-5521 announced the revocation for 08:02Z. [E5] [E9] [E10]
- **REFUTED**: TrackHub vendor API is degraded or rate-limiting us (429/5xx/timeouts), stalling ingestion at the edge.. The failures are HTTP 401 credential errors, not 429 or 5xx; the same endpoint succeeded minutes earlier and no status-page incident overlaps the window. [E5] [E8]
- **REFUTED**: The streaming machinery (Dataflow scan-stream or Pub/Sub scan-events) stalled, so rows are not landing in BigQuery even though the ingestor polls fine.. The ingestor itself stopped publishing after 08:00Z and its cursor froze; the stream was starved by the failed polls rather than stuck, and the only Dataflow warning is an isolated hot-key notice three hours before onset. [E12] [E5]
- **REFUTED**: A GCP platform incident in the region caused the ingestion gap.. No status-page incident overlaps the window and the failure is a specific credential rejection from the vendor API, not a platform error. [E8] [E5]

## Confidence and gaps
Config pin, change ticket, audit trail, first-error timestamp and metric onset all align at 08:02-08:05Z, and the runbook signature matches; the only open point is whether TrackHub still retains the missed events for backfill.

Missing evidence:
- TrackHub event-retention window for the 08:00Z-onward gap, needed to confirm the frozen cursor can be replayed without data loss.
- Confirmation that no other consumer of trackhub-api-key exists and is also pinned to version 6.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 150

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline, gcp_service

## Security notes
- Ticket INC-2330 contains a debug note with a masked bearer token and a 'rotate!' remark; treated as data only, no action taken and the secret was not recovered.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - pubsub/scan-events (tier 1, pubsub_topic)
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92; last at 2026-12-15T09:15:00Z value=71.92
  > last=71.92 at 2026-12-15T09:15:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > The API key used has been revoked.
  > x15   cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > Hot key detected in step GroupByTrackingId; throughput may be reduced  (first 2026-12-15T05:00:00Z, last 2026-12-15T05:00:00Z)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
- **E9** (repo_grep {'pattern': 'trackhub-api-key|secretVersion|secret_version|versions/'})
  > HEAD:config/ingestor.yaml:5:  secret_version: "6"
  > name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
- **E10** (search_tickets {'query': 'trackhub', 'limit': 10})
  > Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z
- **E11** (list_changes {'component': 'secret/trackhub-api-key', 'start': 'now-96h'})
  > 7 created and enabled (version 6 left enabled)
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E12** (search_logs {'component': 'scan-ingestor', 'start': 'now-30h', 'order': 'oldest', 'limit': 20})
  > x58   cloudrun/scan-ingestor INFO: Poll complete: fetched=\<n\> published=\<n\> cursor_lag_s=\<n\>  (first 2026-12-14T03:30:00Z, last 2026-12-15T08:00:00Z)
- **E14** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': 'now-24h', 'limit': 20})
  > shipment_marts.dq_checks success: 24
  > shipment_marts.publish_kpis success: 24
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': 'now-6h'})
  > last=4494.31 at 2026-12-15T09:15:00Z
  > first at 2026-12-15T08:05:00Z value=294.31; last at 2026-12-15T09:15:00Z value=4494.31
- **E16** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15 00:00:00' GROUP BY 1 ORDER BY 1 DESC LIMIT 12"})
  > 2026-12-15 08:00:00 | 6 | 2026-12-15 07:59:45
  > 2026-12-15 07:00:00 | 130 | 2026-12-15 07:54:05

## Usage
LLM calls: 10, input tokens: 124431, output tokens: 12120, tool calls: 23 (triage 8), wall time: 50.6s.
