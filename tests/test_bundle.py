"""Incident bundles other than simulator worlds: minimal bundles, CSV warehouses, git bundles, lenient timestamps."""

import json
from pathlib import Path

import pytest

from sentinel.diagnosis import validate
from sentinel.evidence import EvidenceStore
from sentinel.sources import ReadOnlyViolation, WorldDirSource, validate_bundle
from sentinel.tools import HANDLERS

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "kestrel-fx-revenue"


def _minimal(tmp_path: Path) -> Path:
    b = tmp_path / "bundle"
    (b / "warehouse").mkdir(parents=True)
    (b / "alert.json").write_text(json.dumps({"fired_at": "2026-03-01 10:00:00+05:30", "resource": "orders-api",
                                              "description": "error rate above 5%"}))
    (b / "logs.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"ts": "2026-03-01T04:20:00.123Z", "severity": "ERROR", "component": "orders-api", "message": "connection refused: db:5432"},
        {"ts": "2026-03-01T04:25:00+00:00", "message": "no severity or component given"},
        {"severity": "ERROR", "message": "no timestamp: dropped"},
        {"ts": "not a time", "message": "bad timestamp: dropped"},
    ]) + "\n")
    (b / "warehouse" / "ops.errors.csv").write_text("ts,service,errors\n2026-03-01T04:20:00Z,orders-api,42\n")
    return b


def test_minimal_bundle_loads_and_derives_clock(tmp_path):
    src = WorldDirSource(_minimal(tmp_path))
    assert src.catalog["components"] == []
    assert [l["ts"] for l in src.logs] == ["2026-03-01T04:20:00Z", "2026-03-01T04:25:00Z"]
    assert src.logs[1]["severity"] == "INFO" and src.logs[1]["component"] == "unknown"
    assert src.now.isoformat() == "2026-03-01T04:30:00+00:00"  # alert time (10:00 IST) is the newest timestamp
    out = HANDLERS["search_logs"](src, {"severity_min": "ERROR"})
    assert "connection refused" in out
    assert "42" in HANDLERS["query_warehouse"](src, {"sql": "SELECT errors FROM ops.errors"})
    assert "04:20:00+00:00" in HANDLERS["query_warehouse"](src, {"sql": "SELECT ts FROM ops.errors"})  # UTC, not local time


def test_missing_sources_return_explanations_not_crashes(tmp_path):
    src = WorldDirSource(_minimal(tmp_path))
    with pytest.raises(ValueError, match="no code repository"):
        HANDLERS["repo_log"](src, {})
    assert "Available time series" in HANDLERS["list_metrics"](src, {})
    assert "0 task instances" in HANDLERS["list_pipeline_runs"](src, {})


def test_csv_warehouse_is_read_only(tmp_path):
    b = _minimal(tmp_path)
    src = WorldDirSource(b)
    for bad in ("DROP TABLE ops.errors", "SELECT * FROM read_csv_auto('/etc/passwd')", "SET lock_configuration = false"):
        with pytest.raises(ReadOnlyViolation):
            src.sql(bad)
    assert src.sql("SELECT current_setting('enable_external_access')")[1][0][0] is False
    assert (b / "warehouse" / "ops.errors.csv").read_text().endswith("42\n")


def test_validator_reports_dropped_records_and_missing_sources(tmp_path):
    checks, _ = validate_bundle(_minimal(tmp_path))
    text = "\n".join(f"{lvl} {msg}" for lvl, msg in checks)
    assert "WARN logs.jsonl: 2/4 records usable" in text
    assert "WARN catalog.yaml missing or empty" in text
    assert "OK warehouse: 1 tables: ops.errors" in text
    assert not any(lvl == "ERROR" for lvl, _ in checks)


def test_validator_rejects_folder_without_alert(tmp_path):
    checks, src = validate_bundle(tmp_path)
    assert src is None and checks[0][0] == "ERROR"


def test_no_catalog_means_component_names_are_not_checked():
    d = {"detection": {"verdict": "real_incident", "citations": []}, "root_cause": {"component": "orders-api"},
         "affected_components": ["orders-api"]}
    errors = validate(d, EvidenceStore(), set())
    assert not any("catalog" in e for e in errors)


def test_example_bundle_with_git_bundle_repo():
    checks, src = validate_bundle(EXAMPLE)
    assert not any(lvl == "ERROR" for lvl, _ in checks)
    assert "fx-sync: migrate to OpenFX v2" in HANDLERS["repo_log"](src, {"limit": 5})
    assert "@" not in HANDLERS["query_warehouse"](src, {"sql": "SELECT customer_email FROM raw.orders LIMIT 1"})


def test_git_bundle_without_head_is_still_readable(tmp_path):
    import subprocess
    b, r = _minimal(tmp_path), tmp_path / "work"
    r.mkdir()
    (r / "a.txt").write_text("hello\n")
    for cmd in (["init", "-q", "-b", "trunk"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "first"],
                ["bundle", "create", str(b / "repo.bundle"), "trunk"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True, capture_output=True)
    src = WorldDirSource(b)
    assert HANDLERS["repo_read_file"](src, {"path": "a.txt"}) == "hello\n" and "first" in HANDLERS["repo_log"](src, {})
