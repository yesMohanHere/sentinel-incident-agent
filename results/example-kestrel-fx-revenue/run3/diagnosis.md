# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | finance.revenue_daily for order_date 2026-12-15 shows total USD revenue of 358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89), driven by the INR row (revenue_usd 358,055,631.94 from 4,242,959.02 local). The DQ check revenue_total_vs_28d_median failed on all 3 attempts and the finance_daily run scheduled__2026-12-16T02:00:00Z is failed, while the inflated table remains published. |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
OpenFX API v2 returns rates as units of each symbol per 1 unit of base currency (announced in vendor notice VN-5) instead of USD per 1 unit of local currency. Commit 44475a7a33c2 switched fx-sync to the v2 endpoint with base=USD and kept the parsing unchanged, so the 2026-12-16T00:49Z run wrote inverted rates into ref.fx_rates.rate_to_usd for rate_date 2026-12-15 (INR 84.38819, EUR 0.92472, GBP 0.78788), and revenue_daily multiplied local revenue by them. [E18] [E10] [E17]

**Trigger:** commit 44475a7a33c2 (fx-sync: migrate to OpenFX v2 endpoint), deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E15] [E16]

## Detection
The DQ metric crossed its threshold and stayed there: the ratio jumped from 0.86 to 4312.89 at 2026-12-16T02:15:00Z and was still 4312.89 at 03:45:00Z. The DQ task failed on all three attempts and the bad table is already published, so the system will not recover on its own before the 06:00Z CFO email. [E4] [E5] [E1]

## Impact
The 2026-12-15 revenue row in finance.revenue_daily is wrong: total USD revenue is 358,080,191.62 instead of approx. 83,000 (INR overstated ~4313x, EUR and GBP understated because their inverted rates are <1). The DQ check fails and the finance_daily run is failed, so the SLA is breached. If unaddressed, the tier-1 finance dashboard and the 06:00Z CFO daily email will present the inflated revenue; the runbook warns not to let the 06:00Z email go out with a failed check. [E16] [E19] [E3]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table with an SLA of 'previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email' is breached: the 2026-12-15 row was built at 02:04:12Z with revenue_usd inflated ~4313x and the DQ check failed, yet the wrong table is live and feeds the tier-1 finance dashboard and the 06:00Z CFO daily email. Impact is ongoing at 03:45Z with no self-recovery. [E3] [E16] [E1]

## Causal chain
1. Vendor notice VN-5 states OpenFX v2 returns rates as units of each symbol per 1 unit of base currency, with field names unchanged. (2026-11-20T12:00:00Z) [E18]
2. Commit 44475a7a33c2 switches fx-sync to the v2 endpoint with base=USD and leaves parsing unchanged, assuming the response shape is unchanged. (2026-12-15T14:52:00Z) [E10] [E10]
3. The new image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
4. The 00:49Z run fetches v2 rates (INR=84.38819, EUR=0.92472, GBP=0.78788) and writes them verbatim to ref.fx_rates for rate_date 2026-12-15, inverting the USD-per-local-unit contract. (2026-12-16T00:49:21Z) [E14] [E15]
5. finance_daily rebuilds revenue_daily at 02:04:12Z multiplying amount_local by the inverted rate_to_usd, inflating INR revenue_usd to 358,055,631.94 and total_usd to 358,080,191.62. (2026-12-16T02:04:12Z) [E16] [E17]
6. The DQ check revenue_total_vs_28d_median fails on all 3 attempts (ratio 4312.89 > 3.0) and the alert fires at 03:20Z; the inflated table stays published. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5 announces v2 rate semantics (units of symbol per 1 unit of base) with unchanged field names. | E18 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (base=USD). | E7 |
| 2026-12-15T15:40:00Z | Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 v2 rates (INR=84.38819, EUR=0.92472, GBP=0.78788) to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:12Z | finance.revenue_daily is rebuilt for 2026-12-15 with INR revenue_usd 358,055,631.94. | E16 |
| 2026-12-16T02:10:08Z | dq_revenue attempt 1 fails: ratio 4312.89 > 3.0. | E5 |
| 2026-12-16T02:22:08Z | dq_revenue attempt 3 fails and the task instance ends in state failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on revenue_ratio_to_median > 3 for 5 minutes. | E1 |

## Hypotheses considered
- **SUPPORTED**: OpenFX v2 changed the meaning of the FX rate (local units per 1 USD instead of USD per local unit) and fx-sync wrote it unchanged, inverting ref.fx_rates and inflating revenue_usd.. VN-5 documents the v2 semantics; the 00:49Z run logged INR=84.38819 and wrote it to ref.fx_rates, whereas prior days hold INR 0.01184; revenue_daily multiplies local revenue by that rate and the resulting total matches the DQ failure value exactly. [E18] [E15] [E16]
- **REFUTED**: A defect in sql/revenue_daily.sql computes revenue_usd wrongly.. The query is unchanged and simply multiplies amount_local by rate_to_usd as documented; the input rates for 2026-12-15 are the anomaly, and EUR/GBP/USD rows behave consistently with the inverted rates. [E17] [E17]
- **REFUTED**: A real surge or duplication in raw.orders for 2026-12-15 inflated revenue.. Order counts and local revenue for 2026-12-15 (INR 78 orders, 4,242,959.02 local) are in line with prior days (e.g. 77 orders, 4,497,947.87 on 2026-12-14); the inflation appears only in revenue_usd. [E16] [E16]
- **REFUTED**: Cloud Run job start latency in asia-south1 (00:20-01:05Z) delayed fx-rates-sync and caused stale or missing rates.. The provider event only delayed job start; the job ran at 00:49Z and completed successfully, writing 4 rows. The delay explains the late load, not the inverted values. [E8] [E14]

## Confidence and gaps
The vendor notice documents the v2 semantic change, the fx-sync log and ref.fx_rates rows show the inverted rates written for 2026-12-15, and the revenue_daily arithmetic reproduces the alerting ratio 4312.89 exactly. Competing hypotheses (SQL defect, source volume, Cloud Run latency) are refuted by the data.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 83,000

Playbooks used: schema_contract, sql_transformation, data_quality_source, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > - looker/finance-dashboard (tier 1, dashboard)
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > first at 2026-12-16T02:15:00Z value=4312.89; last at 2026-12-16T03:45:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > 2026-12-16T02:10:08Z ERROR   composer/finance_daily: dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > run_id=scheduled__2026-12-16T02:00:00Z | try_number=3 | state=failed
  > end=2026-12-16T02:22:08Z | dag_id=finance_daily | task_id=dq_revenue
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > Response shape is unchanged (rates keyed by currency),
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 30})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E15** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-12' ORDER BY rate_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-12' ORDER BY order_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 2026-12-15 02:04:12+00:00
- **E17** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd,
- **E18** (search_tickets {'query': 'openfx', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
- **E19** (search_tickets {'query': 'fx_rates rate inverted revenue_usd', 'limit': 10})
  > Do not let the 06:00Z CFO email go out with a failed check.

## Usage
LLM calls: 7, input tokens: 104844, output tokens: 10058, tool calls: 19 (triage 11), wall time: 35.0s.
