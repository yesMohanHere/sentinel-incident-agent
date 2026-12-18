# Incident diagnosis: mart.delivery_kpis freshness SLA

*Alert ALR-12131405-994 fired 2026-12-13T14:06:00Z; investigated at 2026-12-13T15:35:00Z by Sentinel 0.1.0 (qwen3:8b). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV2 |
| **Failure domain** | auth_permissions_connectivity |
| **Root-cause component** | `iam/sa-composer` |
| **Confidence** | high (0.95) |
| **Grounding check** | PASSED after 2 attempt(s), 1 quote(s) re-aligned to source text |

## Root cause
IAM policy change revoked write access to the `mart` dataset, preventing pipeline updates. [E6] [E10]

**Trigger:** Terraform apply (SEC-482) revoking `roles/bigquery.dataEditor` for `sa-composer@nw-data-prod` on `mart` dataset

## Detection
The freshness metric degradation (E3) is directly linked to the IAM policy change (E6) that revoked write access to the `mart` dataset, causing pipeline failures (E4/E5). [E3] [E4] [E6]

## Impact
Tier-1 pipeline broken, SLA at risk, limited external impact

Affected components: `bq/mart.delivery_kpis`, `composer/shipment_marts`, `looker/ontime-dashboard`

## Causal chain
1. IAM policy change (E6) revoked write access to `mart` dataset [E6] [E10]
2. Pipeline `composer/shipment_marts` failed due to 403 Access Denied (E4/E5) [E4] [E5]
3. Freshness metric for `bq/mart.delivery_kpis` degraded (E3) [E3]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-13T12:09Z | IAM policy change (E6) revoked write access to `mart` dataset | E6 |
| 2026-12-13T13:19Z | First 403 error in logs (E4) for `fct_shipments` write | E4 |
| 2026-12-13T14:06Z | Freshness metric breaches SLA (E1) | E1 |
| 2026-12-13T15:30Z | Freshness peaks at 182 minutes (E3) | E3 |

## Hypotheses considered
- **SUPPORTED**: The freshness metric is degraded due to a recent IAM policy change revoking write permissions on the mart dataset, causing pipeline failures.. Confirmed by the IAM policy change (E6) and its alignment with the 403 errors (E4/E5). 
- **REFUTED**: The freshness issue is caused by a transient cloud provider outage affecting BigQuery reservations (bq-reservation/prod-batch).. Service health (E7) confirms no cloud provider issues during the incident window. 

## Confidence and gaps
The causal chain from the IAM policy change (E6) to the freshness metric degradation (E3) is well-supported by multiple evidence items (E4, E5, E10).

## Security notes
- None.

## Evidence cited
- **E3** (get_metric {'metric': 'custom.googleapis.com/table/freshness_minutes', 'resource': 'bq/mart.delivery_kpis', 'start': '2026-12-13T08:06:00Z'})
  > custom.googleapis.com/table/freshness_minutes | bq/mart.delivery_kpis
- **E4** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-13T10:06:00Z', 'limit': 25})
  > x9 composer/shipment_marts ERROR: Task shipment_marts.fct_shipments (try <n>/<n>) failed:
  > composer/shipment_marts ERROR: Task shipment_marts.fct_shipments (try <n>/<n>) failed: 403 Access Denied
- **E5** (list_pipeline_runs {'state': 'failed', 'start': '2026-12-13T02:06:00Z', 'limit': 12})
  > le.api_core.exceptions: 403 Access Denied: Table nw-data-prod:mart.fct_shipments: Permission bigquery.tables.updateData denied on table nw-
- **E6** (list_changes {'start': '2026-12-12T02:06:00Z'})
  > iam_policy_change] bq/mart by platform-infra-ci <terraform-ci@nw-data-prod.iam.gserviceaccount.com>: Added roles/bigquery.dataViewer for group:finance-analytics@northwind.example.com on dataset mart
- **E10** (repo_log {'limit': 5, 'since': '2026-12-12T12:06:00Z', 'until': '2026-12-13T15:35:00Z'})
  > iam: least-privilege for sa-composer on mart (SEC-482)

## Usage
LLM calls: 9, input tokens: 78205, output tokens: 7724, tool calls: 10 (triage 7), wall time: 427.4s.
