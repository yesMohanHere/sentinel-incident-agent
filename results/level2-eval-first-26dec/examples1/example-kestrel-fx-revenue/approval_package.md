# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | Daily USD revenue for 2026-12-15 in finance.revenue_daily is ~4313x its 28-day median (total_usd 358,080,191.62 vs median 83,025.52); the DQ check revenue_total_vs_28d_median failed on all three tries and the DQ ratio metric has been pinned at 4312.89 since 02:15Z. |
| **Why** | The fx-sync job was migrated to OpenFX v2, where /latest?base=USD returns rates as units of local currency per 1 USD (INR 84.38819, EUR 0.92472, GBP 0.78788), but the job wrote those values unchanged into ref.fx_rates.rate_to_usd, which the contract defines as USD per 1 unit of local currency. sql/revenue_daily.sql multiplies amount_local by rate_to_usd, so the 2026-12-15 INR revenue was multiplied by 84.39 instead of 0.01184 and EUR/GBP were divided by their true rates. |
| **What to change** | Code change: Invert the OpenFX v2 quotes in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency again, deploy before the next fx-sync run, then correct the 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**WAITING FOR A DECISION.** Waiting for an engineer. Nothing has been changed.


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Invert the OpenFX v2 quotes in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency again, deploy before the next fx-sync run, then correct the 2026-12-15 rows in ref.fx_rates and rebuild finance.revenue_daily. [E19] [E14] [E16]

Why this fixes it: The contract is unchanged and correct: docs/glossary.md defines rate_to_usd as USD per 1 unit of local currency and sql/revenue_daily.sql multiplies amount_local by it. OpenFX v2 /latest?base=USD returns units of local currency per 1 USD, so the producer wrote the reciprocal of what the contract requires. Inverting the fetched rates in fetch_rates restores the contract while keeping the v2 endpoint that must be adopted before the v1 sunset; the reader and the DQ threshold stay untouched. The already-written 2026-12-15 rates and the revenue rows built from them are then repaired from source.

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
+    # OpenFX v2 returns units of each currency per 1 USD; rate_to_usd is USD per 1 unit.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Invert the v2 quote so rate_to_usd is USD per 1 unit of local currency, as ref.fx_rates and sql/revenue_daily.sql expect. USD stays 1.0 (1/1.0), so no special case is needed.

Confirm first:

- [ ] Confirm no other job or BI model reads ref.fx_rates assuming the v2 direction (only sql/revenue_daily.sql reads it in this repository).
- [ ] Confirm ref.fx_rates has exactly one row per currency for 2026-12-15 before the UPDATE (verified: 1 row each for EUR, GBP, INR, USD).
- [ ] Confirm the 2026-12-15 OpenFX v2 rates are the correct close for that date apart from the inversion (they are exact reciprocals of the stored values and consistent with 2026-12-14).

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml still has api_version: v2 (it does) and that no other file reads ref.fx_rates with the v2 direction.
2. Build and deploy the image the same way CHG-203 did (fx-sync:2026.12.16-1) before the next scheduled fx-sync run, so the 2026-12-16 rates are not written inverted too.
3. Correct the four 2026-12-15 rows in ref.fx_rates in place (do NOT re-run the job for this date: it appends via insert_rows_json and would create duplicate rows for 2026-12-15): UPDATE ref.fx_rates SET rate_to_usd = ROUND(1.0 / rate_to_usd, 6) WHERE rate_date = DATE '2026-12-15' AND currency IN ('INR','EUR','GBP');
4. Verify ref.fx_rates for 2026-12-15 now reads INR ~0.01185, EUR ~1.081408, GBP ~1.26923, USD 1.0, consistent with 2026-12-14 (INR 0.01184, EUR 1.084907, GBP 1.268406).
5. Rebuild finance.revenue_daily from source by triggering the finance_daily DAG (build_revenue then dq_revenue); build_revenue is CREATE OR REPLACE TABLE from raw.orders JOIN ref.fx_rates, so it is a full idempotent rebuild and no rows need deleting.
6. Confirm dq_revenue passes and the DQ ratio metric drops off 4312.89 before the 06:00Z CFO email; if it does not, hold the email and escalate to #fin-data-oncall per runbook RB-11.

### Impact of the change

fx-rates-sync writes rate_to_usd in the units the contract defines, so every future day's revenue is converted correctly; the 2026-12-15 rows in ref.fx_rates and finance.revenue_daily are restored to correct values before the 06:00Z CFO email and the dashboard read them. Without acting, the 2026-12-15 INR revenue stays ~4313x overstated (358,055,631.94 instead of ~50,279) and the next night's rates are written inverted too.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The fixed image is not deployed before the next fx-sync run, so 2026-12-16 rates are written inverted as well and finance.revenue_daily is wrong again. | medium | Deploy before the next scheduled run and check the fx-rates-sync log line 'rates: ...' for 2026-12-16 shows INR ~0.0118, not ~84. |
| Someone re-runs the fx-sync job to repair 2026-12-15; insert_rows_json appends, creating duplicate ref.fx_rates rows for that date and double-counting in the revenue_daily join. | medium | Repair by the in-place UPDATE in the steps, not by a job re-run; verify one row per currency per date for 2026-12-15 before rebuilding. |
| The UPDATE is applied to the wrong rows or the reciprocal is rounded differently, leaving a rate inconsistent with 2026-12-14. | low | The WHERE clause pins rate_date and the three currencies; compare the result against 2026-12-14 values before triggering the rebuild. |
| A downstream consumer outside this repository (Looker model, export, cached extract) assumed the v2 direction or already captured the bad 2026-12-15 figures. | low | Grep the BI layer for ref.fx_rates before release and re-issue any snapshot that captured the bad figures. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = DATE '2026-12-15' | INR ~0.01185, EUR ~1.081408, GBP ~1.26923, USD 1.0; one row per currency |
| SELECT currency, revenue_usd FROM finance.revenue_daily WHERE order_date = DATE '2026-12-15' | INR ~50,279 (was 358,055,631.94), EUR ~8,724, GBP ~5,091, USD 13,938.48 unchanged; total ~78,000 vs 28-day median 83,025, ratio ~0.94 |
| dq_revenue task result and custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily | task succeeds; metric drops from 4312.89 to below 3.0 |
| fx-rates-sync log line 'rates: ...' on the next run | INR ~0.0118, EUR ~1.08, GBP ~1.27, USD 1.0 (not ~84 / ~0.92 / ~0.79) |

### Rollback

Revert the one-line change in jobs/fx_sync/main.py to the version from commit 44475a7a33c2 and redeploy; restore the 2026-12-15 ref.fx_rates rows to their original values (INR 84.38819, EUR 0.92472, GBP 0.78788) and rebuild finance.revenue_daily again. Note that reverting to v1 semantics is only a stopgap until the 2027-01-31 sunset.

Roll back when: The corrected 2026-12-15 rates do not match the 2026-12-14 values in direction or magnitude, or dq_revenue still fails after the rebuild with a ratio above 3.0.

### Alternatives not chosen

- Revert CHG-203 and go back to the OpenFX v1 endpoint: v1 is retired on 2027-01-31, so the migration must happen anyway; reverting only postpones the same break and leaves the v2 semantics unhandled.
- Change sql/revenue_daily.sql to divide by rate_to_usd instead of multiplying: That would break the documented contract (rate_to_usd = USD per 1 unit of local currency) and corrupt every historical day whose rates were written correctly by v1.
- Raise the DQ threshold or add retries so the check passes: The data is wrong; a threshold change hides the error and leaves the CFO email and dashboard serving 358,055,631.94 for INR.

### Later

- Code change: Make the DQ gate protect the table: build finance.revenue_daily into a staging table and swap only when ops.run_dq passes, instead of running dq_revenue after build_revenue has already replaced the live table.
- Code change: Add a plausibility guard in fx-sync (reject a rate more than ~20% away from the previous day's) and a staging test for CHG-203-style changes that asserts the direction of the rate, not just that 4 rows were written.
- Configuration change: Record the OpenFX v2 quoting convention in docs/glossary.md and the change ticket so the next reader does not have to rediscover it.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 50,279; recommendation.steps[3]: 0.01185; recommendation.steps[3]: 1.081408; recommendation.steps[3]: 1.26923; recommendation.validation[0].expected: 0.01185; recommendation.validation[0].expected: 1.081408; recommendation.validation[0].expected: 1.26923; recommendation.validation[1].expected: 50,279; recommendation.validation[1].expected: 8,724; recommendation.validation[1].expected: 5,091; recommendation.validation[1].expected: 78,000; recommendation.validation[1].expected: 0.94

## Root cause
The fx-sync job was migrated to OpenFX v2, where /latest?base=USD returns rates as units of local currency per 1 USD (INR 84.38819, EUR 0.92472, GBP 0.78788), but the job wrote those values unchanged into ref.fx_rates.rate_to_usd, which the contract defines as USD per 1 unit of local currency. sql/revenue_daily.sql multiplies amount_local by rate_to_usd, so the 2026-12-15 INR revenue was multiplied by 84.39 instead of 0.01184 and EUR/GBP were divided by their true rates. [E10] [E19] [E14]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-sync to the OpenFX v2 endpoint, deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E15] [E16] [E16]

## Detection
The alerting metric really crossed its threshold because the 2026-12-15 revenue rows are wrong in the tier-1 table: the DQ gate failed and did not roll the build back, so the wrong USD figures are still what consumers read and the 03:00Z SLA is breached. [E5] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The inverted FX rates were written to ref.fx_rates and the 2026-12-15 rows of finance.revenue_daily were rebuilt with them at 02:04:12Z; the DQ task failed all three tries and the bad rows remain in the tier-1 table that the dashboard and CFO email read, with the ratio still at 4312.89 at the investigation clock. [E17] [E6] [E4]

## Impact
All four currency rows for order_date 2026-12-15 in finance.revenue_daily carry wrong revenue_usd: INR 358,055,631.94 instead of approx. 50,300 (rate inverted), EUR 7,460.65 and GBP 3,160.55 understated by roughly 15-20%, USD unaffected; total USD revenue is overstated ~4313x. The DQ task failed and the bad rows were not rolled back, so the finance dashboard and the 06:00Z CFO email would serve wrong figures unless the rates are corrected and the day rebuilt. [E17] [E17] [E5]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR overstated ~4313x, EUR/GBP understated ~15-20%), the 03:00Z SLA (built with DQ passing) is breached, and the Looker finance dashboard plus the 06:00Z CFO daily email read this table; the DQ gate failed and left the bad rows in place, so impact is ongoing and external-facing, though limited to one day's revenue figures. [E3] [E3] [E17]

## Causal chain
1. Vendor notice VN-5 announces that OpenFX v2 /latest quotes rates as units of each symbol per 1 unit of base currency, with field names unchanged. (2026-11-20T12:00:00Z) [E19]
2. Commit 44475a7a33c2 switches fx-sync to v2 with base=USD, assuming the response shape and meaning are unchanged, and image fx-sync:2026.12.15-1 is deployed. (2026-12-15T15:40:00Z) [E10] [E7]
3. The job runs late (Cloud Run start latency) but succeeds at 00:49Z, fetching inverted rates (INR=84.38819, EUR=0.92472, GBP=0.78788) and writing them to ref.fx_rates.rate_to_usd for 2026-12-15. (2026-12-16T00:49:21Z) [E15] [E15]
4. build_revenue rebuilds finance.revenue_daily for 2026-12-15 multiplying amount_local by the inverted rate_to_usd: INR revenue_usd becomes 358,055,631.94 and EUR/GBP are understated. (2026-12-16T02:04:12Z) [E17] [E14]
5. dq_revenue fails all three tries on revenue_total_vs_28d_median (ratio 4312.89 > 3.0) and the DQ ratio metric stays at 4312.89, firing alert DQ-20261216-0320 at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5: v1 retires 2027-01-31; v2 /latest returns units of each symbol per 1 unit of base currency, field names unchanged. | E19 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 (CHG-203) migrates fx-sync to the OpenFX v2 endpoint with base=USD. | E7 |
| 2026-12-15T15:40:00Z | Image fx-sync:2026.12.15-1 deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 elevated job start latency begins (resolved 01:05Z); fx-rates-sync starts late at 00:49:05Z. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 rows to ref.fx_rates for 2026-12-15 with inverted rates (INR=84.38819, EUR=0.92472, GBP=0.78788). | E15 |
| 2026-12-16T02:04:12Z | finance.revenue_daily rebuilt for 2026-12-15; INR revenue_usd = 358,055,631.94. | E17 |
| 2026-12-16T02:10:08Z | dq_revenue try 1/3 fails revenue_total_vs_28d_median (ratio 4312.89 > 3.0); tries 2 and 3 fail at 02:16:08Z and 02:22:08Z. | E5 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires; DQ ratio metric still 4312.89 at 03:45Z. | E4 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync migration to OpenFX v2 changed the rate semantics (local-per-USD instead of USD-per-local) and the job wrote the inverted values into ref.fx_rates.rate_to_usd, inflating INR revenue_usd ~4313x.. Vendor notice VN-5 documents the v2 quote direction; the job log shows INR=84.38819 written for 2026-12-15 versus 0.01184 the day before; the SQL multiplies amount_local by rate_to_usd, reproducing 4,242,959.02 x 84.38819 = 358,055,631.94. [E19] [E15] [E16]
- **REFUTED**: raw.orders for 2026-12-15 contains duplicated or inflated order amounts (source data-quality problem).. 2026-12-15 order counts and revenue_local are in line with prior days (INR 78 orders / 4,242,959.02 local); only revenue_usd is wrong, so the input is clean. [E17] [E17]
- **REFUTED**: A defect in sql/revenue_daily.sql or the DAG retries bump (b34603d69eed) produced the wrong totals.. The SQL was last changed on 2026-11-18 and the 2026-12-16 commit only raises retries from 1 to 2, which cannot change computed values. [E18] [E11]
- **REFUTED**: The Cloud Run asia-south1 job start latency event delayed fx-rates-sync and left stale or missing FX rates.. The job started late at 00:49:05Z but completed successfully and wrote 4 rows for 2026-12-15; the values it wrote are inverted, not stale or missing. [E8] [E15]

## Confidence and gaps
The mechanism is reproduced arithmetically from the stored rates and the vendor notice documents the v2 semantic change; the job log, the fx_rates rows and the revenue_daily rows all agree on the onset and the magnitude.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 50,300

Playbooks used: schema_contract, data_quality_source, sql_transformation, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median.
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
  > - looker/finance-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > v2 takes base= instead of quote=. Response shape is unchanged (rates keyed by currency),
- **E11** (repo_show {'commit': 'b34603d69eed'})
  > default_args={"retries": 2, "retry_delay": timedelta(minutes=5)}
- **E14** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E15** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T15:00:00Z', 'limit': 20})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E16** (query_warehouse {'sql': "SELECT 'fx' AS src, rate_date AS d, currency AS cur, rate_to_usd AS v1, NULL AS v2, source AS s, loaded_at AS t FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-12' AND currency IN ('INR','EUR','GBP') ORDER BY rate_date, currency", 'max_rows': 40})
  > fx | 2026-12-15 | INR | 84.38819 | None | openfx | 2026-12-16 00:49:21+00:00
  > fx | 2026-12-14 | INR | 0.01184 | None | openfx | 2026-12-15 00:31:17+00:00
- **E17** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-12' ORDER BY order_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 2026-12-15 02:04:12+00:00
- **E18** (repo_log {'path': 'sql/revenue_daily.sql', 'limit': 5})
  > sql: exclude cancelled orders from revenue_daily (FIN-88)
- **E19** (search_tickets {'query': 'OpenFX v2 rates base quote inverted', 'limit': 8})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency

## Usage
LLM calls: 11, input tokens: 136105, output tokens: 16482, tool calls: 24 (triage 11), wall time: 66.9s.
