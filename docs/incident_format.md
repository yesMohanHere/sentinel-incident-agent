# Incident bundle format

Sentinel investigates an **incident bundle**: one folder of plain files exported from a data platform. The 17
simulated scenarios (`worlds/`) and the hand-written example (`examples/kestrel-fx-revenue/`) both use it. To test
Sentinel on your own incident, export what you have into this layout and run:

```bash
uv run sentinel validate path/to/bundle      # checks the files; no model is called
uv run sentinel investigate path/to/bundle   # writes the diagnosis package to runs/
```

**Only `alert.json` is required.** Every other source is optional. If a source is missing, the tool that needs it
tells the agent so; the agent then lowers its confidence and lists the gap under `missing_evidence`. It does not guess.
Records with a missing required field or an unreadable timestamp are skipped, and `validate` reports how many.

Timestamps may be any ISO-8601 form (`2026-12-16T03:20:00Z`, `2026-12-16 08:50:00+05:30`,
`2026-12-16T03:20:00.123Z`); times without an offset are read as UTC. Everything is opened read-only.

## Files

| File | Required | What it holds | Tools that use it |
|---|---|---|---|
| `alert.json` | **yes** | the abnormal signal | `get_alert`, the triage step |
| `alerts.jsonl` | no | other alerts that fired around the same time | `list_alerts`, the triage step |
| `manifest.json` | no | platform name, observation window, optional `repo_path` | investigation clock |
| `catalog.yaml` | no | components, dependencies, tiers, SLAs | `get_topology`, component-name checks |
| `logs.jsonl` | no | log entries | `search_logs` |
| `metrics.csv` | no | time series | `list_metrics`, `get_metric` |
| `runs.jsonl` | no | orchestrator task runs (Airflow / Composer or similar) | `list_pipeline_runs` |
| `jobs.jsonl` | no | warehouse job history (BigQuery or similar) | `list_warehouse_jobs` |
| `changes.jsonl` | no | audit trail: deploys, merges, config, IAM, maintenance | `list_changes`, the triage step |
| `service_health.jsonl` | no | cloud / vendor status-page incidents | `get_service_health` |
| `tickets.jsonl` | no | runbooks, past incidents, postmortems, change tickets, vendor notices | `search_tickets` |
| `storage.jsonl` | no | object-store listing | `list_storage_objects` |
| `schema_history.jsonl` | no | table schema changes | `describe_table` |
| `warehouse.duckdb` **or** `warehouse/` | no | table data | `query_warehouse`, `describe_table` |
| `repo/` **or** `repo.bundle` **or** manifest `repo_path` | no | the platform's code repository with history | `repo_log`, `repo_show`, `repo_read_file`, `repo_grep` |

`.jsonl` files hold one JSON object per line. Fields in **bold** are required; others are filled with a default.

### alert.json

```json
{"alert_id": "DQ-20261216-0320", "source": "Cloud Monitoring", "policy": "revenue vs 28-day median",
 "fired_at": "2026-12-16T03:20:00Z", "resource": "bq/finance.revenue_daily",
 "metric": "custom.googleapis.com/dq/revenue_ratio_to_median", "condition": "value > 3 for 5 minutes",
 "observed_value": 4312.89, "description": "Daily USD revenue is far outside its 28-day median."}
```

If several alerts fired, put the others in `alerts.jsonl` (one per line, **`alert_id`** and **`fired_at`** required, otherwise
the same fields), or make `alert.json` a list. The earliest alert in `alert.json` starts the investigation. The agent decides
for each other alert whether it belongs to the same incident.

Any JSON object is accepted. `fired_at`, `resource` and `description` are recommended. When `resource` is a catalog
component id, triage loads its topology. When `metric` and `resource` match a series in `metrics.csv`, triage
fetches it.

### manifest.json

```json
{"platform": "Kestrel Retail finance data platform",
 "observation_window": {"start": "2026-12-13T03:30:00Z", "end": "2026-12-16T03:45:00Z"},
 "repo_path": "../checkouts/finance-data"}
```

`observation_window.end` is the investigation clock ("now"). Without it, the clock is the newest timestamp in the
bundle. `repo_path`, relative to the bundle or absolute, points at an existing local git clone; it is only read.

### catalog.yaml

```yaml
platform: kestrel-finance-data-platform
slas:   {bq/finance.revenue_daily: 'previous day built by 03:00Z'}
tiers:  {1: 'business critical'}
components:
- {id: cloudrun/fx-rates-sync, type: cloud_run_job, tier: 1, owner: fin-data,
   description: 'Daily FX rates load', upstream: [ext/openfx-api], code: 'jobs/fx_sync/'}
```

A component needs only **`id`**; `upstream` lists the ids it depends on. Use the same ids in logs, changes and
alerts.

### Record fields

| File | Fields |
|---|---|
| `logs.jsonl` | **`ts`**, **`message`**, `severity` (DEBUG…EMERGENCY, default INFO), `component`, `labels` (object) |
| `metrics.csv` | header `ts,metric,resource,value` |
| `runs.jsonl` | **`dag_id`**, **`state`** (success, failed, up_for_retry, upstream_failed), **`start`**, `end`, `task_id`, `run_id`, `try_number`, `duration_s`, `bq_job_id`, `error` |
| `jobs.jsonl` | **`job_id`**, **`created`**, `job_type`, `principal`, `label`, `destination`, `state`, `reservation`, `duration_s`, `total_slot_ms`, `source_uris`, `error_result` |
| `changes.jsonl` | **`ts`**, **`summary`**, `kind` (e.g. commit_merged, deploy, iam_policy_change, config_push), `component`, `actor`, `details` (object; `details.commit` links a merge to the repository) |
| `service_health.jsonl` | **`start`**, **`service`**, `end`, `provider`, `region`, `status`, `title`, `updates` (list) |
| `tickets.jsonl` | **`id`**, **`title`**, `type` (runbook, postmortem, incident, change, vendor_notice…), `created`, `status`, `body`, `components` (list) |
| `storage.jsonl` | **`bucket`**, **`name`**, `created`, `size_bytes`, `uploader`, `deleted`, `deleted_by`, `preview_first_lines` |
| `schema_history.jsonl` | **`ts`**, **`table`** (dataset.table), **`change`**, `column`, `actor` |

### Warehouse

Either a DuckDB file `warehouse.duckdb`, which is opened read-only, or a folder `warehouse/` of exported tables named
`<dataset>.<table>.csv` or `<dataset>.<table>.parquet`. Exported tables are loaded into an in-memory database; the
files themselves are only read. Either way, external file and network access is then switched off and the
configuration locked, and the agent's SQL must pass a read-only statement allow-list. BigQuery-style names
(`` `project.dataset.table` ``) are accepted.

### Code repository

Any one of:
* `repo/`, a git checkout with history;
* `repo.bundle`, made with `git bundle create repo.bundle --all`. It is cloned into a private temporary folder that is
  deleted on exit;
* `repo_path` in `manifest.json`.

Only `git log`, `show`, `grep` and `ls-tree` run, with validated refs and paths.

## Turning a real GCP incident into a bundle (read-only exports)

| Source | Export |
|---|---|
| logs | `gcloud logging read '<filter>' --format=json`, then map `timestamp, severity, resource, textPayload/jsonPayload` to `ts, severity, component, message` |
| metrics | Cloud Monitoring `timeSeries.list`, flattened to `ts,metric,resource,value` |
| runs | Airflow REST API `GET /dags/{id}/dagRuns/{run}/taskInstances` |
| jobs | `SELECT … FROM region-<r>.INFORMATION_SCHEMA.JOBS` |
| changes | Cloud Audit Logs (admin activity), CI/CD deploy history, merged pull requests |
| warehouse | `bq extract` of the tables involved, or query results saved as CSV |
| repository | `git bundle create repo.bundle --all` |

A live adapter would implement the same `WorldDirSource` methods against these APIs with viewer-only roles. See
`src/sentinel/sources.py`.
