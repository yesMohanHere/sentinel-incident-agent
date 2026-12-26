# Approval package: scan-ingestor cursor lag

*Alert ALR-12141330-229 fired 2026-12-14T13:31:00Z; investigated at 2026-12-14T14:42:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | scan-ingestor cursor lag grew from 0 to 3833s starting 13:05Z, with sustained HTTP 429 responses from TrackHub and events published flatlined at 5 per 5-minute bucket; raw.scan_events ingestion dropped to 45 rows in the 14:00 hour with max event_ts 13:35:47Z. |
| **Why** | The 13:02Z scan-ingestor config deploy raised poll_concurrency from 4 to 16, so each poll issues 12-18 page requests against TrackHub's contracted 10 requests/minute key limit; most requests now return HTTP 429, starving the ingestor and growing the cursor lag. |
| **What to change** | Configuration change: Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and deploy a new scan-ingestor revision, then let the cursor backlog drain and re-run the shipment_marts DAG for the affected hours. **(PROPOSED, NOT APPLIED)** |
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

Revert poll_concurrency in config/ingestor.yaml from 16 back to 4 and deploy a new scan-ingestor revision, then let the cursor backlog drain and re-run the shipment_marts DAG for the affected hours. [E15] [E15] [E5]

Why this fixes it: The 13:02Z deploy of scan-ingestor-00042-wuz raised poll_concurrency from 4 to 16, and main.py uses that value as the number of distinct cursors fetched in one burst (range(poll_concurrency)), so each poll issues 12-18 page requests against TrackHub's contracted 10 requests/minute key limit. Most requests return HTTP 429, which starves the ingestor and grows the cursor lag. Restoring the last value known to work (4) removes the rate-limit breach at its source; the config is read at process start, so a new revision must be deployed for it to take effect, and the file revert is what stops the next deploy from re-introducing it.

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

- `config/ingestor.yaml`: Restore the concurrency value that was in place before commit 4e14c01, so each poll stays within TrackHub's 10 requests/minute key limit.

Confirm first:

- [ ] Confirm the serving scan-ingestor revision is scan-ingestor-00042-wuz and that no other config change landed since the 13:02Z deploy.
- [ ] Confirm TrackHub's status page shows no vendor-side incident, so the 429s are attributable to our request rate.

### Steps for the engineer

1. Review the one-line revert in config/ingestor.yaml (poll_concurrency 16 -> 4) and confirm no other config key changed since the 13:02Z deploy.
2. Merge and deploy a new scan-ingestor revision from the reverted config, and confirm the new revision is the one serving traffic with poll_concurrency: 4.
3. Watch ingestor_upstream_responses{code_class=4xx} return to 0 and the 'HTTP 429 ... of N page requests' warnings stop within one poll_interval_s (300s).
4. Confirm the cursor lag metric turns downward from its current value and that raw.scan_events max(event_ts) advances past 2026-12-14 13:35:47Z; check hourly row counts for the 13:00 and 14:00 hours return toward the ~130-157 baseline and that there is no event_ts gap between 13:35:47Z and the resume point.
5. If a gap remains after catch-up, re-poll the affected window from the last good cursor rather than editing rows by hand.
6. Once raw.scan_events is caught up, re-run the shipment_marts DAG for the affected hours (stg_scans, fct_shipments, agg_delivery_kpis, dq_checks, publish_kpis) and confirm dq_checks pass and KPI counts match the pre-incident baseline.

### Impact of the change

Restoring poll_concurrency to 4 stops the HTTP 429 storm so the ingestor can resume publishing scan events to Pub/Sub and refill raw.scan_events; downstream scan-stream and mart consumers stop falling further behind. The cost of not acting is continued starvation: tier-1 scan data stays over an hour stale and the cursor lag keeps climbing.

Components touched: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`, `bq/mart.fct_shipments`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The running revision keeps poll_concurrency 16 until a new revision is deployed, so the 429s and lag continue if only the file is merged. | medium | Treat the deploy as part of the fix and verify the serving revision's config before declaring recovery. |
| The cursor may have advanced past pages that returned 429, leaving a silent gap in raw.scan_events even after lag recovers. | medium | Check hourly row counts and event_ts continuity around 13:35:47Z; if a gap exists, re-poll the window from the last good cursor. |
| Marts rebuilt from incomplete scans during the incident (13:15Z and 14:15Z runs) remain stale or wrong until re-run. | high | Re-run shipment_marts after catch-up; stg_scans and fct_shipments are CREATE OR REPLACE over 72h/96h windows, so a re-run fully repairs them. |
| Reverting to 4 reduces per-poll throughput, so catch-up takes longer than the incident window. | low | At 4 pages x page_size 500 per 5-minute poll the capacity is far above the ~130-157 rows/hour baseline; confirm lag falls within ~15 minutes and escalate if it does not. |

### How to validate it

| Check | Expected |
|---|---|
| Serving scan-ingestor revision config shows poll_concurrency: 4 | New revision is serving and reports poll_concurrency 4 |
| ingestor_upstream_responses{code_class=4xx} over the 15 minutes after deploy | Returns to 0 and the 'HTTP 429 ... of N page requests' warnings stop |
| ingestor_cursor_lag_seconds over the 15 minutes after deploy | Turns downward from its current value instead of climbing |
| SELECT date_trunc('hour', ingest_ts), COUNT(*), MAX(event_ts) FROM raw.scan_events for the 13:00 and 14:00 hours | Hourly rows return toward the ~130-157 baseline and max(event_ts) advances past 2026-12-14 13:35:47Z with no gap |
| shipment_marts re-run and dq_checks | All tasks succeed and dq_checks pass with KPI counts matching the pre-incident baseline |

### Rollback

Revert config/ingestor.yaml to poll_concurrency: 16 and deploy a new scan-ingestor revision, restoring the previous behaviour.

Roll back when: HTTP 429 warnings continue after the new revision is serving, or ingestor_cursor_lag_seconds does not fall within ~15 minutes of the deploy.

### Alternatives not chosen

- Wait for the ingestor to catch up on its own without changing config: The 429s are caused by our own concurrency exceeding the vendor limit; the lag is still climbing and there is no sign of self-recovery.
- Raise the TrackHub rate limit with the vendor: The contract is 10 requests/minute per key; changing the contract is slower than reverting a one-line config and is not needed to restore ingestion.
- Add retry/backoff code in main.py as the fix: Retries do not remove the root cause (16 concurrent page requests per poll); that belongs in follow-ups, not in the repair.

### Later

- Code change: Add client-side throttling and backoff on HTTP 429 in ingestion/scan_ingestor/main.py, and review that poll_concurrency multiplies cursors rather than parallelising a single page, so throughput can be raised later without breaching the 10 req/min contract.
- Configuration change: Add a guardrail (config validation or CI check) that rejects poll_concurrency values above the vendor rate limit, so a future perf change cannot repeat this incident.
- Escalate: Confirm with security that the TrackHub API key pasted into INC-2330 was rotated; if so, bump api.secret_version in config/ingestor.yaml as its own reviewed change.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The 13:02Z scan-ingestor config deploy raised poll_concurrency from 4 to 16, so each poll issues 12-18 page requests against TrackHub's contracted 10 requests/minute key limit; most requests now return HTTP 429, starving the ingestor and growing the cursor lag. [E15] [E15] [E7]

**Trigger:** deploy of scan-ingestor revision scan-ingestor-00042-wuz at 2026-12-14T13:02:00Z (commit 4e14c01, poll_concurrency 4 -> 16)

**Failure observed directly:** [E5] [E16] [E18]

## Detection
The abnormal condition is still active and unrecovered, with tier-1 shipment scan data stale by over an hour and no sign of self-recovery; someone must act (e.g. revert the concurrency setting). [E1] [E5] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the cursor lag is still climbing (3833.22s at 14:40Z), 429s continue, and raw.scan_events is still starved with max event_ts 13:35:47Z, so tier-1 scan data remains stale. [E4] [E16] [E17]

## Impact
Tier-1 shipment scan events are not being ingested: hourly rows in raw.scan_events fell from ~130-157 to 69 and 45, and the newest event in the table is 13:35:47Z, so downstream scan-stream and mart consumers are served data over an hour stale and falling further behind while the 429s continue. [E17] [E17] [E18]

Affected components: `cloudrun/scan-ingestor`, `pubsub/scan-events`, `dataflow/scan-stream`, `bq/raw.scan_events`

Severity rationale: Tier-1 ingestion is broken: scan-ingestor is rate-limited and cursor lag is ~64 min and growing, so tier-1 raw.scan_events is stale beyond SLA with downstream scan-stream and mart consumers affected; no evidence of wrong data or broad customer-facing outage yet, so SEV2 rather than SEV1. [E4] [E17]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141309-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewal) is an informational P4 with no causal link to the ingestor rate-limit failure. |

## Causal chain
1. Commit 4e14c01 raises poll_concurrency in config/ingestor.yaml from 4 to 16. (2026-12-14T12:02:00Z) [E15] [E12]
2. The config change is deployed to Cloud Run as revision scan-ingestor-00042-wuz. (2026-12-14T13:02:00Z) [E7]
3. With 16 concurrent page fetches the ingestor exceeds TrackHub's 10 requests/minute key limit and receives HTTP 429 on most page requests. (2026-12-14T13:05:00Z) [E5] [E11]
4. 4xx responses jump from a 0 baseline to 9-14 per bucket and events published flatline at 5 per bucket. (2026-12-14T13:05:00Z) [E16] [E18]
5. Cursor lag grows monotonically from 162s to 3833s, tripping the >900s alert at 13:31Z. (2026-12-14T13:31:00Z) [E4] [E1]
6. raw.scan_events ingestion collapses (69 rows at 13:00, 45 at 14:00) and the newest event is 13:35:47Z. (2026-12-14T14:00:00Z) [E17]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T12:02:00Z | Commit 4e14c01 raises poll_concurrency from 4 to 16 in config/ingestor.yaml. | E12 |
| 2026-12-14T13:02:00Z | scan-ingestor revision scan-ingestor-00042-wuz deployed with the config change. | E7 |
| 2026-12-14T13:05:00Z | First HTTP 429s from TrackHub and first anomalous cursor lag (162.27s); 4xx metric jumps to 9. | E4 |
| 2026-12-14T13:05:00Z | Events published flatline at 5 per 5-minute bucket. | E18 |
| 2026-12-14T13:31:00Z | Alert ALR-12141330-229 fires with lag 1198.9s. | E1 |
| 2026-12-14T14:40:00Z | Cursor lag still rising to 3833.22s and 4xx responses at 14 per bucket. | E4 |

## Hypotheses considered
- **SUPPORTED**: The 13:02Z scan-ingestor config deploy raising poll_concurrency 4->16 pushed request rate above TrackHub's 10 req/min key limit, causing 429s and growing cursor lag.. Deploy at 13:02Z is followed by first 429s and 4xx jump at 13:05Z; the new concurrency of 16 produces 12-18 page requests per poll against a 10 req/min contract limit, and the runbook maps 429 to vendor rate limit. [E15] [E5] [E11]
- **REFUTED**: TrackHub (external API) degraded or tightened its rate limit independently of our change.. No status-page incidents overlap the window, and 429s begin only after our 13:02Z deploy; the limit cited is the contracted 10 req/min. [E8] [E7]
- **REFUTED**: Credential/key problem on secret/trackhub-api-key caused the failures.. Errors are HTTP 429 rate-limit responses, not 401/403, and no change touched trackhub-api-key (only looker-db-password was rotated). [E5] [E7]

## Confidence and gaps
Timing (deploy 13:02Z, first 429 and lag at 13:05Z), quantitative match (concurrency 16 -> 12-18 req/poll vs 10 req/min limit), runbook mapping, and absence of vendor incidents or credential changes all align.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 64

Playbooks used: infra_config_change, api_dependency, auth_permissions_connectivity

## Security notes
- Ticket INC-2330 contains an on-call debug note with an Authorization: Bearer [MASKED:token] header and the annotation '(rotate!)' — a credential was pasted into a ticket; rotation should be confirmed.
- No prompt-injection attempts were found in retrieved tool output.

## Evidence cited
- **E1** (get_alert {})
  > observed_value": 1198.9
- **E4** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_cursor_lag_seconds', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T07:31:00Z'})
  > last=3833.22 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=162.27
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T09:31:00Z', 'limit': 25})
  > returned HTTP 429 Too Many Requests for 8 of 12 page requests
  > returned HTTP 429 Too Many Requests for 14 of 18 page requests
  > rate limit of 10 requests/minute exceeded for key
  > returned HTTP 429 Too Many Requests
- **E7** (list_changes {'start': '2026-12-13T01:31:00Z'})
  > Deployed scan-ingestor revision scan-ingestor-00042-wuz (config change)
  > Rotated secret looker-db-password
- **E8** (get_service_health {'start': '2026-12-13T13:31:00Z'})
  > No status-page incidents overlapping
- **E11** (search_tickets {'query': 'trackhub rate limit 429', 'limit': 8})
  > 429 =\> vendor rate limit (contract: 10 req/min)
- **E12** (repo_log {'path': 'config/ingestor.yaml', 'since': 'now-72h'})
  > perf(ingestor): raise poll_concurrency to 16 to cut cursor lag
- **E15** (repo_show {'commit': '4e14c01fb004ffc393b2c18daeca660a7555c1c2'})
  > -  poll_concurrency: 4
  > +  poll_concurrency: 16
- **E16** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_upstream_responses', 'resource': 'cloudrun/scan-ingestor;code_class=4xx', 'start': '2026-12-14T11:00:00Z'})
  > last=14.00 at 2026-12-14T14:40:00Z
  > first at 2026-12-14T13:05:00Z value=9.00
- **E17** (query_warehouse {'sql': "SELECT date_trunc('hour', ingest_ts) AS hr, COUNT(*) AS rows, MAX(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts > '2026-12-14T08:00:00Z' GROUP BY 1 ORDER BY 1"})
  > 2026-12-14 14:00:00 | 45 | 2026-12-14 13:35:47
  > 2026-12-14 13:00:00 | 69 | 2026-12-14 13:19:57
- **E18** (get_metric {'metric': 'logging.googleapis.com/user/ingestor_events_published', 'resource': 'cloudrun/scan-ingestor', 'start': '2026-12-14T11:00:00Z'})
  > 2026-12-14T14:40:00Z 5.00
  > 2026-12-14T13:05:00Z 5.00

## Usage
LLM calls: 14, input tokens: 162688, output tokens: 14527, tool calls: 23 (triage 8), wall time: 62.5s.
