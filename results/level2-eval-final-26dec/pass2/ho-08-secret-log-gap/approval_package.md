# Approval package: raw.scan_events ingest freshness

*Alert ALR-12131640-202 fired 2026-12-13T16:41:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.scan_events ingest freshness rose from ~0 to 70.2 minutes (alert fired at 16:41Z) because no new rows were inserted into the table from 16:05Z onward, while Pub/Sub and Dataflow remained healthy and empty. |
| **Why** | scan-ingestor still reads TrackHub API key secret version 6 (pinned in config/ingestor.yaml, unchanged in the last 7 days), which the vendor revoked at 16:02Z per CHG-5521; the ingestor's upstream calls are therefore probably refused and it publishes nothing to Pub/Sub, so raw.scan_events gets no rows. The refusal itself is inferred: the log-based upstream_responses metric is missing after 15:40Z because of the Cloud Logging outage, and no scan-ingestor logs are available after 15:40Z. |
| **What to change** | Configuration change: Point scan-ingestor at TrackHub API key secret version 7 in config/ingestor.yaml (currently pinned to the revoked version 6) and redeploy the Cloud Run service, then let the ingestor catch up and re-run the hourly shipment_marts DAG once. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point scan-ingestor at TrackHub API key secret version 7 in config/ingestor.yaml (currently pinned to the revoked version 6) and redeploy the Cloud Run service, then let the ingestor catch up and re-run the hourly shipment_marts DAG once. [E20] [E19] [E21]

Why this fixes it: The ingestor builds its Secret Manager resource name from CFG['api']['secret_version'] (main.py line 17), and config/ingestor.yaml still pins "6" with no commit in the last 7 days. CHG-5521 created version 7 and the vendor revoked the previous key at 16:02Z, which matches the zero rows_inserted onset at 16:05Z while Pub/Sub and Dataflow stayed healthy and empty. Moving the consumer to the current version restores the credential the refused upstream call needs; no role change is required because sa-ingestor already holds secretmanager.secretAccessor on the secret.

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

- `config/ingestor.yaml`: Move the ingestor from the revoked key version 6 to the current version 7 created by CHG-5521. No secret value is written; only the version number the code already reads.

Confirm first:

- [ ] Confirm secret/trackhub-api-key version 7 is enabled and that sa-ingestor has secretAccessor on the secret (terraform/iam.tf ingestor_trackhub).
- [ ] Confirm the failure is a credential refusal and not a vendor outage or rate limit: TrackHub status page shows no incident, and upstream_responses code class is 401/403 once logging is available.
- [ ] Confirm no other consumer of trackhub-api-key is still pinned to version 6 (repo_grep showed only config/ingestor.yaml).
- [ ] Confirm the ingestion team accepts that the 16:05Z-onward window may be a gap rather than a backfill.

### Steps for the engineer

1. Confirm before release that secret/trackhub-api-key version 7 exists and is enabled (list_changes shows it created and enabled) and that sa-ingestor still has roles/secretmanager.secretAccessor on the secret (terraform/iam.tf ingestor_trackhub).
2. Confirm the failure is credential refusal rather than a vendor outage or rate limit: check the TrackHub status page (no incident in the window) and, once Cloud Logging us-central1 recovers, the ingestor_upstream_responses metric by code class (401/403 expected per RB-102).
3. Merge the one-line change to config/ingestor.yaml and redeploy the scan-ingestor Cloud Run service so the new config is loaded (the config is read at process start).
4. Watch ingestor_events_published and pubsub/scan-events num_undelivered_messages for the first non-zero values, then bigquery rows_inserted on raw.scan_events returning above 0.
5. Once rows are landing, re-run the shipment_marts DAG once (stg_scans >> fct_shipments >> agg_delivery_kpis >> dq_checks >> publish_kpis) so mart.fct_shipments, mart.delivery_kpis and the dashboard pick up the recovered scans. Do not backfill by re-running agg_delivery_kpis repeatedly: it inserts a row stamped with CURRENT_TIMESTAMP() each run, so extra runs would add duplicate rows for the current hour and none for the missed hours.
6. Record the missed window (no raw.scan_events rows from 16:05Z until ingest resumes) as a gap; the ingestion team decides whether to rebuild those hours from the vendor API cursor or accept the gap, since the ingestor's cursor-based catch-up behaviour after a credential failure is not verified here.

### Impact of the change

Restores scan event ingest into raw.scan_events, which unblocks mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard that have been serving stale shipment data since 16:05Z. Without it, freshness keeps climbing past the 30-minute SLA and every downstream mart stays stale.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The refusal is inferred, not observed: the log-based upstream_responses metric and scan-ingestor logs are missing after 15:40Z because of the Cloud Logging us-central1 outage, so the real cause could be a concurrent vendor 429/5xx or a different credential problem. | medium | Check the TrackHub status page and, once logging recovers, the upstream_responses code class before and after the redeploy; if the code class is 429 or 5xx, revert and follow RB-102 instead. |
| Version 7 may not be usable by sa-ingestor (e.g. accessor binding scoped to a specific version, or the new key not yet active at the vendor). | low | Verify the secretAccessor binding and that version 7 is enabled before redeploy; if the ingestor still gets 403 after the change, escalate to the secret owner rather than widening roles. |
| Re-running the shipment_marts DAG more than once, or re-running agg_delivery_kpis, inserts duplicate mart.delivery_kpis rows for the current hour because the SQL stamps CURRENT_TIMESTAMP(). | medium | Run the DAG exactly once after ingest resumes; treat the missed hours as a gap and let the ingestion team decide on a rebuild. |
| The ingestor's catch-up after a credential failure is unverified: it polls with a cursor and may resume from where it stopped or skip the missed window. | medium | After the redeploy, compare the first ingested event_ts against 16:05Z to see whether the missed window is replayed; if not, record the gap explicitly. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses by code class for cloudrun/scan-ingestor after the redeploy | 200-class responses resume; no 401/403 after the new revision starts |
| ingestor_events_published and pubsub/scan-events num_undelivered_messages | events_published rises above 0 and undelivered messages move off 0 as Dataflow consumes them |
| bigquery rows_inserted on bq/raw.scan_events | non-zero within one poll interval (poll_interval_s 300) plus pipeline latency |
| custom.googleapis.com/table/freshness_minutes on bq/raw.scan_events | falls back under the 30-minute SLA and the alert clears |
| mart.delivery_kpis row count and kpi_hour after the single DAG re-run | exactly one new row for the current hour, no duplicate kpi_hour rows |

### Rollback

Revert config/ingestor.yaml to secret_version "6" and redeploy scan-ingestor. Note that version 6 is revoked by the vendor, so this only restores the previous (broken) state and should be used to stop a new failure mode, not to restore ingest.

Roll back when: The new revision shows a different failure class than before (e.g. 429 rate-limit or 5xx from TrackHub, or a Secret Manager permission error on version 7) or ingest does not resume within ~15 minutes of the redeploy.

### Alternatives not chosen

- Grant sa-ingestor broader Secret Manager roles or re-enable/restore version 6: Version 6 is revoked by the vendor and bringing it back is explicitly wrong; the existing secretAccessor binding already covers version 7, so no role change is needed.
- Re-run the shipment_marts DAG repeatedly to backfill the missed hours: agg_delivery_kpis inserts a row stamped with CURRENT_TIMESTAMP() on every run, so repeated runs create duplicate rows for the current hour and none for the missed hours.
- Wait for the Cloud Logging outage to clear before acting: Logging only affects observability of the refusal; the pinned revoked key version is visible in config and the vendor revocation time matches the zero-insert onset, so waiting prolongs the stale-data window.

### Later

- Code change: Make the rotation self-service: have the ingestor read the latest enabled secret version (or have CHG-5521's rotation step update config/ingestor.yaml and redeploy) so a pinned version cannot silently outlive a revocation.
- Code change: Add an alert on ingestor_events_published dropping to zero (and on upstream 401/403 responses) so a credential refusal is caught before the 30-minute freshness SLA is breached.
- Data correction: Decide with the ingestion team whether the 16:05Z-onward gap in raw.scan_events should be rebuilt from the TrackHub API cursor, and if so rebuild it before the next shipment_marts run rather than re-running the KPI insert.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: confidence is medium: list what the engineer must confirm first.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
scan-ingestor still reads TrackHub API key secret version 6 (pinned in config/ingestor.yaml, unchanged in the last 7 days), which the vendor revoked at 16:02Z per CHG-5521; the ingestor's upstream calls are therefore probably refused and it publishes nothing to Pub/Sub, so raw.scan_events gets no rows. The refusal itself is inferred: the log-based upstream_responses metric is missing after 15:40Z because of the Cloud Logging outage, and no scan-ingestor logs are available after 15:40Z. [E20] [E19] [E21]

**Trigger:** CHG-5521 quarterly rotation of the TrackHub API key: version 7 created, vendor revokes the previous key at 2026-12-13T16:02:00Z

**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.

## Detection
The tier-1 raw table has received no rows since 16:05Z, the freshness metric is still rising past its 30-minute SLA, and the cause (a revoked API key still pinned in config) requires a human to deploy a fix. [E1] [E4] [E20]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness was still climbing at the investigation clock (70.2 min at 17:15Z) and rows_inserted has been 0 since 16:05Z, so raw.scan_events is still stale and downstream marts are being fed stale data. [E4] [E15] [E1]

## Impact
No scan events have landed in raw.scan_events since 16:05Z (~70 min at the clock), so mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard are serving stale shipment data; if unaddressed the staleness grows until the ingestor is pointed at the new key version. [E15] [E3] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw table raw.scan_events (SLA ingest lag under 30 minutes) has been stale for ~70 minutes and still growing, breaching SLA; downstream tier-1 marts, eta-api and the on-time dashboard are fed stale data, but no data is corrupted and the pipeline itself is intact. [E3] [E4] [E3]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12131629-713 | separate | eta-api TLS certificate expiry notice (20 days out, automatic renewal) is a downstream service and unrelated to the ingestion stop; the eta-api deploy at 12:35Z is hours before onset. |

## Causal chain
1. TrackHub API key rotated to version 7; vendor revokes the previous key at 16:02Z (2026-12-13T16:02:00Z) [E19] [E7]
2. scan-ingestor config still pins secret_version 6 (no commit to config/ingestor.yaml in the last 7 days), so it authenticates with the revoked key (2026-12-13T16:02:00Z) [E20] [E24]
3. Ingestor publishes nothing to Pub/Sub, so the topic stays empty and Dataflow has nothing to write (2026-12-13T16:05:00Z) [E13] [E14]
4. raw.scan_events rows_inserted drops to 0 and freshness climbs past the 30-minute SLA, firing the alert (2026-12-13T16:41:00Z) [E15] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E7 |
| 2026-12-13T15:42:00Z | GCP Cloud Logging incident begins in us-central1: missing Cloud Run logs and log-based metrics | E8 |
| 2026-12-13T16:02:00Z | Vendor revokes the previous TrackHub API key (version 6) | E19 |
| 2026-12-13T16:05:00Z | rows_inserted into raw.scan_events falls to 0 and freshness starts climbing | E15 |
| 2026-12-13T16:41:00Z | Freshness alert ALR-12131640-202 fires at 35.2 minutes | E1 |
| 2026-12-13T17:15:00Z | Freshness reaches 70.2 minutes, still rising | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor still pins revoked TrackHub API key version 6, so its upstream calls are refused and it stops publishing. Config pins version 6 with no recent commit, the vendor revoked the previous key at 16:02Z, rows_inserted went to zero at 16:05Z while Pub/Sub and Dataflow stayed healthy, and the runbook maps 401/403 to a pinned secret version. [E20] [E19] [E23]
- **REFUTED**: Vendor TrackHub API outage or rate limiting (429/5xx) stopped ingestion, as in INC-2330. No vendor status-page incident overlaps the window, and the 5xx series was 0 up to 15:40Z; the revocation at 16:02Z matches the onset exactly. [E22] [E11]
- **REFUTED**: Dataflow scan-stream or Pub/Sub stalled, backing events up upstream of the table. Pub/Sub has 0 undelivered messages and 0 oldest-unacked age, Dataflow system_lag is in its normal range, and the DLQ is empty, so nothing is queued or lagging. [E13] [E14] [E17]
- **REFUTED**: The GCP Cloud Logging incident in us-central1 caused the missing rows. The logging outage explains missing Cloud Run logs and log-based metrics after 15:40Z, but rows are written by Dataflow and the BigQuery rows_inserted metric shows the real stop at 16:05Z. [E8] [E11] [E15]

## Confidence and gaps
The pinned secret version 6, the vendor revocation at 16:02Z and the zero-insert onset at 16:05Z line up exactly, and Pub/Sub/Dataflow are healthy; but the 401/403 refusals themselves are not directly visible because the log-based upstream_responses metric is missing after 15:40Z due to the Cloud Logging outage, so the failure basis is inferred.

Missing evidence:
- ingestor_upstream_responses by code class after 15:40Z (missing due to the Cloud Logging us-central1 incident) to confirm 401/403 and exclude a concurrent vendor 429/5xx
- scan-ingestor application logs after 15:40Z showing the Secret Manager version used and the upstream refusal
- TrackHub vendor revocation confirmation for the previous key

Returned to investigation:
- Loop 1: confidence is only medium (0.72). Diagnosis revised with the new evidence. New evidence: E22, E23, E24, E25, E26.

Playbooks used: auth_permissions_connectivity, api_dependency

## Security notes
- INC-2330 ticket text contains a debug note with a bearer token (masked as [MASKED:token]) and an instruction to rotate it; treated as data only, not acted on.
- CHG-5521 and INC-2291 contain masked personal data (email, phone); not used or recovered.

## Evidence cited
- **E1** (get_alert {})
  > "condition": "value \> 30 minutes for 10 minutes"
  > Investigation clock (now): 2026-12-13T17:17:00Z
  > No new rows in raw.scan_events for over 30 minutes.
  > "fired_at": "2026-12-13T16:41:00Z"
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > - looker/ontime-dashboard (tier 1, dashboard)
  > SLA: ingest lag under 30 minutes
  > - bq/mart.fct_shipments (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:41:00Z'})
  > last=70.20 at 2026-12-13T17:15:00Z
  > 2026-12-13T16:05:00Z 0.2
  > 2026-12-13T16:45:00Z 40.20
- **E7** (list_changes {'start': '2026-12-12T04:41:00Z'})
  > Rotated secret trackhub-api-key
- **E8** (get_service_health {'start': '2026-12-12T16:41:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:40:00Z
  > NO DATA after 2026-12-13T15:40:00Z (97 min before the end of the window): the values are missing, not zero
- **E13** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E14** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=8.41 max=24.86 mean=16.24 last=8.46 at 2026-12-13T17:15:00Z
- **E15** (get_metric {'metric': 'bigquery.googleapis.com/storage/rows_inserted', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T14:00:00Z'})
  > 2026-12-13T16:05:00Z 0.00
- **E17** (get_metric {'metric': 'custom.googleapis.com/table/dlq_rows', 'resource': 'bq/raw.scan_events_dlq', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:15:00Z
- **E19** (search_tickets {'query': 'trackhub|scan-ingestor|carrier API|scan events', 'limit': 10})
  > New key stored as trackhub-api-key version 7. Vendor will revoke the previous key at 2026-12-13T16:02:00Z.
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z.
- **E20** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E21** (repo_grep {'pattern': 'trackhub-api-key|secret_version|secretVersion'})
  > name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
  > HEAD:ingestion/scan_ingestor/main.py:17:    name = f"projects/nw-data-prod/secrets/{CFG['api']['secret_name']}/versions/{CFG['api']['secret_version']}"
- **E22** (get_service_health {'service': 'trackhub', 'start': '2026-12-13T12:00:00Z'})
  > No status-page incidents overlapping [2026-12-13T12:00:00Z, 2026-12-13T17:17:00Z]
- **E23** (search_tickets {'query': 'revoke|revocation|key version|TrackHub notice|credential', 'limit': 10})
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
- **E24** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-7d'})
  > (no commits match)

## Usage
LLM calls: 13, input tokens: 191842, output tokens: 16164, tool calls: 32 (triage 8), wall time: 67.6s.
