# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag rose monotonically from 162 s at 13:05 to 3833 s at 14:40, with TrackHub returning HTTP 429 on most page requests and published events capped at 5 per 5-minute window; the alert fired at 13:31 with lag 1198.9 s. |
| **Why** | The config change raising poll_concurrency from 4 to 16 in config/ingestor.yaml made scan-ingestor issue up to 16 concurrent page requests per poll cycle, exceeding TrackHub's contractual limit of 10 requests/minute; TrackHub answered HTTP 429 for most pages, capping published events and letting the cursor lag grow. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so it stops exceeding TrackHub's 10 requests/minute limit and the cursor can catch up. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so it stops exceeding TrackHub's 10 requests/minute limit and the cursor can catch up. [E18] [E18] [E11]

Why this fixes it: The 429s, the flat 5-events-per-window throughput and the monotonic lag all begin at the 13:05 poll after revision scan-ingestor-00042-wuz was deployed with poll_concurrency 16. The ingestor issues one page request per worker per poll cycle, so 16 workers per 300 s cycle exceeds the contractual 10 req/min limit; restoring the last value known to work (4) removes the throttling at its source, and the cursor-based poller then drains the backlog on its own. Raising a threshold or adding retries would not fix the wrong (throttled) data.

Component: `cloudrun/scan-ingestor` (owner: ingestion). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/config/ingestor.yaml
+++ b/config/ingestor.yaml
@@ -5,7 +5,7 @@
   secret_version: "6"
   page_size: 500
   timeout_s: 20
-  poll_concurrency: 16
+  poll_concurrency: 4
 poll_interval_s: 300
 pubsub:
   topic: scan-events
````

- `config/ingestor.yaml`: Restore the concurrency value that was in place before commit 4e14c01, so each poll cycle stays within TrackHub's 10 requests/minute limit.

Confirm first:

- [ ] Confirm no other change to config/ingestor.yaml or scan-ingestor has been deployed since revision scan-ingestor-00042-wuz, so the revert is the only delta.
- [ ] Confirm with the TrackHub contract owner that 10 requests/minute is still the applicable limit.

### Steps for the engineer

1. Review the one-line revert in config/ingestor.yaml and confirm no other config key changed since the 13:02 revision.
2. Merge and deploy scan-ingestor (new Cloud Run revision) with poll_concurrency: 4; confirm the revision is serving traffic.
3. Watch ingestor_upstream_responses code_class=4xx and the 429 warnings in scan-ingestor logs for two poll cycles (about 10 minutes) to confirm they stop.
4. Let the cursor drain: watch ingestor_cursor_lag_seconds fall from 3833 s toward 0 and ingestor_events_published return to the ~12 per 5-minute baseline; expect the backlog of events from about 13:35 onward to take roughly the lag duration to clear.
5. Once lag is near zero, check raw.scan_events for the gap window (MAX(ingest_ts) advancing past the incident, no duplicate event_ids) and then re-run the shipment_marts DAG once so staging.stg_scans, mart.fct_shipments and mart.delivery_kpis reflect the late events.
6. Do not re-run agg_delivery_kpis more than once: it inserts a row per run stamped with CURRENT_TIMESTAMP(), so repeated runs add duplicate kpi_hour rows for the current hour and none for the missed hours.

### Impact of the change

scan-ingestor returns to its pre-change request rate, TrackHub stops returning 429, and events from about 13:35 onward flow into raw.scan_events and downstream marts again. Until the revert is deployed, lag keeps growing at roughly 5 events per 5 minutes of throughput and consumers keep reading stale data.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The backlog drains slower than expected because TrackHub's rate-limit window is still saturated from the 16-worker revision. | low | Wait two poll cycles after the new revision is live before judging; the 429 count should drop to zero first, then lag should fall. |
| Re-running shipment_marts while the cursor is still catching up produces a mart snapshot that is still missing late events. | medium | Only re-run the DAG after ingestor_cursor_lag_seconds is near zero and raw.scan_events MAX(ingest_ts) has advanced past the incident window. |
| Repeating agg_delivery_kpis inserts duplicate rows for the current hour because it uses CURRENT_TIMESTAMP(). | medium | Run the DAG at most once after recovery; treat the missed hours as a gap and backfill them only with an explicit-hour query. |

### How to validate it

| Check | Expected |
|---|---|
| scan-ingestor logs for 'HTTP 429 Too Many Requests' after the new revision is live | no new 429 warnings over two consecutive poll cycles (about 10 minutes) |
| ingestor_upstream_responses code_class=4xx metric | returns to the 0.00 baseline instead of 9-14 per 5-minute point |
| ingestor_cursor_lag_seconds metric | falls from 3833 s toward 0 over the following poll cycles |
| ingestor_events_published metric | returns to the ~12 per 5-minute baseline from the flat 5.00 |
| raw.scan_events MAX(ingest_ts) and COUNT(DISTINCT event_id) vs COUNT(*) | ingest_ts advances past the incident window and no duplicate event_ids appear |

### Rollback

Redeploy the previous Cloud Run revision scan-ingestor-00042-wuz (poll_concurrency 16) from the Cloud Run revision list, or revert the config commit and redeploy.

Roll back when: 429s do not stop within two poll cycles of the new revision, or lag stops falling and starts rising again.

### Alternatives not chosen

- Keep poll_concurrency at 16 and add retry/backoff on 429 responses: Retries do not remove the cause: the ingestor would still request more than the contractual 10 requests/minute and would keep being throttled, just with more noise.
- Raise the cursor-lag alert threshold so the alert stops firing: The alert is correct; the data is genuinely late. Raising the threshold hides the symptom and leaves consumers on stale data.
- Escalate to TrackHub for a rate-limit increase: The contract is 10 requests/minute and the ingestor was working at 4 workers; a vendor change is slower than reverting our own config and is not needed to restore throughput.

### Later

- Code change: Add a rate limiter or a hard cap in ingestion/scan_ingestor/main.py so poll_concurrency cannot exceed the vendor's 10 requests/minute contract, and add a check that fails the deploy if the configured concurrency would breach it.
- Configuration change: Add an alert on ingestor_upstream_responses code_class=4xx (429) so vendor throttling pages before cursor lag crosses 900 s.
- Data correction: Decide with the dashboard owner whether the missed hourly mart.delivery_kpis rows for the incident hours should be backfilled; the job stamps CURRENT_TIMESTAMP(), so a backfill needs a one-off query with explicit kpi_hour values rather than re-running the DAG.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

## Root cause
The config change raising poll_concurrency from 4 to 16 in config/ingestor.yaml made scan-ingestor issue up to 16 concurrent page requests per poll cycle, exceeding TrackHub's contractual limit of 10 requests/minute; TrackHub answered HTTP 429 for most pages, capping published events and letting the cursor lag grow. [E18] [E18] [E11]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (poll_concurrency 4 -> 16), deployed as revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E5] [E16] [E17]

## Detection
The lag threshold was genuinely crossed and the condition is still worsening at the investigation clock: the ingestor is throttled by TrackHub 429s, publishing a flat 5 events per 5 minutes, and the newest data in raw.scan_events is about an hour old. Someone must revert the concurrency setting to restore throughput. [E1] [E17] [E5]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag was still climbing at the last metric point (3833.22 s at 14:40) with 429s continuing through 14:40, and raw.scan_events holds only events up to 13:35, so consumers are still being served stale data. [E4] [E16] [E15]

## Impact
Events from roughly 13:35 onward are not yet in raw.scan_events; hourly ingested rows fell from 141 (12:00) to 69 (13:00) to 45 (14:00). Because ingestion is cursor-based, events are late rather than lost, and 114 rows / 114 distinct event_ids since 13:00 show no duplication. If unaddressed, the backlog keeps growing at roughly 5 events per 5 minutes of throughput against normal volume. [E15] [E19] [E17]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion path (scan-ingestor -> pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events) is degraded: about an hour of scan events is not yet ingested, lag is still growing past the 900 s threshold, and downstream consumers read stale data. No evidence of data loss or duplication, and the cursor allows catch-up once the setting is reverted. [E3] [E4] [E15]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (20 days left, auto-renewal) is a routine P4 notice on a different component and is not explained by the ingestor concurrency change. |

## Causal chain
1. Commit 4e14c01 raises poll_concurrency in config/ingestor.yaml from 4 to 16. (2026-12-14T12:02:00Z) [E18] [E12]
2. The config is deployed as Cloud Run revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. With 16 concurrent page requests per poll, TrackHub rejects most pages with HTTP 429 because the 10 requests/minute limit is exceeded. (2026-12-14T13:05:00Z) [E5] [E16]
4. Published events drop to a flat 5 per 5-minute window, so the cursor falls behind. (2026-12-14T13:05:00Z) [E17] [E4]
5. Cursor lag exceeds 900 s for 10 minutes and the alert fires; lag keeps rising to 3833 s by 14:40. (2026-12-14T13:31:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit raises poll_concurrency from 4 to 16 in config/ingestor.yaml | E18 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429s from TrackHub and first anomalous cursor lag point (162.27 s) | E4 |
| 2026-12-14T13:05:00Z | Published events drop to a flat 5 per 5-minute window | E17 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires with lag 1198.9 s | E1 |
| 2026-12-14T14:40:00Z | Last metric point: lag 3833.22 s, 4xx responses 14, still rising | E4 |
| 2026-12-14T14:44:15Z | raw.scan_events still receiving rows, but newest event_ts is 13:35:47 | E19 |

## Hypotheses considered
- **SUPPORTED**: Our config change raising poll_concurrency to 16 pushed request rate above TrackHub's 10 req/min limit, causing 429s and growing cursor lag. The diff shows 4 -> 16, the deploy is at 13:02, 429s and the 4xx metric start at 13:05 after a 24h zero baseline, and published events drop to a flat 5 per window at the same time. [E18] [E16] [E17]
- **REFUTED**: TrackHub vendor outage or unilateral throttling independent of our change. No status-page incidents overlap the window, and the 429 message cites the 10 requests/minute limit being exceeded by our own page requests, which only began after the concurrency change. [E8] [E5]
- **REFUTED**: Ingestion machinery stalled independently of request rate. No failed pipeline runs, and the ingestor is still publishing events (flat 5 per window) and still writing rows to raw.scan_events; the stall is throttling, not a stuck scheduler. [E6] [E19]
- **REFUTED**: Credential or key problem on trackhub-api-key. The refusals are HTTP 429 rate limits, not 401/403, and the runbook maps 429 to vendor rate limit rather than credentials. [E11] [E5]

## Confidence and gaps
The trigger (poll_concurrency 4 -> 16), the apply time (13:02), the first 429s and 4xx metric movement (13:05), the throughput cap (5 per window) and the lag curve all align to the minute, and competing causes are excluded by status pages, runbook mapping and absence of failed runs.

Playbooks used: infra_config_change, api_dependency, data_pipeline, auth_permissions_connectivity

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and an instruction to rotate it; treated as data only, not acted on.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > Ingestor is more than 15 minutes behind the TrackHub event cursor.
  > "observed_value": 1198.9
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - pubsub/scan-events (tier 1, pubsub_topic)
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded
  > returned HTTP 429 Too Many Requests for 13 of 17 page requests (rate limit of 10 requests/minute exceeded
  > rate limit of 10 requests/minute exceeded
  > returned HTTP 429 Too Many Requests
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-14T01:31:00Z', 'limit': 12})
  > 0 task instances in [2026-12-14T01:31:00Z, 2026-12-14T14:42:00Z]
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping
- **E11** (search_tickets {'query': 'trackhub rate limit 429 poll_concurrency', 'limit': 10})
  > 429 =\> vendor rate limit (contract: 10 req/min)
  > 401/403 =\> credentials
- **E12** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-30d', 'limit': 10})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E15** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS hr, COUNT(*) AS rows, MIN(event_ts) AS min_event_ts, MAX(event_ts) AS max_event_ts FROM raw.scan_events GROUP BY 1 ORDER BY 1 DESC LIMIT 10"})
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:20:04 | 2026-12-14 13:35:47
  > 2026-12-14 12:00:00 | 141 | 2026-12-14 11:55:17 | 2026-12-14 12:54:52
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > last=14.00 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=9.00
  > baseline (24h before window start): median=0.00 MAD=0.00 n=288
- **E17** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T14:40:00Z 5.00
  > 2026-12-14T13:05:00Z 5.00
- **E18** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
- **E19** (query_warehouse {'sql': "SELECT COUNT(*) AS total_rows, COUNT(DISTINCT event_id) AS distinct_events, MAX(ingest_ts) AS last_ingest FROM raw.scan_events WHERE ingest_ts >= '2026-12-14T13:00:00Z'"})
  > 114 | 114 | 2026-12-14 14:44:15

## Usage
LLM calls: 11, input tokens: 128450, output tokens: 10730, tool calls: 25 (triage 8), wall time: 48.0s.
