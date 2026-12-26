# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 2) |
| **What broke** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is ~4313x its 28-day median (358,080,191.62 vs 83,025.52), driven by the INR row (358,055,631.94); the DQ check revenue_total_vs_28d_median failed on all three attempts and the DQ ratio metric has been anomalous since 02:15Z. |
| **Why** | fx-rates-sync was migrated to the OpenFX v2 endpoint with base=USD, but the code still assumes the response is USD per 1 unit of local currency. v2 returns units of each symbol per 1 unit of base (vendor notice VN-5), so the job wrote inverted rates into ref.fx_rates for rate_date 2026-12-15 (INR 84.38819 instead of ~0.0118, EUR 0.92472 instead of ~1.08, GBP 0.78788 instead of ~1.27), and revenue_daily multiplied local amounts by those inverted rates. |
| **What to change** | Code change: Fix jobs/fx_sync/main.py so the OpenFX v2 response (units of each symbol per 1 USD) is inverted back to rate_to_usd, then replace the four 2026-12-15 rows in ref.fx_rates and re-run finance_daily to rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.

- Revision 1 (`l2-kestrel-a`): returned for investigation by Test reviewer: Were any dates other than 2026-12-15 loaded with wrong rates? Check ref.fx_rates day by day.

## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Fix jobs/fx_sync/main.py so the OpenFX v2 response (units of each symbol per 1 USD) is inverted back to rate_to_usd, then replace the four 2026-12-15 rows in ref.fx_rates and re-run finance_daily to rebuild finance.revenue_daily. [E17] [E20] [E12]

Why this fixes it: The v2 migration (CHG-203) is required because v1 retires, so the endpoint change stays; the defect is the retained assumption that the response is USD per 1 unit of local currency. Taking the reciprocal in fetch_rates restores the rate_to_usd contract that sql/revenue_daily.sql multiplies by, so the next fx-rates-sync run writes correct rates. The already-written 2026-12-15 rows are repaired by inverting them in place (they are the reciprocals of the vendor response logged for that run), and finance.revenue_daily is rebuilt from raw.orders by the existing CREATE OR REPLACE TABLE.

Component: `cloudrun/fx-rates-sync` (owner: fin-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/jobs/fx_sync/main.py
+++ b/jobs/fx_sync/main.py
@@ -18,8 +18,9 @@
     resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=cfg["timeout_s"])
     resp.raise_for_status()
     payload = resp.json()
-    # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
-    return {ccy: float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
+    # OpenFX v2 returns units of each symbol per 1 unit of base (USD), so
+    # rate_to_usd (USD per 1 unit of each currency) is the reciprocal.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Invert the v2 quote so rate_to_usd keeps its documented meaning (USD per 1 unit of local currency). USD stays 1.0 because 1/1.0 = 1.0. base=USD and api_version: v2 are kept, since the migration is required.

Confirm first:

- [ ] Confirm the 2026-12-15 rows in ref.fx_rates are still the inverted values (EUR 0.92472, GBP 0.78788, INR 84.38819, USD 1.0) before running the UPDATE.
- [ ] Confirm no other consumer outside this repository reads ref.fx_rates or finance.revenue_daily for 2026-12-15 directly.
- [ ] Confirm the 06:00Z CFO email job gates on dq_revenue or can be held until the check passes.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml still has api_version: v2 and the request still uses base=USD.
2. Deploy the corrected fx-rates-sync image (new image tag) to the Cloud Run job; do not re-run the job to repair 2026-12-15, because it appends rows via insert_rows_json and would duplicate the rate date.
3. Check the current 2026-12-15 rows before touching them: SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = '2026-12-15' ORDER BY currency; expect EUR 0.92472, GBP 0.78788, INR 84.38819, USD 1.0.
4. Only if that check matches, replace the inverted rows: UPDATE ref.fx_rates SET rate_to_usd = ROUND(1.0 / rate_to_usd, 6) WHERE rate_date = '2026-12-15' AND source = 'openfx' AND currency IN ('EUR','GBP','INR'); then verify EUR 1.081408, GBP 1.269229, INR 0.01185, USD 1.0 and still exactly 4 rows for that date.
5. Re-run the failed finance_daily run (or trigger a new one) so build_revenue rebuilds finance.revenue_daily from raw.orders and ref.fx_rates and dq_revenue runs after it; hold the 06:00Z CFO email until dq_revenue passes.
6. Confirm the DQ ratio metric custom.googleapis.com/dq/revenue_ratio_to_median returns to about 1 and finance.revenue_daily for 2026-12-15 totals about 78k (INR about 50,279, EUR about 8,725, GBP about 5,092, USD 13,938), with 2026-12-12..14 rows unchanged.

### Impact of the change

After the fix, fx-rates-sync writes rate_to_usd correctly for every future rate date, and finance.revenue_daily for 2026-12-15 drops from 358,080,191.62 to about 78k, so the finance dashboard and the CFO email read correct revenue. Without it, the next daily run writes inverted rates again and the DQ check keeps failing.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `bq/finance.revenue_daily`, `composer/finance_daily`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The UPDATE on ref.fx_rates is not repeatable: running it twice re-inverts the 2026-12-15 rates. | medium | Run the pre-check SELECT first and the UPDATE only when the values match the expected inverted set; verify the four corrected values immediately after. |
| The rebuild of finance.revenue_daily is a CREATE OR REPLACE TABLE over all order dates, so a bad ref.fx_rates row for another date would propagate. | low | The day-by-day check of ref.fx_rates showed only 2026-12-15 has rows off its per-currency median; re-confirm 2026-12-12..14 totals are unchanged after the rebuild. |
| Someone re-runs fx-rates-sync to repair the data, appending a second set of 2026-12-15 rows that the revenue join would double-count. | medium | State in the change record that the repair is the UPDATE plus the finance_daily re-run, not a job re-run; check that ref.fx_rates still has exactly 4 rows for 2026-12-15. |
| The 06:00Z CFO email goes out with the inflated 358,080,191.62 figure before the rebuild completes. | medium | Hold the email until dq_revenue passes, per runbook RB-11; the repair steps are short and should finish before 06:00Z. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = '2026-12-15' ORDER BY currency | EUR 1.081408, GBP 1.269229, INR 0.01185, USD 1.0; exactly 4 rows for that date |
| dq_revenue task in the re-run finance_daily run | state succeeded; revenue_total_vs_28d_median passes |
| custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily | returns to about 1 (was 4312.89) |
| SELECT order_date, SUM(revenue_usd) FROM finance.revenue_daily WHERE order_date = '2026-12-15' | about 78,000 total; INR about 50,279, EUR about 8,725, GBP about 5,092, USD 13,938 |
| SELECT order_date, SUM(revenue_usd) FROM finance.revenue_daily WHERE order_date BETWEEN '2026-12-12' AND '2026-12-14' | unchanged from before the rebuild |

### Rollback

Redeploy the previous fx-sync image to stop the reciprocal from being applied, and restore the 2026-12-15 ref.fx_rates rows to their pre-repair values (EUR 0.92472, GBP 0.78788, INR 84.38819) only if the corrected values are shown to be wrong; then re-run finance_daily to rebuild finance.revenue_daily.

Roll back when: The DQ check revenue_total_vs_28d_median still fails after the rebuild, or the 2026-12-15 total is still far from the 28-day median, or the corrected rates disagree with the vendor response logged for the 2026-12-15 run.

### Alternatives not chosen

- Revert CHG-203 and go back to OpenFX v1: v1 is retired on 2027-01-31, so the migration must happen anyway; reverting only postpones the same defect.
- Re-run fx-rates-sync to overwrite the bad rates: The job appends with insert_rows_json, so a re-run would add a second set of 2026-12-15 rows and double-count revenue in the join.
- Raise the DQ threshold or suppress the check: The data is genuinely wrong (about 4313x the median); a threshold change hides wrong revenue instead of fixing it.

### Later

- Code change: Add a unit test for fetch_rates using the payload that broke it: rates INR 84.38819, EUR 0.92472, GBP 0.78788, USD 1.0 must yield INR about 0.01185, EUR about 1.081408, GBP about 1.269229, USD 1.0.
- Code change: Make the fx load idempotent (MERGE/upsert on rate_date, currency instead of insert_rows_json) so a re-run cannot duplicate a rate date.
- Code change: Add a plausibility check on ref.fx_rates (rate within about 20% of the trailing per-currency median) so an inverted load fails before finance.revenue_daily is built.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.steps[3]: 1.081408; recommendation.steps[3]: 1.269229; recommendation.steps[5]: 50,279; recommendation.steps[5]: 8,725; recommendation.steps[5]: 5,092; recommendation.follow_ups[0].description: 1.081408; recommendation.follow_ups[0].description: 1.269229; recommendation.validation[0].expected: 1.081408; recommendation.validation[0].expected: 1.269229; recommendation.validation[3].expected: 78,000; recommendation.validation[3].expected: 50,279; recommendation.validation[3].expected: 8,725; recommendation.validation[3].expected: 5,092

## Root cause
fx-rates-sync was migrated to the OpenFX v2 endpoint with base=USD, but the code still assumes the response is USD per 1 unit of local currency. v2 returns units of each symbol per 1 unit of base (vendor notice VN-5), so the job wrote inverted rates into ref.fx_rates for rate_date 2026-12-15 (INR 84.38819 instead of ~0.0118, EUR 0.92472 instead of ~1.08, GBP 0.78788 instead of ~1.27), and revenue_daily multiplied local amounts by those inverted rates. [E10] [E17] [E20]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-sync to OpenFX v2, deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E12] [E14] [E18]

## Detection
The alert reflects genuinely wrong data in a tier-1 table: 2026-12-15 total_usd is 358,080,191.62 against a 28-day median of 83,025.52 because the FX rates loaded for that date are inverted. The DQ check failed 3/3, the run is failed, and nothing has corrected the table, so consumers will be served wrong revenue. [E5] [E12] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ ratio metric is still at 4312.89 at the investigation clock, the dq_revenue task failed all three attempts, and the wrong 2026-12-15 rows remain live in the tier-1 table read by the finance dashboard and the 06:00Z CFO email. [E4] [E6] [E19]

## Impact
finance.revenue_daily for 2026-12-15 is wrong: total_usd 358,080,191.62 instead of approx. 83k (INR 358,055,631.94 instead of approx. 50,279; EUR and GBP also understated by the inverted rates). The DQ check failed and the finance_daily run is failed; the tier-1 finance dashboard and the 06:00Z CFO daily email will read the inflated figure unless the 2026-12-15 FX rates are corrected and the table rebuilt. Scope confirmed by day-by-day check of ref.fx_rates: only 2026-12-15 is affected; all 29 earlier rate dates (2026-11-16..2026-12-14) are within ±0.5% of their per-currency median and 2026-12-01..2026-12-14 revenue totals are normal. [E18] [E26] [E29]

Affected components: `cloudrun/fx-rates-sync`, `bq/finance.revenue_daily`

Severity rationale: Tier-1 finance.revenue_daily is wrong for 2026-12-15 (total_usd 358,080,191.62 vs a 28-day median of 83,025.52), the DQ check failed 3/3 and the run is failed, so the SLA (previous day built by 03:00Z with DQ passing, before the 06:00Z CFO email) is breached and the finance dashboard and CFO email will read the inflated figure. [E3] [E5] [E19]

## Causal chain
1. Commit 44475a7a33c2 switches fx-sync to OpenFX v2 with base=USD while keeping the assumption that the response is USD per 1 unit of local currency; deployed as fx-sync:2026.12.15-1. (2026-12-15T15:40:00Z) [E10] [E7]
2. OpenFX v2 returns units of each symbol per 1 unit of base (documented in VN-5), i.e. the inverse of the rate_to_usd contract the job assumes. (2026-11-20T12:00:00Z) [E17] [E20]
3. The job runs and writes the inverted rates for rate_date 2026-12-15 into ref.fx_rates (INR 84.38819, EUR 0.92472, GBP 0.78788, USD 1.0); this is the only rate date loaded after the deploy. (2026-12-16T00:49:21Z) [E14] [E30]
4. finance_daily build_revenue rebuilds finance.revenue_daily for 2026-12-15 multiplying local amounts by the inverted rates, producing total_usd 358,080,191.62. (2026-12-16T02:04:12Z) [E16] [E19]
5. dq_revenue fails the revenue_total_vs_28d_median check on all three attempts and the DQ ratio metric stays at 4312.89, firing the alert. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T15:40:00Z | fx-sync image fx-sync:2026.12.15-1 (commit 44475a7a33c2, OpenFX v2 migration) deployed | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rate rows for rate_date 2026-12-15 into ref.fx_rates | E14 |
| 2026-12-16T02:04:12Z | finance.revenue_daily rebuilt for 2026-12-15 with total_usd 358,080,191.62 | E19 |
| 2026-12-16T02:15:00Z | DQ ratio metric first anomalous point (4312.89) | E4 |
| 2026-12-16T03:45:00Z | DQ ratio still 4312.89 at the investigation clock; dq_revenue failed 3/3 | E4 |

## Hypotheses considered
- **SUPPORTED**: fx-rates-sync's OpenFX v2 migration inverted the FX rates written to ref.fx_rates, inflating revenue_daily for 2026-12-15.. The v2 call uses base=USD while the code assumes USD per 1 local unit; the loaded rates are the exact inverses of prior days (INR 84.38819 vs ~0.0118) and the resulting total matches the inverted-rate factor while USD (rate 1.0) is unaffected. [E10] [E12] [E17]
- **REFUTED**: OpenFX changed the meaning of the rate field without warning (producer-side contract change).. The semantic change was announced in VN-5 on 2026-11-20 and v1 remains available until 2027-01-31; the break was introduced by our own migration misreading the documented v2 semantics. [E17] [E10]
- **REFUTED**: raw.orders for 2026-12-15 contains duplicated or abnormal volume (CDC replay) inflating revenue.. Order counts for 2026-12-15 (15/6/78/17) are in line with prior days and the USD row (rate 1.0) is normal; the inflation is confined to non-USD currencies and equals the inverted-rate factor. [E18] [E18]
- **REFUTED**: Cloud Run asia-south1 job start latency (00:20-01:05Z) delayed fx-rates-sync and left stale or missing rates for 2026-12-15.. The job started at 00:49Z and wrote 4 rows for 2026-12-15 at 00:49:21Z, before the 02:00Z DAG run; the rows exist but are inverted, so latency is not the cause. [E8] [E14]

## Confidence and gaps
The mechanism is directly observed: the v2 request line, the documented v2 semantics, the inverted rate values in ref.fx_rates, the job log echoing them, and the resulting revenue_daily rows and DQ failure all line up in time and magnitude. Alternative causes (source duplication, Cloud Run latency, IAM grant, retries bump) were checked and refuted. The reviewer's follow-up was also answered with direct aggregates: ref.fx_rates holds 30 rate dates (2026-11-16..2026-12-15), all 4 rows each from openfx, every date before 2026-12-15 within ±0.5% of its per-currency median, an explicit inversion scan for other dates returned 0 rows, and the only rows loaded after the 15:40Z deploy are the four 2026-12-15 rows.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 83; impact: 50,279; impact: 0.5; confidence.rationale: 0.5

Returned to investigation:
- Loop 1: reviewer's request: Were any dates other than 2026-12-15 loaded with wrong rates? Check ref.fx_rates day by day. Diagnosis revised for the reviewer. New evidence: E25, E26, E27, E28, E29, E30.

Playbooks used: application_code_defect, schema_contract

## Security notes
- None.

## Evidence cited
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > +    url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > v2 takes base= instead of quote=. Response shape is unchanged
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T15:00:00Z', 'limit': 25})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
- **E16** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E17** (search_tickets {'query': 'openfx OR fx-sync OR fx_rates OR CHG-203', 'limit': 15})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > API v1 will be retired on 2027-01-31; please migrate to v2.
- **E18** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= '2026-12-12' ORDER BY order_date DESC, currency", 'max_rows': 60})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-15 | USD | 17 | 13938.48 | 13938.48 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 2026-12-15 02:04:12+00:00
- **E19** (query_warehouse {'sql': "SELECT order_date, SUM(revenue_usd) AS total_usd, MAX(built_at) AS built_at FROM finance.revenue_daily WHERE order_date >= '2026-12-01' GROUP BY 1 ORDER BY 1 DESC LIMIT 20"})
  > 2026-12-15 | 358080191.62 | 2026-12-16 02:04:12+00:00
- **E20** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E26** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE rate_date <> '2026-12-15' AND ((currency='INR' AND rate_to_usd > 1) OR (currency IN ('EUR','GBP') AND rate_to_usd < 1)) ORDER BY rate_date, currency", 'max_rows': 60})
  > 0 row(s)
- **E29** (query_warehouse {'sql': "WITH m AS (SELECT currency, MEDIAN(rate_to_usd) AS med FROM ref.fx_rates WHERE rate_date < '2026-12-15' GROUP BY currency) SELECT f.rate_date, f.currency, f.rate_to_usd, ROUND(f.rate_to_usd/m.med,4) AS vs_med, f.source, f.loaded_at FROM ref.fx_rates f JOIN m ON m.currency=f.currency WHERE f.rate_date >= '2026-12-13' ORDER BY f.rate_date, f.currency", 'max_rows': 30})
  > 2026-12-14 | INR | 0.01184 | 0.9972 | openfx | 2026-12-15 00:31:17+00:00
- **E30** (query_warehouse {'sql': "SELECT rate_date, COUNT(*) AS n, MIN(loaded_at) AS first_loaded, MAX(loaded_at) AS last_loaded FROM ref.fx_rates WHERE loaded_at >= '2026-12-15T15:40:00Z' GROUP BY rate_date ORDER BY rate_date", 'max_rows': 20})
  > 2026-12-15 | 4 | 2026-12-16 00:49:21+00:00 | 2026-12-16 00:49:21+00:00

## Usage
LLM calls: 10, input tokens: 142919, output tokens: 16184, tool calls: 8 (triage 0), wall time: 75.0s.
