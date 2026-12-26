"""Recommended fixes: what may be proposed, how edits are checked, and the safe fallback. No model is called."""

import copy
import json
import subprocess

import pytest
from test_agent_flow import CHECKS, GOOD, HYPS, QUOTE, REC, bundle, outcome, run, weak  # noqa: F401 - bundle is a fixture

from sentinel.playbooks import load_playbooks, remediation_guide
from sentinel.remediation import LABEL, EditError, appending_jobs, apply_edits, unified_diff
from sentinel.sources import WorldDirSource

CONF = "db:\n  user: app\n  role: reader\n  pool: 5\nretry:\n  pool: 5\n"
FIX = {**REC, "action_type": "config_change", "changes": [
    {"path": "app.yaml", "before": "  role: reader", "after": "  role: writer", "explanation": "restore the role"}]}


@pytest.fixture
def repo(bundle):  # noqa: F811
    r = bundle / "repo"
    r.mkdir()
    (r / "app.yaml").write_text(CONF)
    (r / "conf").mkdir()
    (r / "conf" / "old.json").write_text("{}\n")
    (r / "job.py").write_text("def f(x):\n    return x\n")
    for cmd in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True, capture_output=True)
    return bundle


def edit(**kw):
    rec = copy.deepcopy(FIX)
    rec["changes"][0].update(kw)
    return rec


def propose(repo, tmp_path, *recs, diag=GOOD, **kw):  # noqa: F811
    res, trace, llm = run(repo, tmp_path, HYPS, CHECKS, "done", diag, recs=recs, **kw)
    return res["recommendation"], trace, llm


def test_patch_is_built_from_the_real_file_and_never_applied(repo, tmp_path):
    rec, trace, _ = propose(repo, tmp_path, FIX)
    assert "-  role: reader\n+  role: writer" in rec["patch"] and rec["label"] == LABEL and rec["checks"]["passed"]
    assert (repo / "repo" / "app.yaml").read_text() == CONF
    assert subprocess.run(["git", "-C", str(repo / "repo"), "status", "--porcelain"], capture_output=True, text=True).stdout == ""
    subprocess.run(["git", "apply", "--check", "-"], input=rec["patch"], text=True, cwd=repo / "repo", check=True)
    evidence = json.loads((tmp_path / "out" / "evidence.json").read_text())
    assert any(e["tool"] == "repo_read_file" for e in evidence)  # the edited file is in the evidence
    md = (tmp_path / "out" / "approval_package.md").read_text()
    assert LABEL in md and "+  role: writer" in md


@pytest.mark.parametrize("change,message", [
    ({"path": "nope.yaml"}, "no such file"), ({"path": "../../etc/passwd"}, "no such file"), ({"path": "--output=x"}, "no such file"),
    ({"before": "  role: admin"}, "does not occur"), ({"before": "  pool: 5"}, "occurs 2 times"), ({"after": "  role: reader"}, "are the same"),
    ({"before": ""}, "before is empty"), ({"after": "  role: [writer"}, "no longer parses"),
    ({"after": "  role: roles/owner"}, "too broad"), ({"after": "  password: hunter2secret99"}, "looks like a secret"),
    ({"after": "  role: writer\n  schema: conf/new.json"}, "not in the repository"),
    ({"after": "  role: writer  # bq rm -f mart.t"}, "destructive"), ({"after": "\n".join(f"  a{i}: 1" for i in range(60))}, "smallest edit"),
])
def test_bad_edits_are_sent_back_then_replaced_by_a_safe_fallback(repo, tmp_path, change, message):
    bad = edit(**change)
    rec, trace, llm = propose(repo, tmp_path, bad, bad, bad)
    assert message in llm.rec_seen[-1][-1]["content"]
    assert rec["action_type"] == "escalate" and rec["patch"] == "" and rec["changes"] == [] and rec["written_by"] == "runtime fallback"
    assert not rec["checks"]["passed"] and any(t["type"] == "recommendation_fallback" for t in trace)


def test_corrected_edit_is_accepted(repo, tmp_path):
    rec, _, _ = propose(repo, tmp_path, edit(before="role: admin"), FIX)
    assert rec["checks"]["attempts"] == 2 and rec["action_type"] == "config_change"


@pytest.mark.parametrize("field,value", [
    ("steps", ["Run `bq rm -f mart.fct` to reset"]), ("steps", ["DROP TABLE mart.fct"]), ("steps", ["DELETE FROM mart.fct"]),
    ("summary", "git push --force the old version"), ("steps", ["terraform destroy the reservation"]), ("steps", ["rm -rf /data"]),
    ("rollback", {"how": "gsutil -m rm gs://b/x", "when": "w"}), ("steps", ["grant roles/bigquery.admin to the job"])])
def test_destructive_or_broad_advice_is_refused(repo, tmp_path, field, value):
    bad = {**FIX, field: value}
    rec, _, _ = propose(repo, tmp_path, bad, bad, bad)
    assert rec["written_by"] == "runtime fallback"


def test_reversible_repair_is_allowed(repo, tmp_path):
    ok = {**FIX, "steps": ["Re-run the load for the affected day", "DELETE FROM mart.fct WHERE day = '2026-03-01', after copying those rows aside"]}
    assert propose(repo, tmp_path, ok)[0]["written_by"] == "model"


def test_claims_must_be_grounded(repo, tmp_path):
    bad = {**FIX, "rationale": "It worked before commit deadbeef123."}
    rec, _, llm = propose(repo, tmp_path, bad, {**FIX, "citations": [{"evidence_id": "E1", "quote": "this was never retrieved at all"}]}, FIX)
    assert rec["checks"]["attempts"] == 3 and "deadbeef123" in str(llm.rec_seen)


def test_false_alarm_never_gets_a_patch(repo, tmp_path):
    rec, _, llm = propose(repo, tmp_path, FIX, FIX, FIX, diag=outcome("recovered", "automatic", "none", "false_alarm"))
    assert rec["action_type"] == "wait" and rec["patch"] == "" and "false alarm" in rec["checks"]["allowed_because"]


def test_low_confidence_escalates_and_medium_needs_preconditions(repo, tmp_path):
    low = {**copy.deepcopy(GOOD), "confidence": {"score": 0.3, "level": "low", "rationale": "r"}, "missing_evidence": ["x"]}
    res, _, _ = run(repo, tmp_path, HYPS, CHECKS, "done", low, "nothing", low, recs=[FIX, FIX, FIX])
    assert res["recommendation"]["action_type"] == "escalate" and res["recommendation"]["patch"] == ""
    res, _, llm = run(repo, tmp_path, HYPS, CHECKS, "done", weak(), "nothing", weak(), recs=[FIX, {**FIX, "preconditions": ["Read the database log"]}])
    assert res["recommendation"]["checks"]["attempts"] == 2 and res["recommendation"]["patch"]


def test_ungrounded_diagnosis_gets_no_model_written_fix(repo, tmp_path):
    bad = {**copy.deepcopy(GOOD), "impact": "since 1999-01-01T00:00:00Z"}
    res, _, llm = run(repo, tmp_path, HYPS, CHECKS, "done", bad, bad, bad, "x", bad, bad, bad)
    assert llm.rec_seen == [] and res["recommendation"]["action_type"] == "escalate"


def test_model_failure_keeps_the_diagnosis(repo, tmp_path):
    from sentinel.llm import LLMError

    class Boom(dict):
        def __iter__(self):
            raise LLMError("server gone")
        keys = items = __iter__
    rec, _, _ = propose(repo, tmp_path, rec_calls=[Boom(a=1)])
    assert rec["action_type"] == "escalate" and "cut off" in rec["rationale"] and "server gone" in rec["rationale"] and rec["checks"]["cut_off"]


def test_edit_may_name_a_file_that_exists(repo, tmp_path):
    assert propose(repo, tmp_path, edit(after="  role: writer\n  schema: conf/old.json"))[0]["written_by"] == "model"


def test_two_edits_in_one_file_and_diff_round_trip(repo):
    src = WorldDirSource(repo)
    files = apply_edits(src, [{"path": "app.yaml", "before": "  user: app", "after": "  user: api"},
                              {"path": "app.yaml", "before": "retry:\n  pool: 5", "after": "retry:\n  pool: 9"}])
    assert unified_diff(files).count("@@") == 2 and files["app.yaml"][1].endswith("pool: 9\n")
    with pytest.raises(EditError):
        apply_edits(src, [{"path": "app.yaml", "before": "role: [MASKED:secret]", "after": "x"}])


def test_evidence_can_be_read_again_in_the_new_conversation(repo, tmp_path):
    res, trace, llm = run(repo, tmp_path, HYPS, CHECKS, "done", GOOD, rec_calls=[[CHECKS[0]]])
    assert "auth failed" in llm.rec_seen[1][-1]["content"] and any(t["type"] == "evidence_reread" for t in trace)
    ids = [e["id"] for e in json.loads((tmp_path / "out" / "evidence.json").read_text())]
    assert ids == [f"E{i + 1}" for i in range(len(ids))]


def test_every_builtin_playbook_guides_a_fix_and_the_field_is_optional():
    import re
    books = load_playbooks()
    assert all(b.remediation for b in books.values())
    text = " ".join(x for b in books.values() for x in b.remediation).lower()
    for word in ("shipment", "trackhub", "openfx", "kestrel", "northwind", "scan-stream", "max_num_workers", "dataviewer"):
        assert word not in text
    assert remediation_guide(books, "a_class_without_guidance").startswith("other") and re.search("smallest reversible", remediation_guide(books, "other"))


def add_jobs(repo, **files):  # noqa: F811
    r = repo / "repo"
    for name, text in files.items():
        (r / name.replace("__", ".")).write_text(text)
    for cmd in (["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "jobs"]):
        subprocess.run(["git", "-C", str(r), *cmd], check=True, capture_output=True)


KPIS = "INSERT INTO mart.kpis\nSELECT CURRENT_TIMESTAMP() AS hour, COUNT(*) FROM mart.facts;\n"


def test_reviewer_is_warned_when_a_repeated_job_adds_rows(repo, tmp_path):
    add_jobs(repo, kpis__sql=KPIS, facts__sql="CREATE OR REPLACE TABLE mart.facts AS SELECT 1;\n", marts__py="run('facts.sql')\nrun('kpis.sql')\n",
             merged__sql="MERGE INTO mart.m USING s ON a WHEN NOT MATCHED THEN INSERT INTO mart.m;\n", other__sql="INSERT INTO mart.other SELECT 1;\n")
    src = WorldDirSource(repo)
    assert appending_jobs(src) == ["kpis.sql adds rows to mart.kpis each time it runs, and uses the current time",
                                   "other.sql adds rows to mart.other each time it runs"]
    # named through the DAG that uses the file; the unrelated job is left out
    rec, _, _ = propose(repo, tmp_path, {**FIX, "steps": ["Apply the edit.", "Re-run the marts DAG for the failed hours."]})
    [note] = rec["checks"]["reviewer_notes"]
    assert "kpis.sql adds rows to mart.kpis" in note and "other.sql" not in note
    assert note in (tmp_path / "out" / "approval_package.md").read_text()
    assert "Check by hand" in (tmp_path / "out" / "approval_package.html").read_text()


def test_rows_added_through_the_client_library_are_found(repo):
    add_jobs(repo, sync__py="def main(day):\n    client.insert_rows_json('ref.rates', rows)\n")
    assert appending_jobs(WorldDirSource(repo)) == ["sync.py adds rows each time it runs"]


def test_a_job_in_main_py_is_known_by_its_folder(repo):
    (repo / "repo" / "fx_sync").mkdir()
    add_jobs(repo, **{"fx_sync/main__py": "client.insert_rows_json('ref.rates', rows)\n"})
    src = WorldDirSource(repo)
    assert appending_jobs(src, "Re-run fx-sync once.") and not appending_jobs(src, "Re-run the main DAG.")


def test_no_warning_without_a_repeated_run(repo, tmp_path):
    add_jobs(repo, kpis__sql=KPIS)
    rec, _, _ = propose(repo, tmp_path, {**FIX, "steps": ["Apply the edit to the kpis settings."]})
    assert rec["checks"]["reviewer_notes"] == []


def call_edit(after):
    return {**FIX, "action_type": "code_change", "changes": [{"path": "job.py", "before": "    return x", "after": after, "explanation": "e"}]}


def test_invented_argument_gets_one_second_look(repo, tmp_path):
    rec, trace, _ = propose(repo, tmp_path, call_edit("    return f(x, made_up_map='a:b')"), call_edit("    return x + 1"))
    assert "made_up_map" not in rec["patch"] and rec["checks"]["attempts"] == 2 and rec["checks"]["reviewer_notes"] == []
    assert any(t["type"] == "recommendation_doubt" and t["unfamiliar_arguments"] == ["made_up_map"] for t in trace)


def test_kept_argument_is_shown_to_the_reviewer_and_survives_a_worse_retry(repo, tmp_path):
    odd = call_edit("    return f(x, made_up_map='a:b')")
    rec, _, _ = propose(repo, tmp_path / "same", odd, odd)
    assert rec["checks"]["passed"] and "made_up_map" in rec["checks"]["reviewer_notes"][0]
    broken = call_edit("    return (")
    rec, _, _ = propose(repo, tmp_path / "worse", odd, broken, broken)
    assert rec["checks"]["passed"] and "made_up_map" in rec["patch"]


def test_argument_known_from_the_repository_or_defined_by_the_edit_is_fine(repo, tmp_path):
    add_jobs(repo, util__py="def g(limit=1):\n    return limit\n")
    rec, _, _ = propose(repo, tmp_path, call_edit("    def h(size):\n        return size\n    return h(size=1) + g(limit=2)"))
    assert rec["checks"]["reviewer_notes"] == [] and rec["checks"]["attempts"] == 1
