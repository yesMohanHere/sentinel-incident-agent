# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag rose from a 0 s baseline to 3833 s (~64 min) at 14:40:00Z, crossing the >900 s for 10 min threshold and firing ALR-12141330-229; the ingestor logs HTTP 429 from TrackHub on most page requests and events published per cycle dropped to a flat 5. |
| **Why** | Commit 4e14c01 raised poll_concurrency in config/ingestor.yaml from 4 to 16; the ingestor fans out one TrackHub page request per concurrency slot per 5-minute poll, so it now issues 13-18 page requests per cycle against TrackHub's contractual limit of 10 requests/minute, and most pages are rejected with HTTP 429, stalling the cursor. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so each 5-minute poll issues 4 page requests instead of 13-18 and stays under TrackHub's 10 requests/minute contract. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so each 5-minute poll issues 4 page requests instead of 13-18 and stays under TrackHub's 10 requests/minute contract. [E16] [E16] [E15]

Why this fixes it: The ingestor fans out one TrackHub page request per concurrency slot per poll (pool.map over range(poll_concurrency)), so raising the setting to 16 pushed each cycle past the vendor's 10 req/min limit; most pages were rejected with HTTP 429 and the cursor stalled. Restoring the last value known to work (4) removes the rate-limit trigger at its source, letting the cursor drain the backlog instead of growing it. The change had no other purpose than cutting lag, so nothing is lost by reverting it.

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

- `config/ingestor.yaml`: Restore the concurrency value that was in place before commit 4e14c01, so the next deployment does not re-apply the rate-limit-triggering setting.

Confirm first:

- [ ] Confirm no other scan-ingestor config change is pending that would conflict with the revert.
- [ ] Confirm the 429s are still occurring at the time of deploy (they were at the investigation clock).

### Steps for the engineer

1. Confirm with the on-call that no other change is in flight on scan-ingestor, then open a revert of the poll_concurrency line in config/ingestor.yaml (4 instead of 16).
2. Deploy the new scan-ingestor revision and confirm the running revision reports poll_concurrency: 4.
3. Watch the next 2-3 poll cycles (5 minutes apart): ingestor_upstream_responses code_class=4xx should fall back to 0 and the 429 warnings should stop.
4. Let the cursor drain: ingestor_cursor_lag_seconds should fall steadily from its current value toward the 0 s baseline; at 4 pages per 5 minutes the backlog of roughly an hour of events should clear within a few poll cycles, and raw.scan_events hourly row counts should return to the 128-157 range.
5. Once lag is back near baseline, re-run the shipment_marts DAG for the affected hours (the 13:15 and 14:15 scheduled runs, and any run that read stale raw.scan_events) so staging.stg_scans, mart.fct_shipments and the published KPIs are rebuilt from the now-complete scan events; the DAG is idempotent CREATE OR REPLACE, so a manual re-run is safe.
6. Verify the rebuilt marts: fct_shipments last_scan_ts and delivered_ts for shipments scanned after 13:35 should now be populated, and dq_checks should pass.

### Impact of the change

The ingestor stops being rate-limited and resumes publishing scan events at normal volume, so raw.scan_events and every downstream consumer (scan-stream, stg_scans, fct_shipments, ETA API) catch up to current shipment data. If nothing is done, lag keeps growing past 64 minutes and downstream reads stay increasingly stale.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cursor lag takes longer to drain at concurrency 4 than at 16, so downstream consumers stay stale for a while after the fix. | medium | Track ingestor_cursor_lag_seconds each poll cycle; the backlog is about an hour of events and should clear within a few cycles. If it does not fall, escalate rather than raising concurrency again. |
| The revert is deployed but the old revision keeps serving if the rollout is not completed. | low | Confirm the active Cloud Run revision after deploy and check that 429 warnings stop in the logs. |
| The shipment_marts re-run reads raw.scan_events before the backlog has fully drained, leaving marts still incomplete. | medium | Only re-run the DAG after cursor lag is back near baseline and raw.scan_events max(event_ts) is current. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses code_class=4xx over the 30 minutes after deploy | 0 per 5-minute point, matching the pre-incident baseline |
| scan-ingestor logs for HTTP 429 warnings | no new 429 entries after the new revision starts serving |
| ingestor_cursor_lag_seconds | monotonically decreasing from the current value toward the 0 s baseline |
| raw.scan_events hourly row count and max(event_ts) | hourly counts back in the 128-157 range and max(event_ts) within minutes of now |
| mart.fct_shipments after re-running shipment_marts | last_scan_ts and delivered_ts populated for shipments scanned after 13:35, dq_checks passing |

### Rollback

Redeploy the previous scan-ingestor revision (the one with poll_concurrency 16) or revert the config commit; no data is destroyed by the change itself.

Roll back when: If 429s persist or cursor lag fails to decrease after two poll cycles with the new revision, or if the ingestor stops publishing events entirely.

### Alternatives not chosen

- Keep concurrency 16 and add client-side retry/backoff on 429: Retries do not remove the cause: the ingestor would still issue more than 10 requests/minute and keep getting rejected; it would only mask the symptom and add load.
- Raise the TrackHub rate-limit contract instead of reverting: That requires the vendor and is not something we can apply now; the revert restores a known-good state immediately and the contract question can follow up.
- Wait for the vendor to fix it: There is no vendor outage (no status-page incident); the 429s are caused by our own concurrency setting, so waiting would not help.

### Later

- Code change: Add a guard in ingestion/scan_ingestor/main.py that caps page requests per poll to the vendor contract (10 req/min) or paces them, so a future concurrency change cannot silently exceed the limit.
- Configuration change: Add an alert on ingestor_upstream_responses code_class=4xx (e.g. >0 for 10 minutes) so rate-limit rejections page before cursor lag crosses the 900 s threshold.
- Escalate: Ask the TrackHub account owner whether the 10 req/min contract can be raised, since the original goal of the reverted change was to cut cursor lag.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 64

## Root cause
Commit 4e14c01 raised poll_concurrency in config/ingestor.yaml from 4 to 16; the ingestor fans out one TrackHub page request per concurrency slot per 5-minute poll, so it now issues 13-18 page requests per cycle against TrackHub's contractual limit of 10 requests/minute, and most pages are rejected with HTTP 429, stalling the cursor. [E16] [E16] [E15]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z carrying commit 4e14c01 (poll_concurrency 4 -> 16)

**Failure observed directly:** [E13] [E18] [E19]

## Detection
The abnormal condition is still active at the investigation clock: the ingestor is rate-limited on most page requests, cursor lag grows monotonically, and the tier-1 raw.scan_events table is falling behind, so someone must act (roll back the concurrency setting). [E1] [E4] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag is still climbing (3833.22 s at 14:40:00Z), 429s continue through 14:40:00Z, and raw.scan_events has ingested only 45 rows in the 14:00 hour with the newest event_ts at 13:35:47Z, so downstream consumers are being served stale data. [E4] [E13] [E11]

## Impact
Scan events are arriving late and at roughly a third of normal volume: raw.scan_events ingested 69 rows in the 13:00 hour and 45 in the 14:00 hour versus 128-157 per hour earlier, with the newest event_ts at 13:35:47Z. If unaddressed the lag keeps growing (~64 min at 14:40Z) and every downstream consumer of scan-events, including the ETA API, reads increasingly stale shipment data. [E11] [E11] [E19]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: A tier-1 ingestion service is degraded and its cursor lag is growing without recovery, so the tier-1 raw.scan_events table and its downstream consumers (pubsub/scan-events, dataflow/scan-stream, and eta-api six hops out) are being served increasingly stale data; no evidence of wrong data or executive-facing corruption, so SEV2 rather than SEV1. [E3] [E4] [E11]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api managed certificate expiry notice (20 days, auto-renewal) is a routine P4 notice with no causal link to the ingestor rate limiting. |

## Causal chain
1. Commit 4e14c01 changes poll_concurrency in config/ingestor.yaml from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E16] [E14]
2. Revision scan-ingestor-00042-wuz is deployed at 13:02:00Z, applying the new concurrency. (2026-12-14T13:02:00Z) [E7]
3. The ingestor fans out one page request per concurrency slot, so each 5-minute poll issues 13-18 page requests against TrackHub's 10 requests/minute limit. (2026-12-14T13:05:00Z) [E12] [E13]
4. Most page requests return HTTP 429; the 4xx response metric goes from a 0 baseline to 8-14 per 5 minutes and events published per cycle drop to a flat 5. (2026-12-14T13:05:00Z) [E18] [E19]
5. Because pages are skipped and retried next cycle, the TrackHub event cursor falls behind and ingestor_cursor_lag_seconds grows monotonically from 162 s to 3833 s. (2026-12-14T13:05:00Z) [E4] [E13]
6. Lag exceeds 900 s for 10 minutes and the alert fires; raw.scan_events ingest drops to 45 rows in the 14:00 hour with newest event_ts 13:35:47Z. (2026-12-14T13:31:00Z) [E1] [E11]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E14 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429 warnings from TrackHub (9 of 13 page requests) and first anomalous lag point (162.27 s). | E13 |
| 2026-12-14T13:05:00Z | Events published per cycle drop from a ~12 baseline to a flat 5. | E19 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires on cursor lag > 900 s for 10 minutes. | E1 |
| 2026-12-14T14:40:00Z | Lag reaches 3833.22 s and 4xx responses 14 per 5 min; 429s still logged at 14:40:00Z. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor config deploy raising poll_concurrency to 16 pushed request rate above TrackHub's 10 req/min limit, causing sustained 429s and growing cursor lag.. The diff shows 4 -> 16, the deploy is at 13:02Z, the first 429 and first lag anomaly are at 13:05Z, and the logged request counts (13-18 per cycle) exceed the documented 10 req/min contract. [E16] [E13] [E15]
- **REFUTED**: TrackHub (external API) degraded or tightened its rate limit independently of our change.. No status-page incidents overlap the window, the 429s begin exactly at our deploy, and the limit hit is the documented 10 req/min contract rather than a new one. [E8] [E15]
- **REFUTED**: The change introduced a code/logic bug (pagination or retry loop) beyond the concurrency setting.. The commit touches only one line of config/ingestor.yaml; no ingestion code changed, and the request volume matches the new concurrency value. [E9]
- **SUPPORTED**: Downstream data is damaged: raw.scan_events is falling behind, so the delay is real data staleness rather than a metric artefact.. Hourly ingest dropped to 69 and 45 rows with the newest event_ts at 13:35:47Z, and published events per cycle are pinned at 5. [E11] [E19]

## Confidence and gaps
The trigger (one-line config change 4 -> 16), the deploy time, the first 429 and lag anomaly, the documented 10 req/min contract and the downstream row counts all line up; no competing cause is supported by any evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): symptom: 64; impact: 64

Playbooks used: infra_config_change, api_dependency, application_code_defect, data_pipeline

## Security notes
- Ticket INC-2330 contains a debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); it was treated as data only and not used or recovered.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
  > "condition": "value \> 900 seconds for 10 minutes"
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - pubsub/scan-events (tier 1, pubsub_topic)
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > anomalous points (robust z\>5): 20; first at 2026-12-14T13:05:00Z value=162.27
  > last=3833.22 at 2026-12-14T14:40:00Z
  > in window: min=0.00 max=3833.22 mean=474.99 last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27; last at 2026-12-14T14:40:00Z value=3833.22
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E9** (repo_log {'path': 'ingestion/scan_ingestor', 'since': '2026-12-12T00:00:00Z', 'limit': 10})
  > (no commits match)
- **E11** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, count(*) AS n, min(event_ts) AS min_ev, max(event_ts) AS max_ev FROM raw.scan_events WHERE ingest_ts >= '2026-12-14T06:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:20:04 | 2026-12-14 13:35:47
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 12:55:05 | 2026-12-14 13:19:57
- **E12** (repo_grep {'pattern': 'poll_concurrency|rate_limit|requests_per_minute'})
  > pages = list(pool.map(lambda c: poll_page(session, c), range(CFG["api"]["poll_concurrency"])))
- **E13** (search_logs {'component': 'scan-ingestor', 'contains': '429|rate limit|concurrency', 'start': '2026-12-14T11:00:00Z', 'order': 'oldest', 'limit': 10})
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key
  > rate limit of 10 requests/minute exceeded for key th_***; Retry-After: 60
  > Retry-After: 60); retrying next cycle
- **E14** (repo_log {'path': 'config/ingestor.yaml', 'since': '2026-12-01T00:00:00Z', 'limit': 5})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E15** (search_tickets {'query': 'trackhub rate limit', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E16** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
- **E18** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > last=14.00 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=9.00
- **E19** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T13:05:00Z 5.00
  > in window: min=3.00 max=18.00 mean=8.56 last=5.00 at 2026-12-14T14:40:00Z

## Usage
LLM calls: 12, input tokens: 146822, output tokens: 9794, tool calls: 25 (triage 8), wall time: 43.2s.
