# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | SENT BACK FOR MORE INVESTIGATION (revision 1) |
| **What broke** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is ~4313x its 28-day median (358,080,191.62 vs 83,025.52), driven by the INR row (358,055,631.94); the DQ check revenue_total_vs_28d_median failed on all three attempts and the DQ ratio metric has been anomalous since 02:15Z. |
| **Why** | fx-rates-sync was migrated to the OpenFX v2 endpoint with base=USD, but the code still assumes the response is USD per 1 unit of local currency. v2 returns units of each symbol per 1 unit of base (vendor notice VN-5), so the job wrote inverted rates into ref.fx_rates for rate_date 2026-12-15 (INR 84.38819 instead of ~0.0118, EUR 0.92472 instead of ~1.08, GBP 0.78788 instead of ~1.27), and revenue_daily multiplied local amounts by those inverted rates. |
| **What to change** | Code change: Invert the OpenFX v2 rates in jobs/fx_sync/main.py so ref.fx_rates holds USD per 1 unit of local currency again, then correct the four 2026-12-15 rate rows and rebuild finance.revenue_daily for that date. **(PROPOSED, NOT APPLIED)** |
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Approval gate

**SENT BACK FOR MORE INVESTIGATION.** Sent back for more investigation. Nothing has been changed.

investigate by Test reviewer at 2026-12-25T13:18:29Z: Were any dates other than 2026-12-15 loaded with wrong rates? Check ref.fx_rates day by day. (reviewed content sha256 `298740eac21e0cc3`)


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Invert the OpenFX v2 rates in jobs/fx_sync/main.py so ref.fx_rates holds USD per 1 unit of local currency again, then correct the four 2026-12-15 rate rows and rebuild finance.revenue_daily for that date. [E17] [E20] [E12]

Why this fixes it: The v2 migration (CHG-203) is required because v1 is sunset, but v2 returns units of each symbol per 1 unit of base, the inverse of the rate_to_usd contract that sql/revenue_daily.sql multiplies by. Inverting the response in fetch_rates restores the contract for every future run; the four rows already written for 2026-12-15 must be corrected in place (a re-run would append duplicates, since main() uses insert_rows_json) and the table rebuilt from raw.orders.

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
+    # OpenFX v2 returns units of each symbol per 1 unit of base (USD), so invert to get rate_to_usd.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: v2 quotes the inverse of rate_to_usd; invert each rate so ref.fx_rates keeps its documented contract (USD per 1 unit of local currency). USD 1.0 inverts to 1.0, so no special case is needed. config/fx_sync.yaml stays on api_version: v2 and the URL line is unchanged.

Confirm first:

- [ ] Confirm the 2026-12-15 rows in ref.fx_rates are still the four inverted values before applying the UPDATE (the update is not safe to repeat).
- [ ] Confirm the fx-rates-sync image is built from this repository on merge, as it was for CHG-203.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py and confirm config/fx_sync.yaml still has api_version: v2 (the migration is required; do not revert to v1).
2. Build and deploy the fx-rates-sync image before the next scheduled run (the job runs shortly after 00:49Z), so the 2026-12-16 rates are not written inverted as well.
3. Check the rows already written: SELECT currency, rate_to_usd, loaded_at FROM ref.fx_rates WHERE rate_date = '2026-12-15' ORDER BY currency; expect exactly 4 rows (EUR 0.92472, GBP 0.78788, INR 84.38819, USD 1.0, loaded_at 2026-12-16 00:49:21Z). Save these values as the rollback snapshot.
4. Only if they match, correct them in place: UPDATE ref.fx_rates SET rate_to_usd = ROUND(1 / rate_to_usd, 6) WHERE rate_date = '2026-12-15' AND currency IN ('INR','EUR','GBP'); expect INR ~0.011850, EUR ~1.081409, GBP ~1.269228, USD 1.0. Do not re-run fx-rates-sync to repair: insert_rows_json appends and would duplicate the rows.
5. Re-run the finance_daily run for 2026-12-16: build_revenue (CREATE OR REPLACE TABLE from raw.orders JOIN ref.fx_rates) then dq_revenue, in that order.
6. Tell #fin-data-oncall per RB-11 to hold the 06:00Z CFO email until the rebuild and DQ check pass, or confirm it reads the table after the rebuild.

### Impact of the change

ref.fx_rates for 2026-12-15 returns to USD-per-unit rates and finance.revenue_daily for 2026-12-15 drops from 358,080,191.62 to roughly 78,034 total (INR ~50,279), so the finance dashboard and the CFO email read correct revenue and dq_revenue passes. Without it, every future fx-rates-sync run writes inverted rates and every daily revenue total is wrong by orders of magnitude.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The UPDATE is applied twice and re-inverts the 2026-12-15 rates. | low | Run the SELECT check first and only apply the UPDATE when the four values are the inverted ones; keep the snapshot to restore. |
| The fix is deployed after the next fx-rates-sync run, so 2026-12-16 rates are also written inverted. | medium | Deploy before the next scheduled run; if it already ran, apply the same check-and-invert to rate_date 2026-12-16 and rebuild that date too. |
| The 06:00Z CFO email goes out with the inflated 358,080,191.62 figure. | medium | Notify #fin-data-oncall per RB-11 to hold the email until dq_revenue passes. |
| A consumer outside this repo has already read the inflated 2026-12-15 total. | medium | After the rebuild, notify finance that the 2026-12-15 figure was corrected and by how much. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = '2026-12-15' ORDER BY currency | 4 rows: INR ~0.011850, EUR ~1.081409, GBP ~1.269228, USD 1.0; no duplicate currency rows |
| SELECT order_date, SUM(revenue_usd) FROM finance.revenue_daily WHERE order_date = '2026-12-15' GROUP BY 1 | total ~78,034 (INR ~50,279, EUR ~8,725, GBP ~5,092, USD 13,938), not 358,080,191.62 |
| dq_revenue task of the finance_daily run for 2026-12-16 | state succeeded; revenue_total_vs_28d_median ratio ~0.94, inside the 0.33-3.0 band |
| custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily | drops from 4312.89 to about 1 on the next evaluation |
| finance.revenue_daily rows for 2026-12-12..2026-12-14 | unchanged (e.g. 2026-12-14 INR revenue_usd 53255.7) |

### Rollback

Re-apply the saved 2026-12-15 rate values (EUR 0.92472, GBP 0.78788, INR 84.38819, USD 1.0) to ref.fx_rates and re-run build_revenue then dq_revenue; the rebuild is repeatable from raw.orders. If the code change misbehaves, do not roll back to image fx-sync:2026.12.15-1 (known bad) - hold the job instead.

Roll back when: The rebuilt 2026-12-15 total is not near 78,034, or dq_revenue still fails after the rebuild, or the next fx-rates-sync run writes rates that are not USD-per-unit (e.g. INR above 1).

### Alternatives not chosen

- Revert CHG-203 to the OpenFX v1 endpoint: v1 is retired on 2027-01-31, so the migration must happen anyway; reverting only postpones the same defect.
- Re-run fx-rates-sync to overwrite the bad 2026-12-15 rows: main() uses insert_rows_json, which appends; a re-run would leave two rows per currency and the JOIN in revenue_daily.sql would double every amount.
- Change sql/revenue_daily.sql to divide by the rate: That would break the documented rate_to_usd contract for every other consumer and leave ref.fx_rates wrong for anything else that reads it.

### Later

- Code change: Make fx-rates-sync idempotent per rate_date (MERGE or delete-then-insert) so a re-run cannot duplicate ref.fx_rates rows.
- Code change: Add a unit test with the v2 payload that broke this (INR=84.38819) asserting rate_to_usd ~0.01185, and a staging check that asserts rate direction, not just that 4 rows were written.
- Code change: Add a plausibility check on ref.fx_rates (e.g. INR/EUR/GBP rate_to_usd < 1); fx_rates_complete only checks that the currencies are present.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 78,034; recommendation.impact: 50,279; recommendation.rollback.when: 78,034; recommendation.steps[3]: 0.011850; recommendation.steps[3]: 1.081409; recommendation.steps[3]: 1.269228; recommendation.validation[0].expected: 0.011850; recommendation.validation[0].expected: 1.081409; recommendation.validation[0].expected: 1.269228; recommendation.validation[1].expected: 78,034; recommendation.validation[1].expected: 50,279; recommendation.validation[1].expected: 8,725; recommendation.validation[1].expected: 5,092; recommendation.validation[2].expected: 0.94

## Root cause
fx-rates-sync was migrated to the OpenFX v2 endpoint with base=USD, but the code still assumes the response is USD per 1 unit of local currency. v2 returns units of each symbol per 1 unit of base (vendor notice VN-5), so the job wrote inverted rates into ref.fx_rates for rate_date 2026-12-15 (INR 84.38819 instead of ~0.0118, EUR 0.92472 instead of ~1.08, GBP 0.78788 instead of ~1.27), and revenue_daily multiplied local amounts by those inverted rates. [E10] [E17] [E20]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-sync to OpenFX v2, deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E12] [E14] [E18]

## Detection
The alert reflects genuinely wrong data in a tier-1 table: 2026-12-15 total_usd is 358,080,191.62 against a 28-day median of 83,025.52 because the FX rates loaded for that date are inverted. The DQ check failed 3/3, the run is failed, and nothing has corrected the table, so consumers will be served wrong revenue. [E5] [E12] [E3]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still at 4312.89 at the investigation clock, the dq_revenue task failed all three attempts and the wrong 2026-12-15 rows remain live in the tier-1 table read by the finance dashboard and the 06:00Z CFO email. [E4] [E6] [E19]

## Impact
finance.revenue_daily for 2026-12-15 is wrong: total_usd 358,080,191.62 instead of approx. 83k (INR 358,055,631.94 instead of approx. 50,279; EUR and GBP also understated by the inverted rates). The DQ check failed and the finance_daily run is failed; the tier-1 finance dashboard and the 06:00Z CFO daily email will read the inflated figure unless the 2026-12-15 FX rates are corrected and the table rebuilt. Only 2026-12-15 is affected; 2026-12-01..2026-12-14 totals are normal. [E19] [E18] [E3]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table finance.revenue_daily holds wrong revenue for 2026-12-15 (approx. 4300x inflated total) and its SLA (previous day built by 03:00Z with DQ checks passing) is breached; the bad rows are live for the tier-1 finance dashboard and the 06:00Z CFO daily email, so executive-facing data is wrong with ongoing impact. [E3] [E1] [E19]

## Causal chain
1. Commit 44475a7a33c2 switches fx-sync to OpenFX v2 with base=USD while keeping the assumption that the response is USD per 1 unit of local currency; deployed as fx-sync:2026.12.15-1. (2026-12-15T15:40:00Z) [E10] [E7]
2. OpenFX v2 returns units of each symbol per 1 unit of base (documented in VN-5), i.e. the inverse of the rate_to_usd contract the job assumes. (2026-11-20T12:00:00Z) [E17] [E20]
3. The job runs and writes the inverted rates for rate_date 2026-12-15 into ref.fx_rates (INR 84.38819, EUR 0.92472, GBP 0.78788, USD 1.0). (2026-12-16T00:49:21Z) [E14] [E12]
4. finance_daily build_revenue rebuilds finance.revenue_daily for 2026-12-15 multiplying local amounts by the inverted rates, producing total_usd 358,080,191.62. (2026-12-16T02:04:12Z) [E16] [E19]
5. dq_revenue fails the revenue_total_vs_28d_median check on all three attempts and the DQ ratio metric stays at 4312.89, firing the alert. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v2 semantics: rates quoted as units of each symbol per 1 unit of base currency. | E17 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | fx-rates-sync deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates for rate_date 2026-12-15 into ref.fx_rates. | E14 |
| 2026-12-16T02:04:12Z | finance.revenue_daily rebuilt for 2026-12-15 with total_usd 358,080,191.62. | E19 |
| 2026-12-16T02:10:08Z | First dq_revenue failure: ratio 4312.89 > 3.0. | E5 |
| 2026-12-16T02:22:08Z | Third and final dq_revenue attempt fails; task instance marked failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on revenue_ratio_to_median > 3 for 5 minutes. | E1 |

## Hypotheses considered
- **SUPPORTED**: fx-rates-sync's OpenFX v2 migration inverted the FX rates written to ref.fx_rates, inflating revenue_daily for 2026-12-15.. The v2 call uses base=USD while the code assumes USD per 1 local unit; the loaded rates are the exact inverses of prior days (INR 84.38819 vs ~0.0118) and the resulting total matches the inverted-rate factor while USD (rate 1.0) is unaffected. [E10] [E12] [E17]
- **REFUTED**: OpenFX changed the meaning of the rate field without warning (producer-side contract change).. The semantic change was announced in VN-5 on 2026-11-20 and v1 remains available until 2027-01-31; the break was introduced by our own migration misreading the documented v2 semantics. [E17] [E10]
- **REFUTED**: raw.orders for 2026-12-15 contains duplicated or abnormal volume (CDC replay) inflating revenue.. Order counts for 2026-12-15 (15/6/78/17) are in line with prior days and the USD row (rate 1.0) is normal; the inflation is confined to non-USD currencies and equals the inverted-rate factor. [E18] [E18]
- **REFUTED**: Cloud Run asia-south1 job start latency (00:20-01:05Z) delayed fx-rates-sync and left stale or missing rates for 2026-12-15.. The job started at 00:49Z and wrote 4 rows for 2026-12-15 at 00:49:21Z, before the 02:00Z DAG run; the rows exist but are inverted, so latency is not the cause. [E8] [E14]

## Confidence and gaps
The mechanism is directly observed: the v2 request line, the documented v2 semantics, the inverted rate values in ref.fx_rates, the job log echoing them, and the resulting revenue_daily rows and DQ failure all line up in time and magnitude. Alternative causes (source duplication, Cloud Run latency, IAM grant, retries bump) were checked and refuted.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 83; impact: 50,279; severity_rationale: 4300

Playbooks used: application_code_defect, schema_contract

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
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > end=2026-12-16T02:22:08Z | dag_id=finance_daily | task_id=dq_revenue
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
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
  > 2026-12-14 | 71671.09 | 2026-12-15 02:04:12+00:00
- **E20** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.

## Usage
LLM calls: 10, input tokens: 142120, output tokens: 18012, tool calls: 24 (triage 11), wall time: 90.1s.
