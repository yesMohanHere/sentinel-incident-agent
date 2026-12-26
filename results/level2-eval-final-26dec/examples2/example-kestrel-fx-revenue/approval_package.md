# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Daily USD revenue for 2026-12-15 in finance.revenue_daily is ~4313x its 28-day median (358,080,191.62 vs median 83,025.52), the DQ check revenue_total_vs_28d_median fails on all 3 tries and the finance_daily run scheduled 2026-12-16T02:00Z failed; the ratio metric has been anomalous since 02:15Z. |
| **Why** | The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z on 2026-12-15) changed the request to base=USD, and v2 returns rates as units of each symbol per 1 USD, the inverse of the rate_to_usd (USD per 1 unit of local currency) that ref.fx_rates and sql/revenue_daily.sql assume. The job stored the inverted rates unchanged, so revenue_daily multiplied local amounts by the inverse rate and inflated 2026-12-15 USD revenue ~4300x. |
| **What to change** | Code change: In jobs/fx_sync/main.py, keep the OpenFX v2 endpoint but invert the returned rates (rate_to_usd = 1 / rate) before writing ref.fx_rates; then correct the four 2026-12-15 rows in ref.fx_rates in place and re-run the failed finance_daily build so finance.revenue_daily is rebuilt from source. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

In jobs/fx_sync/main.py, keep the OpenFX v2 endpoint but invert the returned rates (rate_to_usd = 1 / rate) before writing ref.fx_rates; then correct the four 2026-12-15 rows in ref.fx_rates in place and re-run the failed finance_daily build so finance.revenue_daily is rebuilt from source. [E18] [E15] [E12]

Why this fixes it: The v2 migration is required (v1 sunset 2027-01-31), so the change is kept and its mistake corrected: v2 returns units of each symbol per 1 USD, the reciprocal of the rate_to_usd that ref.fx_rates and sql/revenue_daily.sql assume. Inverting at the point of ingest restores the contract the SQL depends on, so the next fx_sync run writes correct rates and the rebuild of finance.revenue_daily produces correct USD revenue instead of the ~4300x inflated total.

Component: `cloudrun/fx-rates-sync` (owner: fin-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/jobs/fx_sync/main.py
+++ b/jobs/fx_sync/main.py
@@ -18,8 +18,8 @@
     resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=cfg["timeout_s"])
     resp.raise_for_status()
     payload = resp.json()
-    # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
-    return {ccy: float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
+    # OpenFX v2 returns units of each currency per 1 USD, so rate_to_usd = 1 / rate.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: v2 quotes the reciprocal of rate_to_usd; invert on ingest so ref.fx_rates keeps its USD-per-1-local-unit meaning. USD becomes 1/1.0 = 1.0, unchanged. The URL stays base=USD and config/fx_sync.yaml stays on v2.

Confirm first:

- [ ] Confirm ref.fx_rates has exactly 4 rows for rate_date 2026-12-15 and no duplicates before the UPDATE.
- [ ] Confirm the new fx-sync image is deployed before the next fx_sync run (~00:31Z on 2026-12-17).
- [ ] Confirm no other consumer of ref.fx_rates needs a separate rebuild beyond finance.revenue_daily.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py and confirm config/fx_sync.yaml still has api_version: v2 (the migration is kept, only the inversion is fixed).
2. Build and deploy the new fx-sync image to cloudrun/fx-rates-sync before the next fx_sync run (around 00:31Z on 2026-12-17), otherwise the 2026-12-16 rates will be written inverted too.
3. Do NOT re-run fx_sync to repair 2026-12-15: it appends rows with insert_rows_json and derives rate_date from utcnow()-1d, so a re-run would add a second set of 2026-12-15 rows and double-count revenue in the revenue_daily join.
4. Check the damaged rows: SELECT * FROM ref.fx_rates WHERE rate_date = '2026-12-15' — expect exactly 4 rows (EUR 0.92472, GBP 0.78788, INR 84.38819, USD 1.0) and no duplicates.
5. Correct them in place: UPDATE ref.fx_rates SET rate_to_usd = 1.0 / rate_to_usd WHERE rate_date = '2026-12-15' AND currency IN ('INR','EUR','GBP') — expect INR ~0.011850, EUR ~1.081409, GBP ~1.269229, USD stays 1.0, in line with 2026-12-14 (0.01184 / 1.084907 / 1.268406).
6. Re-run the failed finance_daily run (scheduled__2026-12-16T02:00:00Z): build_revenue then dq_revenue. sql/revenue_daily.sql is CREATE OR REPLACE TABLE over raw.orders joined to ref.fx_rates, so it rebuilds every order_date from source and is safe to repeat. Verify before the 06:00Z CFO email; if it cannot be verified in time, hold the email per runbook RB-11 and notify #fin-data-oncall.

### Impact of the change

After the fix, fx_sync writes rate_to_usd in the USD-per-1-local-unit convention that ref.fx_rates and sql/revenue_daily.sql expect, and the 2026-12-15 row of finance.revenue_daily is rebuilt to ~72k USD instead of 358,080,191.62. The finance dashboard and the 06:00Z CFO email then read correct revenue. Without acting, the inflated 2026-12-15 total stays live, the dq_revenue check keeps failing, and the next fx_sync run would invert 2026-12-16 as well.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The new image is not deployed before the next fx_sync run, so 2026-12-16 rates are written inverted as well and finance.revenue_daily is wrong again for that date. | medium | Deploy before the ~00:31Z run and check the fx-rates-sync log line 'rates: ...' for INR near 0.0118 rather than ~84. |
| Someone re-runs fx_sync to repair 2026-12-15, appending a second set of rows for that rate_date and double-counting revenue in the revenue_daily join. | medium | Repair by the in-place UPDATE in step 5 only; the pre-check in step 4 confirms exactly 4 rows for 2026-12-15 before and after. |
| The UPDATE is applied to the wrong partition or to USD, corrupting rates that are currently correct. | low | Filter on rate_date = '2026-12-15' AND currency IN ('INR','EUR','GBP'); USD stays 1.0 and earlier dates are untouched. |
| The rebuild is not finished and verified before the 06:00Z CFO email, so the dashboard and email serve the inflated 358,080,191.62 total. | medium | Hold the email per runbook RB-11 and notify #fin-data-oncall if the dq_revenue check has not passed by then. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT rate_to_usd FROM ref.fx_rates WHERE rate_date = '2026-12-15' ORDER BY currency | EUR ~1.081409, GBP ~1.269229, INR ~0.011850, USD 1.0; exactly 4 rows, no duplicates |
| SELECT order_date, currency, revenue_usd FROM finance.revenue_daily WHERE order_date = '2026-12-15' | INR revenue_usd ~50.2k and total ~72k USD, not 358,080,191.62 |
| dq_revenue task (CALL ops.run_dq('revenue_daily')) after the rebuild | revenue_total_vs_28d_median passes; ratio near 1, well below 3.0 |
| fx-rates-sync log line 'rates: ...' on the next run after deploy | INR near 0.0118 (not ~84), EUR near 1.08, GBP near 1.27, USD 1.0 |

### Rollback

Revert the one-line change in jobs/fx_sync/main.py and redeploy the previous image fx-sync:2026.12.15-1. The ref.fx_rates UPDATE can only be reversed to the inverted values, so the guard is the pre-check in step 4; if the rebuild is wrong, stop and escalate rather than shipping.

Roll back when: The rebuilt 2026-12-15 total in finance.revenue_daily is still outside the DQ band (ratio above 3.0 or below 0.33) after the corrected rates are in place, or the next fx_sync run logs rates that do not match the expected USD-per-local-unit values.

### Alternatives not chosen

- Revert commit 44475a7a33c2 and go back to OpenFX v1: v1 is retired on 2027-01-31, so the migration must happen anyway; keeping v2 and inverting the rate is the smaller change that keeps its purpose.
- Re-run fx_sync to overwrite the 2026-12-15 rates: fx_sync appends rows with insert_rows_json and derives rate_date from utcnow()-1d, so a re-run would add duplicate 2026-12-15 rows and double-count revenue in the revenue_daily join.
- Change sql/revenue_daily.sql to divide by the rate instead: That would break the documented rate_to_usd contract for every other consumer of ref.fx_rates and leave the bad rows in place; the defect is at ingest.

### Later

- Code change: Add a unit test for fetch_rates using the v2 payload (e.g. rates INR=84.38819) asserting rate_to_usd ~0.01185; the repository has no tests today.
- Code change: Make fx_sync idempotent (MERGE/upsert on rate_date, currency instead of insert_rows_json) and take rate_date as a parameter so a missed day can be backfilled without duplicating rows.
- Configuration change: Add a DQ check on ref.fx_rates for plausible rate_to_usd ranges (e.g. INR 0.005-0.05); fx_rates_complete only checks that currencies are present, which is why the inverted rates passed.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: jobs/fx_sync/main.py adds rows each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.rationale: 4300; recommendation.impact: 72; recommendation.steps[4]: 0.011850; recommendation.steps[4]: 1.081409; recommendation.steps[4]: 1.269229; recommendation.follow_ups[2].description: 0.005; recommendation.validation[0].expected: 1.081409; recommendation.validation[0].expected: 1.269229; recommendation.validation[0].expected: 0.011850; recommendation.validation[1].expected: 50.2; recommendation.validation[1].expected: 72

## Root cause
The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z on 2026-12-15) changed the request to base=USD, and v2 returns rates as units of each symbol per 1 USD, the inverse of the rate_to_usd (USD per 1 unit of local currency) that ref.fx_rates and sql/revenue_daily.sql assume. The job stored the inverted rates unchanged, so revenue_daily multiplied local amounts by the inverse rate and inflated 2026-12-15 USD revenue ~4300x. [E10] [E18] [E15]

**Trigger:** commit 44475a7a33c2 (CHG-203) merged 2026-12-15T14:52Z and deployed as fx-sync:2026.12.15-1 at 2026-12-15T15:40Z

**Failure observed directly:** [E12] [E12] [E13]

## Detection
Wrong USD revenue for 2026-12-15 is live in a tier-1 table, the DQ gate failed 3/3 and the DAG run failed, and nothing has corrected the data; a human must fix the FX ingest and rebuild before the 06:00Z CFO email. [E6] [E16] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The 2026-12-15 row in finance.revenue_daily is still built with inverted FX rates (total 358,080,191.62 USD vs ~72k on prior days), the DQ check is still failing at 03:45Z, and the 06:00Z CFO email and finance dashboard read this table directly. [E17] [E4] [E1]

## Impact
finance.revenue_daily for order_date 2026-12-15 reports approx. 358.08M USD instead of approx. 72k: INR revenue_usd is 358,055,631.94 (should be approx. 50.2k) and EUR/GBP are understated because their inverted rates are <1. The DQ check fails and the 02:00Z run failed; the finance dashboard and the 06:00Z CFO email will serve wrong revenue unless the FX row is corrected and the table rebuilt. Earlier dates are unaffected. [E16] [E16] [E17]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily holds wrong USD revenue for 2026-12-15 (approx. 358M instead of approx. 72k), its DQ check is failing past the 03:00Z SLA, and the error propagates to the tier-1 finance dashboard and the 06:00Z CFO daily email; impact is ongoing and uncorrected. [E3] [E17] [E3]

## Causal chain
1. Commit 44475a7a33c2 migrates fx-sync to OpenFX v2 and changes the request to base=USD, assuming the response shape and meaning are unchanged. (2026-12-15T14:52:00Z) [E10] [E10]
2. The new image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
3. The job calls the v2 endpoint and writes 4 rates for 2026-12-15 that are inverted relative to rate_to_usd (INR=84.38819 instead of approx. 0.0118). (2026-12-16T00:49:21Z) [E13] [E12]
4. finance_daily rebuilds finance.revenue_daily multiplying local amounts by the inverted rate_to_usd, producing INR revenue_usd of 358,055,631.94 and total 358,080,191.62. (2026-12-16T02:04:12Z) [E15] [E16]
5. The dq_revenue check fails 3/3 with ratio 4312.89 > 3.0 and the DQ alert fires at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v1 retirement and that v2 rates are quoted as units of each symbol per 1 unit of base currency. | E18 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 with base=USD. | E10 |
| 2026-12-15T15:40:00Z | fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 job-start latency begins (resolved 01:05Z); executions were not lost. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E13 |
| 2026-12-16T02:04:12Z | finance.revenue_daily is rebuilt for 2026-12-15 with inflated USD revenue. | E16 |
| 2026-12-16T02:10:08Z | dq_revenue fails on try 1/3 with ratio 4312.89 > 3.0. | E5 |
| 2026-12-16T03:20:00Z | DQ alert DQ-20261216-0320 fires; the ratio metric is still 4312.89 at 03:45Z. | E1 |

## Hypotheses considered
- **SUPPORTED**: Our fx-sync v2 migration (commit 44475a7a33c2) requested base=USD and stored the vendor's inverted rates as rate_to_usd, inflating 2026-12-15 USD revenue.. The deployed job logged the v2 base=USD request and wrote INR=84.38819 for 2026-12-15 (prior days 0.01184), and revenue_daily multiplies local amounts by that rate, reproducing the exact inflated total. [E13] [E12] [E16]
- **REFUTED**: The FX vendor changed the meaning of the rates field in v2 without notice (producer-side contract change).. Vendor notice VN-5, created 2026-11-20, explicitly documented the v2 rate direction; the change was announced and our migration assumed parsing could stay as is. [E18] [E10]
- **REFUTED**: The Cloud Run asia-south1 job-start latency event delayed fx-rates-sync and caused missing or stale FX rates for 2026-12-15.. The job ran at 00:49Z and completed successfully, writing all 4 rows for 2026-12-15; the provider stated executions were not lost. [E13] [E8]
- **REFUTED**: A genuine volume spike or bad raw.orders data inflated 2026-12-15 revenue.. Order counts and revenue_local for 2026-12-15 are in line with prior days (78 INR orders vs 75-77); only revenue_usd is inflated, and the FX rates are inverted. [E16] [E16]

## Confidence and gaps
The inverted 2026-12-15 rates are visible in ref.fx_rates, the v2 base=USD request is logged, the vendor notice documents the semantics, and revenue_daily's SQL reproduces the exact inflated total; the only unverified detail is the exact vendor payload, which is not needed for the conclusion.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.outcome: 72; impact: 358.08; impact: 72; impact: 50.2; severity_rationale: 358; severity_rationale: 72; root_cause.summary: 4300

Playbooks used: application_code_defect, schema_contract, gcp_service, data_quality_source

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
  > - looker/finance-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dag_id=finance_daily | task_id=dq_revenue | run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
  > Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Response shape is unchanged (rates keyed by currency)
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E13** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 30})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= '2026-12-13' ORDER BY order_date DESC, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7
- **E17** (query_warehouse {'sql': "SELECT order_date, SUM(revenue_usd) AS total_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-08' GROUP BY 1 ORDER BY 1 DESC", 'max_rows': 20})
  > 2026-12-15 | 358080191.62
  > 2026-12-14 | 71671.09
- **E18** (search_tickets {'query': 'OpenFX v2 rates base quote', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).

## Usage
LLM calls: 10, input tokens: 133587, output tokens: 17142, tool calls: 23 (triage 11), wall time: 71.9s.
