# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The DQ metric revenue_ratio_to_median for finance.revenue_daily jumped from 0.86 to 4312.89 at 02:15Z and stayed there; the finance_daily dq_revenue task failed 3/3 tries reporting total_usd=358,080,191.62 vs median_28d=83,025.52 for order_date 2026-12-15. |
| **Why** | Commit 44475a7a33c2 migrated fx-rates-sync to OpenFX v2 (?base=USD) but kept the v1 assumption that the returned rates are USD per 1 unit of local currency; v2 returns units of each symbol per 1 USD, so the stored rate_to_usd values for 2026-12-15 are the reciprocal of the true rates and revenue_daily multiplies local amounts by them. |
| **What to change** | Code change: Invert the OpenFX v2 rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 local unit again, then replace the four inverted 2026-12-15 rows in ref.fx_rates and re-run finance_daily to rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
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

Invert the OpenFX v2 rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 local unit again, then replace the four inverted 2026-12-15 rows in ref.fx_rates and re-run finance_daily to rebuild finance.revenue_daily. [E18] [E15] [E12]

Why this fixes it: Commit 44475a7a33c2 moved fx-rates-sync to the v2 endpoint (?base=USD) but kept the v1 assumption that the response is USD per 1 local unit. Per vendor notice VN-5, v2 returns units of each symbol per 1 USD, so the stored 2026-12-15 rates are reciprocals (INR 84.38819 instead of ~0.01185) and revenue_daily multiplies local amounts by them, producing the 358,080,191.62 total the DQ check rejected. The migration must stay (v1 retires 2027-01-31), so the fix keeps v2 and corrects the parsing; the bad rate rows and the derived revenue rows are then rebuilt from source.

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
+    # OpenFX v2 returns units of each symbol per 1 unit of base (USD), so invert
+    # to get USD per 1 unit of each currency, which is what rate_to_usd means.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Keep the v2 endpoint and base=USD, but convert the v2 quote (local units per 1 USD) into rate_to_usd (USD per 1 local unit) by taking the reciprocal, matching the semantics sql/revenue_daily.sql and ref.fx_rates already assume.

Confirm first:

- [ ] Confirm the 06:00Z CFO email has not yet been sent, or that finance on-call can suppress it until the rebuild lands.
- [ ] Confirm no other day's ref.fx_rates rows were written by the v2 image (only the 2026-12-15 rows loaded at 2026-12-16 00:49:21Z are inverted).

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml stays at api_version: v2 and sql/revenue_daily.sql and dq/checks.yaml are unchanged.
2. Run the fixed job in staging and confirm it writes INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0 (reciprocals of the bad values, consistent with the 2026-12-14 rates 0.01184 / 1.084907 / 1.268406).
3. Deploy the fixed image before the next scheduled fx-rates-sync run (the job runs once daily just after midnight UTC) so no further day is written inverted.
4. Repair ref.fx_rates for rate_date 2026-12-15 only: replace the four rows loaded at 2026-12-16 00:49:21Z with the corrected reciprocals (MERGE/upsert on rate_date, currency, or delete just those four rows and re-run the fixed job before the next daily run). Do not re-run the job without removing them first, since it appends.
5. Verify SELECT * FROM ref.fx_rates WHERE rate_date = '2026-12-15' returns exactly 4 rows with INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0.
6. Re-run the finance_daily DAG (build_revenue then dq_revenue) so finance.revenue_daily is rebuilt from raw.orders; confirm dq_revenue passes, revenue_ratio_to_median returns to ~1, and 2026-12-15 INR revenue_usd is ~50k, before the 06:00Z CFO email.

### Impact of the change

fx-rates-sync will again write rate_to_usd as USD per 1 local unit, so ref.fx_rates and finance.revenue_daily are correct for 2026-12-15 and future days; the finance dashboard and the 06:00Z CFO email stop showing a ~7000x INR revenue spike. If nothing is done, the inverted rates persist and every subsequent day is written wrong too.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-running fx-rates-sync without first removing the four 2026-12-15 rows duplicates them, and the join in sql/revenue_daily.sql then double-counts revenue. | medium | Replace or delete the four rate_date = '2026-12-15' rows before any re-run, and verify the row count is exactly 4 per currency for that date. |
| The corrected 2026-12-15 total still trips revenue_total_vs_28d_median, or the 06:00Z CFO email goes out before the rebuild lands. | medium | Rebuild and check dq_revenue before 06:00Z; if the corrected total still fails the check, stop and escalate to #fin-data-oncall rather than loosening the threshold. |
| The next scheduled fx-rates-sync run fires before the fixed image is deployed and writes another inverted day. | low | Deploy the fix before the next daily fx-rates-sync run (just after midnight UTC) and check the logged rates for that run. |

### How to validate it

| Check | Expected |
|---|---|
| Staging run of the fixed fx-rates-sync job | Logs show INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0, in line with the 2026-12-14 rates. |
| SELECT * FROM ref.fx_rates WHERE rate_date = '2026-12-15' | Exactly 4 rows, INR ~0.01185, EUR ~1.08141, GBP ~1.26923, USD 1.0. |
| finance_daily dq_revenue task after the rebuild | Task succeeds; revenue_ratio_to_median returns to ~1 instead of 4312.89. |
| SELECT currency, revenue_usd FROM finance.revenue_daily WHERE order_date = '2026-12-15' | INR revenue_usd ~50k (4,242,959.02 x 0.01185), EUR ~8.7k, GBP ~5.1k, total ~83k, not 358,080,191.62. |

### Rollback

Revert the one-line change in jobs/fx_sync/main.py and redeploy the previous image; restore the four ref.fx_rates rows for rate_date 2026-12-15 to their pre-fix values if the corrected rates are disputed, then re-run finance_daily.

Roll back when: The corrected 2026-12-15 rates disagree with the vendor's published close, or dq_revenue still fails after the rebuild with the corrected rates.

### Alternatives not chosen

- Roll back to the OpenFX v1 endpoint (?quote=USD) instead of fixing the parser.: v1 is retired on 2027-01-31 per VN-5, so the migration has to happen anyway; reverting only postpones the same breakage.
- Raise fail_if_ratio_above in dq/checks.yaml to let the 2026-12-15 total pass.: The data is wrong by ~7000x; loosening the check hides the defect and leaves the CFO email and dashboard wrong.
- Manually edit finance.revenue_daily rows for 2026-12-15.: The table is CREATE OR REPLACE from raw.orders; fixing the rates and re-running the DAG rebuilds it from source and is repeatable.

### Later

- Code change: Add a unit test for fetch_rates using the v2 payload that broke this (INR 84.38819 -> 0.01185); the repository has no test suite today.
- Configuration change: Add a magnitude sanity check to dq/checks.yaml (e.g. INR rate_to_usd < 1) so an inverted rate fails at load time instead of at revenue.
- Code change: Make the fx-rates-sync write an upsert/MERGE on (rate_date, currency) so re-runs are idempotent, and add a value assertion to the vendor-migration change checklist.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 7000; recommendation.steps[1]: 1.08141; recommendation.steps[1]: 1.26923; recommendation.steps[4]: 1.08141; recommendation.steps[4]: 1.26923; recommendation.steps[5]: 50; recommendation.validation[0].expected: 1.08141; recommendation.validation[0].expected: 1.26923; recommendation.validation[1].expected: 1.08141; recommendation.validation[1].expected: 1.26923; recommendation.validation[3].expected: 50; recommendation.validation[3].expected: 8.7; recommendation.validation[3].expected: 5.1; recommendation.alternatives[1].why_not: 7000

## Root cause
Commit 44475a7a33c2 migrated fx-rates-sync to OpenFX v2 (?base=USD) but kept the v1 assumption that the returned rates are USD per 1 unit of local currency; v2 returns units of each symbol per 1 USD, so the stored rate_to_usd values for 2026-12-15 are the reciprocal of the true rates and revenue_daily multiplies local amounts by them. [E10] [E15] [E18]

**Trigger:** commit 44475a7a33c2 (fx-sync: migrate to OpenFX v2 endpoint), deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E12] [E12] [E13]

## Detection
Wrong FX rates loaded for 2026-12-15 inflated INR revenue_usd by ~7000x, the DQ check failed and the bad rows are still live in the tier-1 table ahead of the 06:00Z CFO email; someone must fix the rates and rebuild the day. [E5] [E1] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The ratio metric is still at 4312.89 at the investigation clock, the DQ task failed all three tries and the wrong 2026-12-15 revenue rows remain in the tier-1 table read by the finance dashboard. [E4] [E6] [E13]

## Impact
finance.revenue_daily for 2026-12-15 is wrong: INR revenue_usd is 358,055,631.94 instead of ~50k (rate inverted), EUR and GBP are understated (7460.65 and 3160.55), total 358,080,191.62; the DQ task failed and the run is not made good. The finance dashboard and the 06:00Z CFO email will show a ~7000x revenue spike unless the rates are corrected and the day rebuilt. [E13] [E13] [E18]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR overstated ~7000x), its DQ check is failing so the 'DQ checks passing' SLA is breached, the tier-1 finance dashboard reads the table directly and the 06:00Z CFO email is at risk; the condition is still ongoing at 03:45Z. [E3] [E13] [E1]

## Causal chain
1. fx-rates-sync was migrated to the OpenFX v2 endpoint (?base=USD) while the parser kept the v1 semantics comment that rates are USD per 1 local unit. (2026-12-15T14:52:00Z) [E10] [E15]
2. The new image fx-sync:2026.12.15-1 ran at 00:49Z and wrote the v2 rates (units of local currency per 1 USD) into ref.fx_rates as rate_to_usd for 2026-12-15: INR 84.38819, EUR 0.92472, GBP 0.78788. (2026-12-16T00:49:21Z) [E19] [E12]
3. finance_daily build_revenue joined raw.orders to the inverted rates and computed revenue_usd = amount_local * rate_to_usd, giving INR 358,055,631.94 and total 358,080,191.62. (2026-12-16T02:04:08Z) [E14] [E13]
4. dq_revenue failed the 28-day median check on all three tries and the ratio metric stayed at 4312.89, firing the alert. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 | E7 |
| 2026-12-15T15:40:00Z | fx-rates-sync deployed with image fx-sync:2026.12.15-1 | E7 |
| 2026-12-16T00:49:21Z | fx-sync writes 4 inverted rates for rate_date 2026-12-15 into ref.fx_rates | E12 |
| 2026-12-16T02:04:08Z | finance_daily build_revenue succeeds, writing the inflated revenue_usd | E17 |
| 2026-12-16T02:10:08Z | dq_revenue fails the 28-day median check (try 1/3) | E5 |
| 2026-12-16T02:15:00Z | revenue_ratio_to_median metric jumps to 4312.89 | E4 |
| 2026-12-16T02:22:08Z | dq_revenue fails on try 3/3 and the task is marked failed | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires | E1 |

## Hypotheses considered
- **SUPPORTED**: fx-rates-sync v2 migration stores v2 rates (units of local currency per 1 USD) as rate_to_usd, inverting EUR/GBP/INR rates and inflating revenue_usd for 2026-12-15.. ref.fx_rates 2026-12-15 holds the reciprocal of prior days' rates (INR 84.38819 vs 0.01184) loaded by the new image, and revenue_daily multiplies local amounts by them, reproducing the exact DQ total. [E12] [E12] [E14]
- **SUPPORTED**: OpenFX v2 changed the meaning of the rates field (VN-5) and our parser assumed unchanged semantics.. VN-5 states v2 returns units of each symbol per 1 unit of base currency while field names are unchanged; the code comment still asserts USD per 1 unit of each currency. [E18] [E15]
- **REFUTED**: raw.orders for 2026-12-15 contains duplicate or inflated source records.. raw.orders for 2026-12-15 has normal order counts and local amounts (78 INR orders, 4,242,959.02 local) with no duplicate order_ids; the inflation appears only after the FX join. [E20] [E20]
- **REFUTED**: Cloud Run asia-south1 job start latency (00:20-01:05Z) delayed fx-sync and caused the bad revenue build.. The event only delayed job start; fx-sync still completed at 00:49Z inside the 01:00Z SLA and wrote 4 rows, and a delay cannot invert rate values. [E8] [E19]

## Confidence and gaps
The inverted rates are directly visible in ref.fx_rates, the v2 contract change is documented in VN-5, the code comment and URL diff explain the mechanism, and the SQL multiplication reproduces the exact DQ failure total; raw.orders and the Cloud Run event are ruled out.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 7000; impact: 50; impact: 7000; severity_rationale: 7000

Playbooks used: application_code_defect, schema_contract, data_quality_source, gcp_service, auth_permissions_connectivity

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > 2026-12-16T02:15:00Z 4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > finance_daily.dq_revenue failed: 1
  > try_number=3 | state=failed | duration_s=61
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > +    url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
  > 2026-12-14 | INR | 0.01184 | openfx | 2026-12-15 00:31:17+00:00
- **E13** (query_warehouse {'sql': "SELECT order_date, currency, SUM(revenue_local) AS rev_local, SUM(revenue_usd) AS rev_usd, COUNT(*) n FROM finance.revenue_daily WHERE order_date >= '2026-12-10' GROUP BY 1,2 ORDER BY 1 DESC, 2"})
  > 2026-12-15 | INR | 4242959.02 | 358055631.94 | 1
  > 2026-12-15 | EUR | 8068.01 | 7460.65 | 1
- **E14** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E15** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E17** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-15T00:00:00Z', 'limit': 20})
  > start=2026-12-16T02:00:08Z | end=2026-12-16T02:04:08Z | dag_id=finance_daily | task_id=build_revenue
- **E18** (search_tickets {'query': 'openfx OR fx_rates OR fx-sync', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.
- **E19** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T00:00:00Z', 'limit': 15})
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
  > Wrote 4 rows to ref.fx_rates for rate_date \<n\>-12-15
- **E20** (query_warehouse {'sql': "SELECT order_date, currency, COUNT(*) orders, SUM(amount_local) amt_local, COUNT(DISTINCT order_id) uniq FROM raw.orders WHERE order_date >= '2026-12-12' GROUP BY 1,2 ORDER BY 1 DESC, 2"})
  > 2026-12-15 | INR | 78 | 4242959.0200000005 | 78
  > 2026-12-14 | INR | 82 | 4847451.110000002 | 82

## Usage
LLM calls: 12, input tokens: 169906, output tokens: 17635, tool calls: 23 (triage 11), wall time: 69.6s.
