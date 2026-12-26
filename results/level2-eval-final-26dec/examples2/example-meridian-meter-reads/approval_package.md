# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | bq/raw.meter_reads stopped receiving hourly meter reads: freshness rose from a ~28 min baseline to 273 min by 09:40Z, the hourly meter_hourly.pull_reads task failed on the 06:00, 07:00, 08:00 and 09:00Z runs with TLS certificate verification errors, and all three regions still end at read_hour 04:00Z. |
| **Why** | The on-prem meter head-end's TLS certificate was moved to the new Meridian Internal Root 2026 chain at 05:58Z, but dataproc/meter-reads-pull still pins the old CA bundle certs/meridian-root-2016.pem, so every pull_reads call fails certificate verification and no hourly reads are loaded. |
| **What to change** | Configuration change: Point the meter-reads-pull job at the new root CA bundle (certs/meridian-root-2026.pem) in config/meter_reads.yaml, redeploy the job, then backfill the missing read hours 05:00Z through 08:00Z one run per hour. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataproc/meter-reads-pull` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `onprem/meter-headend` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point the meter-reads-pull job at the new root CA bundle (certs/meridian-root-2026.pem) in config/meter_reads.yaml, redeploy the job, then backfill the missing read hours 05:00Z through 08:00Z one run per hour. [E10] [E15] [E11]

Why this fixes it: The head-end server certificate was moved to the Meridian Internal Root 2026 chain at 05:58Z under PKI-311, but the pull job still verifies TLS against the 2016 root, so every pull_reads call fails certificate verification and no hourly reads land. Switching the pinned bundle to the 2026 root that already exists in the repo and is already used by billing-gateway restores trust in the head-end's current certificate; the rotation itself is required (the 2016 root expires 2027-01-15) and must not be reverted. The missed hours are then recovered by re-pulling them, since the head-end retains 7 days of reads.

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

- `config/meter_reads.yaml`: Verify the head-end's new certificate against the Meridian Internal Root 2026 bundle instead of the retired 2016 root; the 2026 bundle already exists in certs/ and is used by config/billing_gateway.yaml.

Confirm first:

- [ ] Confirm the head-end is serving the Meridian Internal Root 2026 chain (PKI-311 rotation at 05:58Z) and that certs/meridian-root-2026.pem is the current root.
- [ ] Confirm the write step of the pull is safe to run once per missing hour (row counts per read_hour before and after), since the DAG definition and write code were not fully visible.

### Steps for the engineer

1. Confirm the head-end is serving the 2026 chain (PKI-311 rotation at 05:58Z) and that certs/meridian-root-2026.pem in the repo is the current root; do not restore the 2016 bundle.
2. Apply the one-line change to config/meter_reads.yaml and redeploy/sync dataproc/meter-reads-pull so the job loads the new config.
3. Run one manual pull for a single missing hour (05:00Z) and confirm in the job logs 'GET /v2/reads hour=... -> 200, 3 regions' and 'Wrote 3 rows to raw.meter_reads'.
4. Check SELECT read_hour, count(*) FROM raw.meter_reads GROUP BY 1 for the hours 05:00Z-08:00Z; skip any hour already present, then backfill the missing hours in order, one run per hour with the hour passed explicitly (do not blindly re-run the four failed DAG runs, since the write step's idempotency is unverified).
5. After the backfill, confirm raw.meter_reads has exactly 3 rows (one per region) for every hour from 05:00Z onward and that table freshness has returned toward the ~28 min baseline.
6. If the backfill does not complete before 11:00Z, repeat the day-ahead forecast run (ops.load_forecast) after the reads land so it is not built on stale data.

### Impact of the change

Restores hourly meter reads into raw.meter_reads for the 05:00Z-08:00Z hours and onward, bringing table freshness back under the 90-minute SLA and letting the 11:00Z day-ahead load forecast be built on current reads. Without it, the pull keeps failing TLS verification, the table stays stale, and the forecast and downstream market bidding run on stale data.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The head-end is still serving an intermediate chain not rooted in the 2026 bundle, so the pull keeps failing with a different TLS error. | low | Test one manual pull for 05:00Z before backfilling; if it fails, escalate to grid-it/PKI rather than restoring the 2016 bundle. |
| Backfilling by re-running the failed DAG runs duplicates rows if the write step appends, or writes the current hour if the DAG derives the hour from the current time. | medium | Run one pull per missing hour with the hour passed explicitly, and check row counts per read_hour (expect 3) before and after each run. |
| The 11:00Z day-ahead forecast is built from raw.meter_reads before the backfill lands. | medium | Prioritise the backfill before 11:00Z; if it slips, repeat the forecast run after the reads are loaded. |

### How to validate it

| Check | Expected |
|---|---|
| Job logs for the manual 05:00Z pull | GET /v2/reads hour=2026-12-20T05:00:00Z -> 200, 3 regions and Wrote 3 rows to raw.meter_reads |
| SELECT read_hour, count(*) FROM raw.meter_reads WHERE read_hour >= '2026-12-20 05:00:00+00:00' GROUP BY 1 | 3 rows for each hour 05:00Z, 06:00Z, 07:00Z, 08:00Z (and later hours as they land) |
| custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads | Falls from 273 min back toward the ~28 min baseline and stays below 90 |
| meter_hourly.pull_reads task status on the next scheduled run | Succeeds instead of failing with SSLCertVerificationError |

### Rollback

Revert config/meter_reads.yaml to ca_bundle: certs/meridian-root-2016.pem and redeploy dataproc/meter-reads-pull.

Roll back when: The pull fails with a TLS error other than the old 'unable to get local issuer certificate' after the change, indicating the head-end chain is not under the 2026 root; escalate to grid-it/PKI instead of leaving the job broken.

### Alternatives not chosen

- Disable TLS verification on the pull (verify=False): Removes the check that protects the meter data path and does not address the rotated certificate; unacceptable for production.
- Restore the 2016 root bundle or ask grid-it to roll the head-end back: The 2016 root expires 2027-01-15 and the rotation is a required PKI change; reverting would only postpone the failure.
- Raise the freshness threshold or add retries: The data is genuinely missing; a threshold or retry change hides the symptom without loading any reads.

### Later

- Escalate: Close the PKI-311 loop with grid-it: metering-data never confirmed it had added the 2026 root, so other pinned clients may be caught by the same rotation.
- Code change: Make the raw.meter_reads write idempotent on (read_hour, region) so a repeated or backfilled run cannot duplicate rows.
- Configuration change: Alert on meter_hourly.pull_reads task failure directly, not only on table freshness, which took ~45 minutes to fire after the first failure.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.follow_ups[2].description: 45

## Root cause
The on-prem meter head-end's TLS certificate was moved to the new Meridian Internal Root 2026 chain at 05:58Z, but dataproc/meter-reads-pull still pins the old CA bundle certs/meridian-root-2016.pem, so every pull_reads call fails certificate verification and no hourly reads are loaded. [E7] [E11] [E12]

**Trigger:** PKI-311 certificate rotation: head-end TLS certificate replaced at 2026-12-20T05:58:00Z (new chain under Meridian Internal Root 2026)

**Failure observed directly:** [E5] [E10] [E15]

## Detection
The alerting metric really crossed its threshold and the condition is still active: the pull job cannot authenticate to the head-end, no hourly loads have landed since the 04:00Z hour, and the tier-1 day-ahead forecast built from this table at 11:00Z is at risk. Someone must act (update the pinned CA bundle and backfill). [E1] [E5] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness was still climbing at the investigation clock (273 min at 09:40Z), the hourly pull has failed on every run since 06:00Z, and raw.meter_reads still holds no reads after the 04:00Z hour, so the missing hours have not been made good. [E4] [E6] [E14]

## Impact
No meter reads have been loaded for the 05:00Z hour onward (last loaded read_hour 04:00Z at 05:07Z), so raw.meter_reads is stale beyond its 90-minute SLA and the 11:00Z day-ahead load forecast will be built on stale reads unless the pull is fixed first. The missing hours are recoverable because the head-end retains 7 days of reads; nothing has been lost or duplicated so far. [E14] [E3] [E11]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: A tier-1 table with a 90-minute per-hour SLA has been stale for roughly 5 hours (approx. 04:00Z hour onward), breaching SLA, and the tier-1 day-ahead load forecast that feeds app/market-bidding is built from it at 11:00Z. No data is lost (the head-end keeps 7 days of reads) and no external customer-facing wrong data has been observed yet, so SEV2 rather than SEV1. [E3] [E1] [E11]

## Causal chain
1. PKI-311 rotates the head-end server certificate to the Meridian Internal Root 2026 chain at 05:58Z; metering-data never confirmed it had added the new root. (2026-12-20T05:58:00Z) [E7] [E11]
2. dataproc/meter-reads-pull still pins the 2016 root bundle, so its first pull after the rotation fails TLS verification. (2026-12-20T06:05:21Z) [E10] [E12]
3. All three retries fail and the hourly meter_hourly.pull_reads task fails for the 06:00Z run and every run after it. (2026-12-20T06:17:00Z) [E6] [E5]
4. No new rows land in raw.meter_reads, so table freshness climbs past the 90-minute threshold and the alert fires. (2026-12-20T06:50:00Z) [E4] [E1] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-20T05:05:00Z | Last successful head-end pull (hour 04:00Z, 3 regions) | E12 |
| 2026-12-20T05:07:00Z | Last rows written to raw.meter_reads | E12 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced with the Meridian Internal Root 2026 chain (PKI-311) | E7 |
| 2026-12-20T06:05:21Z | First pull_reads TLS verification failure | E12 |
| 2026-12-20T06:50:00Z | Freshness alert fires at 103 minutes | E1 |
| 2026-12-20T09:17:00Z | Latest failed pull_reads run (09:00Z scheduled run, try 3) | E6 |
| 2026-12-20T09:40:00Z | Freshness still rising, 273 minutes at the investigation clock | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end certificate rotation to the 2026 root left our pull job pinning the 2016 CA bundle, breaking TLS verification.. Rotation at 05:58Z precedes the first TLS failure at 06:05Z; the config still pins meridian-root-2016.pem while billing-gateway already uses the 2026 bundle; PKI-311 names metering-data as not confirmed ready. [E7] [E15] [E11]
- **REFUTED**: Cloud Interconnect packet loss in europe-west4 (05:30-08:10Z) broke connectivity to the head-end.. The errors are TLS certificate verification failures, not timeouts or packet loss, and they continue after the Interconnect event resolved at 08:10Z. [E8] [E5]
- **REFUTED**: The 2026-12-19 deploy of meter-reads-pull 1.18 (executor memory 3g->4g) introduced a defect.. The diff only changes spark executor memory, and the job pulled successfully at 05:05Z, about 14 hours after the deploy. [E9] [E12]
- **REFUTED**: The head-end API itself is down or erroring (vendor outage).. The failure is our client rejecting the server chain ('unable to get local issuer certificate'), not a 5xx/timeout from the head-end, and billing-gateway on the 2026 bundle is unaffected. [E5] [E15]

## Confidence and gaps
The rotation event, the pinned old CA bundle in config, the exact TLS verification error, the failed hourly runs and the stale table rows all line up in time and mechanism; competing causes (Interconnect, deploy, vendor outage) are each contradicted by evidence.

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect, api_dependency

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 103.0
  > The day-ahead load forecast is built from this table at 11:00Z.
  > "fired_at": "2026-12-20T06:50:00Z"
  > "condition": "value \> 90 for 10 minutes"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > - bq/ops.load_forecast (tier 1, bigquery_table)
  > SLA: each hour loaded within 90 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > last=273.00 at 2026-12-20T09:40:00Z
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
  > 2026-12-20T06:50:00Z 103.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate')))
  > x12   dataproc/meter-reads-pull ERROR: pull_reads (try \<n\>/\<n\>): SSLError
  > unable to get local issuer certificate
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > meter_hourly.pull_reads failed: 4
  > start=2026-12-20T06:17:00Z | end=2026-12-20T06:17:24Z | dag_id=meter_hourly | task_id=pull_reads
  > start=2026-12-20T09:17:00Z | end=2026-12-20T09:17:24Z | dag_id=meter_hourly | task_id=pull_reads
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > [RESOLVED] Google Cloud / Cloud Interconnect (europe-west4) 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (repo_read_file {'path': 'config/meter_reads.yaml'})
  > ca_bundle: certs/meridian-root-2016.pem
- **E11** (search_tickets {'query': 'PKI-311 certificate rotation headend root CA', 'limit': 8})
  > Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved.
  > the head-end keeps 7 days of reads.
  > Confirmed ready: billing-gateway. No reply yet: metering-data.
  > No reply yet: metering-data.
- **E12** (search_logs {'component': 'dataproc/meter-reads-pull', 'start': '2026-12-20T04:30:00Z', 'end': '2026-12-20T07:00:00Z', 'order': 'oldest', 'limit': 15})
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > 2026-12-20T05:05:00Z INFO    dataproc/meter-reads-pull: GET /v2/reads hour=2026-12-20T04:00:00Z -\> 200, 3 regions
  > 2026-12-20T05:07:00Z INFO    dataproc/meter-reads-pull: Wrote 3 rows to raw.meter_reads
- **E14** (query_warehouse {'sql': "SELECT region, max(read_hour) AS last_read_hour, max(loaded_at) AS last_loaded_at, count(*) AS rows FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 00:00:00+00' GROUP BY region ORDER BY region", 'max_rows': 20})
  > north | 2026-12-20 04:00:00+00:00 | 2026-12-20 05:07:00+00:00 | 5
  > south | 2026-12-20 04:00:00+00:00 | 2026-12-20 05:07:00+00:00 | 5
  > west | 2026-12-20 04:00:00+00:00 | 2026-12-20 05:07:00+00:00 | 5
- **E15** (repo_grep {'pattern': 'meridian-root-20(16|26)'})
  > HEAD:config/billing_gateway.yaml:2:  ca_bundle: certs/meridian-root-2026.pem
  > HEAD:config/meter_reads.yaml:6:  ca_bundle: certs/meridian-root-2016.pem

## Usage
LLM calls: 11, input tokens: 115110, output tokens: 11541, tool calls: 21 (triage 9), wall time: 46.0s.
