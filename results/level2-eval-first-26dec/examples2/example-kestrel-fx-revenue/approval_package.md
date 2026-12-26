# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The DQ check on finance.revenue_daily failed for order_date 2026-12-15: total USD revenue 358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89 > 3.0), and the ratio metric has stayed at 4312.89 since 02:15Z, firing alert DQ-20261216-0320 at 03:20Z. |
| **Why** | The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 2026-12-15T15:40Z) switched the request to base=USD but kept the v1 assumption that the response is USD per 1 unit of local currency; v2 returns units of local currency per 1 USD, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of ~0.01185) and revenue_usd was inflated roughly 4312x. |
| **What to change** | Code change: In jobs/fx_sync/main.py, invert the OpenFX v2 rates (v2 returns units of each currency per 1 USD) so rate_to_usd is USD per 1 unit again, deploy the new image before the next fx-sync run, then repair the 4 inverted 2026-12-15 rows in ref.fx_rates in place and rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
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

In jobs/fx_sync/main.py, invert the OpenFX v2 rates (v2 returns units of each currency per 1 USD) so rate_to_usd is USD per 1 unit again, deploy the new image before the next fx-sync run, then repair the 4 inverted 2026-12-15 rows in ref.fx_rates in place and rebuild finance.revenue_daily. [E19] [E20] [E16]

Why this fixes it: The v2 migration (CHG-203) is needed because v1 is retired on 2027-01-31, so the migration stays and only its mistake is corrected: fetch_rates stores the v2 value as rate_to_usd although v2 quotes units of each symbol per 1 USD, which inverted the 2026-12-15 rates and inflated revenue_usd ~4312x. Inverting in fetch_rates restores the documented meaning of rate_to_usd (USD per 1 unit of local currency) that sql/revenue_daily.sql multiplies by, so the next run writes correct rates; the already-written rows are repaired in place because insert_rows_json appends and a re-run would duplicate 2026-12-15 and double-count every order in the join.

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
+    # OpenFX v2 returns units of each currency per 1 USD, so invert to get USD per 1 unit.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: v2 quotes units of each symbol per 1 USD; invert so rate_to_usd keeps its documented meaning (USD per 1 unit of local currency). USD is 1.0 in the payload, so 1/1.0 = 1.0 needs no special case. config/fx_sync.yaml keeps api_version: v2.

Confirm first:

- [ ] Confirm ref.fx_rates for rate_date 2026-12-15 has exactly 4 rows with loaded_at 2026-12-16 00:49:21+00:00 before running the UPDATE.
- [ ] Confirm no other date in ref.fx_rates was written by the v2 image (deployed 2026-12-15T15:40Z); dates before 2026-12-15 should be v1 values.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml still has api_version: v2 (the v1 sunset on 2027-01-31 means the migration must stay).
2. Build and deploy a new image for cloudrun/fx-rates-sync (e.g. fx-sync:2026.12.16-1) before the next fx-sync run, which would otherwise write inverted rates for 2026-12-16.
3. Check ref.fx_rates for rate_date 2026-12-15: expect exactly 4 rows with loaded_at 2026-12-16 00:49:21+00:00. If there are more than 4, stop and escalate to #fin-data-oncall (a duplicate load would fan out in the rebuild).
4. Repair the 4 rows in place (do not re-run fx-sync for this, insert_rows_json appends): UPDATE ref.fx_rates SET rate_to_usd = ROUND(1.0 / rate_to_usd, 6) WHERE rate_date = DATE '2026-12-15' AND source = 'openfx' AND loaded_at >= TIMESTAMP '2026-12-16 00:49:00+00:00'; expect 4 rows updated (INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0).
5. Re-run the finance_daily DAG for 2026-12-16 (or clear and re-run the failed run): build_revenue is CREATE OR REPLACE TABLE and recomputes finance.revenue_daily from raw.orders x ref.fx_rates, then dq_revenue runs.
6. Notify #fin-data-oncall per RB-11 that the 03:00Z SLA is breached and hold or annotate the 06:00Z CFO email until the rebuild verifies.

### Impact of the change

After the fix, ref.fx_rates for 2026-12-15 holds USD-per-unit rates and finance.revenue_daily reports 2026-12-15 INR revenue_usd near 50,300 instead of 358,055,631.94, with EUR and GBP corrected likewise; the DQ check passes and the finance dashboard and CFO email show correct revenue. If nothing is done, the 2026-12-15 figures stay ~4312x inflated, the DQ task keeps failing, and the next fx-sync run writes inverted rates for 2026-12-16 as well.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The new image is not deployed before the next fx-sync run, so 2026-12-16 rates are written inverted too. | medium | Deploy the image before the next run; after it runs, check ref.fx_rates for 2026-12-16 shows INR ~0.0118, not ~84. |
| The in-place UPDATE hits more than the 4 intended rows (e.g. a duplicate load), and the rebuild double-counts orders. | low | Run the SELECT check first and require exactly 4 rows for 2026-12-15 with loaded_at 2026-12-16 00:49:21+00:00; the UPDATE is scoped by rate_date, source and loaded_at. Stop and escalate if the count differs. |
| Downstream consumers (Looker extracts, cached tiles) already hold the inflated 2026-12-15 values and are not refreshed by the rebuild. | medium | After the rebuild, refresh the finance dashboard extract and confirm the 2026-12-15 totals shown match finance.revenue_daily. |
| The 06:00Z CFO email goes out with the failed DQ check or the inflated numbers. | medium | Notify #fin-data-oncall per RB-11 immediately and hold or annotate the email until the rebuild verifies. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = DATE '2026-12-15' after the UPDATE | 4 rows: INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0 |
| SELECT currency, revenue_usd FROM finance.revenue_daily WHERE order_date = DATE '2026-12-15' after the rebuild | INR ~50,300, EUR ~8,725, GBP ~4,600, USD unchanged at 6,770.21 |
| dq_revenue task instance for the re-run finance_daily run | state=success; revenue_total_vs_28d_median ratio near 1.0, below 3.0 |
| ref.fx_rates row count for rate_date 2026-12-15 after the repair | still exactly 4 rows (no duplicates added) |
| ref.fx_rates for 2026-12-16 after the next fx-sync run with the new image | INR ~0.0118 (not ~84), EUR and GBP above 1.0 |

### Rollback

Revert the fetch_rates change and redeploy the previous image fx-sync:2026.12.15-1; the ref.fx_rates UPDATE is reversible by applying the same 1.0 / rate_to_usd inversion again, and finance.revenue_daily can be rebuilt again from raw.orders at any time.

Roll back when: The 2026-12-15 revenue_usd totals after the rebuild do not land near INR 50,300 / EUR 8,725 / GBP 4,600, or the DQ ratio stays above 3.0, or ref.fx_rates for 2026-12-15 shows more than 4 rows.

### Alternatives not chosen

- Revert config/fx_sync.yaml to api_version: v1: v1 is retired on 2027-01-31, so the migration has to happen anyway; reverting only postpones the same defect and leaves the v2 semantics unhandled.
- Re-run fx-sync to overwrite the 2026-12-15 rates: main() uses insert_rows_json, which appends; a re-run would add a second set of 2026-12-15 rows and the join in sql/revenue_daily.sql would double-count every order.
- Raise the DQ threshold or add retries: The data is genuinely wrong; a threshold change hides inflated revenue instead of correcting it.

### Later

- Code change: Add a unit test for fetch_rates with the v2 payload that broke this (INR=84.38819, EUR=0.92472, GBP=0.78788, USD=1.0) expecting 0.01185, 1.08141, 1.26923, 1.0; CHG-203's staging test only asserted 4 rows written.
- Code change: Add a DQ check on ref.fx_rates (rate_to_usd within a plausible band or day-over-day change under 20%) so a direction error fails at load time instead of in revenue.
- Code change: Make fx-sync idempotent (MERGE on rate_date, currency instead of insert_rows_json) so a re-run cannot duplicate rows, and update CHG-203's test plan to verify rate direction.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 50,300; recommendation.rollback.when: 50,300; recommendation.rollback.when: 8,725; recommendation.rollback.when: 4,600; recommendation.steps[3]: 0.01185; recommendation.steps[3]: 1.08141; recommendation.steps[3]: 1.26923; recommendation.follow_ups[0].description: 0.01185; recommendation.follow_ups[0].description: 1.08141; recommendation.follow_ups[0].description: 1.26923; recommendation.validation[0].expected: 0.01185; recommendation.validation[0].expected: 1.08141; recommendation.validation[0].expected: 1.26923; recommendation.validation[1].expected: 50,300; recommendation.validation[1].expected: 8,725; recommendation.validation[1].expected: 4,600

## Root cause
The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 2026-12-15T15:40Z) switched the request to base=USD but kept the v1 assumption that the response is USD per 1 unit of local currency; v2 returns units of local currency per 1 USD, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of ~0.01185) and revenue_usd was inflated roughly 4312x. [E10] [E19] [E20]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-sync to the OpenFX v2 endpoint, deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40Z

**Failure observed directly:** [E16] [E15] [E17]

## Detection
The alert reflects genuinely wrong data in a tier-1 finance table: revenue_usd for 2026-12-15 is inflated roughly 4312x because ref.fx_rates holds inverted rates, the DQ gate failed and the 03:00Z SLA is breached, and the table still holds the bad values at 03:45Z ahead of the 06:00Z CFO email. [E5] [E3] [E16]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. At the 03:45Z investigation clock the DQ ratio is still 4312.89, the 2026-12-15 revenue_usd values in finance.revenue_daily are still inflated, and the DQ task failed 3/3 with no successful rebuild. [E4] [E17] [E6]

## Impact
finance.revenue_daily for 2026-12-15 currently reports revenue_usd of 358,055,631.94 for INR (approx. 4312x the ~50k of prior days) and similarly wrong EUR/GBP values, because the 2026-12-15 FX rates are inverted; the DQ task failed and the 03:00Z SLA is breached. If unaddressed, the Looker finance dashboard and the 06:00Z CFO daily email will present grossly inflated revenue for 2026-12-15. No source data was lost: raw.orders is intact and the fix is to correct the 2026-12-15 rates and rebuild the table. [E17] [E5] [E19]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: finance.revenue_daily is a tier-1 table whose SLA (previous day built by 03:00Z with DQ passing) is breached and still unmet at 03:45Z; the wrong revenue_usd values are what the tier-1 Looker finance dashboard and the 06:00Z CFO daily email read, so customer/executive-facing financial data is wrong with ongoing impact. [E3] [E1] [E17]

## Causal chain
1. Vendor notice VN-5 states that in OpenFX v2 /latest returns rates as units of each symbol per 1 unit of the base currency (base defaults to USD), with field names unchanged. (2026-11-20T12:00:00Z) [E19]
2. Commit 44475a7a33c2 switches fx-sync to api_version v2 and the URL to base=USD, while the code comment still assumes the response is USD per 1 unit of each currency. (2026-12-15T14:52:00Z) [E10] [E20]
3. Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
4. The 2026-12-16 run fetches v2 rates and writes 4 rows to ref.fx_rates for rate_date 2026-12-15 with inverted values (INR=84.38819, EUR=0.92472, GBP=0.78788). (2026-12-16T00:49:21Z) [E15] [E16]
5. finance_daily builds finance.revenue_daily multiplying amount_local by the inverted rate_to_usd, so 2026-12-15 INR revenue_usd becomes 358,055,631.94. (2026-12-16T02:04:12Z) [E14] [E17]
6. The DQ check revenue_total_vs_28d_median fails 3/3 (ratio 4312.89 > 3.0), the DAG run fails, and the ratio metric stays at 4312.89, firing alert DQ-20261216-0320 at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v1 retirement and that v2 rates are quoted as units of each symbol per 1 unit of base currency. | E19 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 migrates fx-sync to the OpenFX v2 endpoint with base=USD. | E10 |
| 2026-12-15T15:40:00Z | Image fx-sync:2026.12.15-1 deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 rows to ref.fx_rates for rate_date 2026-12-15 with inverted rates (INR=84.38819). | E15 |
| 2026-12-16T02:04:12Z | finance.revenue_daily built for 2026-12-15 with INR revenue_usd 358,055,631.94. | E17 |
| 2026-12-16T02:10:08Z | First DQ check failure for revenue_total_vs_28d_median (ratio 4312.89 > 3.0). | E5 |
| 2026-12-16T02:22:08Z | Third and final DQ attempt fails; task dq_revenue ends in state failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on the revenue ratio metric. | E1 |

## Hypotheses considered
- **SUPPORTED**: Our fx-sync v2 migration (commit 44475a7a33c2) changed the request to base=USD but kept the v1 assumption that rates are USD per 1 unit of local currency, so ref.fx_rates for 2026-12-15 holds inverted rates and revenue_usd is inflated.. The diff changes the URL to base=USD while the code comment still assumes USD per local unit; VN-5 says v2 returns units of symbol per 1 base unit; the written rates are exact reciprocals of prior days (INR 84.38819 vs ~0.01185) and the inflated revenue_usd follows arithmetically. [E10] [E19] [E16]
- **REFUTED**: raw.orders for 2026-12-15 is abnormal (duplicate or inflated source records), i.e. a source data-quality problem.. raw.orders for 2026-12-15 has normal row counts, distinct order_ids equal to row counts, and local sums in line with prior days (INR 4,242,959.02 vs 4.5-4.9M). [E18]
- **REFUTED**: The DQ failure is a monitoring artefact and finance.revenue_daily is actually correct.. The table itself holds revenue_usd 358,055,631.94 for 2026-12-15 INR while revenue_local is 4,242,959.02, so the stored value is genuinely wrong. [E17]
- **REFUTED**: The Cloud Run asia-south1 job start-latency event (00:20-01:05Z) delayed fx-rates-sync and caused stale or missing FX rates.. The job started late but completed successfully and wrote all 4 rows for rate_date 2026-12-15; the problem is the values written, not missing or stale rates. [E8] [E15]

## Confidence and gaps
The causal chain is directly evidenced: the code diff, the vendor notice describing the v2 rate semantics, the inverted rate values written to ref.fx_rates, and the resulting inflated revenue_usd in finance.revenue_daily all line up, and competing explanations (source data, monitoring artefact, Cloud Run latency) are refuted by warehouse queries and logs.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 50; root_cause.summary: 0.01185; hypotheses_considered[0]: 0.01185; hypotheses_considered[1]: 4.5

Playbooks used: schema_contract, data_quality_source, other, gcp_service, application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-16T03:20:00Z"
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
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
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
- **E14** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E15** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 20})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E16** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-11' ORDER BY currency, rate_date", 'max_rows': 60})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E17** (query_warehouse {'sql': "SELECT order_date, currency, orders, ROUND(revenue_local,2) AS revenue_local, ROUND(revenue_usd,2) AS revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-11' ORDER BY order_date, currency", 'max_rows': 60})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94
- **E18** (query_warehouse {'sql': "SELECT order_date, currency, COUNT(*) AS n, ROUND(SUM(amount_local),2) AS local_sum, COUNT(DISTINCT order_id) AS distinct_orders FROM raw.orders WHERE order_date >= DATE '2026-12-11' GROUP BY 1,2 ORDER BY 1,2", 'max_rows': 60})
  > 2026-12-15 | INR | 78 | 4242959.02 | 78
- **E19** (search_tickets {'query': 'openfx v2 fx rates', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.
- **E20** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.

## Usage
LLM calls: 10, input tokens: 148928, output tokens: 18372, tool calls: 23 (triage 11), wall time: 72.5s.
