"""Agent runtime with a scripted model: playbooks, alert grouping, loop-back and the time limit. No model is called."""

import copy
import json
import time

import pytest

from sentinel.agent import Investigation, RunConfig
from sentinel.llm import ToolCall, Turn
from sentinel.playbooks import FALLBACK, load_playbooks
from sentinel.sources import WorldDirSource
from sentinel.tools import HANDLERS

QUOTE = [{"evidence_id": "E1", "quote": "error rate above 5%"}]
GOOD = {
    "detection": {"outcome": {"state": "ongoing", "recovered_by": "not_recovered", "lasting_harm": "present", "explanation": "e", "citations": QUOTE},
                  "verdict": "real_incident", "rationale": "r", "citations": QUOTE}, "symptom": {"summary": "s", "citations": QUOTE},
    "related_alerts": [{"alert_id": "A2", "relation": "same_incident", "reason": "r"}, {"alert_id": "A3", "relation": "separate", "reason": "r"}],
    "first_affected_component": "db", "failure_domain": "auth_permissions_connectivity", "severity": "SEV2", "severity_rationale": "r",
    "severity_citations": QUOTE, "affected_components": ["orders-api"], "impact": "i", "impact_citations": QUOTE,
    "root_cause": {"summary": "s", "component": "db", "failure_basis": "observed", "failure_evidence": QUOTE, "citations": QUOTE},
    "causal_chain": [{"step": "a", "citations": QUOTE}, {"step": "b", "citations": QUOTE}],
    "timeline": [{"at": "2026-03-01T10:00:00Z", "event": "e", "evidence_id": "E1", "quote": "error rate above 5%"}],
    "hypotheses_considered": [{"hypothesis": h, "verdict": "supported", "reason": "r", "citations": QUOTE} for h in "ab"],
    "confidence": {"score": 0.9, "level": "high", "rationale": "r"}, "missing_evidence": [], "security_notes": []}


def weak():
    d = copy.deepcopy(GOOD)
    d.update(confidence={"score": 0.5, "level": "medium", "rationale": "r"}, missing_evidence=["database logs"])
    return d


REC = {"action_type": "escalate", "summary": "Ask the database team to restore the login.", "rationale": "r", "citations": QUOTE, "component": "db",
       "changes": [], "steps": ["s"], "follow_ups": [], "risks": [{"risk": "r", "likelihood": "low", "mitigation": "m"}], "impacted_components": ["db"],
       "impact": "i", "validation": [{"check": "c", "expected": "e"}], "rollback": {"how": "h", "when": "w"}, "alternatives": [], "urgency": "now",
       "preconditions": []}


class Scripted:
    """Plays back turns: a list of tool calls, a diagnosis dict, or text. The recommendation has its own script (`recs`)."""

    num_ctx, model, deadline = 32768, "scripted", None

    def __init__(self, *turns, delay=0.0):
        self.turns, self.delay, self.seen, self.rec_seen, self.recs, self.rec_calls = list(turns), delay, [], [], [], []

    def describe(self):
        return {"provider": "ollama", "model": "scripted"}

    def chat(self, messages, tools=None, **kw):
        time.sleep(self.delay)
        if "Your job now is to recommend" in messages[0]["content"]:
            self.rec_seen.append(copy.deepcopy(messages))
            if kw.get("json_schema"):
                t = self.recs.pop(0) if self.recs else {**REC, "action_type": kw["json_schema"]["properties"]["action_type"]["enum"][-1]}
            else:
                t = self.rec_calls.pop(0) if self.rec_calls else "done"
        else:
            self.seen.append(copy.deepcopy(messages))
            t = self.turns.pop(0)
        calls = [ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(t)] if isinstance(t, list) else []
        return Turn(json.dumps(t) if isinstance(t, dict) else t if isinstance(t, str) else "", "", calls, 100, 10, 0.0, "scripted")


@pytest.fixture
def bundle(tmp_path):
    b = tmp_path / "b"
    b.mkdir()
    (b / "alert.json").write_text(json.dumps({"alert_id": "A1", "fired_at": "2026-03-01T10:00:00Z", "resource": "orders-api",
                                              "policy": "p password=hunter2secret", "description": "error rate above 5%"}))
    (b / "alerts.jsonl").write_text("\n".join(json.dumps(a) for a in [
        {"alert_id": "A2", "fired_at": "2026-03-01T09:50:00Z", "resource": "db", "policy": "connections refused"},
        {"alert_id": "A3", "fired_at": "2026-03-01T09:55:00Z", "resource": "billing", "policy": "disk"}]))
    (b / "catalog.yaml").write_text("components:\n- {id: db}\n- {id: orders-api, upstream: [db]}\n- {id: billing}\n")
    (b / "logs.jsonl").write_text(json.dumps({"ts": "2026-03-01T09:49:00Z", "component": "db", "message": "auth failed"}) + "\n")
    return b


HYPS = [("record_hypotheses", {"phase": "detect", "hypotheses": [
    {"id": "H1", "statement": "x", "status": "open", "failure_domain": "auth_permissions_connectivity"},
    {"id": "H2", "statement": "y", "status": "open", "failure_domain": "something_new"}]})]
CHECKS = [("search_logs", {"component": "db"}), ("list_metrics", {})]


def run(bundle, tmp_path, *turns, delay=0.0, recs=(), rec_calls=(), **cfg):
    llm = Scripted(*turns, delay=delay)
    llm.recs, llm.rec_calls = list(recs), list(rec_calls)
    res = Investigation(bundle, tmp_path / "out", llm, RunConfig(**cfg)).run()
    trace = [json.loads(x) for x in (tmp_path / "out" / "trace.jsonl").read_text().splitlines()]
    return res, trace, llm


def test_alerts_are_listed_with_dependency_and_time(bundle):
    out = HANDLERS["list_alerts"](WorldDirSource(bundle), {})
    assert "10 min before" in out and "upstream of the triggering resource (1 hop(s))" in out and "no dependency path" in out


def test_alert_json_may_hold_several_alerts(tmp_path):
    (tmp_path / "alert.json").write_text(json.dumps([{"alert_id": "L", "fired_at": "2026-03-01T10:00:00Z"},
                                                     {"alert_id": "F", "fired_at": "2026-03-01T09:00:00Z"}]))
    src = WorldDirSource(tmp_path)
    assert src.alert["alert_id"] == "F" and [a["alert_id"] for a in src.other_alerts] == ["L"]


def test_confident_diagnosis_needs_no_loop(bundle, tmp_path):
    res, trace, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", GOOD)
    assert res["validation"]["passed"] and res["loops"] == [] and res["incident"]["grouped_alerts"] == ["A2"]
    assert "hunter2secret" not in (tmp_path / "out" / "approval_package.json").read_text()
    assert res["playbooks_used"] == ["auth_permissions_connectivity", FALLBACK]  # unknown class -> generic playbook
    assert "PLAYBOOK auth_permissions_connectivity" in llm.seen[1][-1]["content"]
    assert any(t["type"] == "playbook" for t in trace)


def test_weak_diagnosis_returns_to_investigation(bundle, tmp_path):
    res, trace, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", weak(), [("get_topology", {})], "done", GOOD)
    loop = res["loops"][0]
    assert loop["confidence_before"] == 0.5 and loop["confidence_after"] == 0.9 and loop["new_evidence"]
    assert [t["type"] for t in trace if t["type"].startswith("loop")] == ["loop", "loop_result"]
    assert "database logs" in "".join(m["content"] for m in llm.seen[4])
    assert "Returned to investigation" in (tmp_path / "out" / "approval_package.md").read_text()


def test_no_new_evidence_means_no_new_confidence(bundle, tmp_path):
    """The draft is still rechecked, so its wording can be corrected, but nothing new cannot make it surer."""
    rechecked = {**copy.deepcopy(GOOD), "impact": "Corrected wording."}
    res, _, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", weak(), "nothing more to find", rechecked)
    assert res["impact"] == "Corrected wording." and res["confidence"]["score"] == 0.5
    assert "not raised, because nothing new was found" in res["loops"][0]["outcome"]
    assert any("First check the draft against the evidence" in m["content"] for m in llm.seen[-1])


def test_ungrounded_revision_does_not_replace_a_grounded_diagnosis(bundle, tmp_path):
    bad = {**copy.deepcopy(GOOD), "impact": "since 1999-01-01T00:00:00Z"}
    res, _, _ = run(bundle, tmp_path, HYPS, CHECKS, "done", weak(), [("get_topology", {})], "done", bad, bad, bad)
    assert res["validation"]["passed"] and res["confidence"]["score"] == 0.5


def test_time_limit_yields_an_honest_package(bundle, tmp_path):
    res, trace, _ = run(bundle, tmp_path, HYPS, CHECKS, "done", GOOD, delay=0.6, max_wall_seconds=1)
    assert res["detection"]["verdict"] == "inconclusive" and res["confidence"]["level"] == "low"
    assert not res["validation"]["passed"] and any(t.get("kind") == "time_limit" for t in trace)
    assert (tmp_path / "out" / "approval_package.md").exists()


def test_new_failure_class_needs_only_a_file(bundle, tmp_path):
    extra = tmp_path / "pb"
    extra.mkdir()
    fields = {k: ["x"] for k in ("signals", "questions", "checks", "confirms", "rules_out")}
    (extra / "cost.yaml").write_text(json.dumps({"id": "cost_anomaly", "title": "Cost", "definition": "Spend jumped.", **fields}))
    hyps = copy.deepcopy(HYPS)
    hyps[0][1]["hypotheses"][0]["failure_domain"] = "cost_anomaly"
    res, _, llm = run(bundle, tmp_path, hyps, CHECKS, "done", {**GOOD, "failure_domain": "cost_anomaly"}, playbooks_dir=str(extra))
    assert res["validation"]["passed"] and "cost_anomaly" in res["playbooks_used"] and "Spend jumped." in llm.seen[0][0]["content"]


def test_playbooks_name_only_real_tools_and_no_scenario():
    import re
    books = load_playbooks()
    assert len(books) == 10 and list(books)[-1] == FALLBACK
    text = "\n".join(b.render() for b in books.values())
    named = set(re.findall(r"\b(?:get|list|search|query|describe|repo)_[a-z_]+\b", text))
    assert named <= set(HANDLERS)
    for word in ("shipment", "trackhub", "openfx", "kestrel", "northwind", "scan-stream"):
        assert word not in text.lower()


def test_incomplete_playbook_is_refused(tmp_path):
    (tmp_path / "x.yaml").write_text("id: broken_one\ntitle: t\n")
    with pytest.raises(ValueError, match="missing or empty"):
        load_playbooks(tmp_path)


def test_loop_cannot_raise_confidence_while_the_gaps_stay_open(bundle, tmp_path):
    surer = {**copy.deepcopy(GOOD), "missing_evidence": ["database logs"]}
    res, _, _ = run(bundle, tmp_path, HYPS, CHECKS, "done", weak(), [("get_topology", {})], "done", surer)
    assert res["confidence"]["score"] == 0.5 and res["confidence"]["level"] == "medium" and "not raised" in res["loops"][0]["outcome"]


def test_alert_storm_stays_visible_and_answerable(bundle, tmp_path):
    ids = [f"S{i:03d}" for i in range(60)]
    (bundle / "alerts.jsonl").write_text("\n".join(json.dumps(
        {"alert_id": i, "fired_at": "2026-03-01T09:50:00Z", "resource": "db", "policy": "connections refused " * 5}) for i in ids))
    storm = {**copy.deepcopy(GOOD), "related_alerts": [{"alert_id": i, "relation": "same_incident", "reason": "r"} for i in ids[:20]]}
    res, _, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", storm)
    assert res["validation"]["passed"] and all(i in str(llm.seen[0]) for i in ids)


def test_inferred_failure_goes_back_to_investigation(bundle, tmp_path):
    guess = copy.deepcopy(GOOD)
    guess["root_cause"].update(failure_basis="inferred", failure_evidence=[])
    res, trace, _ = run(bundle, tmp_path, HYPS, CHECKS, "done", guess, [("get_topology", {})], "done", GOOD)
    assert res["loops"][0]["confidence_before"] == 0.74 and any(t["type"] == "confidence_capped" for t in trace)
    assert res["confidence"]["score"] == 0.9  # the second look found the failure itself
    assert "Failure observed directly" in (tmp_path / "out" / "approval_package.md").read_text()


def outcome(state, by, harm, verdict, severity="SEV4"):
    d = copy.deepcopy(GOOD)
    d["detection"].update(verdict=verdict)
    d["detection"]["outcome"].update(state=state, recovered_by=by, lasting_harm=harm)
    d["severity"] = severity
    return d


def test_blip_that_healed_itself_is_sent_back_when_called_an_incident(bundle, tmp_path):
    res, _, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", outcome("recovered", "automatic", "none", "real_incident"),
                   outcome("recovered", "automatic", "none", "false_alarm"))
    assert res["detection"]["verdict"] == "false_alarm" and res["is_incident"] is False
    assert res["validation"]["passed"] and res["validation"]["attempts"] == 2
    assert "left no lasting harm" in llm.seen[-1][-1]["content"]


@pytest.mark.parametrize("state,by,harm", [
    ("recovered", "automatic", "present"),   # healed, but data was lost or wrong
    ("recovered", "automatic", "unknown"),   # nobody checked
    ("recovered", "intervention", "none"),   # someone had to fix it
    ("ongoing", "not_recovered", "present"),
])
def test_a_real_incident_cannot_be_dismissed_as_a_false_alarm(bundle, tmp_path, state, by, harm):
    right = outcome(state, by, harm if harm != "unknown" else "present", "real_incident", "SEV2")
    res, _, llm = run(bundle, tmp_path, HYPS, CHECKS, "done", outcome(state, by, harm, "false_alarm"), right)
    assert res["detection"]["verdict"] == "real_incident" and res["validation"]["attempts"] == 2


def test_recovered_incident_with_lasting_harm_is_accepted_and_shown(bundle, tmp_path):
    res, _, _ = run(bundle, tmp_path, HYPS, CHECKS, "done", outcome("recovered", "automatic", "present", "real_incident", "SEV2"))
    assert res["validation"]["attempts"] == 1
    assert "lasting harm: present" in (tmp_path / "out" / "approval_package.md").read_text()
