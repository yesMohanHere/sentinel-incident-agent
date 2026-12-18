# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Failure domain** | api_dependency |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The fx-rates-sync migration to OpenFX v2 changed the request to base=USD, but v2 returns rates as units of local currency per 1 USD (the inverse of v1). Those inverted values were written into ref.fx_rates.rate_to_usd, which is defined as USD per 1 unit of local currency, and sql/revenue_daily.sql multiplies amount_local * rate_to_usd, so every non-USD currency's 2026-12-15 revenue_usd is wrong. [E9] [E17] [E16]

**Trigger:** commit 44475a7a33c2 (fx-sync: migrate to OpenFX v2 endpoint), deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

## Detection
The DQ check failed deterministically 3/3 on 2026-12-15 revenue, and the bad rows were already written to the tier-1 table at 02:04Z before the check ran, so wrong data is live and will not self-heal. [E4] [E18] [E1]

## Impact
finance.revenue_daily for order_date 2026-12-15 reports total_usd=358,080,191.62 instead of ~83k (ratio 4312.89 vs 28-day median): INR revenue_usd 358,055,631.94 instead of ~50k, EUR 7,460.65 instead of ~8,750, GBP 3,160.55 instead of ~5,090. The finance dashboard and the 06:00Z CFO daily email read this table; if unaddressed the CFO receives grossly wrong revenue and the DQ check remains failed.

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `bq/finance.revenue_daily`, `composer/finance_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table finance.revenue_daily holds wrong USD revenue for 2026-12-15 (INR inflated ~7121x, EUR/GBP understated) and is already being read by the tier-1 finance dashboard and the 06:00Z CFO email; the SLA (previous day built by 03:00Z with DQ checks passing) is breached and the impact is ongoing until the table is rebuilt.

## Causal chain
1. fx-rates-sync is migrated to OpenFX v2 and the request is changed from quote=USD to base=USD, assuming the response semantics are unchanged. (2026-12-15T14:52:00Z) [E9] [E9]
2. The deployed job calls the v2 endpoint and receives inverted rates (INR=84.38819, EUR=0.92472, GBP=0.78788) and writes them to ref.fx_rates for rate_date 2026-12-15. (2026-12-16T00:49:17Z) [E13] [E14]
3. build_revenue joins raw.orders to ref.fx_rates and multiplies amount_local by the inverted rate_to_usd, producing revenue_usd=358,055,631.94 for INR on 2026-12-15. (2026-12-16T02:04:12Z) [E15] [E16]
4. dq_revenue compares total_usd to the 28-day median, fails 3/3 with ratio 4312.89, and the DQ alert fires. (2026-12-16T02:10:08Z) [E4] [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (base=USD instead of quote=USD). | E9 |
| 2026-12-15T15:40:00Z | cloudrun/fx-rates-sync deployed with image fx-sync:2026.12.15-1. | E6 |
| 2026-12-16T00:49:05Z | fx-rates-sync runs (delayed by Cloud Run asia-south1 start latency) and fetches 4 inverted rates from the v2 endpoint. | E13 |
| 2026-12-16T00:49:21Z | Job writes 4 rows to ref.fx_rates for rate_date 2026-12-15 with inverted rate_to_usd values. | E13 |
| 2026-12-16T02:04:12Z | build_revenue rebuilds finance.revenue_daily for 2026-12-15 using the inverted rates; INR revenue_usd becomes 358,055,631.94. | E15 |
| 2026-12-16T02:10:08Z | dq_revenue fails the revenue_total_vs_28d_median check (ratio 4312.89 > 3.0), retried twice and fails. | E4 |
| 2026-12-16T03:20:00Z | Cloud Monitoring DQ alert DQ-20261216-0320 fires on bq/finance.revenue_daily. | E1 |

## Hypotheses considered
- **SUPPORTED**: FX sync migration to OpenFX v2 inverted the rate semantics (base=USD returns local-per-USD), so revenue_usd is multiplied by the inverse rate for every non-USD currency.. Vendor notice VN-5 states v2 returns units of symbol per 1 base unit; the job logged INR=84.38819 and ref.fx_rates holds 84.38819 vs 0.01184 the day before; revenue_daily multiplies amount_local by rate_to_usd, giving INR revenue_usd 358,055,631.94. [E17] [E14] [E15]
- **REFUTED**: Upstream data quality issue: raw.orders duplicated or inflated for 2026-12-15 (e.g. CDC replay).. Order counts and revenue_local for 2026-12-15 (78 INR, 15 EUR, 6 GBP, 17 USD) are in line with prior days; only revenue_usd is wrong, and the implied rate equals the inverted FX rate. [E15] [E15]
- **REFUTED**: Cloud Run asia-south1 job start latency (00:20-01:05Z) delayed fx-rates-sync and caused stale or missing rates.. The job started late at 00:49Z but completed successfully and wrote 4 rows for 2026-12-15; the values, not their presence, are wrong. [E7] [E13]
- **REFUTED**: False alarm / expected behaviour (announced backfill or one-off large order), or the IAM grant / retry bump caused it.. The DQ check failed 3/3 on objectively wrong values with no backfill notice; the IAM grant is read-only and the retry bump only changed retries 1->2. [E4] [E10]

## Confidence and gaps
The mechanism is fully evidenced end to end: the v2 request change in the commit, the vendor notice describing the inverted semantics, the logged and stored inverted rates, the SQL that multiplies by rate_to_usd, and the resulting revenue rows and DQ failure. Competing causes (raw.orders duplication, Cloud Run latency, IAM, retry bump) are refuted by data.

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median. The finance dashboard and the CFO daily email read this table at 06:00Z.
- **E3** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
- **E7** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Elevated job start latency for Cloud Run jobs in asia-south1
- **E9** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > -    url = f"{base}/{version}/latest?symbols={symbols}&quote=USD"
  > v2 takes base= instead of quote=. Response shape is unchanged (rates keyed by currency),
- **E10** (repo_show {'commit': 'b34603d69eed'})
  > +         default_args={"retries": 2, "retry_delay": timedelta(minutes=5)}) as dag:
- **E13** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 20})
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
- **E14** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-12' ORDER BY rate_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:31:40+00:00
- **E15** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_local, revenue_usd, ROUND(revenue_usd/NULLIF(revenue_local,0),6) AS implied_rate, built_at FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-12' ORDER BY order_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 84.38819
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 0.01184
- **E16** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd,
- **E17** (search_tickets {'query': 'openfx OR fx_rates OR fx-sync OR rate_to_usd', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD). v1 returned the value of 1 unit of each symbol in the quote currency.
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency (base defaults to USD).
- **E18** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-15T23:00:00Z', 'limit': 15})
  > start=2026-12-16T02:00:08Z | end=2026-12-16T02:04:08Z | dag_id=finance_daily | task_id=build_revenue | run_id=scheduled__2026-12-16T02:00:00Z | try_number=1 | state=success

## Usage
LLM calls: 6, input tokens: 79132, output tokens: 7994, tool calls: 18 (triage 10), wall time: 35.5s.
