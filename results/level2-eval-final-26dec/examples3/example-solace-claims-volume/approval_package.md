# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Claims volume loaded for 2026-12-18 fell to 0.58 of the 14-day median (threshold < 0.85), the dq_claims task failed at 04:10Z and the alert fired at 04:15Z; the shortfall is confined to payer Corvane (200 claims loaded vs 2210-2314 on prior days), while Aldine and Mutua loaded normally. |
| **Why** | The weekly base-image rebuild of cloudrun/claims-loader (deployed 22:20Z on 2026-12-18) re-resolved the unpinned dependency 'edi-reader>=2.9' to 3.0.0, whose new default strict mode skips payer-specific REF*G9 segment groups; the 03:26Z load therefore dropped 2019 of 2219 Corvane claims while reporting success. |
| **What to change** | Code change: Pin edi-reader below 3.0 in requirements.txt (edi-reader>=2.9,<3.0), rebuild and redeploy claims-loader, then re-run the 2026-12-18 load and rebuild mart.claims_daily so the 2019 dropped Corvane claims are restored before the 10:00Z remittance run. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/claims-loader` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/claims-loader` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Pin edi-reader below 3.0 in requirements.txt (edi-reader>=2.9,<3.0), rebuild and redeploy claims-loader, then re-run the 2026-12-18 load and rebuild mart.claims_daily so the 2019 dropped Corvane claims are restored before the 10:00Z remittance run. [E19] [E16] [E12]

Why this fixes it: The weekly base-image rebuild re-resolved the unpinned edi-reader>=2.9 to 3.0.0, whose new default strict mode skips payer-specific REF*G9 segment groups, so the loader parsed 200 of 2219 Corvane claims and reported success. Pinning the dependency back to the 2.x line restores the parser behaviour that accepted these files while keeping the security-patched base image the rebuild was for; the short day in raw.claims and the mart built from it are then repaired by re-running the load and the mart build.

Component: `cloudrun/claims-loader` (owner: claims-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,5 +1,5 @@
 # claims-loader dependencies
 google-cloud-bigquery==3.27.0
 google-cloud-storage==2.19.0
-edi-reader>=2.9
+edi-reader>=2.9,<3.0
 pyyaml==6.0.2
````

- `requirements.txt`: Prevent the image build from resolving edi-reader 3.0.0, whose strict-mode default drops Corvane REF*G9 segment groups; keeps the 2.x behaviour that parsed these files correctly.

Confirm first:

- [ ] Confirm corvane_2026-12-18.837 is still retrievable by the loader (claims-inbox listing returned no objects).
- [ ] Confirm load_claims replaces the day rather than appending, and takes the service date from the logical date rather than the current time.

### Steps for the engineer

1. Review the one-line requirements.txt change and confirm no other dependency in the file is unpinned in a way that would change on rebuild.
2. Rebuild the claims-loader image from the pinned requirements and deploy it; confirm the startup log line reports edi-reader 2.x rather than 3.0.0.
3. Confirm the source file corvane_2026-12-18.837 is still retrievable by the loader (the claims-inbox listing returned no objects, so check the archive/retention location). If it is gone, request a re-send from Corvane as in INC-51 and hold the 10:00Z remittance run.
4. Re-run load_claims for service date 2026-12-18 (run scheduled__2026-12-19T03:00:00Z or a targeted backfill). Verify first that the task replaces the day rather than appending, and that it takes the service date from the logical date, not the current time.
5. Re-run build_claims_mart, then dq_claims, in that order; do not re-run dq_claims alone against the short data.
6. Confirm raw.claims for 2026-12-18 shows Corvane at ~2219 claims and that the remittance app's 10:00Z run reads the corrected day.

### Impact of the change

Restores the ~2019 missing Corvane claims (about $445k billed) for service date 2026-12-18 to raw.claims and mart.claims_daily before the 10:00Z remittance run. Without it the remittance app consumes an under-counted day and the DQ failure stays unresolved.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The Corvane file for 2026-12-18 is no longer retrievable, so the re-run cannot restore the missing claims. | medium | Check the archive/retention location before the re-run; if absent, request a re-send from Corvane and hold the 10:00Z remittance run. |
| load_claims appends rather than replaces, so the re-run duplicates the 200 Corvane rows already in raw.claims. | low | Confirm replace semantics (INC-51 records the load replaces the day) before running; check the Corvane row count for 2026-12-18 after the run. |
| The re-run derives the service date from the current time and writes for the wrong day. | low | Run with the 2026-12-18 logical date and verify the loaded_at/service_date rows written. |
| The pinned 2.x build does not include the security patches the weekly rebuild was for. | low | The pin keeps the rebuilt base image; only the edi-reader version is held back, and the 3.x upgrade is tracked as a follow-up. |

### How to validate it

| Check | Expected |
|---|---|
| claims-loader startup log after redeploy | reports edi-reader 2.x, not 3.0.0 |
| loader log for the re-run of 2026-12-18 | parsed count equals trailer count for corvane_2026-12-18.837 and no REF*G9 strict-mode warnings |
| SELECT service_date, payer, claims_loaded FROM raw.claims WHERE service_date = DATE '2026-12-18' | Corvane ~2219 (prior days 2210-2314); Aldine 1276 and Mutua 1445 unchanged |
| claims_daily.dq_claims task and ops.dq_results for claims_vs_14d_median | task succeeds and the ratio is back above 0.85 |

### Rollback

Revert the requirements.txt pin and redeploy the previous claims-loader image sha256:4f7a.

Roll back when: The pinned build fails to start, the loader log still shows edi-reader 3.0.0, or the re-run writes a Corvane count for 2026-12-18 that is lower than the 200 already present.

### Alternatives not chosen

- Pass strict=False to edi_reader.parse() in loader/main.py: Adopts 3.0.0's other breaking changes with no test coverage; the vendor notice says 2.x is the behaviour that accepted these files, so holding the version back is the smaller change.
- Redeploy the previous image sha256:4f7a without changing requirements.txt: Restores parsing but drops the security patches the weekly rebuild was for, and the next rebuild would pull 3.0.0 again; acceptable only as an interim step before the pin lands.
- Re-run dq_claims only: The check would fail again on the same short data; the load and mart build must be repeated first.

### Later

- Code change: Add a test using the Corvane file containing REF*G9 segments that asserts parsed claim count equals the trailer count.
- Code change: Make the loader fail the load when parsed count differs from the trailer count instead of logging success.
- Code change: Plan the edi-reader 3.x upgrade deliberately (pin ==3.x, pass strict=False or handle REF*G9) with the new test in place, and pin the remaining dependencies so base-image rebuilds cannot change library versions.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 445

## Root cause
The weekly base-image rebuild of cloudrun/claims-loader (deployed 22:20Z on 2026-12-18) re-resolved the unpinned dependency 'edi-reader>=2.9' to 3.0.0, whose new default strict mode skips payer-specific REF*G9 segment groups; the 03:26Z load therefore dropped 2019 of 2219 Corvane claims while reporting success. [E19] [E7] [E12]

**Trigger:** Weekly base-image rebuild and deploy of claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z, which pulled edi-reader 3.0.0 via the unpinned requirement

**Failure observed directly:** [E16] [E16] [E16]

## Detection
A tier-1 mart was published with roughly 2019 Corvane claims missing, the DQ check failed and was never made good, and the tier-1 remittance app consumes the table at 10:00Z; the condition is still present at the investigation clock. [E1] [E20] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The ratio stayed at 0.58 through the last visible metric point at 07:11Z, no retry or re-run occurred, and raw.claims still holds only 200 Corvane claims for 2026-12-18 where the mart and remittance app read it. [E4] [E17] [E18]

## Impact
Approx. 2019 Corvane claims (approx. $445k billed) for service date 2026-12-18 are missing from raw.claims and therefore from mart.claims_daily; the mart was built and published with the short data and the DQ check failed without a re-run. If unaddressed, the 10:00Z remittance run consumes an under-counted day. [E16] [E17] [E18]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: Tier-1 mart.claims_daily is wrong and past its 05:00Z SLA with no recovery, and the tier-1 downstream app/remittance reads it at 10:00Z, so customer-facing remittance data would be computed from an under-counted day. [E3] [E3] [E17]

## Causal chain
1. Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode as the new default, skipping payer-specific REF*G9 segment groups. (2026-12-16T09:00:00Z) [E12] [E12]
2. The weekly base-image rebuild of claims-loader is deployed with no source change; requirements.txt pins only 'edi-reader>=2.9', so the image resolves edi-reader 3.0.0. (2026-12-18T22:20:00Z) [E7] [E19]
3. The 03:26Z load starts on edi-reader 3.0.0; the Corvane file carries 2219 claims in its trailer but only 200 are parsed, with 40 REF*G9 strict-mode drops and a summary of 2019 claims dropped. (2026-12-19T03:26:00Z) [E16] [E16] [E16]
4. The loader writes the short day to raw.claims and reports success; raw.claims shows Corvane at 200 claims for 2026-12-18 versus 2210-2314 on prior days. (2026-12-19T03:33:00Z) [E16] [E17]
5. build_claims_mart succeeds on the short data and publishes mart.claims_daily; dq_claims then fails the 14-day median check at ratio 0.58. (2026-12-19T04:10:00Z) [E18] [E20]
6. The DQ alert fires on bq/mart.claims_daily and the ratio remains at 0.58 through the last visible point, with no re-run before the 10:00Z remittance run. (2026-12-19T04:15:00Z) [E1] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode as default, skipping payer-specific REF*G9 groups. | E12 |
| 2026-12-18T19:00:00Z | Corvane file gateway reports late delivery of outbound files (resolved 19:50Z, all files complete by 01:10Z). | E8 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 deployed after the weekly base-image rebuild with no source change. | E7 |
| 2026-12-19T03:26:00Z | Loader starts on edi-reader 3.0.0 and image sha256:91c0. | E16 |
| 2026-12-19T03:30:00Z | Corvane file received with 2219 claims in trailer but only 200 parsed; 40 REF*G9 strict-mode drops follow. | E16 |
| 2026-12-19T03:33:00Z | Load finishes successfully and writes the short day to raw.claims. | E16 |
| 2026-12-19T04:10:00Z | dq_claims task fails on the 14-day median check; mart build had succeeded at 04:05Z. | E6 |
| 2026-12-19T04:15:00Z | Alert CLM-1219-0415 fires on bq/mart.claims_daily with observed value 0.58. | E1 |

## Hypotheses considered
- **SUPPORTED**: The 2026-12-18 22:20Z claims-loader image rebuild pulled edi-reader 3.0.0 through the unpinned 'edi-reader>=2.9' requirement, and its new default strict mode dropped the REF*G9 Corvane claims.. The loader log shows edi-reader 3.0.0 on image sha256:91c0, 40 REF*G9 strict-mode drops, 2219 claims in the Corvane trailer but only 200 parsed, and raw.claims confirms 200 Corvane claims for 2026-12-18; the vendor notice documents the 3.0.0 strict-mode change. [E16] [E16] [E12]
- **REFUTED**: The payer changed the structure of its 837 file (new REF*G9 segment group) and our reader dropped the claims.. The Corvane file still carried a normal 2219 claims in its trailer and the other payers parsed fully; the change was in our reader version, not in the producer's structure. [E16] [E17]
- **REFUTED**: Corvane's late delivery (19:00-19:50Z) left the 2026-12-18 file incomplete.. The status page says all files for 2026-12-18 were delivered complete by 01:10Z and the file's trailer contained 2219 claims. [E8] [E16]
- **REFUTED**: The loader or mart build failed or was truncated, leaving the load partial.. load_claims and build_claims_mart both succeeded; only dq_claims failed, on the data it was given. [E18] [E18]

## Confidence and gaps
The loader log directly shows edi-reader 3.0.0, the REF*G9 strict-mode drops and the 2219-to-200 parse, raw.claims confirms the short Corvane count, and the vendor notice documents the 3.0.0 strict-mode change; the unpinned requirement explains why the rebuild picked it up.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 445

Playbooks used: schema_contract, application_code_defect, api_dependency, data_pipeline

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 0.58
  > "condition": "value \< 0.85"
  > "fired_at": "2026-12-19T04:15:00Z"
- **E3** (get_topology {'component': 'bq/mart.claims_daily', 'depth': 3})
  > SLA: complete by 05:00Z, before the 10:00Z remittance run
  > - app/remittance (tier 1, application)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/claims_ratio_to_median', 'resource': 'bq/mart.claims_daily', 'start': '2026-12-18T22:15:00Z'})
  > last=0.58 at 2026-12-19T07:11:00Z
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-18T16:15:00Z', 'limit': 12})
  > error=DQ check claims_vs_14d_median FAILED
- **E7** (list_changes {'start': '2026-12-17T16:15:00Z'})
  > Weekly base-image rebuild of claims-loader (no source change since 2026-12-02)
  > Deployed claims-loader image sha256:91c0
- **E8** (get_service_health {'start': '2026-12-18T04:15:00Z'})
  > Late delivery of outbound files
  > All files for 2026-12-18 were delivered complete by 01:10Z.
- **E12** (search_tickets {'query': 'Corvane REF G9 segment qualifier EDI format change', 'limit': 10})
  > Breaking: strict mode is now the default.
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
  > edi-reader 3.0.0 released
  > Pass strict=False to parse() to keep the 2.x behaviour.
- **E16** (search_logs {'component': 'cloudrun/claims-loader', 'start': '2026-12-18T22:00:00Z', 'end': '2026-12-19T04:00:00Z', 'order': 'oldest', 'limit': 20})
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed 200
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
  > Wrote \<n\> claims to raw.claims for \<n\>-12-18; finished successfully
- **E17** (query_warehouse {'sql': "SELECT service_date, payer, claims_loaded, billed_amount, loaded_at FROM raw.claims WHERE service_date >= DATE '2026-12-15' ORDER BY service_date DESC, payer"})
  > 2026-12-18 | Corvane | 200 | 42626.66 | 2026-12-19 03:33:00+00:00
  > 2026-12-17 | Corvane | 2221 | 487984.41 | 2026-12-18 03:33:00+00:00
- **E18** (list_pipeline_runs {'dag_id': 'claims_daily', 'start': '2026-12-19T03:00:00Z', 'limit': 20})
  > claims_daily.dq_claims failed: 1
  > claims_daily.build_claims_mart success: 1
  > claims_daily.load_claims success: 1
- **E19** (repo_read_file {'path': 'requirements.txt'})
  > edi-reader\>=2.9
- **E20** (query_warehouse {'sql': 'SELECT run_ts, check_name, status, observed, expected FROM ops.dq_results ORDER BY run_ts DESC LIMIT 10'})
  > 2026-12-19 04:11:00+00:00 | claims_vs_14d_median | FAIL | 0.58 | \>= 0.85

## Usage
LLM calls: 12, input tokens: 130467, output tokens: 12640, tool calls: 25 (triage 9), wall time: 50.2s.
