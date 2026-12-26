"""The human gate, sending a package back, and the review page. No model is called."""

import copy
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest
from test_agent_flow import CHECKS, GOOD, HYPS, Scripted, bundle, run  # noqa: F401

from sentinel import gate
from sentinel.agent import Investigation, RunConfig
from sentinel.review import ReviewApp, make_server
from sentinel.tools import HANDLERS


@pytest.fixture
def done(bundle, tmp_path):  # noqa: F811
    run(bundle, tmp_path, HYPS, CHECKS, "done", GOOD)
    return tmp_path / "out"


def test_every_package_stops_pending(done):
    p = gate.load(done)
    assert p["gate"]["status"] == "pending_approval" and p["gate"]["decision"] is None
    assert [json.loads(x) for x in (done / "trace.jsonl").read_text().splitlines()][-1]["type"] == "end"


def test_there_is_no_applied_state_and_no_tool_reaches_the_gate():
    states = {gate.PENDING, *gate.DECISIONS.values()}
    assert states == {"pending_approval", "approved", "rejected", "returned_for_investigation"} == set(gate.MEANING)
    assert not [t for t in HANDLERS if re.search("approve|decide|apply|gate|write|commit", t)]


def test_a_decision_is_recorded_once(done):
    p = gate.decide(done, "approve", "Asha")
    assert p["gate"]["status"] == "approved" and p["gate"]["decision"]["content_sha256"] == gate.content_hash(p)
    with pytest.raises(gate.GateError, match="already decided"):
        gate.decide(done, "reject", "Ravi", "no")
    assert "APPROVED" in (done / "approval_package.md").read_text() and '"type": "gate"' in (done / "trace.jsonl").read_text()


def test_decisions_need_a_name_and_a_reason_and_current_content(done):
    for args in (("approve", " "), ("reject", "Asha"), ("investigate", "Asha"), ("applied", "Asha", "x")):
        with pytest.raises(gate.GateError):
            gate.decide(done, *args)
    with pytest.raises(gate.GateError, match="changed since"):
        gate.decide(done, "approve", "Asha", seen_hash="0" * 64)
    assert gate.load(done)["gate"]["status"] == "pending_approval"


def test_sent_back_package_continues_from_its_evidence(bundle, done, tmp_path):  # noqa: F811
    gate.decide(done, "investigate", "Asha", "Was billing affected? password=hunter2secret")
    before = json.loads((done / "evidence.json").read_text())
    again = {**copy.deepcopy(GOOD), "impact": "Billing was not affected."}
    llm = Scripted([("get_topology", {"component": "billing"}), CHECKS[0]], "checked", again)
    out = gate.next_revision_dir(done)
    note = gate.load(done)["gate"]["decision"]["note"]
    res = Investigation(bundle, out, llm, RunConfig(), previous=done, request=note).run()
    after = json.loads((out / "evidence.json").read_text())
    assert after[:len(before)] == before and after[len(before)]["id"] == f"E{len(before) + 1}"
    assert "Was billing affected?" in llm.seen[0][-1]["content"] and "hunter2secret" not in str(llm.seen)
    assert "auth failed" in llm.seen[1][-1]["content"]  # earlier evidence can be read again
    assert "Was billing affected?" in llm.rec_seen[0][-1]["content"]
    assert res["revision"] == 2 and res["gate"]["status"] == "pending_approval" and res["impact"] == "Billing was not affected."
    assert res["loops"][-1]["from"] == "approval_gate" and res["loops"][-1]["new_evidence"]
    assert res["previous_revisions"][0]["decision"]["reviewer"] == "Asha"
    assert gate.load(done)["gate"]["status"] == "returned_for_investigation" and out.name == "out-r2"
    assert gate.next_revision_dir(out).name == "out-r3"


# ------------------------------------------------------------------ review page
@pytest.fixture
def site(done):
    calls = []
    app = ReviewApp(done.parent, lambda run_dir, request, out: calls.append((run_dir, request, out)))
    server = make_server(app, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def req(path, form=None, **headers):
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers)) as r:
                return r.status, r.read().decode(), r.url
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), path
    yield app, req, calls, base
    server.shutdown()


def test_page_shows_the_summary_and_takes_a_decision(site, done):
    app, req, _, _ = site
    assert "/p/out" in req("/")[1]
    body = req("/p/out")[1]
    assert all(x in body for x in ("What broke", "Why", "What to change", "Proposed, not applied", 'id="E1"', "Send back for investigation"))
    seen = re.search(r'name="seen" value="(\w+)"', body).group(1)
    form = {"token": app.token, "seen": seen, "reviewer": "Asha", "decision": "reject"}
    code, body, _ = req("/p/out", form)
    assert code == 400 and "say why it is rejected" in body and 'value="Asha"' in body
    assert req("/p/out", {**form, "note": "wrong table"})[0] == 200
    assert gate.load(done)["gate"]["status"] == "rejected" and "Your decision" not in req("/p/out")[1]


def test_send_back_from_the_page_starts_a_new_investigation(site):
    app, req, calls, _ = site
    code, _, url = req("/p/out", {"token": app.token, "reviewer": "Asha", "decision": "investigate", "note": "check billing"})
    assert code == 200 and url.endswith("/p/out-r2")
    for _ in range(100):
        if calls:
            break
        threading.Event().wait(0.02)
    assert calls[0][1] == "check billing" and calls[0][2].name == "out-r2"


def test_foreign_and_forged_requests_are_refused(site, done):
    app, req, _, base = site
    form = {"token": app.token, "reviewer": "x", "decision": "approve"}
    assert req("/p/out", {**form, "token": "guess"})[0] == 403
    assert req("/p/out", form, Origin="http://evil.example")[0] == 403
    assert req("/", Host="evil.example")[0] == 403
    assert req("/p/" + urllib.parse.quote("../../etc", safe=""))[0] == 404 and req("/etc/passwd")[0] == 404
    assert gate.load(done)["gate"]["status"] == "pending_approval"


def test_untrusted_text_cannot_become_markup(bundle, tmp_path):  # noqa: F811
    evil = "<script>alert(1)</script><img src=x onerror=alert(1)>"
    alert = json.loads((bundle / "alert.json").read_text())
    (bundle / "alert.json").write_text(json.dumps({**alert, "policy": evil, "description": "error rate above 5% " + evil}))
    bad = {**copy.deepcopy(GOOD), "impact": evil}
    bad["root_cause"]["summary"] = evil
    run(bundle, tmp_path, HYPS, CHECKS, "done", bad)
    page = (tmp_path / "out" / "approval_package.html").read_text()
    assert page.count("<script>") == 1 and "<img" not in page and "&lt;script&gt;alert(1)" in page
    assert "script-src &#x27;sha256-" in page
