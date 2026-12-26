# Approval package: raw.meter_reads freshness above 90 minutes

*Alert MTR-1220-0650 fired 2026-12-20T06:50:00Z; investigated at 2026-12-20T09:40:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | raw.meter_reads stopped receiving new hourly meter reads: freshness_minutes rose from 63 at 06:10Z to 273 at 09:40Z (alert fired 06:50Z at 103), and the table's newest read_hour is 2026-12-20 04:00Z, leaving hours 05:00-08:00 absent. |
| **Why** | The on-prem head-end's TLS certificate was moved to the new Meridian Internal Root 2026 at 05:58Z (PKI-311), but our pull job still pins the old root in config/meter_reads.yaml (ca_bundle: certs/meridian-root-2016.pem), so every pull_reads call fails certificate verification and no reads are ingested. |
| **What to change** | Configuration change: Point the meter-reads pull job at the new Meridian Internal Root 2026 CA bundle (certs/meridian-root-2026.pem) instead of the 2016 root, then backfill the missed hours 05:00-08:00Z oldest first, checking each hour is absent before re-running. **(PROPOSED, NOT APPLIED)** |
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

Point the meter-reads pull job at the new Meridian Internal Root 2026 CA bundle (certs/meridian-root-2026.pem) instead of the 2016 root, then backfill the missed hours 05:00-08:00Z oldest first, checking each hour is absent before re-running. [E11] [E7] [E10]

Why this fixes it: The head-end server certificate was moved to Meridian Internal Root 2026 at 05:58Z under PKI-311, and the pull job still pins the 2016 root, so every pull_reads call fails TLS verification and no reads are written. The rotation is planned and must happen anyway (the 2016 root expires 2027-01-15), so the fix is to move our client to the current root, exactly as billing-gateway already has. That removes the handshake failure; the missing hours are then repaired by re-running the refused pulls, which the head-end's 7-day retention makes possible.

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

- `config/meter_reads.yaml`: Use the current Meridian Internal Root 2026 bundle, which is already in the repo and already used by config/billing_gateway.yaml, so the TLS handshake to the head-end validates again. No change to jobs/meter_reads/pull.py, which passes verify=head["ca_bundle"].

Confirm first:

- [ ] Confirm how config/meter_reads.yaml is delivered to the running meter-reads-pull job and that a release is needed for the change to take effect.
- [ ] Confirm the hour-to-run mapping in the meter_hourly DAG so the backfill targets 05:00-08:00Z correctly.
- [ ] Confirm certs/meridian-root-2026.pem is present in the deployed artifact the job reads.

### Steps for the engineer

1. Confirm how config/meter_reads.yaml reaches the running Dataproc job (bundled in the meter-reads-pull deploy or read from the repo at runtime) and that the job will pick up the new value; the DAG and deploy config are not in the repository.
2. Apply the one-line change to config/meter_reads.yaml and release it the same way the previous meter-reads-pull change was released.
3. Wait for the next scheduled meter_hourly.pull_reads run and confirm it succeeds with no CERTIFICATE_VERIFY_FAILED in dataproc/meter-reads-pull logs.
4. Backfill the missed hours oldest first (05:00, 06:00, 07:00, 08:00Z): for each hour first check SELECT count(*) FROM raw.meter_reads WHERE read_hour = '<hour>' returns 0, then clear meter_hourly.pull_reads for that run per runbook RB-7. The load appends, so never re-run an hour that is already present.
5. Check whether the 09:00Z hour is present after the next scheduled run; if it is still missing, add it to the backfill list and repeat the check-then-clear step for it.
6. Confirm raw.meter_reads newest read_hour advances past 04:00Z and freshness_minutes falls back under the 90-minute SLA before 11:00Z, when the day-ahead load forecast and market bidding need it.

### Impact of the change

Once released, the hourly pull validates the head-end certificate again and raw.meter_reads resumes receiving reads; the backfill restores hours 05:00-08:00Z (and 09:00Z if still missing) so the table is inside its 90-minute SLA before the 11:00Z load forecast and market bidding. Without acting, the table stays stale, the forecast and bidding run on reads no newer than 04:00Z, and the gap grows each hour.

Components touched: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The running job does not pick up the edited config (e.g. it is baked into the deployed artifact and no deploy happens), so pulls keep failing. | medium | Confirm the config delivery path before release and verify the next pull_reads run succeeds; if it still fails with CERTIFICATE_VERIFY_FAILED, check the deployed artifact rather than reverting. |
| A backfill re-run writes duplicate rows for an hour that is already present, because the load appends. | medium | Check count(*) for the hour is 0 before clearing pull_reads, and process hours oldest first per RB-7. |
| The 05:00Z hour mapping is wrong (a run at H may pull hour H-1), so the wrong hours are re-run. | low | Confirm the hour-to-run mapping in the meter_hourly DAG before clearing any run; the DAG is not in the repository. |
| The head-end chain is incomplete for the 2026 root, so verification still fails after the bundle change. | low | If pulls still fail after the new bundle is live, escalate to the PKI-311 owners (grid-it-automation) and the metering-data owner; do not disable TLS verification (policy SP-12). |

### How to validate it

| Check | Expected |
|---|---|
| Next scheduled meter_hourly.pull_reads run in dataproc/meter-reads-pull logs | state succeeded, no CERTIFICATE_VERIFY_FAILED / SSLError entries |
| SELECT MAX(read_hour) FROM raw.meter_reads | advances past 2026-12-20 04:00:00+00:00 to the latest completed hour |
| SELECT read_hour, COUNT(*) FROM raw.meter_reads WHERE read_hour >= '2026-12-20 00:00:00+00:00' GROUP BY read_hour | 3 region rows for each of 05:00, 06:00, 07:00, 08:00Z (and 09:00Z once covered), no duplicate hours |
| custom.googleapis.com/table/freshness_minutes for bq/raw.meter_reads | falls back under the 90-minute SLA before 11:00Z |

### Rollback

Revert the one line in config/meter_reads.yaml back to certs/meridian-root-2016.pem and release it the same way.

Roll back when: Only if the new bundle causes a failure that the old root did not have (e.g. the 2026 bundle is wrong or unreadable); if pulls still fail with CERTIFICATE_VERIFY_FAILED after the change, do not revert, escalate to the PKI-311 owners instead, since the old root no longer validates the head-end.

### Alternatives not chosen

- Ask grid-it-automation to roll the head-end certificate back to the 2016 root.: The rotation is planned under PKI-311 and the 2016 root expires 2027-01-15, so the move must happen anyway; rolling back only postpones the same failure.
- Disable TLS verification in the pull job (verify=False).: Violates security policy SP-12 and would hide a real certificate problem; the correct fix is the current root bundle.
- Wait for the head-end or PKI team to fix it.: The head-end is behaving as planned; the stale client pin is ours to correct, and the missing hours grow every hour.

### Later

- Configuration change: Reply to PKI-311 confirming metering-data readiness, and add a pre-rotation check that every client pinning a CA bundle is on the current root before a server certificate is moved.
- Code change: Alert directly on pull_reads TLS/SSLError failures in dataproc/meter-reads-pull instead of relying only on raw.meter_reads freshness, so a refused pull is visible at the first failed try.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

## Root cause
The on-prem head-end's TLS certificate was moved to the new Meridian Internal Root 2026 at 05:58Z (PKI-311), but our pull job still pins the old root in config/meter_reads.yaml (ca_bundle: certs/meridian-root-2016.pem), so every pull_reads call fails certificate verification and no reads are ingested. [E7] [E10] [E11]

**Trigger:** certificate_rotation on onprem/meter-headend at 2026-12-20T05:58:00Z (ticket PKI-311)

**Failure observed directly:** [E5] [E11]

## Detection
The abnormal condition is ongoing and unrecovered: every hourly pull since 06:00Z fails on TLS verification, the tier-1 table is stale well past its 90-minute SLA, and the missing hours have not been backfilled, so someone must act. [E4] [E5] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the investigation clock the freshness metric is still climbing (273 min at 09:40Z) and the newest read_hour in raw.meter_reads is 04:00Z, so hours 05:00-08:00 are still missing and the hourly pull keeps failing. [E4] [E12] [E6]

## Impact
Hours 05:00Z onward of raw.meter_reads are missing (newest read_hour 04:00Z, 3 region rows per hour), so the table is stale beyond SLA; if not fixed before 11:00Z the day-ahead load forecast and market bidding run on stale reads. The head-end keeps 7 days of reads, so the missing hours can still be backfilled once the CA bundle is updated. [E12] [E1] [E10]

Affected components: `dataproc/meter-reads-pull`, `bq/raw.meter_reads`, `bq/ops.load_forecast`, `app/market-bidding`

Severity rationale: Tier-1 table raw.meter_reads is stale far beyond its 90-minute SLA with ongoing impact (freshness 273 min, hours 05:00-08:00 missing), and the tier-1 downstream chain bq/ops.load_forecast -> app/market-bidding is at risk for the 11:00Z day-ahead forecast; no evidence yet of wrong customer-facing data, so SEV2 rather than SEV1. [E3] [E1] [E3]

## Causal chain
1. Planned PKI change PKI-311 moves the head-end server certificate to Meridian Internal Root 2026; clients pinning the old root were told to add the 2026 bundle first, and metering-data had not confirmed readiness. (2026-12-20T05:58:00Z) [E7] [E10]
2. The pull job's config still pins the 2016 root, so the TLS handshake to the head-end fails with CERTIFICATE_VERIFY_FAILED on every attempt. (2026-12-20T06:05:21Z) [E11] [E13]
3. The hourly meter_hourly.pull_reads task fails after 3 tries for the 06:00Z, 07:00Z, 08:00Z and 09:00Z runs, so no new reads are written. (2026-12-20T06:17:00Z) [E6] [E6]
4. raw.meter_reads stops advancing (newest read_hour 04:00Z) and freshness_minutes climbs past the 90-minute threshold, firing the alert. (2026-12-20T06:50:00Z) [E12] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-19T15:20:00Z | Deploy of meter-reads-pull 1.18 (executor memory setting) - unrelated to the later TLS failures | E7 |
| 2026-12-20T05:58:00Z | Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026 (PKI-311) | E7 |
| 2026-12-20T06:05:21Z | First pull_reads failure: CERTIFICATE_VERIFY_FAILED, unable to get local issuer certificate | E5 |
| 2026-12-20T06:17:00Z | meter_hourly.pull_reads for the 06:00Z run fails on try 3 | E6 |
| 2026-12-20T06:50:00Z | Freshness alert fires at 103 minutes | E1 |
| 2026-12-20T09:17:21Z | Last logged pull_reads failure in the window; 09:00Z run also failed | E5 |
| 2026-12-20T09:40:00Z | Freshness still rising at 273 minutes; newest read_hour remains 04:00Z | E4 |

## Hypotheses considered
- **SUPPORTED**: Head-end certificate rotation to Meridian Internal Root 2026 (PKI-311) broke our pull job because config/meter_reads.yaml still pins the 2016 root bundle.. Rotation at 05:58Z, first TLS verification failure at 06:05Z, our config still pins meridian-root-2016.pem while billing-gateway already uses the 2026 bundle, and PKI-311 explicitly warned clients pinning the old root. [E7] [E11] [E10]
- **REFUTED**: Cloud Interconnect packet loss in europe-west4 (05:30-08:10Z) broke connectivity to the on-prem head-end.. No pull errors appear between 05:30Z and 06:05Z, the errors are TLS certificate verification rather than packet loss, and failures continue after the event resolved at 08:10Z. [E8] [E5] [E6]
- **REFUTED**: The 19 Dec deploy of meter-reads-pull 1.18 (executor memory 3g->4g, commit b404e128) broke the pull job.. The deploy was at 15:20Z on 19 Dec with no errors for about 15 hours afterwards, and the diff only changes Spark executor memory, which cannot cause a TLS verification failure. [E9] [E7] [E13]
- **REFUTED**: The head-end itself is down or returning errors, so no reads are available regardless of TLS.. The failure occurs client-side at the TLS handshake before any HTTP response; there are no 5xx or timeout errors from the head-end and no vendor incident notice. [E5] [E10]

## Confidence and gaps
The mechanism is directly observed: the rotation event at 05:58Z, the first CERTIFICATE_VERIFY_FAILED at 06:05Z, our config still pinning the 2016 root, the PKI-311 notice requiring the 2026 bundle, and the resulting missing hours in the table. Competing causes (deploy, Interconnect, head-end outage) are each contradicted by timing or error type.

Playbooks used: auth_permissions_connectivity, gcp_service, application_code_defect, api_dependency

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 103.0
  > No new meter reads. The day-ahead load forecast is built from this table at 11:00Z.
  > The day-ahead load forecast is built from this table at 11:00Z.
  > "fired_at": "2026-12-20T06:50:00Z"
- **E3** (get_topology {'component': 'bq/raw.meter_reads', 'depth': 3})
  > SLA: each hour loaded within 90 minutes
  > - app/market-bidding (tier 1, application)
- **E4** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/raw.meter_reads', 'start': '2026-12-20T00:50:00Z'})
  > anomalous points (robust z\>5): 14; first at 2026-12-20T07:30:00Z value=143.00
  > last=273.00 at 2026-12-20T09:40:00Z
  > in window: min=3.00 max=273.00 mean=85.78 last=273.00 at 2026-12-20T09:40:00Z
  > 2026-12-20T06:50:00Z 103.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-20T02:50:00Z', 'limit': 25})
  > SSLError: HTTPSConnectionPool(host='headend.grid.meridian.internal', port=8443)
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > (first 2026-12-20T06:05:21Z, last 2026-12-20T09:17:21Z)
  > SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate'
  > Max retries exceeded with url: /v2/reads (Caused by SSLError(SSLCertVerificationError(1,
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-19T18:50:00Z', 'limit': 12})
  > run_id=scheduled__2026-12-20T09:00:00Z | try_number=3 | state=failed
  > run_id=scheduled__2026-12-20T06:00:00Z | try_number=3 | state=failed
  > meter_hourly.pull_reads failed: 4
- **E7** (list_changes {'start': '2026-12-18T18:50:00Z'})
  > Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-20T05:58:00Z [certificate_rotation] onprem/meter-headend by grid-it-automation: Head-end TLS certificate replaced; new chain under Meridian Internal Root 2026
  > 2026-12-19T15:20:00Z [deploy] dataproc/meter-reads-pull by ci-deployer: Deployed meter-reads-pull 1.18 (executor memory setting)
  > new chain under Meridian Internal Root 2026
- **E8** (get_service_health {'start': '2026-12-19T06:50:00Z'})
  > Packet loss on Interconnect attachments in europe-west4
- **E9** (repo_show {'commit': 'b404e128d940'})
  > -  executor_memory: 3g
- **E10** (search_tickets {'query': 'PKI-311 certificate rotation head-end root', 'limit': 8})
  > Clients that pin the old root must add certs/meridian-root-2026.pem before their server is moved.
  > the head-end keeps 7 days of reads
  > No reply yet: metering-data.
  > The head-end returned 503 during a firmware push.
- **E11** (repo_grep {'pattern': 'meridian-root|ca_bundle'})
  > HEAD:config/meter_reads.yaml:6:  ca_bundle: certs/meridian-root-2016.pem
  > HEAD:config/billing_gateway.yaml:2:  ca_bundle: certs/meridian-root-2026.pem
- **E12** (query_warehouse {'sql': 'SELECT MAX(read_hour) AS max_hour, COUNT(*) AS rows_total FROM raw.meter_reads'})
  > 2026-12-20 04:00:00+00:00 | 234
- **E13** (search_logs {'contains': 'meter-reads-pull|headend', 'start': '2026-12-19T15:00:00Z', 'end': '2026-12-20T06:10:00Z', 'order': 'oldest', 'limit': 15})
  > 2026-12-20T06:05:21Z ERROR   dataproc/meter-reads-pull: pull_reads (try 1/3): SSLError
  > 1 log entries in [2026-12-19T15:00:00Z, 2026-12-20T06:10:00Z]
- **E15** (query_warehouse {'sql': "SELECT read_hour, COUNT(*) AS n FROM raw.meter_reads WHERE read_hour >= '2026-12-20 00:00:00+00:00' GROUP BY 1 ORDER BY 1"})
  > 2026-12-20 04:00:00+00:00 | 3

## Usage
LLM calls: 9, input tokens: 95115, output tokens: 11717, tool calls: 19 (triage 9), wall time: 48.2s.
