"""The expected fixes used for scoring: the working version of each file passes, the broken one does not."""

import json
import re
from pathlib import Path

import pytest

from sentinel.evaluate import score_fix
from sentinel.sources import WorldDirSource
from simplatform.faults import FAULTS
from simplatform.fixes import EXPECTED_FIX
from simplatform.repo_files import INITIAL_FILES

BROKEN = {
    "sql_lookback_regression": ("INTERVAL 96 HOUR", "INTERVAL 96 MINUTE"),
    "iam_role_removed": ('"composer_mart_editor" {\n  dataset_id = "mart"\n  role       = "roles/bigquery.dataEditor"', '"composer_mart_editor" {\n  dataset_id = "mart"\n  role       = "roles/bigquery.dataViewer"'),
    "dataflow_capped": ("max_num_workers: 10", "max_num_workers: 1"),
    "api_rate_limit": ("poll_concurrency: 4", "poll_concurrency: 16"),
    "parser_tz_bug": ("return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()",
                      "return datetime.fromisoformat(value[:19]).replace(tzinfo=timezone.utc).isoformat()"),
    "slot_reservation_cut": ("slot_capacity     = 500", "slot_capacity     = 50"),
    "gcs_lifecycle_delete": ("age = 30 }", "age = 0 }"),
    "secret_revoked": ('secret_version: "7"', 'secret_version: "6"'),
}


class Repo:
    """Just enough of a source for apply_edits."""

    def __init__(self, files):
        self.files = files

    valid_path = staticmethod(lambda p: p)

    def git(self, _, ref):
        return self.files[ref.removeprefix("HEAD:")]


def test_every_fault_has_an_expected_fix():
    assert set(EXPECTED_FIX) == set(FAULTS) and set(BROKEN) == {k for k, v in EXPECTED_FIX.items() if v["path"]}


@pytest.mark.parametrize("fault", BROKEN)
def test_restoring_the_working_text_scores_full_and_leaving_it_broken_does_not(fault):
    want, (good, bad) = EXPECTED_FIX[fault], BROKEN[fault]
    text = INITIAL_FILES[want["path"]]
    broken = text.replace(good, bad, 1)
    if fault != "secret_revoked":
        assert broken != text
    assert not (re.search(want["holds"], broken) and not (want.get("lacks") and re.search(want["lacks"], broken)))
    rec = {"action_type": want["actions"][0], "checks": {"passed": True}, "changes": [{"path": want["path"], "before": bad, "after": good}]}
    assert score_fix({"recommendation": rec}, {"fix": want}, Repo({want["path"]: broken}))["score"] == 1.0
    lazy = {**rec, "changes": [{"path": want["path"], "before": bad, "after": bad + "  "}]}
    assert not score_fix({"recommendation": lazy}, {"fix": want}, Repo({want["path"]: broken}))["correct"]


def test_a_patch_for_a_false_alarm_scores_nothing_for_action():
    want = EXPECTED_FIX["dataflow_restart_blip"]
    s = score_fix({"recommendation": {"action_type": "code_change", "checks": {"passed": True}}}, {"fix": want}, Repo({}))
    assert not s["action"] and not s["correct"]


@pytest.mark.parametrize("name,path,before,after", [
    ("kestrel-fx-revenue", "jobs/fx_sync/main.py", 'float(payload["rates"][ccy])', '1.0 / float(payload["rates"][ccy])'),
    ("meridian-meter-reads", "config/meter_reads.yaml", "meridian-root-2016", "meridian-root-2026"),
    ("solace-claims-volume", "requirements.txt", "edi-reader>=2.9", "edi-reader>=2.9,<3"),
    ("solace-claims-volume", "requirements.txt", "edi-reader>=2.9", "edi-reader<3"),
    ("solace-claims-volume", "requirements.txt", "edi-reader>=2.9", "edi-reader==2.9.4"),
    ("solace-claims-volume", "loader/main.py", "parse(payload)", "parse(payload, strict=False)"),
])
def test_handwritten_answers_accept_the_fix_and_reject_the_broken_file(name, path, before, after):
    truth, src = json.loads(Path(f"scenarios/truth/example-{name}.json").read_text()), WorldDirSource(f"examples/{name}")
    assert not re.search(truth["fix"]["holds"], src.git("show", f"HEAD:{path}"))
    rec = {"action_type": truth["fix"]["actions"][0], "checks": {"passed": True}, "changes": [{"path": path, "before": before, "after": after}]}
    assert score_fix({"recommendation": rec}, truth, src)["score"] == 1.0


def test_a_patch_without_one_right_file_is_marked_for_a_person_to_read():
    from sentinel.evaluate import summarize
    truth = {"fix": EXPECTED_FIX["manifest_schema_drift"]}
    rec = {"action_type": "code_change", "summary": "map hs_tariff_code, then re-run the load", "checks": {"passed": True},
           "changes": [{"path": "a.py", "before": "x", "after": "y"}]}
    fix = score_fix({"recommendation": rec}, truth, Repo({"a.py": "x"}))
    assert fix["by_wording"] and fix["score"] == 1.0
    score = dict.fromkeys(("detection", "domain", "component", "root_cause_terms", "severity", "grounded"), True) | {"score": 1.0}
    assert "Y*" in summarize([{"scenario": "s", "score": score, "fix": fix, "action_type": "code_change"}])
