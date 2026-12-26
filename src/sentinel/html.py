"""The approval package as one self-contained web page: a one-screen summary first, then detail that opens on demand.

Logs, commits and tickets end up in this page, so every value is escaped and the content policy allows only the one
script below (it opens an evidence item when a link to it is followed). Nothing is loaded from the network.
"""

from __future__ import annotations

import base64
import hashlib
import re
from html import escape
from typing import Any

from .evidence import EvidenceStore

SCRIPT = ("function o(){var e=location.hash&&document.getElementById(location.hash.slice(1));for(var p=e;p;p=p.parentElement)"
          "if(p.tagName==='DETAILS')p.open=true;if(e)e.scrollIntoView({block:'center'})}addEventListener('hashchange',o);o();")
SCRIPT_HASH = "sha256-" + base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
CSP = f"default-src 'none'; style-src 'unsafe-inline'; script-src '{SCRIPT_HASH}'; form-action 'self'; base-uri 'none'"

CSS = """
:root{--bg:#f4f5f2;--card:#fff;--ink:#1c2321;--soft:#5a6663;--line:#d9ddd6;--accent:#0b5c58;--add:#e2f2e4;--addink:#14532d;--del:#fbe6e3;--delink:#8a1f11;
--warn:#8a5300;--warnbg:#fdf1d8;--mark:#ffe9a8}
@media (prefers-color-scheme:dark){:root{--bg:#141917;--card:#1c2320;--ink:#e6ebe7;--soft:#9fada7;--line:#323c37;--accent:#6fc7bf;--add:#173322;--addink:#a9e3ba;
--del:#3d1f1b;--delink:#f5b5aa;--warn:#f0c26b;--warnbg:#352a14;--mark:#6b5514}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,"Segoe UI",Roboto,sans-serif}
main{max-width:1120px;margin:0 auto;padding:20px 24px 80px}a{color:var(--accent)}h1{font-size:21px;line-height:1.3;margin:2px 0 4px;text-wrap:balance}
h2{font-size:17px;margin:0 0 8px}h3{font-size:14px;margin:18px 0 6px}p{margin:0 0 10px;max-width:78ch}.soft{color:var(--soft)}.small{font-size:13px}
code,pre{font-family:ui-monospace,"Cascadia Mono",Menlo,Consolas,monospace;font-size:12.5px}code{overflow-wrap:anywhere}
.top{display:flex;gap:16px;justify-content:space-between;align-items:flex-start;flex-wrap:wrap}
.status{font-weight:650;padding:5px 12px;border-radius:4px;background:var(--warnbg);color:var(--warn);white-space:nowrap}
.status.approved{background:var(--add);color:var(--addink)}.status.rejected{background:var(--del);color:var(--delink)}
.facts{display:flex;flex-wrap:wrap;gap:4px 26px;margin:10px 0 14px;padding:0}.facts div{display:flex;gap:7px}.facts dt{color:var(--soft)}.facts dd{margin:0;font-weight:600}
.three{display:grid;grid-template-columns:1fr 1fr 1.15fr;background:var(--card);border:1px solid var(--line);border-radius:6px}
.three>section{padding:14px 18px 16px}.three>section+section{border-left:1px solid var(--line)}.three h2{color:var(--accent);font-size:15px}.three p{margin:0}
@media (max-width:820px){.three{grid-template-columns:1fr}.three>section+section{border-left:0;border-top:1px solid var(--line)}}
.label{display:inline-block;margin-top:10px;font-size:12.5px;font-weight:650;color:var(--warn);background:var(--warnbg);padding:2px 8px;border-radius:3px}
.box{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:14px 18px;margin:14px 0}
pre{margin:0;overflow-x:auto;line-height:1.5}.diff span{display:block;padding:0 12px;white-space:pre;min-width:max-content}.diff{border:1px solid var(--line);border-radius:4px;background:var(--card);padding:6px 0}
.a{background:var(--add);color:var(--addink)}.d{background:var(--del);color:var(--delink)}.h{color:var(--soft)}
details{border-top:1px solid var(--line)}details:last-of-type{border-bottom:1px solid var(--line)}summary{cursor:pointer;padding:11px 2px;font-weight:600}
summary:focus-visible,a:focus-visible,button:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
details>div{padding:0 2px 16px}.ev{font-weight:400}.ev pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:420px;overflow:auto;background:var(--card);border:1px solid var(--line);padding:10px 12px;border-radius:4px}
.ev:target>summary{background:var(--mark)}mark{background:var(--mark);color:inherit}blockquote{margin:0 0 8px;padding-left:12px;border-left:3px solid var(--accent);overflow-wrap:anywhere}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:7px 14px 7px 0;border-bottom:1px solid var(--line)}th{color:var(--soft);font-weight:600;font-size:13px}
td:first-child{min-width:130px}ol,ul{margin:0 0 10px;padding-left:22px;max-width:80ch}li{margin:3px 0}.cite{font:12px ui-monospace,Consolas,monospace;text-decoration:none;border:1px solid var(--line);border-radius:3px;padding:0 4px;margin-left:3px;white-space:nowrap}
form label{display:block;font-weight:600;margin:0 0 4px}input[type=text],textarea{width:100%;font:inherit;color:inherit;background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:8px 10px}
.formgrid{display:grid;grid-template-columns:240px 1fr;gap:12px}@media (max-width:640px){.formgrid{grid-template-columns:1fr}}.buttons{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
button{font:inherit;font-weight:650;padding:9px 18px;border-radius:4px;border:1px solid var(--accent);background:transparent;color:var(--accent);cursor:pointer}button.go{background:var(--accent);color:var(--card)}
.error{background:var(--del);color:var(--delink);padding:9px 12px;border-radius:4px;margin:12px 0}
"""


def e(x: Any) -> str:
    return escape("" if x is None else str(x), quote=True)


def words(x: Any) -> str:
    return e(str(x or "").replace("_", " "))


def cites(cits: list[dict[str, Any]] | None) -> str:
    ids = dict.fromkeys(str(c.get("evidence_id")) for c in cits or [])
    return "".join(f'<a class="cite" href="#{i}">{i}</a>' for i in ids if re.fullmatch(r"E\d+", i))


def page(title: str, body: str, refresh: int = 0) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="{escape(CSP)}">{meta}<title>{e(title)}</title><style>{CSS}</style></head>'
            f"<body><main>{body}</main><script>{SCRIPT}</script></body></html>\n")


def _items(xs: list[Any] | None, tag: str = "ul") -> str:
    return f"<{tag}>" + "".join(f"<li>{x}</li>" for x in xs or []) + f"</{tag}>" if xs else ""


def _table(head: list[str], rows: list[list[str]]) -> str:
    return ('<div class="scroll"><table><tr>' + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>") if rows else ""


def _section(title: str, body: str, open_: bool = False) -> str:
    return f"<details{' open' if open_ else ''}><summary>{e(title)}</summary><div>{body}</div></details>" if body else ""


def _diff(patch: str) -> str:
    def cls(x: str) -> str:
        return "h" if x.startswith(("+++", "---", "@@", "\\")) else "a" if x.startswith("+") else "d" if x.startswith("-") else ""
    return '<pre class="diff">' + "".join(f'<span class="{cls(x)}">{e(x) or " "}</span>' for x in patch.rstrip("\n").split("\n")) + "</pre>"


def collect_quotes(node: Any, out: dict[str, list[str]]) -> dict[str, list[str]]:
    """Every (evidence id, quote) anywhere in the package."""
    if isinstance(node, dict):
        if node.get("evidence_id") and node.get("quote"):
            out.setdefault(str(node["evidence_id"]), []).append(str(node["quote"]))
        for v in node.values():
            collect_quotes(v, out)
    elif isinstance(node, list):
        for v in node:
            collect_quotes(v, out)
    return out


def _highlight(text: str, quotes: list[str], limit: int = 7000) -> str:
    cut = text[:limit]
    spans: list[tuple[int, int]] = []
    for q in dict.fromkeys(quotes):
        i = cut.find(q)
        if i >= 0 and all(i >= b or i + len(q) <= a for a, b in spans):
            spans.append((i, i + len(q)))
    out, pos = [], 0
    for a, b in sorted(spans):
        out += [e(cut[pos:a]), "<mark>", e(cut[a:b]), "</mark>"]
        pos = b
    return "".join(out) + e(cut[pos:]) + (f"\n... {len(text) - limit} more characters in evidence.json" if len(text) > limit else "")


def _evidence(package: dict[str, Any], store: EvidenceStore) -> tuple[str, int]:
    quotes = collect_quotes({k: v for k, v in package.items() if k != "previous_revisions"}, {})
    out = []
    for ev in store.items.values():
        if ev.id not in quotes:
            continue
        flag = ' <span class="label">addressed to AI agents; not followed</span>' if "possible_prompt_injection" in ev.flags else ""
        out.append(f'<details class="ev" id="{e(ev.id)}"><summary><strong>{e(ev.id)}</strong> <code>{e(ev.tool)}</code> '
                   f'<span class="soft small">{e(str(ev.args)[:140])}</span>{flag}</summary><div>'
                   + "".join(f"<blockquote>{e(q)}</blockquote>" for q in dict.fromkeys(quotes[ev.id]))
                   + f"<pre>{_highlight(ev.content, quotes[ev.id])}</pre></div></details>")
    return "".join(out), len(out)


def render_html(r: dict[str, Any], store: EvidenceStore, usage: dict[str, Any], decision_form: str = "", nav: str = "") -> str:
    from .report import ACTION, STATUS, VERDICT

    inc, det, rc, conf, val = (r.get(k) or {} for k in ("incident", "detection", "root_cause", "confidence", "validation"))
    rec, gate = r.get("recommendation") or {}, r.get("gate") or {}
    chk, out, rb, d = rec.get("checks") or {}, det.get("outcome") or {}, rec.get("rollback") or {}, gate.get("decision") or {}
    status = str(gate.get("status"))
    B = [nav, '<div class="top"><div>', f'<h1>{e(inc.get("policy") or "Incident")}</h1>',
         f'<div class="soft small">Alert {e(inc.get("alert_id"))}, fired {e(inc.get("fired_at"))}. Revision {e(r.get("revision", 1))}. '
         f"Nothing has been changed by this investigation.</div></div>",
         f'<div class="status {e(status)}">{e(STATUS.get(status, status).capitalize())}</div></div>', '<dl class="facts">']
    facts = [("Verdict", VERDICT.get(det.get("verdict", ""), str(det.get("verdict"))).capitalize()), ("Severity", r.get("severity")),
             ("Confidence", f"{conf.get('level')} ({conf.get('score')})"), ("Owner", rec.get("owner") or "not in catalog"), ("Urgency", rec.get("urgency")),
             ("Evidence check", "passed" if val.get("passed") else "FAILED"), ("Fix check", "passed" if chk.get("passed") else "no fix passed")]
    B += [f"<div><dt>{e(k)}</dt><dd>{e(v)}</dd></div>" for k, v in facts] + ["</dl>", '<div class="three">',
          f'<section><h2>What broke</h2><p>{e((r.get("symptom") or {}).get("summary"))}{cites((r.get("symptom") or {}).get("citations"))}</p></section>',
          f'<section><h2>Why</h2><p>{e(rc.get("summary"))}{cites(rc.get("citations"))}</p></section>',
          f'<section><h2>What to change</h2><p><strong>{e(ACTION.get(rec.get("action_type", ""), ""))}.</strong> {e(rec.get("summary"))}'
          f'{cites(rec.get("citations"))}</p><span class="label">{e(str(rec.get("label", "")).capitalize())}</span></section></div>']
    if d:
        B.append(f'<div class="box"><h2>{e(STATUS.get(status, status).capitalize())}</h2><p>{e(d.get("reviewer"))}, {e(d.get("at"))}'
                 + (f': {e(d.get("note"))}' if d.get("note") else "") + f'</p><p class="soft small">{e(gate.get("meaning"))} '
                 f'Reviewed content: sha256 <code>{e(str(d.get("content_sha256"))[:16])}</code></p></div>')
    elif decision_form:
        B.append(decision_form)
    else:
        B.append(f'<div class="box"><p style="margin:0">{e(gate.get("meaning"))} To decide, run <code>sentinel review</code> or '
                 "<code>sentinel decide</code>.</p></div>")

    # -------------------------------------------------- the recommendation
    fix = f"<p>{e(rec.get('rationale'))}</p>"
    if rec.get("patch"):
        fix += f"<h3>Proposed patch, not applied</h3>{_diff(rec['patch'])}" + _items(
            [f"<code>{e(c.get('path'))}</code>: {e(c.get('explanation'))}" for c in rec.get("changes") or []])
    elif rec.get("no_patch_reason"):
        fix += f"<p>No file to edit: {e(rec['no_patch_reason'])}</p>"
    if rec.get("preconditions"):
        fix += "<h3>Confirm first</h3>" + _items([e(x) for x in rec["preconditions"]])
    if chk.get("reviewer_notes"):
        fix += "<h3>Check by hand</h3>" + _items([e(x) for x in chk["reviewer_notes"]])
    fix += "<h3>Steps for the engineer</h3>" + _items([e(x) for x in rec.get("steps") or []], "ol")
    risk = _table(["Risk", "Likelihood", "Mitigation"], [[e(x.get("risk")), e(x.get("likelihood")), e(x.get("mitigation"))] for x in rec.get("risks") or []])
    risk += f"<h3>Impact of the change</h3><p>{e(rec.get('impact'))}</p>" + (
        "<p>Components touched: " + ", ".join(f"<code>{e(c)}</code>" for c in rec["impacted_components"]) + "</p>" if rec.get("impacted_components") else "")
    check = _table(["Check", "Expected"], [[e(x.get("check")), e(x.get("expected"))] for x in rec.get("validation") or []])
    check += f"<h3>Rollback</h3><p>{e(rb.get('how'))}</p><p><strong>Roll back when:</strong> {e(rb.get('when'))}</p>"
    more = _items([f"{e(x.get('option'))}: {e(x.get('why_not'))}" for x in rec.get("alternatives") or []])
    if rec.get("follow_ups"):
        more += "<h3>Later</h3>" + _items([f"{e(ACTION.get(x.get('action_type'), ''))}: {e(x.get('description'))}" for x in rec["follow_ups"]])
    B += ['<h2 style="margin-top:26px">The recommendation</h2>', _section("The fix", fix, True), _section("Risks and impact", risk, True),
          _section("Validation and rollback", check, True), _section("Alternatives and later work", more)]

    # -------------------------------------------------- the diagnosis
    chain = _items([f"{e(s.get('step'))}" + (f' <span class="soft small">{e(s["at"])}</span>' if s.get("at") else "") + cites(s.get("citations"))
                    for s in r.get("causal_chain") or []], "ol")
    if rc.get("trigger"):
        chain = f"<p><strong>Trigger:</strong> {e(rc['trigger'])}</p>" + chain
    basis = {"observed": "The failure itself was observed", "inferred": "The failure was inferred, not observed"}.get(rc.get("failure_basis", ""))
    chain += f"<p class='soft'>{basis}.{cites(rc.get('failure_evidence'))} Origin: <code>{e(rc.get('component'))}</code>. First affected: <code>{e(r.get('first_affected_component'))}</code>. Class: {words(r.get('failure_domain'))}.</p>" if basis else ""
    impact = f"<p>{e(r.get('impact'))}{cites(r.get('impact_citations'))}</p><p>{e(r.get('severity_rationale'))}{cites(r.get('severity_citations'))}</p>"
    impact += "<p>Affected: " + ", ".join(f"<code>{e(c)}</code>" for c in r.get("affected_components") or []) + "</p>" if r.get("affected_components") else ""
    impact += f"<h3>Real incident or false alarm</h3><p>{e(det.get('rationale'))}{cites(det.get('citations'))}</p>"
    impact += (f"<p>State: {words(out.get('state'))}. Recovery: {words(out.get('recovered_by'))}. Lasting harm: {words(out.get('lasting_harm'))}. "
               f"{e(out.get('explanation'))}{cites(out.get('citations'))}</p>") if out else ""
    alerts = _table(["Alert", "Same incident?", "Why"], [[e(a.get("alert_id")), words(a.get("relation")), e(a.get("reason"))] for a in r.get("related_alerts") or []])
    line = _table(["Time", "Event", ""], [[e(t.get("at")), e(t.get("event")), cites([t])] for t in r.get("timeline") or []])
    hyps = _table(["Verdict", "Hypothesis", "Reason"], [[words(h.get("verdict")), e(h.get("hypothesis")), e(h.get("reason")) + cites(h.get("citations"))]
                                                      for h in r.get("hypotheses_considered") or []])
    doubt = f"<p>{e(conf.get('rationale'))}</p>" + (f"<p>{e(conf['adjustment'])}</p>" if conf.get("adjustment") else "")
    if r.get("missing_evidence"):
        doubt += "<h3>Missing evidence</h3>" + _items([e(m) for m in r["missing_evidence"]])
    figures = [*(val.get("unverified_figures") or []), *(chk.get("unverified_figures") or [])]
    if figures:
        doubt += "<h3>Figures not found in the evidence</h3><p>Calculated by the model; check them before relying on them: " + e("; ".join(figures)) + "</p>"
    if val.get("errors") or chk.get("errors"):
        doubt += "<h3>Checks that did not pass</h3>" + _items([e(x) for x in [*(val.get("errors") or []), *(chk.get("errors") or [])]])
    loops = _items([f"{words(lp.get('from'))} → {words(lp.get('to'))}: {e(lp.get('reason'))}. <span class='soft'>{e(lp.get('outcome'))}</span>" for lp in r.get("loops") or []])
    loops += _items([f"Revision {e(p.get('revision'))} was {words(p.get('status'))} by {e((p.get('decision') or {}).get('reviewer'))}: {e((p.get('decision') or {}).get('note'))}"
                     for p in r.get("previous_revisions") or []])
    notes = [e(x) for x in r.get("security_notes") or []] + [
        f"Flagged by code: {words(s.get('type'))} in <code>{e(s.get('tool'))}</code>: {e(s.get('matches') or s.get('detail'))}" for s in r.get("security_events") or []]
    evidence, n = _evidence(r, store)
    B += ['<h2 style="margin-top:26px">How we know</h2>', _section("Causal chain", chain, True), _section("Impact and severity", impact),
          _section("Timeline", line), _section("Hypotheses tested", hyps), _section("Other alerts", alerts),
          _section("Confidence and gaps", doubt, conf.get("level") != "high"), _section("Security notes", _items(notes), bool(notes)),
          _section("Times it went back to investigation", loops), f'<h2 style="margin-top:26px">Evidence cited ({n} of {len(store.items)} items collected)</h2>', evidence,
          f'<p class="soft small" style="margin-top:22px">Sentinel {e((r.get("agent") or {}).get("version"))}, {e(((r.get("agent") or {}).get("model") or {}).get("model"))}. '
          f'{e(usage.get("llm_calls"))} model calls, {e(usage.get("input_tokens"))} input and {e(usage.get("output_tokens"))} output tokens, '
          f'{e(usage.get("tool_calls"))} tool calls, {e(usage.get("wall_seconds"))} s.</p>']
    return page(f"{STATUS.get(status, status).capitalize()}: {inc.get('policy')}", "".join(B))
