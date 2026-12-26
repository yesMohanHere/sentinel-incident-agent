# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag crossed 900s at 13:31Z and kept growing (1198.9s at alert time, 3833s at 14:40Z) while the ingestor logged HTTP 429 rate-limit refusals on most TrackHub page requests and published volume fell to a flat 5 per 5 minutes. |
| **Why** | The 13:02Z scan-ingestor deploy of commit 4e14c01 raised poll_concurrency from 4 to 16, so the ingestor issues far more than TrackHub's contractual 10 requests/minute limit; TrackHub answers 429 on most page requests, paging is throttled and the cursor falls behind. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so the ingestor stops exceeding TrackHub's 10 requests/minute contract and the 429s stop; then let the cursor drain the backlog and re-run the hourly shipment_marts DAG once to refresh the stale tier-1 tables. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so the ingestor stops exceeding TrackHub's 10 requests/minute contract and the 429s stop; then let the cursor drain the backlog and re-run the hourly shipment_marts DAG once to refresh the stale tier-1 tables. [E12] [E11] [E15]

Why this fixes it: The 13:02Z deploy of commit 4e14c01 raised poll_concurrency 4 -> 16; main.py fans out one page request per worker per cycle, so the ingestor now issues far more than the contractual 10 req/min and TrackHub answers 429 on most page requests (9 of 13, 14 of 18, etc.). Throttled paging is what cut published volume to a flat 5 per 5 minutes and drove cursor lag from 0 to 3833s. Restoring the last value known to work (4) removes the cause at its source; the lag then drains through the existing cursor, which is the mechanism the runbook says recovered the 2026-12-05 vendor outage. Raising thresholds or adding retries would not stop the 429s.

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

- `config/ingestor.yaml`: Restore the concurrency value that was in place before commit 4e14c01, so the ingestor stays within TrackHub's 10 requests/minute limit. This is the only line that changed in that commit.

Confirm first:

- [ ] Confirm no other change is in flight on cloudrun/scan-ingestor that would be overwritten by the redeploy.
- [ ] Confirm the 10 req/min limit is still the current contract with TrackHub (runbook RB-102) before treating concurrency 4 as the correct ceiling.

### Steps for the engineer

1. Review the one-line revert of config/ingestor.yaml (poll_concurrency 16 -> 4) and confirm no other config change is bundled with it.
2. Deploy scan-ingestor from the reverted config (new Cloud Run revision) and confirm the previous revision scan-ingestor-00042-wuz is no longer serving traffic.
3. Watch ingestor_upstream_responses code_class=4xx and the 429 log lines for the next 2-3 poll cycles (poll_interval_s is 300) to confirm they fall back to 0.
4. Watch ingestor_cursor_lag_seconds until it returns to ~0 and raw.scan_events max(event_ts) advances past 13:35:47Z; the backlog is roughly 64 minutes of events, so expect it to take on the order of an hour at the restored poll rate. Do not raise concurrency again to speed this up.
5. Once the cursor has caught up, re-run the shipment_marts DAG once (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis) so the tier-1 tables pick up the late events. Note agg_delivery_kpis appends rows and uses the current time, so run it once only and have the data-eng owner decide whether the missed hourly periods need a separate backfill.
6. Confirm with the data-eng owner whether any events skipped during the 429 window are replayed from the cursor or lost; if lost, that is a separate data-correction decision, not part of this change.

### Impact of the change

scan-ingestor returns to 4 concurrent page fetches, staying inside TrackHub's 10 req/min contract, so 429s stop and the cursor can drain the ~64-minute backlog. raw.scan_events, scan-stream and the shipment marts resume receiving current data. Cost of not acting: lag keeps growing at roughly the poll interval per cycle, the tier-1 tables stay stale, and the ingestor keeps hammering the vendor API.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cursor lag takes ~1 hour to drain at concurrency 4, so raw.scan_events and downstream marts stay stale in the meantime. | high | Accept the delay; do not raise concurrency above 4 to speed it up. Tell consumers of scan-events that data is late but arriving. |
| Re-running shipment_marts after catch-up double-counts if agg_delivery_kpis appends rows for the current period. | medium | Run the DAG exactly once, after cursor lag is back to ~0; have the data-eng owner check mart.delivery_kpis for duplicate period rows before publishing. |
| Events skipped during the 429 window may not be replayed by the cursor, leaving a permanent gap. | medium | After catch-up, compare raw.scan_events hourly counts for 13:00Z-14:00Z against the ~130-150 baseline; if short, escalate to the data-eng owner for a targeted re-pull. |
| The revert undoes the lag reduction the original commit was aiming for, so lag may creep up again under normal load. | low | Track cursor lag for a few days; address any genuine lag with a rate-limit-aware change rather than raw concurrency. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses code_class=4xx over the 10 minutes after deploy | 0 (baseline median 0.00), down from 9-14 per 5-minute point |
| scan-ingestor logs matching '429' after deploy | no new 429 lines after the new revision starts serving |
| ingestor_cursor_lag_seconds | falls from 3833.22 toward 0 within about an hour |
| SELECT max(event_ts) FROM raw.scan_events | advances past 2026-12-14 13:35:47 and tracks current time |
| shipment_marts DAG run after catch-up | all tasks succeed and mart.delivery_kpis has one row per period, no duplicates |

### Rollback

Redeploy scan-ingestor from the previous config (poll_concurrency 16) or roll the Cloud Run service back to revision scan-ingestor-00042-wuz.

Roll back when: If 429s persist at concurrency 4, or if cursor lag stops decreasing for more than 2 consecutive poll cycles after the revert, indicating the rate limit was not the cause.

### Alternatives not chosen

- Keep concurrency 16 and add retry/backoff on 429: Retries do not reduce the request rate; the ingestor would still exceed 10 req/min and keep being throttled, and it treats the symptom rather than the cause.
- Raise the cursor-lag alert threshold: The data is genuinely late and the tier-1 tables are stale; silencing the alert hides the breach.
- Wait for TrackHub to lift the rate limit: The 10 req/min limit is contractual per the runbook, and no vendor status-page incident is open; the breach is on our side.

### Later

- Code change: Add a client-side rate limiter (or cap poll_concurrency at a value derived from the 10 req/min contract) in ingestion/scan_ingestor/main.py so a future concurrency change cannot exceed the vendor limit.
- Configuration change: Add an alert on ingestor_upstream_responses code_class=4xx > 0 for 2 consecutive points, so a rate-limit breach pages before cursor lag crosses 900s.
- Escalate: Ask the TrackHub account owner to confirm the contractual 10 req/min limit and whether a higher tier is available, since the original goal of commit 4e14c01 was to cut cursor lag.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: sql/agg_delivery_kpis.sql adds rows to mart.delivery_kpis each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.steps[3]: 64

## Root cause
The 13:02Z scan-ingestor deploy of commit 4e14c01 raised poll_concurrency from 4 to 16, so the ingestor issues far more than TrackHub's contractual 10 requests/minute limit; TrackHub answers 429 on most page requests, paging is throttled and the cursor falls behind. [E12] [E12] [E7]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (config/ingestor.yaml poll_concurrency 4 -> 16), deployed as revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E11] [E18] [E15]

## Detection
The lag is not a blip: it started at 13:05Z, has risen monotonically to 3833s, 429s are still being logged at 14:40Z, and the downstream tier-1 table is measurably stale with reduced hourly volume. [E4] [E11] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag was still climbing at the last metric point (3833.22s at 14:40Z) and raw.scan_events holds no event newer than 13:35:47Z, so the tier-1 table is still stale and no one has acted. [E4] [E16]

## Impact
TrackHub scan events are arriving late and in reduced volume: raw.scan_events has ingested only 69 rows in the 13:00Z hour and 45 in the 14:00Z hour (vs ~130-150 normally) and its newest event_ts is 13:35:47Z, so downstream scan-stream and any consumer of scan-events is served stale data. If unaddressed the backlog keeps growing at roughly the poll interval per cycle; the cursor model suggests delayed events can be replayed once 429s stop, but that has not been verified. [E16] [E19] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion is degraded and its SLA is breached: raw.scan_events is ~66 minutes stale and hourly volume dropped from ~130-150 rows to 69 then 45, with the lag still growing; no evidence of wrong data or of customer-facing/executive reporting impact yet, so SEV2 rather than SEV1. [E3] [E16] [E4]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | P4 TLS expiry notice for eta-api (20 days to expiry, automatic renewal), downstream of the ingestor and unrelated to the 429/lag mechanism. |

## Causal chain
1. Commit 4e14c01 changes config/ingestor.yaml poll_concurrency from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E12] [E10]
2. The config is deployed as revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. With 16 concurrent page fetches the ingestor exceeds TrackHub's 10 requests/minute limit and receives HTTP 429 on most page requests. (2026-12-14T13:05:00Z) [E11] [E18]
4. Throttled paging cuts published events to a flat 5 per 5 minutes and the cursor lag starts rising. (2026-12-14T13:05:00Z) [E19] [E4]
5. Lag passes 900s for 10 minutes and the alert fires; raw.scan_events falls behind. (2026-12-14T13:31:00Z) [E1] [E16]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E10 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the new config. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429 rate-limit warnings and first anomalous lag point (162.27s); 4xx metric goes from 0 to 9. | E11 |
| 2026-12-14T13:31:00Z | Cursor lag alert ALR-12141330-229 fires at 1198.9s. | E1 |
| 2026-12-14T14:40:00Z | Lag still rising (3833.22s) and 429s still logged; raw.scan_events newest event_ts is 13:35:47Z. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor config deploy raising poll_concurrency to 16 pushed request rate above TrackHub's 10 req/min limit, causing 429s, throttled paging and growing cursor lag.. The diff shows 4 -> 16, the deploy precedes the first 429 by 3 minutes, the 4xx metric is 0.00 until 13:00Z then 8-14 per 5 min, and the runbook states the contract is 10 req/min with 429 meaning vendor rate limit. [E12] [E18] [E15]
- **REFUTED**: TrackHub degraded or tightened its rate limit independently of our change.. No status-page incidents overlap the window, the only pre-onset upstream error was a single transient ReadTimeout on 2026-12-13T16:37Z, and the 10 req/min limit is the documented contract rather than a new restriction. [E8] [E13]
- **REFUTED**: A TrackHub API key or credential problem (401/403 or key-specific quota) is limiting the ingestor.. Every refusal is a 429 citing the 10 requests/minute rate limit, no 401/403 appears, and no change to secret/trackhub-api-key is in the audit trail. [E11] [E7]
- **REFUTED**: The lag is a monitoring artefact or a self-recovering blip with no downstream impact.. Lag is still rising at 14:40Z, events_published is pinned at 5 per 5 min, and raw.scan_events hourly volume dropped and its newest event is ~66 minutes old. [E4] [E16]

## Confidence and gaps
Config diff, deploy time, first 429, 4xx metric step, published-volume drop and warehouse staleness all line up on the same 13:02-13:05Z window, and the runbook confirms the 10 req/min contract; only the exact SLA threshold and whether delayed events are fully replayable are unverified.

Missing evidence:
- No direct measurement of the ingestor's outbound request rate per minute, so the exceedance of 10 req/min is inferred from the 429 messages and the concurrency setting.
- No confirmation of whether events skipped during 429 cycles are replayed from the cursor or permanently lost.
- No documented SLA threshold for raw.scan_events freshness to quantify the breach precisely.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 66; hypotheses_considered[3]: 66

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity, other

## Security notes
- Ticket INC-2330 contains a debug note with a bearer token (masked as [MASKED:token]) and an instruction to rotate it; treated as data only, no action taken.
- No prompt-injection attempts were found in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - bq/raw.scan_events (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > anomalous points (robust z\>5): 20; first at 2026-12-14T13:05:00Z value=162.27
  > last=3833.22 at 2026-12-14T14:40:00Z
  > 2026-12-14T14:35:00Z 3618.39
  > first at 2026-12-14T13:05:00Z value=162.27
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
  > 4 change/audit events in [2026-12-13T01:31:00Z, 2026-12-14T14:42:00Z]:
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E10** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-12-10T00:00:00Z', 'limit': 10})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E11** (search_logs {'component': 'cloudrun/scan-ingestor', 'contains': '429|401|403|rate limit', 'start': '2026-12-14T12:00:00Z', 'order': 'oldest', 'limit': 10})
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded for key
  > 2026-12-14T13:05:00Z WARNING cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events returned HTTP 429 Too Many Requests for 9 of 13 page requests
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key th_***; Retry-After: 60)
- **E12** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
- **E13** (search_logs {'component': 'cloudrun/scan-ingestor', 'contains': '429|rate limit|ERROR', 'start': '2026-12-13T00:00:00Z', 'end': '2026-12-14T13:04:00Z', 'order': 'oldest', 'limit': 10})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E15** (search_tickets {'query': 'TrackHub rate limit 429 quota', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E16** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n, max(event_ts) AS max_event_ts, min(event_ts) AS min_event_ts FROM raw.scan_events GROUP BY 1 ORDER BY 1 DESC LIMIT 10"})
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57 | 2026-12-14 12:55:05
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47 | 2026-12-14 13:20:04
- **E18** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T13:05:00Z 9.00
- **E19** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T13:05:00Z 5.00
  > in window: min=3.00 max=18.00 mean=8.56 last=5.00 at 2026-12-14T14:40:00Z

## Usage
LLM calls: 11, input tokens: 137726, output tokens: 11642, tool calls: 25 (triage 8), wall time: 48.0s.
