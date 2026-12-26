# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Claims volume loaded for 2026-12-18 fell to 0.58 of the 14-day median: the claims-loader parsed only 200 of 2219 Corvane claims, the mart was built from that load, and the claims_vs_14d_median DQ check failed at 04:10Z, firing the alert at 04:15Z. |
| **Why** | The 22:20Z deploy of the rebuilt claims-loader base image pulled edi-reader 3.0.0 (requirements.txt only pins 'edi-reader>=2.9' and loader/main.py calls edi_reader.parse(payload) without strict=False). In 3.0.0 strict mode is the default, so the parser skipped every Corvane segment group carrying the payer-specific REF*G9 qualifier and dropped those claims while the job still reported success. |
| **What to change** | Code change: Restore the 2.x parsing behaviour in claims-loader by passing strict=False to edi_reader.parse() and pinning edi-reader to the 2.x line, then re-run load_claims for 2026-12-18 and rebuild the mart before the 10:00Z remittance run. **(PROPOSED, NOT APPLIED)** |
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

Restore the 2.x parsing behaviour in claims-loader by passing strict=False to edi_reader.parse() and pinning edi-reader to the 2.x line, then re-run load_claims for 2026-12-18 and rebuild the mart before the 10:00Z remittance run. [E12] [E11] [E16]

Why this fixes it: The 22:20Z deploy of image sha256:91c0 resolved edi-reader 3.0.0 because requirements.txt only says 'edi-reader>=2.9'; 3.0.0 makes strict mode the default and drops segment groups with the payer-specific REF*G9 qualifier, so 2019 of 2219 Corvane claims were silently discarded while the job reported success. Passing strict=False restores the exact 2.x behaviour the loader was written against (the vendor notice names this as the supported switch), and pinning the dependency keeps a future base-image rebuild from re-introducing 3.0.0 before the loader is adapted. The data already written for 2026-12-18 is repaired by repeating the load, which replaces the day.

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
+edi-reader>=2.9,<3.0
 pyyaml==6.0.2
````

- `loader/main.py`: edi-reader 3.0.0 defaults to strict mode and drops Corvane segment groups carrying REF*G9; strict=False restores the 2.x behaviour the loader was written against, as the vendor notice instructs.
- `requirements.txt`: The unpinned lower bound let the weekly base-image rebuild pull 3.0.0 with no source change; capping below 3.0 keeps the rebuild from re-introducing the breaking default until the loader is adapted to strict mode.

Confirm first:

- [ ] Confirm the 2026-12-18 Corvane file corvane_2026-12-18.837 is still available to the loader (the inbox listing returned no objects, so confirm the source path the loader reads from).
- [ ] Confirm with the remittance app owners whether the 2026-12-18 day has already been consumed at 10:00Z.

### Steps for the engineer

1. Review the two edits: strict=False in loader/main.py and the edi-reader<3.0 cap in requirements.txt.
2. Rebuild the claims-loader image and deploy it to cloudrun/claims-loader, confirming the new image resolves edi-reader 2.x (or 3.x with strict=False honoured).
3. Before the 10:00Z remittance run, re-run the claims_daily load_claims task for service_date 2026-12-18 (the load replaces the day, so a repeat is safe per INC-51); confirm the log line reports 2219 claims in trailer and 2219 parsed for corvane_2026-12-18.837 with no REF*G9 drop warnings.
4. Re-run build_claims_mart for 2026-12-18, then dq_claims; confirm claims_vs_14d_median passes.
5. Verify raw.claims and mart.claims_daily for 2026-12-18 Corvane show approx. 2219 claims and approx. $490k, matching prior days, before the remittance run consumes the day.
6. Notify the remittance app owners that the 2026-12-18 day was corrected and confirm they have not already consumed the 200-claim version.

### Impact of the change

Corvane claims for 2026-12-18 return to approx. 2219 claims (approx. $490k) in raw.claims and mart.claims_daily, and the 10:00Z remittance run sees a complete day. Without the change, approx. 2019 claims stay missing from the tier-1 mart and the remittance app pays out on an incomplete day.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-running load_claims for 2026-12-18 does not fully replace the day and leaves the 200 partial rows alongside the 2219 correct ones, double-counting Corvane. | low | INC-51 records that the load replaces the day; verify the Corvane row count for 2026-12-18 is 2219 (not 2419) immediately after the re-run before rebuilding the mart. |
| The remittance run at 10:00Z consumes the incomplete day before the repair completes. | medium | Treat the re-run as time-critical and coordinate with the remittance owners; if the repair cannot finish before 10:00Z, ask them to hold or re-run remittance for 2026-12-18 after the corrected mart is built. |
| strict=False also accepts other non-standard qualifiers that were previously rejected, changing parsing behaviour for other payers. | low | This is the documented 2.x behaviour the loader ran with until the 22:20Z deploy; compare Aldine and Mutua counts for 2026-12-18 against prior days after the re-run. |
| The edi-reader<3.0 cap blocks future security patches in 3.x. | low | Track the follow-up to adapt the loader to strict mode and lift the cap deliberately. |

### How to validate it

| Check | Expected |
|---|---|
| claims-loader log for the re-run of corvane_2026-12-18.837 | 2219 claims in trailer; parsed 2219, and zero 'unknown qualifier REF*G9 (strict mode); claim dropped' warnings |
| SELECT service_date, payer, claims_loaded, billed_amount FROM raw.claims WHERE service_date = '2026-12-18' | Corvane row shows approx. 2219 claims and approx. $490k, in line with 2026-12-17 (2221 / 487984.41) |
| dq_claims task for the 2026-12-19 run | claims_vs_14d_median passes; claims_ratio_to_median back near 1.0 instead of 0.58 |
| mart.claims_daily for 2026-12-18 Corvane | claim count and amount match raw.claims for the day |

### Rollback

Revert the two edits (remove strict=False, restore 'edi-reader>=2.9'), rebuild and redeploy the previous image sha256:4f7a, and re-run load_claims for 2026-12-18 to restore the prior state.

Roll back when: The re-run parses fewer than 2219 Corvane claims, or Aldine/Mutua counts for 2026-12-18 diverge from prior days after the change.

### Alternatives not chosen

- Only re-run load_claims on the current image without a code change: The image still runs edi-reader 3.0.0 in strict mode, so the re-run would drop the same 2019 claims again.
- Roll back the claims-loader deploy to image sha256:4f7a: It would restore parsing, but the weekly rebuild would re-pull edi-reader 3.0.0 on the next build; the pin plus strict=False fixes the cause and keeps the security patches.
- Raise or suppress the claims_vs_14d_median DQ threshold: The check correctly detected missing data; relaxing it would hide the loss rather than repair it.

### Later

- Code change: Add a loader test using the corvane_2026-12-18.837 payload (or a minimal REF*G9 fixture) asserting 2219 claims are parsed, so a future edi-reader upgrade that drops them fails in CI.
- Code change: Make the loader fail (or alert) when parsed claims are materially below doc.trailer_count, so a silent partial parse cannot report success again.
- Configuration change: Pin all claims-loader dependencies to exact versions and add a dependency-upgrade check so weekly base-image rebuilds cannot change library majors unnoticed.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 490; recommendation.steps[4]: 490; recommendation.risks[0].mitigation: 2419; recommendation.validation[1].expected: 490

## Root cause
The 22:20Z deploy of the rebuilt claims-loader base image pulled edi-reader 3.0.0 (requirements.txt only pins 'edi-reader>=2.9' and loader/main.py calls edi_reader.parse(payload) without strict=False). In 3.0.0 strict mode is the default, so the parser skipped every Corvane segment group carrying the payer-specific REF*G9 qualifier and dropped those claims while the job still reported success. [E7] [E12] [E16]

**Trigger:** deploy of claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z (weekly base-image rebuild, no source change)

**Failure observed directly:** [E11] [E11] [E11]

## Detection
Tier-1 mart.claims_daily is missing approx. 2019 Corvane claims for 2026-12-18, the DQ check failed and was not made good, and the incomplete day is already published to the downstream remittance app; the condition is still present at the investigation clock. [E1] [E6] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ ratio is still 0.58 at 07:11Z, raw.claims for 2026-12-18 still holds only 200 Corvane claims, and the mart was built from that incomplete load with no re-run or correction. [E4] [E19] [E20]

## Impact
raw.claims and mart.claims_daily for 2026-12-18 contain only 200 Corvane claims ($42,626.66) instead of approx. 2219 (approx. $490k on prior days), so approx. 2019 claims are missing from the tier-1 mart; the 10:00Z remittance run would consume the incomplete day unless the load is redone. [E19] [E19] [E1]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: Tier-1 mart.claims_daily is wrong and past its 05:00Z SLA with approx. 2019 Corvane claims (approx. $450k billed) missing for 2026-12-18, and the tier-1 downstream app/remittance consumes it at 10:00Z; the impact is ongoing and not self-healed. [E3] [E3] [E19]

## Causal chain
1. Weekly base-image rebuild of claims-loader is deployed (image sha256:91c0, previous sha256:4f7a); requirements.txt only pins edi-reader>=2.9, so the new image resolves edi-reader 3.0.0. (2026-12-18T22:20:00Z) [E7] [E16]
2. edi-reader 3.0.0 makes strict mode the default and skips segment groups with non-standard qualifiers such as payer-specific REF*G9; loader/main.py calls edi_reader.parse(payload) with no strict argument. (2026-12-16T09:00:00Z) [E12] [E21]
3. The 03:26Z run starts on edi-reader 3.0.0; corvane_2026-12-18.837 arrives with 2219 claims in the trailer but only 200 are parsed, with 40 'unknown qualifier REF*G9 (strict mode); claim dropped' warnings, and the job logs success. (2026-12-19T03:30:00Z) [E11] [E11] [E11]
4. raw.claims for 2026-12-18 is written with only 200 Corvane claims ($42,626.66) versus approx. 2221 on prior days. (2026-12-19T03:33:00Z) [E19] [E19]
5. build_claims_mart succeeds on the incomplete day, then dq_claims fails the claims_vs_14d_median check (ratio 0.58 < 0.85) and the alert fires. (2026-12-19T04:10:00Z) [E20] [E6] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88: edi-reader 3.0.0 released, strict mode now default, payer-specific REF*G9 groups skipped unless strict=False. | E12 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 deployed (weekly base-image rebuild, no source change). | E7 |
| 2026-12-19T03:26:00Z | claims-loader starts on edi-reader 3.0.0, image sha256:91c0. | E11 |
| 2026-12-19T03:30:00Z | corvane_2026-12-18.837 received with 2219 claims in trailer; only 200 parsed. | E11 |
| 2026-12-19T03:30:01Z | 40 warnings: REF*G9 segment groups skipped in strict mode, claims dropped. | E11 |
| 2026-12-19T03:33:00Z | raw.claims written for 2026-12-18 with 200 Corvane claims; loader reports success. | E19 |
| 2026-12-19T04:10:00Z | dq_claims task fails the claims_vs_14d_median check. | E6 |
| 2026-12-19T04:15:00Z | Alert CLM-1219-0415 fires with observed ratio 0.58. | E1 |

## Hypotheses considered
- **REFUTED**: Corvane changed the structure of its remittance EDI file (new REF*G9 qualifier), so our parser dropped those claims.. Corvane files parsed 100% (2210-2314 claims) on 12-13..12-17 with the same reader, so REF*G9 is a pre-existing payer-specific qualifier that edi-reader 2.x accepted; the drop began only with the 3.0.0 run. [E17] [E12]
- **SUPPORTED**: The 22:20Z claims-loader deploy of the rebuilt base image pulled edi-reader 3.0.0, whose default strict mode silently skipped REF*G9 segment groups and dropped Corvane claims.. The first run on image sha256:91c0 logs edi-reader 3.0.0, 40 REF*G9 strict-mode drop warnings, 200 of 2219 Corvane claims parsed, and raw.claims shows 200 rows for 2026-12-18 versus approx. 2221 on prior days. [E11] [E11] [E19]
- **REFUTED**: Corvane's late file delivery (status page 19:00-19:50Z) left the 2026-12-18 load incomplete.. The status page says files were delivered complete by 01:10Z and the loader received corvane_2026-12-18.837 with 2219 claims in the trailer at 03:30Z; the loss happened inside our parser. [E8] [E11]
- **REFUTED**: False alarm: the low ratio is a monitoring artefact or expected behaviour and the mart is complete.. raw.claims holds 200 Corvane claims for 2026-12-18 versus approx. 2221 on prior days, build_claims_mart succeeded on that data, and the ratio is still 0.58 at 07:11Z. [E19] [E4]

## Confidence and gaps
The mechanism is confirmed end to end: deploy of sha256:91c0, first run logging edi-reader 3.0.0, 40 REF*G9 strict-mode drop warnings, 200 of 2219 Corvane claims parsed, raw.claims row counts, the vendor notice describing the exact breaking change, and the unpinned requirement plus parse() call in our code.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 490; severity_rationale: 450; hypotheses_considered[0]: 100

Playbooks used: schema_contract, application_code_defect, api_dependency, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 0.58
  > Far fewer claims than usual were loaded for 2026-12-18.
  > The payer remittance run starts at 10:00Z.
  > "fired_at": "2026-12-19T04:15:00Z"
- **E3** (get_topology {'component': 'bq/mart.claims_daily', 'depth': 3})
  > SLA: complete by 05:00Z, before the 10:00Z remittance run
  > - app/remittance (tier 1, application)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/claims_ratio_to_median', 'resource': 'bq/mart.claims_daily', 'start': '2026-12-18T22:15:00Z'})
  > last=0.58 at 2026-12-19T07:11:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-19T00:15:00Z', 'limit': 25})
  > composer/claims_daily ERROR: DQ check claims_vs_14d_median FAILED
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-18T16:15:00Z', 'limit': 12})
  > error=DQ check claims_vs_14d_median FAILED
- **E7** (list_changes {'start': '2026-12-17T16:15:00Z'})
  > Deployed claims-loader image sha256:91c0
  > 2026-12-18T22:20:00Z [deploy] cloudrun/claims-loader by ci-deployer: Deployed claims-loader image sha256:91c0
- **E8** (get_service_health {'start': '2026-12-18T04:15:00Z'})
  > All files for 2026-12-18 were delivered complete by 01:10Z.
- **E11** (search_logs {'component': 'claims-loader', 'start': '2026-12-18T20:00:00Z', 'order': 'oldest', 'limit': 30})
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > File corvane_2026-12-18.837 received: 2219 claims in trailer; parsed 200
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
- **E12** (search_tickets {'query': 'Corvane REF G9 remittance format change', 'limit': 10})
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them. Pass strict=False to parse() to keep the 2.x behaviour.
  > Breaking: strict mode is now the default.
  > [NOTE-88] (vendor_notice, open, created 2026-12-16T09:00:00Z) edi-reader 3.0.0 released
  > Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning
  > 2.x accepted them
- **E16** (repo_grep {'pattern': 'edi-reader|edi_reader|strict'})
  > HEAD:requirements.txt:4:edi-reader\>=2.9
- **E17** (search_logs {'contains': 'File corvane', 'start': '2026-12-14T00:00:00Z', 'end': '2026-12-19T03:00:00Z', 'order': 'oldest', 'limit': 20})
  > File corvane_2026-12-17.837 received: 2221 claims in trailer; parsed 2221
- **E19** (query_warehouse {'sql': "SELECT service_date, payer, claims_loaded, billed_amount, loaded_at FROM raw.claims WHERE service_date >= '2026-12-14' ORDER BY service_date, payer"})
  > 2026-12-18 | Corvane | 200 | 42626.66 | 2026-12-19 03:33:00+00:00
  > 2026-12-17 | Corvane | 2221 | 487984.41 | 2026-12-18 03:33:00+00:00
- **E20** (list_pipeline_runs {'dag_id': 'claims_daily', 'start': '2026-12-19T03:00:00Z', 'limit': 20})
  > claims_daily.build_claims_mart success: 1
- **E21** (repo_read_file {'path': 'loader/main.py'})
  > doc = edi_reader.parse(payload)

## Usage
LLM calls: 10, input tokens: 113193, output tokens: 12769, tool calls: 27 (triage 9), wall time: 51.6s.
