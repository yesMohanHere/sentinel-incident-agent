"""Diagnosis schema and grounding validator.

The agent submits its diagnosis through a tool whose input follows
`SUBMIT_SCHEMA`. Before it is accepted, `validate()` checks, in code:
  * every cited evidence ID exists and every quote appears verbatim in it;
  * the verdict, symptom, severity, impact, root cause, every causal step, every
    timeline event and every settled hypothesis cite evidence;
  * every timestamp and commit hash written anywhere in the prose occurs in the evidence;
  * every other alert in the bundle was assigned to this incident or ruled out;
  * the verdict agrees with the outcome (over or ongoing, how it ended, lasting harm);
  * at least two hypotheses were weighed;
  * the root cause says whether the failure itself was observed or only inferred
    (`cap_inferred_confidence()` then keeps an inferred one below "high");
  * confidence level matches the score, and weak evidence comes with a list of
    what is missing;
  * components named exist in the catalog.
A failing diagnosis is returned to the agent with the errors to fix.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .evidence import CLOCK_TIME, ISO_TIME, EvidenceStore, utc_minute
from .playbooks import load_playbooks

DOMAINS = list(load_playbooks())  # one failure domain per playbook file
MAX_ALERTS = 20  # beyond this (an alert storm) the agent classifies the ones that matter most
SEVERITIES = ["SEV1", "SEV2", "SEV3", "SEV4", "NONE"]

CITATIONS = {
    "type": "array", "minItems": 1, "maxItems": 3,
    "description": "Evidence supporting this claim. quote must be copied verbatim (exact substring) from the evidence item.",
    "items": {
        "type": "object",
        "properties": {"evidence_id": {"type": "string", "description": "e.g. E7"},
                       "quote": {"type": "string", "description": "exact substring of that evidence, 15-200 chars"}},
        "required": ["evidence_id", "quote"],
        "additionalProperties": False,
    },
}

OUTCOME: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["state", "recovered_by", "lasting_harm", "explanation", "citations"],
    "description": "what became of the abnormal condition; the verdict must agree with it",
    "properties": {
        "state": {"type": "string", "enum": ["ongoing", "recovered", "unknown"], "description": "is the abnormal condition over at the investigation clock?"},
        "recovered_by": {"type": "string", "enum": ["automatic", "intervention", "not_recovered", "unknown"]},
        "lasting_harm": {"type": "string", "enum": ["none", "present", "unknown"],
                         "description": "present: data still missing, wrong or duplicated where consumers read it, a failed run not made good, or "
                         "consumers served wrong or long-stale data. none: checked, and any delay was fully caught up"},
        "explanation": {"type": "string", "description": "one sentence: how you know"},
        "citations": CITATIONS,
    },
}

SUBMIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["detection", "symptom", "related_alerts", "first_affected_component", "failure_domain", "severity", "severity_rationale",
                 "severity_citations", "affected_components", "impact", "impact_citations", "root_cause", "causal_chain", "timeline",
                 "hypotheses_considered", "confidence", "missing_evidence", "security_notes"],
    "properties": {
        "detection": {
            "type": "object", "additionalProperties": False, "required": ["outcome", "verdict", "rationale", "citations"],
            "properties": {
                "outcome": OUTCOME,
                "verdict": {"type": "string", "enum": ["real_incident", "false_alarm", "inconclusive"]},
                "rationale": {"type": "string"},
                "citations": CITATIONS,
            },
        },
        "symptom": {
            "type": "object", "additionalProperties": False, "required": ["summary", "citations"],
            "description": "what was observed (the effect that raised the alert), as distinct from the root cause",
            "properties": {"summary": {"type": "string"}, "citations": CITATIONS},
        },
        "related_alerts": {
            "type": "array", "maxItems": MAX_ALERTS, "description": "every other alert returned by list_alerts; [] if there were none",
            "items": {"type": "object", "additionalProperties": False, "required": ["alert_id", "relation", "reason"],
                      "properties": {"alert_id": {"type": "string"},
                                     "relation": {"type": "string", "enum": ["same_incident", "separate", "unclear"]},
                                     "reason": {"type": "string"}}},
        },
        "first_affected_component": {"type": "string", "description": "catalog component id where the first abnormal behaviour appeared "
                                     "in time (often upstream of the alerting resource)"},
        "failure_domain": {"type": "string", "enum": DOMAINS},
        "severity": {"type": "string", "enum": SEVERITIES, "description": "NONE only for a false alarm"},
        "severity_rationale": {"type": "string", "description": "business impact, SLA breach and downstream spread"},
        "severity_citations": CITATIONS,
        "affected_components": {"type": "array", "maxItems": 8, "items": {"type": "string"}, "description": "catalog component ids"},
        "impact": {"type": "string", "description": "business/data impact so far and if unaddressed"},
        "impact_citations": CITATIONS,
        "root_cause": {
            "type": "object", "additionalProperties": False, "required": ["summary", "component", "failure_basis", "failure_evidence", "citations"],
            "properties": {
                "summary": {"type": "string", "description": "what went wrong, where and why, in 1-3 sentences"},
                "component": {"type": "string", "description": "catalog component id where the fault originates"},
                "trigger": {"type": "string", "description": "the change/event that triggered it, if any (commit, deploy, apply, vendor event)"},
                "failure_basis": {"type": "string", "enum": ["observed", "inferred"],
                                  "description": "observed: the evidence directly shows the root fault taking effect (its error message, wrong data, or "
                                  "a measurement of the faulty resource). inferred: only configuration, a plan or notice, timing or elimination "
                                  "points to it"},
                "failure_evidence": {**CITATIONS, "minItems": 0, "description": "if observed: the evidence that shows the fault taking effect, not "
                                     "the change that caused it and not the downstream symptom. [] if inferred"},
                "citations": CITATIONS,
            },
        },
        "causal_chain": {
            "type": "array", "minItems": 2, "maxItems": 6, "description": "ordered cause -> effect steps from trigger to the alert",
            "items": {"type": "object", "additionalProperties": False, "required": ["step", "citations"],
                      "properties": {"step": {"type": "string"}, "at": {"type": "string"}, "citations": CITATIONS}},
        },
        "timeline": {
            "type": "array", "minItems": 1, "maxItems": 8,
            "items": {"type": "object", "additionalProperties": False, "required": ["at", "event", "evidence_id", "quote"],
                      "properties": {"at": {"type": "string", "description": "ISO-8601 UTC time that appears in the evidence"},
                                     "event": {"type": "string"}, "evidence_id": {"type": "string"},
                                     "quote": {"type": "string", "description": "exact substring of that evidence, 15-200 chars"}}},
        },
        "hypotheses_considered": {
            "type": "array", "minItems": 2, "maxItems": 4,
            "items": {"type": "object", "additionalProperties": False, "required": ["hypothesis", "verdict", "reason"],
                      "properties": {"hypothesis": {"type": "string"},
                                     "verdict": {"type": "string", "enum": ["supported", "refuted", "inconclusive"]},
                                     "reason": {"type": "string"}, "citations": CITATIONS}},
        },
        "confidence": {
            "type": "object", "additionalProperties": False, "required": ["score", "level", "rationale"],
            "properties": {"score": {"type": "number", "minimum": 0, "maximum": 1},
                           "level": {"type": "string", "enum": ["high", "medium", "low"]},
                           "rationale": {"type": "string"}},
        },
        "missing_evidence": {"type": "array", "maxItems": 6, "items": {"type": "string"},
                             "description": "evidence that would raise confidence but could not be obtained; required unless confidence is high"},
        "security_notes": {"type": "array", "maxItems": 4, "items": {"type": "string"},
                           "description": "e.g. untrusted text that attempted to instruct the investigator; secrets observed (masked)"},
    },
}


def build_schema(domains: list[str]) -> dict[str, Any]:
    """SUBMIT_SCHEMA with the failure domains of the playbooks in use (extra playbooks add domains)."""
    schema = copy.deepcopy(SUBMIT_SCHEMA)
    schema["properties"]["failure_domain"]["enum"] = domains
    return schema


_ELLIPSIS = re.compile(r"\s*(?:\[\s*\.\.\.\s*\]|\.\.\.|\u2026)\s*")


def _resolve_quote(store: EvidenceStore, eid: str, quote: str) -> tuple[str | None, str]:
    """Return (verified quote, how) or (None, reason). Never invents text: the result is always a span of the evidence."""
    if store.verify_quote(eid, quote):
        return quote, "exact"
    parts = [p for piece in _ELLIPSIS.split(quote) for p in re.split(r"\n|\\n", piece) if len(p.strip()) >= 8]
    if len(parts) > 1:  # elided quote, or lines that are not adjacent: keep the longest fragment really in the evidence
        for part in sorted(parts, key=len, reverse=True):
            if store.verify_quote(eid, part):
                return part.strip(), "elision_trimmed"
    aligned = store.align_quote(eid, quote)
    if aligned is not None:
        return aligned, "aligned"
    return None, "not_found"


def _check_citations(cits: Any, where: str, store: EvidenceStore, errors: list[str], required: bool = True,
                     repairs: list[str] | None = None) -> None:
    if not cits:
        if required:
            errors.append(f"{where}: at least one citation is required")
        return
    problems: list[tuple[int, str]] = []
    for i, c in enumerate(cits):
        eid, quote = str(c.get("evidence_id", "")).strip(), c.get("quote", "") or ""
        c["evidence_id"] = eid
        if store.get(eid) is None:
            problems.append((i, f"{where}: evidence {eid!r} does not exist (only cite IDs returned by tools)"))
        elif len(quote.strip()) < 8:
            problems.append((i, f"{where}: quote for {eid} is too short to verify; copy 15-200 characters verbatim"))
        else:
            fixed, how = _resolve_quote(store, eid, quote)
            if fixed is None:
                near, _ = store.nearest_text(eid, quote)
                hint = f" Closest real text in {eid}: {near[:160]!r}" if near else ""
                problems.append((i, f"{where}: quote not found in {eid}: {quote[:80]!r}. Copy the exact text from that evidence.{hint}"))
            elif how != "exact":
                c["quote"], c["quote_repair"] = fixed, how
                if repairs is not None:
                    repairs.append(f"{where}: quote for {eid} {how.replace('_', ' ')} to actual evidence text")
    if problems and len(problems) < len(cits):
        # other citations of this claim verified: drop the unverifiable ones instead of failing the whole diagnosis
        for i, msg in sorted(problems, reverse=True):
            dropped = cits.pop(i)
            if repairs is not None:
                repairs.append(f"dropped unverifiable citation ({msg}) [{dropped.get('evidence_id')}]")
    else:
        errors.extend(msg for _, msg in problems)


_HASH = re.compile(r"(?<![\w-])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}(?![\w-])")
_NUMBER = re.compile(r"(?<![\w.:/-])(\d[\d,]*(?:\.\d+)?)(?![\w:/-]*[A-Za-z_/:]\w)")


def prose(d: dict[str, Any]) -> list[tuple[str, str]]:
    """Every free-text claim in the diagnosis, with its location."""
    rc = d.get("root_cause") or {}
    out = [("detection.rationale", (d.get("detection") or {}).get("rationale")), ("detection.outcome", ((d.get("detection") or {}).get("outcome") or {}).get("explanation")),
           ("symptom", (d.get("symptom") or {}).get("summary")),
           ("impact", d.get("impact")), ("severity_rationale", d.get("severity_rationale")), ("root_cause.summary", rc.get("summary")),
           ("root_cause.trigger", rc.get("trigger")), ("confidence.rationale", (d.get("confidence") or {}).get("rationale"))]
    out += [(f"causal_chain[{i}]", f"{s.get('step') or ''} {s.get('at') or ''}") for i, s in enumerate(d.get("causal_chain") or [])]
    out += [(f"timeline[{i}]", e.get("event")) for i, e in enumerate(d.get("timeline") or [])]
    out += [(f"hypotheses_considered[{i}]", f"{h.get('hypothesis') or ''} {h.get('reason') or ''}")
            for i, h in enumerate(d.get("hypotheses_considered") or [])]
    out += [(f"related_alerts[{i}]", a.get("reason")) for i, a in enumerate(d.get("related_alerts") or [])]
    return [(w, str(t)) for w, t in out if t]


def _check_specifics(texts: list[tuple[str, str]], store: EvidenceStore, errors: list[str]) -> None:
    """Timestamps and commit hashes in prose must have been retrieved: inventing either is a fabrication."""
    facts = store.facts()
    for where, text in texts:
        for m in ISO_TIME.finditer(text):
            if utc_minute(m) not in facts.minutes:
                errors.append(f"{where}: time {m.group(0).strip()!r} does not occur in any retrieved evidence; use a time you saw, or describe "
                              "the period in words")
        for h in _HASH.findall(text):
            if h not in facts.text:
                errors.append(f"{where}: commit/hash {h!r} does not occur in any retrieved evidence")


def unverified_figures(texts: list[tuple[str, str]], store: EvidenceStore) -> list[str]:
    """Figures and clock times in prose that are not in the evidence, even after rounding. They may be legitimate
    calculations, so they do not block the diagnosis; they are listed for the human reviewer."""
    facts, out = store.facts(), []
    values = []
    for n in facts.numbers:
        try:
            values.append(float(n))
        except ValueError:
            pass
    ints = {round(v) for v in values} | {int(v) for v in values}
    for where, text in texts:
        text = ISO_TIME.sub(" ", text)
        for m in CLOCK_TIME.finditer(text):
            if f"{int(m.group(1)):02d}:{m.group(2)}" not in facts.clock:
                out.append(f"{where}: {m.group(0)}")
        for n in _NUMBER.findall(CLOCK_TIME.sub(" ", text)):
            n = n.rstrip(",")
            raw = n.replace(",", "")
            if len(raw.replace(".", "")) < 2 or raw in facts.numbers:
                continue
            if "." in raw:
                places = len(raw.split(".")[1])
                if any(round(v, places) == float(raw) for v in values):
                    continue
            elif int(raw) in ints:
                continue
            out.append(f"{where}: {n}")
    return list(dict.fromkeys(out))


def _check_timeline(d: dict[str, Any], store: EvidenceStore, errors: list[str], repairs: list[str]) -> None:
    """Each event needs a real quote and a time that was retrieved. Like citations, an event that cannot be verified is
    dropped (and logged) when others stand; if none stand the diagnosis is rejected."""
    events, bad = d.get("timeline") or [], []
    for i, ev in enumerate(events):
        found: list[str] = []
        cit = [{"evidence_id": ev.get("evidence_id", ""), "quote": ev.get("quote", "")}]
        _check_citations(cit, f"timeline[{i}]", store, found, repairs=repairs)
        ev["evidence_id"], ev["quote"] = cit[0]["evidence_id"], cit[0]["quote"]
        at = str(ev.get("at") or "")
        iso, clock = ISO_TIME.search(at), CLOCK_TIME.search(at)
        known = (utc_minute(iso) in store.facts().minutes if iso else
                 f"{int(clock.group(1)):02d}:{clock.group(2)}" in store.facts().clock if clock else
                 bool(at.strip()) and at.strip().lower() in store.facts().text)
        if not known:
            found.append(f"timeline[{i}]: time {at!r} does not occur in any retrieved evidence")
        if found:
            bad.append((i, found))
    if bad and len(bad) < len(events):
        for i, found in reversed(bad):
            repairs.append(f"dropped unverifiable timeline event {events[i].get('event', '')[:80]!r} ({found[0]})")
            events.pop(i)
    else:
        errors.extend(msg for _, found in bad for msg in found)


def _check_related_alerts(d: dict[str, Any], alert_ids: set[str], errors: list[str]) -> None:
    seen = {str(a.get("alert_id")) for a in d.get("related_alerts") or []}
    if unknown := sorted(seen - alert_ids):
        errors.append(f"related_alerts: no such alert(s): {unknown}; use only ids returned by list_alerts")
    if len(seen) < min(len(alert_ids), MAX_ALERTS) and (missing := sorted(alert_ids - seen)):
        errors.append(f"related_alerts: classify every other alert (at most {MAX_ALERTS}) as same_incident, separate or unclear; missing: {missing}")


def _fix_component(name: str, catalog_ids: set[str]) -> str:
    """Map near-miss names (e.g. 'mart.delivery_kpis') onto a unique catalog id."""
    if name in catalog_ids or not name:
        return name
    hits = [c for c in catalog_ids if c.endswith("/" + name) or c.split("/", 1)[-1] == name.split("/", 1)[-1]]
    return hits[0] if len(hits) == 1 else name


def _check_outcome(det: dict[str, Any], store: EvidenceStore, errors: list[str], repairs: list[str]) -> None:
    """The verdict must agree with what became of the condition. Both directions matter: a blip that healed is not an
    incident, and an incident with damage left behind, or still running, is not dismissed because a metric looks normal."""
    out, verdict = det.get("outcome") or {}, det.get("verdict")
    if verdict not in ("real_incident", "false_alarm"):
        return
    if not out:
        errors.append("detection.outcome: say whether the condition is over, how it ended and whether it left lasting harm")
        return
    _check_citations(out.get("citations"), "detection.outcome", store, errors, repairs=repairs)
    state, by, harm = out.get("state"), out.get("recovered_by"), out.get("lasting_harm")
    if (state == "recovered") != (by in ("automatic", "intervention")) and "unknown" not in (state, by):
        errors.append(f"detection.outcome: state {state!r} contradicts recovered_by {by!r}")
    if verdict == "real_incident" and (state, by, harm) == ("recovered", "automatic", "none"):
        errors.append("detection: the outcome says it recovered by itself and left no lasting harm, which is a false_alarm (severity SEV4 or "
                      "NONE), not a real_incident. Change the verdict, or, if the evidence shows damage or a need to act, correct the outcome")
    if verdict == "false_alarm" and harm != "none":
        errors.append(f"detection: a false_alarm needs lasting_harm 'none' backed by evidence, but it is {harm!r}. If harm is present use "
                      "real_incident; if it was not checked use inconclusive")
    if verdict == "false_alarm" and by == "intervention":
        errors.append("detection: something had to be done to recover, so this is a real_incident, not a false_alarm")


HIGH = 0.75


def cap_inferred_confidence(d: dict[str, Any]) -> bool:
    """A real incident whose key failure was never seen, only inferred, is not reported with high confidence."""
    conf, rc = d.get("confidence") or {}, d.get("root_cause") or {}
    if ((d.get("detection") or {}).get("verdict") != "real_incident" or rc.get("failure_basis") != "inferred"
            or (conf.get("score") or 0) < HIGH):
        return False
    conf["adjustment"] = f"lowered from {conf['score']}: the failure itself was inferred, not observed"
    conf["score"], conf["level"] = HIGH - 0.01, "medium"
    if not d.get("missing_evidence"):
        d["missing_evidence"] = ["Direct evidence of the failure itself (its error message or a measurement of it)."]
    return True


def validate(d: dict[str, Any], store: EvidenceStore, catalog_ids: set[str], repairs: list[str] | None = None,
             alert_ids: set[str] | None = None, domains: list[str] | None = None) -> list[str]:
    """Validate (and conservatively repair) a submitted diagnosis in place. Returns blocking errors."""
    errors: list[str] = []
    repairs = repairs if repairs is not None else []
    det = d.get("detection") or {}
    _check_citations(det.get("citations"), "detection", store, errors, repairs=repairs)
    _check_outcome(det, store, errors, repairs)
    _check_citations((d.get("symptom") or {}).get("citations"), "symptom", store, errors, repairs=repairs)
    for field in ("severity", "impact"):
        _check_citations(d.get(f"{field}_citations"), field, store, errors, repairs=repairs)
    if not str(d.get("severity_rationale") or "").strip():
        errors.append("severity_rationale: justify the severity by business impact, SLA breach and downstream spread")
    if d.get("failure_domain") not in (domains or DOMAINS):
        errors.append(f"failure_domain: {d.get('failure_domain')!r} is not one of {domains or DOMAINS}")
    _check_related_alerts(d, alert_ids or set(), errors)
    first = d.get("first_affected_component")
    if first:
        first = d["first_affected_component"] = _fix_component(first, catalog_ids)
    else:
        errors.append("first_affected_component: name the component where abnormal behaviour first appeared, or 'unknown'")
    rc = d.get("root_cause") or {}
    if rc.get("component"):
        rc["component"] = _fix_component(rc["component"], catalog_ids)
    d["affected_components"] = [_fix_component(c, catalog_ids) for c in d.get("affected_components") or []]
    _check_citations(rc.get("citations"), "root_cause", store, errors, repairs=repairs)
    if det.get("verdict") == "real_incident":
        if rc.get("failure_basis") not in ("observed", "inferred"):
            errors.append("root_cause.failure_basis: say whether the failure itself was observed or inferred")
        elif rc["failure_basis"] == "observed":
            _check_citations(rc.get("failure_evidence"), "root_cause.failure_evidence (or set failure_basis to inferred)", store, errors,
                             repairs=repairs)
        else:
            rc["failure_evidence"] = []
    chain = d.get("causal_chain") or []
    if det.get("verdict") == "real_incident" and len(chain) < 2:
        errors.append("causal_chain: give at least two cause->effect steps from trigger to symptom")
    for i, step in enumerate(chain):
        _check_citations(step.get("citations"), f"causal_chain[{i}]", store, errors, repairs=repairs)
    _check_timeline(d, store, errors, repairs)
    _check_specifics(prose(d), store, errors)
    hyps = d.get("hypotheses_considered") or []
    if len(hyps) < 2:
        errors.append("hypotheses_considered: record at least two competing hypotheses and how each was tested")
    for i, h in enumerate(hyps):
        _check_citations(h.get("citations"), f"hypotheses_considered[{i}]", store, errors,
                         required=h.get("verdict") != "inconclusive", repairs=repairs)
    conf = d.get("confidence") or {}
    score, level = conf.get("score"), conf.get("level")
    if isinstance(score, (int, float)):
        expect = "high" if score >= 0.75 else "medium" if score >= 0.45 else "low"
        if level != expect:
            errors.append(f"confidence: level {level!r} inconsistent with score {score} (expected {expect!r})")
        if score < 0.75 and not d.get("missing_evidence"):
            errors.append("missing_evidence: confidence is not high, so list what evidence is missing or could not be retrieved")
    if det.get("verdict") == "false_alarm" and d.get("severity") not in ("SEV4", "NONE"):
        errors.append("severity: a false alarm should be SEV4 or NONE")
    if det.get("verdict") == "real_incident" and d.get("severity") == "NONE":
        errors.append("severity: a real incident needs a severity SEV1-SEV4")
    comp = rc.get("component")
    if not catalog_ids:  # bundle without a service catalog: names cannot be checked
        return errors
    if comp and comp not in catalog_ids and comp != "unknown":
        errors.append(f"root_cause.component {comp!r} is not a catalog component id (use get_topology), or 'unknown'")
    if first and first not in catalog_ids and first != "unknown":
        errors.append(f"first_affected_component {first!r} is not a catalog component id, or 'unknown'")
    bad = [c for c in d.get("affected_components") or [] if c not in catalog_ids]
    if bad:
        errors.append(f"affected_components: not catalog ids: {bad}")
    return errors
