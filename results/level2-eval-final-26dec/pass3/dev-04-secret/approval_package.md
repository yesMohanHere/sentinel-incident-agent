# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events stopped receiving rows: table freshness rose from 0 to 71.92 minutes between 08:05Z and 09:15Z, crossing the 30-minute SLA and firing the ingest-freshness alert at 08:41Z, while scan-ingestor logged repeated HTTP 401 invalid_api_key errors on every TrackHub poll. |
| **Why** | scan-ingestor is pinned to secret version 6 of trackhub-api-key in config/ingestor.yaml, but the quarterly rotation (CHG-5521) created version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z; the consumer was never repointed, so every TrackHub poll now fails with HTTP 401 invalid_api_key and ingestion has stopped. |
| **What to change** | Configuration change: Repoint scan-ingestor from the revoked TrackHub key (secret version 6) to the current version 7 in config/ingestor.yaml, then let the ingestor catch up from its cursor and re-run the shipment_marts DAG once to rebuild the stale marts. **(PROPOSED, NOT APPLIED)** |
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

Repoint scan-ingestor from the revoked TrackHub key (secret version 6) to the current version 7 in config/ingestor.yaml, then let the ingestor catch up from its cursor and re-run the shipment_marts DAG once to rebuild the stale marts. [E12] [E7] [E10]

Why this fixes it: The ingestor reads the key version from config/ingestor.yaml (secret_version: "6"), and the vendor revoked that key at 2026-12-15T08:02Z after version 7 was created and enabled on 2026-12-14T06:02Z. Every poll since 08:05Z fails with HTTP 401 invalid_api_key, so no events reach Pub/Sub and raw.scan_events gets no rows. Moving the pin to the version that is already enabled restores the credential the refused call needs, without touching the revoked key or any secret value; the ingestor's cursor-based polling then resumes ingestion on its own.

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

- `config/ingestor.yaml`: Pin the ingestor to the current, enabled TrackHub key version instead of the one the vendor revoked.

Confirm first:

- [ ] Secret owner confirms trackhub-api-key version 7 is the current active key and version 6 is revoked.
- [ ] Confirm the deployed scan-ingestor reads config/ingestor.yaml from the repository (no separate runtime override pinning version 6).

### Steps for the engineer

1. Confirm with the secret owner that trackhub-api-key version 7 is the active key and that version 6 is the revoked one (do not read or print any secret value).
2. Edit config/ingestor.yaml to set secret_version to "7" and open a PR; check the diff contains only that one line.
3. Deploy the updated config to the Cloud Run service scan-ingestor (new revision) and confirm the running revision picks up the new config.
4. Watch scan-ingestor logs for the next poll: the HTTP 401 invalid_api_key errors should stop and GET /v3/events should return 200.
5. Let the ingestor catch up from its TrackHub cursor; verify raw.scan_events ingest_ts resumes and the freshness_minutes metric for bq/raw.scan_events falls back under 30.
6. Once raw.scan_events has rows past 08:00Z, trigger one run of the shipment_marts DAG (stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis) to rebuild the stale marts; do not re-run it repeatedly, since agg_delivery_kpis appends a row per run stamped with the current hour.

### Impact of the change

Restores TrackHub ingestion so raw.scan_events receives rows again and the tier-1 marts, eta-api and the on-time dashboard move past 07:59:45Z. Without it the gap keeps growing every 5 minutes and the missed events must eventually be backfilled from the vendor cursor.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Version 7 is not actually the key the vendor expects (e.g. rotation incomplete), so 401 persists after the change. | low | Confirm with the secret owner before deploying; if 401 continues, revert the pin and escalate to the vendor/security team rather than trying other versions. |
| Re-running the shipment_marts DAG more than once appends duplicate rows to mart.delivery_kpis for the current hour. | medium | Run the DAG exactly once after ingestion resumes; check mart.delivery_kpis for a single new kpi_hour row. |
| The ingestor's catch-up poll pulls a large backlog and hits the vendor rate limit (10 req/min per RB-102) or Dataflow hot-key lag. | medium | Watch scan-ingestor 429 responses and dataflow/scan-stream lag during catch-up; if throttled, let it drain naturally rather than raising concurrency. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after the new revision starts | No further 'HTTP 401 invalid_api_key' entries; GET /v3/events returns 200. |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | Falls from ~72 minutes back below the 30-minute SLA within a few poll intervals. |
| SELECT date_trunc('hour', ingest_ts), count(*) FROM raw.scan_events WHERE ingest_ts > ... (as in E15) | Rows appear for hours after 08:00Z, comparable to the ~130/hour baseline. |
| max(last_scan_ts) in mart.fct_shipments after one shipment_marts run | Advances past 2026-12-15 07:59:45Z. |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy the previous Cloud Run revision; note this will not restore ingestion because version 6 is revoked, so rollback is only to undo an unintended config change.

Roll back when: If after deploying version 7 the ingestor logs a different auth error (e.g. 403 or a key-not-found message) or the secret owner says version 7 is not the intended key.

### Alternatives not chosen

- Re-enable or restore secret version 6: The vendor revoked that key; it will keep returning 401 and reusing a revoked credential is not a fix.
- Raise the freshness threshold or add retries to the ingestor: The data is missing because of an auth failure; retries and thresholds do not restore the credential or the rows.
- Wait for the vendor to re-enable the old key: The revocation is intentional per CHG-5521; the consumer must move to version 7.

### Later

- Code change: Add a check or alert that fires when a secret rotation ticket is opened for a secret pinned by version in config (e.g. trackhub-api-key), so consumers are repointed before the vendor revocation date.
- Configuration change: Consider having scan-ingestor resolve the secret by alias 'latest' rather than a pinned version, so future rotations do not require a config change; evaluate with the security owner since pinning may be deliberate.
- Data correction: Decide with the analytics owner whether the missed hourly KPI periods (08:00Z onward) need backfilled rows in mart.delivery_kpis; the current SQL stamps CURRENT_TIMESTAMP(), so a plain re-run cannot recreate past hours.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[3]: 200; recommendation.validation[0].expected: 200

## Root cause
scan-ingestor is pinned to secret version 6 of trackhub-api-key in config/ingestor.yaml, but the quarterly rotation (CHG-5521) created version 7 and the vendor revoked the previous key at 2026-12-15T08:02Z; the consumer was never repointed, so every TrackHub poll now fails with HTTP 401 invalid_api_key and ingestion has stopped. [E10] [E7] [E14]

**Trigger:** Vendor revocation of the previous TrackHub API key at 2026-12-15T08:02Z per change ticket CHG-5521, after secret version 7 was created on 2026-12-14T06:02Z

**Failure observed directly:** [E5] [E12]

## Detection
The freshness breach is not a blip: ingestion has been failing continuously since 08:05Z with a revoked API key, the table has received no rows since the 08:00 hour, and downstream tier-1 marts are stale. Someone must repoint the ingestor to the new secret version and backfill the gap. [E5] [E15] [E10]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the ingestor is still returning HTTP 401 every 5 minutes, freshness is still climbing (71.92 min at 09:15Z), no rows have landed since the 08:00 hour, and the tier-1 marts still hold data only up to 07:59:45Z. [E4] [E9] [E18]

## Impact
No scan events have been ingested since the 08:00 hour (6 rows vs ~130/hour before), so raw.scan_events is stale and the tier-1 marts fct_shipments/delivery_kpis, eta-api and the ontime dashboard are serving data only up to 07:59:45Z. If unaddressed the gap keeps growing and the missed events must be backfilled from the TrackHub cursor; no wrong or duplicated data was observed. [E15] [E18] [E5]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events has breached its 30-minute ingest SLA and is still breaching (71.92 min at 09:15Z), with tier-1 marts, eta-api and the ontime dashboard serving stale data; external impact is limited because eta-api falls back to cached results and no data is corrupted. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900s at 08:26Z, 21 minutes after the 401s began at 08:05Z; it is the upstream stage of the same stalled ingestion. |
| ALR-12150807-713 | separate | eta-api managed certificate expiry notice (20 days, automatic renewal, P4) is unrelated to the ingestion credential failure. |

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and announces that the previous key will be revoked at 2026-12-15T08:02Z, requiring consumers to be updated first. (2026-12-14T06:02:00Z) [E7] [E10]
2. scan-ingestor is never changed: no audit events on the service and config/ingestor.yaml still pins secret_version "6". (2026-12-15T08:02:00Z) [E12] [E14]
3. The vendor revokes the old key; from 08:05Z every poll to api.trackhub.example.com/v3/events returns HTTP 401 invalid_api_key. (2026-12-15T08:05:00Z) [E5] [E9]
4. With no events published, raw.scan_events receives no rows after the 08:00 hour and its freshness climbs monotonically. (2026-12-15T08:05:00Z) [E15] [E4]
5. Freshness exceeds 30 minutes for 10 minutes and the ingest-freshness alert fires; downstream marts remain stale at 07:59:45Z. (2026-12-15T08:41:00Z) [E1] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T05:02:00Z | Change ticket CHG-5521 opened for quarterly TrackHub API key rotation; vendor to revoke previous key at 2026-12-15T08:02Z. | E10 |
| 2026-12-14T06:02:00Z | secret-rotator creates trackhub-api-key version 7, leaving version 6 enabled. | E7 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from scan-ingestor; freshness metric becomes anomalous. | E5 |
| 2026-12-15T08:26:00Z | Companion alert: scan-ingestor cursor lag crosses 900s (1494.3s). | E2 |
| 2026-12-15T08:41:00Z | Ingest-freshness alert ALR-12150840-202 fires at 36.9 minutes. | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 minutes and 401 errors are still being logged. | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor is pinned to the revoked secret version 6 of trackhub-api-key, so TrackHub returns 401 and ingestion stops.. Config pins version 6, the rotation ticket announced revocation at 08:02Z, no change was made to the service, and 401 invalid_api_key errors start at 08:05Z. [E12] [E10] [E5]
- **REFUTED**: TrackHub vendor outage or rate limiting stalled ingestion.. No vendor status-page incidents overlap the window, and the error is a credential rejection (401 invalid_api_key), not 5xx or 429. [E8] [E9]
- **REFUTED**: Dataflow/PubSub stage stalled (hot key warning at 05:00Z).. The single hot-key warning is at 05:00Z, three hours before onset, and the flow stops at the ingestor edge with 401s; no failed pipeline runs. [E5] [E6]
- **REFUTED**: The 06:03Z eta-api deploy or the 12-14 secret rotation broke ingestion.. eta-api is downstream of the table and the rotation created version 7 without touching the ingestor; the failure is the ingestor's pinned version 6. [E7] [E14]

## Confidence and gaps
The rotation ticket, the pinned secret_version 6 in config, the absence of any ingestor change, and the exact 401 invalid_api_key message starting 3 minutes after the announced revocation form a complete causal chain.

Playbooks used: auth_permissions_connectivity, api_dependency, data_pipeline, application_code_defect

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and personal contact details (masked); treated as data only and not used.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
  > first at 2026-12-15T08:05:00Z value=1.92
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > x15   cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > cloudrun/scan-ingestor ERROR: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > Slow BigQuery read for /v1/eta (1420ms); serving cached result
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401 {"error":"invalid_api_key"
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T20:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T20:41:00Z, 2026-12-15T09:17:00Z]
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
- **E9** (search_logs {'contains': 'trackhub|api_key|secret|revok', 'start': '2026-12-14T00:00:00Z', 'order': 'oldest', 'limit': 30})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > first 2026-12-15T08:05:00Z, last 2026-12-15T09:15:00Z
- **E10** (search_tickets {'query': 'trackhub api key revoked', 'limit': 10})
  > Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
- **E12** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E14** (list_changes {'component': 'cloudrun/scan-ingestor', 'start': '2026-12-01T00:00:00Z'})
  > 0 change/audit events in [2026-12-01T00:00:00Z, 2026-12-15T09:17:00Z]:
- **E15** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS rows FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-15T00:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 08:00:00 | 6
- **E18** (query_warehouse {'sql': "SELECT 'fct_shipments' AS t, max(updated_at) AS latest, max(last_scan_ts) AS last_scan FROM mart.fct_shipments"})
  > fct_shipments | 2026-12-15 08:24:44 | 2026-12-15 07:59:45

## Usage
LLM calls: 11, input tokens: 129912, output tokens: 9084, tool calls: 24 (triage 8), wall time: 40.2s.
