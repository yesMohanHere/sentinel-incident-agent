# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.meter_reads stopped receiving hourly loads: freshness_minutes rose from 53 at 06:00Z to 273 at 09:40Z (alert fired at 06:50Z at 103), and the hourly meter_hourly.pull_reads task has failed on every run since 06:00Z with an SSL certificate verification error against the on-prem head-end. |
| **Why** | The on-prem head-end TLS certificate was rotated at 05:58Z to a chain under the new 'Meridian Internal Root 2026' root, but config/meter_reads.yaml still pins ca_bundle certs/meridian-root-2016.pem, so pull_reads fails certificate verification and no hourly loads reach raw.meter_reads. |
| **What to change** | Configuration change: Point the meter-reads pull job at the new CA bundle: change ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, then backfill the missing read_hours oldest first. **(PROPOSED, NOT APPLIED)** |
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

Point the meter-reads pull job at the new CA bundle: change ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, then backfill the missing read_hours oldest first. [E10] [E7] [E5]

Why this fixes it: The head-end certificate was rotated at 05:58Z to a chain under Meridian Internal Root 2026, but the job still verifies against the 2016 root, so every pull_reads attempt fails CERTIFICATE_VERIFY_FAILED and no hourly loads reach raw.meter_reads. The 2026 root is already in the repo and billing_gateway.yaml already uses it; switching the pinned bundle restores trust in the current chain without weakening verification, which is what lets the hourly loads resume.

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

- `config/meter_reads.yaml`: Pin the current Meridian Internal Root 2026 bundle, which is already committed at certs/meridian-root-2026.pem and used by billing_gateway.yaml, so pull_reads can validate the rotated head-end chain. pull.py already passes verify=head["ca_bundle"], so no code change is needed.

Confirm first:

- [ ] Confirm with grid-it-automation (PKI-311) that the head-end rotation is complete and final and the served chain terminates at Meridian Internal Root 2026.
- [ ] Confirm certs/meridian-root-2026.pem in the repo is the full root certificate (the export shows only the subject header).

### Steps for the engineer

1. Confirm with the PKI-311 owner (grid-it-automation) that the head-end rotation is complete and final, and that the served chain terminates at Meridian Internal Root 2026; metering-data never acknowledged readiness.
2. Review the one-line change to config/meter_reads.yaml and merge it, then deploy dataproc/meter-reads-pull through the normal ci-deployer path.
3. Trigger pull_reads for a single missing hour (05:00Z) and confirm it returns data instead of CERTIFICATE_VERIFY_FAILED.
4. Backfill the missing read_hours 05:00Z through the newest hour with no rows, oldest first: for each hour, first check raw.meter_reads has no rows for that read_hour, then clear pull_reads for that hour (the load appends, so a blind re-run would duplicate rows).
5. Confirm the next scheduled hourly run succeeds and raw.meter_reads freshness_minutes falls back under 90.
6. If the backfill is not complete before 11:00Z, re-run the 11:00Z ops.load_forecast and the dependent app/market-bidding run once the hours are loaded, and record the delay.

### Impact of the change

Restores hourly loads into raw.meter_reads so freshness returns under the 90-minute SLA and the 11:00Z day-ahead forecast and market bidding run on current data. Without it, raw.meter_reads stays stale (273 minutes at 09:40Z) and hours 05:00Z onward remain missing.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The head-end rotation is not final or the served chain is incomplete, so the 2026 root still fails verification and the job keeps failing. | low | Confirm with grid-it-automation before release and test one hour (05:00Z) before backfilling; if it still fails, revert and escalate under PKI-311 rather than disabling verification. |
| Backfilling an hour that is already present duplicates rows in raw.meter_reads because the load appends. | medium | Check raw.meter_reads for each read_hour before clearing pull_reads for it, and process hours oldest first. |
| The 11:00Z day-ahead forecast runs on stale input if the backfill is not finished in time. | medium | Prioritise the backfill and re-run ops.load_forecast and app/market-bidding after the hours are loaded if 11:00Z is missed. |

### How to validate it

| Check | Expected |
|---|---|
| Trigger pull_reads for read_hour 05:00Z after deploy | Task succeeds and returns reads instead of CERTIFICATE_VERIFY_FAILED |
| Query raw.meter_reads for read_hour >= 05:00Z | Rows present for every missing hour, roughly 102k meters each, with no duplicate read_hour rows |
| custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads after the next scheduled run | Falls back under 90 minutes |
| meter_hourly.pull_reads task state on the next scheduled run | state=success, no SSLError |

### Rollback

Revert the ca_bundle line in config/meter_reads.yaml to certs/meridian-root-2016.pem and redeploy meter-reads-pull; do not disable TLS verification.

Roll back when: pull_reads still fails with CERTIFICATE_VERIFY_FAILED after the change, or the PKI team says the head-end rotation is being rolled back.

### Alternatives not chosen

- Disable TLS verification in pull.py: Violates security policy SP-12 and runbook RB-7; it hides the trust problem instead of fixing it.
- Revert the head-end certificate to the 2016 root: The 2016 root expires 2027-01-15 and the move to the 2026 root is the planned change; the client must move to the current root.
- Roll back the 1.18 executor-memory deploy: The failure is a TLS trust error starting minutes after the certificate rotation, not a memory problem.

### Later

- Configuration change: Add a pre-rotation readiness gate so client teams must confirm before a server certificate is moved (metering-data was never confirmed for PKI-311).
- Code change: Alert directly on meter_hourly.pull_reads task failures, not only on raw.meter_reads freshness, and add a CI check that pinned ca_bundle paths match the current PKI root.
- Code change: Update runbook RB-7 to include the CA-bundle step for certificate rotations.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.validation[1].expected: 102

## Root cause
The on-prem head-end TLS certificate was rotated at 05:58Z to a chain under the new 'Meridian Internal Root 2026' root, but config/meter_reads.yaml still pins ca_bundle certs/meridian-root-2016.pem, so pull_reads fails certificate verification and no hourly loads reach raw.meter_reads. [E7] [E10] [E11]

**Trigger:** certificate_rotation on onprem/meter-headend at 2026-12-20T05:58:00Z (ticket PKI-311)

**Failure observed directly:** [E5] [E10] [E11]

## Detection
The tier-1 table raw.meter_reads has been stale beyond its 90-minute SLA since about 06:00Z, the ingestion job is still failing with a TLS trust error, and no one has acted; the missing hours are not loaded and the 11:00Z day-ahead forecast depends on this table. [E1] [E5] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing (273 min at 09:40Z), the hourly pull_reads task has failed every hour since 06:00Z, and raw.meter_reads has no rows for read_hour 05:00Z onward, so the missing hours have not been made good. [E4] [E6] [E13]

## Impact
Hours 05:00Z through 09:00Z (approx. 5 hourly loads, ~102k meters each) are missing from raw.meter_reads and the pull job keeps failing, so the table is stale by 273 minutes at 09:40Z. If not fixed before 11:00Z, the day-ahead load forecast and market bidding run on stale input. The head-end keeps 7 days of reads, so the missing hours can be backfilled once the trust anchor is fixed. [E13] [E4] [E11]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: Tier-1 table raw.meter_reads is stale well beyond its 90-minute SLA with ongoing impact (hours 05:00Z onward missing), and the tier-1 downstream chain bq/ops.load_forecast -> app/market-bidding is at risk for the 11:00Z day-ahead forecast; no evidence yet of wrong customer-facing data, so SEV2 rather than SEV1. [E3] [E3] [E1]

## Causal chain
1. Head-end TLS certificate is replaced at 05:58Z with a chain under the new Meridian Internal Root 2026 (PKI-311); the metering team had not confirmed readiness. (2026-12-20T05:58:00Z) [E7] [E11]
2. pull_reads connects to headend.grid.meridian.internal:8443 with verify=certs/meridian-root-2016.pem, which cannot validate the new chain, so every attempt fails with CERTIFICATE_VERIFY_FAILED. (2026-12-20T06:05:21Z) [E5] [E10] [E10]
3. The hourly meter_hourly.pull_reads task fails on all three tries for the 06:00Z run and every run after it, so no new rows are loaded into raw.meter_reads. (2026-12-20T06:17:00Z) [E6] [E13]
4. raw.meter_reads freshness grows past the 90-minute SLA and the alert fires at 06:50Z, continuing to climb to 273 minutes by 09:40Z. (2026-12-20T06:50:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-20T05:07:00Z | Last successful load into raw.meter_reads (read_hour 04:00Z). | E13 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026. | E7 |
| 2026-12-20T06:05:21Z | First CERTIFICATE_VERIFY_FAILED error from pull_reads. | E5 |
| 2026-12-20T06:17:00Z | meter_hourly.pull_reads for the 06:00Z run fails after 3 tries. | E6 |
| 2026-12-20T06:50:00Z | Freshness alert fires at 103 minutes. | E1 |
| 2026-12-20T09:17:00Z | Latest failed pull_reads run (09:00Z schedule). | E6 |
| 2026-12-20T09:40:00Z | Freshness at 273 minutes and still rising at the investigation clock. | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end certificate rotation to Meridian Internal Root 2026 (PKI-311) broke the puller because config/meter_reads.yaml still pins the 2016 root CA.. The rotation at 05:58Z precedes the first CERTIFICATE_VERIFY_FAILED at 06:05Z; the config still pins certs/meridian-root-2016.pem while the 2026 root exists and billing-gateway already uses it; PKI-311 notes metering-data had not confirmed readiness. [E7] [E10] [E11]
- **REFUTED**: Google Cloud Interconnect packet loss in europe-west4 (05:30Z-08:10Z) stalled ingestion.. The failures are TLS certificate-verification errors, not packet loss or timeouts, and they continued through 09:17Z, over an hour after the Interconnect event resolved at 08:10Z. [E8] [E5] [E6]
- **REFUTED**: The executor-memory change in meter-reads-pull 1.18 (deployed 12-19 15:20Z) broke the pull job.. The job loaded successfully for about 14 hours after that deploy (last load 05:07Z), and the diff only changes executor_memory from 3g to 4g, which cannot cause a TLS chain error. [E9] [E13] [E5]

## Confidence and gaps
The mechanism is directly observed: a TLS trust failure in pull_reads starting minutes after the documented head-end certificate rotation, with the old root still pinned in config and the new root already present in the repo; the two alternative causes (Interconnect packet loss, executor-memory deploy) are contradicted by the error type and timing.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 102

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > raw.meter_reads freshness above 90 minutes
  > The day-ahead load forecast is built from this table at 11:00Z.
  > "fired_at": "2026-12-20T06:50:00Z"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > SLA: each hour loaded within 90 minutes
  > - bq/ops.load_forecast (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > last=273.00 at 2026-12-20T09:40:00Z
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate')))
  > dataproc/meter-reads-pull ERROR: pull_reads (try \<n\>/\<n\>): SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal'
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > pull_reads (try 1/3): SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
  > [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > meter_hourly.pull_reads failed: 4
  > run_id=scheduled__2026-12-20T06:00:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-20T09:00:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z: Packet loss on Interconnect attachments in europe-west4
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (repo_grep {'pattern': 'meridian-root|ca_bundle|Root 2026'})
  > HEAD:config/meter_reads.yaml:6:  ca_bundle: certs/meridian-root-2016.pem
  > verify=head["ca_bundle"]
- **E11** (search_tickets {'query': 'PKI-311 head-end certificate rotation root CA', 'limit': 8})
  > Head-end is scheduled for 2026-12-20 05:58Z. Confirmed ready: billing-gateway. No reply yet: metering-data.
  > the head-end keeps 7 days of reads
  > Confirmed ready: billing-gateway. No reply yet: metering-data.
  > No reply yet: metering-data.
- **E13** (query_warehouse {'sql': "SELECT read_hour, MAX(loaded_at) AS last_loaded, COUNT(*) AS rows, SUM(meters_reporting) AS meters FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 00:00:00+00' GROUP BY 1 ORDER BY 1", 'max_rows': 30})
  > 2026-12-20 04:00:00+00:00 | 2026-12-20 05:07:00+00:00 | 3 | 102560

## Usage
LLM calls: 9, input tokens: 90693, output tokens: 10806, tool calls: 18 (triage 9), wall time: 43.7s.
