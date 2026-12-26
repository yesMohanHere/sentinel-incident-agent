"""Claim-level grounding: no part of the package may state a specific that was never retrieved."""

import pytest
from test_safety import _diag

from sentinel.diagnosis import cap_inferred_confidence, prose, unverified_figures, validate
from sentinel.evidence import EvidenceStore

IDS = {"iam/sa-composer", "composer/shipment_marts"}


@pytest.fixture
def store():
    s = EvidenceStore()
    s.add("search_logs", {}, "2026-12-13T13:20:11Z ERROR Task failed: 403 Access Denied: Permission bigquery.tables.updateData denied "
          "on table, 182.13 min stale, commit 44475a7a33c2", {}, [])
    return s


@pytest.mark.parametrize("field, value, expected", [
    ("impact", "Data lost since 1999-01-01T00:00:00Z", "impact: time"),
    ("severity_rationale", "Broken by deadbeef12", "severity_rationale: commit/hash"),
    ("impact_citations", [], "impact: at least one citation"),
    ("severity_citations", [], "severity: at least one citation"),
    ("symptom", {"summary": "x"}, "symptom: at least one citation"),
    ("first_affected_component", "", "first_affected_component"),
    ("failure_domain", "aliens", "failure_domain"),
])
def test_ungrounded_fields_are_rejected(store, field, value, expected):
    d = _diag()
    d[field] = value
    assert any(e.startswith(expected) for e in validate(d, store, IDS))


def test_trigger_and_hypothesis_reasons_are_checked(store):
    d = _diag()
    d["root_cause"]["trigger"] = "commit abc1234def"
    d["hypotheses_considered"][1].update(reason="nothing at 2020-02-02T02:02:00Z", citations=[])
    errors = "\n".join(validate(d, store, IDS))
    assert "root_cause.trigger" in errors and "hypotheses_considered[1]: time" in errors
    assert "hypotheses_considered[1]: at least one citation" in errors


def test_true_specifics_pass_in_any_offset(store):
    d = _diag()
    d["root_cause"]["trigger"] = "commit 44475a7 at 2026-12-13T18:50:00+05:30"
    assert validate(d, store, IDS) == []


def test_fabricated_timeline_event_is_dropped_or_rejected(store):
    fake = {"at": "1999-01-01T00:00:00Z", "event": "made up", "evidence_id": "E1", "quote": "Permission bigquery.tables.updateData denied"}
    d, repairs = _diag(), []
    d["timeline"].append(dict(fake))
    assert validate(d, store, IDS, repairs) == []
    assert len(d["timeline"]) == 1 and any("made up" in r for r in repairs)
    d["timeline"] = [dict(fake)]
    assert any("timeline[0]" in e for e in validate(d, store, IDS))


def test_quote_repair_never_changes_numbers(store):
    assert store.align_quote("E1", "Access Denied: Permission bigquery.table.updateData denied on table") is not None
    assert store.align_quote("E1", "Task failed: 404 Access Denied: Permission bigquery.tables.updateData denied") is None


def test_figures_are_flagged_not_blocked(store):
    d = _diag()
    d["impact"] = "Stale for 182 min; $9,000,000 lost"
    assert validate(d, store, IDS) == []
    assert unverified_figures(prose(d), store) == ["impact: 9,000,000"]


def test_every_other_alert_must_be_classified(store):
    d = _diag()
    assert any("missing: ['A2']" in e for e in validate(d, store, IDS, alert_ids={"A2"}))
    d["related_alerts"] = [{"alert_id": "A2", "relation": "separate", "reason": "x"}, {"alert_id": "A9", "relation": "unclear", "reason": "x"}]
    assert any("no such alert(s): ['A9']" in e for e in validate(d, store, IDS, alert_ids={"A2"}))


def test_failure_basis_must_be_stated_and_an_observed_failure_cited(store):
    d = _diag()
    del d["root_cause"]["failure_basis"]
    assert any(e.startswith("root_cause.failure_basis") for e in validate(d, store, IDS))
    d["root_cause"].update(failure_basis="observed", failure_evidence=[])
    assert any(e.startswith("root_cause.failure_evidence") for e in validate(d, store, IDS))
    d["root_cause"]["failure_basis"] = "inferred"
    assert validate(d, store, IDS) == []


def test_an_inferred_failure_is_never_high_confidence():
    d = _diag()
    assert not cap_inferred_confidence(d) and d["confidence"]["score"] == 0.9
    d["root_cause"]["failure_basis"] = "inferred"
    assert cap_inferred_confidence(d)
    assert d["confidence"]["level"] == "medium" and d["confidence"]["score"] < 0.75 and d["missing_evidence"]
    d["confidence"] = {"score": 0.5, "level": "medium", "rationale": "x"}
    assert not cap_inferred_confidence(d) and d["confidence"]["score"] == 0.5
