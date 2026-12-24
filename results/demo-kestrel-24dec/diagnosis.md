# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | The data-quality metric custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily jumped from 0.86 to 4312.89 at 02:15Z and stayed there; the dq_revenue task failed three times on revenue_total_vs_28d_median for order_date 2026-12-15, and the alert DQ-20261216-0320 fired at 03:20Z. |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.9) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z) changed the request to base=USD but kept the assumption that the API returns USD per 1 unit of local currency. OpenFX v2 returns units of each symbol per 1 unit of base, so the job wrote inverted rates into ref.fx_rates for 2026-12-15 (INR 84.38819 instead of approx. 0.01184), and revenue_daily multiplied local amounts by them. [E20] [E10] [E15]

**Trigger:** commit 44475a7a33c2 (CHG-203) merged 2026-12-15T14:52:00Z and deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E17] [E19]

## Detection
The alert reflects genuinely wrong data in a tier-1 table: 2026-12-15 revenue_usd is inflated to 358,080,191.62 against a 28-day median of 83,025.52, the DQ gate failed, and nothing has corrected it before the 06:00Z consumer read. [E5] [E1]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ ratio is still at 4312.89 at 03:45Z, the dq_revenue task failed all three tries, and finance.revenue_daily still holds the wrong 2026-12-15 USD revenue that the 06:00Z CFO email and dashboard read. [E4] [E6] [E16]

## Impact
finance.revenue_daily for order_date 2026-12-15 is wrong: INR revenue_usd is 358,055,631.94 instead of approx. 50k, EUR 7,460.65 and GBP 3,160.55 are understated, and the day total is 358,080,191.62 vs a 28-day median of 83,025.52. The dq_revenue task failed and was not made good. If uncorrected, the 06:00Z CFO email and the finance dashboard will publish the wrong revenue figure; earlier dates (through 2026-12-14) are unaffected. [E16] [E5] [E20]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: A tier-1 finance table (SLA: previous day built by 03:00Z with DQ checks passing) now holds wrong USD revenue for 2026-12-15, the DQ gate failed, and the tier-1 finance dashboard and the 06:00Z CFO daily email read this table, so executive-facing data is wrong and the SLA is breached with impact still ongoing. [E3] [E1] [E16]

## Causal chain
1. Commit 44475a7a33c2 switches fx-sync to OpenFX v2 with base=USD while the code still assumes the response is USD per 1 unit of local currency; the vendor notice says v2 returns units of each symbol per 1 unit of base. (2026-12-15T14:52:00Z) [E10] [E20] [E19]
2. The new image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
3. The job runs at 00:49Z, fetches the inverted v2 rates and writes them to ref.fx_rates for rate_date 2026-12-15 (INR 84.38819 instead of approx. 0.01184). (2026-12-16T00:49:21Z) [E14] [E17]
4. finance_daily.build_revenue joins raw.orders to ref.fx_rates and overwrites finance.revenue_daily for 2026-12-15; INR revenue_usd becomes 358,055,631.94 and EUR/GBP are understated. (2026-12-16T02:04:12Z) [E15] [E16]
5. dq_revenue fails the revenue_total_vs_28d_median check on all three tries (ratio 4312.89 > 3.0) and the DQ metric jumps to 4312.89, firing alert DQ-20261216-0320 at 03:20Z. (2026-12-16T02:10:08Z) [E5] [E4] [E1]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to the OpenFX v2 endpoint (CHG-203). | E7 |
| 2026-12-15T15:40:00Z | cloudrun/fx-rates-sync is deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:04:12Z | finance_daily.build_revenue rebuilds finance.revenue_daily with the wrong 2026-12-15 USD revenue. | E16 |
| 2026-12-16T02:10:08Z | dq_revenue try 1 fails the revenue_total_vs_28d_median check. | E5 |
| 2026-12-16T02:22:08Z | dq_revenue try 3 fails and the task ends in state failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on the revenue ratio metric. | E1 |
| 2026-12-16T03:45:00Z | Metric is still at 4312.89 at the investigation clock; no correction has occurred. | E4 |

## Hypotheses considered
- **SUPPORTED**: The fx-sync OpenFX v2 migration inverted the FX rate semantics (v2 base=USD returns local-per-USD, while ref.fx_rates.rate_to_usd and revenue_daily expect USD-per-local), so 2026-12-15 revenue_usd is wrong.. The vendor notice states v2 returns units of each symbol per 1 unit of base; the job wrote INR 84.38819 for 2026-12-15 (prior days approx. 0.01184) and the code comment still assumes USD-per-local; the wrong revenue follows directly from that rate. [E20] [E17] [E19]
- **REFUTED**: raw.orders for 2026-12-15 contained duplicated or out-of-range amounts inflating revenue.. raw.orders for 2026-12-15 has no duplicate order_ids and normal volumes and amounts (INR sum 4,242,959.02, max 97,901.72), in line with prior days. [E21]
- **REFUTED**: The Cloud Run asia-south1 job-start latency event (00:20-01:05Z) or the retries bump caused the DQ failure.. The provider notice says executions were not lost and completed normally; fx-rates-sync completed successfully at 00:49:25Z and build_revenue ran at its usual 02:00Z slot, so the delay changed no output. [E8] [E14] [E18]
- **REFUTED**: The IAM dataViewer grant on finance at 21:30Z or a credential/connectivity problem caused the anomaly.. The grant only adds read access for finance-analysts and cannot alter table contents; fx-sync authenticated and fetched rates successfully, and the wrong values are a semantic inversion, not an access error. [E7] [E14]

## Confidence and gaps
The vendor notice, the changed request line, the code comment, the written rates and the resulting revenue all line up, and the alternative causes (raw data, Cloud Run latency, IAM) are directly refuted by warehouse and log evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 50

Playbooks used: application_code_defect, data_quality_source, gcp_service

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
  > first at 2026-12-16T02:15:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > state=failed | duration_s=61 | error=DQ check revenue_total_vs_28d_median FAILED
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
  > Granted roles/bigquery.dataViewer on dataset finance to group:finance-analysts@kestrel.example.com
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T12:00:00Z', 'limit': 25})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Execution completed successfully
  > Fetched 4 rates
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E16** (query_warehouse {'sql': "SELECT order_date, currency, orders, ROUND(revenue_local,2) AS revenue_local, revenue_usd, built_at FROM finance.revenue_daily WHERE order_date >= DATE '2026-12-12' ORDER BY order_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
- **E17** (query_warehouse {'sql': "SELECT rate_date, currency, rate_to_usd, source, loaded_at FROM ref.fx_rates WHERE rate_date >= DATE '2026-12-12' ORDER BY rate_date, currency", 'max_rows': 40})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E18** (list_pipeline_runs {'dag_id': 'finance_daily', 'start': '2026-12-14T00:00:00Z', 'limit': 20})
  > start=2026-12-16T02:00:08Z | end=2026-12-16T02:04:08Z | dag_id=finance_daily | task_id=build_revenue
- **E19** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
- **E20** (search_tickets {'query': 'openfx fx rates', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.
- **E21** (query_warehouse {'sql': "SELECT order_date, currency, COUNT(*) AS n_orders, COUNT(DISTINCT order_id) AS n_distinct_orders, ROUND(SUM(amount_local),2) AS sum_local, ROUND(AVG(amount_local),2) AS avg_local, ROUND(MAX(amount_local),2) AS max_local FROM raw.orders WHERE order_date >= DATE '2026-12-13' GROUP BY 1,2 ORDER BY 1,2", 'max_rows': 30})
  > 2026-12-15 | INR | 78 | 78 | 4242959.02 | 54396.91 | 97901.72

## Usage
LLM calls: 7, input tokens: 109403, output tokens: 9330, tool calls: 21 (triage 11), wall time: 62.9s.
