"""Human-readable views of an approval package: Markdown (for repositories and terminals) and HTML (html.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .evidence import EvidenceStore

ACTION = {"code_change": "Code change", "config_change": "Configuration change", "infrastructure_change": "Infrastructure change",
          "permission_change": "Permission change", "data_correction": "Data correction", "wait": "Wait, no change", "escalate": "Escalate"}
VERDICT = {"real_incident": "REAL INCIDENT", "false_alarm": "FALSE ALARM", "inconclusive": "INCONCLUSIVE"}
STATUS = {"pending_approval": "WAITING FOR A DECISION", "approved": "APPROVED", "rejected": "REJECTED",
          "returned_for_investigation": "SENT BACK FOR MORE INVESTIGATION"}


def render_files(run_dir: str | Path) -> None:
    """(Re)write both human-readable views of the package in a run directory."""
    from .html import render_html

    run_dir = Path(run_dir)
    package = json.loads((run_dir / "approval_package.json").read_text())
    store = EvidenceStore.from_list(json.loads((run_dir / "evidence.json").read_text()))
    usage = json.loads((run_dir / "usage.json").read_text())
    (run_dir / "approval_package.md").write_text(render_markdown(package, store, usage))
    (run_dir / "approval_package.html").write_text(render_html(package, store, usage))


def _cites(cits: list[dict[str, Any]] | None) -> str:
    if not cits:
        return ""
    return " ".join(f"[{c.get('evidence_id')}]" for c in cits)


def _md_safe(text: str) -> str:
    """Quotes are raw evidence: keep placeholders like <n> visible (Markdown would drop them as HTML tags)."""
    return text.replace("<", "\\<").replace(">", "\\>")


def _cell(x: Any) -> str:
    return " ".join(str(x or "").split()).replace("|", "/")


def _recommendation(r: dict[str, Any]) -> list[str]:
    rec = r.get("recommendation") or {}
    chk = rec.get("checks") or {}
    L = [f"## Recommendation: {ACTION.get(rec.get('action_type', ''), rec.get('action_type'))}", "", f"**{rec.get('label')}**", "",
         f"{rec.get('summary', '')} {_cites(rec.get('citations'))}", "", f"Why this fixes it: {rec.get('rationale', '')}", "",
         f"Component: `{rec.get('component')}`" + (f" (owner: {rec['owner']})" if rec.get("owner") else "") + f". Urgency: {rec.get('urgency')}.", ""]
    if rec.get("patch"):
        fence = "`" * 4  # a patched file may itself contain a fence
        L += [f"Proposed patch ({rec['label'].lower()}):", "", f"{fence}diff", rec["patch"].rstrip("\n"), fence, ""]
        L += [f"- `{c.get('path')}`: {c.get('explanation')}" for c in rec.get("changes") or []] + [""]
    elif rec.get("no_patch_reason"):
        L += [f"No file to edit: {rec['no_patch_reason']}", ""]
    if rec.get("preconditions"):
        L += ["Confirm first:", ""] + [f"- [ ] {x}" for x in rec["preconditions"]] + [""]
    L += ["### Steps for the engineer", ""] + [f"{i}. {x}" for i, x in enumerate(rec.get("steps") or [], 1)] + [""]
    L += ["### Impact of the change", "", str(rec.get("impact", ""))]
    if rec.get("impacted_components"):
        L += ["", "Components touched: " + ", ".join(f"`{c}`" for c in rec["impacted_components"])]
    L += ["", "### Risks", "", "| Risk | Likelihood | Mitigation |", "|---|---|---|"]
    L += [f"| {_cell(x.get('risk'))} | {x.get('likelihood')} | {_cell(x.get('mitigation'))} |" for x in rec.get("risks") or []]
    L += ["", "### How to validate it", "", "| Check | Expected |", "|---|---|"]
    L += [f"| {_cell(x.get('check'))} | {_cell(x.get('expected'))} |" for x in rec.get("validation") or []]
    rb = rec.get("rollback") or {}
    L += ["", "### Rollback", "", f"{rb.get('how')}", "", f"Roll back when: {rb.get('when')}", ""]
    if rec.get("alternatives"):
        L += ["### Alternatives not chosen", ""] + [f"- {x.get('option')}: {x.get('why_not')}" for x in rec["alternatives"]] + [""]
    if rec.get("follow_ups"):
        L += ["### Later", ""] + [f"- {ACTION.get(x.get('action_type'), '')}: {x.get('description')}" for x in rec["follow_ups"]] + [""]
    L.append(f"Checks on this recommendation: {'passed' if chk.get('passed') else 'FAILED, so code wrote a safe fallback'} after "
             f"{chk.get('attempts')} attempt(s). Choice of actions: {chk.get('allowed_because')}.")
    if chk.get("reviewer_notes"):
        L += ["", "Check by hand:", ""] + [f"- {x}" for x in chk["reviewer_notes"]]
    if chk.get("unverified_figures"):
        L.append("\nFigures not found in the evidence: " + "; ".join(chk["unverified_figures"]))
    return L + [""]


def _gate(r: dict[str, Any]) -> list[str]:
    g = r.get("gate") or {}
    d = g.get("decision")
    L = ["## Approval gate", "", f"**{STATUS.get(g.get('status', ''), g.get('status'))}.** {g.get('meaning', '')}", ""]
    if d:
        L += [f"{d['decision']} by {d['reviewer']} at {d['at']}" + (f": {d['note']}" if d.get("note") else "") +
              f" (reviewed content sha256 `{d['content_sha256'][:16]}`)", ""]
    for p in r.get("previous_revisions") or []:
        q = p.get("decision") or {}
        L.append(f"- Revision {p.get('revision')} (`{p.get('run')}`): {str(p.get('status')).replace('_', ' ')} by {q.get('reviewer')}: {q.get('note')}")
    return L + [""]


def render_markdown(r: dict[str, Any], store: EvidenceStore, usage: dict[str, Any]) -> str:
    inc = r.get("incident", {})
    det = r.get("detection") or {}
    rc = r.get("root_cause") or {}
    conf = r.get("confidence") or {}
    val = r.get("validation") or {}
    verdict = VERDICT.get(det.get("verdict", ""), str(det.get("verdict")))
    rec = r.get("recommendation") or {}
    L: list[str] = []
    L.append(f"# Approval package: {inc.get('policy')}")
    L.append("")
    L.append(f"*Alert {inc.get('alert_id')} fired {inc.get('fired_at')}; investigated at {inc.get('investigated_at_world_time')} "
             f"by Sentinel {r.get('agent', {}).get('version')} ({r.get('agent', {}).get('model', {}).get('model')}). "
             "Read-only investigation: no system was changed.*")
    L.append("")
    L.append("| | |\n|---|---|")
    L.append(f"| **Decision** | {STATUS.get((r.get('gate') or {}).get('status', ''))} (revision {r.get('revision', 1)}) |")
    L.append(f"| **What broke** | {_cell((r.get('symptom') or {}).get('summary'))} |")
    L.append(f"| **Why** | {_cell(rc.get('summary'))} |")
    L.append(f"| **What to change** | {ACTION.get(rec.get('action_type', ''), '')}: {_cell(rec.get('summary'))} **({rec.get('label')})** |")
    L.append(f"| **Verdict** | {verdict} |")
    L.append(f"| **Severity** | {r.get('severity')} |")
    L.append(f"| **First affected component** | `{r.get('first_affected_component')}` |")
    L.append(f"| **Alerts in this incident** | {1 + len(inc.get('grouped_alerts') or [])} |")
    L.append(f"| **Failure domain** | {r.get('failure_domain')} |")
    L.append(f"| **Root-cause component** | `{rc.get('component')}` |")
    L.append(f"| **Confidence** | {conf.get('level')} ({conf.get('score')})"
             + (f"; {conf['adjustment']}" if conf.get("adjustment") else "") + " |")
    L.append(f"| **Grounding check** | {'PASSED' if val.get('passed') else 'FAILED'} after {val.get('attempts')} attempt(s)"
             + (f", {len(val.get('repairs', []))} quote(s) re-aligned to source text" if val.get("repairs") else "") + " |")
    L.append("")
    L += _gate(r) + _recommendation(r)
    L.append("## Root cause")
    L.append(f"{rc.get('summary', '')} {_cites(rc.get('citations'))}")
    if rc.get("trigger"):
        L.append(f"\n**Trigger:** {rc['trigger']}")
    if rc.get("failure_basis") == "observed":
        L.append(f"\n**Failure observed directly:** {_cites(rc.get('failure_evidence'))}")
    elif rc.get("failure_basis") == "inferred":
        L.append("\n**Failure inferred, not observed:** no retrieved evidence shows the fault itself taking effect.")
    L.append("")
    L.append("## Detection")
    L.append(f"{det.get('rationale', '')} {_cites(det.get('citations'))}")
    L.append("")
    if out := det.get("outcome"):
        L.append(f"**Outcome:** {str(out.get('state')).replace('_', ' ')}; recovery: {str(out.get('recovered_by')).replace('_', ' ')}; "
                 f"lasting harm: {out.get('lasting_harm')}. {out.get('explanation', '')} {_cites(out.get('citations'))}")
        L.append("")
    L.append("## Impact")
    L.append(f"{r.get('impact', '')} {_cites(r.get('impact_citations'))}")
    if r.get("affected_components"):
        L.append("\nAffected components: " + ", ".join(f"`{c}`" for c in r["affected_components"]))
    if r.get("severity_rationale"):
        L.append(f"\nSeverity rationale: {r['severity_rationale']} {_cites(r.get('severity_citations'))}")
    L.append("")
    if r.get("related_alerts"):
        L.append("## Other alerts")
        L.append("| Alert | Belongs to this incident? | Why |\n|---|---|---|")
        for a in r["related_alerts"]:
            L.append(f"| {a.get('alert_id')} | {str(a.get('relation', '')).replace('_', ' ')} | {str(a.get('reason', '')).replace('|', '/')} |")
        L.append("")
    L.append("## Causal chain")
    for i, s in enumerate(r.get("causal_chain") or [], 1):
        L.append(f"{i}. {s.get('step')}" + (f" ({s['at']})" if s.get("at") else "") + f" {_cites(s.get('citations'))}")
    L.append("")
    L.append("## Timeline")
    L.append("| Time | Event | Evidence |\n|---|---|---|")
    for e in r.get("timeline") or []:
        L.append(f"| {e.get('at')} | {str(e.get('event', '')).replace('|', '/')} | {e.get('evidence_id')} |")
    L.append("")
    L.append("## Hypotheses considered")
    for h in r.get("hypotheses_considered") or []:
        L.append(f"- **{h.get('verdict', '').upper()}**: {h.get('hypothesis')}. {h.get('reason', '')} {_cites(h.get('citations'))}")
    L.append("")
    L.append("## Confidence and gaps")
    L.append(conf.get("rationale", ""))
    if r.get("missing_evidence"):
        L.append("\nMissing evidence:")
        L.extend(f"- {m}" for m in r["missing_evidence"])
    if val.get("unverified_figures"):
        L.append("\nFigures not found in the evidence (calculated by the model; check before relying on them): "
                 + "; ".join(val["unverified_figures"]))
    if r.get("loops"):
        L.append("\nReturned to investigation:")
        for lp in r["loops"]:
            L.append(f"- Loop {lp['loop']}: {str(lp['reason']).rstrip('.')}. {str(lp.get('outcome', '')).capitalize()}."
                     + (f" New evidence: {', '.join(lp['new_evidence'])}." if lp.get("new_evidence") else ""))
    if r.get("playbooks_used"):
        L.append("\nPlaybooks used: " + ", ".join(r["playbooks_used"]))
    L.append("")
    L.append("## Security notes")
    notes = list(r.get("security_notes") or [])
    for ev in r.get("security_events") or []:
        notes.append(f"Runtime flagged {ev['type']} in {ev['tool']} output: {ev.get('matches') or ev.get('detail')}")
    L.extend(f"- {n}" for n in notes) if notes else L.append("- None.")
    if not val.get("passed"):
        L.append("")
        L.append("## Validation errors (unresolved)")
        L.extend(f"- {e}" for e in val.get("errors", []))
    L.append("")
    L.append("## Evidence cited")
    cited: dict[str, list[str]] = {}

    def collect(cits: list[dict[str, Any]] | None) -> None:
        for c in cits or []:
            cited.setdefault(c.get("evidence_id", "?"), []).append(c.get("quote", ""))

    collect(rec.get("citations"))
    collect(det.get("citations"))
    collect((det.get("outcome") or {}).get("citations"))
    collect((r.get("symptom") or {}).get("citations"))
    collect(rc.get("citations"))
    collect(r.get("impact_citations"))
    collect(r.get("severity_citations"))
    collect([e for e in r.get("timeline") or [] if e.get("quote")])
    for s in r.get("causal_chain") or []:
        collect(s.get("citations"))
    for h in r.get("hypotheses_considered") or []:
        collect(h.get("citations"))
    for eid in sorted(cited, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0):
        ev = store.get(eid)
        src = f"{ev.tool} {ev.args}" if ev else "unknown"
        L.append(f"- **{eid}** ({src})")
        for q in dict.fromkeys(cited[eid]):
            L.append(f"  > {_md_safe(q)}")
    L.append("")
    L.append("## Usage")
    L.append(f"LLM calls: {usage.get('llm_calls')}, input tokens: {usage.get('input_tokens')}, output tokens: "
             f"{usage.get('output_tokens')}, tool calls: {usage.get('tool_calls')} (triage {usage.get('triage_tool_calls')}), "
             f"wall time: {usage.get('wall_seconds')}s.")
    return "\n".join(L) + "\n"
