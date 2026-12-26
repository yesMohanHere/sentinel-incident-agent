# Approval package: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events stopped receiving new rows after 08:00Z: table freshness rose from 0 to 71.9 minutes by 09:15Z, breaching the 30-minute ingest SLA and firing ALR-12150840-202 at 08:41Z, while scan-ingestor cursor lag grew from 0 to 4494 seconds. |
| **Why** | scan-ingestor still authenticates with trackhub-api-key secret version 6, pinned in config/ingestor.yaml, while CHG-5521 rotated the key to version 7 and the vendor revoked the previous key at 08:02Z; every poll since 08:05Z therefore returns HTTP 401 invalid_api_key. |
| **What to change** | Configuration change: Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (the version CHG-5521 created and the vendor now accepts), redeploy the service, then let the retained cursor backfill and re-run the shipment_marts DAG once. **(PROPOSED, NOT APPLIED)** |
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

Point scan-ingestor at trackhub-api-key version 7 in config/ingestor.yaml (the version CHG-5521 created and the vendor now accepts), redeploy the service, then let the retained cursor backfill and re-run the shipment_marts DAG once. [E12] [E5] [E9]

Why this fixes it: The ingestor reads the secret version pinned in config/ingestor.yaml, which is still "6" — the key the vendor revoked at 08:02Z, so every poll since 08:05Z returns HTTP 401 invalid_api_key and nothing reaches raw.scan_events. Moving the pin to version 7 (already created and enabled by the rotation) restores authentication at the source; the cursor is retained (lag 4494s), so the ingestor itself replays the missed window once it can authenticate. No code change is needed: main.py builds the secret path from CFG['api']['secret_version'].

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

- `config/ingestor.yaml`: Pin the ingestor to the rotated, enabled version 7 of trackhub-api-key instead of the revoked version 6. Only the version number changes; no secret value is written.

Confirm first:

- [ ] Confirm with the CHG-5521 owner that trackhub-api-key version 7 is enabled and is the version the vendor accepts.
- [ ] Confirm the deployed scan-ingestor reads config/ingestor.yaml from the repository (INGESTOR_CONFIG) so the config change takes effect on redeploy.

### Steps for the engineer

1. Confirm with the secret owner (CHG-5521) that trackhub-api-key version 7 is enabled and is the version the vendor accepts, and that version 6 is the revoked one — do not restore version 6.
2. Edit config/ingestor.yaml: secret_version "6" -> "7", open a PR, and deploy the scan-ingestor Cloud Run service with the updated config (the config is read at startup via INGESTOR_CONFIG).
3. Watch the next poll in scan-ingestor logs: expect 'Poll complete: fetched=<n> published=<n>' instead of HTTP 401, and ingestor_cursor_lag_seconds to fall from ~4494s toward 0 as the retained cursor replays the missed window.
4. Confirm raw.scan_events receives rows again and table freshness_minutes drops below 30; verify the backfilled rows cover the 08:00Z-now gap (query by ingest_hour / max(event_ts)).
5. Once raw.scan_events is caught up, re-run the shipment_marts DAG once (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so mart.fct_shipments and mart.delivery_kpis are rebuilt from the backfilled scans. Do not re-run agg_delivery_kpis repeatedly: it inserts a row per run keyed on CURRENT_TIMESTAMP(), so extra runs add duplicate kpi_hour rows for the current hour and none for the missed hours.
6. Decide with the dashboard owner whether the missed hourly kpi_hour rows in mart.delivery_kpis (08:00Z-now) need a backfill; the DAG cannot produce them retroactively because it uses the current time.

### Impact of the change

Restores ingestion of scan events into raw.scan_events and, after one DAG run, refreshes mart.fct_shipments and mart.delivery_kpis so eta-api and the on-time dashboard stop serving data frozen at last_scan_ts 07:59:45. Without it, freshness keeps climbing past the 30-minute SLA and the gap in scan history grows every poll interval.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Version 7 is not actually the version the vendor accepts (e.g. rotation incomplete), so polls keep failing with 401 after the change. | low | Confirm with the CHG-5521 owner before deploying; if 401 persists, check the vendor's key state rather than reverting to the revoked version 6. |
| The backfill replays a large cursor window and briefly raises Pub/Sub publish rate and Dataflow scan-stream load (a hot-key warning was already seen on GroupByTrackingId). | medium | Watch scan-stream lag and the hot-key warning during catch-up; the ingestor's poll_concurrency and page_size are unchanged, so the replay is bounded by the existing poll loop. |
| Re-running the shipment_marts DAG more than once, or re-running agg_delivery_kpis, inserts duplicate mart.delivery_kpis rows for the current hour. | medium | Run the DAG exactly once after catch-up; treat the missed kpi_hour rows as a gap decided separately, not by repeated runs. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs after deploy | No new 'HTTP 401 invalid_api_key' entries; 'Poll complete: fetched=<n> published=<n>' resumes within one poll interval (300s). |
| ingestor_cursor_lag_seconds metric | Falls from ~4494s toward 0 as the retained cursor replays the missed window. |
| table freshness_minutes for bq/raw.scan_events | Drops below the 30-minute SLA and stays there. |
| query raw.scan_events by ingest_hour / max(event_ts) | Rows present for the hours after 08:00Z, covering the gap; max(event_ts) advances past 07:59:45. |
| mart.fct_shipments after one shipment_marts run | max(last_scan_ts) advances past 07:59:45 and row count reflects the backfilled scans. |

### Rollback

Revert the config/ingestor.yaml change (secret_version back to "6") and redeploy scan-ingestor. Note this returns to a revoked key, so it only makes sense if version 7 is proven wrong; the correct alternative is to fix the key/version with the secret owner.

Roll back when: Polls still return HTTP 401 invalid_api_key after deploying version 7, or the vendor reports the new key is not valid — then stop and involve the CHG-5521 owner instead of reverting to the revoked version.

### Alternatives not chosen

- Restore secret version 6 / re-enable the old key: The vendor revoked that key at 08:02Z; it will keep returning 401 and the rotation was intentional.
- Change main.py to always read the latest secret version: A larger code change than needed to stop the outage; it belongs in follow_ups so the repair stays the smallest change.
- Wait for the vendor to re-enable the old key: No vendor outage is reported and the revocation is deliberate; waiting only extends the staleness.

### Later

- Code change: Make the rotation self-service: have the ingestor resolve the latest enabled secret version (or have the rotator update config/ingestor.yaml in the same change as the rotation) so a rotation cannot leave a stale pin behind.
- Code change: Add a check that fails the rotation change if any consumer still pins the previous secret version, and alert on 401/403 responses from the TrackHub API (RB-102 already documents this path).
- Data correction: If the dashboard needs the missed hours, backfill mart.delivery_kpis for the 08:00Z-now gap from the rebuilt fct_shipments, keyed by the correct kpi_hour, as a separate reviewed job.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
scan-ingestor still authenticates with trackhub-api-key secret version 6, pinned in config/ingestor.yaml, while CHG-5521 rotated the key to version 7 and the vendor revoked the previous key at 08:02Z; every poll since 08:05Z therefore returns HTTP 401 invalid_api_key. [E12] [E9] [E7]

**Trigger:** CHG-5521 quarterly rotation of the TrackHub API key: version 7 created 2026-12-14T06:02Z, previous key revoked by the vendor at 2026-12-15T08:02:00Z

**Failure observed directly:** [E5] [E11]

## Detection
A tier-1 table has been receiving no rows since 08:00Z because the ingestor's API key was revoked, the condition is still ongoing at the investigation clock, and downstream marts are serving stale data; someone must update the secret version pin. [E5] [E4] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The ingestor has failed every poll with HTTP 401 since 08:05Z and freshness was still climbing at 09:15Z (71.92 min), so raw.scan_events and the marts built from it are still stale and no one has acted. [E4] [E5] [E21]

## Impact
No scan events have been ingested since 08:00Z (6 rows in the 08:00 hour vs approx. 120-130 per hour normally), so raw.scan_events is stale and mart.fct_shipments still reflects last_scan_ts 07:59:45 despite successful 08:15/09:15 DAG runs; eta-api and the on-time dashboard serve stale data. The cursor is retained (lag 4494s), so events should backfill once the key is valid, but until then the staleness grows. [E17] [E21] [E16]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is stale beyond its 30-minute SLA with ongoing impact, and the staleness propagates to tier-1 marts, eta-api and the on-time dashboard; no evidence of wrong data or broad external customer harm yet, so SEV2 rather than SEV1. [E3] [E4] [E21]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900s at 08:26Z because the ingestor can no longer poll TrackHub; it is the upstream symptom of the same 401 failure. |
| ALR-12150807-713 | separate | eta-api managed certificate expiry notice (20 days out, auto-renewing, P4) is unrelated to the ingestion failure. |

## Causal chain
1. CHG-5521 rotates trackhub-api-key to version 7 and announces the vendor will revoke the previous key at 08:02Z unless consumers are updated. (2026-12-14T06:02:00Z) [E7] [E9]
2. config/ingestor.yaml still pins secret_version "6" (unchanged since the initial import), so scan-ingestor keeps presenting the old key. (2026-11-02T09:17:00Z) [E12] [E15]
3. After the 08:02Z revocation, scan-ingestor's polls fail with HTTP 401 invalid_api_key; the last successful poll was at 08:00Z. (2026-12-15T08:05:00Z) [E11] [E11]
4. No events are published to Pub/Sub, so raw.scan_events receives no rows after 08:00Z and cursor lag grows. (2026-12-15T08:05:00Z) [E17] [E16]
5. Table freshness climbs past 30 minutes and the ingest freshness alert fires; downstream marts keep succeeding but on stale input. (2026-12-15T08:41:00Z) [E1] [E21]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled. | E7 |
| 2026-12-15T08:00:00Z | Last successful scan-ingestor poll (fetched=6 published=6 cursor_lag_s=0). | E11 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key 'API key used has been revoked' from TrackHub; freshness and cursor lag begin rising. | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3s). | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires (36.9 min). | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 min and cursor lag 4494.31s; still failing. | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor's pinned secret version 6 was revoked by the vendor after the CHG-5521 rotation, causing HTTP 401 and no ingestion.. Config pins version 6, CHG-5521 announced revocation at 08:02Z, and the first 401 'revoked' error appears at 08:05Z right after the last good poll at 08:00Z. [E12] [E9] [E5]
- **REFUTED**: TrackHub vendor outage or rate limiting (429/5xx) like INC-2330.. No status-page incidents overlap the window and the response is 401 invalid_api_key revoked, not 429 or 5xx. [E8] [E5]
- **REFUTED**: A defect or bad deploy in scan-ingestor code broke polling.. No change or deploy of scan-ingestor in the last 7 days, and the same revision polled normally until 08:00Z. [E10] [E11]
- **REFUTED**: Dataflow/PubSub streaming machinery stalled (hot key in GroupByTrackingId).. The only hot-key warning was at 05:00Z, three hours before onset, and ingestion flowed normally until 08:00Z; the flow stops at the ingestor's HTTP call. [E5] [E17]

## Confidence and gaps
The 401 revoked error, the pinned secret version 6, the rotation ticket with the 08:02Z revocation time and the last good poll at 08:00Z line up exactly; vendor outage, code defect and pipeline stall are all refuted by direct evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 120

Playbooks used: auth_permissions_connectivity, api_dependency, application_code_defect, data_pipeline

## Security notes
- INC-2330 ticket text contained a debug note with a bearer token (masked by the platform) and a 'rotate!' remark; treated as data only and not acted on.

## Evidence cited
- **E1** (get_alert {})
  > No new rows in raw.scan_events for over 30 minutes.
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92; last at 2026-12-15T09:15:00Z value=71.92
  > last=71.92 at 2026-12-15T09:15:00Z
  > in window: min=0.00 max=71.92 mean=7.01 last=71.92 at 2026-12-15T09:15:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > The API key used has been revoked.
  > first 2026-12-15T08:05:00Z, last 2026-12-15T09:15:00Z
  > Hot key detected in step GroupByTrackingId; throughput may be reduced  (first 2026-12-15T05:00:00Z, last 2026-12-15T05:00:00Z)
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
- **E9** (search_tickets {'query': 'trackhub api key revoked scan-ingestor', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z.
- **E10** (list_changes {'component': 'cloudrun/scan-ingestor', 'start': '2026-12-08T00:00:00Z'})
  > 0 change/audit events in [2026-12-08T00:00:00Z, 2026-12-15T09:17:00Z]:
- **E11** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T06:00:00Z', 'order': 'oldest', 'limit': 15})
  > 2026-12-15T08:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=6 published=6 cursor_lag_s=0
  > 2026-12-15T08:05:00Z ERROR   cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events failed: HTTP 401
- **E12** (repo_grep {'pattern': 'trackhub|api_key|secret.*version'})
  > HEAD:config/ingestor.yaml:5:  secret_version: "6"
  > secret_version: "6"
- **E15** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-11-01T00:00:00Z'})
  > Initial import of data-platform monorepo
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T06:00:00Z'})
  > in window: min=0.00 max=4494.31 mean=897.86 last=4494.31 at 2026-12-15T09:15:00Z
  > last=4494.31 at 2026-12-15T09:15:00Z
  > first at 2026-12-15T08:05:00Z value=294.31
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS ingest_hour, count(*) AS rows, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-15T03:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 08:00:00 | 6 | 2026-12-15 07:59:45
  > 2026-12-15 07:00:00 | 130 | 2026-12-15 07:54:05
- **E21** (query_warehouse {'sql': "SELECT 'fct_shipments' AS obj, max(updated_at)::VARCHAR AS latest_ts, count(*) FILTER (WHERE updated_at >= '2026-12-15T08:00:00Z')::VARCHAR AS n_after_0800, max(last_scan_ts)::VARCHAR AS extra\nFROM mart.fct_shipments\nUNION ALL\nSELECT 'delivery_kpis', max(computed_at)::VARCHAR, count(*) FILTER (WHERE computed_at >= '2026-12-15T08:00:00Z')::VARCHAR, NULL\nFROM mart.delivery_kpis\nUNION ALL\nSELECT 'dq_results_since_07Z', max(run_ts)::VARCHAR, count(*) FILTER (WHERE status <> 'pass')::VARCHAR, string_agg(DISTINCT check_name || '=' || status, ', ')\nFROM ops.dq_results WHERE run_ts >= '2026-12-15T07:00:00Z'"})
  > fct_shipments | 2026-12-15 08:24:44 | 3608 | 2026-12-15 07:59:45

## Usage
LLM calls: 12, input tokens: 166099, output tokens: 12677, tool calls: 27 (triage 8), wall time: 55.1s.
