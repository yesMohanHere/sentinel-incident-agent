# Approval package: claims volume vs 14-day median

*Alert CLM-1219-0415 fired 2026-12-19T04:15:00Z; investigated at 2026-12-19T08:00:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The claims volume DQ check for 2026-12-18 failed: mart.claims_daily loaded only 0.58 of the 14-day median (threshold 0.85), driven by Corvane claims dropping from ~2200/day to 200 while Aldine and Mutua were normal. |
| **Why** | The claims-loader's requirements.txt pins edi-reader>=2.9 (unpinned upper bound); the weekly base-image rebuild at 22:00Z on 2026-12-18 pulled edi-reader 3.0.0, whose strict mode is now the default and skips segment groups with payer-specific qualifiers such as REF*G9. The 03:26Z load therefore dropped 40 Corvane claims groups (approx. 2000 claims) for 2026-12-18. |
| **What to change** | Code change: Pin edi-reader to the 2.x line in requirements.txt (edi-reader>=2.9,<3) so the weekly base-image rebuild stops pulling 3.0.0, whose default strict mode drops Corvane's REF*G9 segment groups; then rebuild the image and re-run the 2026-12-18 load and mart. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/claims-loader` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/claims-loader` |
| **Confidence** | high (0.86) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Pin edi-reader to the 2.x line in requirements.txt (edi-reader>=2.9,<3) so the weekly base-image rebuild stops pulling 3.0.0, whose default strict mode drops Corvane's REF*G9 segment groups; then rebuild the image and re-run the 2026-12-18 load and mart. [E13] [E16] [E18]

Why this fixes it: The loss is caused by the unpinned upper bound resolving to edi-reader 3.0.0, which makes strict mode the default and skips payer-specific REF*G9 groups. Restoring the 2.x behaviour at the dependency level removes the cause for every future rebuild, not just this image; the vendor notice states 2.x accepted these groups, and the loader code itself needs no change. The already-damaged day is repaired by repeating the load, which replaces the day (per INC-51), and rebuilding the mart.

Component: `cloudrun/claims-loader` (owner: claims-data). Urgency: today.

Proposed patch (proposed, not applied):

````diff
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,5 +1,5 @@
 # claims-loader dependencies
 google-cloud-bigquery==3.27.0
 google-cloud-storage==2.19.0
-edi-reader>=2.9
+edi-reader>=2.9,<3
 pyyaml==6.0.2
````

- `requirements.txt`: Cap the dependency below 3.0.0 so the weekly base-image rebuild cannot pull the strict-mode release that drops REF*G9 segment groups.

Confirm first:

- [ ] Confirm the vendor notice NOTE-88 is the only breaking change in edi-reader 3.0.0 that affects the loader, so staying on 2.x is acceptable.
- [ ] Confirm the 10:00Z remittance run's status and whether it already consumed the short Corvane data.

### Steps for the engineer

1. Confirm with the vendor notice (NOTE-88) that 2.x is the intended behaviour for Corvane REF*G9, and that no other change in 3.0.0 is required by the loader.
2. Merge the requirements.txt change and let the base image rebuild (or trigger a rebuild) so the new image resolves edi-reader 2.x; check the build log shows a 2.x version.
3. Deploy the rebuilt claims-loader image to cloudrun/claims-loader.
4. Re-run the claims_daily load for service date 2026-12-18 (load_claims replaces the day, so a repeat is safe per INC-51); confirm the log shows no 'skipped segment group ... REF*G9' warnings and that the trailer count matches parsed claims.
5. Re-run build_claims_mart for 2026-12-18, then re-run dq_claims and confirm claims_vs_14d_median passes (>= 0.85).
6. Check whether the 10:00Z remittance run already consumed the short Corvane data; if so, have the remittance owner decide whether to re-run it for 2026-12-18.

### Impact of the change

Corvane claims for 2026-12-18 return to ~2200 claims (~490k billed) instead of 200, the mart and DQ check recover, and future weekly rebuilds stop dropping REF*G9 claims. Without acting, every rebuild keeps the strict-mode reader and the 2026-12-18 shortfall stays in raw.claims and the mart.

Components touched: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The rebuilt image still resolves to 3.0.0 if a lock file or cached layer overrides requirements.txt. | low | Check the build log and the startup log line for the edi-reader version before deploying. |
| Re-running load_claims for 2026-12-18 could duplicate rows if the load appends rather than replaces. | low | INC-51 records that load_claims replaces the day; verify raw.claims row count for 2026-12-18 Corvane is ~2200, not ~2400, after the re-run. |
| The 10:00Z remittance run may already have used the incomplete Corvane data. | medium | Check the remittance run's input timestamp; if it read the short mart, escalate to the remittance owner for a re-run decision. |

### How to validate it

| Check | Expected |
|---|---|
| Build log / startup log line for the new claims-loader image | edi-reader 2.x reported, not 3.0.0 |
| Re-run load_claims for 2026-12-18 and query raw.claims for that service_date and payer Corvane | claims_loaded ~2200 (within the 2210-2314 range of prior days), billed_amount ~480k-500k, and no REF*G9 skip warnings in the log |
| Re-run dq_claims and read ops.dq_results for claims_vs_14d_median | status PASS with observed ratio >= 0.85 |
| Query raw.claims row count for 2026-12-18 Corvane after the re-run | one row per payer for the day, no duplicated load |

### Rollback

Revert the requirements.txt change and redeploy the previous claims-loader image sha256:4f7a (the pre-rebuild image), which ran edi-reader 2.x.

Roll back when: The rebuilt image fails to start, reports an edi-reader version other than 2.x, or the re-run load produces fewer Corvane claims than the 200 already loaded.

### Alternatives not chosen

- Pass strict=False to edi_reader.parse() in loader/main.py: It also restores 2.x behaviour, but it changes application code and depends on a 3.0.0 API; pinning the dependency is the smaller change and matches the version known to work.
- Only re-run the 2026-12-18 load without changing requirements.txt: The next weekly rebuild would pull 3.0.0 again and drop the same claims, so the root cause would remain.

### Later

- Code change: Add a loader test with a Corvane 837 payload containing a REF*G9 segment group, asserting all claims are parsed, so a future edi-reader upgrade that drops them fails in CI.
- Configuration change: Pin all claims-loader dependencies to exact versions (or add a lock file) so the weekly base-image rebuild cannot silently change library behaviour.
- Code change: Log the dropped-claim count at ERROR and fail the load when the parsed claim count is below the file trailer count, so a partial load cannot reach the mart unnoticed.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 2200; recommendation.impact: 490; recommendation.risks[1].mitigation: 2200; recommendation.risks[1].mitigation: 2400; recommendation.validation[1].expected: 2200

## Root cause
The claims-loader's requirements.txt pins edi-reader>=2.9 (unpinned upper bound); the weekly base-image rebuild at 22:00Z on 2026-12-18 pulled edi-reader 3.0.0, whose strict mode is now the default and skips segment groups with payer-specific qualifiers such as REF*G9. The 03:26Z load therefore dropped 40 Corvane claims groups (approx. 2000 claims) for 2026-12-18. [E13] [E7] [E18]

**Trigger:** Weekly base-image rebuild and deploy of claims-loader image sha256:91c0 at 2026-12-18T22:20:00Z, which resolved the unpinned edi-reader>=2.9 to 3.0.0

**Failure observed directly:** [E18] [E18] [E16]

## Detection
A real data loss occurred: the claims-loader dropped Corvane claims for 2026-12-18 because the newly pulled edi-reader 3.0.0 defaults to strict mode and skips the payer-specific REF*G9 segment group. The shortfall is still present in raw.claims and the mart, the DQ task failed, and nobody has acted. [E18] [E13] [E22]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-18 Corvane claims are still short in raw.claims (200 loaded vs ~2200 on prior days), the DQ check is still failing at 0.58, and no re-load has been run, so the mart and the 10:00Z remittance run are still exposed. [E22] [E4] [E23]

## Impact
Corvane claims for service date 2026-12-18 are under-loaded by approx. 2000 claims (200 loaded vs 2210-2314 on prior days, approx. 445k billed amount missing), so mart.claims_daily and the 10:00Z remittance run would use incomplete Corvane data unless the day is re-loaded. Aldine and Mutua are unaffected. [E22] [E22] [E13]

Affected components: `cloudrun/claims-loader`, `bq/raw.claims`, `composer/claims_daily`, `bq/mart.claims_daily`, `app/remittance`

Severity rationale: Tier-1 mart.claims_daily is incomplete for 2026-12-18 (Corvane ~91% of its claims missing), the 05:00Z completeness SLA is breached, and the tier-1 app/remittance consumer runs at 10:00Z on this data; no evidence yet of external/customer impact beyond the internal remittance run. [E3] [E1] [E22]

## Causal chain
1. requirements.txt allows any edi-reader >= 2.9, so the weekly base-image rebuild pulled edi-reader 3.0.0, which makes strict mode the default and skips payer-specific REF*G9 segment groups. (2026-12-18T22:00:00Z) [E16] [E13]
2. The rebuilt image sha256:91c0 was deployed to cloudrun/claims-loader. (2026-12-18T22:20:00Z) [E7]
3. The 03:00Z claims_daily load ran with edi-reader 3.0.0 and dropped 40 Corvane claim groups on the unknown REF*G9 qualifier. (2026-12-19T03:26:00Z) [E18] [E18]
4. raw.claims for 2026-12-18 received only 200 Corvane claims instead of ~2200, and the mart was built from that. (2026-12-19T03:33:00Z) [E22] [E21]
5. The dq_claims check failed at ratio 0.58 and the alert fired. (2026-12-19T04:11:00Z) [E23] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-16T09:00:00Z | Vendor notice NOTE-88 announces edi-reader 3.0.0 with strict mode default, skipping payer-specific REF*G9. | E13 |
| 2026-12-18T22:00:00Z | Weekly base-image rebuild of claims-loader (no source change) builds image sha256:91c0. | E7 |
| 2026-12-18T22:20:00Z | claims-loader image sha256:91c0 deployed. | E7 |
| 2026-12-19T03:26:00Z | claims-loader starts with edi-reader 3.0.0. | E18 |
| 2026-12-19T03:30:01Z | First of 40 warnings: REF*G9 segment group skipped in strict mode, claim dropped. | E18 |
| 2026-12-19T03:33:00Z | raw.claims loaded for 2026-12-18 with only 200 Corvane claims. | E22 |
| 2026-12-19T04:10:00Z | dq_claims task fails on claims_vs_14d_median. | E6 |
| 2026-12-19T04:15:00Z | Alert CLM-1219-0415 fires with observed value 0.58. | E1 |

## Hypotheses considered
- **SUPPORTED**: The payer changed the EDI file structure (new REF*G9 qualifier) and our strict-mode reader dropped the claims.. The loader logs show REF*G9 skipped in strict mode and the vendor notice confirms 3.0.0 makes strict mode default and skips payer-specific REF*G9; only Corvane claims are short. [E18] [E13] [E22]
- **SUPPORTED**: The weekly base-image rebuild/deploy of claims-loader changed parsing behaviour and caused the drops.. The rebuild pulled edi-reader 3.0.0 (unpinned >=2.9) and the 03:26Z run logged edi-reader 3.0.0 with strict-mode drops; the deploy is the trigger. [E7] [E18] [E16]
- **REFUTED**: The Corvane file gateway late delivery left the 2026-12-18 file incomplete.. The status page says all files for 2026-12-18 were delivered complete by 01:10Z, and the loader logged explicit strict-mode drops rather than a truncated file. [E8] [E18]
- **REFUTED**: The DQ failure is a monitoring artefact and the mart is complete (false alarm).. raw.claims shows Corvane at 200 claims for 2026-12-18 vs 2210-2314 on prior days, so the shortfall is real. [E22] [E22]

## Confidence and gaps
The vendor notice, loader logs, unpinned dependency, deploy timing and warehouse counts all line up: edi-reader 3.0.0 strict mode dropped REF*G9 Corvane claims. Minor gaps: the exact dropped-claim count is masked in logs and the mart table was not directly queryable.

Missing evidence:
- Exact number of dropped Corvane claims (masked in the summary log line) and the mart.claims_daily row values (table not present in the query catalog).

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 2200; impact: 2000; impact: 445; root_cause.summary: 2000; causal_chain[3]: 2200

Playbooks used: schema_contract, application_code_defect, api_dependency, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "observed_value": 0.58
  > The payer remittance run starts at 10:00Z.
  > "fired_at": "2026-12-19T04:15:00Z"
- **E3** (get_topology {'component': 'bq/mart.claims_daily', 'depth': 3})
  > SLA: complete by 05:00Z, before the 10:00Z remittance run
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/claims_ratio_to_median', 'resource': 'bq/mart.claims_daily', 'start': '2026-12-18T22:15:00Z'})
  > last=0.58 at 2026-12-19T07:11:00Z
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-18T16:15:00Z', 'limit': 12})
  > task_id=dq_claims | run_id=scheduled__2026-12-19T04:00:00Z | try_number=1 | state=failed
- **E7** (list_changes {'start': '2026-12-17T16:15:00Z'})
  > Weekly base-image rebuild of claims-loader (no source change since 2026-12-02)
  > Deployed claims-loader image sha256:91c0
- **E8** (get_service_health {'start': '2026-12-18T04:15:00Z'})
  > All files for 2026-12-18 were delivered complete by 01:10Z.
- **E13** (search_tickets {'query': 'Corvane EDI REF G9 remittance format change', 'limit': 10})
  > Breaking: strict mode is now the default. Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
  > the load replaces the day, so a repeat is safe
  > [NOTE-88] (vendor_notice, open, created 2026-12-16T09:00:00Z) edi-reader 3.0.0 released
  > Segment groups with qualifiers outside the base standard (for example payer-specific REF*G9) are skipped with a warning; 2.x accepted them.
- **E16** (repo_grep {'pattern': 'edi.reader|requirements|pip install'})
  > HEAD:requirements.txt:4:edi-reader\>=2.9
- **E18** (search_logs {'contains': 'claims dropped|edi-reader|claims-loader', 'start': '2026-12-18T20:00:00Z', 'limit': 15, 'order': 'oldest'})
  > edi-reader: skipped segment group with unknown qualifier REF*G9 (strict mode); claim dropped
  > Starting claims-loader; edi-reader 3.0.0, image claims-loader@sha256:91c0
- **E21** (list_pipeline_runs {'dag_id': 'claims_daily', 'start': '2026-12-19T00:00:00Z', 'limit': 20})
  > task_id=build_claims_mart | run_id=scheduled__2026-12-19T04:00:00Z | try_number=1 | state=success
- **E22** (query_warehouse {'sql': 'SELECT CAST(service_date AS VARCHAR) AS d, payer, claims_loaded, billed_amount, CAST(loaded_at AS VARCHAR) AS loaded_at FROM raw.claims ORDER BY service_date DESC, payer LIMIT 20'})
  > 2026-12-18 | Corvane | 200 | 42626.66 | 2026-12-19 03:33:00+00
  > 2026-12-17 | Corvane | 2221 | 487984.41 | 2026-12-18 03:33:00+00
- **E23** (query_warehouse {'sql': 'SELECT CAST(run_ts AS VARCHAR) AS run_ts, check_name, status, observed, expected FROM ops.dq_results ORDER BY run_ts DESC LIMIT 10'})
  > 2026-12-19 04:11:00+00 | claims_vs_14d_median | FAIL | 0.58 | \>= 0.85

## Usage
LLM calls: 9, input tokens: 93026, output tokens: 10729, tool calls: 29 (triage 9), wall time: 45.7s.
