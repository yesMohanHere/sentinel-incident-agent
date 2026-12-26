# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Claims volume for 2026-12-18 in bq/mart.claims_daily fell to 0.58 of the 14-day median (threshold < 0.85), the dq_claims task failed at 04:10Z and the alert fired at 04:15Z; the shortfall is entirely in the Corvane payer (200 claims loaded vs 2210-2314 on prior days) while Aldine and Mutua loaded normally. |
| **Why** | The 22:00Z weekly base-image rebuild of cloudrun/claims-loader pulled edi-reader 3.0.0 because requirements.txt pins only 'edi-reader>=2.9'; 3.0.0 makes strict mode the default and skips segment groups with payer-specific qualifiers such as REF*G9, and loader/main.py calls edi_reader.parse(payload) without strict=False, so 2,019 Corvane claims were dropped while the job reported success. |
| **What to change** | Code change: Pin edi-reader back to the 2.x line in requirements.txt (edi-reader==2.9.*) and rebuild/redeploy cloudrun/claims-loader, then re-run load_claims, build_claims_mart and dq_claims for 2026-12-18 so the 2,019 dropped Corvane claims are restored before the 10:00Z remittance run. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/claims-loader` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/claims-loader` |
| **Confidence** | high (0.88) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Pin edi-reader back to the 2.x line in requirements.txt (edi-reader==2.9.*) and rebuild/redeploy cloudrun/claims-loader, then re-run load_claims, build_claims_mart and dq_claims for 2026-12-18 so the 2,019 dropped Corvane claims are restored before the 10:00Z remittance run. [E12] [E16] [E15]

Why this fixes it: The 22:00Z weekly base-image rebuild was deployed with no source change, and the unpinned 'edi-reader>=2.9' resolved to edi-reader 3.0.0, whose strict mode is now the default and skips segment groups with payer-specific qualifiers such as REF*G9. loader/main.py calls edi_reader.parse(payload) with no strict=False, so the Corvane file's 2,219 trailer claims became 200 parsed claims written to raw.claims while the job reported success. Pinning the dependency back to the 2.x line restores the exact parser behaviour the previous image ran, keeps the rebuild's purpose (base-image security patches), and stops the next scheduled rebuild from re-resolving to a breaking major.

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
+edi-reader==2.9.*
 pyyaml==6.0.2
````

- `requirements.txt`: Pin the parser to the 2.x line that the previous image ran, matching the exact-pin style of the other three lines, so the next scheduled rebuild cannot resolve to edi-reader 3.0.0 and its default strict mode.

Confirm first:

- [ ] Confirm the load_claims write step replaces the day rather than appending, since the write code is not present in loader/main.py at HEAD.
- [ ] Confirm the previous image sha256:4f7a ran an edi-reader 2.9.x version; the build log showing the dependency resolution was not available.

### Steps for the engineer

1. Review the one-line pin in requirements.txt and confirm the previous image (sha256:4f7a) ran a 2.9.x edi-reader; the build log for that image was not available, so the exact patch level is unverified.
2. Rebuild the claims-loader image and confirm the resolved version is 2.9.x (pip show edi-reader in the build, or the 'Starting claims-loader; edi-reader ...' log line on the first run).
3. Deploy the rebuilt image to cloudrun/claims-loader. If the rebuild cannot land before 10:00Z, roll the deploy back to the previous image sha256:4f7a as a stopgap, accepting that it drops the security patches.
4. Before re-running, confirm the load_claims write step replaces the day rather than appending (INC-51 records that a repeat is safe, but the write code is not in the repository at HEAD, so this must be checked).
5. Re-run load_claims once for 2026-12-18 and confirm the log reads 2219 claims in trailer; parsed 2219 with no REF*G9 skip warnings, then check raw.claims has no duplicate (service_date, payer) rows.
6. Re-run build_claims_mart for 2026-12-18 and then dq_claims so the failed gate is cleared and the alert closes; check the mart row count for 2026-12-18 before and after in case the build appends rather than rebuilding the partition.

### Impact of the change

raw.claims and mart.claims_daily for 2026-12-18 are missing approx. 2,019 of 2,219 Corvane claims (about 30% of the day's volume), the dq_claims gate is failed and the ratio metric sits at 0.58. The tier-1 remittance application reads the incomplete day at 10:00Z unless the day is reloaded. The pin restores full parsing for Corvane and prevents the next scheduled rebuild from re-breaking it.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The re-run of load_claims appends instead of replacing the day, duplicating the 200 Corvane rows already in raw.claims. | low | Confirm the write is a replace for the service date before re-running (INC-51 says a repeat is safe, but the write code is not in the repository), and check for duplicate (service_date, payer) rows afterwards. |
| build_claims_mart appends rather than rebuilding the 2026-12-18 partition, so the mart double-counts the day. | medium | Record the mart row count for 2026-12-18 before the re-run and compare after; if it grew beyond the expected total, stop and escalate rather than re-running again. |
| The pin to 2.9.* is not the exact version the previous image ran, so a 2.9.x patch difference could change parsing behaviour. | low | Verify the resolved version in the build and compare the parsed count for corvane_2026-12-18.837 against the 2,219 trailer count before deploying. |
| Rolling back to image sha256:4f7a as a stopgap drops the base-image security patches the rebuild was for. | medium | Treat the rollback as temporary only, and land the pinned rebuild as soon as possible. |

### How to validate it

| Check | Expected |
|---|---|
| Build log or first run log line 'Starting claims-loader; edi-reader ...' | edi-reader 2.9.x, not 3.0.0 |
| Loader log for corvane_2026-12-18.837 after the re-run | 2219 claims in trailer; parsed 2219, with no 'unknown qualifier REF*G9 (strict mode)' warnings |
| SELECT service_date, payer, claims_loaded FROM raw.claims WHERE service_date = '2026-12-18' | Corvane back in the 2,210-2,314 range; Aldine 1,276 and Mutua 1,445 unchanged; no duplicate payer rows |
| custom.googleapis.com/dq/claims_ratio_to_median for bq/mart.claims_daily | 2026-12-18 ratio back to about 0.98 (>= 0.85), no longer 0.58 |
| ops.dq_results latest row for claims_vs_14d_median | PASS for 2026-12-18 and the alert cleared |

### Rollback

Revert the requirements.txt pin commit and redeploy the previous image sha256:4f7a to cloudrun/claims-loader.

Roll back when: The rebuilt image still logs REF*G9 skips or parses fewer than 2,219 Corvane claims, or the re-run produces duplicate rows in raw.claims or an inflated mart row count for 2026-12-18.

### Alternatives not chosen

- Edit loader/main.py to call edi_reader.parse(payload, strict=False) and stay on edi-reader 3.0.0.: It keeps the unpinned dependency, so the next scheduled rebuild can pull another breaking major; adopting 3.x deliberately belongs in a follow-up with a test.
- Roll the deploy back to image sha256:4f7a and leave it.: It restores 2.x behaviour immediately but discards the base-image security patches the rebuild was for, so it is a stopgap, not the fix.
- Raise the claims_vs_14d_median threshold or re-run dq_claims without reloading.: The data is genuinely missing; a threshold change or a re-run of the check would only hide the loss.

### Later

- Code change: Add a test that feeds a Corvane file containing REF*G9 and asserts 2,219 claims parsed, so a future parser upgrade cannot silently drop claims.
- Code change: Make the loader fail (or raise a DQ error) when parsed != trailer_count instead of logging a warning and finishing successfully; that is why 2,019 dropped claims reached the mart silently.
- Configuration change: Lock or pin all claims-loader dependencies and decide deliberately whether to adopt edi-reader 3.x with strict=False; also ask the vendor whether REF*G9 is a permanent payer-specific qualifier.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.validation[2].expected: 314

## Root cause
The 22:00Z weekly base-image rebuild of cloudrun/claims-loader pulled edi-reader 3.0.0 because requirements.txt pins only 'edi-reader>=2.9'; 3.0.0 makes strict mode the default and skips segment groups with payer-specific qualifiers such as REF*G9, and loader/main.py calls edi_reader.parse(payload) without strict=False, so 2,019 Corvane claims were dropped while the job reported success. [E12] [E15] [E19]

**Trigger:** Weekly base-image rebuild and deploy of claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z, which resolved the unpinned edi-reader dependency to 3.0.0

**Failure observed directly:** [E16] [E16] [E16]

## Detection
Real data loss: the 2026-12-18 load succeeded but silently dropped approx. 2,019 of 2,219 Corvane claims, the DQ check failed, the metric remains anomalous at the investigation clock and nobody has acted, so the tier-1 mart is still wrong ahead of the 10:00Z remittance run. [E16] [E1] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The ratio metric is still at 0.58 at 07:11Z, the DQ task failed and was not re-run, and raw.claims still holds only 200 Corvane claims for 2026-12-18 versus 2210-2314 on prior days, so the tier-1 mart is still short of approx. 2,000 claims. [E4] [E18] [E6]

## Impact
raw.claims and mart.claims_daily for 2026-12-18 are missing approx. 2,019 of 2,219 Corvane claims (approx. 30% of the day's total volume); the DQ task failed and was not re-run, and the tier-1 remittance application will read the incomplete day at 10:00Z unless the day is reloaded. [E16] [E18] [E3]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: Tier-1 mart.claims_daily (SLA complete by 05:00Z) is still wrong at 08:00Z with approx. 2,000 Corvane claims missing, and the tier-1 app/remittance consumer runs at 10:00Z, so customer-facing remittance data is at risk of being wrong/stale beyond SLA with ongoing impact. [E3] [E3] [E18]

## Causal chain
1. Weekly base-image rebuild of claims-loader (no source change) is deployed as image sha256:91c0; the unpinned 'edi-reader>=2.9' requirement resolves to edi-reader 3.0.0, whose strict mode is now the default (NOTE-88). (2026-12-18T22:20:00Z) [E7] [E12] [E15]
2. The 2026-12-19 run starts with edi-reader 3.0.0 and calls edi_reader.parse(payload) without strict=False, so strict mode applies. (2026-12-19T03:26:00Z) [E16] [E19]
3. Corvane's file arrives with 2219 claims in the trailer but only 200 are parsed; 40+ warnings report segment groups with unknown qualifier REF*G9 skipped and claims dropped, while Aldine and Mutua parse fully. (2026-12-19T03:30:00Z) [E16] [E16] [E16]
4. The loader writes the truncated day to raw.claims and reports success, so raw.claims holds 200 Corvane claims for 2026-12-18 against 2210-2314 on prior days. (2026-12-19T03:33:00Z) [E16] [E18]
5. The dq_claims task fails on claims_vs_14d_median (0.58 < 0.85), the ratio metric drops from 0.98 to 0.58 and stays there, and alert CLM-1219-0415 fires. (2026-12-19T04:11:00Z) [E6] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode as the new default, skipping payer-specific REF*G9 segment groups. | E12 |
| 2026-12-18T22:00:00Z | Weekly base-image rebuild of claims-loader (no source change) produces image sha256:91c0. | E7 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 is deployed, replacing sha256:4f7a. | E7 |
| 2026-12-19T03:26:00Z | Loader starts with edi-reader 3.0.0 and image sha256:91c0. | E16 |
| 2026-12-19T03:30:00Z | Corvane file received with 2219 claims in trailer but only 200 parsed; REF*G9 segment groups skipped in strict mode. | E16 |
| 2026-12-19T03:33:00Z | Loader writes the truncated day to raw.claims and finishes successfully. | E16 |
| 2026-12-19T04:11:00Z | DQ check claims_vs_14d_median fails (0.58 < 0.85) and the ratio metric drops to 0.58. | E20 |
| 2026-12-19T04:15:00Z | Alert CLM-1219-0415 fires on bq/mart.claims_daily. | E1 |

## Hypotheses considered
- **SUPPORTED**: Our own unpinned dependency upgrade: the 22:00Z base-image rebuild pulled edi-reader 3.0.0 (strict mode default) and loader/main.py calls parse() without strict=False, dropping Corvane's REF*G9 claims.. The run logs edi-reader 3.0.0 with image sha256:91c0, reports 2219 claims in trailer vs 200 parsed with REF*G9 strict-mode drops, requirements.txt pins only 'edi-reader>=2.9', main.py passes no strict flag, and NOTE-88 documents the 3.0.0 behaviour change. [E16] [E12] [E15]
- **REFUTED**: Corvane changed its file structure (new REF*G9 qualifier) and our loader assumed the old contract.. REF*G9 was accepted by edi-reader 2.x; the rejection comes from our newly deployed 3.0.0 strict default, and the file's trailer count (2219) matches prior days, so the producer's structure is unchanged. [E12] [E16]
- **REFUTED**: Corvane's late file delivery (status page 19:00-19:50Z) left the 2026-12-18 file incomplete at load time.. The vendor incident was resolved and all files were delivered complete by 01:10Z, and the loader received the full 2219-claim trailer at 03:30Z; the loss is in parsing, not delivery. [E8] [E16]
- **REFUTED**: False alarm / monitoring artefact: the mart is actually complete and only the metric is off.. raw.claims itself holds only 200 Corvane claims for 2026-12-18 versus 2210-2314 on the four prior days, so the data really is missing. [E18] [E18]

## Confidence and gaps
Direct log evidence shows edi-reader 3.0.0 running from the rebuilt image, the exact strict-mode REF*G9 drop warnings, and 2219 trailer claims vs 200 parsed; the unpinned requirement and the parse() call without strict=False explain the mechanism, and warehouse counts confirm the loss. Only the exact dependency resolution step inside the image build is inferred rather than logged.

Missing evidence:
- The image build log showing pip resolving edi-reader 3.0.0 from 'edi-reader>=2.9' was not available; the version is seen only in the runtime log line.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 2,000; severity_rationale: 2,000

Playbooks used: schema_contract, application_code_defect, api_dependency, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Far fewer claims than usual were loaded for 2026-12-18. The payer remittance run starts at 10:00Z.
  > "observed_value": 0.58
  > "fired_at": "2026-12-19T04:15:00Z"
- **E3** (get_topology {'component': 'bq/mart.claims_daily', 'depth': 3})
  > - app/remittance (tier 1, application)
  > SLA: complete by 05:00Z, before the 10:00Z remittance run
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/claims_ratio_to_median', 'resource': 'bq/mart.claims_daily', 'start': '2026-12-18T22:15:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-19T04:11:00Z value=0.58
  > last=0.58 at 2026-12-19T07:11:00Z
  > 2026-12-19T04:11:00Z 0.58
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-18T16:15:00Z', 'limit': 12})
  > state=failed | duration_s=40 | error=DQ check claims_vs_14d_median FAILED
  > error=DQ check claims_vs_14d_median FAILED
- **E7** (list_changes {'start': '2026-12-17T16:15:00Z'})
  > Weekly base-image rebuild of claims-loader (no source change since 2026-12-02); image sha256:91c0
  > Deployed claims-loader image sha256:91c0
- **E8** (get_service_health {'start': '2026-12-18T04:15:00Z'})
  > All files for 2026-12-18 were delivered complete by 01:10Z.
- **E12** (search_tickets {'query': 'Corvane EDI REF qualifier format change', 'limit': 10})
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
  > Breaking: strict mode is now the default.
  > edi-reader 3.0.0 released
  > Pass strict=False to parse() to keep the 2.x behaviour.
  > 2.x accepted them
- **E15** (repo_grep {'pattern': 'edi.reader|edi_reader'})
  > HEAD:requirements.txt:4:edi-reader\>=2.9
- **E16** (search_logs {'component': 'cloudrun/claims-loader', 'start': '2026-12-18T22:00:00Z', 'end': '2026-12-19T03:35:00Z', 'order': 'oldest', 'limit': 15})
  > File corvane_2026-12-\<n\> received: \<n\> claims in trailer; parsed 200
  > File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed 200
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
  > Wrote \<n\> claims to raw.claims for \<n\>-12-18; finished successfully
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > File aldine_2026-12-18.837 received: 1276 claims in trailer; parsed 1276
- **E18** (query_warehouse {'sql': "SELECT service_date, payer, claims_loaded, loaded_at FROM raw.claims WHERE service_date >= '2026-12-14' ORDER BY service_date, payer"})
  > 2026-12-18 | Corvane | 200 | 2026-12-19 03:33:00+00:00
  > 2026-12-17 | Corvane | 2221 | 2026-12-18 03:33:00+00:00
- **E19** (repo_read_file {'path': 'loader/main.py'})
  > doc = edi_reader.parse(payload)
- **E20** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY run_ts DESC LIMIT 10'})
  > 2026-12-19 04:11:00+00:00 | claims_vs_14d_median | FAIL | 0.58 | \>= 0.85

## Usage
LLM calls: 10, input tokens: 106783, output tokens: 13709, tool calls: 25 (triage 9), wall time: 54.4s.
