# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The daily revenue DQ check for order_date 2026-12-15 failed on all three tries: total_usd=358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89 > 3.0), and the ratio metric has stayed at 4312.89 from 02:15Z through 03:45Z. |
| **Why** | The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z) switched the request to base=USD, but v2 returns units of each symbol per 1 unit of base currency (the inverse of v1), while fetch_rates still assumes 'USD per 1 unit of each currency'. ref.fx_rates for 2026-12-15 was therefore written inverted (INR 84.38819, EUR 0.92472, GBP 0.78788) and revenue_daily multiplied local amounts by them, inflating total_usd ~4300x. |
| **What to change** | Code change: Invert the OpenFX v2 rates in jobs/fx_sync/main.py (v2 returns units of each symbol per 1 USD, the inverse of v1), then correct the four inverted ref.fx_rates rows for 2026-12-15 in place and rebuild finance.revenue_daily before the 06:00Z CFO email. **(PROPOSED, NOT APPLIED)** |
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

Invert the OpenFX v2 rates in jobs/fx_sync/main.py (v2 returns units of each symbol per 1 USD, the inverse of v1), then correct the four inverted ref.fx_rates rows for 2026-12-15 in place and rebuild finance.revenue_daily before the 06:00Z CFO email. [E17] [E16] [E12]

Why this fixes it: The v2 migration is required (v1 sunset 2027-01-31), so the purpose is kept and only the mistake is corrected: fetch_rates still assumes 'USD per 1 unit of each currency' while v2 returns the reciprocal. Inverting at the source stops the nightly recurrence; the already-written inverted rows for 2026-12-15 must be fixed in place because fx_sync appends rows and derives rate_date from the current time, so re-running it would add a second set of 2026-12-15 rows and double-count revenue in the join. Rebuilding finance.revenue_daily from raw.orders then restores the USD figures the dashboard and CFO email read.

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
+    # OpenFX v2 returns units of each symbol per 1 unit of base (USD), so rate_to_usd is its inverse.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: v2 quotes the reciprocal of rate_to_usd; invert each rate. USD stays 1.0/1.0 = 1.0. config/fx_sync.yaml keeps api_version: v2.

Confirm first:

- [ ] Confirm ref.fx_rates for rate_date 2026-12-15 has exactly 4 rows, all source=openfx with loaded_at 2026-12-16 00:49:21+00:00, before running the UPDATE.
- [ ] Confirm no other job has written ref.fx_rates for 2026-12-15 since 00:49:21Z.
- [ ] Confirm the Looker/finance-dashboard cache state, which was not checked in the diagnosis.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py; confirm config/fx_sync.yaml still has api_version: v2 and currencies [INR, EUR, GBP, USD].
2. Merge and deploy fx-rates-sync (new image) before the next 00:49Z run, which writes rate_date 2026-12-16.
3. Do NOT re-run fx-rates-sync to repair 2026-12-15: it appends rows and uses utcnow()-1d, so a re-run would add duplicate 2026-12-15 rows and double-count revenue in the ref.fx_rates join.
4. Check ref.fx_rates for rate_date 2026-12-15: expect exactly 4 rows, all source=openfx, loaded_at 2026-12-16 00:49:21+00:00. Record the current values (INR 84.38819, EUR 0.92472, GBP 0.78788) for rollback.
5. Correct the rows in place: UPDATE ref.fx_rates SET rate_to_usd = ROUND(1.0 / rate_to_usd, 6) WHERE rate_date = '2026-12-15' AND currency IN ('INR','EUR','GBP') AND source = 'openfx' AND loaded_at = TIMESTAMP '2026-12-16 00:49:21+00:00'; expect INR 0.01185, EUR 1.081406, GBP 1.269228, USD 1.0.
6. Re-run the failed finance_daily run scheduled__2026-12-16T02:00:00Z (build_revenue then dq_revenue). build_revenue is CREATE OR REPLACE TABLE from raw.orders joined to ref.fx_rates, so it is safe to repeat; dq_revenue is a read-only CALL ops.run_dq. Verify before the 06:00Z CFO email; per RB-11 hold the email until the check passes.

### Impact of the change

After the fix, ref.fx_rates for 2026-12-15 holds USD-per-unit rates and finance.revenue_daily for 2026-12-15 shows INR revenue_usd near 50,279 instead of 358,055,631.94, so the finance dashboard and the 06:00Z CFO email serve correct totals and the DQ check passes. Without it, the inflated USD figures stay live and the same inversion recurs every night while the v2 code is deployed.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The UPDATE matches more or fewer rows than the four inverted 2026-12-15 rows (e.g. a duplicate load), inverting a correct rate. | low | Run the SELECT first and confirm exactly 4 rows with loaded_at 2026-12-16 00:49:21+00:00; the WHERE clause pins rate_date, currency, source and loaded_at. |
| The rebuild does not finish before the 06:00Z CFO email, so the inflated total is served. | medium | Hold the CFO email per RB-11 until dq_revenue passes; escalate to #fin-data-oncall if the rebuild cannot be verified in time. |
| Looker/finance-dashboard cache still serves the inflated figures after the rebuild. | medium | Check the dashboard refresh/cache state before the CFO email; the cache state was not checked in the diagnosis. |
| The new image is not deployed before the next 00:49Z run, so rate_date 2026-12-16 is written inverted again. | low | Deploy before the next run and check the fx-rates-sync log line 'rates: ...' shows INR near 0.0118. |

### How to validate it

| Check | Expected |
|---|---|
| SELECT currency, rate_to_usd FROM ref.fx_rates WHERE rate_date='2026-12-15' ORDER BY currency | INR 0.01185, EUR 1.081406, GBP 1.269228, USD 1.0; 4 rows |
| SELECT currency, revenue_local, revenue_usd FROM finance.revenue_daily WHERE order_date='2026-12-15' | INR revenue_usd near 50,279 (not 358,055,631.94); total_usd near the 28-day median of 83,025.52 |
| dq_revenue task / revenue_total_vs_28d_median ratio for the latest order_date | ratio below 3.0 and above 0.33; task state success |
| fx-rates-sync log line 'rates: ...' on the next run | INR near 0.0118, EUR near 1.08, GBP near 1.27, USD 1.0 |

### Rollback

Revert the commit in jobs/fx_sync/main.py and redeploy the previous image fx-sync:2026.11.02-3; restore the recorded ref.fx_rates values for 2026-12-15 (INR 84.38819, EUR 0.92472, GBP 0.78788) and re-run build_revenue.

Roll back when: The next fx-rates-sync run writes rates that do not match the vendor's v2 payload, or the DQ ratio for revenue_total_vs_28d_median stays above 3.0 after the rebuild.

### Alternatives not chosen

- Re-run fx-rates-sync to overwrite the 2026-12-15 rates: main.py appends with insert_rows_json and derives rate_date from utcnow()-1d, so a re-run adds a second set of 2026-12-15 rows and double-counts revenue in the ref.fx_rates join.
- Revert to OpenFX v1: v1 is retired 2027-01-31 and the migration is required; the purpose is kept and only the inversion is corrected.
- Raise the DQ threshold or add retries: The data is wrong, not the threshold; raising it would hide inflated USD revenue in a tier-1 table.

### Later

- Code change: Make fx_sync idempotent (MERGE/upsert on rate_date, currency, or delete-then-insert for the date) and take rate_date as a parameter so a missed day can be backfilled; today it appends and cannot backfill.
- Code change: Add a unit test with the v2 payload (INR=84.38819) asserting rate_to_usd is about 0.01185, and add a plausibility bound to the fx_rates_complete check (e.g. INR rate within 0.005-0.05).
- Code change: build_revenue replaces the live tier-1 finance.revenue_daily before dq_revenue runs; build to a staging table and publish only after the DQ check passes.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 50,279; recommendation.steps[4]: 1.081406; recommendation.steps[4]: 1.269228; recommendation.follow_ups[1].description: 0.005; recommendation.validation[0].expected: 1.081406; recommendation.validation[0].expected: 1.269228; recommendation.validation[1].expected: 50,279

## Root cause
The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z) switched the request to base=USD, but v2 returns units of each symbol per 1 unit of base currency (the inverse of v1), while fetch_rates still assumes 'USD per 1 unit of each currency'. ref.fx_rates for 2026-12-15 was therefore written inverted (INR 84.38819, EUR 0.92472, GBP 0.78788) and revenue_daily multiplied local amounts by them, inflating total_usd ~4300x. [E10] [E16] [E17]

**Trigger:** commit 44475a7a33c2 (CHG-203) merged 2026-12-15T14:52:00Z and deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E12] [E12]

## Detection
The alert reflects genuinely wrong data in a tier-1 table: 2026-12-15 USD revenue is inflated ~4300x by inverted FX rates, the DQ gate failed all three tries, the 03:00Z SLA is breached, and the wrong values remain in finance.revenue_daily for the dashboard and the 06:00Z CFO email. [E5] [E3] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ check still fails and the ratio is still 4312.89 at the investigation clock, and the wrong USD figures are live in the tier-1 table because the build job replaces the table before the DQ task runs. [E4] [E6] [E13]

## Impact
finance.revenue_daily for 2026-12-15 is wrong in USD for every non-USD currency (INR 358,055,631.94 vs approx. 50k on prior days; EUR 7,460.65 and GBP 3,160.55 also inflated), the finance_daily run scheduled__2026-12-16T02:00:00Z ended failed, and the tier-1 finance dashboard and the 06:00Z CFO email will serve the inflated total unless the rates are corrected and the table rebuilt. The same inverted-rate write will recur nightly while the v2 code stays deployed. [E13] [E6] [E3]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR 358,055,631.94 instead of approx. 50k), its SLA (previous day built by 03:00Z with DQ checks passing) is breached, the DQ gate failed and the tier-1 finance dashboard plus the 06:00Z CFO daily email read the table, so executive-facing data is wrong with ongoing impact. [E3] [E13] [E1]

## Causal chain
1. OpenFX announces that v2 /latest quotes units of each symbol per 1 unit of base currency, the inverse of v1, with field names unchanged. (2026-11-20T12:00:00Z) [E17]
2. Commit 44475a7a33c2 migrates fx-sync to v2, changing the request to base=USD and assuming the response shape and meaning are unchanged. (2026-12-15T14:52:00Z) [E10] [E10]
3. Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
4. The first run of the new image fetches the v2 payload and writes the inverted rates into ref.fx_rates for rate_date 2026-12-15. (2026-12-16T00:49:21Z) [E14] [E14] [E12]
5. build_revenue rebuilds finance.revenue_daily multiplying amount_local by the inverted rate_to_usd, inflating USD revenue for non-USD currencies. (2026-12-16T02:00:11Z) [E15] [E18] [E13]
6. dq_revenue fails all three tries on revenue_total_vs_28d_median (ratio 4312.89) and the alert fires. (2026-12-16T02:10:08Z) [E5] [E6] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5: v1 retires 2027-01-31 and v2 quotes rates as units of each symbol per 1 unit of base currency. | E17 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (base=USD). | E7 |
| 2026-12-15T15:40:00Z | Image fx-sync:2026.12.15-1 deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 job start-latency event begins (resolved 01:05Z); it only delayed the fx job. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes the inverted v2 rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:00:11Z | build_revenue rebuilds finance.revenue_daily with the inverted rates. | E18 |
| 2026-12-16T02:10:08Z | dq_revenue fails on revenue_total_vs_28d_median (ratio 4312.89), first of three tries. | E5 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires; ratio still 4312.89 at 03:45Z. | E1 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync v2 migration (44475a7a33c2) inverted the FX rates because v2 returns units of symbol per 1 unit of base while fetch_rates assumes USD per 1 unit of local currency, inflating revenue_daily USD totals.. The vendor notice documents the v2 inversion, the deployed code requests base=USD and keeps the v1 comment, the job log shows the inverted values, ref.fx_rates for 2026-12-15 holds them while prior days hold the correct orientation, and revenue_daily multiplied by them. [E17] [E14] [E12]
- **REFUTED**: OpenFX changed the payload contract without our code being at fault (producer-side semantic change).. The semantic change was announced on 2026-11-20 with field names unchanged, and the onset follows our own migration commit and deploy; the defect is our code's assumption about the v2 meaning. [E17] [E10]
- **REFUTED**: The Cloud Run asia-south1 job start-latency event delayed fx-rates-sync and caused stale or missing rates.. The event only delayed the job from ~00:31Z to 00:49Z; the job completed successfully and wrote all four rows for 2026-12-15, and the values it wrote are the inverted ones. [E8] [E14]
- **REFUTED**: The DQ check or revenue_daily SQL is wrong, or raw.orders volumes are abnormal, making this a false alarm.. revenue_daily.sql correctly multiplies by rate_to_usd, the 28-day median matches historical daily totals, and local-currency sums for 2026-12-15 are in the normal range for all currencies; only the USD conversion is wrong. [E15] [E13]

## Confidence and gaps
The code diff, vendor notice, job log values, ref.fx_rates rows, revenue_daily aggregates and DQ failure all line up on one mechanism; the only unchecked area is how far the wrong figures already propagated into Looker caching.

Missing evidence:
- Looker/finance-dashboard cache state was not checked, so the exact downstream exposure of the wrong figures is unquantified.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 4300; impact: 50; severity_rationale: 50; root_cause.summary: 4300

Playbooks used: application_code_defect, schema_contract, gcp_service, sql_transformation

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "observed_value": 4312.89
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
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
  > Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > +    url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > v2 takes base= instead of quote=. Response shape is unchanged (rates keyed by currency)
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E13** (query_warehouse {'sql': 'SELECT order_date, currency, count(*) n, sum(revenue_local) local_sum, sum(revenue_usd) usd_sum FROM finance.revenue_daily GROUP BY 1,2 ORDER BY 1 DESC, 2 LIMIT 40'})
  > 2026-12-15 | INR | 1 | 4242959.02 | 358055631.94
  > 2026-12-14 | INR | 1 | 4497947.87 | 53255.7
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 30})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E16** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E17** (search_tickets {'query': 'OpenFX v2 fx rates', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > API v1 will be retired on 2027-01-31; please migrate to v2.
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
  > Field names are unchanged.
- **E18** (list_warehouse_jobs {'destination': 'finance.revenue_daily', 'start': '2026-12-15T20:00:00Z', 'limit': 10})
  > created=2026-12-16T02:00:11Z | job_id=bqjob_rev_20261216

## Usage
LLM calls: 8, input tokens: 110074, output tokens: 16829, tool calls: 20 (triage 11), wall time: 64.5s.
