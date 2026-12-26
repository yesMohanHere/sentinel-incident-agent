# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.meter_reads stopped receiving new hourly reads: freshness rose from a ~28-minute baseline to 103 minutes at 06:50Z and 273 minutes at 09:40Z, while every hourly meter_hourly.pull_reads run from 06:00Z onward failed with an SSL certificate verification error against the head-end. |
| **Why** | The on-prem meter head-end had its TLS certificate moved to the Meridian Internal Root 2026 at 05:58Z under PKI-311, but dataproc/meter-reads-pull still pins the old root (certs/meridian-root-2016.pem) in config/meter_reads.yaml, so every pull fails certificate verification; PKI-311 records that metering-data never confirmed readiness while billing-gateway had already moved to the 2026 bundle. |
| **What to change** | Configuration change: Point the meter-reads-pull job at the new Meridian Internal Root 2026 CA bundle (certs/meridian-root-2026.pem) in config/meter_reads.yaml, then re-run pull_reads for the missing hours 05:00Z through 09:00Z, oldest first. **(PROPOSED, NOT APPLIED)** |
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

Point the meter-reads-pull job at the new Meridian Internal Root 2026 CA bundle (certs/meridian-root-2026.pem) in config/meter_reads.yaml, then re-run pull_reads for the missing hours 05:00Z through 09:00Z, oldest first. [E11] [E10] [E5]

Why this fixes it: The head-end certificate was rotated to the 2026 root at 05:58Z under PKI-311, and PKI-311 required pinning clients to add certs/meridian-root-2026.pem before their server moved; metering-data never confirmed. The job still verifies against certs/meridian-root-2016.pem, so every handshake fails with CERTIFICATE_VERIFY_FAILED and no rows reach raw.meter_reads. Swapping the pinned bundle to the 2026 root (already present in the repo and already used by billing-gateway) restores trust in the served chain without weakening TLS verification, which SP-12 forbids.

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

- `config/meter_reads.yaml`: Trust the Meridian Internal Root 2026 chain that the head-end now serves, matching config/billing_gateway.yaml. TLS verification stays on; only the pinned root changes.

Confirm first:

- [ ] Confirm with grid-it-automation that the head-end is serving the Meridian Internal Root 2026 chain and that certs/meridian-root-2026.pem is the correct bundle to pin.
- [ ] Confirm the head-end still holds reads for 05:00Z-09:00Z (it keeps 7 days) so the backfill can succeed.

### Steps for the engineer

1. Confirm with grid-it-automation / PKI-311 that the head-end is serving the 2026 chain and that certs/meridian-root-2026.pem in the repo is the intended bundle (it is already in use by billing-gateway).
2. Edit config/meter_reads.yaml to set ca_bundle: certs/meridian-root-2026.pem and release the meter-reads-pull job (config is read at job start).
3. Verify the next scheduled pull_reads run succeeds and that a single manual fetch for hour 2026-12-20T05:00:00Z returns regions without SSLError.
4. Backfill the missing hours 05:00Z, 06:00Z, 07:00Z, 08:00Z and 09:00Z in order, oldest first, clearing pull_reads for each hour; before each hour check raw.meter_reads has no rows for it, since the load appends (RB-7).
5. Confirm raw.meter_reads now has 3 rows / 3 regions for each of 05:00Z through 09:00Z and that freshness_minutes falls back toward the ~28-minute baseline.
6. Re-run meter_hourly.build_load_curve for the affected runs so the 11:00Z day-ahead forecast input is rebuilt from complete reads; notify the load-forecast / market-bidding owners that the 11:00Z input was at risk.

### Impact of the change

meter-reads-pull regains trust in the head-end certificate and hourly pulls resume; raw.meter_reads is backfilled for 05:00Z-09:00Z so the 11:00Z day-ahead forecast and market bidding are built on complete reads. Without acting, freshness keeps climbing past 273 minutes and each hour adds another missing read hour, with the head-end retaining only 7 days of reads.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 2026 bundle in the repo is not the chain the head-end actually serves (e.g. an intermediate is missing), so verification still fails. | low | Test one manual fetch for a single hour before releasing; billing-gateway already verifies successfully with this same bundle. |
| Backfill duplicates rows because raw.meter_reads appends and a partial hour was already loaded. | medium | Check for existing rows per hour before clearing pull_reads, as RB-7 requires, and process hours oldest first. |
| Downstream forecast or bidding output was already built on stale reads before the fix. | medium | Re-run build_load_curve after the backfill and have the forecast owners confirm the 11:00Z input. |

### How to validate it

| Check | Expected |
|---|---|
| Manual fetch of hour 2026-12-20T05:00:00Z via pull_reads after the config change | Returns 3 regions with no SSLError / CERTIFICATE_VERIFY_FAILED |
| SELECT read_hour, COUNT(*), COUNT(DISTINCT region) FROM raw.meter_reads WHERE read_hour >= '2026-12-20 05:00:00+00:00' GROUP BY 1 | One row per hour 05:00Z-09:00Z, each with 3 rows and 3 regions, no duplicates |
| custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads after the next scheduled run | Drops from 273 back toward the ~28-minute baseline and stays under the 90-minute threshold |
| meter_hourly.build_load_curve task state for the affected runs | Success instead of upstream_failed |

### Rollback

Revert config/meter_reads.yaml to ca_bundle: certs/meridian-root-2016.pem and redeploy meter-reads-pull.

Roll back when: pull_reads still fails certificate verification with the 2026 bundle, or starts failing with a different TLS error after the change.

### Alternatives not chosen

- Disable TLS verification (verify=False) to get the pull working: Explicitly forbidden by security policy SP-12 in RB-7; it would hide the trust problem rather than fix it.
- Wait for the head-end to be rolled back to the 2016 root: The 2016 root expires 2027-01-15 and PKI-311 is a planned migration; rolling back would undo a required change and the missing hours keep accumulating.
- Raise the freshness threshold or add retries: Retries already exhaust (3 tries per run) and the data is genuinely missing; a threshold change would only mask stale tier-1 data.

### Later

- Configuration change: Add a check that every client pinning a CA bundle is on the current root before a PKI rotation window, and require metering-data to confirm readiness on PKI-311-style tickets.
- Code change: Alert on pull_reads SSLError specifically (not just table freshness) so a certificate trust failure pages within one run instead of after the 90-minute freshness threshold.
- Escalate: Ask the load-forecast owners to confirm whether the 11:00Z day-ahead forecast was produced from stale reads and whether any published forecast or bid needs correction.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The on-prem meter head-end had its TLS certificate moved to the Meridian Internal Root 2026 at 05:58Z under PKI-311, but dataproc/meter-reads-pull still pins the old root (certs/meridian-root-2016.pem) in config/meter_reads.yaml, so every pull fails certificate verification; PKI-311 records that metering-data never confirmed readiness while billing-gateway had already moved to the 2026 bundle. [E7] [E11] [E11]

**Trigger:** certificate_rotation onprem/meter-headend at 2026-12-20T05:58:00Z (ticket PKI-311)

**Failure observed directly:** [E5] [E10] [E15]

## Detection
The abnormal condition is ongoing and requires someone to act: the pull job cannot trust the rotated head-end certificate, so the tier-1 table is stale beyond its 90-minute SLA and the 11:00Z day-ahead forecast input is at risk. [E1] [E5] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. Freshness is still climbing monotonically to 273 minutes at the investigation clock, every hourly pull_reads since 06:00Z fails with the same TLS error, and raw.meter_reads still ends at read_hour 04:00Z, so five hours of tier-1 data are missing and no run has been made good. [E4] [E12] [E6]

## Impact
Read hours 05:00Z through 09:00Z (approx. 5 hours, 3 regions each) are absent from raw.meter_reads; the last loaded hour is 2026-12-20 04:00Z. If unaddressed, the 11:00Z day-ahead load forecast and market bidding would be built on stale reads. The head-end keeps 7 days of reads, so the missing hours should be recoverable by a backfill once the trust bundle is fixed. [E14] [E12] [E11]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: Tier-1 table raw.meter_reads (SLA: each hour loaded within 90 minutes) has been stale for roughly 4.5 hours with the breach ongoing, and the tier-1 downstream chain ops.load_forecast -> app/market-bidding is exposed because the day-ahead load forecast is built from this table at 11:00Z; no evidence yet of wrong customer-facing data, so SEV2 rather than SEV1. [E3] [E1] [E4]

## Causal chain
1. PKI-311 rotates the head-end server certificate to the Meridian Internal Root 2026 chain at 05:58Z; metering-data had not confirmed adding the new root bundle. (2026-12-20T05:58:00Z) [E7] [E11]
2. meter-reads-pull still trusts only certs/meridian-root-2016.pem, so the TLS handshake to headend.grid.meridian.internal:8443 fails certificate verification. (2026-12-20T06:05:21Z) [E10] [E5]
3. All three retries of the 06:00Z run fail and the task is marked failed; the same happens for the 07:00Z, 08:00Z and 09:00Z runs, and build_load_curve is upstream_failed. (2026-12-20T06:17:00Z) [E6] [E13]
4. No new rows are appended to raw.meter_reads, whose newest read_hour remains 2026-12-20 04:00Z, so table freshness grows past the 90-minute threshold and the alert fires. (2026-12-20T06:50:00Z) [E14] [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-20T05:05:00Z | Last successful pull_reads run (05:00Z schedule) completes; 04:00Z read hour is the newest data loaded. | E13 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced with the Meridian Internal Root 2026 chain (PKI-311). | E7 |
| 2026-12-20T06:05:21Z | First pull_reads failure: CERTIFICATE_VERIFY_FAILED, unable to get local issuer certificate. | E5 |
| 2026-12-20T06:17:00Z | Third retry of the 06:00Z run fails; task marked failed and build_load_curve upstream_failed. | E6 |
| 2026-12-20T06:50:00Z | Alert MTR-1220-0650 fires: freshness 103 minutes above the 90-minute threshold. | E1 |
| 2026-12-20T08:10:00Z | Cloud Interconnect packet-loss event in europe-west4 resolves; TLS failures continue afterwards (08:17Z, 09:17Z). | E8 |
| 2026-12-20T09:17:00Z | Latest failed pull_reads run (09:00Z schedule) still fails with the same certificate verification error. | E6 |
| 2026-12-20T09:40:00Z | Freshness reaches 273 minutes and is still rising; no recovery. | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end TLS certificate rotation to Meridian Internal Root 2026 at 05:58Z (PKI-311) broke the pull because meter-reads-pull still pins certs/meridian-root-2016.pem.. Rotation at 05:58Z is followed by the first CERTIFICATE_VERIFY_FAILED at 06:05Z; the config still pins the 2016 bundle while billing-gateway already uses the 2026 bundle; PKI-311 records metering-data never confirmed readiness. [E7] [E10] [E15]
- **REFUTED**: Cloud Interconnect packet loss in europe-west4 (05:30-08:10Z) broke connectivity to the on-prem head-end.. The errors are TLS certificate verification failures, not timeouts or packet loss, and the same failures recur at 08:17Z and 09:17Z after the provider event resolved at 08:10Z. [E8] [E5] [E6]
- **REFUTED**: The 2026-12-19 deploy of meter-reads-pull 1.18 (commit b404e128d940, executor memory 3g->4g) introduced a defect that broke the pull.. The diff changes only spark.executor_memory, and the job ran successfully at 04:05Z and 05:05Z, roughly 13 hours after the deploy, failing only after the 05:58Z certificate rotation. [E9] [E13]
- **REFUTED**: The head-end changed the /v2/reads payload structure, causing parse failures.. No parse, column or type errors appear; the request never completes the TLS handshake, so no payload is received. [E5] [E6]

## Confidence and gaps
The mechanism is directly observed end to end: the rotation event at 05:58Z, the client-side certificate verification error starting 06:05Z, the pinned 2016 bundle in our config versus the 2026 bundle in the already-migrated sibling service, and the PKI-311 record that metering-data never confirmed readiness. Competing causes (provider network event, our deploy, schema change) are each contradicted by evidence. Residual uncertainty is only about downstream forecast state, which I could not query.

Missing evidence:
- Direct measurement of ops.load_forecast and app/market-bidding state: the table is not present in the warehouse mirror I can query (CatalogException, 0 matching tables), so downstream impact is inferred from topology and the alert description.
- Head-end-side logs or certificate chain details confirming the served chain; only the client-side verification error and the PKI-311 change record were available.

Figures not found in the evidence (calculated by the model; check before relying on them): severity_rationale: 4.5

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect, schema_contract

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > No new meter reads. The day-ahead load forecast is built from this table at 11:00Z.
  > "observed_value": 103.0
  > "fired_at": "2026-12-20T06:50:00Z"
  > "condition": "value \> 90 for 10 minutes"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > SLA: each hour loaded within 90 minutes
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
  > last=273.00 at 2026-12-20T09:40:00Z
  > in window: min=3.00 max=273.00 mean=85.78 last=273.00 at 2026-12-20T09:40:00Z
  > 2026-12-20T06:50:00Z 103.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate
  > dataproc/meter-reads-pull ERROR: pull_reads (try \<n\>/\<n\>): SSLError
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > Max retries exceeded with url: /v2/reads (Caused by SSLError(SSLCertVerificationError
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > meter_hourly.pull_reads failed: 4
  > start=2026-12-20T06:17:00Z | end=2026-12-20T06:17:24Z | dag_id=meter_hourly | task_id=pull_reads | run_id=scheduled__2026-12-20T06:00:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-20T09:00:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-20T06:00:00Z | try_number=3 | state=failed
  > error=SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > [RESOLVED] Google Cloud / Cloud Interconnect (europe-west4) 2026-12-20T05:30:00Z -\> 2026-12-20T08:10:00Z
  > Packet loss on Interconnect attachments in europe-west4
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (repo_read_file {'path': 'config/meter_reads.yaml'})
  > ca_bundle: certs/meridian-root-2016.pem
- **E11** (search_tickets {'query': 'PKI-311 certificate rotation head-end', 'limit': 8})
  > Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved.
  > Confirmed ready: billing-gateway. No reply yet: metering-data.
  > the head-end keeps 7 days of reads
  > No reply yet: metering-data.
- **E12** (query_warehouse {'sql': "SELECT MAX(read_hour) AS max_hour, COUNT(*) AS rows, COUNT(DISTINCT read_hour) AS hours FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-19 00:00:00'"})
  > 2026-12-20 04:00:00+00:00 | 87 | 29
  > max_hour | rows | hours
- **E13** (list_pipeline_runs {'dag_id': 'meter_hourly', 'start': '2026-12-20T03:00:00Z', 'limit': 20})
  > start=2026-12-20T05:05:00Z | end=2026-12-20T05:07:20Z | dag_id=meter_hourly | task_id=pull_reads | run_id=scheduled__2026-12-20T05:00:00Z | try_number=1 | state=success
  > meter_hourly.build_load_curve upstream_failed: 4
  > start=2026-12-20T04:05:00Z | end=2026-12-20T04:07:20Z | dag_id=meter_hourly | task_id=pull_reads | run_id=scheduled__2026-12-20T04:00:00Z | try_number=1 | state=success
- **E14** (query_warehouse {'sql': "SELECT read_hour, COUNT(*) AS rows, COUNT(DISTINCT region) AS regions FROM raw.meter_reads WHERE read_hour >= TIMESTAMP '2026-12-20 00:00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-20 04:00:00+00:00 | 3 | 3
- **E15** (repo_grep {'pattern': 'meridian-root-20|certs/'})
  > HEAD:config/billing_gateway.yaml:2:  ca_bundle: certs/meridian-root-2026.pem

## Usage
LLM calls: 11, input tokens: 124712, output tokens: 12471, tool calls: 23 (triage 9), wall time: 49.9s.
