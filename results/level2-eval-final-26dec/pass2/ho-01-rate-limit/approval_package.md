# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag rose from 0 to 3833s starting 13:05Z and is still rising; the ingestor's TrackHub page requests are being rejected with HTTP 429 (rate limit of 10 requests/minute exceeded), events published per interval dropped to a flat 5, and raw.scan_events ingest volume fell sharply with a stale max event_ts. |
| **Why** | The scan-ingestor config was changed to poll_concurrency: 16 (from 4) and deployed at 13:02Z; the ingestor then issues up to 16 page requests per poll cycle, exceeding TrackHub's contractual 10 requests/minute limit, so most pages are rejected with HTTP 429 and the cursor falls behind. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy the scan-ingestor Cloud Run service, so the ingestor stops exceeding TrackHub's 10 requests/minute contract limit and the cursor can drain. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.86) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy the scan-ingestor Cloud Run service, so the ingestor stops exceeding TrackHub's 10 requests/minute contract limit and the cursor can drain. [E20] [E5] [E7]

Why this fixes it: The 429s, the flat events-published rate and the growing cursor lag all begin at 13:05Z, three minutes after revision scan-ingestor-00042-wuz was deployed with poll_concurrency raised from 4 to 16. The ingestor issues one page request per concurrency slot per poll cycle, so 16 slots against a 10 req/min contract limit guarantees most pages are rejected. Restoring 4 returns the service to the value it ran with from the initial import until 12:02Z, a period with zero 4xx upstream responses and zero cursor lag, and removes the cause rather than the symptom. The commit's stated goal (cut cursor lag) addressed a lag that did not exist before the change, so nothing is lost by reverting.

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

- `config/ingestor.yaml`: Restore the last value known to work. At 4 slots the ingestor stays under TrackHub's 10 requests/minute contract limit; at 16 it issues 12-18 page requests per cycle and most are rejected with HTTP 429.

Confirm first:

- [ ] Confirm the only difference between the deployed revision and the previous one is poll_concurrency 4 -> 16, and that no other config or code change landed in the same window.
- [ ] Confirm the deploy pipeline will create a new revision rather than mutate scan-ingestor-00042-wuz in place.

### Steps for the engineer

1. Review the diff: it must be exactly the one line in config/ingestor.yaml, with no other change in the commit.
2. Deploy scan-ingestor through the normal pipeline so a new Cloud Run revision supersedes scan-ingestor-00042-wuz, and confirm traffic has shifted to the new revision.
3. Watch ingestor_upstream_responses{code_class=4xx} for cloudrun/scan-ingestor: it should fall back to 0 within a few poll cycles (poll_interval_s is 300).
4. Watch ingestor_cursor_lag_seconds: it should stop climbing immediately and then trend down as the ingestor re-fetches from its cursor. Do not intervene while it is draining; the backlog is roughly the window since 13:05Z and the drain rate at concurrency 4 has not been measured, so judge by direction, not by an ETA.
5. Once lag is near zero, re-run the hourly check on raw.scan_events (DATE_TRUNC('hour', ingest_ts), COUNT(*), MAX(event_ts)) and confirm counts return to the ~107-157/hour range and max(event_ts) moves past 13:35:47.
6. Check the affected window (13:00Z onward) for duplicate event_id values in raw.scan_events, since the Pub/Sub to BigQuery path is at-least-once and re-fetched pages may be republished. If duplicates exist, hand the window to the table owner for a data-correction decision; do not delete rows as part of this change.

### Impact of the change

scan-ingestor stops issuing more page requests per cycle than TrackHub's 10 requests/minute contract allows, so 429s end and the cursor drains. raw.scan_events resumes receiving events at its normal ~107-157 rows/hour with a current max(event_ts), which restores freshness for every downstream consumer of scan events. The cost of not acting is a monotonically growing backlog and staleness: lag was 3833s and still climbing at 14:40Z, with only 45 rows ingested in the 14:00 hour.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Cursor lag keeps growing for the few minutes between approval and the new revision taking traffic, widening the raw.scan_events gap. | high | Deploy promptly and watch ingestor_cursor_lag_seconds; the gap is bounded by the deploy time and the ingestor re-fetches from its cursor once 429s stop. |
| Re-fetched pages are republished and raw.scan_events receives duplicate event_id rows for the affected window. | medium | Run the duplicate check on event_id for 13:00Z onward after catch-up and hand any duplicates to the table owner rather than deleting rows. |
| 429s continue after the revert, meaning concurrency was not the whole cause and our request rate is still above the contracted limit for another reason. | low | Roll back to the pre-change revision and escalate to the TrackHub vendor with the request-rate evidence. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses{code_class=4xx} for cloudrun/scan-ingestor after the new revision takes traffic | Returns to 0 (baseline median 0.00 over the prior 24h) instead of 9-14 per 5-minute interval. |
| ingestor_cursor_lag_seconds for cloudrun/scan-ingestor | Stops climbing immediately and trends down toward 0; it was 3833.22 at 14:40Z and rising before the change. |
| Hourly query on raw.scan_events: DATE_TRUNC('hour', ingest_ts), COUNT(*), MAX(event_ts) | Hourly counts return to the ~107-157 range seen from 06:00 to 12:00 and max(event_ts) advances past 13:35:47. |
| Duplicate check on raw.scan_events for event_id where ingest_ts >= 13:00Z | No duplicate event_id, or a known list handed to the table owner. |

### Rollback

Redeploy the previous Cloud Run revision scan-ingestor-00042-wuz (or revert the config commit) to restore poll_concurrency: 16.

Roll back when: 429 responses continue or cursor lag does not start falling within about two poll cycles (roughly 10 minutes) after the new revision is serving traffic.

### Alternatives not chosen

- Set poll_concurrency to an intermediate value such as 8.: The logs show 12-18 page requests per cycle against a 10 req/min contract limit, so the per-cycle request count is not simply the config value; any new number would be a guess. Restore the known-good value and size a higher concurrency separately against the contract.
- Add retry/backoff on HTTP 429 in ingestion/scan_ingestor/main.py.: Retries do not remove the cause: the ingestor would still be asking for more than the contracted 10 requests/minute, and the cursor would still fall behind. It also adds new code to a file that has not been exercised in this configuration.
- Wait for TrackHub to raise the rate limit.: The limit is contractual and the vendor status page shows no incident; the change that broke it is ours and is reversible in one line.

### Later

- Code change: Alert directly on ingestor_upstream_responses{code_class=4xx} and on 429 log lines, and record TrackHub's 10 requests/minute contract limit next to poll_concurrency in config/ingestor.yaml so a future concurrency change is checked against it.
- Code change: Investigate why a poll cycle issued 12-18 page requests when poll_concurrency was 16, and review the cursor handling in ingestion/scan_ingestor/main.py (pool.map over range(poll_concurrency) with the same cursor for every slot).
- Data correction: Have the mart owner confirm whether stale scan events reached stg_scans, fct_shipments or mart.delivery_kpis for the 13:00Z onward window and decide whether those periods need rebuilding. Note that sql/agg_delivery_kpis.sql appends rows and uses the current time, so re-running it would write rows for now, not for the missed periods.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The scan-ingestor config was changed to poll_concurrency: 16 (from 4) and deployed at 13:02Z; the ingestor then issues up to 16 page requests per poll cycle, exceeding TrackHub's contractual 10 requests/minute limit, so most pages are rejected with HTTP 429 and the cursor falls behind. [E20] [E7] [E11]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 (poll_concurrency 4 -> 16), deployed as revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E5] [E16] [E13]

## Detection
The abnormal condition is still active at the investigation clock: the ingestor is being throttled by TrackHub, cursor lag is growing rather than draining, and the tier-1 raw.scan_events table is receiving far fewer rows with a stale max event timestamp. No one has acted and nothing has caught up. [E1] [E4] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag is still climbing (3833.22s at 14:40Z, last point in window), 429s continue through 14:40Z, and raw.scan_events ingest has fallen to 45 rows in the 14:00 hour with max event_ts stuck at 13:35:47, so data is still missing/stale for consumers. [E4] [E5] [E18]

## Impact
Scan events from TrackHub are not being ingested: raw.scan_events received 69 rows in the 13:00 hour and 45 in the 14:00 hour versus ~107-157/hour earlier, with max event_ts stuck at 13:35:47, and cursor lag is ~3833s and still climbing. If unaddressed, the backlog and staleness keep growing for every downstream consumer of raw.scan_events. [E18] [E18] [E4]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion path (scan-ingestor -> pubsub/scan-events -> dataflow/scan-stream -> raw.scan_events) is degraded and still degrading: cursor lag is ~64 min and growing, well beyond the 15-minute SLA, and raw.scan_events ingest has dropped to 45 rows/hour with event_ts stuck at 13:35:47. No evidence of wrong data or executive/customer-facing reporting impact was gathered, so SEV2 rather than SEV1. [E3] [E1] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (20 days to expiry, auto-renewal) is a P4 advisory on a different component with no causal link to the ingestor's 429 throttling and cursor lag. |

## Causal chain
1. Commit 4e14c01 raises poll_concurrency in config/ingestor.yaml from 4 to 16 to cut cursor lag. (2026-12-14T12:02:00Z) [E20] [E19]
2. The config is deployed to Cloud Run as revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. The ingestor's thread pool now issues up to 16 page requests per poll cycle, above TrackHub's 10 requests/minute contract limit, and TrackHub returns HTTP 429 for most pages. (2026-12-14T13:05:00Z) [E12] [E5] [E11]
4. 4xx upstream responses jump from a 24h baseline of 0 to 9-14 per 5-min interval starting 13:05Z, while events published flatten at 5 per interval. (2026-12-14T13:05:00Z) [E16] [E17]
5. Cursor lag grows monotonically from 162s at 13:05Z to 3833s at 14:40Z, crossing the 900s threshold and firing the alert at 13:31Z. (2026-12-14T13:31:00Z) [E4] [E1]
6. raw.scan_events ingest drops to 69 rows (13:00 hour) and 45 rows (14:00 hour) with max event_ts stuck at 13:35:47. (2026-12-14T14:00:00Z) [E18] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E19 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First anomalous 4xx upstream responses (9) and first cursor lag point (162.27s). | E16 |
| 2026-12-14T13:05:00Z | First 429 warnings logged: 9 of 13 page requests rejected, rate limit of 10 requests/minute exceeded. | E5 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires: cursor lag > 900s for 10 minutes, observed 1198.9. | E1 |
| 2026-12-14T14:40:00Z | Cursor lag reaches 3833.22s and 429s continue (14 of 18 page requests rejected). | E4 |
| 2026-12-14T14:40:00Z | raw.scan_events 14:00 hour ingest is 45 rows with max event_ts 13:35:47. | E18 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor config deploy (poll_concurrency 4 -> 16) pushed request rate above TrackHub's 10 req/min limit, causing 429s and growing cursor lag.. Diff shows the concurrency change, deploy applied it at 13:02Z, 429s and lag start at 13:05Z with a 24h zero baseline for 4xx, and the log message names the 10 requests/minute limit. [E20] [E5] [E16]
- **REFUTED**: TrackHub (external API) degraded or tightened its rate limit independently of our change.. No vendor status-page incidents in the window, no 429s at all before 13:02Z, and the contract limit of 10 req/min is unchanged per the runbook. [E8] [E10] [E11]
- **REFUTED**: A code defect in the new revision (retry storm or pagination bug) amplified request volume.. The deploy was a config-only change, no commits touched ingestion/scan_ingestor in the last 72h, and the concurrency setting alone explains exceeding 10 req/min. [E7] [E9] [E12]
- **REFUTED**: A credential/permission problem with the TrackHub API key caused the throttling.. Errors are HTTP 429 rate-limit responses, not 401/403, and no change to secret/trackhub-api-key appears in the audit trail. [E5] [E11]

## Confidence and gaps
The trigger (config diff), its application (deploy at 13:02Z), the first 429s and lag rise at 13:05Z, the named 10 req/min limit, and the downstream drop in raw.scan_events all line up; competing vendor, code and credential explanations are refuted by status pages, zero pre-change 429s, no code commits and 429 (not 401/403) errors. Residual uncertainty is only about downstream business impact beyond raw.scan_events, which was not queried.

Missing evidence:
- No query of downstream mart/reporting tables to quantify whether stale scan events reached customer-facing or executive reports (would require querying the mart layer).
- No direct measurement of the ingestor's request rate per minute before/after the change (only 4xx counts and log page-request ratios were available).

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 64

Playbooks used: infra_config_change, api_dependency, application_code_defect, auth_permissions_connectivity

## Security notes
- Ticket INC-2330 contained a debug note with a bearer token (masked as [MASKED:token]) and an instruction-like '(rotate!)' remark; treated as data only, not acted on.
- No prompt-injection attempts were observed in the retrieved evidence.

## Evidence cited
- **E1** (get_alert {})
  > observed_value": 1198.9
  > Ingestor is more than 15 minutes behind the TrackHub event cursor.
  > fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > type: cloud_run_service
  tier: 1
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > anomalous points (robust z\>5): 20; first at 2026-12-14T13:05:00Z value=162.27; last at 2026-12-14T14:40:00Z value=3833.22
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
  > last at 2026-12-14T14:40:00Z value=3833.22
  > first at 2026-12-14T13:05:00Z value=162.27; last at 2026-12-14T14:40:00Z value=3833.22
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests (rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests (rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded for key
  > rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping [2026-12-13T13:31:00Z, 2026-12-14T14:42:00Z]
- **E9** (repo_log {'path': 'ingestion/scan_ingestor', 'since': 'now-72h'})
  > (no commits match)
- **E10** (search_logs {'contains': '429|rate limit', 'start': '2026-12-14T00:00:00Z', 'end': '2026-12-14T13:02:00Z', 'order': 'oldest', 'limit': 10})
  > 0 log entries in [2026-12-14T00:00:00Z, 2026-12-14T13:02:00Z] matching filters.
- **E11** (search_tickets {'query': 'TrackHub rate limit', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
  > 401/403 =\> credentials (Secret Manager version pinned in config/ingestor.yaml)
- **E12** (repo_grep {'pattern': 'poll_concurrency'})
  > pages = list(pool.map(lambda c: poll_page(session, c), range(CFG["api"]["poll_concurrency"])))
  > HEAD:config/ingestor.yaml:8:  poll_concurrency: 16
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T10:00:00Z'})
  > first at 2026-12-14T13:05:00Z value=9.00
  > baseline (24h before window start): median=0.00 MAD=0.00 n=288
- **E17** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T10:00:00Z'})
  > in window: min=3.00 max=20.00 mean=9.51 last=5.00 at 2026-12-14T14:40:00Z
  > 2026-12-14T13:05:00Z 5.00
- **E18** (query_warehouse {'sql': "SELECT DATE_TRUNC('hour', ingest_ts) AS hr, COUNT(*) AS n, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14T06:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47
  > 2026-12-14 12:00:00 | 141 | 2026-12-14 12:54:52
- **E19** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-7d'})
  > Date: 2026-12-14T12:02:00+00:00
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E20** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
+  poll_concurrency: 16

## Usage
LLM calls: 11, input tokens: 128012, output tokens: 13581, tool calls: 25 (triage 8), wall time: 57.1s.
