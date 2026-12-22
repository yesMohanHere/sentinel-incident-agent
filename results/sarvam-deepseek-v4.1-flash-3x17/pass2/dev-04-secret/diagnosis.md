# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12150840-202 fired 2026-12-15T08:41:00Z; investigated at 2026-12-15T09:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Symptom** | raw.scan_events ingest freshness rose monotonically from 1.92 min at 08:05Z to 71.92 min at 09:15Z, breaching the 30-minute SLA; hourly ingest volume collapsed from ~120-130 rows/hour to 6 rows in the 08:00 hour and none after, while scan-ingestor cursor lag grew to 4494 s. |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
scan-ingestor still authenticates with trackhub-api-key secret version 6 (pinned in config/ingestor.yaml, unchanged since the initial import), but the vendor revoked that key at 08:02Z as announced in CHG-5521, which required consumers to move to version 7 first. Every poll since 08:05Z therefore fails with HTTP 401 invalid_api_key and no scan events reach raw.scan_events. [E10] [E13] [E14]

**Trigger:** CHG-5521 quarterly rotation: trackhub-api-key version 7 created 2026-12-14T06:02Z and vendor revocation of the previous key at 2026-12-15T08:02Z, with consumers not updated

**Failure observed directly:** [E9] [E13]

## Detection
The freshness metric genuinely crossed its threshold and the cause is not benign: scan-ingestor has been failing every poll with HTTP 401 since 08:05Z, no rows have landed in raw.scan_events since the 08:00Z poll, and both freshness and cursor lag are still climbing at 09:15Z. The system will not recover on its own because the pinned credential version was revoked by the vendor. [E4] [E9] [E17]

## Impact
Ingestion of carrier scan events has been stopped since the 08:00Z poll: raw.scan_events receives no new rows, so mart.fct_shipments, mart.delivery_kpis, ops.dq_results, eta-api and the on-time dashboard are serving stale shipment state while their jobs still report success. The tier-1 30-minute ingest SLA is breached and the backlog grows ~5 min per minute (cursor lag 4494 s at 09:15Z). No data is lost: TrackHub still holds the events and the ingestor retains its cursor, so a catch-up is expected once the credential is fixed. [E17] [E12] [E20]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events (SLA ingest lag under 30 min) is breached and worsening (71.92 min at 09:15Z), and the stall propagates to tier-1 marts, eta-api and the on-time dashboard, which keep succeeding on stale data. No data is lost (vendor retains the events and the ingestor keeps a cursor), so this is a broken tier-1 pipeline with SLA breach rather than corrupt customer-facing data. [E3] [E4] [E20]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12150826-229 | same incident | scan-ingestor cursor lag crossed 900 s at 08:26Z; it is the upstream measurement of the same stalled ingestion, rising from 294 s at 08:05Z to 4494 s at 09:15Z. |
| ALR-12150807-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is a benign P4 notice unrelated to the ingestion stop. |

## Causal chain
1. CHG-5521 rotates trackhub-api-key: version 7 is created and the vendor is scheduled to revoke the previous key at 08:02Z, with the ingestion team required to update consumers first. (2026-12-14T06:02:00Z) [E10] [E7]
2. config/ingestor.yaml still pins secret_version "6" and was never updated after the rotation, so scan-ingestor keeps presenting the old key. (2026-12-15T08:00:00Z) [E13] [E14]
3. The vendor revokes the old key; from 08:05Z every poll returns HTTP 401 invalid_api_key and the last successful poll was 08:00Z. (2026-12-15T08:05:00Z) [E9] [E9]
4. No events are published to pubsub/scan-events, so raw.scan_events stops receiving rows (6 rows in the 08:00 hour, none after) and cursor lag grows. (2026-12-15T08:05:00Z) [E17] [E12]
5. Table freshness climbs past the 30-minute threshold and the alert fires at 08:41Z, with freshness still rising to 71.92 min at 09:15Z. (2026-12-15T08:41:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T06:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled. | E7 |
| 2026-12-15T08:00:00Z | Last successful scan-ingestor poll (fetched=6, published=6, cursor_lag_s=0). | E9 |
| 2026-12-15T08:05:00Z | First HTTP 401 invalid_api_key from api.trackhub.example.com; freshness and cursor lag begin rising. | E5 |
| 2026-12-15T08:26:00Z | scan-ingestor cursor lag alert fires (1494.3 s). | E2 |
| 2026-12-15T08:41:00Z | raw.scan_events ingest freshness alert fires at 36.9 min. | E1 |
| 2026-12-15T09:15:00Z | Freshness reaches 71.92 min and cursor lag 4494.31 s; 401 errors still repeating. | E4 |

## Hypotheses considered
- **SUPPORTED**: scan-ingestor still pins trackhub-api-key version 6, which the vendor revoked at 08:02Z per CHG-5521, so polls fail with 401 and ingestion stops.. config/ingestor.yaml pins secret_version "6" and is unchanged since the initial import; CHG-5521 announces revocation of the previous key at 08:02Z; the 401 invalid_api_key errors start at 08:05Z and the last good poll is 08:00Z. [E13] [E10] [E9]
- **REFUTED**: Vendor-side outage or unannounced revocation at api.trackhub.example.com.. No status-page incidents overlap the window, and the revocation was pre-announced in CHG-5521 rather than unplanned; the error is a 401 key-revocation message, not 5xx or 429. [E8] [E10]
- **REFUTED**: A code or config defect in the running scan-ingestor revision broke authentication.. No scan-ingestor deploy or code change occurred in the window; the running revision scan-ingestor-00041-kav polled successfully at 08:00Z and only failed after the announced key revocation. [E7] [E9]
- **REFUTED**: Dataflow scan-stream or Pub/Sub stalled independently (hot-key warning at 05:00Z).. The hot-key warning was a single event at 05:00Z and cursor lag stayed at 0 until 08:05Z; the flow stops at the ingestor's outbound vendor call, not inside Dataflow or Pub/Sub. [E5] [E12]

## Confidence and gaps
The announced revocation time (08:02Z), the pinned secret version 6 in config, the 401 invalid_api_key onset at 08:05Z and the last good poll at 08:00Z align to the minute, and alternative causes (vendor outage, code defect, pipeline stall) are contradicted by the evidence. Residual uncertainty is only whether the vendor's revocation of version 6 is reversible.

Missing evidence:
- Confirmation from TrackHub that version 6 cannot be re-enabled, and that version 7 authenticates successfully for scan-ingestor.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 120

Playbooks used: auth_permissions_connectivity, api_dependency, application_code_defect, data_pipeline

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked by the platform) and a 'rotate!' remark; treated as data only, no attempt to recover it.
- Ticket INC-2291 contains masked personal contact details; not used.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-15T08:41:00Z"
- **E2** (list_alerts {})
  > scan-ingestor cursor lag: threshold crossed.
- **E3** (get_topology {'component': 'bq/raw.scan_events', 'depth': 3})
  > SLA: ingest lag under 30 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-15T02:41:00Z'})
  > last=71.92 at 2026-12-15T09:15:00Z
  > anomalous points (robust z\>5): 15; first at 2026-12-15T08:05:00Z value=1.92
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T04:41:00Z', 'limit': 25})
  > GET https://api.trackhub.example.com/v3/events failed: HTTP 401
  > Hot key detected in step GroupByTrackingId; throughput may be reduced
- **E7** (list_changes {'start': '2026-12-13T20:41:00Z'})
  > Rotated secret trackhub-api-key
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-14T08:41:00Z'})
  > No status-page incidents overlapping [2026-12-14T08:41:00Z, 2026-12-15T09:17:00Z]
- **E9** (search_logs {'component': 'scan-ingestor', 'start': '2026-12-15T07:00:00Z', 'order': 'oldest', 'limit': 15})
  > HTTP 401 {"error":"invalid_api_key","message":"The API key used has been revoked."}
  > 2026-12-15T08:00:00Z INFO    cloudrun/scan-ingestor: Poll complete: fetched=6 published=6 cursor_lag_s=0
  > {"revision": "scan-ingestor-00041-kav"}
- **E10** (search_tickets {'query': 'trackhub api key', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-15T08:02:00Z
- **E12** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-15T02:41:00Z'})
  > last=4494.31 at 2026-12-15T09:15:00Z
  > first at 2026-12-15T08:05:00Z value=294.31
- **E13** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E14** (repo_log {'path': 'config/ingestor.yaml', 'limit': 10})
  > Initial import of data-platform monorepo
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows FROM raw.scan_events WHERE ingest_ts >= TIMESTAMP '2026-12-15 04:00:00+00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-15 08:00:00 | 6
- **E20** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-15T05:00:00Z', 'limit': 10})
  > shipment_marts.fct_shipments success: 4

## Usage
LLM calls: 9, input tokens: 123628, output tokens: 6957, tool calls: 20 (triage 8), wall time: 50.1s.
