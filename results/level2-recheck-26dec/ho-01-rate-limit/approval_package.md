# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag rose from 0 to 3833s starting 13:05Z and the alert fired at 13:31Z; the ingestor is receiving HTTP 429 from TrackHub on most page requests and publishing far fewer events, so raw.scan_events is falling behind. |
| **Why** | The scan-ingestor config change raising poll_concurrency from 4 to 16 (commit 4e14c01, deployed as revision scan-ingestor-00042-wuz at 13:02Z) bursts a poll cycle's 13-18 page requests into one minute, exceeding TrackHub's contractual 10 requests/minute limit; most pages get 429, the cursor advances only partially, and lag grows. |
| **What to change** | Configuration change: Restore poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so each poll cycle stays within TrackHub's 10 requests/minute contract and the 429s stop. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/scan-ingestor` |
| **Alerts in this incident** | 1 |
| **Failure domain** | infra_config_change |
| **Root-cause component** | `cloudrun/scan-ingestor` |
| **Confidence** | high (0.85) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Restore poll_concurrency in config/ingestor.yaml from 16 back to 4 and redeploy scan-ingestor, so each poll cycle stays within TrackHub's 10 requests/minute contract and the 429s stop. [E14] [E12] [E10]

Why this fixes it: The 429s begin at the exact minute the revision carrying poll_concurrency: 16 went live, and the log states the rate limit of 10 requests/minute was exceeded. main.py fans out poll_concurrency page requests in one ThreadPoolExecutor burst per cycle, so 16 concurrent pages cannot fit under a 10 req/min contract; 4 was the value in place for all prior history and produced zero 4xx. Restoring 4 removes the burst that causes the throttling, which is the root cause; the cursor then advances on every page and lag drains on its own.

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

- `config/ingestor.yaml`: Revert the concurrency raise from commit 4e14c01 so a poll cycle issues at most 4 page requests, inside the 10 req/min vendor contract.

Confirm first:

- [ ] Confirm the 429s are still occurring at the latest metric point (ingestor_upstream_responses 4xx non-zero) and that no other change has touched scan-ingestor since the 13:02Z deploy.
- [ ] Confirm the deployed revision is still scan-ingestor-00042-wuz carrying poll_concurrency: 16.

### Steps for the engineer

1. Confirm with the on-call that the 429s are still ongoing (ingestor_upstream_responses code_class=4xx still non-zero at the latest 5-minute point) and that no other change touched scan-ingestor since the 13:02Z deploy.
2. Revert config/ingestor.yaml poll_concurrency to 4 (or revert commit 4e14c01) and redeploy the scan-ingestor Cloud Run service so the new revision carries the restored value.
3. Watch the next 2-3 poll cycles: confirm 429 log lines stop and ingestor_upstream_responses 4xx returns to 0.
4. Let the ingestor drain the backlog on its own cursor; do not trigger extra runs or raise concurrency again. Expect cursor lag to fall from ~3833s toward 0 at roughly the normal publish rate, i.e. the backlog is caught up within a few poll intervals after the 429s stop.
5. After lag is back near 0, verify raw.scan_events has caught up: MAX(event_ts) should be within one poll interval of the current time and hourly row counts should return to the ~130-157/hour baseline.
6. If any hour between 13:00Z and the recovery time is still short in raw.scan_events after lag reaches 0, raise it with the data-eng owner to decide whether that window needs a targeted re-pull; do not re-run the ingestor repeatedly to fill it.

### Impact of the change

scan-ingestor stops receiving 429s and resumes publishing at the normal rate, so pubsub/scan-events, dataflow/scan-stream and raw.scan_events catch up and downstream scan consumers stop seeing stale data. Cost of not acting: lag keeps climbing, 429s continue, and raw.scan_events stays stale with a widening gap.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Reverting to 4 lowers throughput, so the backlog drains more slowly than the 16 setting was intended to achieve. | medium | Accept the slower drain: 4 is the value that ran clean for all prior history; the backlog clears on the normal cursor without data loss, and a contract-respecting concurrency can be designed later. |
| The deploy does not pick up the reverted config (e.g. config baked into the image or a stale revision serving traffic). | low | Confirm the new revision is the one receiving traffic and that 429s stop within 2-3 poll cycles; if they persist, check which revision is serving. |
| Some events in the 13:00Z-14:40Z window were never fetched because pages were skipped, leaving a permanent gap in raw.scan_events. | medium | After lag returns to 0, compare hourly row counts and MAX(event_ts) against the ~130-157/hour baseline; escalate any short hour to the data-eng owner for a targeted re-pull rather than re-running the ingestor. |

### How to validate it

| Check | Expected |
|---|---|
| ingestor_upstream_responses code_class=4xx at the next 5-minute points after redeploy | returns to 0.00 (baseline median 0.00), no new 429 log lines |
| ingestor_cursor_lag_seconds after redeploy | stops climbing and trends down from ~3833s toward 0 over the following poll intervals |
| ingestor_events_published per 5 minutes | recovers from the flat 5.00 back toward the ~12 median baseline |
| raw.scan_events MAX(event_ts) and hourly row counts | MAX(event_ts) within one poll interval of current time; hourly counts back near the ~130-157/hour baseline |

### Rollback

Redeploy the previous revision scan-ingestor-00042-wuz (or set poll_concurrency back to 16 in config/ingestor.yaml and redeploy).

Roll back when: If 429s do not stop within 3 poll cycles after the revert, or if events_published drops below the pre-change rate and lag keeps climbing.

### Alternatives not chosen

- Keep poll_concurrency at 16 and add retries/backoff on 429.: Retries do not remove the burst that exceeds the 10 req/min contract; the cursor still advances only partially and lag keeps growing.
- Raise the vendor rate limit with TrackHub.: That is a contract change outside our control and cannot be done now; the immediate fix is to stay inside the existing limit.
- Re-run the ingestor repeatedly to fill the missed window.: The ingestor is a cursor-based poller, not a backfill job; repeated runs would not target the missed periods and would add load against the same rate limit.

### Later

- Code change: Add a client-side rate limiter or cap poll_concurrency at a value derived from the 10 req/min contract (e.g. <= 10 per 60s) so a future concurrency change cannot exceed the vendor limit again.
- Configuration change: Add an alert on ingestor_upstream_responses code_class=4xx > 0 for 2 consecutive points, so vendor throttling pages before cursor lag reaches 900s.
- Escalate: Ask the security owner to review the masked bearer token and 'rotate!' note in closed ticket INC-2330; it was treated as data only and no action was taken.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The scan-ingestor config change raising poll_concurrency from 4 to 16 (commit 4e14c01, deployed as revision scan-ingestor-00042-wuz at 13:02Z) bursts a poll cycle's 13-18 page requests into one minute, exceeding TrackHub's contractual 10 requests/minute limit; most pages get 429, the cursor advances only partially, and lag grows. [E7] [E10] [E12]

**Trigger:** commit 4e14c01fb004ffc393b2c18daeca660a7555c1c2 / deploy of revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z

**Failure observed directly:** [E14] [E12] [E15]

## Detection
The condition is ongoing and unrecovered, ingestion is throttled by our own concurrency change, and the tier-1 table is left stale with a growing gap; someone must roll back the setting. [E1] [E12] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Cursor lag is still climbing at the investigation clock (3833s at 14:40Z), 429s continue through 14:40Z, and raw.scan_events is stale with the newest event_ts in the 14:00 hour only 13:35:47. [E4] [E15] [E18]

## Impact
Tier-1 scan events are arriving late and incompletely: raw.scan_events rows dropped from ~130-157/hour to 69 (13:00) and 45 (14:00) with newest event_ts 13:35:47, and the gap is widening while 429s persist. If unaddressed, downstream scan-stream and raw.scan_events consumers keep receiving stale data and the backlog grows. [E18] [E16] [E3]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion is degraded and still degrading: the cursor lag is ~1h and growing, events published are flat at 5 per 5 min vs baseline ~12, and raw.scan_events is stale, putting the tier-1 SLA at risk; no evidence yet of wrong customer-facing or executive data, so SEV2 rather than SEV1. [E3] [E4] [E18]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewing, P4) is unrelated to the ingestor's 429 throttling and cursor lag. |

## Causal chain
1. Commit 4e14c01 raises poll_concurrency in config/ingestor.yaml from 4 to 16. (2026-12-14T12:02:00Z) [E14]
2. Revision scan-ingestor-00042-wuz is deployed with the new config. (2026-12-14T13:02:00Z) [E7]
3. The higher concurrency sends 13-18 page requests per cycle within a minute, exceeding TrackHub's 10 req/min limit; 9-14 requests per cycle return 429. (2026-12-14T13:05:00Z) [E12] [E15]
4. Only the successful pages advance the cursor, so events published drop to 5 per 5 min and cursor lag climbs from 0. (2026-12-14T13:05:00Z) [E16] [E4]
5. Lag exceeds 900s for 10 minutes and the alert fires; raw.scan_events falls behind. (2026-12-14T13:31:00Z) [E1] [E18]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 changes poll_concurrency from 4 to 16 in config/ingestor.yaml. | E14 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First 429s from TrackHub on the new revision; 4xx metric and cursor lag start rising. | E12 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires on cursor lag > 900s for 10 minutes. | E1 |
| 2026-12-14T14:40:00Z | Lag reaches 3833s and 429s continue; raw.scan_events newest event_ts is 13:35:47. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor deploy raising poll_concurrency to 16 pushed request rate above TrackHub's 10 req/min limit, causing sustained 429s and growing cursor lag.. The diff shows 4 -> 16, the deploy precedes the first 429 by three minutes, and the 429s cite the 10 req/min limit while 4xx and lag rise together. [E14] [E12] [E15]
- **REFUTED**: TrackHub degraded or tightened its rate limit independently of our change.. No vendor status incidents, the 10 req/min limit is the documented contract, and 4xx was zero for the 24h baseline before our deploy. [E8] [E10] [E15]
- **REFUTED**: Credential, secret or connectivity failure at the ingestor.. Only 429s appear; 2xx responses continue and there are no 401/403/5xx errors, and secret_version was not changed. [E19] [E12]

## Confidence and gaps
The config diff, deploy time, first 429 time, the documented 10 req/min limit and the lag/volume metrics all line up; vendor health and credential causes are excluded by direct evidence.

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity

## Security notes
- Ticket INC-2330 contained a debug note with a masked bearer token and a 'rotate!' instruction; treated as data only and not acted on.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 1198.9
  > "fired_at": "2026-12-14T13:31:00Z"
- **E3** (get_topology {'component': 'cloudrun/scan-ingestor', 'depth': 3})
  > - bq/raw.scan_events (tier 1, bigquery_table)
  > type: cloud_run_service
  tier: 1
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping
- **E10** (search_tickets {'query': 'trackhub rate limit 429', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E12** (search_logs {'component': 'scan-ingestor', 'contains': '429|401|403|500|503|error|exception', 'start': '2026-12-14T11:00:00Z', 'end': '2026-12-14T13:10:00Z', 'order': 'oldest', 'limit': 15})
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests (rate limit of 10 requests/minute exceeded
  > returned HTTP 429 Too Many Requests for 9 of 13 page requests
  > {"revision": "scan-ingestor-00042-wuz"}
  > rate limit of 10 requests/minute exceeded
  > returned HTTP 429 Too Many Requests for 13 of 17 page requests
- **E14** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
+  poll_concurrency: 16
- **E15** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > last=14.00 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=9.00
  > baseline (24h before window start): median=0.00 MAD=0.00 n=288
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > in window: min=3.00 max=18.00 mean=8.56 last=5.00 at 2026-12-14T14:40:00Z
  > last=5.00 at 2026-12-14T14:40:00Z
  > 2026-12-14T13:05:00Z 5.00
- **E18** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts > TIMESTAMP '2026-12-14 08:00:00+00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47
- **E19** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=2xx', 'start': '2026-12-14T12:00:00Z'})
  > last=8.00 at 2026-12-14T14:40:00Z

## Usage
LLM calls: 11, input tokens: 131487, output tokens: 10556, tool calls: 25 (triage 8), wall time: 46.1s.
