# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag against the TrackHub event cursor rose from 0 to 3833 s (alert fired at 1198.9 s), with HTTP 429 rate-limit warnings on 8-14 of 13-18 page requests per cycle and published events flat at 5 per cycle; raw.scan_events is stale at 13:35:47Z. |
| **Why** | The scan-ingestor config was changed to poll_concurrency: 16 (from 4) and deployed at 13:02Z. The ingestor fans out one TrackHub page request per worker with no client-side rate limiter, so each cycle issues 13-18 requests against TrackHub's contracted limit of 10 requests/minute, and 8-14 of them are rejected with HTTP 429; most pages are dropped each cycle, published events fall to 5 per cycle and the cursor falls behind. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and deploy a new scan-ingestor revision, so each poll cycle stays within TrackHub's 10 requests/minute contract instead of being throttled with HTTP 429. **(PROPOSED, NOT APPLIED)** |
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

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and deploy a new scan-ingestor revision, so each poll cycle stays within TrackHub's 10 requests/minute contract instead of being throttled with HTTP 429. [E19] [E10] [E20]

Why this fixes it: The ingestor uses poll_concurrency directly as ThreadPoolExecutor max_workers and issues one TrackHub page request per worker with no client-side limiter, so 16 workers produce 13-18 requests per cycle against a 10 req/min key limit; 8-14 are rejected with 429, published events fall to a flat 5 per cycle and the cursor falls behind. Restoring the value that ran before the 13:02Z deploy removes the fan-out that exceeds the vendor limit, so pages are no longer dropped and the backlog can drain from the cursor. The change's stated goal (cut cursor lag) addressed no observed problem: lag was flat until the first anomaly at 13:05Z, three minutes after the deploy.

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

- `config/ingestor.yaml`: Restore the last value known to work (the initial import set 4). 4 workers keeps a cycle at or under the contracted 10 requests/minute; 16 workers produced 13-18 requests per cycle and 8-14 HTTP 429s.

Confirm first:

- [ ] Confirm no other consumer of the trackhub-api-key secret is issuing requests, so the 10 req/min quota is consumed only by scan-ingestor.
- [ ] Confirm the deploy pipeline will pick up the config change and create a new scan-ingestor revision (the config is read at process start).

### Steps for the engineer

1. Review the one-line diff in config/ingestor.yaml: poll_concurrency 16 -> 4, and confirm no other key (secret_version, page_size, poll_interval_s) changed.
2. Commit the revert and deploy a new scan-ingestor Cloud Run revision from it; the config is read at process start, so the running revision scan-ingestor-00042-wuz keeps the old value until a new revision is deployed.
3. Watch ingestor_upstream_responses (code_class=4xx) and ingestor_events_published for two poll cycles (~10 minutes) to confirm 429s stop and throughput returns to baseline.
4. Let the ingestor drain the backlog from its cursor; watch ingestor_cursor_lag_seconds fall and raw.scan_events max event_ts advance past 13:35:47Z. No data was lost, so no re-ingest is needed.
5. Once lag is back near baseline, re-run the shipment_marts DAG for the 13:15 and 14:15 schedule intervals (stg_scans -> fct_shipments -> agg_delivery_kpis -> dq_checks -> publish_kpis), because those runs succeeded against a stale raw.scan_events. The 12:15 run predates the first lag anomaly and is fine.

### Impact of the change

scan-ingestor stops being throttled by TrackHub, published events return to the ~12 per cycle baseline and the cursor backlog drains, so raw.scan_events and its downstream consumers (scan-stream, shipment_marts) stop serving data that is roughly an hour stale. If nothing is done, lag keeps growing (~39 s per minute) and every consumer of raw.scan_events stays increasingly behind; no data is lost because the ingestor resumes from the cursor.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `composer/shipment_marts`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Editing config/ingestor.yaml without deploying a new revision leaves revision scan-ingestor-00042-wuz running with poll_concurrency 16 and the 429s continue. | medium | Treat the commit and the Cloud Run deploy as one step; verify the new revision is serving before checking metrics. |
| Throughput at concurrency 4 is lower than the 16 the change was aiming for, so the backlog drains more slowly than the author intended. | medium | 4 is the value that ran successfully before the deploy and matches the 10 req/min contract; watch cursor lag fall and only revisit concurrency with a rate limiter in place. |
| The 10 req/min key quota is also being consumed by another consumer of trackhub-api-key, so 429s persist at concurrency 4. | low | If 429s continue after the revert, stop and escalate to TrackHub or find the other consumer; do not raise concurrency again. |
| The 13:15 and 14:15 shipment_marts runs already published KPIs computed from stale raw.scan_events, so dashboards show under-counted scans until they are re-run. | high | Re-run those two intervals after lag recovers, in the DAG's task order, and confirm dq_checks passes. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses code_class=4xx on cloudrun/scan-ingestor over the 10 minutes after the new revision serves | 0, matching the 24h baseline of 0.00 (currently 14.00 at 14:40Z) |
| ingestor_events_published on cloudrun/scan-ingestor | back to the ~12 per cycle baseline instead of the flat 5.00 seen since 13:05Z |
| ingestor_cursor_lag_seconds on cloudrun/scan-ingestor | stops climbing and decreases from the 3833.22 s last point |
| SELECT MAX(event_ts) FROM raw.scan_events | advances past 2026-12-14 13:35:47Z and rows_since_1300 grows beyond 100 |
| shipment_marts runs for 13:15 and 14:15 after re-run | all five tasks success and dq_checks passes |

### Rollback

Revert the commit (poll_concurrency back to 16) and deploy a new scan-ingestor revision; no data change is involved.

Roll back when: 429s continue or published events stay at 5 per cycle after the new revision is serving, or lag starts climbing faster than before the revert.

### Alternatives not chosen

- Keep poll_concurrency at 16 and add retries or backoff on 429: Retries do not remove the cause: the fan-out still exceeds the 10 req/min contract every cycle, and the pages dropped each cycle are what starve the cursor.
- Raise the TrackHub rate limit with the vendor: That is a contract change outside this team's control and slower than restoring the value that already worked; it can be pursued later if higher throughput is genuinely needed.
- Wait for the vendor to fix it: There is no vendor outage: the status page shows no incident and the 429s are the contracted limit being exceeded by our own request rate.

### Later

- Code change: Add a client-side rate limiter or 429/Retry-After handling in ingestion/scan_ingestor/main.py so concurrency can never exceed the 10 requests/minute contract.
- Code change: run_once passes range(CFG["api"]["poll_concurrency"]) as cursors, which looks like a pagination defect rather than real fan-out; investigate separately, since raising concurrency was never going to increase throughput.
- Configuration change: Update runbook RB-102 to name poll_concurrency as the first check when upstream_responses shows 429s.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The scan-ingestor config was changed to poll_concurrency: 16 (from 4) and deployed at 13:02Z. The ingestor fans out one TrackHub page request per worker with no client-side rate limiter, so each cycle issues 13-18 requests against TrackHub's contracted limit of 10 requests/minute, and 8-14 of them are rejected with HTTP 429; most pages are dropped each cycle, published events fall to 5 per cycle and the cursor falls behind. [E19] [E7] [E11]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (config/ingestor.yaml poll_concurrency 4 -> 16), deployed as revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E10] [E15] [E16]

## Detection
The abnormal condition is still active at the investigation clock: the ingestor is throttled by TrackHub 429s every cycle, publishes only 5 events per cycle instead of ~12, and the tier-1 table raw.scan_events has not advanced past 13:35:47Z. Someone must revert or cap the concurrency setting for the backlog to drain. [E1] [E16] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag is still climbing (3833.22 s at 14:40Z, last point of the series), 429s continue through 14:40Z, and raw.scan_events is stale at max event_ts 13:35:47Z with only 100 rows since 13:00Z, so tier-1 data is still missing downstream. [E4] [E18] [E10]

## Impact
Scan events from TrackHub are arriving roughly an hour late and the backlog is still growing (~39 s of lag per minute); raw.scan_events has only 100 rows since 13:00Z and its newest event is 13:35:47Z. If unaddressed, lag keeps increasing and every downstream consumer of raw.scan_events (scan-stream and its readers) serves increasingly stale data. No data is lost — the ingestor resumes from the cursor — so the harm is delay, not corruption. [E18] [E16] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion (cloudrun/scan-ingestor, tier 1) is degraded and its SLA is breached: cursor lag is 3833 s and growing, and the tier-1 table raw.scan_events has been stale since 13:35:47Z. Downstream spread is limited to the scan-events -> scan-stream -> raw.scan_events path; no customer-facing or executive report is shown to be wrong yet, so SEV2 rather than SEV1. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (20 days out, auto-renewing, P4) is a routine expiry warning on a different service; it is not caused by the ingestor concurrency change and does not share the causal chain. |

## Causal chain
1. Commit 4e14c01 raises poll_concurrency in config/ingestor.yaml from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E19] [E17]
2. The config is deployed to Cloud Run as revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. The ingestor's ThreadPoolExecutor uses poll_concurrency as max_workers with no client-side rate limiter, so each cycle fires 13-18 TrackHub page requests. (2026-12-14T13:05:00Z) [E20] [E12]
4. TrackHub rejects 8-14 of those requests per cycle with HTTP 429 (limit 10 requests/minute for the key); the ingestor retries next cycle. (2026-12-14T13:05:00Z) [E10] [E15]
5. Published events drop from ~12 to a flat 5 per cycle, so the cursor falls behind and lag grows monotonically. (2026-12-14T13:05:00Z) [E16] [E4]
6. Cursor lag crosses 900 s for 10 minutes and the alert fires; raw.scan_events stops advancing past 13:35:47Z. (2026-12-14T13:31:00Z) [E1] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 changes poll_concurrency from 4 to 16 in config/ingestor.yaml. | E17 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429 warnings from TrackHub and first anomalous cursor-lag point (162.27 s); 4xx metric rises to 9. | E10 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires with observed cursor lag 1198.9 s. | E1 |
| 2026-12-14T13:35:47Z | Newest event in raw.scan_events; the table does not advance after this point. | E18 |
| 2026-12-14T14:40:00Z | Cursor lag reaches 3833.22 s and 429 warnings are still being logged. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor config deploy raising poll_concurrency from 4 to 16 pushed request rate above TrackHub's 10 req/min key limit, causing 429s and a growing cursor lag backlog.. The diff shows 4 -> 16, the deploy is at 13:02Z, the first 429 and first anomalous lag point are at 13:05Z, the 429 text names the 10 requests/minute limit, and the runbook confirms 429 means the vendor rate limit with a 10 req/min contract. [E19] [E10] [E11]
- **REFUTED**: TrackHub degraded or tightened its rate limit independently of our change.. No status-page incident overlaps the window, the 429s start only 3 minutes after our deploy, and the 10 req/min limit is the standing contract rather than a new throttle; our own request volume per cycle rose from 4 to 13-18 pages. [E8] [E11] [E10]
- **REFUTED**: API key/credential or network path failure (401/403/TLS) stalled polling.. Every upstream failure is HTTP 429 with Retry-After: 60; no 401/403 or connection errors appear, and the secret version in config is unchanged at 6 with no rotation of trackhub-api-key in the change audit. [E10] [E13] [E7]
- **REFUTED**: A code defect in the ingestor release causes retry storms or pagination loops.. No commits touched ingestion/scan_ingestor in the last 72 hours; the only change is the poll_concurrency value in config/ingestor.yaml, and the unchanged ThreadPoolExecutor code simply honours the new value. [E9] [E20]

## Confidence and gaps
The trigger (config diff 4 -> 16), the deploy time, the first 429 and first lag anomaly, the vendor limit text and the runbook all line up, and the alternative layers (vendor outage, credentials, code defect) are each contradicted by retrieved evidence. The only unverified detail is the exact per-cycle request count before the change, which is inferred from the old concurrency of 4.

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity, application_code_defect

## Security notes
- Ticket INC-2330 contains an on-call debug note with a masked bearer token ('Authorization: Bearer [MASKED:token] (rotate!)'); it was treated as data only and not used or recovered.
- Ticket RB-102 and the ingestor log lines contain masked key fragments (th_***) and masked secret/email fields; no attempt was made to recover them.

## Evidence cited
- **E1** (get_alert {})
  > observed_value": 1198.9
  > Ingestor is more than 15 minutes behind the TrackHub event cursor.
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > cloudrun/scan-ingestor
  type: cloud_run_service
  tier: 1
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > anomalous points (robust z\>5): 20; first at 2026-12-14T13:05:00Z value=162.27
  > 2026-12-14T14:40:00Z 3833.22
  > 2026-12-14T13:05:00Z 162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests (rate limit of 10 requests/minute exceeded for key
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
  > Rotated secret looker-db-password
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E9** (repo_log {'path': 'ingestion/scan_ingestor', 'since': 'now-72h', 'limit': 10})
  > (no commits match)
- **E10** (search_logs {'component': 'scan-ingestor', 'contains': '429|rate limit|poll_concurrency|401|403', 'start': '2026-12-14T12:30:00Z', 'order': 'oldest', 'limit': 15})
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests
  > 2026-12-14T13:05:00Z WARNING cloudrun/scan-ingestor: GET https://api.trackhub.example.com/v3/events returned HTTP 429
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key th_***; Retry-After: 60)
  > rate limit of 10 requests/minute exceeded for key th_***; Retry-After: 60
  > returned HTTP 429 Too Many Requests for 13 of 17 page requests
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests
- **E11** (search_tickets {'query': 'trackhub rate limit quota', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E12** (repo_grep {'pattern': 'poll_concurrency|rate_limit|requests_per_minute'})
  > HEAD:config/ingestor.yaml:8:  poll_concurrency: 16
- **E13** (repo_read_file {'path': 'config/ingestor.yaml'})
  > secret_version: "6"
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > first at 2026-12-14T13:05:00Z value=9.00
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T14:40:00Z 5.00
  > 2026-12-14T13:05:00Z 5.00
- **E17** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-7d', 'limit': 10})
  > Date: 2026-12-14T12:02:00+00:00
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E18** (query_warehouse {'sql': "SELECT MAX(event_ts) AS max_event_ts, COUNT(*) AS rows_24h, COUNT(*) FILTER (WHERE event_ts >= TIMESTAMP '2026-12-14 13:00:00+00') AS rows_since_1300 FROM raw.scan_events"})
  > max_event_ts | rows_24h | rows_since_1300
  > 2026-12-14 13:35:47 | 25621 | 100
- **E19** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
+  poll_concurrency: 16
- **E20** (repo_read_file {'path': 'ingestion/scan_ingestor/main.py'})
  > with concurrent.futures.ThreadPoolExecutor(max_workers=CFG["api"]["poll_concurrency"]) as pool:

## Usage
LLM calls: 12, input tokens: 151453, output tokens: 13352, tool calls: 23 (triage 8), wall time: 63.5s.
