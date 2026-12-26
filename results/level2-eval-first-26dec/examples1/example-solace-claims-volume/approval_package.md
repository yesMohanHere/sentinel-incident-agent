# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The claims-volume DQ check for bq/mart.claims_daily fired at 04:15Z: only 0.58 of the 14-day median number of claims was loaded for 2026-12-18, and the ratio has remained at 0.58 since 04:11Z. |
| **Why** | The claims-loader image rebuilt and deployed on 2026-12-18 pulled edi-reader 3.0.0 because requirements.txt only pins edi-reader>=2.9 and loader/main.py calls edi_reader.parse(payload) without strict=False; 3.0.0 makes strict mode the default and skips payer-specific REF*G9 segment groups, so the 03:30Z load of corvane_2026-12-18.837 parsed only 200 of 2219 claims. |
| **What to change** | Code change: Pin edi-reader to the 2.x line in requirements.txt and pass strict=False to edi_reader.parse() in loader/main.py, then rebuild/redeploy claims-loader and re-run the 2026-12-18 load so raw.claims and mart.claims_daily are rebuilt from the source file. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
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

Pin edi-reader to the 2.x line in requirements.txt and pass strict=False to edi_reader.parse() in loader/main.py, then rebuild/redeploy claims-loader and re-run the 2026-12-18 load so raw.claims and mart.claims_daily are rebuilt from the source file. [E11] [E16] [E21]

Why this fixes it: The rebuild pulled edi-reader 3.0.0 because requirements.txt only says edi-reader>=2.9, and 3.0.0 makes strict mode the default, dropping the payer-specific REF*G9 segment groups (200 of 2219 Corvane claims parsed). Pinning to the 2.x behaviour and explicitly calling parse(payload, strict=False) restores the parsing the loader was written against, so the re-run reads all claims from the source file rather than the truncated set.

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
--- a/loader/main.py
+++ b/loader/main.py
@@ -7,6 +7,6 @@
 
 
 def load_file(name: str, payload: bytes) -> list[dict]:
-    doc = edi_reader.parse(payload)
+    doc = edi_reader.parse(payload, strict=False)
     log.info("File %s received: %s claims in trailer; parsed %s", name, doc.trailer_count, len(doc.claims))
     return [c.to_dict() for c in doc.claims]
````

- `requirements.txt`: Stop the weekly rebuild from silently installing the breaking 3.0.0 release; keep the 2.x line the loader was written for.
- `loader/main.py`: Keep the 2.x parsing behaviour explicitly, so payer-specific REF*G9 segment groups are accepted rather than dropped.

Confirm first:

- [ ] Confirm the currently deployed claims-loader image is sha256:91c0 running edi-reader 3.0.0 (E16/E7).
- [ ] Confirm the Corvane 2026-12-18 source file is still available to the loader for the re-run (the inbox listing returned 0 objects, so verify the file is reachable from the loader's configured source before re-running).

### Steps for the engineer

1. Review the two edits; confirm the claims-loader image currently deployed is sha256:91c0 (edi-reader 3.0.0) and that the previous image sha256:4f7a parsed Corvane fully.
2. Rebuild the claims-loader image with the pinned requirements and strict=False, and deploy it (replacing sha256:91c0).
3. Confirm the new image starts and logs edi-reader 2.x, then re-run the load_claims task for service_date 2026-12-18 (the load replaces the day, so a repeat is safe per INC-51).
4. Verify raw.claims for 2026-12-18 Corvane is back to roughly 2,200 claims and billed_amount near the prior-day range (~$480k), with no REF*G9 drop warnings in the loader log.
5. Re-run build_claims_mart and dq_claims for 2026-12-18 so mart.claims_daily and ops.dq_results reflect the repaired day; confirm the ratio is >= 0.85 before the 10:00Z remittance run.
6. If the 10:00Z remittance run already consumed the short day, notify the remittance owner that 2026-12-18 Corvane was incomplete and must be re-run after the mart is rebuilt.

### Impact of the change

Restores full Corvane claim parsing for 2026-12-18 (~2,019 missing claims, ~$445k billed) and prevents the same silent truncation on every future daily load; without it the 10:00Z remittance run operates on incomplete data and the DQ ratio stays at 0.58.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The re-run of load_claims for 2026-12-18 could overwrite the day with another partial parse if the new image is not actually running edi-reader 2.x / strict=False. | low | Check the startup log line shows edi-reader 2.x and no REF*G9 drop warnings before trusting the re-run; the load replaces the day, so a second re-run is safe. |
| The 10:00Z remittance run may already have consumed the incomplete 2026-12-18 data before the repair lands. | medium | Prioritise the rebuild before 10:00Z; if missed, have the remittance owner re-run 2026-12-18 after mart.claims_daily is rebuilt. |
| Pinning to <3.0 delays the security patches that motivated the weekly rebuild. | low | Track the edi-reader 3.x migration as a follow-up; the pin is a temporary hold until strict=False is validated against 3.x. |

### How to validate it

| Check | Expected |
|---|---|
| claims-loader startup log after deploy | edi-reader 2.x (not 3.0.0) and no 'unknown qualifier REF*G9 (strict mode)' warnings |
| SELECT claims_loaded, billed_amount FROM raw.claims WHERE service_date = DATE '2026-12-18' AND payer = 'Corvane' | claims_loaded near 2,200 (prior days 2,210-2,314) and billed_amount near ~$480k, not 200 / $42,626.66 |
| ops.dq_results latest claims_vs_14d_median for 2026-12-18 | PASS with ratio >= 0.85 (was 0.58) |
| mart.claims_daily row count for 2026-12-18 Corvane after build_claims_mart re-run | matches raw.claims count for that day/payer |

### Rollback

Redeploy the previous claims-loader image sha256:4f7a and revert the two repository edits.

Roll back when: The re-run still parses fewer than ~2,000 Corvane claims for 2026-12-18, or the loader logs new parse errors after the change.

### Alternatives not chosen

- Only pin edi-reader<3.0 without changing parse(): Works today but leaves the loader dependent on the default strict behaviour; an explicit strict=False documents and enforces the intended parsing.
- Upgrade to edi-reader 3.0.0 and adapt the loader to strict mode: 3.0.0 drops the payer-specific REF*G9 groups the Corvane file relies on; that would require a format change from the payer, not a loader fix.
- Manually patch raw.claims for 2026-12-18: Repair must come from a re-run of the source file, not hand-edited rows; the load replaces the day and is safe to repeat.

### Later

- Code change: Add a loader test with a Corvane 837 fixture containing REF*G9 segment groups, asserting all 2219 claims parse, so a future edi-reader major bump fails in CI.
- Configuration change: Pin all claims-loader dependencies exactly (or add a lockfile) so the weekly base-image rebuild cannot pick up a new major version without review.
- Code change: Make the loader fail the run when parsed claims are materially below the trailer count, instead of logging success and writing a short day.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 445; recommendation.rollback.when: 2,000; recommendation.steps[3]: 2,200; recommendation.steps[3]: 480; recommendation.validation[1].expected: 2,200; recommendation.validation[1].expected: 314; recommendation.validation[1].expected: 480

## Root cause
The claims-loader image rebuilt and deployed on 2026-12-18 pulled edi-reader 3.0.0 because requirements.txt only pins edi-reader>=2.9 and loader/main.py calls edi_reader.parse(payload) without strict=False; 3.0.0 makes strict mode the default and skips payer-specific REF*G9 segment groups, so the 03:30Z load of corvane_2026-12-18.837 parsed only 200 of 2219 claims. [E21] [E20] [E11]

**Trigger:** deploy of rebuilt claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z (weekly base-image rebuild, no source change)

**Failure observed directly:** [E16] [E16] [E16]

## Detection
A tier-1 mart is materially short for 2026-12-18 (ratio 0.58 vs threshold 0.85), the shortfall is still present at the investigation clock, and the downstream remittance run at 10:00Z will consume incomplete data unless someone acts. [E1] [E4] [E22]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ ratio has stayed at 0.58 through the last visible point at 07:11Z, raw.claims still holds only 200 Corvane claims for 2026-12-18 versus ~2,200 on prior days, and the failed dq_claims task was never made good. [E4] [E19] [E6]

## Impact
2,019 of 2,219 Corvane claims for 2026-12-18 (approx. $445k billed) were dropped before reaching raw.claims, so mart.claims_daily is short for that day and the 10:00Z remittance run will operate on incomplete data; Aldine and Mutua loaded normally and earlier days are unaffected. [E16] [E19] [E19]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: bq/mart.claims_daily is tier 1 with an SLA of complete by 05:00Z before the 10:00Z remittance run; the mart is short by roughly 2,000 Corvane claims and the SLA is already breached, with the tier-1 app/remittance consumer about to read the incomplete day. External impact is limited to one payer's day so far. [E3] [E3] [E19]

## Causal chain
1. Weekly base-image rebuild and deploy of claims-loader (image sha256:91c0) on 2026-12-18 evening; requirements.txt pins only edi-reader>=2.9, so the build installs edi-reader 3.0.0. (2026-12-18T22:20:00Z) [E7] [E21]
2. edi-reader 3.0.0 makes strict mode the default and skips segment groups with payer-specific qualifiers such as REF*G9; loader/main.py calls parse() without strict=False. (2026-12-16T09:00:00Z) [E11] [E20]
3. The 03:26Z load run on the new image parses corvane_2026-12-18.837: 2219 claims in trailer, only 200 parsed, 40 REF*G9 drop warnings. (2026-12-19T03:30:00Z) [E16] [E16]
4. raw.claims is written with 200 Corvane claims for 2026-12-18 instead of ~2,200, and the load reports success. (2026-12-19T03:33:00Z) [E19] [E16]
5. The dq_claims task fails at 04:11Z with ratio 0.58 < 0.85 and the alert fires at 04:15Z; the ratio stays at 0.58 through 07:11Z. (2026-12-19T04:11:00Z) [E22] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode as default, skipping payer-specific REF*G9 groups; left open. | E11 |
| 2026-12-18T19:00:00Z | Corvane file gateway late-delivery notice (resolved 19:50Z; files complete by 01:10Z) — not the cause. | E8 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 deployed from the weekly rebuild. | E7 |
| 2026-12-19T03:26:00Z | claims-loader starts on edi-reader 3.0.0. | E16 |
| 2026-12-19T03:30:00Z | corvane_2026-12-18.837 has 2219 claims in trailer but only 200 parsed; 40 REF*G9 drop warnings follow. | E16 |
| 2026-12-19T03:33:00Z | Load finishes successfully writing the short day to raw.claims. | E16 |
| 2026-12-19T04:11:00Z | DQ check claims_vs_14d_median fails with observed 0.58. | E22 |
| 2026-12-19T07:11:00Z | Last visible metric point still 0.58; condition not recovered. | E4 |

## Hypotheses considered
- **REFUTED**: The payer changed its EDI file structure (new REF*G9 qualifier) and our strict reader dropped the claims (schema_contract).. REF*G9 is a pre-existing payer-specific qualifier that edi-reader 2.x accepted; the drop began only after our own upgrade to edi-reader 3.0.0 made strict mode the default, and the file trailer count was full. [E11] [E16]
- **SUPPORTED**: The rebuilt claims-loader image pulled edi-reader 3.0.0 (unpinned dependency) and strict mode dropped Corvane claims (application_code_defect).. Loader log shows edi-reader 3.0.0 on image sha256:91c0, 40 REF*G9 strict-mode drops, 200 of 2219 parsed, raw.claims Corvane 2026-12-18 = 200 vs ~2,200 baseline, and requirements.txt pins only edi-reader>=2.9. [E16] [E21] [E19]
- **REFUTED**: Upstream Corvane delivery was incomplete or late, so fewer claims arrived (api_dependency).. Vendor status says all files were delivered complete by 01:10Z and the file trailer reported 2219 claims; the shortfall happened in our parser. [E8] [E16]
- **REFUTED**: Orchestration or load-task failure left mart.claims_daily incomplete (data_pipeline).. The load task finished successfully at 03:33Z and wrote the day; only the DQ task failed, as designed, after the short load. [E16] [E6]

## Confidence and gaps
The loader log directly shows edi-reader 3.0.0 on the new image, the REF*G9 strict-mode drops, and 200 of 2219 Corvane claims parsed; raw.claims confirms the short day, the vendor notice explains the 3.0.0 behaviour, and the unpinned dependency plus parse() call explain why the rebuild picked it up.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 2,200; impact: 445; severity_rationale: 2,000; causal_chain[3]: 2,200; hypotheses_considered[1]: 2,200

Playbooks used: schema_contract, application_code_defect, api_dependency, data_pipeline

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Far fewer claims than usual were loaded for 2026-12-18. The payer remittance run starts at 10:00Z.
  > "condition": "value \< 0.85",
  "observed_value": 0.58
- **E3** (get_topology {'component': 'bq/mart.claims_daily', 'depth': 3})
  > SLA: complete by 05:00Z, before the 10:00Z remittance run
  > - app/remittance (tier 1, application)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/claims_ratio_to_median', 'resource': 'bq/mart.claims_daily', 'start': '2026-12-18T22:15:00Z'})
  > anomalous points (robust z\>5): 4; first at 2026-12-19T04:11:00Z value=0.58
  > last=0.58 at 2026-12-19T07:11:00Z
  > 2026-12-19T04:11:00Z 0.58
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-19T00:15:00Z', 'limit': 25})
  > composer/claims_daily ERROR: DQ check claims_vs_14d_median FAILED
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-18T16:15:00Z', 'limit': 12})
  > claims_daily.dq_claims failed: 1
- **E7** (list_changes {'start': '2026-12-17T16:15:00Z'})
  > Deployed claims-loader image sha256:91c0
  > Weekly base-image rebuild of claims-loader (no source change since 2026-12-02)
- **E8** (get_service_health {'start': '2026-12-18T04:15:00Z'})
  > Late delivery of outbound files
  > All files for 2026-12-18 were delivered complete by 01:10Z.
- **E11** (search_tickets {'query': 'Corvane REF G9 qualifier EDI format change', 'limit': 10})
  > strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them. Pass strict=False to parse() to keep the 2.x behaviour.
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
  > [NOTE-88] (vendor_notice, open, created 2026-12-16T09:00:00Z) edi-reader 3.0.0 released
  > strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped
  > Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
- **E16** (search_logs {'component': 'cloudrun/claims-loader', 'start': '2026-12-19T03:00:00Z', 'end': '2026-12-19T04:15:00Z', 'order': 'oldest', 'limit': 15})
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed 200
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
  > Wrote \<n\> claims to raw.claims for \<n\>-12-18; finished successfully
- **E19** (query_warehouse {'sql': 'SELECT service_date, payer, claims_loaded, billed_amount, loaded_at FROM raw.claims ORDER BY service_date, payer'})
  > 2026-12-18 | Corvane | 200 | 42626.66 | 2026-12-19 03:33:00+00:00
  > 2026-12-17 | Corvane | 2221 | 487984.41 | 2026-12-18 03:33:00+00:00
- **E20** (repo_read_file {'path': 'loader/main.py'})
  > doc = edi_reader.parse(payload)
- **E21** (repo_read_file {'path': 'requirements.txt'})
  > edi-reader\>=2.9
- **E22** (query_warehouse {'sql': 'SELECT * FROM ops.dq_results ORDER BY run_ts DESC LIMIT 10'})
  > 2026-12-19 04:11:00+00:00 | claims_vs_14d_median | FAIL | 0.58 | \>= 0.85

## Usage
LLM calls: 10, input tokens: 113115, output tokens: 11027, tool calls: 28 (triage 9), wall time: 44.8s.
