# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Daily USD revenue for order_date 2026-12-15 in finance.revenue_daily is 358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89), driven by INR revenue_usd of 358,055,631.94 versus ~53k on prior days; the DQ check revenue_total_vs_28d_median failed on all three attempts and the alert fired at 03:20Z. |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | schema_contract |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
OpenFX v2 returns rates as units of each symbol per 1 USD, but fx-rates-sync's v2 migration kept the old parsing and wrote those values straight into ref.fx_rates.rate_to_usd (documented as USD per 1 unit of local currency), so the 2026-12-15 rates are inverted (INR 84.38819 instead of ~0.0118) and revenue_daily multiplied local amounts by them. [E10] [E17] [E16]

**Trigger:** commit 44475a7a33c2 (CHG-203) migrating fx-rates-sync to the OpenFX v2 endpoint, deployed as fx-sync:2026.12.15-1

**Failure observed directly:** [E12] [E14] [E17]

## Detection
The alert reflects genuinely wrong published data: 2026-12-15 revenue_usd is ~4300x the 28-day median because the FX rates loaded for that date are inverted, the DQ check correctly fails, and the bad rows are already in the tier-1 table read by the finance dashboard and the 06:00Z CFO email. Nothing has recovered and someone must correct the rates and rebuild before 06:00Z. [E5] [E1] [E12]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still at 4312.89 at the investigation clock, the dq_revenue task failed after 3 tries, and finance.revenue_daily still holds the wrong 2026-12-15 revenue figures that the 06:00Z CFO email and dashboard read. [E4] [E6] [E20]

## Impact
finance.revenue_daily for 2026-12-15 is wrong: total USD revenue 358,080,191.62 instead of ~83k, INR overstated ~6700x and EUR/GBP understated because the inverted rates were multiplied in; the DQ gate failed but the table was already overwritten, so the finance dashboard and the 06:00Z CFO email will show wrong revenue unless the 2026-12-15 FX rates are corrected and the table rebuilt. Earlier dates are unaffected. [E20] [E15] [E19]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance.revenue_daily is wrong for 2026-12-15 and its SLA (previous day built by 03:00Z with DQ checks passing) is breached; the bad rows are already published to the tier-1 finance dashboard and will feed the 06:00Z CFO daily email, so executive-facing revenue figures are wrong with ongoing impact. [E3] [E1] [E20]

## Causal chain
1. OpenFX v2 changes the meaning of /latest rates to units of each symbol per 1 USD (announced in vendor notice VN-5). (2026-11-20T12:00:00Z) [E17]
2. Commit 44475a7a33c2 switches fx-rates-sync to the v2 endpoint assuming the response shape is unchanged, so no inversion is applied; deployed as fx-sync:2026.12.15-1. (2026-12-15T14:52:00Z) [E10] [E7]
3. The job runs successfully and writes the inverted v2 rates into ref.fx_rates for rate_date 2026-12-15 (INR 84.38819, EUR 0.92472, GBP 0.78788). (2026-12-16T00:49:21Z) [E14] [E12]
4. build_revenue joins raw.orders to ref.fx_rates and multiplies amount_local by rate_to_usd, overwriting finance.revenue_daily with 2026-12-15 INR revenue_usd of 358,055,631.94. (2026-12-16T02:04:08Z) [E16] [E19]
5. dq_revenue fails the revenue_total_vs_28d_median check (ratio 4312.89 > 3.0) on all three attempts and the DQ metric stays at 4312.89, firing the alert at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-11-20T12:00:00Z | OpenFX vendor notice VN-5: v1 retired 2027-01-31; v2 returns rates as units of each symbol per 1 unit of base currency. | E17 |
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 migrates fx-sync to the OpenFX v2 endpoint (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | cloudrun/fx-rates-sync deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:08Z | build_revenue writes 4 rows to finance.revenue_daily for order_date 2026-12-15 with the bad conversion. | E19 |
| 2026-12-16T02:10:08Z | dq_revenue fails revenue_total_vs_28d_median (ratio 4312.89 > 3.0), try 1/3. | E5 |
| 2026-12-16T02:22:08Z | dq_revenue fails on try 3/3; DAG run failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on revenue_ratio_to_median > 3 for 5 minutes. | E1 |

## Hypotheses considered
- **SUPPORTED**: OpenFX v2 changed the meaning of the rate values (units of symbol per 1 USD instead of USD per 1 unit of symbol) and fx-rates-sync stored the inverted rates in ref.fx_rates for 2026-12-15, so revenue_daily converted local amounts the wrong way.. Vendor notice VN-5 states the v2 semantics; the 2026-12-15 rows in ref.fx_rates are the exact inverse of prior days (INR 84.38819 vs ~0.0118) and revenue_daily multiplies amount_local by rate_to_usd. [E17] [E12] [E16]
- **SUPPORTED**: Our own fx-sync migration (commit 44475a7a33c2, CHG-203) switched to the v2 endpoint without inverting the returned rates, so the defect is in our code.. The diff only changes the URL to base=USD and asserts the response shape is unchanged, with no inversion; the job then logged and wrote the inverted values. [E10] [E10] [E14]
- **REFUTED**: The Cloud Run asia-south1 job-start latency event (00:20-01:05Z) delayed fx-rates-sync and caused stale or missing FX rates for 2026-12-15.. The provider event only delayed job start; the job ran at 00:49, fetched 4 rates and wrote 4 rows successfully, so the rates were present but inverted. [E8] [E14]
- **REFUTED**: The finance_daily orchestration or DQ machinery itself broke, unrelated to data values.. build_revenue succeeded on all three days and the DQ task failed with a value-based check on the 2026-12-15 total, so the machinery worked and correctly flagged bad data. [E18] [E5]

## Confidence and gaps
The vendor notice, the code diff, the job log, the inverted fx_rates rows and the resulting revenue_daily values all line up and explain the exact ratio 4312.89; the only unverified detail is the exact OpenFX v2 response body, which the job log and stored rows already reflect.

Figures not found in the evidence (calculated by the model; check before relying on them): detection.rationale: 4300; symptom: 53; impact: 83; impact: 6700

Playbooks used: schema_contract, application_code_defect, gcp_service, data_pipeline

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
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
  > try_number=3 | state=failed | duration_s=61
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > v2 takes base= instead of quote=. Response shape is unchanged (rates keyed by currency)
  > Response shape is unchanged (rates keyed by currency)
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T15:00:00Z', 'limit': 30})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
- **E15** (query_warehouse {'sql': "SELECT order_date, currency, orders, revenue_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-12' ORDER BY order_date DESC, currency"})
  > 2026-12-15 | INR | 78 | 358055631.94
- **E16** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > -- rate_to_usd = USD per 1 unit of local currency (ref.fx_rates)
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E17** (search_tickets {'query': 'openfx'})
  > v1 returned the value of 1 unit of each symbol in the quote currency. Field names are unchanged.
  > API v1 will be retired on 2027-01-31; please migrate to v2.
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
- **E18** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-14T00:00:00Z', 'limit': 20})
  > finance_daily.build_revenue success: 3
- **E19** (search_logs {'contains': 'revenue_daily|finance-dashboard|CFO|looker', 'start': '2026-12-16T00:00:00Z', 'limit': 20})
  > build_revenue: wrote 4 rows to finance.revenue_daily for order_date 2026-12-15
- **E20** (query_warehouse {'sql': 'SELECT order_date, ROUND(SUM(revenue_usd),2) AS total_usd, SUM(orders) AS orders, MAX(built_at) AS built_at FROM finance.revenue_daily GROUP BY 1 ORDER BY 1 DESC LIMIT 10'})
  > 2026-12-15 | 358080191.62 | 116 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | 71671.09 | 106 | 2026-12-15 02:04:12+00:00

## Usage
LLM calls: 7, input tokens: 108559, output tokens: 8551, tool calls: 20 (triage 11), wall time: 45.0s.
