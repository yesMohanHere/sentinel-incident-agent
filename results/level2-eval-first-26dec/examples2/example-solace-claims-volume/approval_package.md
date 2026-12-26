# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Claims volume for 2026-12-18 in bq/mart.claims_daily fell to 0.58 of the 14-day median (threshold 0.85), the claims_daily DQ task failed at 04:10Z, and raw.claims shows Corvane at 200 claims versus 2210-2314 on the preceding days while Aldine and Mutua are normal. |
| **Why** | The weekly base-image rebuild of cloudrun/claims-loader resolved edi-reader 3.0.0, whose strict mode is now the default; our loader calls edi_reader.parse(payload) with no strict argument and requirements.txt only pins 'edi-reader>=2.9', so the 03:26Z run skipped Corvane's payer-specific REF*G9 segment groups and dropped 2019 of 2219 claims while still reporting success. |
| **What to change** | Code change: Pass strict=False to edi_reader.parse() in loader/main.py and bound the dependency to edi-reader>=3.0,<4 in requirements.txt, then redeploy claims-loader and re-run the 2026-12-18 load, mart build and DQ check. **(PROPOSED, NOT APPLIED)** |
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

Pass strict=False to edi_reader.parse() in loader/main.py and bound the dependency to edi-reader>=3.0,<4 in requirements.txt, then redeploy claims-loader and re-run the 2026-12-18 load, mart build and DQ check. [E12] [E13] [E11]

Why this fixes it: The weekly base-image rebuild pulled edi-reader 3.0.0, whose strict mode is now the default and skips payer-specific REF*G9 segment groups; the loader calls parse() with no strict argument, so 2019 of Corvane's 2219 claims were dropped while the run still reported success. Passing strict=False restores the 2.x parsing behaviour the loader was written against, and bounding the pin stops the next rebuild from silently taking another major version. The short rows in raw.claims and mart.claims_daily are then repaired by re-running the load for 2026-12-18, which replaces the day.

Component: `cloudrun/claims-loader` (owner: claims-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/loader/main.py
+++ b/loader/main.py
@@ -7,6 +7,6 @@
 
 
 def load_file(name: str, payload: bytes) -> list[dict]:
-    doc = edi_reader.parse(payload)
+    doc = edi_reader.parse(payload, strict=False)
     log.info("File %s received: %s claims in trailer; parsed %s", name, doc.trailer_count, len(doc.claims))
     return [c.to_dict() for c in doc.claims]
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,5 +1,5 @@
 # claims-loader dependencies
 google-cloud-bigquery==3.27.0
 google-cloud-storage==2.19.0
-edi-reader>=2.9
+edi-reader>=3.0,<4
 pyyaml==6.0.2
````

- `loader/main.py`: Restore the 2.x parsing behaviour so payer-specific REF*G9 segment groups are accepted instead of dropped, as documented in NOTE-88.
- `requirements.txt`: Bound the dependency so the weekly base-image rebuild cannot silently pull another major version with a behaviour change.

Confirm first:

- [ ] Confirm the 2026-12-18 payer files (aldine, corvane, mutua) are still retrievable, since the load replaces the day and list_storage_objects returned 0 objects.
- [ ] Confirm whether app/remittance has already consumed the short 2026-12-18 data.

### Steps for the engineer

1. Review both edits: loader/main.py line 10 gains strict=False, requirements.txt pins edi-reader>=3.0,<4. Confirm no other caller of edi_reader.parse exists in the repo.
2. Merge and let CI rebuild and deploy cloudrun/claims-loader; confirm the new image starts and logs edi-reader 3.0.0 (or later 3.x).
3. Before reloading, confirm the 2026-12-18 payer files (aldine, corvane, mutua) are still retrievable from the inbox or archive. The load replaces the day, so a reload with a missing file would replace a good day with a partial one; if corvane_2026-12-18.837 is gone, stop and escalate to have the payer re-send it.
4. Re-run load_claims for 2026-12-18 only. Check the log line 'File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed <n>' shows <n> equal to the trailer count and no 'REF*G9 ... claim dropped' warnings.
5. Re-run build_claims_mart for 2026-12-18, then dq_claims, so the mart and the DQ result are rebuilt from the corrected raw.claims.
6. Check whether app/remittance has already consumed the short 2026-12-18 data; if it has, recompute its 2026-12-18 output after the mart rebuild and before the 10:00Z run.

### Impact of the change

After redeploy and reload, raw.claims and mart.claims_daily for 2026-12-18 Corvane return to roughly 2219 claims and ~$490k billed instead of 200 claims and $42,626, and the claims_vs_14d_median DQ check passes again. Without the fix, the tier-1 remittance application runs at 10:00Z on data short by about 2019 claims.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The 2026-12-18 source files are no longer available, so the reload replaces the day with a partial or empty load. | medium | Confirm all three payer files for 2026-12-18 are present before running load_claims; if not, do not reload and escalate for a re-send. |
| edi-reader 3.0.0 with strict=False still parses fewer claims than the trailer count, meaning the behaviour change is broader than REF*G9. | low | Compare parsed count to trailer count in the reload log; if they differ, roll back to image sha256:4f7a and escalate to the vendor. |
| app/remittance consumes the short 2026-12-18 data before the reload completes. | medium | Check remittance consumption status first and recompute its 2026-12-18 output after the mart rebuild, before the 10:00Z run. |
| The reload is run for more than 2026-12-18 and overwrites other days. | low | Scope the re-run to service_date 2026-12-18 only. |

### How to validate it

| Check | Expected |
|---|---|
| Reload log for corvane_2026-12-18.837 | parsed count equals the 2219 claims in the trailer, with no REF*G9 claim-dropped warnings |
| SELECT claims_loaded, billed_amount FROM raw.claims WHERE service_date='2026-12-18' AND payer='Corvane' | claims_loaded near 2219 (baseline 2210-2314) and billed_amount near $490k, not 200 / $42,626 |
| ops.dq_results next run of claims_vs_14d_median | status PASS with observed >= 0.85 |
| mart.claims_daily for 2026-12-18 across Aldine, Corvane, Mutua | matches raw.claims for all three payers |

### Rollback

Redeploy the previous claims-loader image sha256:4f7a (edi-reader 2.x, which parsed these files correctly) and revert the two file edits.

Roll back when: The reload with strict=False still parses fewer claims than the trailer count, or claims_vs_14d_median remains below 0.85 after the mart rebuild.

### Alternatives not chosen

- Pin edi-reader back to 2.x in requirements.txt only.: It would restore parsing but discard the security patches the weekly rebuild exists to apply; strict=False keeps the current library and corrects the call.
- Lower the claims_vs_14d_median threshold in ops.dq_results.: The check is correct; the data is wrong. Raising or lowering a threshold does not restore the 2019 missing claims.
- Hand-patch the missing rows into raw.claims.: The source file is the system of record and the load replaces the day; a re-run from source is the safe repair.

### Later

- Code change: Add a regression test with a fixture containing a REF*G9 segment group, asserting parsed claim count equals the trailer count; the repo has no test harness today, so this needs minimal scaffolding.
- Code change: Make the loader fail loudly when len(doc.claims) != doc.trailer_count instead of logging success, so a silent drop is caught at load time rather than by the 04:11Z DQ check.
- Escalate: Close out NOTE-88 with the action taken and review other services pinned to edi-reader>=2.9 for the same unbounded major-version risk.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 490; recommendation.validation[1].expected: 490

## Root cause
The weekly base-image rebuild of cloudrun/claims-loader resolved edi-reader 3.0.0, whose strict mode is now the default; our loader calls edi_reader.parse(payload) with no strict argument and requirements.txt only pins 'edi-reader>=2.9', so the 03:26Z run skipped Corvane's payer-specific REF*G9 segment groups and dropped 2019 of 2219 claims while still reporting success. [E12] [E13] [E7]

**Trigger:** Weekly base-image rebuild and deploy of claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z, which pulled edi-reader 3.0.0 (announced in NOTE-88 on 2026-12-16)

**Failure observed directly:** [E11] [E11] [E11]

## Detection
A tier-1 mart is short roughly 2019 Corvane claims for 2026-12-18, the DQ check failed and the ratio has not recovered; the loader exited successfully so nothing will self-heal without a fix and a reload. [E1] [E11] [E18]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The claims ratio has stayed at 0.58 from 04:11Z through 07:11Z, the DQ task failed, and raw.claims for 2026-12-18 still holds only 200 Corvane claims against a ~2220 baseline, so the shortfall is still in the data consumers read. [E4] [E17] [E6]

## Impact
2026-12-18 Corvane claims in raw.claims and mart.claims_daily are short by approx. 2019 claims (approx. $450k billed) and the DQ check failed; if not fixed and reloaded before 10:00Z, the tier-1 remittance application will run on incomplete claims data. [E11] [E17] [E1]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: Tier-1 mart.claims_daily is wrong for 2026-12-18 (approx. 2019 Corvane claims, approx. $450k billed, missing), past its 05:00Z SLA, and the tier-1 app/remittance consumer runs at 10:00Z on this data; the condition is still ongoing at 07:11Z. [E3] [E3] [E4]

## Causal chain
1. Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode as the default, skipping segment groups with non-standard qualifiers such as payer-specific REF*G9; no action was taken. (2026-12-16T09:00:00Z) [E12] [E12]
2. The weekly base-image rebuild and deploy of claims-loader (image sha256:91c0, no source change) pulls edi-reader 3.0.0 because requirements.txt only pins 'edi-reader>=2.9' and loader/main.py calls parse() without strict. (2026-12-18T22:20:00Z) [E7] [E13] [E13]
3. The 03:26Z loader run starts on edi-reader 3.0.0; the Corvane file arrives with 2219 claims in its trailer but only 200 are parsed, with 40 REF*G9 strict-mode drops and a summary of 2019 claims dropped. (2026-12-19T03:30:00Z) [E11] [E11] [E11]
4. raw.claims is written for 2026-12-18 with Corvane at 200 claims / $42,626 versus 2210-2314 claims on prior days, and the loader reports success so nothing retries. (2026-12-19T03:33:00Z) [E17] [E11]
5. The claims_daily DQ task fails at 04:10Z (ratio 0.58 < 0.85) and alert CLM-1219-0415 fires at 04:15Z; the ratio is still 0.58 at 07:11Z. (2026-12-19T04:11:00+00:00) [E18] [E6] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88: edi-reader 3.0.0 released, strict mode default, REF*G9 groups skipped unless strict=False | E12 |
| 2026-12-18T19:00:00Z | Corvane status page: late delivery of outbound files (resolved 19:50Z, all files complete by 01:10Z) | E8 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 deployed after weekly base-image rebuild | E7 |
| 2026-12-19T03:26:00Z | Loader starts on edi-reader 3.0.0 | E11 |
| 2026-12-19T03:30:00Z | Corvane file received with 2219 claims in trailer, only 200 parsed | E11 |
| 2026-12-19T03:30:01Z | First of 40 REF*G9 strict-mode drops | E11 |
| 2026-12-19T03:33:00Z | raw.claims written for 2026-12-18 with Corvane at 200 claims | E17 |
| 2026-12-19T04:11:00Z | DQ check claims_vs_14d_median FAILS at 0.58; alert fires at 04:15Z | E18 |

## Hypotheses considered
- **SUPPORTED**: The 2026-12-18 22:20Z claims-loader image rebuild pulled edi-reader 3.0.0 (strict default) and our unpinned dependency / parse() call without strict=False dropped Corvane's REF*G9 claims.. Loader logs show edi-reader 3.0.0 on the new image, 2219 in trailer vs 200 parsed, 40 REF*G9 strict-mode drops and 2019 claims dropped; NOTE-88 documents the breaking change and repo_grep shows the unpinned requirement and parse() call. [E11] [E12] [E13]
- **REFUTED**: Corvane changed the structure of its remittance file (new REF*G9 segment), a schema contract change at the producer.. The file trailer reported 2219 claims and Corvane loaded 2210-2314 claims daily before; the drop is caused by our parser version's strict default, not a new producer shape. [E11] [E17]
- **REFUTED**: Corvane's late file delivery (status page 19:00-19:50Z) left the 2026-12-18 file incomplete.. Corvane reported all files for 2026-12-18 delivered complete by 01:10Z and the trailer carried 2219 claims; the loader parsed only 200 of them. [E8] [E11]
- **REFUTED**: Monitoring artefact or self-recovered blip with no lasting data damage.. The ratio stayed at 0.58 from 04:11Z to 07:11Z, the DQ task failed, and raw.claims still holds only 200 Corvane claims for 2026-12-18. [E4] [E17]

## Confidence and gaps
Logs, file trailer count, table rows, vendor notice and repo state all agree on the mechanism: edi-reader 3.0.0 strict mode dropped REF*G9 claims in the 03:26Z run after the image rebuild. Residual uncertainty is only whether other payer files also contained non-standard qualifiers that were dropped silently (only Corvane logged drops).

Missing evidence:
- The actual inbox file contents (list_storage_objects returned 0 objects) could not be inspected to confirm the REF*G9 segments directly or to check Aldine/Mutua files for other non-standard qualifiers.
- No record of whether the 2026-12-18 load has been re-run or whether app/remittance has already consumed the short data.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 2220; impact: 450; severity_rationale: 450

Playbooks used: schema_contract, application_code_defect, api_dependency, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Far fewer claims than usual were loaded for 2026-12-18.
  > "observed_value": 0.58
  > The payer remittance run starts at 10:00Z.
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
- **E11** (search_logs {'component': 'cloudrun/claims-loader', 'start': '2026-12-19T03:00:00Z', 'end': '2026-12-19T04:15:00Z', 'order': 'oldest', 'limit': 15})
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > Wrote \<n\> claims to raw.claims for \<n\>-12-18; finished successfully
  > File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed 200
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
  > skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > edi-reader: \<n\> claims dropped in corvane_2026-12-\<n\>
- **E12** (search_tickets {'query': 'REF*G9 OR strict mode OR edi-reader OR Corvane', 'limit': 10})
  > Pass strict=False to parse() to keep the 2.x behaviour.
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
  > Breaking: strict mode is now the default.
  > edi-reader 3.0.0 released
  > 2.x accepted them. Pass strict=False to parse() to keep the 2.x behaviour.
- **E13** (repo_grep {'pattern': 'edi-reader|edi_reader|strict'})
  > HEAD:loader/main.py:10:    doc = edi_reader.parse(payload)
  > HEAD:requirements.txt:4:edi-reader\>=2.9
- **E17** (query_warehouse {'sql': 'SELECT service_date, payer, claims_loaded, billed_amount, loaded_at FROM raw.claims ORDER BY service_date, payer'})
  > 2026-12-18 | Corvane | 200 | 42626.66 | 2026-12-19 03:33:00+00:00
  > 2026-12-17 | Corvane | 2221 | 487984.41 | 2026-12-18 03:33:00+00:00
- **E18** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY 1 DESC LIMIT 20'})
  > 2026-12-19 04:11:00+00:00 | claims_vs_14d_median | FAIL | 0.58 | \>= 0.85

## Usage
LLM calls: 10, input tokens: 113352, output tokens: 14046, tool calls: 22 (triage 9), wall time: 56.8s.
