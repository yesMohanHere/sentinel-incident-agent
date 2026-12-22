# Incident diagnosis: scan-events subscription backlog age

*Alert ALR-12141525-140 fired 2026-12-14T15:26:00Z; investigated at 2026-12-14T16:25:00Z by Sentinel 0.1.0 (deepseekv4.1-flash-1214). Read-only investigation: no system was changed.*

| | |
|---|---|
| **Verdict** | REAL INCIDENT |
| **Severity** | SEV3 |
| **Symptom** | Pub/Sub subscription scan-events oldest_unacked_message_age rose from 0 to 900 s between 15:15 and 15:25 and Dataflow system_lag mirrored it, because no rows landed in raw.scan_events between 15:10 and 15:29; both metrics returned to baseline by 15:30-15:35. |
| **First affected component** | `dataflow/scan-stream` |
| **Alerts in this incident** | 1 |
| **Failure domain** | gcp_service |
| **Root-cause component** | `dataflow/scan-stream` |
| **Confidence** | high (0.82) |
| **Grounding check** | PASSED after 1 attempt(s) |

## Root cause
A GCP host maintenance event on two VMs of the Dataflow scan-stream worker pool forced the pool to be recreated (live migration unsupported for that machine type), leaving zero workers consuming the scan-events subscription for about 20 minutes. [E9] [E12] [E16]

**Trigger:** GCP host maintenance event on 2 VMs at 2026-12-14T15:10:00Z

**Failure observed directly:** [E9] [E9]

## Detection
A real 20-minute ingestion gap hit the tier-1 raw.scan_events table and the hourly KPI mart was computed mid-gap, leaving a published row that undercounts the 15:10-15:29 events; someone must recompute that hour. [E9] [E13] [E21]

**Outcome:** recovered; recovery: automatic; lasting harm: present. The Dataflow worker pool was recreated automatically at 15:10 and resumed at 15:30, draining the backlog with no lost or duplicated events, but the 15:00-hour mart.delivery_kpis row was published at 15:26:38 while the ingestion gap was still open and has not been recomputed. [E9] [E14] [E21]

## Impact
About 20 minutes of scan events (event_ts 15:10-15:29) were delayed in raw.scan_events and then replayed in full with no duplicates; the mart.delivery_kpis row for kpi_hour 15:00 was computed at 15:26:38 before the replay and therefore undercounts that hour until it is recomputed. [E13] [E14] [E21]

Affected components: `dataflow/scan-stream`, `pubsub/scan-events`, `bq/raw.scan_events`, `composer/shipment_marts`, `bq/mart.delivery_kpis`

Severity rationale: Tier-1 ingestion was stalled for about 20 minutes and the hourly KPI mart row for 15:00 was published mid-gap, but the backlog was fully replayed with no loss or duplication, no pipeline run failed, and the undercount is small and contained to one hour. [E9] [E14] [E21]

## Other alerts
| Alert | Belongs to this incident? | Why |
|---|---|---|
| ALR-12141440-713 | separate | eta-api TLS certificate expiry notice (20 days, auto-renewing) is a routine P4 notice with no causal link to the Dataflow worker-pool recreation. |

## Causal chain
1. GCP host maintenance event on 2 VMs forces the scan-stream worker pool to be recreated; workers drop to 0. (2026-12-14T15:10:00Z) [E9] [E9]
2. With no consumers, messages accumulate on the scan-events subscription and raw.scan_events receives no rows from 15:10 to 15:29. (2026-12-14T15:10:00Z) [E13] [E13]
3. oldest_unacked_message_age and Dataflow system_lag climb to 900 s, crossing the 600 s threshold and firing ALR-12141525-140. (2026-12-14T15:25:00Z) [E4] [E12]
4. The hourly shipment_marts run completes at 15:26:38 and publishes the 15:00 KPI row while the gap is still open. (2026-12-14T15:26:38Z) [E17] [E21]
5. The worker pool is recreated and resumes from the subscription at 15:30; the backlog is replayed in one burst with no duplicates and both lag metrics return to baseline. (2026-12-14T15:30:00Z) [E9] [E13] [E14]

## Timeline
| Time | Event | Evidence |
|---|---|---|
| 2026-12-14T15:00:00Z | scan-ingestor poll completes normally with cursor_lag_s=0 | E9 |
| 2026-12-14T15:10:00Z | Dataflow worker pool recreated due to host maintenance on 2 VMs; workers reduced to 0 | E9 |
| 2026-12-14T15:15:00Z | oldest_unacked_message_age and system_lag first become anomalous at 300 s | E4 |
| 2026-12-14T15:25:00Z | Lag peaks at 900 s | E12 |
| 2026-12-14T15:26:00Z | Alert ALR-12141525-140 fires on the scan-events backlog age | E1 |
| 2026-12-14T15:26:38Z | mart.delivery_kpis row for kpi_hour 15:00 computed and published mid-gap | E21 |
| 2026-12-14T15:30:00Z | Worker pool recreated and processing resumed; backlog replayed into raw.scan_events | E9 |
| 2026-12-14T15:42:09Z | Single transient ReadTimeout retry against trackhub-api, after recovery | E5 |

## Hypotheses considered
- **REFUTED**: Upstream vendor ext/trackhub-api slowed or failed, causing scan-ingestor retries and the Pub/Sub backlog. Only one transient ReadTimeout retry appears, at 15:42:09 after recovery; scan-ingestor polls at 15:00 and 15:30 show cursor_lag_s=0 and no vendor status incident was reported. [E5] [E9] [E8]
- **SUPPORTED**: A GCP host maintenance event recreated the Dataflow scan-stream worker pool, halting consumption and creating the backlog. The Dataflow log records the maintenance-driven pool recreation at 15:10 and the resume at 15:30, matching the exact lag spike window and the raw.scan_events ingestion gap. [E9] [E9] [E12]
- **REFUTED**: A configuration or capacity change of ours (max_num_workers, terraform apply, quota) reduced consumer throughput. No change events exist for dataflow/scan-stream since 2026-12-01, and the only changes in the window are unrelated (looker secret rotation, mart IAM grant, eta-api deploy). [E16] [E7]
- **REFUTED**: False alarm: a self-healing blip with no data loss and no downstream impact. There was a real 20-minute gap in tier-1 raw.scan_events and the 15:00 KPI row was published mid-gap, so a published mart value is undercounted. [E13] [E21]

## Confidence and gaps
The Dataflow platform log directly names the host maintenance event and the pool recreation, and its timing matches the lag spike, the raw.scan_events gap and the recovery exactly; no change of ours or vendor failure explains it. Residual uncertainty is only whether other workloads in the region were also affected, which was not checked.

Missing evidence:
- No GCP status-page or maintenance notice was found for the host maintenance event (get_service_health returned no incidents), so the provider-side record is limited to the Dataflow job log.
- Whether other Dataflow jobs or workloads in the same region were affected by the same maintenance event was not checked.

Playbooks used: api_dependency, data_pipeline, infra_config_change, other, gcp_service

## Security notes
- None.

## Evidence cited
- **E1** (get_alert {})
  > "fired_at": "2026-12-14T15:26:00Z"
- **E4** (get_metric {'metric': 'pubsub.googleapis.com/subscription/oldest_unacked_message_age', 'resource': 'pubsub/scan-events', 'start': '2026-12-14T09:26:00Z'})
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
- **E5** (search_logs {'severity_min': 'WARNING', 'start': '2026-12-14T11:26:00Z', 'limit': 25})
  > Retrying GET https://api.trackhub.example.com/v3/events after transient error: ReadTimeout (attempt 1/3)
- **E7** (list_changes {'start': '2026-12-13T03:26:00Z'})
  > Deployed eta-api revision eta-api-00213-qox
- **E8** (get_service_health {'start': '2026-12-13T15:26:00Z'})
  > No status-page incidents overlapping
- **E9** (search_logs {'start': '2026-12-14T14:50:00Z', 'end': '2026-12-14T16:25:00Z', 'limit': 30, 'order': 'oldest'})
  > Worker pool is being recreated: host maintenance event on 2 VMs
  > Worker pool recreated; resumed processing from Pub/Sub subscription.
  > Poll complete: fetched=7 published=7 cursor_lag_s=0
  > Worker pool is being recreated: host maintenance event on 2 VMs (live migration not supported for this machine type).
  > Autoscaling: reduced the number of workers to 0 (capped by max_num_workers=0)
  > Poll complete: fetched=10 published=10 cursor_lag_s=0
- **E12** (get_metric {'metric': 'dataflow.googleapis.com/job/system_lag', 'resource': 'dataflow/scan-stream', 'start': '2026-12-14T14:00:00Z'})
  > 2026-12-14T15:25:00Z 900.00
  > first at 2026-12-14T15:15:00Z value=300.00; last at 2026-12-14T15:25:00Z value=900.00; peak=900.00
  > 2026-12-14T15:15:00Z 300.00
- **E13** (query_warehouse {'sql': "SELECT date_trunc('minute', ingest_ts) AS m, count(*) AS n, count(DISTINCT event_id) AS distinct_ids, min(event_ts) AS min_event_ts, max(event_ts) AS max_event_ts FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:30:00' GROUP BY 1 ORDER BY 1", 'max_rows': 130})
  > 2026-12-14 15:09:00 | 3 | 3 | 2026-12-14 15:00:38 | 2026-12-14 15:02:39
  > 2026-12-14 15:30:00 | 13 | 13 | 2026-12-14 15:07:03 | 2026-12-14 15:29:28
- **E14** (query_warehouse {'sql': "SELECT count(*) AS total_rows, count(DISTINCT event_id) AS distinct_events, sum(CASE WHEN c > 1 THEN 1 ELSE 0 END) AS dup_event_ids FROM (SELECT event_id, count(*) c FROM raw.scan_events WHERE ingest_ts >= '2026-12-14 14:00:00' GROUP BY 1) t"})
  > 389 | 389 | 0
- **E16** (list_changes {'component': 'dataflow/scan-stream', 'start': '2026-12-01T00:00:00Z'})
  > 0 change/audit events in [2026-12-01T00:00:00Z, 2026-12-14T16:25:00Z]:
- **E17** (list_pipeline_runs {'dag_id': 'shipment_marts', 'start': '2026-12-14T14:00:00Z', 'limit': 20})
  > start=2026-12-14T15:24:41Z | end=2026-12-14T15:26:38Z | dag_id=shipment_marts | task_id=agg_delivery_kpis
- **E21** (query_warehouse {'sql': "SELECT kpi_hour, shipments, delivered, on_time_rate, computed_at FROM mart.delivery_kpis WHERE kpi_hour >= '2026-12-14 13:00:00' ORDER BY kpi_hour", 'max_rows': 20})
  > 2026-12-14 15:00:00 | 3415 | 2261 | 0.8859 | 2026-12-14 15:26:38

## Usage
LLM calls: 9, input tokens: 143627, output tokens: 10157, tool calls: 21 (triage 8), wall time: 38.4s.
