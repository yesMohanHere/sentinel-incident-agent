# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.meter_reads freshness rose past the 90-minute SLA threshold (103 min at 06:50Z, 273 min at 09:40Z) because the hourly meter-reads pull stopped loading new hours; the last rows present are for read_hour 04:00Z. |
| **Why** | The on-prem head-end's TLS certificate was rotated at 05:58Z to a chain under 'Meridian Internal Root 2026', but meter-reads-pull still pins certs/meridian-root-2016.pem as its ca_bundle, so every pull fails certificate verification and no hours are loaded. |
| **What to change** | Configuration change: Point meter-reads-pull at the new root bundle: change headend.ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, then re-run the pull once for the hours missed since the rotation. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataproc/meter-reads-pull` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `onprem/meter-headend` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point meter-reads-pull at the new root bundle: change headend.ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, then re-run the pull once for the hours missed since the rotation. [E11] [E7] [E10]

Why this fixes it: The head-end certificate was rotated at 05:58Z to a chain under 'Meridian Internal Root 2026', while the pull still verifies against the 2016 root, so every request fails with CERTIFICATE_VERIFY_FAILED and no hours are written. The 2026 bundle is already in the repository and already used by billing-gateway, so switching the pin restores verification against the current chain without weakening TLS checks. Re-running the pull then refills the missing hours from the head-end, which keeps 7 days of reads.

Component: `dataproc/meter-reads-pull` (owner: metering-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/config/meter_reads.yaml
+++ b/config/meter_reads.yaml
@@ -3,7 +3,7 @@
   base_url: https://headend.grid.meridian.internal:8443
   path: /v2/reads
   timeout_s: 30
-  ca_bundle: certs/meridian-root-2016.pem
+  ca_bundle: certs/meridian-root-2026.pem
 spark:
   executor_memory: 4g
   executor_instances: 4
````

- `config/meter_reads.yaml`: Verify the head-end against the root its certificate now chains to; the 2026 bundle already exists in certs/ and is used by billing-gateway.

Confirm first:

- [ ] Confirm the head-end certificate now chains to Meridian Internal Root 2026 and that certs/meridian-root-2026.pem is that root.
- [ ] Confirm the head-end still retains reads for 05:00Z onward before planning the backfill.

### Steps for the engineer

1. Confirm with grid-it-automation / PKI-311 that the head-end certificate is now issued under Meridian Internal Root 2026 and that certs/meridian-root-2026.pem in the repo is the matching root bundle.
2. Merge the one-line change to config/meter_reads.yaml and deploy meter-reads-pull so the job picks up the new ca_bundle.
3. Before backfilling, check the head-end still serves the missed hours: run the pull for read_hour 05:00Z and confirm it returns 200 with 3 regions.
4. Re-run the hourly pull once for each missed hour from 05:00Z up to the current hour, in order, so raw.meter_reads is complete before the 11:00Z day-ahead forecast.
5. Confirm the next scheduled hourly run succeeds on its own and that freshness_minutes for bq/raw.meter_reads drops back under the 90-minute threshold.
6. Tell the load_forecast owner that the 11:00Z run should be re-checked against the backfilled table before market-bidding consumes it.

### Impact of the change

meter-reads-pull can authenticate to the head-end again and resumes loading hourly reads; the missing hours 05:00Z onward are restored so the 11:00Z day-ahead forecast and market-bidding read current data. Without the change the gap grows by one hour per failed run and the forecast is built on stale reads.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 2026 bundle in the repo is not the root the head-end actually chains to, so verification still fails. | low | Test one pull for a single hour before backfilling; billing-gateway already verifies successfully with this bundle. |
| The head-end no longer retains the missed hours, so the backfill returns empty or partial data. | low | Check the response for read_hour 05:00Z first; INC-204 records that the head-end keeps 7 days of reads. If hours are gone, escalate to the head-end owner rather than fabricating rows. |
| Re-running the pull for an hour already present writes duplicate rows into raw.meter_reads. | medium | Only re-run hours that are absent (05:00Z onward); check row counts per read_hour before and after, and confirm the write path is idempotent per hour before repeating any hour. |
| The 11:00Z forecast runs before the backfill completes and publishes on stale inputs. | medium | Backfill immediately after deploy and notify the load_forecast owner; re-run the forecast if it fired early. |

### How to validate it

| Check | Expected |
|---|---|
| Run the pull for read_hour 05:00Z and inspect the log line for the GET /v2/reads request. | HTTP 200 with 3 regions and 'Wrote 3 rows to raw.meter_reads', no SSLCertVerificationError. |
| Query raw.meter_reads for MAX(read_hour) and row count per hour after the backfill. | MAX(read_hour) is the current hour and every hour from 05:00Z onward has 3 rows per hour (15 rows for 00:00-04:00Z unchanged). |
| Watch custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads after the next scheduled run. | Freshness falls back under the 90-minute threshold and stays there. |
| Confirm the next scheduled meter_hourly pull_reads task instance. | Task succeeds on its own with no SSLError in the logs. |

### Rollback

Revert config/meter_reads.yaml to certs/meridian-root-2016.pem and redeploy meter-reads-pull.

Roll back when: Pulls still fail with CERTIFICATE_VERIFY_FAILED after the change, or the head-end is moved back to the 2016 chain.

### Alternatives not chosen

- Disable certificate verification (verify=False) in the pull.: Removes the check instead of fixing the trust anchor; it would accept any certificate and is broader than the fix needs.
- Ask grid-it-automation to roll the head-end back to the 2016 root.: The 2016 root expires 2027-01-15 and the migration is the intended change; rolling back undoes needed work and would break again.
- Wait for the next scheduled run without changing config.: Every run fails the same way, so the gap keeps growing and the 11:00Z forecast is missed.

### Later

- Code change: Add a check that the configured ca_bundle file exists and matches the head-end's current chain, or alert on repeated SSLCertVerificationError in meter-reads-pull, so a root rotation is caught before the freshness SLA breaches.
- Configuration change: Have PKI-311 track client readiness per consumer (metering-data had not confirmed) and require confirmation before a server certificate is moved to a new root.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The on-prem head-end's TLS certificate was rotated at 05:58Z to a chain under 'Meridian Internal Root 2026', but meter-reads-pull still pins certs/meridian-root-2016.pem as its ca_bundle, so every pull fails certificate verification and no hours are loaded. [E7] [E10] [E11]

**Trigger:** certificate_rotation on onprem/meter-headend by grid-it-automation at 2026-12-20T05:58:00Z (ticket PKI-311)

**Failure observed directly:** [E5] [E11]

## Detection
The abnormal condition is still active at the investigation clock: the pull task fails on every hourly run with a TLS certificate verification error, the table has received no new hours since 04:00Z, and the tier-1 day-ahead forecast that reads it is due at 11:00Z. [E5] [E1] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing (273 min at 09:40Z), the hourly pull has failed every hour since 06:05Z, and raw.meter_reads has no rows after read_hour 04:00Z, so hours are still missing where downstream consumers read. [E4] [E12] [E6]

## Impact
Hours 05:00Z onward are absent from raw.meter_reads (only 15 rows for 00:00-04:00Z exist), so the tier-1 day-ahead load forecast due at 11:00Z would be built on stale data and market-bidding would consume it; the gap grows by one hour per failed run until the trust bundle is fixed and the missing hours are re-pulled. [E12] [E1] [E3]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: Tier-1 table raw.meter_reads is breaching its 90-minute-per-hour SLA with hours 05:00Z onward missing and no recovery path without action; the tier-1 day-ahead load forecast built from it at 11:00Z and the tier-1 market-bidding application downstream are at risk, so external impact is limited so far but imminent. [E3] [E1] [E3]

## Causal chain
1. Head-end TLS certificate is replaced at 05:58Z and now chains to 'Meridian Internal Root 2026' (PKI-311); clients pinning the 2016 root were required to add the 2026 bundle first, and metering-data had not confirmed readiness. (2026-12-20T05:58:00Z) [E7] [E10]
2. meter-reads-pull still verifies the head-end against certs/meridian-root-2016.pem, so the first pull after the rotation fails with CERTIFICATE_VERIFY_FAILED. (2026-12-20T06:05:21Z) [E11] [E13]
3. All three retries fail and the hourly task instance ends failed, repeating every hour through 09:17Z. (2026-12-20T06:17:00Z) [E6] [E5]
4. No new hours are written to raw.meter_reads, so table freshness climbs past the 90-minute SLA and the alert fires. (2026-12-20T06:50:00Z) [E4] [E1]
5. Freshness keeps rising to 273 minutes at 09:40Z with the table still last loaded for read_hour 04:00Z, putting the 11:00Z day-ahead forecast at risk. (2026-12-20T09:40:00Z) [E4] [E12]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-19T15:20:00Z | meter-reads-pull 1.18 deployed (executor memory setting); pulls keep succeeding afterwards | E7 |
| 2026-12-20T05:05:00Z | Last successful pull: GET /v2/reads returns 200 and 3 rows are written | E13 |
| 2026-12-20T05:30:00Z | Cloud Interconnect packet loss begins in europe-west4 (resolved 08:10Z) | E8 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026 | E7 |
| 2026-12-20T06:05:21Z | First pull_reads failure: SSLCertVerificationError, unable to get local issuer certificate | E5 |
| 2026-12-20T06:50:00Z | Freshness alert MTR-1220-0650 fires at 103 minutes | E1 |
| 2026-12-20T09:17:00Z | Latest failed pull_reads task instance (run scheduled__2026-12-20T09:00:00Z) | E6 |
| 2026-12-20T09:40:00Z | Freshness at 273 minutes, still rising; table last loaded for read_hour 04:00Z | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end TLS certificate rotation at 05:58Z (PKI-311) moved the server to the 2026 root while meter-reads-pull still pins certs/meridian-root-2016.pem, so every pull fails TLS verification and raw.meter_reads stops receiving hours.. Rotation event precedes the first failure by 7 minutes; the error is a certificate verification failure; the config still pins the 2016 bundle while billing-gateway already uses the 2026 one; the ticket warned clients pinning the old root to add the new bundle and metering-data had not replied. [E7] [E11] [E10]
- **REFUTED**: Google Cloud Interconnect packet loss in europe-west4 (05:30-08:10Z) broke connectivity to the on-prem head-end and stalled ingestion.. The errors are TLS certificate verification failures, not network timeouts, and the pull still fails at 08:17Z and 09:17Z after the Interconnect event was resolved at 08:10Z. [E8] [E6]
- **REFUTED**: The 2026-12-19 deploy of meter-reads-pull 1.18 (executor memory 3g->4g) broke the pull job.. The diff only changes executor_memory, and the job ran successfully for hours after the deploy (03:05Z, 04:05Z, 05:05Z pulls returned 200 and wrote rows) until the certificate rotation. [E9] [E13]

## Confidence and gaps
The rotation event, the exact TLS verification error, the stale 2016 CA pin in config, the missing hours in the table and the downstream 11:00Z deadline all align; the competing Interconnect and deploy hypotheses are directly refuted by the error type and by successful pulls after the deploy.

Missing evidence:
- No live confirmation that the head-end still retains all missing hours (05:00Z onward) for backfill; only the closed postmortem INC-204 states it keeps 7 days of reads.
- No direct check of whether the 11:00Z load_forecast run will be skipped or will publish stale inputs.

Playbooks used: auth_permissions_connectivity, gcp_service, infra_config_change

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > No new meter reads. The day-ahead load forecast is built from this table at 11:00Z.
  > "observed_value": 103.0
  > The day-ahead load forecast is built from this table at 11:00Z.
  > "fired_at": "2026-12-20T06:50:00Z"
  > "condition": "value \> 90 for 10 minutes"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > - bq/ops.load_forecast (tier 1, bigquery_table)
  > SLA: each hour loaded within 90 minutes
  > - app/market-bidding (tier 1, application)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
  > last=273.00 at 2026-12-20T09:40:00Z
  > in window: min=3.00 max=273.00 mean=85.78 last=273.00 at 2026-12-20T09:40:00Z
  > 2026-12-20T06:50:00Z 103.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate')))
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > x12   dataproc/meter-reads-pull ERROR: pull_reads (try \<n\>/\<n\>): SSLError
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > meter_hourly.pull_reads failed: 4
  > start=2026-12-20T09:17:00Z | end=2026-12-20T09:17:24Z | dag_id=meter_hourly | task_id=pull_reads
  > start=2026-12-20T06:17:00Z | end=2026-12-20T06:17:24Z | dag_id=meter_hourly | task_id=pull_reads
  > start=2026-12-20T08:17:00Z | end=2026-12-20T08:17:24Z | dag_id=meter_hourly | task_id=pull_reads
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-19T15:20:00Z [deploy] dataproc/meter-reads-pull by ci-deployer: Deployed meter-reads-pull 1.18 (executor memory setting)
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > [RESOLVED] Google Cloud / Cloud Interconnect (europe-west4) 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z: Packet loss on Interconnect attachments in europe-west4
  > 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z: Packet loss on Interconnect attachments in europe-west4
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (search_tickets {'query': 'PKI-311 certificate rotation headend root', 'limit': 10})
  > Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved.
  > No reply yet: metering-data.
- **E11** (repo_grep {'pattern': 'ca_bundle|meridian-root|root_2026|verify='})
  > HEAD:config/meter_reads.yaml:6:  ca_bundle: certs/meridian-root-2016.pem
  > HEAD:config/billing_gateway.yaml:2:  ca_bundle: certs/meridian-root-2026.pem
- **E12** (query_warehouse {'sql': "SELECT MAX(read_hour) AS max_hour, MIN(read_hour) AS min_hour, COUNT(*) AS rows FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 00:00:00'"})
  > 2026-12-20 04:00:00+00:00 | 2026-12-20 00:00:00+00:00 | 15
- **E13** (search_logs {'component': 'meter-reads-pull', 'start': '2026-12-20T03:00:00Z', 'end': '2026-12-20T06:10:00Z', 'order': 'oldest', 'limit': 15})
  > 2026-12-20T05:05:00Z INFO    dataproc/meter-reads-pull: GET /v2/reads hour=2026-12-20T04:00:00Z -\> 200, 3 regions
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > 2026-12-20T04:05:00Z INFO    dataproc/meter-reads-pull: GET /v2/reads hour=2026-12-20T03:00:00Z -\> 200, 3 regions

## Usage
LLM calls: 9, input tokens: 92126, output tokens: 11776, tool calls: 19 (triage 9), wall time: 49.8s.
