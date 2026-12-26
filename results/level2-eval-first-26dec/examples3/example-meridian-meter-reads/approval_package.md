# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | bq/raw.meter_reads stopped receiving new hourly meter reads: freshness climbed from a normal 3-53 min cycle to 103 min at 06:50Z and 273 min at 09:40Z, while every hourly meter_hourly.pull_reads run from 06:00Z onward failed with an SSL certificate verification error against the on-prem head-end. |
| **Why** | The on-prem head-end's TLS certificate was rotated to the Meridian Internal Root 2026 at 05:58Z, but the meter-reads pull job still pins the old root (certs/meridian-root-2016.pem) in config/meter_reads.yaml, so every pull fails certificate verification and no reads are loaded. |
| **What to change** | Configuration change: Point the meter-reads pull job at the new root CA: change ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, redeploy meter-reads-pull, then re-run the failed pull_reads and build_load_curve runs for the hours missed since 06:00Z. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `dataproc/meter-reads-pull` |
| **Alerts in this incident** | 1 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `dataproc/meter-reads-pull` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Configuration change

**PROPOSED, NOT APPLIED**

Point the meter-reads pull job at the new root CA: change ca_bundle in config/meter_reads.yaml from certs/meridian-root-2016.pem to certs/meridian-root-2026.pem, redeploy meter-reads-pull, then re-run the failed pull_reads and build_load_curve runs for the hours missed since 06:00Z. [E11] [E10] [E5]

Why this fixes it: The head-end server certificate moved to Meridian Internal Root 2026 at 05:58Z under PKI-311, and every pull_reads run since 06:05Z fails with CERTIFICATE_VERIFY_FAILED because the job still pins the 2016 root. billing_gateway.yaml was already migrated to the 2026 bundle; metering-data was the client that never confirmed readiness. Updating the pinned bundle restores trust in the new chain, which is the only thing blocking reads from loading. The 2016 root expires 2027-01-15 and the rotation is mandated, so this is the migration that had to happen anyway, not a revert.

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

- `config/meter_reads.yaml`: Trust the Meridian Internal Root 2026 chain that the head-end now presents. certs/meridian-root-2026.pem already exists in the repo and jobs/meter_reads/pull.py already passes verify=head["ca_bundle"], so no code change is needed.

Confirm first:

- [ ] Confirm the deployed meter-reads-pull ca_bundle matches repo HEAD (certs/meridian-root-2016.pem) and that certs/meridian-root-2026.pem is present in the deployed bundle.
- [ ] Confirm with grid-it-automation (PKI-311) that the head-end chain is complete and stable, so a failed verification after the change is not a second server-side issue.

### Steps for the engineer

1. Confirm the deployed meter-reads-pull config on the cluster still pins certs/meridian-root-2016.pem (repo HEAD does), and that certs/meridian-root-2026.pem is present in the deployed bundle.
2. Merge the one-line change to config/meter_reads.yaml and let ci-deployer redeploy meter-reads-pull, as it did for the 1.18 deploy.
3. Watch the next scheduled meter_hourly.pull_reads run: it should succeed with no SSLCertVerificationError in dataproc/meter-reads-pull logs.
4. Re-run meter_hourly.pull_reads for the failed runs scheduled__2026-12-20T06:00:00Z, 07:00, 08:00 and 09:00 (and any later hour that failed before the fix landed), oldest first; the head-end keeps 7 days of reads so this is a plain re-run.
5. Then re-run meter_hourly.build_load_curve for the same runs, which are upstream_failed, oldest first.
6. Before the 11:00Z forecast, verify raw.meter_reads has 3 rows for every read_hour from 2026-12-20 05:00:00Z through the latest closed hour and that freshness is back in its normal 3-53 min band.

### Impact of the change

Restores hourly meter reads into raw.meter_reads, which currently stops at read_hour 2026-12-20 04:00:00Z, so the 11:00Z day-ahead load forecast and market bidding are built on current data instead of stale reads. Without it, every hourly pull keeps failing and the gap grows until the head-end's 7-day retention window starts to close.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The deployed ca_bundle differs from repo HEAD, so the redeploy does not change what the job actually uses. | low | Check the deployed config before merging; if it differs, reconcile it in the same change. |
| The 2026 bundle in the repo lacks an intermediate the head-end now sends, so verification still fails after the change. | low | Test one pull_reads run immediately after deploy; if it still fails verification, escalate to grid-it-automation under PKI-311 rather than reverting to the 2016 root. |
| Re-running the missed hours loads duplicate rows into raw.meter_reads if a run partially succeeded. | low | Check row counts per read_hour before and after each re-run; the table currently has 3 rows per hour and no rows after read_hour 04:00Z. |

### How to validate it

| Check | Expected |
|---|---|
| Next scheduled meter_hourly.pull_reads run state and dataproc/meter-reads-pull logs | state=success and no SSLCertVerificationError entries |
| SELECT read_hour, count(*) FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 05:00:00' GROUP BY 1 ORDER BY 1 | 3 rows for every hour from 2026-12-20 05:00:00Z through the latest closed hour |
| custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads | back in the normal 3-53 minute band, below the 90-minute SLA |
| meter_hourly.build_load_curve task instances for the re-run hours | state=success instead of upstream_failed |

### Rollback

Revert the config/meter_reads.yaml commit and redeploy meter-reads-pull. Do not restore the 2016 bundle as a fix: the head-end no longer presents that chain, so reverting only stops churn while grid-it-automation supplies a corrected 2026 bundle.

Roll back when: pull_reads still fails certificate verification after the redeploy, or the 2026 bundle is found to be missing an intermediate the head-end sends.

### Alternatives not chosen

- Disable TLS verification in jobs/meter_reads/pull.py (verify=False): Removes the check instead of trusting the rotated chain, and leaves the job unable to detect a real MITM or expired certificate.
- Revert the head-end to the 2016 root: The rotation is mandated under PKI-311 and the 2016 root expires 2027-01-15; the server side is not ours to undo and billing-gateway already moved.
- Wait for grid-it-automation to act: The server rotation is already done and correct; the remaining gap is our own pinned bundle, so waiting only extends the missing-reads window.

### Later

- Configuration change: Reply to PKI-311 confirming metering-data is ready and grep the repo for any other consumer still pinning certs/meridian-root-2016.pem (only config/meter_reads.yaml matched).
- Code change: Add a pre-rotation check or alert on pinned ca_bundle expiry so client migrations are confirmed before a server certificate is moved.
- Configuration change: Remove certs/meridian-root-2016.pem after the 2016 root expires on 2027-01-15, and consider paging on raw.meter_reads freshness earlier than the 90-minute SLA given the 11:00Z forecast depends on it.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The on-prem head-end's TLS certificate was rotated to the Meridian Internal Root 2026 at 05:58Z, but the meter-reads pull job still pins the old root (certs/meridian-root-2016.pem) in config/meter_reads.yaml, so every pull fails certificate verification and no reads are loaded. [E7] [E10] [E11]

**Trigger:** Head-end TLS certificate rotation under ticket PKI-311 at 2026-12-20T05:58:00Z (grid-it-automation), while metering-data had not migrated its ca_bundle

**Failure observed directly:** [E5] [E11] [E10]

## Detection
The abnormal condition is ongoing and has left tier-1 data missing: hourly pulls have failed since 06:05Z, the table's newest read_hour is 04:00Z, and the 11:00Z load forecast depends on this table. [E4] [E5] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still rising (273 min at 09:40Z), the 06:00-09:00Z pull runs all failed on TLS verification, and raw.meter_reads still lacks read hours after 04:00Z with no backfill performed. [E4] [E18] [E6]

## Impact
Read hours after 04:00Z on 2026-12-20 are missing from raw.meter_reads (last load 05:07Z, 5 hours loaded for the day), so the 11:00Z day-ahead load forecast and market bidding would be built on stale data. The head-end keeps 7 days of reads, so the gap is recoverable by backfill once trust is restored, but nothing has been backfilled yet. [E15] [E18] [E10]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: Tier-1 table bq/raw.meter_reads has breached its 90-minute-per-hour SLA for four consecutive hours and is still stale; the tier-1 downstream chain bq/ops.load_forecast -> app/market-bidding is at risk because the day-ahead forecast is built at 11:00Z. No evidence yet of wrong customer-facing output, so SEV2 rather than SEV1. [E3] [E3] [E1]

## Causal chain
1. PKI-311 moves the head-end server certificate to the Meridian Internal Root 2026 at 05:58Z; clients pinning the old root were required to add the 2026 bundle first, and metering-data had not replied. (2026-12-20T05:58:00Z) [E7] [E10]
2. config/meter_reads.yaml still pins ca_bundle certs/meridian-root-2016.pem, so the pull job does not trust the new chain. (2026-12-20T05:58:00Z) [E11]
3. The 06:00Z meter_hourly.pull_reads run fails all three tries with CERTIFICATE_VERIFY_FAILED, and the same happens for 07:00Z, 08:00Z and 09:00Z. (2026-12-20T06:05:21Z) [E5] [E6]
4. No new rows are loaded into raw.meter_reads after 05:07Z, so table freshness grows past the 90-minute SLA and fires the alert at 06:50Z. (2026-12-20T06:50:00Z) [E15] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-20T05:07:00Z | Last successful load into raw.meter_reads (05:00Z run). | E15 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced under PKI-311, moving the server to the Meridian Internal Root 2026. | E7 |
| 2026-12-20T06:05:21Z | First pull_reads failure: CERTIFICATE_VERIFY_FAILED, unable to get local issuer certificate. | E5 |
| 2026-12-20T06:50:00Z | Freshness alert fires at 103 minutes. | E1 |
| 2026-12-20T09:17:21Z | Last visible pull_reads error; failures continue through the 09:00Z run. | E5 |
| 2026-12-20T09:40:00Z | Freshness reaches 273 minutes and is still rising at the investigation clock. | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end TLS certificate rotation (PKI-311) to the 2026 root broke the pull job because config/meter_reads.yaml still pins the 2016 root.. Rotation at 05:58Z precedes the first CERTIFICATE_VERIFY_FAILED at 06:05Z; the ticket required clients to add the 2026 bundle and metering-data had not replied; billing-gateway already uses the 2026 bundle while meter_reads still uses the 2016 one. [E7] [E10] [E11]
- **REFUTED**: The 2026-12-19 executor memory change (b404e128d940, deployed 15:20Z) broke the meter-reads-pull job.. The commit only changed executor_memory 3g to 4g, and 15 consecutive pull_reads runs succeeded after the deploy, including the 05:00Z run; the failures are TLS verification errors, not memory errors. [E9] [E13] [E5]
- **REFUTED**: Cloud Interconnect packet loss in europe-west4 (05:30Z-08:10Z) disrupted the pull from the on-prem head-end.. The provider event was resolved at 08:10Z, yet TLS verification failures continue through the 09:00Z run, and the error is a client-side trust failure rather than a timeout or connection reset. [E8] [E6]
- **REFUTED**: The head-end itself is down or returning errors, so no reads are available at source.. The failures occur during TLS verification before any HTTP response; no 5xx or 429 from the head-end appears, and the head-end retains 7 days of reads. [E17] [E10]

## Confidence and gaps
The causal chain is directly observed: rotation at 05:58Z, first TLS verification failure at 06:05Z, the pinned 2016 bundle in config, the ticket naming metering-data as not ready, and the table's last read_hour at 04:00Z. The only unverified detail is the exact content of the deployed ca_bundle file versus the repo HEAD.

Figures not found in the evidence (calculated by the model; check before relying on them): hypotheses_considered[3]: 429

Playbooks used: auth_permissions_connectivity, application_code_defect, gcp_service, api_dependency

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > No new meter reads. The day-ahead load forecast is built from this table at 11:00Z.
  > "observed_value": 103.0
  > The day-ahead load forecast is built from this table at 11:00Z.
  > "fired_at": "2026-12-20T06:50:00Z"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > SLA: each hour loaded within 90 minutes
  > - bq/ops.load_forecast (tier 1, bigquery_table)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
  > last=273.00 at 2026-12-20T09:40:00Z
  > in window: min=3.00 max=273.00 mean=85.78 last=273.00 at 2026-12-20T09:40:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate')))
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > first 2026-12-20T06:05:21Z, last 2026-12-20T09:17:21Z
  > pull_reads (try 1/3): SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > meter_hourly.pull_reads failed: 4
  > run_id=scheduled__2026-12-20T06:00:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-20T09:00:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > [RESOLVED] Google Cloud / Cloud Interconnect (europe-west4) 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (search_tickets {'query': 'certificate rotation headend root CA PKI', 'limit': 10})
  > Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved.
  > Head-end is scheduled for 2026-12-20 05:58Z. Confirmed ready: billing-gateway. No reply yet: metering-data.
  > the head-end keeps 7 days of reads.
  > No reply yet: metering-data.
- **E11** (repo_grep {'pattern': 'meridian-root|ca_bundle|certs/'})
  > HEAD:config/meter_reads.yaml:6:  ca_bundle: certs/meridian-root-2016.pem
  > HEAD:config/billing_gateway.yaml:2:  ca_bundle: certs/meridian-root-2026.pem
- **E13** (list_pipeline_runs {'task_id': 'pull_reads', 'start': '2026-12-19T15:00:00Z', 'end': '2026-12-20T06:00:00Z', 'limit': 15})
  > meter_hourly.pull_reads success: 15
- **E15** (query_warehouse {'sql': "SELECT max(loaded_at) AS last_load, count(*) AS rows_today FROM raw.meter_reads WHERE loaded_at >= TIMESTAMP '2026-12-20 00:00:00'"})
  > 2026-12-20 05:07:00+00:00 | 18
- **E17** (search_logs {'component': 'meter-reads-pull', 'contains': 'certificate|SSL|success|loaded', 'start': '2026-12-20T05:00:00Z', 'order': 'oldest', 'limit': 8})
  > pull_reads (try 1/3): SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
  > SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
- **E18** (query_warehouse {'sql': "SELECT max(read_hour) AS max_read_hour, count(DISTINCT read_hour) AS hours_loaded, min(read_hour) AS min_read_hour FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 00:00:00'"})
  > max_read_hour | hours_loaded | min_read_hour
  > 2026-12-20 04:00:00+00:00 | 5 | 2026-12-20 00:00:00+00:00

## Usage
LLM calls: 13, input tokens: 151267, output tokens: 12200, tool calls: 24 (triage 9), wall time: 50.3s.
