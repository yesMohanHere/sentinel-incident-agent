# Incident diagnosis: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV1 |
| **Symptom** | Daily USD revenue for order_date 2026-12-15 in bq/finance.revenue_daily is ~4313x its 28-day median (total_usd 358,080,191.62 vs median 83,025.52), driven by INR revenue_usd of 358,055,631.94; the dq_revenue check in composer/finance_daily fails and the DQ alert fires. |
| **First affected component** | `cloudrun/fx-rates-sync` |
| **Alerts in this incident** | 1 |
| **Failure domain** | application_code_defect |
| **Root-cause component** | `cloudrun/fx-rates-sync` |
| **Confidence** | high (0.93) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
The fx-sync migration to OpenFX v2 (commit 44475a7a33c2, image fx-sync:2026.12.15-1) switched the request to base=USD but kept writing the response values as rate_to_usd. Per vendor notice VN-5, v2 returns units of each symbol per 1 unit of base (local per USD), so the 2026-12-15 rates in ref.fx_rates are inverted (INR 84.38819 instead of ~0.01184); sql/revenue_daily.sql multiplies amount_local by rate_to_usd, inflating INR revenue_usd ~7127x. [E10] [E16] [E15]

**Trigger:** commit 44475a7a33c2 (CHG-203) merged 2026-12-15T14:52:00Z and deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E14] [E14] [E12]

## Detection
The DQ metric for finance.revenue_daily jumped from a stable 0.86 to 4312.89 at 2026-12-16T02:15:00Z and is still at that value at the investigation clock 03:45Z; the dq_revenue task failed all 3 tries and the wrong USD revenue is already in the tier-1 table read by the finance dashboard and the 06:00Z CFO email. Nothing self-recovered. [E4] [E5] [E1]

## Impact
All USD revenue figures for order_date 2026-12-15 are wrong: INR revenue_usd is inflated ~7127x (358,055,631.94 instead of approx. 50,237) and EUR/GBP revenue_usd are understated because their rates are inverted too; total_usd is 358,080,191.62 vs a 28-day median of 83,025.52. The DQ check fails, the finance dashboard and the 06:00Z CFO email would publish the wrong numbers, and the SLA is breached. Earlier order dates are unaffected because the join is on rate_date = order_date. [E13] [E13] [E1]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 table finance.revenue_daily holds wrong USD revenue for the latest day, its SLA (previous day built by 03:00Z with DQ checks passing) is breached, the DQ check is failing, and the wrong numbers are already live in the tier-1 finance dashboard and feed the 06:00Z CFO daily email; impact is ongoing with no self-recovery. [E3] [E3] [E16]

## Causal chain
1. Commit 44475a7a33c2 changes fx-sync to call OpenFX v2 with base=USD instead of v1 quote=USD, assuming the response shape and meaning are unchanged. (2026-12-15T14:52:00Z) [E10] [E10]
2. Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
3. The job runs, requests /v2/latest?base=USD and writes the returned values (INR=84.38819, EUR=0.92472, GBP=0.78788) into ref.fx_rates as rate_to_usd for rate_date 2026-12-15, although v2 quotes units of symbol per unit of base. (2026-12-16T00:49:21Z) [E14] [E16] [E12]
4. finance_daily builds finance.revenue_daily multiplying amount_local by the inverted rate_to_usd, so INR revenue_usd becomes 358,055,631.94 and total_usd 358,080,191.62. (2026-12-16T02:00:00Z) [E15] [E13]
5. dq_revenue fails the revenue_total_vs_28d_median check on all 3 tries and the DQ alert fires; the ratio metric stays at 4312.89 through 03:45Z. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges the fx-sync migration to OpenFX v2 (base=USD). | E7 |
| 2026-12-15T15:40:00Z | Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. | E7 |
| 2026-12-16T00:49:09Z | fx-rates-sync requests the v2 endpoint with base=USD. | E14 |
| 2026-12-16T00:49:21Z | Job writes 4 inverted rates to ref.fx_rates for rate_date 2026-12-15. | E14 |
| 2026-12-16T02:10:08Z | dq_revenue try 1 fails the revenue_total_vs_28d_median check. | E5 |
| 2026-12-16T02:15:00Z | DQ ratio metric jumps from 0.86 to 4312.89. | E4 |
| 2026-12-16T02:22:08Z | dq_revenue try 3 fails; task instance ends failed. | E6 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires on the ratio metric. | E1 |

## Hypotheses considered
- **SUPPORTED**: fx-sync v2 migration (44475a7a33c2) sends base=USD and stores the returned local-per-USD values as rate_to_usd, inverting the 2026-12-15 rates and inflating INR revenue_usd.. The job log shows the base=USD request and the inverted values (INR=84.38819), ref.fx_rates holds them as rate_to_usd, VN-5 documents that v2 quotes units of symbol per unit of base, and revenue_daily multiplies amount_local by rate_to_usd, reproducing 358,055,631.94. [E14] [E16] [E12]
- **REFUTED**: OpenFX v2 returned wrong or malformed rates (vendor-side data defect).. The returned values are exactly what VN-5 says v2 returns (units of symbol per unit of base); the data is correct, our code misinterprets it. [E16] [E14]
- **REFUTED**: Cloud Run asia-south1 job start-latency event delayed fx-rates-sync and caused stale or missing rates for 2026-12-15.. The event ended at 01:05Z and the job completed successfully at 00:49Z, writing all 4 rows for rate_date 2026-12-15; the values are inverted, not stale or missing. [E8] [E14]
- **REFUTED**: Composer retry bump (b34603d69eed) or the finance dataset dataViewer grant caused the DQ failure or wrong revenue values.. The retry bump only changed retries from 1 to 2 and the IAM grant only added read access for finance-analysts; neither touches the FX rate or revenue computation, and the wrong values are already in ref.fx_rates. [E11] [E7]

## Confidence and gaps
The inverted rates are directly observed in ref.fx_rates and the fx-sync log, the vendor notice documents the v2 semantic change, and the revenue_daily SQL reproduces the exact inflated INR revenue_usd; all other candidate causes are ruled out by evidence.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 7127; impact: 50,237; root_cause.summary: 7127

Playbooks used: application_code_defect, data_quality_source, gcp_service, infra_config_change

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
  > - looker/finance-dashboard (tier 1, dashboard)
- **E4** (get_metric {'metric': 'custom.googleapis.com/dq/revenue_ratio_to_median', 'resource': 'bq/finance.revenue_daily', 'start': '2026-12-15T21:20:00Z'})
  > anomalous points (robust z\>5): 7; first at 2026-12-16T02:15:00Z value=4312.89; last at 2026-12-16T03:45:00Z value=4312.89
  > first at 2026-12-16T02:15:00Z value=4312.89
  > last at 2026-12-16T03:45:00Z value=4312.89
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-15T23:20:00Z', 'limit': 25})
  > DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15: total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > total_usd=358,080,191.62 median_28d=83,025.52 ratio=4312.89 \> 3.0
  > dq_revenue (try 1/3): DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
- **E6** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-15T15:20:00Z', 'limit': 12})
  > error=DQ check revenue_total_vs_28d_median FAILED for order_date 2026-12-15
  > end=2026-12-16T02:22:08Z | dag_id=finance_daily | task_id=dq_revenue
- **E7** (list_changes {'start': '2026-12-14T15:20:00Z'})
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
  > Deployed image fx-sync:2026.12.15-1
  > Granted roles/bigquery.dataViewer on dataset finance to group:finance-analysts@kestrel.example.com
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > Response shape is unchanged (rates keyed by currency)
- **E11** (repo_show {'commit': 'b34603d69eed'})
  > default_args={"retries": 2, "retry_delay": timedelta(minutes=5)}
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40', 'max_rows': 40})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E13** (query_warehouse {'sql': "SELECT order_date, currency, SUM(revenue_local) AS rev_local, SUM(revenue_usd) AS rev_usd FROM finance.revenue_daily WHERE order_date >= '2026-12-10' GROUP BY 1,2 ORDER BY 1 DESC, 2", 'max_rows': 60})
  > 2026-12-15 | INR | 4242959.02 | 358055631.94
  > 2026-12-14 | INR | 4497947.87 | 53255.7
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T23:00:00Z', 'limit': 20, 'order': 'oldest'})
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > rates: EUR=0.92472 GBP=0.78788 INR=84.38819 USD=1.0
  > Fetched 4 rates
- **E15** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E16** (search_tickets {'query': 'openfx v2 base quote rate inversion CHG-203', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.

## Usage
LLM calls: 6, input tokens: 82843, output tokens: 7741, tool calls: 16 (triage 11), wall time: 27.3s.
