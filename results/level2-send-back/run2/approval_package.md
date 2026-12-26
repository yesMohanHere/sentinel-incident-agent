# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Daily USD revenue for 2026-12-15 in finance.revenue_daily is 358,080,191.62, a ratio of 4312.89 against the 28-day median of 83,025.52; the DQ check revenue_total_vs_28d_median failed on all three attempts and the alerting metric has been pinned at 4312.89 since 02:15Z. |
| **Why** | Commit 44475a7a33c2 migrated fx-rates-sync to the OpenFX v2 endpoint with base=USD but kept the v1 parsing assumption. Per vendor notice VN-5, v2 returns units of each symbol per 1 unit of base, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of approx. 0.01184, GBP 0.78788 instead of approx. 1.268, EUR 0.92472 instead of approx. 1.085); revenue_daily multiplied local revenue by these rates, inflating USD revenue. |
| **What to change** | Code change: Fix fx-rates-sync to invert the OpenFX v2 rates (v2 returns units of each symbol per 1 USD, but ref.fx_rates.rate_to_usd expects USD per 1 unit of local currency), then replace the inverted 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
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


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Fix fx-rates-sync to invert the OpenFX v2 rates (v2 returns units of each symbol per 1 USD, but ref.fx_rates.rate_to_usd expects USD per 1 unit of local currency), then replace the inverted 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. [E17] [E12] [E5]

Why this fixes it: The v2 migration (CHG-203) is required because v1 retires on 2027-01-31, so the purpose is kept and only the parsing mistake is corrected: fetch_rates now returns 1/rate for each non-USD symbol, restoring the meaning of rate_to_usd that sql/revenue_daily.sql multiplies by. With correct rates in ref.fx_rates, the rebuild of finance.revenue_daily from the intact raw.orders produces the true USD revenue and the DQ check passes.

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
+    # OpenFX v2 returns units of each symbol per 1 unit of the base (USD),
+    # so rate_to_usd (USD per 1 unit of local currency) is the reciprocal.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Corrects the v2 rate semantics: the API now quotes local units per USD, while ref.fx_rates.rate_to_usd and sql/revenue_daily.sql expect USD per local unit. USD stays 1.0.

Confirm first:

- [ ] Confirm no other job has written rows for rate_date 2026-12-15 into ref.fx_rates since the 00:49Z run, so only the 4 inverted rows are removed.
- [ ] Confirm the vendor v2 response still honours base=USD as the log shows before relying on the reciprocal.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml stays on api_version: v2 (the migration is still needed for the v1 sunset).
2. Build and deploy the fixed image to cloudrun/fx-rates-sync, replacing fx-sync:2026.12.15-1.
3. Before the next scheduled run, confirm ref.fx_rates has exactly 4 rows for rate_date 2026-12-15 (source openfx, loaded_at 2026-12-16 00:49:21+00:00) and remove exactly those 4 rows, so the re-run does not leave duplicate rates for the date.
4. Re-run fx-rates-sync today so it writes rate_date 2026-12-15 again; check the logged rates are INR ~0.01185, EUR ~1.0814, GBP ~1.2692, USD 1.0 (within ~1% of the 2026-12-14 values).
5. Re-run the finance_daily DAG (build_revenue then dq_revenue) to rebuild finance.revenue_daily from raw.orders; confirm dq_revenue succeeds and the revenue_ratio_to_median metric clears.
6. Notify #fin-data-oncall per RB-11 and confirm the finance dashboard and the 06:00Z CFO email read the corrected total before they go out.

### Impact of the change

fx-rates-sync writes correct USD-per-local-unit rates for every future day, and the 2026-12-15 rows plus finance.revenue_daily are corrected so the finance dashboard and CFO email show the true total (~83k instead of 358,080,191.62). Without the fix, every subsequent day's rates are inverted and the inflated revenue propagates into finance reporting.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The re-run appends to ref.fx_rates, leaving 8 rows for 2026-12-15 and double-counting revenue in the join. | high | Remove exactly the 4 inverted rows for rate_date 2026-12-15 before re-running, and verify the row count is 4 afterwards. |
| The fixed job runs on 2026-12-17 and writes rate_date 2026-12-16 before the repair is done, adding a second inverted day. | medium | Deploy and re-run today, before the ~00:31Z scheduled run; if 2026-12-16 was already written inverted, replace those 4 rows the same way. |
| Another table or cached extract also joined ref.fx_rates for 2026-12-15 and still holds the inflated figure. | medium | Check downstream consumers of ref.fx_rates for 2026-12-15 and rebuild them after the rates are corrected. |
| The finance dashboard or CFO email already cached the inflated total. | low | Confirm with the finance team that the dashboard refreshes from finance.revenue_daily before 06:00Z. |

### How to validate it

| Check | Expected |
|---|---|
| fx-rates-sync log line 'rates: EUR=.. GBP=.. INR=.. USD=..' after the re-run | INR ~0.01185, EUR ~1.0814, GBP ~1.2692, USD 1.0, each within ~1% of the 2026-12-14 values |
| SELECT COUNT(*) FROM ref.fx_rates WHERE rate_date = '2026-12-15' | 4 rows, one per currency, source openfx |
| dq_revenue task in the finance_daily run | state=success; revenue_total_vs_28d_median passes with ratio near 1.0 |
| SELECT SUM(revenue_usd) FROM finance.revenue_daily WHERE order_date = '2026-12-15' | approximately 83,000, not 358,080,191.62 |
| custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily | drops from 4312.89 to near 1.0 and the alert resolves |

### Rollback

Redeploy the previous image fx-sync:2026.11.02-3 (v1 is still live until 2027-01-31) and re-run the job; the v1 endpoint returns USD per local unit, so the original parsing is correct there.

Roll back when: The fixed job's logged rates are more than ~1% away from the prior day's values, or the re-run writes a rate that is not the reciprocal of the vendor payload.

### Alternatives not chosen

- Revert commit 44475a7a33c2 and stay on OpenFX v1: v1 is retired on 2027-01-31, so the migration must happen anyway; reverting only postpones the same defect.
- Change sql/revenue_daily.sql to divide by rate_to_usd instead of fixing the loader: rate_to_usd is documented as USD per 1 unit of local currency and every other day's rows follow that convention; changing the consumer would break all historical dates.
- Raise the DQ threshold or add retries: The data is wrong, not the threshold; retries already ran three times and failed on the same inflated total.

### Later

- Code change: Add a unit test for fetch_rates using the v2 payload that broke it (INR 84.38819 -> 0.01185) and a guard against zero or missing rates.
- Code change: Make the fx-rates-sync write idempotent (MERGE on rate_date, currency) so a re-run cannot duplicate rows in ref.fx_rates.
- Code change: Add a DQ check on ref.fx_rates (rate within a band of the 7-day median) so an inverted rate is caught before revenue is built.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 83; recommendation.steps[3]: 1.2692; recommendation.validation[0].expected: 1.2692; recommendation.validation[3].expected: 83,000

## Root cause
Commit 44475a7a33c2 migrated fx-rates-sync to the OpenFX v2 endpoint with base=USD but kept the v1 parsing assumption. Per vendor notice VN-5, v2 returns units of each symbol per 1 unit of base, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of approx. 0.01184, GBP 0.78788 instead of approx. 1.268, EUR 0.92472 instead of approx. 1.085); revenue_daily multiplied local revenue by these rates, inflating USD revenue. [E10] [E17] [E7]

**Trigger:** commit 44475a7a33c2 (CHG-203) deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E12] [E12] [E13]

## Detection
The abnormal condition is still present at 03:45Z, the bad values are in the tier-1 table consumed by the finance dashboard, and the failed DQ run has not been made good; someone must correct the rates and rebuild before the 06:00Z CFO email. [E5] [E1] [E17]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still pinned at 4312.89 at the investigation clock, the dq_revenue task failed on all three tries and the wrong USD revenue rows remain in the tier-1 table that the finance dashboard reads. [E4] [E6] [E14]

## Impact
finance.revenue_daily for 2026-12-15 carries wrong USD revenue: the INR leg is 358,055,631.94 instead of approx. 50k, and the EUR and GBP legs are also wrong (approx. 15-20% off) because the inverted rates were applied; the finance dashboard is serving the inflated total and the CFO daily email at 06:00Z would report it. The DQ task failed and the run was not made good. If unaddressed the wrong figure propagates to finance reporting; raw.orders is intact so the data can be rebuilt once ref.fx_rates is corrected. [E14] [E14] [E6]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR leg inflated approx. 7000x), the 03:00Z SLA (built and DQ passing) is breached, the tier-1 finance dashboard reads the wrong number and the 06:00Z CFO email is at risk; impact is ongoing with no corrective action taken. [E3] [E14] [E1]

## Causal chain
1. Vendor notice VN-5 states that OpenFX v2 /latest returns rates as units of each symbol per 1 unit of the base currency, unlike v1 which returned the value of 1 unit of symbol in the quote currency. (2026-11-20T12:00:00Z) [E17]
2. Commit 44475a7a33c2 switches fx-rates-sync to v2 with base=USD and assumes the response shape is unchanged so parsing stays as is; it is deployed as fx-sync:2026.12.15-1. (2026-12-15T15:40:00Z) [E10] [E7]
3. The job runs at 00:49Z (delayed by the Cloud Run start-latency event) and writes the v2 rates verbatim into ref.fx_rates for rate_date 2026-12-15, inverting the meaning of rate_to_usd. (2026-12-16T00:49:21Z) [E13] [E12]
4. finance_daily builds finance.revenue_daily for 2026-12-15 using the inverted rates, so the INR leg becomes 358,055,631.94 USD instead of approx. 50k and total_usd reaches 358,080,191.62. (2026-12-16T02:00:00Z) [E14] [E5]
5. The dq_revenue check fails on all three attempts and the alerting metric stays pinned at 4312.89, firing alert DQ-20261216-0320 at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v1 retirement and documents that v2 returns rates as units of each symbol per 1 unit of base. | E17 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 elevated job start latency begins (resolved 01:05Z), delaying the fx sync. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync completes and writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E13 |
| 2026-12-16T02:10:08Z | dq_revenue first attempt fails: total_usd 358,080,191.62 vs median 83,025.52, ratio 4312.89. | E5 |
| 2026-12-16T02:22:08Z | Third and final dq_revenue attempt fails; the DAG run scheduled__2026-12-16T02:00:00Z ends failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on the revenue ratio metric. | E1 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync migration to OpenFX v2 (commit 44475a7a33c2) misread the v2 rate semantics, so ref.fx_rates holds inverted rates and revenue_daily's USD conversion is inflated.. VN-5 documents the v2 semantics, the deployed job wrote INR 84.38819 for 2026-12-15 where every prior day has approx. 0.01184, and the inflated INR USD leg matches that rate exactly. [E17] [E12] [E14]
- **REFUTED**: Upstream source data problem: raw.orders delivered duplicated or inflated order volumes for 2026-12-15.. raw.orders for 2026-12-15 is in line with prior days (78 INR orders / 4,242,959.02 local vs 82 / 4,847,451.11 on 12-14); the inflation appears only after the USD conversion. [E16] [E16]
- **REFUTED**: The Cloud Run asia-south1 job start latency event (00:20-01:05Z) delayed fx-rates-sync and caused the bad revenue.. The event delayed the job to 00:49Z but the execution completed successfully and wrote all 4 rows before the 02:00Z DAG run; the wrong values come from the inverted rates, not the delay. [E8] [E13]
- **REFUTED**: False alarm / monitoring artefact: the DQ check or metric is misconfigured and the revenue data is actually correct.. finance.revenue_daily genuinely contains total_usd 358,080,191.62 for 2026-12-15, driven by the INR leg of 358,055,631.94, and the DQ task failed on all three tries. [E14] [E6]

## Confidence and gaps
The vendor notice documents the v2 rate semantics, the deployed job's log shows the exact inverted values it wrote, ref.fx_rates shows the inversion only on 2026-12-15, and the inflated INR USD leg matches the inverted rate; raw.orders and the other changes are excluded.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 50; severity_rationale: 7000; causal_chain[3]: 50

Playbooks used: application_code_defect, data_quality_source, gcp_service, other

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > Deployed image fx-sync:2026.12.15-1
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > v2 takes base= instead of quote=. Response shape is unchanged (rates keyed by currency)
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY 1 DESC LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E13** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 30})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > Execution completed successfully
- **E14** (query_warehouse {'sql': "SELECT order_date, currency, COUNT(*) rows, SUM(revenue_local) rev_local, SUM(revenue_usd) rev_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-10' GROUP BY 1,2 ORDER BY 1 DESC, 2"})
  > 2026-12-15 | INR | 1 | 4242959.02 | 358055631.94
  > 2026-12-15 | EUR | 1 | 8068.01 | 7460.65
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, COUNT(*) n, SUM(amount_local) val FROM raw.orders WHERE order_date >= '2026-12-13' GROUP BY 1,2 ORDER BY 1 DESC, 2"})
  > 2026-12-15 | INR | 78 | 4242959.0200000005
  > 2026-12-14 | INR | 82 | 4847451.110000002
- **E17** (search_tickets {'query': 'openfx OR fx-rates-sync OR CHG-203 OR fx_rates', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.

## Usage
LLM calls: 9, input tokens: 119233, output tokens: 15159, tool calls: 21 (triage 11), wall time: 73.3s.
