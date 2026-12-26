# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.2.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | SENT BACK FOR MORE INVESTIGATION (revision 1) |
| **What broke** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is far outside its 28-day median (ratio 4312.89, total_usd 358,080,191.62 vs median 83,025.52); the DQ check revenue_total_vs_28d_median failed on all three attempts and the dq_revenue task ended failed. |
| **Why** | The fx-sync job was migrated to the OpenFX v2 endpoint (base=USD instead of quote=USD), but v2 returns rates as units of each currency per 1 USD, the inverse of v1. The job wrote those values unchanged into ref.fx_rates.rate_to_usd, so the 2026-12-15 rates are inverted (INR 84.38819 instead of ~0.0118) and revenue_daily's amount_local * rate_to_usd conversion produced a ~4300x inflated USD total. |
| **What to change** | Code change: Invert the OpenFX v2 rates in jobs/fx_sync/main.py (rate_to_usd = 1 / rates[ccy]) while keeping the v2 migration, then delete the four inverted 2026-12-15 rows from ref.fx_rates, re-run fx-sync once, and rebuild finance.revenue_daily. **(PROPOSED, NOT APPLIED)** |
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

investigate by Demo reviewer at 2026-12-26T06:01:47Z: Were any other dates loaded with wrong rates? (reviewed content sha256 `f465214205458c78`)


## Recommendation: Code change

**PROPOSED, NOT APPLIED**

Invert the OpenFX v2 rates in jobs/fx_sync/main.py (rate_to_usd = 1 / rates[ccy]) while keeping the v2 migration, then delete the four inverted 2026-12-15 rows from ref.fx_rates, re-run fx-sync once, and rebuild finance.revenue_daily. [E19] [E18] [E12]

Why this fixes it: The v2 endpoint returns units of each currency per 1 USD, the inverse of the v1 quote=USD semantics, and the job writes those values unchanged into ref.fx_rates.rate_to_usd, which the table contract defines as USD per 1 unit of local currency. Inverting at the loader restores the contract for every consumer (sql/revenue_daily.sql multiplies amount_local * rate_to_usd unchanged), keeps the required v1 sunset migration, and removes the ~4300x inflation at its source rather than masking it in the DQ threshold.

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
+    # OpenFX v2 returns units of each currency per 1 USD; rate_to_usd is the inverse.
+    return {ccy: 1.0 / float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
 
 
 def main() -> None:
````

- `jobs/fx_sync/main.py`: Invert the v2 rates so rate_to_usd is USD per 1 unit of local currency, matching docs/glossary.md and sql/revenue_daily.sql. USD stays 1.0 (1/1.0). The v2 endpoint and base=USD request are kept because v1 retires 2027-01-31.

Confirm first:

- [ ] Confirm no other consumer of ref.fx_rates depends on the inverted 2026-12-15 values.
- [ ] Confirm the 2026-12-15 rows in ref.fx_rates are exactly the four rows loaded at 2026-12-16 00:49:21Z before deleting them.

### Steps for the engineer

1. Review the one-line change in jobs/fx_sync/main.py and confirm config/fx_sync.yaml still has api_version: v2 (the migration is required, so do not revert to v1).
2. Before release, run the fixed job in staging against the v2 payload and confirm the logged rates are inverted: INR about 0.01185, EUR about 1.0814, GBP about 1.2692, USD 1.0.
3. Deploy the fixed fx-sync image to cloudrun/fx-rates-sync before the next scheduled daily run (the job runs shortly after midnight UTC, as the 2026-12-16 00:49:21Z load shows), otherwise 2026-12-16 will be loaded inverted too.
4. Check ref.fx_rates for rate_date 2026-12-15: expect exactly 4 rows, source openfx, loaded_at 2026-12-16 00:49:21Z. Then delete only those 4 rows (targeted delete on rate_date='2026-12-15', not a truncate) because insert_rows_json appends and a re-run on top would leave 8 rows and double the revenue in the join.
5. Re-run fx-sync once with the fixed image. It derives rate_date as utcnow minus 1 day, so this writes 2026-12-15 only if it runs during 2026-12-16 UTC; if it slips past midnight UTC, insert the four corrected rates explicitly (INR 0.011850, EUR 1.081410, GBP 1.269229, USD 1.0).
6. After the rates are correct, re-run the finance_daily DAG's build_revenue task (CREATE OR REPLACE TABLE from raw.orders x ref.fx_rates, safe to repeat) and then dq_revenue; confirm the 2026-12-15 rows and the DQ ratio before the 06:00Z CFO email goes out.

### Impact of the change

After the fix, ref.fx_rates for 2026-12-15 holds USD-per-local-unit rates and finance.revenue_daily for 2026-12-15 shows INR revenue_usd about 50.3k instead of 358,055,631.94, EUR about 8,726, GBP about 5,091, USD 13,938.48, total about 78k against the 83k median. The finance dashboard and the 06:00Z CFO email then report normal revenue. Without acting, the tier-1 table keeps a ~4300x revenue spike and the DQ check keeps failing.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The fixed job is re-run on top of the four inverted 2026-12-15 rows, leaving 8 rows for that date and doubling revenue in the join. | medium | Delete the four rows for rate_date 2026-12-15 first and verify the count is 4 before and after the re-run. |
| The re-run happens after 2026-12-16 00:00 UTC, so utcnow minus 1 day targets 2026-12-16 and 2026-12-15 stays wrong. | medium | Check the rate_date the job logs; if it is not 2026-12-15, insert the four corrected rates explicitly. |
| The inversion fix is deployed after the next scheduled daily run, so 2026-12-16 is loaded inverted as well. | medium | Deploy before the next scheduled run (the job runs shortly after midnight UTC, as the 2026-12-16 00:49:21Z load shows) and check the logged rates of that run. |
| Another consumer of ref.fx_rates outside this repository saw the inverted 2026-12-15 rates. | low | Search for other readers of ref.fx_rates and rebuild them from source after the rates are corrected. |

### How to validate it

| Check | Expected |
|---|---|
| Staging run of the fixed fx-sync logs rates for the v2 payload | INR about 0.01185, EUR about 1.0814, GBP about 1.2692, USD 1.0 |
| SELECT * FROM ref.fx_rates WHERE rate_date='2026-12-15' after the delete and the single re-run | Exactly 4 rows, source openfx, INR about 0.01185, EUR about 1.0814, GBP about 1.2692, USD 1.0 |
| finance.revenue_daily for order_date 2026-12-15 after build_revenue | INR revenue_usd about 50.3k, EUR about 8,726, GBP about 5,091, USD 13,938.48, total about 78k against the 83k median |
| dq_revenue task and custom.googleapis.com/dq/revenue_ratio_to_median after the rebuild | Task succeeds and the ratio is near 1.0, inside the 0.33 to 3.0 band |

### Rollback

Revert the one-line change in jobs/fx_sync/main.py to the previous return statement and redeploy the prior fx-sync image; the rebuild of finance.revenue_daily is reversible only by rebuilding again from source once the rates are correct.

Roll back when: The fixed job logs rates that are not the inverse of the v2 payload (e.g. INR not about 0.01185) or the rebuilt 2026-12-15 total is still outside the 0.33 to 3.0 ratio band.

### Alternatives not chosen

- Revert commit 44475a7a33c2 to the v1 endpoint: v1 is being retired on 2027-01-31, so the migration must happen anyway; the fix should keep v2 and correct the inversion.
- Divide by rate_to_usd in sql/revenue_daily.sql instead of fixing the loader: ref.fx_rates is documented as USD per 1 unit of local currency and all history follows that contract; changing the consumer would break every other reader and the historical rows.
- Raise the DQ threshold or add retries: The data is genuinely wrong; a threshold change hides a ~4300x revenue spike in a tier-1 finance table.

### Later

- Code change: Make fx-sync idempotent for a rate_date (MERGE/upsert or delete-then-insert) so a re-run cannot duplicate rows in ref.fx_rates.
- Code change: Add a unit test using the v2 payload that broke this (INR=84.38819) asserting rate_to_usd is inverted, plus a magnitude sanity check on ref.fx_rates (e.g. INR between 0.005 and 0.05).
- Configuration change: Have the DQ gate quarantine or block publication of finance.revenue_daily when revenue_total_vs_28d_median fails, instead of leaving bad rows in the tier-1 table.

Checks on this recommendation: passed after 2 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.rationale: 4300; recommendation.impact: 50.3; recommendation.impact: 8,726; recommendation.impact: 5,091; recommendation.impact: 83; recommendation.impact: 4300; recommendation.steps[1]: 1.2692; recommendation.steps[4]: 0.011850; recommendation.steps[4]: 1.081410; recommendation.steps[4]: 1.269229; recommendation.follow_ups[1].description: 0.005; recommendation.follow_ups[1].description: 0.05; recommendation.validation[0].expected: 1.2692; recommendation.validation[1].expected: 1.2692; recommendation.validation[2].expected: 50.3; recommendation.validation[2].expected: 8,726; recommendation.validation[2].expected: 5,091; recommendation.validation[2].expected: 83; recommendation.alternatives[2].why_not: 4300

## Root cause
The fx-sync job was migrated to the OpenFX v2 endpoint (base=USD instead of quote=USD), but v2 returns rates as units of each currency per 1 USD, the inverse of v1. The job wrote those values unchanged into ref.fx_rates.rate_to_usd, so the 2026-12-15 rates are inverted (INR 84.38819 instead of ~0.0118) and revenue_daily's amount_local * rate_to_usd conversion produced a ~4300x inflated USD total. [E10] [E19] [E18]

**Trigger:** commit 44475a7a33c2 (CHG-203) deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E12] [E20]

## Detection
The alert reflects genuinely wrong data in a tier-1 finance table: revenue_usd for 2026-12-15 is inflated ~4300x over the 28-day median, the DQ gate failed and the bad rows were not rolled back, and no one has acted by 03:45Z. [E5] [E3] [E4]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still at 4312.89 at the investigation clock, the dq_revenue task ended failed after 3 tries, and the wrong USD rows for 2026-12-15 remain in the tier-1 table that the 06:00Z CFO email reads. [E4] [E6] [E20]

## Impact
finance.revenue_daily for 2026-12-15 is wrong for every non-USD currency: INR revenue_usd is 358,055,631.94 instead of approx. 50k, EUR 7460.65 and GBP 3160.55 are understated, USD is unaffected; the DQ check failed and the bad rows were left in place, so the finance dashboard and the 06:00Z CFO email would report a ~4300x revenue spike unless the rates are corrected and the table rebuilt. [E20] [E16] [E19]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table finance.revenue_daily holds wrong USD revenue for 2026-12-15, its SLA (built by 03:00Z with DQ passing) is breached, the DQ gate failed without rolling back the bad rows, and the finance dashboard and the 06:00Z CFO daily email read this table, so executive-facing data would be wrong. [E3] [E1] [E20]

## Causal chain
1. fx-sync is migrated to OpenFX v2 and deployed, switching the request from quote=USD to base=USD. (2026-12-15T15:40:00Z) [E7] [E10]
2. OpenFX v2 returns rates as units of each symbol per 1 USD (inverse of v1), which the job writes unchanged as rate_to_usd. (2026-12-16T00:49:21Z) [E19] [E14] [E12]
3. finance_daily build_revenue multiplies amount_local by the inverted rate_to_usd, inflating INR revenue_usd to 358,055,631.94. (2026-12-16T02:04:12Z) [E18] [E20]
4. The DQ check revenue_total_vs_28d_median fails three times (ratio 4312.89) and the dq_revenue task ends failed, while the bad rows stay in the table. (2026-12-16T02:22:08Z) [E5] [E6]
5. The DQ ratio metric stays at 4312.89 and the alert fires at 03:20Z. (2026-12-16T03:20:00Z) [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to the OpenFX v2 endpoint (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | fx-rates-sync is deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted v2 rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:12Z | build_revenue writes the 2026-12-15 rows with inflated revenue_usd. | E20 |
| 2026-12-16T02:10:08Z | First DQ check failure for revenue_total_vs_28d_median (ratio 4312.89). | E5 |
| 2026-12-16T02:22:08Z | Third DQ attempt fails and the dq_revenue task ends failed. | E6 |
| 2026-12-16T03:20:00Z | The DQ alert DQ-20261216-0320 fires. | E1 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync migration to OpenFX v2 wrote inverted rates into ref.fx_rates, so revenue_daily's USD conversion is wrong.. The v2 request uses base=USD, the job logged INR=84.38819 and wrote it as rate_to_usd, and revenue_daily multiplied amount_local by it to get 358,055,631.94. [E10] [E14] [E20]
- **SUPPORTED**: The producer changed the meaning of the rate field in v2 (units per base instead of value in quote currency), a contract change we did not adapt to.. Vendor notice VN-5 documents the v2 semantics change while field names stayed the same, and our code comment still assumes v1 semantics. [E19] [E18]
- **REFUTED**: Cloud Run asia-south1 job start latency delayed fx-rates-sync and caused stale or missing rates.. The job started at 00:49Z, fetched 4 rates and wrote all 4 rows for 2026-12-15 before the 02:00Z build; the delay was harmless. [E8] [E14]
- **REFUTED**: Upstream raw.orders data (duplicates or volume spike) inflated the revenue total.. Order counts and revenue_local for 2026-12-15 are in line with prior days; only revenue_usd is distorted and only for non-USD currencies. [E20] [E16]

## Confidence and gaps
The mechanism is confirmed end to end: the v2 request change, the vendor's documented v2 semantics, the logged and stored inverted rates, and the resulting inflated revenue_usd all line up in time and value.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 4300; impact: 50; impact: 4300; root_cause.summary: 4300

Playbooks used: application_code_defect, schema_contract

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
  > last=4312.89 at 2026-12-16T03:45:00Z
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > end=2026-12-16T02:22:08Z | dag_id=finance_daily | task_id=dq_revenue
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 30, 'order': 'oldest'})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, revenue_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-12' ORDER BY order_date DESC, currency"})
  > 2026-12-14 | INR | 53255.7
- **E17** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-15T00:00:00Z', 'limit': 20})
  > task_id=dq_revenue | run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
- **E18** (repo_grep {'pattern': 'rate_to_usd|openfx|run_dq'})
  > HEAD:docs/glossary.md:4:- rate_to_usd: USD per 1 unit of local currency
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E19** (search_tickets {'query': 'OpenFX v2 fx rates', 'limit': 8})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.
- **E20** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date = '2026-12-15' ORDER BY currency"})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65

## Usage
LLM calls: 10, input tokens: 130359, output tokens: 17240, tool calls: 24 (triage 11), wall time: 67.7s.
