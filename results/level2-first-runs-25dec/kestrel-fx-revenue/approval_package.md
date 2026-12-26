# Approval package: finance.revenue_daily total vs 28-day median

*Alert DQ-20261216-0320 fired 2026-12-16T03:20:00Z; investigated at 2026-12-16T03:45:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Decision** | WAITING FOR A DECISION (revision 1) |
| **What broke** | The data-quality check on finance.revenue_daily failed for order_date 2026-12-15: total USD revenue 358,080,191.62 against a 28-day median of 83,025.52 (ratio 4312.89 > 3.0), firing alert DQ-20261216-0320; the ratio metric has been anomalous since 02:15Z and the dq_revenue task failed after 3 tries. |
| **Why** | The fx-rates-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z) changed the request to base=USD but kept the v1 assumption that the API returns USD per 1 unit of local currency. OpenFX v2 returns units of each symbol per 1 unit of base, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of ~0.0118), and sql/revenue_daily.sql multiplying amount_local * rate_to_usd inflated revenue_usd. |
| **What to change** | Code change: Keep the OpenFX v2 migration but invert the returned rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency again, make the ref.fx_rates write idempotent per (rate_date, currency), then rebuild ref.fx_rates and finance.revenue_daily for 2026-12-15 and re-run the DQ task. **(PROPOSED, NOT APPLIED)** |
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

Keep the OpenFX v2 migration but invert the returned rates in jobs/fx_sync/main.py so rate_to_usd is USD per 1 unit of local currency again, make the ref.fx_rates write idempotent per (rate_date, currency), then rebuild ref.fx_rates and finance.revenue_daily for 2026-12-15 and re-run the DQ task. [E20] [E19] [E16]

Why this fixes it: OpenFX v2 with base=USD returns units of each symbol per 1 USD (INR=84.38819), while rate_to_usd is defined as USD per 1 unit of local currency; sql/revenue_daily.sql multiplies amount_local * rate_to_usd, so the inverted rates inflated revenue_usd. Inverting in fetch_rates restores the contract the SQL and glossary already assume, keeps the required v1 sunset migration, and the idempotent write is needed so the repair re-run does not append duplicate rows that would fan out the join.

Component: `cloudrun/fx-rates-sync` (owner: fin-data). Urgency: now.

Proposed patch (proposed, not applied):

````diff
--- a/jobs/fx_sync/main.py
+++ b/jobs/fx_sync/main.py
@@ -18,8 +18,11 @@
     resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=cfg["timeout_s"])
     resp.raise_for_status()
     payload = resp.json()
-    # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.
-    return {ccy: float(payload["rates"][ccy]) for ccy in cfg["currencies"]}
+    # OpenFX v2 /latest?base=USD returns units of each symbol per 1 USD
+    # (e.g. INR=84.38819). rate_to_usd is USD per 1 unit of local currency,
+    # so invert; USD is the base and stays 1.0.
+    return {ccy: (1.0 if ccy == "USD" else 1.0 / float(payload["rates"][ccy]))
+            for ccy in cfg["currencies"]}
 
 
 def main() -> None:
@@ -31,7 +34,20 @@
     log.info("rates: %s", " ".join(f"{k}={v}" for k, v in sorted(rates.items())))
     rate_date = (dt.datetime.utcnow() - dt.timedelta(days=1)).date().isoformat()
     rows = [{"rate_date": rate_date, "currency": k, "rate_to_usd": v, "source": "openfx"} for k, v in rates.items()]
-    bigquery.Client().insert_rows_json(cfg["target_table"], rows)
+    # Upsert on (rate_date, currency) so a re-run replaces the day's rates
+    # instead of appending duplicates that would fan out the revenue join.
+    client = bigquery.Client()
+    client.query(
+        f"MERGE {cfg['target_table']} t "
+        "USING UNNEST(@rows) s "
+        "ON t.rate_date = s.rate_date AND t.currency = s.currency "
+        "WHEN MATCHED THEN UPDATE SET rate_to_usd = s.rate_to_usd, source = s.source, loaded_at = CURRENT_TIMESTAMP() "
+        "WHEN NOT MATCHED THEN INSERT (rate_date, currency, rate_to_usd, source, loaded_at) "
+        "VALUES (s.rate_date, s.currency, s.rate_to_usd, s.source, CURRENT_TIMESTAMP())",
+        job_config=bigquery.QueryJobConfig(
+            query_parameters=[bigquery.ArrayQueryParameter("rows", "STRUCT<rate_date DATE, currency STRING, rate_to_usd FLOAT64, source STRING>", rows)]
+        ),
+    ).result()
     log.info("Wrote %d rows to %s for rate_date %s", len(rows), cfg["target_table"], rate_date)
 
 
````

- `jobs/fx_sync/main.py`: Correct the v2 semantics: invert non-USD rates so rate_to_usd is USD per 1 unit of local currency, matching docs/glossary.md and sql/revenue_daily.sql.
- `jobs/fx_sync/main.py`: Make the write idempotent per (rate_date, currency) so the repair re-run for 2026-12-15 replaces the four inverted rows rather than adding four more.

Confirm first:

- [ ] Confirm the OpenFX v2 response for base=USD is units of each symbol per 1 USD (vendor notice VN-5 and the observed INR=84.38819) against a second source before publishing the corrected rates.
- [ ] Confirm ref.fx_rates currently has exactly 4 rows for rate_date 2026-12-15 and no duplicates before the repair run.
- [ ] Confirm whether the 06:00Z CFO email has already been sent; if so, a correction notice to finance is a human decision.

### Steps for the engineer

1. Review the two edits in jobs/fx_sync/main.py and add a unit test on fetch_rates with a recorded v2 payload {EUR: 0.92472, GBP: 0.78788, INR: 84.38819, USD: 1.0} asserting rate_to_usd ~ {EUR: 1.081409, GBP: 1.269228, INR: 0.011850, USD: 1.0}, cross-checked against the 2026-12-14 v1 rows (EUR 1.084907, GBP 1.268406, INR 0.01184).
2. Run the job in staging against a scratch table and confirm it writes 4 rows with INR ~ 0.01185 and that a second run leaves exactly 4 rows for that rate_date.
3. Deploy the corrected image to cloudrun/fx-rates-sync (do not re-run the job for repair until the idempotent write is live).
4. Repair ref.fx_rates for rate_date 2026-12-15: re-run the job once, or MERGE the four corrected values (INR ~ 0.011850, EUR ~ 1.081409, GBP ~ 1.269228, USD 1.0) on (rate_date, currency); confirm exactly 4 rows for that date and no duplicates.
5. Re-run composer/finance_daily task build_revenue (sql/revenue_daily.sql is CREATE OR REPLACE TABLE ... FROM raw.orders JOIN ref.fx_rates, so one run rebuilds the table from source); expect 2026-12-15 INR ~ 50,279.06, EUR ~ 8,724.81, GBP ~ 5,091.46, USD 13,938.48, total ~ 78,033.81.
6. Re-run dq_revenue (CALL ops.run_dq('revenue_daily')) and confirm revenue_total_vs_28d_median passes with ratio ~ 0.94 inside [0.33, 3.0]; per RB-11 hold the 06:00Z CFO email until this passes and notify the finance dashboard owner that 2026-12-15 figures were wrong until the rebuild.

### Impact of the change

After the fix and rebuild, ref.fx_rates for 2026-12-15 holds USD-per-unit rates and finance.revenue_daily for 2026-12-15 returns to ~78,033.81 total USD instead of 358,080,191.62, so the DQ gate passes and the finance dashboard and CFO email report correct revenue. Without it, the ~4,300x spike persists in a tier-1 finance table and the SLA stays breached.

Components touched: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

### Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Re-running fx-rates-sync before the idempotent write is deployed appends 4 duplicate rows for 2026-12-15, and the join in sql/revenue_daily.sql fans out and doubles that day's revenue. | medium | Deploy the MERGE-based write first; verify SELECT COUNT(*) FROM ref.fx_rates WHERE rate_date = '2026-12-15' is 4 before and after the repair run. |
| The inverted rates do not match the vendor's actual close for 2026-12-15, so the rebuilt revenue is still wrong. | low | Cross-check the corrected INR/EUR/GBP rates against the vendor's published close or the 2026-12-14 v1 rows before publishing; if they disagree, revert config/fx_sync.yaml to api_version v1 and re-run (v1 is alive until 2027-01-31). |
| The 06:00Z CFO email or the finance dashboard reads the inflated 2026-12-15 revenue before the rebuild completes. | medium | Per RB-11 hold the email until dq_revenue passes and tell the dashboard owner the 2026-12-15 figures are under correction. |
| The MERGE query parameter struct type does not match the target table columns and the job fails at write time. | low | Validate the MERGE in staging against a scratch table before deploying; ref.fx_rates columns are rate_date DATE, currency VARCHAR, rate_to_usd DOUBLE, source VARCHAR, loaded_at TIMESTAMP. |

### How to validate it

| Check | Expected |
|---|---|
| Unit test on fetch_rates with the recorded v2 payload {EUR: 0.92472, GBP: 0.78788, INR: 84.38819, USD: 1.0}. | rate_to_usd ~ {EUR: 1.081409, GBP: 1.269228, INR: 0.011850, USD: 1.0}. |
| SELECT rate_date, currency, rate_to_usd FROM ref.fx_rates WHERE rate_date = '2026-12-15' after the repair run. | Exactly 4 rows, INR ~ 0.011850, EUR ~ 1.081409, GBP ~ 1.269228, USD 1.0, no duplicates. |
| SELECT order_date, currency, ROUND(revenue_usd,2) FROM finance.revenue_daily WHERE order_date = '2026-12-15' after build_revenue. | INR ~ 50,279.06, EUR ~ 8,724.81, GBP ~ 5,091.46, USD 13,938.48; total ~ 78,033.81. |
| dq_revenue task result and custom.googleapis.com/dq/revenue_ratio_to_median for bq/finance.revenue_daily. | revenue_total_vs_28d_median passes with ratio ~ 0.94, inside [0.33, 3.0]; metric returns to baseline. |

### Rollback

Revert jobs/fx_sync/main.py to the previous commit and set config/fx_sync.yaml api_version back to v1, redeploy, and re-run the job for 2026-12-15; if the rebuilt finance.revenue_daily total is unexpected, restore the pre-rebuild table snapshot.

Roll back when: The corrected rates disagree with the vendor's published close for 2026-12-15, or the rebuilt finance.revenue_daily total for 2026-12-15 is not ~78,033.81 and the DQ ratio is still outside [0.33, 3.0].

### Alternatives not chosen

- Revert config/fx_sync.yaml to api_version v1 and re-run the job.: It restores correct rates but abandons the required migration (v1 retires 2027-01-31, CHG-203); keep it only as a stopgap if the inversion cannot be confirmed.
- Raise fail_if_ratio_above in dq/checks.yaml or add retries to dq_revenue.: The data is wrong, not the gate; raising the threshold would hide a ~4,300x revenue error in a tier-1 finance table.
- Hand-correct finance.revenue_daily rows for 2026-12-15 without fixing fx-rates-sync.: The next daily run would re-inflate revenue from the still-inverted ref.fx_rates rows and the defect would recur.

### Later

- Code change: Add a magnitude sanity check in fx-rates-sync: abort the write if any inverted rate deviates more than ~20% from the previous day's row in ref.fx_rates; dq/checks.yaml fx_rates_complete only checks that the four currencies are present.
- Code change: Add a test that running the fx-rates-sync write twice for the same rate_date leaves exactly 4 rows, guarding the idempotency fix.
- Escalate: Ask the finance dashboard owner whether any Looker model or cached extract read ref.fx_rates or finance.revenue_daily for 2026-12-15 during the window and needs a refresh or correction notice.

Checks on this recommendation: passed after 1 attempt(s). Choice of actions: the root cause is well supported.

Figures not found in the evidence: recommendation.impact: 78,033.81; recommendation.impact: 4,300; recommendation.rollback.when: 78,033.81; recommendation.steps[0]: 1.081409; recommendation.steps[0]: 1.269228; recommendation.steps[0]: 0.011850; recommendation.steps[3]: 0.011850; recommendation.steps[3]: 1.081409; recommendation.steps[3]: 1.269228; recommendation.steps[4]: 78,033.81; recommendation.steps[5]: 0.94; recommendation.validation[0].expected: 1.081409; recommendation.validation[0].expected: 1.269228; recommendation.validation[0].expected: 0.011850; recommendation.validation[1].expected: 0.011850; recommendation.validation[1].expected: 1.081409; recommendation.validation[1].expected: 1.269228; recommendation.validation[2].expected: 78,033.81; recommendation.validation[3].expected: 0.94; recommendation.alternatives[1].why_not: 4,300

## Root cause
The fx-rates-sync migration to OpenFX v2 (commit 44475a7a33c2, deployed 15:40Z) changed the request to base=USD but kept the v1 assumption that the API returns USD per 1 unit of local currency. OpenFX v2 returns units of each symbol per 1 unit of base, so ref.fx_rates for 2026-12-15 was written with inverted rates (INR 84.38819 instead of ~0.0118), and sql/revenue_daily.sql multiplying amount_local * rate_to_usd inflated revenue_usd. [E10] [E19] [E20]

**Trigger:** commit 44475a7a33c2 (fx-sync: migrate to OpenFX v2 endpoint), deployed as image fx-sync:2026.12.15-1 at 2026-12-15T15:40:00Z

**Failure observed directly:** [E12] [E14] [E18]

## Detection
A tier-1 finance table was overwritten with wrong USD revenue (ratio 4312.89 vs median), the DQ gate failed and the SLA (previous day built by 03:00Z with DQ passing) is breached; the bad values are still in place and downstream consumers read them at 06:00Z. [E1] [E3] [E5]

**Outcome:** ongoing; recovery: not recovered; lasting harm: present. The DQ metric is still anomalous at the investigation clock (last=4312.89 at 03:45Z), the dq_revenue task failed 3/3, and finance.revenue_daily still holds the inflated revenue_usd for 2026-12-15 that the dashboard and 06:00Z CFO email read. [E4] [E6] [E17]

## Impact
finance.revenue_daily for 2026-12-15 carries wrong revenue_usd for EUR, GBP and INR (INR 358,055,631.94 instead of approx. 50,279.06; total 358,080,191.62 vs median 83,025.52). The dq_revenue task failed and the run was not made good. If unaddressed, the finance dashboard and the 06:00Z CFO email will report a ~4,300x revenue spike; earlier dates are unaffected. [E18] [E17] [E19]

Affected components: `cloudrun/fx-rates-sync`, `bq/ref.fx_rates`, `composer/finance_daily`, `bq/finance.revenue_daily`, `looker/finance-dashboard`

Severity rationale: Tier-1 finance table finance.revenue_daily is wrong for 2026-12-15 (USD revenue inflated ~4,300x), its SLA of previous-day build by 03:00Z with DQ passing is breached, and the wrong values are already in the table read by the tier-1 finance dashboard and the 06:00Z CFO daily email. [E3] [E1] [E17]

## Causal chain
1. Commit 44475a7a33c2 switches fx-sync to OpenFX v2 with base=USD while the code still assumes rates are USD per 1 unit of local currency. (2026-12-15T14:52:00Z) [E10] [E20]
2. Image fx-sync:2026.12.15-1 is deployed to cloudrun/fx-rates-sync. (2026-12-15T15:40:00Z) [E7]
3. The job runs (delayed by the Cloud Run asia-south1 start-latency event) and writes 4 inverted rates for rate_date 2026-12-15 into ref.fx_rates. (2026-12-16T00:49:21Z) [E14] [E12] [E8]
4. finance_daily build_revenue joins raw.orders to ref.fx_rates and multiplies amount_local * rate_to_usd, overwriting finance.revenue_daily with inflated revenue_usd for 2026-12-15. (2026-12-16T02:04:12Z) [E16] [E17]
5. dq_revenue fails 3/3 with ratio 4312.89 > 3.0 and the DQ ratio metric stays anomalous, firing alert DQ-20261216-0320. (2026-12-16T02:10:08Z) [E5] [E4]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-15T14:52:00Z | Commit 44475a7a33c2 merges: fx-sync migrated to OpenFX v2 endpoint (base=USD). | E7 |
| 2026-12-15T15:40:00Z | cloudrun/fx-rates-sync deployed with image fx-sync:2026.12.15-1. | E7 |
| 2026-12-16T00:20:00Z | Cloud Run asia-south1 elevated job start latency begins (resolved 01:05Z); delays the fx job. | E8 |
| 2026-12-16T00:49:21Z | fx-rates-sync writes 4 inverted rates for rate_date 2026-12-15 to ref.fx_rates. | E14 |
| 2026-12-16T02:04:12Z | finance.revenue_daily rebuilt for 2026-12-15 with inflated revenue_usd (INR 358,055,631.94). | E17 |
| 2026-12-16T02:10:08Z | dq_revenue try 1/3 fails: ratio 4312.89 > 3.0. | E5 |
| 2026-12-16T02:15:00Z | DQ ratio metric first anomalous point (4312.89). | E4 |
| 2026-12-16T03:20:00Z | Alert DQ-20261216-0320 fires; metric still anomalous at 03:45Z. | E1 |

## Hypotheses considered
- **SUPPORTED**: fx-sync OpenFX v2 migration inverted the FX rates, inflating revenue_usd for 2026-12-15.. ref.fx_rates for 2026-12-15 holds inverted rates (INR 84.38819 vs ~0.0118 on prior days), the job log shows the v2 request and those values, and inverting them reproduces a normal revenue total (~78,034). [E12] [E14] [E18]
- **REFUTED**: Upstream source data problem: raw.orders duplicated or inflated for 2026-12-15 (e.g. CDC replay).. revenue_local and order counts for 2026-12-15 are in line with prior days (INR 4,242,959.02 / 78 orders vs 4,497,947.87 / 77 on 12-14); only revenue_usd is inflated. [E17] [E17]
- **REFUTED**: Cloud Run asia-south1 job start latency delayed fx-rates-sync and caused stale/missing FX rates.. The job ran at 00:49Z and wrote 4 rows for 2026-12-15; the latency only delayed it and is not the cause of the wrong values. [E8] [E14]
- **REFUTED**: IAM dataViewer grant or the finance_daily retries bump caused the DQ failure.. A read-only grant and a retry count cannot change computed values; the retries only produced three identical failed attempts. [E7] [E11]

## Confidence and gaps
The causal chain is directly observed: the v2 request and inverted rates appear in the job log and ref.fx_rates, the SQL multiplies by rate_to_usd, and inverting the rates reproduces a normal revenue total; vendor notice VN-5 documents the v2 semantics change.

Figures not found in the evidence (calculated by the model; check before relying on them): impact: 4,300; severity_rationale: 4,300; hypotheses_considered[0]: 78,034

Playbooks used: application_code_defect

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > Daily USD revenue for 2026-12-15 is far outside its 28-day median.
  > "observed_value": 4312.89
  > The finance dashboard and the CFO daily email read this table at 06:00Z.
  > "fired_at": "2026-12-16T03:20:00Z"
- **E3** (get_topology {'component': 'bq/finance.revenue_daily', 'depth': 3})
  > SLA: previous day built by 03:00Z, DQ checks passing, before the 06:00Z CFO email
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
  > Granted roles/bigquery.dataViewer on dataset finance to group:finance-analysts@kestrel.example.com
- **E8** (get_service_health {'start': '2026-12-15T03:20:00Z'})
  > 2026-12-16T00:20:00Z -\> 2026-12-16T01:05:00Z: Elevated job start latency for Cloud Run jobs in asia-south1
  > Elevated job start latency for Cloud Run jobs in asia-south1
  > Some Cloud Run job executions started up to 20 minutes late. Executions were not lost and completed normally.
- **E10** (repo_show {'commit': '44475a7a33c2'})
  > url = f"{base}/{version}/latest?base=USD&symbols={symbols}"
  > fx-sync: migrate to OpenFX v2 endpoint (v1 sunset 2027-01-31)
- **E11** (repo_show {'commit': 'b34603d69eed'})
  > default_args={"retries": 2, "retry_delay": timedelta(minutes=5)}
- **E12** (query_warehouse {'sql': 'SELECT * FROM ref.fx_rates ORDER BY rate_date DESC, currency LIMIT 40'})
  > 2026-12-15 | INR | 84.38819 | openfx | 2026-12-16 00:49:21+00:00
- **E14** (search_logs {'component': 'fx-rates-sync', 'start': '2026-12-15T14:00:00Z', 'limit': 20})
  > Wrote 4 rows to ref.fx_rates for rate_date 2026-12-15
  > Requesting https://api.openfx.example.com/v2/latest?base=USD&symbols=INR,EUR,GBP,USD
- **E16** (repo_read_file {'path': 'sql/revenue_daily.sql'})
  > ROUND(SUM(o.amount_local * r.rate_to_usd), 2) AS revenue_usd
- **E17** (query_warehouse {'sql': "SELECT order_date, currency, orders, ROUND(revenue_local,2) AS revenue_local, ROUND(revenue_usd,2) AS revenue_usd, built_at\nFROM finance.revenue_daily\nWHERE order_date >= '2026-12-13'\nORDER BY order_date DESC, currency"})
  > 2026-12-15 | INR | 78 | 4242959.02 | 358055631.94 | 2026-12-16 02:04:12+00:00
  > 2026-12-15 | EUR | 15 | 8068.01 | 7460.65 | 2026-12-16 02:04:12+00:00
  > 2026-12-14 | INR | 77 | 4497947.87 | 53255.7 | 2026-12-15 02:04:12+00:00
- **E18** (query_warehouse {'sql': "SELECT r.order_date, r.currency, ROUND(r.revenue_usd,2) AS revenue_usd_bad,\n       ROUND(r.revenue_local / f.rate_to_usd, 2) AS revenue_usd_if_inverted\nFROM finance.revenue_daily r\nJOIN ref.fx_rates f ON f.rate_date = r.order_date AND f.currency = r.currency\nWHERE r.order_date = '2026-12-15'\nORDER BY r.currency"})
  > 2026-12-15 | INR | 358055631.94 | 50279.06
- **E19** (search_tickets {'query': 'openfx OR fx rates OR CHG-203', 'limit': 10})
  > In v2, /latest returns rates quoted as units of each symbol per 1 unit of the base currency
  > Do not let the 06:00Z CFO email go out with a failed check.
- **E20** (repo_read_file {'path': 'jobs/fx_sync/main.py'})
  > # OpenFX returns USD per 1 unit of each currency, which is exactly rate_to_usd.

## Usage
LLM calls: 11, input tokens: 140708, output tokens: 16247, tool calls: 24 (triage 11), wall time: 80.8s.
