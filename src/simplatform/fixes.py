"""Expected fix per fault, used only to score recommendations (never read by the agent, never written into a world).

actions   the action types a careful engineer would accept
path      the file that must be edited; None if no file has to change
holds     regular expression the edited file must match (checked on a copy in memory)
lacks     regular expression it must no longer match
mentions  words the recommendation must contain (any one of each group), for fixes without a file
"""

from __future__ import annotations

from typing import Any

_PATCH = ["config_change", "infrastructure_change", "code_change"]

EXPECTED_FIX: dict[str, dict[str, Any]] = {
    "manifest_schema_drift": {"actions": [*_PATCH, "data_correction"], "path": None, "mentions": [["hs_tariff_code"], ["load", "re-run", "rerun"]]},
    "sql_lookback_regression": {"actions": ["code_change"], "path": "sql/fct_shipments.sql", "holds": r"INTERVAL (96 HOUR|4 DAY)", "lacks": r"96 MINUTE"},
    "iam_role_removed": {"actions": ["permission_change", "infrastructure_change", "config_change"], "path": "terraform/iam.tf",
                         "holds": r'"composer_mart_editor" \{\s+dataset_id = "mart"\s+role\s+= "roles/bigquery\.dataEditor"'},
    "secret_revoked": {"actions": ["config_change"], "path": "config/ingestor.yaml", "holds": r'secret_version: "?(7|latest)"?'},
    "dataflow_capped": {"actions": _PATCH, "path": "dataflow/scan_stream.yaml", "holds": r"max_num_workers: ([2-9]|\d\d)\b"},
    "source_duplicates": {"actions": ["wait", "escalate", "data_correction"], "path": None, "mentions": [["dedup", "duplicate"]]},
    "vendor_maintenance_false_alarm": {"actions": ["wait"], "path": None},
    "api_rate_limit": {"actions": _PATCH, "path": "config/ingestor.yaml", "holds": r"poll_concurrency: [1-9]\b"},
    "bq_regional_degradation": {"actions": ["wait", "escalate"], "path": None, "mentions": [["re-run", "rerun", "retry", "repeat", "clear"]]},
    "parser_tz_bug": {"actions": ["code_change"], "path": "ingestion/scan_ingestor/parser.py", "holds": r"astimezone\(timezone\.utc\)",
                      "lacks": r"return datetime\.fromisoformat\(value\[:19\]\)\.replace"},
    "slot_reservation_cut": {"actions": _PATCH, "path": "terraform/bigquery.tf", "holds": r"slot_capacity\s+= [1-9]\d{2,}\b"},
    "cdc_stall": {"actions": ["infrastructure_change", "data_correction", "escalate"], "path": None, "mentions": [["resume", "restart"], ["orders"]]},
    "gcs_lifecycle_delete": {"actions": _PATCH, "path": "terraform/storage.tf", "holds": r'"nw-partner-drops"[^}]*condition \{ age = [1-9]\d* \}'},
    "dataflow_restart_blip": {"actions": ["wait"], "path": None},
}
