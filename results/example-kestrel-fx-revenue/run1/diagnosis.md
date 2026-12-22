# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | finance.revenue_daily for order_date 2026-12-15 shows total_usd of 358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89), far above the >3 threshold; the dq_revenue task failed 3/3 and the ratio metric has been stuck at 4312.89 since 02:15Z. |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The OpenFX v2 migration changed the request to base=USD, and v2 returns rates as units of each symbol per 1 USD (the inverse of v1). jobs/fx_sync/main.py still writes those values straight into rate_to_usd, so ref.fx_rates for 2026-12-15 holds inverted rates (INR 84.38819 instead of ~0.0118) and revenue_daily multiplies local amounts by them. [E10] [E19] [E17]

**Trigger:** commit 44475a7a33c2 (CHG-203) merged 2026-12-15T14:52Z and deployed as fx-sync:2026.12.15-1 at 2026-12-15T15:40Z

**Failure observed directly:** [E12] [E14] [E17]

## Detection
The DQ check on the tier-1 finance.revenue_daily table failed all three attempts and the ratio metric is still at 4312.89 at the investigation clock; the bad rows are live in the table that the finance dashboard and the 06:00Z CFO email read, so the system will not recover on its own. [E5] [E4] [E1]

## Impact
The 2026-12-15 partition of finance.revenue_daily is wrong in USD: INR revenue_usd is 358,055,631.94 instead of approx. 50,237, EUR 7,460.65 instead of approx. 8,753 and GBP 3,160.55 instead of approx. 5,088, while order counts and revenue_local are normal. The DQ failure does not roll the table back, so the finance dashboard and the 06:00Z CFO daily email will report a ~4,590x overstated revenue day unless the rates are corrected and the table rebuilt. [E16] [E1] [E3]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `bq/finance.revenue_daily`, `composer/finance_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table is wrong and live: the DQ gate failed but build_revenue had already replaced the table, so the 2026-12-15 USD revenue is overstated by roughly 4,590x (approx. 358.08M vs approx. 78,016 at the previous day's close rates). The SLA (previous day built by 03:00Z with DQ checks passing) is breached and the error propagates to the tier-1 finance dashboard and the 06:00Z CFO daily email. [E3] [E1] [E16]

## Causal chain
1. OpenFX v2 returns rates as units of each symbol per 1 USD, the inverse of the v1 quote=USD semantics the code assumes. (2026-11-20T12:00:00Z) [E17] [E19]
2. Commit 44475a7a33c2 switches fx-sync to the v2 endpoint with base=USD and is deployed as fx-sync:2026.12.15-1; the parsing is left unchanged. (2026-12-15T15:40:00Z) [E10] [E7]
3. The 00:49Z run fetches the inverted rates and writes them into ref.fx_rates as rate_to_usd for rate_date 2026-12-15. (2026-12-16T00:49:21Z) [E14] [E12]
4. build_revenue multiplies amount_local by the inverted rate_to_usd and replaces finance.revenue_daily, producing revenue_usd of 358,055,631.94 for INR. (2026-12-16T02:04:12Z) [E15] [E16]
5. dq_revenue fails 3/3 with ratio 4312.89 and the ratio metric stays at 4312.89, firing alert DQ-20261216-0320. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5: v1 retires 2027-01-31; v2 returns rates as units of each symbol per 1 unit of base. | E17 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to the OpenFX v2 endpoint (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | cloudrun/fx-rates-sync deployed as image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 elevated job start latency begins (resolved 01:05Z); fx-rates-sync starts late at 00:49Z. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:12Z | build_revenue replaces finance.revenue_daily with the inflated 2026-12-15 USD revenue. | E16 |
| 2026-12-16T02:10:08Z | dq_revenue fails (try 1/3) on revenue_total_vs_28d_median; retries fail at 02:16 and 02:22. | E5 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires; ratio metric still 4312.89 at 03:45Z. | E4 |

## Hypotheses considered
- **SUPPORTED**: The OpenFX v2 migration (commit 44475a7a33c2, deployed 15:40Z) inverted the FX rates written to ref.fx_rates, inflating revenue_usd.. The vendor notice states v2 returns units per 1 base unit, the diff switched to base=USD without changing parsing, the job log shows INR=84.38819, and ref.fx_rates for 2026-12-15 holds inverted values while earlier days are normal. [E17] [E12] [E10]
- **REFUTED**: raw.orders for 2026-12-15 contains duplicated or out-of-range values inflating the total (data_quality_source).. Order counts and revenue_local for 2026-12-15 (15/6/78/17 orders, INR 4,242,959.02) are in line with 2026-12-13 and 2026-12-14; only revenue_usd is wrong. [E16] [E16]
- **REFUTED**: sql/revenue_daily.sql double-counts via a join fan-out after a model change (sql_transformation).. The SQL joins on rate_date and currency (one rate row per currency per day), order counts match raw, revenue_local is normal, and the file has not changed since 2026-11-18. [E15] [E20]
- **REFUTED**: The Cloud Run asia-south1 job-start latency incident (00:20-01:05Z) delayed fx-rates-sync and caused stale or missing rates (gcp_service).. The job started late at 00:49Z but completed successfully and wrote all 4 rows; the values are inverted, not stale or missing. The delay only shifted the write later. [E8] [E14]

## Confidence and gaps
Vendor notice VN-5, the commit diff, the fx-rates-sync log, the inverted ref.fx_rates rows and the revenue_daily aggregates all agree on the mechanism; the only unverified detail is whether any other consumer reads ref.fx_rates directly.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 4,590; severity_rationale: 4,590; severity_rationale: 358.08; severity_rationale: 78,016

Playbooks used: application_code_defect, data_quality_source, sql_transformation, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median.
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > - looker/finance-dashboard (tier 1, dashboard)
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > last=4312.89 at 2026-12-16T03:45:00Z
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED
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
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 25})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
  > ON r.rate_date = o.order_date AND r.currency = o.currency
- **E16** (query_warehouse {'sql': "SELECT d.order_date, d.currency, d.orders, d.revenue_local, d.revenue_usd, d.built_at,\n       ROUND(d.revenue_local * p.rate_to_usd, 2) AS usd_at_prev_day_rate\nFROM finance.revenue_daily d\nLEFT JOIN ref.fx_rates p ON p.currency = d.currency AND p.rate_date = DATE '2026-12-14'\nWHERE d.order_date >= DATE '2026-12-13'\nORDER BY d.order_date DESC, d.currency"})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00 | 50236.63
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 2026-12-15 02:04:12+00:00 | 53255.7
- **E17** (search_tickets {'query': 'OpenFX', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
- **E19** (repo_grep {'pattern': 'rate_to_usd|fx_rates'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E20** (repo_log {'path': 'sql/revenue_daily.sql', 'since': 'now-30d', 'limit': 10})
  > sql: exclude cancelled orders from revenue_daily (FIN-88)

## Usage
LLM calls: 5, input tokens: 77408, output tokens: 8956, tool calls: 20 (triage 11), wall time: 30.4s.
