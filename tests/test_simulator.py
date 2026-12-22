"""The simulated platform must not contradict itself or show the investigator the future."""

import csv
import json
from datetime import timedelta

import pytest

from sentinel.sources import WorldDirSource
from sentinel.tools import HANDLERS
from simplatform.scenarios import SCENARIOS, generate
from simplatform.world import parse_ts


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture(scope="module", params=["ho-04-slots", "ho-08-secret-log-gap"])
def world(request, tmp_path_factory):
    d = tmp_path_factory.mktemp("sim")
    return generate(next(s for s in SCENARIOS if s.id == request.param), d / "worlds", d / "truth")


def test_nothing_is_recorded_after_the_observation_time(world):
    now = json.loads((world / "manifest.json").read_text())["observation_window"]["end"]
    for name, keys in {"logs": ["ts"], "runs": ["start", "end"], "jobs": ["created"], "changes": ["ts"]}.items():
        assert not [r for r in _rows(world / f"{name}.jsonl") for k in keys if (r.get(k) or "") > now], name
    for r in _rows(world / "runs.jsonl"):
        assert (r["state"] == "running") == (r["end"] is None)
    with open(world / "metrics.csv") as f:
        assert max(r["ts"] for r in csv.DictReader(f)) <= now


def test_kpi_freshness_resets_only_when_a_refresh_has_finished(world):
    done = [parse_ts(r["end"]) for r in _rows(world / "runs.jsonl") if r["task_id"] == "agg_delivery_kpis" and r["state"] == "success"]
    with open(world / "metrics.csv") as f:
        pts = [(parse_ts(r["ts"]), float(r["value"])) for r in csv.DictReader(f)
               if r["resource"] == "bq/mart.delivery_kpis" and r["metric"].endswith("freshness_minutes")]
    # the first hour may show a refresh by a run scheduled before the window opened, which has no run record
    drops = [(a[0], b[0]) for a, b in zip(pts, pts[1:]) if b[1] < a[1] and b[0] > pts[0][0] + timedelta(hours=1)]
    assert drops and all(any(lo - timedelta(seconds=1) <= d <= hi for d in done) for lo, hi in drops)


def test_a_job_that_times_out_ran_until_the_timeout(world):
    timed_out = [r for r in _rows(world / "runs.jsonl") if "timed out after 30 minutes" in r.get("error", "")]
    assert bool(timed_out) == (world.name == "ho-04-slots")
    assert all(r["duration_s"] == 1800 for r in timed_out)
    jobs = {j["job_id"]: j for j in _rows(world / "jobs.jsonl")}
    assert all(jobs[r["bq_job_id"]]["total_slot_ms"] > 0 for r in timed_out)
    assert all((r["duration_s"] or 0) <= 1800 for r in _rows(world / "runs.jsonl") if r["dag_id"] == "shipment_marts")


def test_missing_metric_points_are_reported_as_missing(world):
    src = WorldDirSource(world)
    metric = {"metric": "logging.googleapis.com/user/ingestor_events_published", "resource": "cloudrun/scan-ingestor"}
    assert ("NO DATA after" in HANDLERS["get_metric"](src, metric)) == (world.name == "ho-08-secret-log-gap")


def test_repo_search_understands_alternatives(world):
    src = WorldDirSource(world)
    for pattern in ("trackhub-api-key|secret_version", r"trackhub-api-key\|secret_version"):
        out = HANDLERS["repo_grep"](src, {"pattern": pattern})
        assert "secret_name: trackhub-api-key" in out and "secret_version:" in out
    assert "secret_version(" in HANDLERS["repo_grep"](src, {"pattern": "secret_version("})  # not a valid expression: literal search
    assert HANDLERS["repo_grep"](src, {"pattern": "no_such_thing|nor_this"}) == "(no matches)"
