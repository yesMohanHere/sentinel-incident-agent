# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | APPROVED (revision 2) |
| **What broke** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is far outside its 28-day median (ratio 4312.89, total_usd 358,080,191.62 vs median 83,025.52); the DQ check revenue_total_vs_28d_median failed on all three attempts and the dq_revenue task ended failed. |
| **Why** | The fx-sync job was migrated to the OpenFX v2 endpoint (base=USD instead of quote=USD), but v2 returns rates as units of each currency per 1 USD, the inverse of v1. The job wrote those values unchanged into ref.fx_rates.rate_to_usd, so the 2026-12-15 rates are inverted (INR 84.38819 instead of ~0.0118) and revenue_daily's amount_local * rate_to_usd conversion produced a ~4300x inflated USD total. |
| **What to change** | Code change: Invert the OpenFX v2 rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency (1/rate), keeping the v2 migration; then correct the three inverted 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily for 2026-12-15. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**APPROVED.** An engineer may now make this change through the normal process. Sentinel does not apply it.

approve by Demo reviewer at 2026-12-26T06:03:15Z (reviewed content sha256 `8dcf958fc103bc8e`)

- Revision 1 (`demo`): returned for investigation by Demo reviewer: Were any other dates loaded with wrong rates?

## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Invert the OpenFX v2 rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency (1/rate), keeping the v2 migration; then correct the three inverted 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily for 2026-12-15. [E19] [E21] [E12]

Why this fixes it: The v2 endpoint returns units of each symbol per 1 USD, the inverse of v1, and the job writes that value unchanged as rate_to_usd, so every non-USD conversion in revenue_daily is wrong. Taking the reciprocal in fetch_rates restores the documented meaning of rate_to_usd while keeping the migration that v1's sunset requires. The bad rows already written are repaired separately: the stored 2026-12-15 rates are the vendor's close rates inverted, so they are corrected in place and the one affected date is rebuilt.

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
+    # OpenFX v2 returns units of each currency per 1 USD; rate_to_usd is USD per 1 unit of local currency.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: v2 quotes are the inverse of rate_to_usd; take the reciprocal. USD is 1.0 in both directions, so no special case is needed. config/fx_sync.yaml stays on api_version: v2 and the base=USD URL is unchanged.

Confirm first:

- [ ] Confirm the pre-check SELECT on ref.fx_rates for 2026-12-15 shows exactly INR 84.38819, EUR 0.92472, GBP 0.78788, USD 1.0 before running the UPDATE.
- [ ] Confirm sql/revenue_daily.sql and dags/finance_daily.py replace the rows for an order_date rather than appending, before re-running the build.
- [ ] Confirm no other date was loaded by the v2 image: the only v2 run in the logs wrote rate_date 2026-12-15, and whole-table scans found inverted rates only on that date.

### Steps for the engineer

1. Review the edit to jobs/fx_sync/main.py; confirm config/fx_sync.yaml still has api_version: v2 and the request URL still uses base=USD.
2. Release the corrected fx-sync image before the next scheduled run (the job writes utcnow - 1 day, so the next run writes rate_date 2026-12-16).
3. Check ref.fx_rates for 2026-12-15 before touching it: SELECT currency, rate_to_usd FROM ref.fx_rates WHERE rate_date='2026-12-15' must show INR 84.38819, EUR 0.92472, GBP 0.78788, USD 1.0. If it shows anything else, stop and escalate.
4. Correct the stored rates in place (do NOT re-run fx-sync for 2026-12-15: it fetches today's close and appends rows): UPDATE ref.fx_rates SET rate_to_usd = ROUND(1/rate_to_usd, 6) WHERE rate_date='2026-12-15' AND currency IN ('EUR','GBP','INR'). Expected INR ~0.011850, EUR ~1.081408, GBP ~1.269229, USD unchanged at 1.0. This update is not safe to repeat, so the check in the previous step is the guard.
5. Rebuild finance.revenue_daily for order_date 2026-12-15 only, after confirming in sql/revenue_daily.sql and dags/finance_daily.py that the build replaces that order_date's rows rather than appending; if it appends, replace the three 2026-12-15 non-USD rows instead of re-running blindly.
6. Re-run the DQ check (CALL ops.run_dq('revenue_daily') / the dq_revenue task) and confirm the ratio is back near 1.0 before the 06:00Z CFO email; per RB-11 hold the email and escalate to #fin-data-oncall if the check still fails.

### Impact of the change

After the release, fx-rates-sync writes correct rate_to_usd values for every future date, and the 2026-12-15 rows in ref.fx_rates and finance.revenue_daily return to the correct USD amounts (INR revenue_usd ~50.3k instead of 358,055,631.94; total ~83k instead of 358,080,191.62). The finance dashboard and the 06:00Z CFO email then report normal revenue. If nothing is done, the tier-1 table keeps serving a ~4300x revenue spike for 2026-12-15 and the next run writes another inverted date.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `bq/finance.revenue_daily`, `composer/finance_daily`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The UPDATE on ref.fx_rates is run twice and re-inverts the 2026-12-15 rates. | medium | Run the pre-check SELECT first and confirm the exact inverted values; the UPDATE is guarded by that check and by the WHERE clause on rate_date and currency. |
| The finance_daily build appends instead of replacing, producing duplicate 2026-12-15 rows in finance.revenue_daily. | medium | Read sql/revenue_daily.sql and dags/finance_daily.py before re-running; if the build appends, replace the three 2026-12-15 non-USD rows explicitly. |
| The corrected image is not released before the next fx-sync run, so rate_date 2026-12-16 is written inverted again. | medium | Release before the next scheduled run and verify the next run's logged rates show INR ~0.0118, EUR ~1.08, GBP ~1.27. |
| The 06:00Z CFO email goes out with the inflated total if the rebuild and DQ re-run are not finished in time. | low | Hold the email per RB-11 until the DQ check passes and escalate to #fin-data-oncall. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT currency, rate_to_usd FROM ref.fx_rates WHERE rate_date='2026-12-15' after the UPDATE | INR ~0.011850, EUR ~1.081408, GBP ~1.269229, USD 1.0 |
| SELECT currency, revenue_usd FROM finance.revenue_daily WHERE order_date='2026-12-15' after the rebuild | INR ~50,300, EUR ~8,725, GBP ~5,091, USD 13,938.48; total ~83k, within the 28-day band |
| custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily after the DQ re-run | ratio near 1.0, well below the 3.0 threshold (was 4312.89) |
| Next fx-rates-sync run log line 'rates: EUR=.. GBP=.. INR=.. USD=..' | INR ~0.0118, EUR ~1.08, GBP ~1.27, USD 1.0 |

### Rollback

Revert the jobs/fx_sync/main.py edit to the previous return statement and redeploy the prior image; for the data, re-apply the reciprocal UPDATE on the three 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily for 2026-12-15 again.

Roll back when: The rebuilt 2026-12-15 total still falls outside the 28-day band, or the pre-check SELECT on ref.fx_rates shows values other than the three inverted ones.

### Alternatives not chosen

- Roll fx-sync back to the v1 endpoint (quote=USD) instead of fixing the v2 parsing.: v1 is retired on 2027-01-31 per the vendor notice, so the migration has to happen anyway; the fix keeps its purpose and corrects the mistake.
- Re-run fx-rates-sync to repair 2026-12-15.: The job fetches the latest close, not the 2026-12-15 close, and appends rows via insert_rows_json, so it would write today's rates and duplicate the four rows.
- Only raise the DQ threshold or add retries.: The data is wrong, not the threshold; the inflated revenue_usd would still be served to finance.

### Later

- Code change: Add a unit test for fetch_rates using the v2 response shape (rates keyed by currency, units per 1 USD) asserting rate_to_usd == 1/rate, including USD == 1.0.
- Code change: Add a DQ check on ref.fx_rates with per-currency plausibility bounds so an inverted or missing rate is caught before the revenue build, and make the DQ failure gate or roll back the publish instead of leaving bad rows in finance.revenue_daily.
- Code change: Make fx-rates-sync idempotent (MERGE on rate_date + currency instead of insert_rows_json) so a re-run cannot duplicate rows for a date.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 50.3; recommendation.impact: 83; recommendation.impact: 4300; recommendation.steps[3]: 0.011850; recommendation.steps[3]: 1.081408; recommendation.steps[3]: 1.269229; recommendation.validation[0].expected: 0.011850; recommendation.validation[0].expected: 1.081408; recommendation.validation[0].expected: 1.269229; recommendation.validation[1].expected: 50,300; recommendation.validation[1].expected: 8,725; recommendation.validation[1].expected: 5,091; recommendation.validation[1].expected: 83

## Root cause
The fx-sync job was migrated to the OpenFX v2 endpoint (base=USD instead of quote=USD), but v2 returns rates as units of each currency per 1 USD, the inverse of v1. The job wrote those values unchanged into ref.fx_rates.rate_to_usd, so the 2026-12-15 rates are inverted (INR 84.38819 instead of ~0.0118) and revenue_daily's amount_local * rate_to_usd conversion produced a ~4300x inflated USD total. [E10] [E19] [E18]

**Trigger:** commit 44475a7a33c2 (CHG-203) deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E12] [E20]

## Detection
The alert reflects genuinely wrong data in a tier-1 finance table: revenue_usd for 2026-12-15 is inflated ~4300x over the 28-day median, the DQ gate failed and the bad rows were not rolled back, and no one has acted by 03:45Z. [E5] [E3] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the 03:45Z investigation clock the DQ ratio is still 4312.89, the dq_revenue task ended failed after three tries, and the inverted-rate rows for 2026-12-15 are still in ref.fx_rates and finance.revenue_daily, so the tier-1 table still serves wrong USD revenue. [E4] [E6] [E26]

## Impact
finance.revenue_daily for 2026-12-15 is wrong for every non-USD currency: INR revenue_usd is 358,055,631.94 instead of approx. 50k, EUR 7460.65 and GBP 3160.55 are understated, USD is unaffected; the DQ check failed and the bad rows were left in place, so the finance dashboard and the 06:00Z CFO email would report a ~4300x revenue spike unless the rates are corrected and the table rebuilt. Scope check: whole-table scans for inverted rates found only the three 2026-12-15 rows in ref.fx_rates and only the three 2026-12-15 rows in finance.revenue_daily, and 2026-12-13/2026-12-14 rates are normal, so no other date was loaded with wrong rates. [E20] [E25] [E29]

Affected components: `cloudrun/fx-rates-sync`, `bq/finance.revenue_daily`, `bq/ref.fx_rates`

Severity rationale: Tier-1 finance table finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR inflated ~4300x, EUR/GBP understated), the DQ gate failed and the bad rows were left in place, so the SLA (previous day built by 03:00Z with DQ passing, before the 06:00Z CFO email) is breached and the CFO-facing report would show a ~4300x revenue spike unless the rates are corrected and the table rebuilt. [E3] [E5] [E26]

## Causal chain
1. fx-sync is migrated to OpenFX v2 and deployed, switching the request from quote=USD to base=USD. (2026-12-15T15:40:00Z) [E7] [E10]
2. OpenFX v2 returns rates as units of each symbol per 1 USD (inverse of v1), which the job writes unchanged as rate_to_usd. (2026-12-16T00:49:21Z) [E19] [E14] [E12]
3. finance_daily build_revenue multiplies amount_local by the inverted rate_to_usd, inflating INR revenue_usd to 358,055,631.94. (2026-12-16T02:04:12Z) [E18] [E20]
4. The DQ check revenue_total_vs_28d_median fails three times (ratio 4312.89) and the dq_revenue task ends failed, while the bad rows stay in the table. (2026-12-16T02:22:08Z) [E5] [E6]
5. The DQ ratio metric stays at 4312.89 and the alert fires at 03:20Z. (2026-12-16T03:20:00Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T15:40:00Z | fx-sync image fx-sync:2026.12.15-1 (OpenFX v2 migration) deployed | E7 |
| 2026-12-16T00:49:09Z | fx-sync requests OpenFX v2 /latest with base=USD | E14 |
| 2026-12-16T00:49:21Z | fx-sync writes 4 inverted rates for rate_date 2026-12-15 into ref.fx_rates | E14 |
| 2026-12-16T02:04:12Z | finance.revenue_daily built for 2026-12-15 with inflated INR revenue_usd | E20 |
| 2026-12-16T02:15:00Z | DQ ratio metric first anomalous point (4312.89) | E4 |
| 2026-12-16T03:20:00Z | Alert fires on the DQ ratio | E1 |
| 2026-12-16T03:45:00Z | Investigation clock: DQ ratio still 4312.89, dq_revenue failed, bad rows still present | E4 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync migration to OpenFX v2 wrote inverted rates into ref.fx_rates, so revenue_daily's USD conversion is wrong.. The v2 request uses base=USD, the job logged INR=84.38819 and wrote it as rate_to_usd, and revenue_daily multiplied amount_local by it to get 358,055,631.94. [E10] [E14] [E20]
- **SUPPORTED**: The producer changed the meaning of the rate field in v2 (units per base instead of value in quote currency), a contract change we did not adapt to.. Vendor notice VN-5 documents the v2 semantics change while field names stayed the same, and our code comment still assumes v1 semantics. [E19] [E18]
- **REFUTED**: Cloud Run asia-south1 job start latency delayed fx-rates-sync and caused stale or missing rates.. The job started at 00:49Z, fetched 4 rates and wrote all 4 rows for 2026-12-15 before the 02:00Z build; the delay was harmless. [E8] [E14]
- **REFUTED**: Upstream raw.orders data (duplicates or volume spike) inflated the revenue total.. Order counts and revenue_local for 2026-12-15 are in line with prior days; only revenue_usd is distorted and only for non-USD currencies. [E20] [E16]

## Confidence and gaps
The mechanism is confirmed end to end: the v2 request change, the vendor's documented v2 semantics, the logged and stored inverted rates, and the resulting inflated revenue_usd all line up in time and value. Whole-table scans for inverted rates in ref.fx_rates and finance.revenue_daily return only the 2026-12-15 rows, and per-date load timestamps show earlier dates were loaded by the pre-migration image, so the blast radius is one date.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 4300; impact: 4300; severity_rationale: 4300; root_cause.summary: 4300

Returned to investigation:
- Loop 1: reviewer's request: Were any other dates loaded with wrong rates?. Diagnosis revised for the reviewer. New evidence: E25, E26, E27, E28, E29.

Playbooks used: application_code_defect, schema_contract

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
  > last=4312.89 at 2026-12-16T03:45:00Z
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 30, 'order': 'oldest'})
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, revenue_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-12' ORDER BY order_date DESC, currency"})
  > 2026-12-14 | INR | 53255.7
- **E17** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-15T00:00:00Z', 'limit': 20})
  > task_id=dq_revenue | run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
- **E18** (repo_grep {'pattern': 'rate_to_usd|openfx|run_dq'})
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E19** (search_tickets {'query': 'OpenFX v2 fx rates', 'limit': 8})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
- **E20** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date = '2026-12-15' ORDER BY currency"})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65
- **E21** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E25** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE (currency = 'INR' AND rate_to_usd > 1) OR (currency IN ('EUR','GBP') AND rate_to_usd < 1) ORDER BY rate_date, currency", 'max_rows': 100})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E26** (query_warehouse {'sql': "SELECT order_date, currency, revenue_local, revenue_usd, ROUND(revenue_usd / NULLIF(revenue_local,0), 6) AS implied_rate, built_at FROM finance.revenue_daily WHERE currency <> 'USD' AND ((currency = 'INR' AND revenue_usd / NULLIF(revenue_local,0) > 1) OR (currency IN ('EUR','GBP') AND revenue_usd / NULLIF(revenue_local,0) < 1)) ORDER BY order_date, currency", 'max_rows': 100})
  > 2026-12-15 | INR | 4242959.02 | 358055631.94 | 84.38819 | 2026-12-16 02:04:12+00:00
- **E29** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date IN ('2026-12-13','2026-12-14','2026-12-15') ORDER BY rate_date, currency", 'max_rows': 20})
  > 2026-12-14 | INR | 0.01184

## Usage
LLM calls: 9, input tokens: 110608, output tokens: 15956, tool calls: 10 (triage 0), wall time: 59.6s.
