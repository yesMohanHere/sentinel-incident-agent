"""Human-readable rendering of a diagnosis."""

from __future__ import annotations

from typing import Any

from .evidence import EvidenceStore


def _cites(cits: list[dict[str, Any]] | None) -> str:
    if not cits:
        return ""
    return " ".join(f"[{c.get('evidence_id')}]" for c in cits)


def _md_safe(text: str) -> str:
    """Quotes are raw evidence: keep placeholders like <n> visible (Markdown would drop them as HTML tags)."""
    return text.replace("<", "\\<").replace(">", "\\>")


def render_markdown(r: dict[str, Any], store: EvidenceStore, usage: dict[str, Any]) -> str:
    inc = r.get("incident", {})
    det = r.get("detection") or {}
    rc = r.get("root_cause") or {}
    conf = r.get("confidence") or {}
    val = r.get("validation") or {}
    verdict = {"real_incident": "REAL INCIDENT", "false_alarm": "FALSE ALARM", "inconclusive": "INCONCLUSIVE"}.get(
        det.get("verdict", ""), str(det.get("verdict")))
    L: list[str] = []
    L.append(f"# Incident diagnosis: {inc.get('policy')}")
    L.append("")
    L.append(f"*Alert {inc.get('alert_id')} fired {inc.get('fired_at')}; investigated at {inc.get('investigated_at_world_time')} "
             f"by Sentinel {r.get('agent', {}).get('version')} ({r.get('agent', {}).get('model', {}).get('model')}). "
             "Read-only investigation: no system was changed.*")
    L.append("")
    L.append("| | |\n|---|---|")
    L.append(f"| **Verdict** | {verdict} |")
    L.append(f"| **Severity** | {r.get('severity')} |")
    L.append(f"| **Failure domain** | {r.get('failure_domain')} |")
    L.append(f"| **Root-cause component** | `{rc.get('component')}` |")
    L.append(f"| **Confidence** | {conf.get('level')} ({conf.get('score')}) |")
    L.append(f"| **Grounding check** | {'PASSED' if val.get('passed') else 'FAILED'} after {val.get('attempts')} attempt(s)"
             + (f", {len(val.get('repairs', []))} quote(s) re-aligned to source text" if val.get("repairs") else "") + " |")
    L.append("")
    L.append("## Root cause")
    L.append(f"{rc.get('summary', '')} {_cites(rc.get('citations'))}")
    if rc.get("trigger"):
        L.append(f"\n**Trigger:** {rc['trigger']}")
    L.append("")
    L.append("## Detection")
    L.append(f"{det.get('rationale', '')} {_cites(det.get('citations'))}")
    L.append("")
    L.append("## Impact")
    L.append(f"{r.get('impact', '')}")
    if r.get("affected_components"):
        L.append("\nAffected components: " + ", ".join(f"`{c}`" for c in r["affected_components"]))
    if r.get("severity_rationale"):
        L.append(f"\nSeverity rationale: {r['severity_rationale']}")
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

    collect(det.get("citations"))
    collect(rc.get("citations"))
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
