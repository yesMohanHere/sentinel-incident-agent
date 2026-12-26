# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is ~4312x the 28-day median (total_usd 358,080,191.62 vs median 83,025.52), the DQ check revenue_total_vs_28d_median fails on all retries, and the alerting metric custom.googleapis.com/dq/revenue_ratio_to_median stays at 4312.89 from 02:15Z through 03:45Z. |
| **Why** | OpenFX v2 changed the meaning of the rates field: /latest now returns units of each symbol per 1 unit of base (USD) instead of the value of 1 unit of the symbol in the quote currency, with field names unchanged. fx-rates-sync was migrated to v2 (commit 44475a7a, deployed 15:40Z) with parsing left as is, so the 2026-12-15 rates were written to ref.fx_rates inverted (INR 84.38819 instead of approx. 0.01185, EUR 0.92472 instead of approx. 1.08, GBP 0.78788 instead of approx. 1.27) and revenue_daily multiplied local amounts by them. |
| **What to change** | Code change: In jobs/fx_sync/main.py, invert the OpenFX v2 rates when parsing (v2 returns units of each symbol per 1 USD, but ref.fx_rates.rate_to_usd is USD per 1 unit of local currency), then correct the four 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s), 1 quote(s) re-aligned to source text |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

In jobs/fx_sync/main.py, invert the OpenFX v2 rates when parsing (v2 returns units of each symbol per 1 USD, but ref.fx_rates.rate_to_usd is USD per 1 unit of local currency), then correct the four 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. [E19] [E16] [E24]

Why this fixes it: The v2 migration (commit 44475a7a, CHG-203) kept the v1 parsing while the vendor changed the units of the rates field, so fx-rates-sync wrote inverted rates for rate_date 2026-12-15 and sql/revenue_daily.sql multiplied local amounts by them. Inverting the rate in fetch_rates restores the documented rate_to_usd contract (USD per 1 unit of local currency) while keeping the v2 endpoint that must be adopted before the v1 sunset; the stored inverted rows and the revenue table built from them are then repaired by an in-place update and a full rebuild from raw.orders.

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
+    # OpenFX v2 returns units of each symbol per 1 unit of base (USD); rate_to_usd is the inverse.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Map the v2 payload to the rate_to_usd contract (USD per 1 unit of local currency). USD stays 1.0 because 1/1.0 = 1.0. config/fx_sync.yaml keeps api_version: v2, which is required before the v1 sunset.

Confirm first:

- [ ] Confirm ref.fx_rates has exactly 4 rows for rate_date 2026-12-15 before running the UPDATE.
- [ ] Confirm no other consumer reads ref.fx_rates directly and would be affected by the corrected 2026-12-15 rows.

### Steps for the engineer

1. Review the one-line parsing change in jobs/fx_sync/main.py and confirm config/fx_sync.yaml still has api_version: v2 (no config edit needed).
2. Build and deploy a new fx-rates-sync image from the commit; do not re-run the job to repair data, because it appends rows on every run and derives rate_date from utcnow()-1d.
3. Confirm ref.fx_rates has exactly 4 rows for rate_date 2026-12-15 (INR, EUR, GBP, USD) and then correct them in place: UPDATE ref.fx_rates SET rate_to_usd = 1.0 / rate_to_usd WHERE rate_date = DATE '2026-12-15' AND currency IN ('INR','EUR','GBP'); leave USD at 1.0.
4. Re-run the build_revenue task of the failed finance_daily run (sql/revenue_daily.sql is CREATE OR REPLACE TABLE over raw.orders joined to ref.fx_rates, so one run rebuilds all order dates and is safe to repeat).
5. Re-run the dq_revenue task (CALL ops.run_dq('revenue_daily')) and confirm the check passes before the 06:00Z CFO email and finance dashboard read the table; if it still fails, hold the email and roll back the image to fx-sync:2026.11.02-3.

### Impact of the change

fx-rates-sync will write rate_to_usd in the documented units for all future days, and finance.revenue_daily for 2026-12-15 will show correct USD revenue for INR, EUR and GBP (about 50,280, 8,725 and 5,091 instead of 358,055,631.94, 7,460.65 and 3,160.55). Without the change, every subsequent day's rates are inverted and the DQ check keeps failing, so the 06:00Z CFO email and finance dashboard serve wrong figures.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The UPDATE inverts a row that was already correct (e.g. if a v1 run had written 2026-12-15) or hits more than the 4 expected rows. | low | Check the 4 rows for rate_date 2026-12-15 first and restrict the UPDATE to currency IN ('INR','EUR','GBP'); USD is excluded. |
| Re-running fx-rates-sync to repair data appends duplicate rows and writes the current day's rate under yesterday's date. | medium | Do not re-run the job for the repair; correct ref.fx_rates in place and rebuild finance.revenue_daily from raw.orders. |
| The 06:00Z CFO email or finance dashboard reads finance.revenue_daily before the rebuild completes. | medium | Complete the UPDATE, build_revenue and dq_revenue before 06:00Z; if the DQ check still fails, hold the email per RB-11. |
| The new image is deployed but the next scheduled run still writes inverted rates if the change is not in the deployed commit. | low | Verify the deployed image is built from the commit containing the inversion and check the next run's logged rates (INR around 0.0118, EUR around 1.08). |

### How to validate it

| Check | Expected |
|---|---|
| SELECT currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = DATE '2026-12-15' | INR about 0.011850, EUR about 1.08142, GBP about 1.26923, USD 1.0 |
| SELECT currency, revenue_usd FROM finance.revenue_daily WHERE order_date = DATE '2026-12-15' | INR about 50,280, EUR about 8,725, GBP about 5,091, total about 83k instead of 358,080,191.62 |
| dq_revenue task result and custom.googleapis.com/dq/revenue_ratio_to_median | revenue_total_vs_28d_median passes and the ratio is about 1.0, well below 3.0 |
| Next fx-rates-sync run log line 'rates: ...' | INR around 0.0118, EUR around 1.08, GBP around 1.27, USD 1.0 |

### Rollback

Redeploy the previous image fx-sync:2026.11.02-3 (v1, still live until 2027-01-31) and revert the parsing commit; the ref.fx_rates and finance.revenue_daily repairs are re-derivable by re-running the UPDATE and build_revenue.

Roll back when: The next fx-rates-sync run logs rates that are still inverted or clearly wrong (e.g. INR > 1), or dq_revenue still fails after the rebuild with a ratio above 3.0.

### Alternatives not chosen

- Raise fail_if_ratio_above in dq/checks.yaml or add retries: The data is wrong, not the threshold; the check is correctly detecting inverted rates and would hide the defect.
- Revert to the v1 endpoint: v1 is retired on 2027-01-31, so the migration must happen anyway; only the units mapping was wrong.
- Re-run fx-rates-sync to overwrite the bad rows: The job appends rows on every run and derives rate_date from utcnow()-1d, so it would duplicate rows and write the wrong date.

### Later

- Code change: Make fx-rates-sync idempotent (MERGE or delete-then-insert per rate_date) and take the rate date as a parameter instead of utcnow()-1d, so a re-run neither duplicates rows nor writes the wrong date.
- Code change: Add a staging assertion or unit test on the magnitude of fetched rates (e.g. INR < 1, EUR around 1.1) so a vendor convention change fails the job instead of the DQ check.
- Escalate: Confirm with OpenFX (VN-5) that v2 /latest is quoted per 1 USD and that USD=1.0 is guaranteed; recovery does not depend on their answer.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Check by hand:

- The steps repeat a run. Not every job is safe to repeat: jobs/fx_sync/main.py adds rows each time it runs, and uses the current time. Check for rows of the same period before and after.

Figures not found in the evidence: recommendation.impact: 50,280; recommendation.impact: 8,725; recommendation.impact: 5,091; recommendation.validation[0].expected: 0.011850; recommendation.validation[0].expected: 1.08142; recommendation.validation[0].expected: 1.26923; recommendation.validation[1].expected: 50,280; recommendation.validation[1].expected: 8,725; recommendation.validation[1].expected: 5,091; recommendation.validation[1].expected: 83

## Root cause
OpenFX v2 changed the meaning of the rates field: /latest now returns units of each symbol per 1 unit of base (USD) instead of the value of 1 unit of the symbol in the quote currency, with field names unchanged. fx-rates-sync was migrated to v2 (commit 44475a7a, deployed 15:40Z) with parsing left as is, so the 2026-12-15 rates were written to ref.fx_rates inverted (INR 84.38819 instead of approx. 0.01185, EUR 0.92472 instead of approx. 1.08, GBP 0.78788 instead of approx. 1.27) and revenue_daily multiplied local amounts by them. [E19] [E10] [E10]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-sync to the OpenFX v2 endpoint, deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E16] [E16]

## Detection
The abnormal condition is still present at 03:45Z, the DQ task failed all three attempts, and the tier-1 revenue table contains wrong USD values for 2026-12-15 that the 06:00Z CFO email and finance dashboard will read unless someone acts. [E5] [E1] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still pinned at 4312.89 at the investigation clock, the 2026-12-16 02:00Z run ended failed, and finance.revenue_daily still holds wrong USD revenue for 2026-12-15. [E4] [E6] [E17]

## Impact
finance.revenue_daily for 2026-12-15 is wrong for every non-USD currency: INR revenue_usd is 358,055,631.94 instead of approx. 50,280 (local 4,242,959.02 divided by 84.388), EUR 7,460.65 instead of approx. 8,725 and GBP 3,160.55 instead of approx. 5,091; USD rows are unaffected. The DQ task failed 3/3 and the run is failed, so the 03:00Z SLA is breached and the 06:00Z CFO email and finance dashboard would be served wrong figures unless the rate rows are corrected and the day rebuilt. raw.orders is intact, so no source data is lost. [E17] [E17] [E6]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily is wrong for 2026-12-15 in all non-USD currencies, its DQ check is failing (SLA: previous day built by 03:00Z with DQ checks passing), and the tier-1 finance dashboard and the 06:00Z CFO daily email read this table; the runbook explicitly warns not to let the CFO email go out with a failed check. [E3] [E19] [E17]

## Causal chain
1. Vendor notice VN-5 states that OpenFX v2 returns rates as units of each symbol per 1 unit of base (USD), the inverse of v1's quote-currency convention, with field names unchanged. (2026-11-20T12:00:00Z) [E19]
2. Commit 44475a7a switches fx-sync to v2 (base=USD) and keeps the parsing unchanged, assuming the response shape is unchanged; deployed as fx-sync:2026.12.15-1. (2026-12-15T15:40:00Z) [E10] [E7]
3. The 2026-12-16 execution requests the v2 endpoint and receives inverted rates (INR=84.38819, EUR=0.92472, GBP=0.78788) and writes them to ref.fx_rates as rate_to_usd for rate_date 2026-12-15. (2026-12-16T00:49:17Z) [E14] [E14] [E14]
4. build_revenue joins raw.orders to ref.fx_rates and multiplies amount_local by the inverted rate_to_usd, producing revenue_usd 358,055,631.94 for INR on 2026-12-15. (2026-12-16T02:04:12Z) [E15] [E17]
5. dq_revenue fails the revenue_total_vs_28d_median check on all three attempts (ratio 4312.89 > 3.0) and the DQ metric stays at 4312.89, firing alert DQ-20261216-0320. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v1 retirement and the changed v2 rate convention (units of symbol per 1 unit of base). | E19 |
| 2026-12-15T14:52:00Z | Commit 44475a7a merges the fx-sync migration to OpenFX v2 (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | fx-rates-sync deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:49:17Z | fx-rates-sync logs the inverted v2 rates EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0. | E14 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 rows to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:12Z | build_revenue rebuilds finance.revenue_daily with the inverted rates; INR revenue_usd becomes 358,055,631.94. | E17 |
| 2026-12-16T02:10:08Z | dq_revenue first attempt fails the revenue_total_vs_28d_median check (ratio 4312.89). | E5 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on custom.googleapis.com/dq/revenue_ratio_to_median > 3 for 5 minutes. | E1 |

## Hypotheses considered
- **SUPPORTED**: OpenFX v2 changed the meaning of the rates field (units of symbol per 1 USD instead of USD per unit of symbol) and fx-sync kept parsing unchanged, so ref.fx_rates holds inverted rates for 2026-12-15 and revenue_usd is wrong.. VN-5 documents the semantic change; the job logs and ref.fx_rates rows for 2026-12-15 are the exact inverses of prior days (INR 84.38819 vs 0.01184), and revenue_daily multiplies local amounts by them. [E19] [E16] [E16]
- **REFUTED**: A defect in our own sql/revenue_daily.sql or fx_sync code mis-applies the rate (e.g. multiplies instead of divides).. revenue_daily.sql correctly multiplies by rate_to_usd, which is documented as USD per 1 unit of local currency; the code was unchanged and the stored rate values themselves are inverted. [E15] [E15]
- **REFUTED**: The Cloud Run asia-south1 job-start latency event (00:20-01:05Z) delayed fx-rates-sync and caused the inflated revenue.. The provider notice says executions were not lost and completed normally; fx-rates-sync started late at 00:49Z but succeeded and wrote the inverted rates, which is the actual cause. [E8] [E14]
- **REFUTED**: raw.orders for 2026-12-15 is duplicated or inflated, raising the total independently of FX.. raw.orders for 2026-12-15 has normal order counts and local amounts (INR 78 orders, 4,242,959.02 local) in line with prior days; the inflation appears only after the FX join. [E18] [E18]

## Confidence and gaps
The vendor notice, the job log values, the stored ref.fx_rates rows, the revenue_daily rows and the DQ error all agree on the inverted-rate mechanism, and the competing explanations (raw data, SQL, Cloud Run latency) were each checked and refuted.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 50,280; impact: 8,725; impact: 5,091; root_cause.summary: 0.01185

Playbooks used: schema_contract, application_code_defect, gcp_service, data_quality_source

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
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
  > last=4312.89 at 2026-12-16T03:45:00Z
  > in window: min=0.86 max=4312.89 mean=1161.79 last=4312.89 at 2026-12-16T03:45:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > finance_daily.dq_revenue failed: 1
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > +    url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > Response shape is unchanged (rates keyed by currency),
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 30})
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
  > Execution completed successfully
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
- **E16** (query_warehouse {'sql': "SELECT 'fx' AS src, rate_date::VARCHAR AS k, currency, rate_to_usd AS v1, NULL AS v2, source AS s, loaded_at::VARCHAR AS t FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-12' ORDER BY rate_date, currency", 'max_rows': 60})
  > fx | 2026-12-15 | INR | 84.38819 | None | openfx | 2026-12-16 00:49:21+00
  > fx | 2026-12-14 | INR | 0.01184 | None | openfx | 2026-12-15 00:31:17+00
- **E17** (query_warehouse {'sql': "SELECT order_date::VARCHAR AS d, currency, orders, revenue_local, revenue_usd, built_at::VARCHAR AS built FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-12' ORDER BY order_date, currency", 'max_rows': 60})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00
- **E18** (query_warehouse {'sql': "SELECT order_date::VARCHAR AS d, currency, COUNT(*) AS n, SUM(amount_local) AS local, MIN(amount_local) AS mn, MAX(amount_local) AS mx FROM raw.orders WHERE order_date >= DATE '2026-12-13' GROUP BY 1,2 ORDER BY 1,2", 'max_rows': 60})
  > 2026-12-15 | INR | 78 | 4242959.0200000005 | 16923.79 | 97901.72
  > 2026-12-14 | INR | 82 | 4847451.110000002 | 17570.04 | 98550.87
- **E19** (search_tickets {'query': 'openfx fx rate v2', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD). v1 returned the value of 1 unit of each symbol in the quote currency. Field names are unchanged.
  > Do not let the 06:00Z CFO email go out with a failed check.
  > API v1 will be retired on 2027-01-31; please migrate to v2.
- **E24** (repo_read_file {'path': 'docs/glossary.md'})
  > rate_to_usd: USD per 1 unit of local currency

## Usage
LLM calls: 9, input tokens: 120178, output tokens: 15517, tool calls: 24 (triage 11), wall time: 61.9s.
