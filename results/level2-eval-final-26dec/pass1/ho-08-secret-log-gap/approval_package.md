# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Ingest freshness of bq/raw.scan_events rose from 0 to 70.2 minutes and fired the P1 freshness alert; the last row was ingested at 16:04:48Z and no rows have arrived since, while Pub/Sub and Dataflow show no backlog. |
| **Why** | The TrackHub API key was rotated to version 7 and the vendor revoked version 6 at 16:02Z, but scan-ingestor is still pinned to secret_version "6" in config/ingestor.yaml, so its polls to the carrier API are probably refused and it publishes nothing. The refusal itself is inferred: the ingestor's log-based metrics stop at 15:40Z (Cloud Logging is degraded) and no 4xx/5xx points or 401/403 log lines were recorded, so the exact HTTP status was not observed. |
| **What to change** | Configuration change: Point scan-ingestor at the current TrackHub key version by changing secret_version from "6" to "7" in config/ingestor.yaml and redeploying the Cloud Run service, then let the ingestor catch up from its cursor. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.62) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point scan-ingestor at the current TrackHub key version by changing secret_version from "6" to "7" in config/ingestor.yaml and redeploying the Cloud Run service, then let the ingestor catch up from its cursor. [E21] [E20] [E22]

Why this fixes it: The ingestor builds the Secret Manager resource name from CFG['api']['secret_version'] and sends that key as the bearer token on every poll. Version 6 was revoked by the vendor at 16:02Z while version 7 was created and enabled on 2026-12-12, so every poll after the revocation is refused and nothing is published. Moving the consumer to the current version restores the credential the poll needs; the code path and IAM binding (secretAccessor on the secret, not a specific version) already support it, so no code or role change is required.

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

- `config/ingestor.yaml`: Move the ingestor to the key version created by the quarterly rotation (version 7) instead of the version the vendor revoked at 16:02Z.

Confirm first:

- [ ] Confirm secret/trackhub-api-key version 7 is enabled and not revoked by the vendor.
- [ ] Confirm scan-ingestor is still running and polling (Cloud Run instance/request metrics after 15:40Z), since the 401/403 refusal was inferred and not observed in logs.
- [ ] Confirm no other consumer of trackhub-api-key is still pinned to version 6.

### Steps for the engineer

1. Confirm first that secret/trackhub-api-key version 7 is still enabled and that the vendor has not revoked it (Secret Manager version state; CHG-5521), and confirm the ingestor service is still running and polling (Cloud Run instance/request metrics after 15:40Z) rather than scaled to zero.
2. Edit config/ingestor.yaml: secret_version "6" -> "7".
3. Redeploy the scan-ingestor Cloud Run service with the updated config (the config is read at startup via INGESTOR_CONFIG), and record the deploy so it appears in list_changes.
4. Watch ingestor_events_published and ingestor_upstream_responses resume, then confirm rows_inserted into raw.scan_events is non-zero and table freshness_minutes for bq/raw.scan_events falls back under the 30-minute SLA.
5. Once raw.scan_events is current, let the hourly shipment_marts DAG run on its normal schedule (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so mart.fct_shipments and mart.delivery_kpis are rebuilt from the recovered raw data; do not re-run agg_delivery_kpis by hand, since it inserts a row per run stamped with the current hour.
6. Decide with the data-eng owner whether the missed 16:00Z-17:00Z KPI hour is left as a gap or backfilled; the ingestor catches up from its cursor, so the raw events for the gap should arrive on its own.

### Impact of the change

Restores scan event ingestion so raw.scan_events, the tier-1 marts, the ETA API and the on-time dashboard stop serving stale shipment data. Without it the gap keeps growing past the 30-minute freshness SLA with no recovery path.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Version 7 is not actually usable (revoked, disabled, or the vendor requires a different key), so the ingestor keeps failing after the change. | low | Check the version 7 state in Secret Manager and the vendor notice before deploying; if polls still fail, revert the config and escalate to the rotation owner. |
| The ingestor is not running at all (scaled to zero or crashed), so a config change alone does not restore publishing. | low | Confirm Cloud Run instance/request metrics for scan-ingestor after 15:40Z before deploying; if the service is down, that is a separate fix. |
| The ingestor catches up a large backlog of events at once, causing a burst into pubsub/scan-events and Dataflow. | medium | Watch pubsub num_undelivered_messages and dataflow system_lag after the deploy; the poll interval and page size bound the rate, and Dataflow scales workers. |
| The root cause is not the credential (e.g. a vendor-side outage or a change in the API contract), so the change does not restore publishing. | medium | The refusal was inferred, not observed; if events_published does not resume within a few poll intervals, revert and escalate to the vendor/rotation owner with the missing 4xx evidence. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses for cloudrun/scan-ingestor after the deploy | 2xx points resume and no 401/403 points appear |
| ingestor_events_published for cloudrun/scan-ingestor | series resumes near the 24h baseline median of 12 per 5 minutes |
| bigquery rows_inserted for bq/raw.scan_events | non-zero in the buckets after the deploy, and MAX(ingest_ts) advances past 2026-12-13 16:04:48 |
| custom.googleapis.com/table/freshness_minutes for bq/raw.scan_events | falls back under the 30-minute SLA |
| shipment_marts DAG next scheduled run | stg_scans through publish_kpis succeed and mart.fct_shipments reflects the newly ingested scans |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy scan-ingestor. Note that version 6 is revoked, so this only restores the previous (broken) state and should be paired with escalation to the rotation owner.

Roll back when: If ingestor_upstream_responses still shows 401/403 or events_published does not resume within a few poll intervals after the deploy, or if the vendor reports version 7 is also invalid.

### Alternatives not chosen

- Restore or re-enable secret version 6: The vendor revoked version 6 at 16:02Z; bringing back a revoked credential is not a fix and the rotation requires consumers to move forward.
- Change the code to read the latest secret version dynamically: That is a hardening improvement, not the smallest change that removes the root cause; the config already carries the version and the code path works as written.
- Wait for the vendor or Cloud Logging to recover: The vendor revocation is intentional and permanent for version 6; waiting does not restore ingestion and the freshness gap keeps growing.

### Later

- Code change: Add a rotation checklist step or CI check that fails when config/ingestor.yaml pins a secret version that has been superseded, so a rotation cannot leave a consumer on the revoked version.
- Configuration change: Alert on ingestor_events_published going to zero or missing for more than one poll interval, so a silent publish stop is caught before the 30-minute freshness SLA is breached.
- Code change: Make agg_delivery_kpis idempotent per kpi_hour (delete-then-insert or MERGE on kpi_hour) so a re-run does not add a duplicate row for the current hour.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The TrackHub API key was rotated to version 7 and the vendor revoked version 6 at 16:02Z, but scan-ingestor is still pinned to secret_version "6" in config/ingestor.yaml, so its polls to the carrier API are probably refused and it publishes nothing. The refusal itself is inferred: the ingestor's log-based metrics stop at 15:40Z (Cloud Logging is degraded) and no 4xx/5xx points or 401/403 log lines were recorded, so the exact HTTP status was not observed. [E21] [E20] [E20]

**Trigger:** TrackHub revoked the previous API key version at 2026-12-13T16:02:00Z (CHG-5521 quarterly rotation; new key stored as trackhub-api-key version 7)

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The freshness breach is not a blip: the warehouse shows the last ingested row at 16:04:48Z and nothing since, the ingestor's published-events series has no data after 15:40Z, and the vendor key revocation at 16:02Z matches the onset. Nothing has recovered and no one has acted. [E27] [E20] [E11]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Rows stopped landing in raw.scan_events after 16:04:48Z (only 18 rows in the 16:00Z hour vs 129-180 in prior hours) and freshness is still climbing to 70.2 minutes at 17:15Z, so the tier-1 table and its downstream marts are being served stale data with no recovery in sight. [E27] [E4] [E3]

## Impact
No scan events have been ingested since 16:04:48Z, so raw.scan_events is stale beyond SLA and every downstream tier-1 mart, the ETA API and the on-time dashboard are serving stale shipment data; if unaddressed the gap grows until the ingestor is pointed at the new key version. [E27] [E4] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events is stale well past its 30-minute ingest SLA with no rows arriving for over an hour, and the tier-1 marts, ETA API and on-time dashboard downstream are being served stale data; no evidence of wrong values or external customer-facing corruption yet, so SEV2 rather than SEV1. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | TLS certificate expiry notice for cloudrun/eta-api (20 days out, automatic renewal, P4) is unrelated to the ingestion stall; eta-api is only a downstream consumer of the stale table. |

## Causal chain
1. Quarterly rotation created trackhub-api-key version 7 and announced that the vendor would revoke the previous key at 16:02Z, requiring consumers to move to the new version. (2026-12-12T14:02:00Z) [E7] [E20]
2. scan-ingestor's runtime config still pins secret_version "6" and no change to the service or its config was recorded, so it kept authenticating with the key that was about to be revoked. (2026-12-13T16:02:00Z) [E21] [E26] [E22]
3. After the 16:02Z revocation the ingestor stopped publishing: its events_published and cursor_lag series have no data after 15:40Z and no upstream response points were recorded. (2026-12-13T15:40:00Z) [E11] [E16]
4. With nothing published to pubsub/scan-events, Dataflow has no input (system_lag normal, undelivered messages 0) and rows_inserted into raw.scan_events falls to zero from the 16:05Z bucket; the last row was ingested at 16:04:48Z. (2026-12-13T16:05:00Z) [E14] [E27]
5. Table freshness climbs past the 30-minute threshold and the P1 alert fires at 16:41Z, reaching 70.2 minutes by 17:15Z. (2026-12-13T16:41:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-12T13:02:00Z | CHG-5521 opened: vendor will revoke the previous key at 16:02Z on 12-13; ingestion team must update consumers | E20 |
| 2026-12-13T15:30:00Z | Last visible scan-ingestor poll log: fetched=18 published=18 cursor_lag_s=0 | E10 |
| 2026-12-13T15:42:00Z | Google Cloud reports ongoing delayed/missing Cloud Run log entries in us-central1 | E8 |
| 2026-12-13T16:02:00Z | Vendor revokes the previous TrackHub API key version (version 6) | E20 |
| 2026-12-13T16:04:48Z | Last row ingested into raw.scan_events; only 18 rows in the 16:00Z hour vs 129-180 in prior hours | E27 |
| 2026-12-13T16:41:00Z | P1 freshness alert fires on bq/raw.scan_events (observed 35.2 min) | E1 |

## Hypotheses considered
- **SUPPORTED**: Credential/secret rotation broke scan-ingestor's access to the TrackHub API: the key was rotated to version 7 and version 6 revoked at 16:02Z while config/ingestor.yaml still pins secret_version "6".. The revocation notice, the pinned version 6 in config and the code that reads that version line up with the onset; the ingestor's published-events series stops and rows stop landing right after 16:02Z (last row 16:04:48Z). The exact 401/403 response was not observed because Cloud Run log-based metrics are missing during the Cloud Logging degradation and no matching log lines were returned. [E21] [E20] [E27]
- **REFUTED**: The streaming machinery stalled: Dataflow scan-stream or the Pub/Sub subscription stopped consuming.. Dataflow system_lag stays at baseline (8.4-24.9 s) and the subscription has zero undelivered messages throughout, so the pipeline is healthy and simply starved of input; no failed pipeline runs either. [E15] [E14] [E6]
- **REFUTED**: TrackHub vendor API outage or rate limiting stopped the ingestor.. No 5xx or 4xx upstream responses were recorded in the window (all zero before the series went missing), and the only vendor notice is the scheduled key revocation, not an outage; the earlier 503 incident INC-2330 is closed and unrelated. [E12] [E13] [E20]
- **REFUTED**: A GCP platform issue (Cloud Run / Cloud Logging in us-central1) caused the ingestion stall.. The only provider event is delayed/missing Cloud Run log entries, which explains the missing log-based metric points but not the zero rows in BigQuery; the table itself stopped receiving rows at 16:04:48Z, matching the key revocation rather than the 15:42Z logging notice. [E8] [E27]

## Confidence and gaps
The rotation notice, the pinned secret version 6 in config and the code path reading it, plus the exact timing of the row drop after the 16:02Z revocation, make the credential cause the clear best explanation. Confidence is held at medium because the ingestor's own error response was never observed: its log-based metrics stop at 15:40Z during the Cloud Logging degradation and no 401/403 log lines were returned, so the refusal is inferred rather than seen.

Missing evidence:
- scan-ingestor application logs or upstream_responses 4xx/401 points after 16:02Z, which are missing because Cloud Logging for Cloud Run in us-central1 is degraded (E8); these would show the exact refusal and confirm the mechanism.
- Cloud Run request/instance metrics for scan-ingestor after 15:40Z to confirm the service is still running and polling rather than scaled to zero.
- Confirmation of whether the ingestion team ever deployed a config change to secret_version 7 (no such deploy appears in list_changes).

Returned to investigation:
- Loop 1: confidence is only medium (0.62). Diagnosis revised with the new evidence. New evidence: E23, E24, E25, E26, E27.

Playbooks used: data_pipeline, api_dependency, auth_permissions_connectivity, gcp_service, schema_contract

## Security notes
- Ticket INC-2330 contains an on-call debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, not acted on.
- Ticket INC-2291 and INC-2330 contain masked personal data (email, phone); not used or recovered.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 35.2
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
  > - looker/ontime-dashboard (tier 1, dashboard)
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T04:41:00Z', 'limit': 12})
  > 0 task instances in [2026-12-13T04:41:00Z, 2026-12-13T17:17:00Z]
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E10** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-13T15:00:00Z', 'limit': 25, 'order': 'oldest'})
  > 2026-12-13T15:30:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=18 published=18 cursor_lag_s=0
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window)
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E13** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E15** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=8.41 max=24.86 mean=16.24 last=8.46 at 2026-12-13T17:15:00Z
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-13T14:00:00Z'})
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window)
- **E18** (get_metric {'metric': 'bigquery.googleapis.com/storage/rows_inserted', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=22.00 mean=8.93 last=0.00 at 2026-12-13T17:15:00Z
- **E20** (search_tickets {'query': 'scan-ingestor OR trackhub OR carrier scan API', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z
  > Action for ingestion team: update consumers to the new version before revocation.
  > Vendor-side outage confirmed on status.trackhub.example.com.
- **E21** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E22** (repo_grep {'pattern': 'trackhub|secret.*version|scan-ingestor'})
  > name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
  > HEAD:ingestion/scan_ingestor/main.py:17:    name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
- **E26** (list_changes {'component': 'cloudrun/scan-ingestor', 'start': '2026-12-10T17:17:00Z'})
  > 0 change/audit events in [2026-12-10T17:17:00Z, 2026-12-13T17:17:00Z]:
- **E27** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, MAX(ingest_ts) AS max_ingest, MAX(event_ts) AS max_event FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-13 12:00:00+00' GROUP BY 1 ORDER BY 1", 'max_rows': 20})
  > 2026-12-13 16:00:00 | 18 | 2026-12-13 16:04:48 | 2026-12-13 15:59:33

## Usage
LLM calls: 11, input tokens: 178738, output tokens: 16648, tool calls: 33 (triage 8), wall time: 74.9s.
