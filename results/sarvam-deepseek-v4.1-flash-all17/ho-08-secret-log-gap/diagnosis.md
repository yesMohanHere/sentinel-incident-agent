# Incident diagnosis: raw.scan_events ingest freshness

*Alert ALR-12131637-536 fired 2026-12-13T16:38:00Z; investigated at 2026-12-13T17:17:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | medium (0.72) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The scan-ingestor Cloud Run service is still pinned to trackhub-api-key secret version 6 (config/ingestor.yaml secret_version: "6"), while the quarterly rotation created version 7 and the vendor revoked the previous key at 2026-12-13T16:02:00Z. From that moment the ingestor's upstream calls fail, so nothing is published to scan-events and raw.scan_events receives no rows. [E20] [E19] [E6]

**Trigger:** CHG-5521 quarterly TrackHub API key rotation: version 7 created 2026-12-12T14:02Z, previous key revoked by vendor at 2026-12-13T16:02:00Z; consumers were never updated from version 6.

## Detection
Freshness on tier-1 raw.scan_events rose monotonically from 0.28 min at 16:02Z to 70.28 min at 17:12Z and is still climbing; rows_inserted dropped from ~12-22 per 5 min to exactly 0.00 from 16:02Z onward, and the warehouse confirms only 7 rows landed in the 16:00 hour (last at 16:01:43). The stop is ongoing, not a transient blip. [E3] [E9] [E17]

## Impact
No carrier scan events have been ingested since 16:01:43Z (~75 min at diagnosis time). raw.scan_events is stale beyond its 30-minute SLA; shipment marts, delivery KPIs, eta-api and the on-time dashboard are being served from stale data. If unaddressed, the gap widens until the ingestor is repointed to the new key version.

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.fct_shipments`, `bq/mart.delivery_kpis`, `cloudrun/eta-api`

Severity rationale: Tier-1 raw.scan_events has received no rows for ~75 minutes, breaching its 30-minute ingest-lag SLA, with downstream tier-1 marts (fct_shipments, delivery_kpis), eta-api and the on-time dashboard now stale. No evidence of wrong data, only missing data, and no customer-facing corruption yet, so SEV2 rather than SEV1.

## Causal chain
1. Quarterly rotation creates trackhub-api-key version 7 and schedules revocation of the old key for 16:02Z; scan-ingestor config still pins secret_version "6". (2026-12-12T14:02:00Z) [E6] [E20]
2. At 16:02Z the vendor revokes the previous key; the ingestor's pinned version 6 stops authenticating, so it publishes no further events. (2026-12-13T16:02:00Z) [E19]
3. With nothing published, rows_inserted into raw.scan_events falls to 0.00 from the 16:02Z bucket onward (last row 16:01:43Z). (2026-12-13T16:02:00Z) [E9] [E17]
4. Table freshness climbs linearly (0.28 -> 70.28 min) and the P1 policy 'value > 30 minutes for 10 minutes' fires at 16:38Z. (2026-12-13T16:38:00Z) [E3] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-12T14:02:00Z | Secret trackhub-api-key rotated: version 7 created and enabled, version 6 left enabled | E6 |
| 2026-12-12T13:02:00Z | CHG-5521 opened: quarterly TrackHub API key rotation, vendor revokes previous key at 2026-12-13T16:02:00Z | E19 |
| 2026-12-13T15:42:00Z | GCP Cloud Logging incident begins in us-central1 (missing Cloud Run log entries) - explains absence of ingestor logs/metrics after 15:37Z | E7 |
| 2026-12-13T16:01:43Z | Last row ingested into raw.scan_events | E17 |
| 2026-12-13T16:02:00Z | rows_inserted drops to 0.00 and freshness begins climbing; coincides with vendor key revocation | E9 |
| 2026-12-13T16:38:00Z | Alert ALR-12131637-536 fires: freshness 35.3 min > 30 min for 10 min | E1 |
| 2026-12-13T17:12:00Z | Freshness reaches 70.28 min, still rising | E3 |

## Hypotheses considered
- **SUPPORTED**: Credential rotation broke ingestion: scan-ingestor still pinned to revoked trackhub-api-key version 6. Config pins secret_version "6" while version 7 was created and the vendor revoked the old key at exactly 16:02:00Z, the same minute rows_inserted went to zero and freshness began climbing. [E20] [E19] [E9]
- **REFUTED**: False alarm caused by the ongoing Cloud Logging incident (log-based metrics missing). The symptom is real data absence, not just missing telemetry: BigQuery rows_inserted is 0.00 and the warehouse shows only 7 rows in the 16:00 hour. The logging outage does, however, explain why ingestor log-based metrics stop at 15:37Z and why no error logs are visible. [E9] [E17] [E7]
- **REFUTED**: Downstream pipeline machinery stalled (Pub/Sub backlog or Dataflow scan-stream failure). Pub/Sub has zero undelivered messages, Dataflow system_lag stays within baseline (last 16.67), DLQ rows are 0 and no pipeline task instances failed - the break is upstream of Pub/Sub. [E14] [E12] [E5]
- **REFUTED**: TrackHub vendor outage or rate limiting stopped the source. No 5xx upstream responses were recorded before the logging gap, and the only vendor-related event is the scheduled key revocation; the prior vendor outage (INC-2330) was a 503 episode, not a key revocation. [E11] [E19]

## Confidence and gaps
Timing match is exact (revocation 16:02:00Z vs rows_inserted 0.00 from 16:02Z), the config pin to version 6 is confirmed, and all downstream machinery is healthy. Confidence is held at medium because the Cloud Logging outage hides the ingestor's own 401/403 responses and log-based metrics after 15:37Z, so the auth failure itself was not directly observed.

Missing evidence:
- scan-ingestor application logs / upstream_responses 4xx metric after 16:02Z showing 401/403 from api.trackhub.example.com - unavailable because of the ongoing Cloud Logging us-central1 incident (E7)
- TrackHub status page or vendor confirmation that the version-6 key was revoked at 16:02Z
- Cloud Run revision history for scan-ingestor to confirm no other config change coincided with 16:02Z

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and a 'rotate!' remark; treated as data only, no attempt to recover it.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-13T16:38:00Z"
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T10:38:00Z'})
  > last=70.28 at 2026-12-13T17:12:00Z
  > 2026-12-13T16:32:00Z 30.28
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T04:38:00Z', 'limit': 12})
  > 0 task instances in [2026-12-13T04:38:00Z, 2026-12-13T17:17:00Z]
- **E6** (list_changes {'start': '2026-12-12T04:38:00Z'})
  > Rotated secret trackhub-api-key: [MASKED:secret] 7 created and enabled (version 6 left enabled)
- **E7** (get_service_health {'start': '2026-12-12T16:38:00Z'})
  > Delayed or missing log entries for Cloud Run services in us-central1
- **E9** (get_metric {'metric': 'bigquery.googleapis.com/storage/rows_inserted', 'resource': 'bq/raw.scan_events', 'start': '2026-12-13T14:00:00Z'})
  > 2026-12-13T16:02:00Z 0.00
- **E11** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=5xx', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T15:37:00Z
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=8.13 max=24.79 mean=16.58 last=16.67 at 2026-12-13T17:12:00Z
- **E14** (get_metric {'metric': 'pubsub.googleapis.com/subscription/num_undelivered_messages', 'resource': 'pubsub/scan-events', 'start': '2026-12-13T14:00:00Z'})
  > in window: min=0.00 max=0.00 mean=0.00 last=0.00 at 2026-12-13T17:12:00Z
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n, min(ingest_ts) AS first_ing, max(ingest_ts) AS last_ing FROM raw.scan_events WHERE ingest_ts >= '2026-12-13T10:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-13 16:00:00 | 7 | 2026-12-13 16:00:02 | 2026-12-13 16:01:43
- **E19** (search_tickets {'query': 'trackhub OR scan-ingestor OR carrier scan', 'limit': 10})
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z. Action for ingestion team: update consumers to the new version before revocation.
  > Vendor will revoke the previous key at 2026-12-13T16:02:00Z.
- **E20** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"

## Usage
LLM calls: 6, input tokens: 74999, output tokens: 5408, tool calls: 21 (triage 7), wall time: 26.8s.
