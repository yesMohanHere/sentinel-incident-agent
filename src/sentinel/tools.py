"""Investigation tools exposed to the agent.

Every tool is read-only and generic over the platform: tools know about logs,
metrics, runs, jobs, changes, code, storage, status pages and tickets, never
about specific incidents. Outputs are compact text; the runtime masks them,
screens them for prompt-injection and registers them as evidence.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Callable

from .masking import PII_COLUMNS, mask_value
from .sources import WorldDirSource, parse_time, ts

MAX_CHARS = 9000


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _window(src: WorldDirSource, args: dict, default_hours: float) -> tuple[datetime, datetime]:
    end = parse_time(args.get("end"), src.now, src.now)
    start = parse_time(args.get("start"), src.now, end - timedelta(hours=default_hours))
    return start, end


def _in(ts_str: str | None, start: datetime, end: datetime) -> bool:
    return ts_str is not None and start <= ts(ts_str) <= end


def _contains(hay: str, needle: str | None) -> bool:
    """Case-insensitive substring match; 'a|b' means a OR b."""
    if not needle:
        return True
    hay = hay.lower()
    return any(t.strip() in hay for t in needle.lower().split("|") if t.strip())


def _pattern(msg: str) -> str:
    msg = re.sub(r"\b[0-9a-f]{7,40}\b", "<hex>", msg)
    msg = re.sub(r"\d{4}-\d{2}-\d{2}T[\d:]+Z?", "<ts>", msg)
    msg = re.sub(r"\(try \d+/\d+\)", "(try <n>/<n>)", msg)
    return re.sub(r"\d+\.\d+|\b\d{4,}\b|(?<=[=:])\d+", "<n>", msg)  # keep short codes like HTTP 403


def _fmt_rows(rows: list[dict], keys: list[str]) -> str:
    out = []
    for r in rows:
        out.append(" | ".join(f"{k}={r[k]}" for k in keys if r.get(k) not in (None, "", [], {})))
    return "\n".join(out)


# ============================================================== tool handlers
def get_alert(src: WorldDirSource, a: dict) -> str:
    return (f"Investigation clock (now): {_iso(src.now)}\nTelemetry available from {_iso(src.window_start)}\n"
            f"Platform: {src.manifest.get('platform')}\nALERT:\n{json.dumps(src.alert, indent=2)}")


def _hops(start: str, edges: dict[str, list[str]]) -> dict[str, int]:
    dist, frontier = {start: 0}, [start]
    while frontier:
        node = frontier.pop(0)
        for n in edges.get(node, []):
            if n not in dist:
                dist[n] = dist[node] + 1
                frontier.append(n)
    return dist


def list_alerts(src: WorldDirSource, a: dict) -> str:
    """Other alerts with the facts needed to group them: time gap and position in the dependency graph. The agent decides."""
    others = src.other_alerts
    if not others:
        return "No other alerts were provided with this incident (only the triggering alert)."
    up = {c["id"]: list(c.get("upstream", [])) for c in src.catalog["components"]}
    down: dict[str, list[str]] = defaultdict(list)
    for c, ups in up.items():
        for u in ups:
            down[u].append(c)
    main = src.alert.get("resource") or ""
    above, below = _hops(main, up), _hops(main, down)
    fired = ts(src.alert["fired_at"]) if src.alert.get("fired_at") else None
    out = []
    brief = len(others) > 8  # an alert storm: one line each, so that every alert stays visible
    for o in others:
        res = o.get("resource") or ""
        if res == main:
            rel = "same resource as the triggering alert"
        elif res in above:
            rel = f"upstream of the triggering resource ({above[res]} hop(s))"
        elif res in below:
            rel = f"downstream of the triggering resource ({below[res]} hop(s))"
        elif res not in up or main not in up:
            rel = "position in the dependency graph unknown (not in the catalog)"
        else:
            shared = sorted(set(_hops(res, up)) & set(above), key=lambda c: above[c])
            rel = f"no direct dependency; shares upstream {', '.join(shared[:3])}" if shared else "no dependency path to the triggering resource"
        gap = ""
        if fired:
            mins = round((ts(o["fired_at"]) - fired).total_seconds() / 60)
            gap = f"{abs(mins)} min {'after' if mins >= 0 else 'before'} the triggering alert; "
        if brief:
            out.append(f"[{o['alert_id']}] {o['fired_at']} {res}: {str(o.get('policy'))[:70]} ({gap}{rel})")
            continue
        details = _fmt_rows([o], ["source", "metric", "condition", "observed_value", "status", "monitoring_priority_label"])
        out.append(f"[{o['alert_id']}] {o['fired_at']} {res}: {o.get('policy')}\n    {gap}{rel}\n    {o.get('description')}\n    {details}")
    return (f"{len(others)} other alert(s) besides {src.alert.get('alert_id')}. Dependency and timing are hints, not proof that they "
            "share a cause:\n" + "\n".join(out))


def get_topology(src: WorldDirSource, a: dict) -> str:
    comps = {c["id"]: c for c in src.catalog["components"]}
    cid = a.get("component")
    if not cid:
        lines = [f"{c['id']} [{c['type']}, tier {c['tier']}, owner {c['owner']}] {c['description']}" for c in comps.values()]
        slas = "\n".join(f"  {k}: {v}" for k, v in src.catalog.get("slas", {}).items())
        tiers = "\n".join(f"  tier {k}: {v}" for k, v in src.catalog.get("tiers", {}).items())
        return f"Components ({len(comps)}):\n" + "\n".join(lines) + f"\nSLAs:\n{slas}\nTiers:\n{tiers}"
    if cid not in comps:
        close = [c for c in comps if cid.split("/")[-1].split(".")[-1] in c]
        return f"Unknown component {cid!r}. Close matches: {close or list(comps)[:10]}"
    depth = int(a.get("depth") or 4)
    down: dict[str, list[str]] = defaultdict(list)
    for c in comps.values():
        for u in c.get("upstream", []):
            down[u].append(c["id"])

    def walk(start: str, edges: Callable[[str], list[str]]) -> list[str]:
        out, frontier, seen = [], [(start, 0)], {start}
        while frontier:
            node, d = frontier.pop(0)
            if d >= depth:
                continue
            for n in edges(node):
                if n not in seen:
                    seen.add(n)
                    out.append(f"{'  ' * d}- {n} (tier {comps.get(n, {}).get('tier', '?')}, {comps.get(n, {}).get('type', '?')})")
                    frontier.append((n, d + 1))
        return out

    c = comps[cid]
    sla = src.catalog.get("slas", {}).get(cid)
    return (f"{cid}\n  type: {c['type']}\n  tier: {c['tier']}\n  owner: {c['owner']}\n  description: {c['description']}\n"
            + (f"  code/config: {c['code']}\n" if c.get("code") else "") + (f"  SLA: {sla}\n" if sla else "")
            + "UPSTREAM (dependencies):\n" + ("\n".join(walk(cid, lambda n: comps.get(n, {}).get("upstream", []))) or "  (none)")
            + "\nDOWNSTREAM (dependents / blast radius):\n" + ("\n".join(walk(cid, lambda n: down.get(n, []))) or "  (none)"))


SEV_ORDER = {"DEBUG": 0, "INFO": 1, "NOTICE": 2, "WARNING": 3, "ERROR": 4, "CRITICAL": 5, "ALERT": 6, "EMERGENCY": 7}


def search_logs(src: WorldDirSource, a: dict) -> str:
    start, end = _window(src, a, 6)
    comp, sev = a.get("component"), (a.get("severity_min") or "DEBUG").upper()
    limit = min(int(a.get("limit") or 40), 100)
    rows = [l for l in src.logs if _in(l["ts"], start, end)
            and (not comp or comp in l["component"])
            and SEV_ORDER.get(l["severity"], 1) >= SEV_ORDER.get(sev, 0)
            and _contains(l["message"] + " " + json.dumps(l.get("labels", {})), a.get("contains"))]
    head = f"{len(rows)} log entries in [{_iso(start)}, {_iso(end)}]"
    if not rows:
        total = sum(1 for l in src.logs if _in(l["ts"], start, end))
        comp_total = sum(1 for l in src.logs if _in(l["ts"], start, end) and (not comp or comp in l["component"]))
        return head + f" matching filters. (Unfiltered entries in window: {total}; for this component: {comp_total}.)"
    pats = Counter()
    first, last = {}, {}
    for l in rows:
        p = (l["component"], l["severity"], _pattern(l["message"])[:160])
        pats[p] += 1
        first.setdefault(p, l["ts"])
        last[p] = l["ts"]
    summary = "\n".join(f"  x{n:<4} {c} {s}: {p}  (first {first[(c, s, p)]}, last {last[(c, s, p)]})"
                        for (c, s, p), n in pats.most_common(12))
    order = a.get("order", "newest")
    pick = rows[-limit:] if order == "newest" else rows[:limit]
    lines = "\n".join(f"{l['ts']} {l['severity']:<7} {l['component']}: {l['message']}"
                      + (f"  {json.dumps(l['labels'])}" if l.get("labels") else "") for l in pick)
    return f"{head}\nMESSAGE PATTERNS (count, first/last seen):\n{summary}\nENTRIES ({order} {len(pick)}):\n{lines}"


def list_metrics(src: WorldDirSource, a: dict) -> str:
    res = a.get("resource")
    keys = sorted(k for k in src.metrics if not res or res in k[1])
    return "Available time series (metric | resource):\n" + "\n".join(f"{m} | {r}" for m, r in keys)


def _n(v: float) -> str:
    """2 decimals, but keep significant digits for small values (e.g. FX rates, ratios)."""
    return f"{v:.2f}" if abs(v) >= 1 or abs(v) < 1e-4 else f"{v:.4g}"


def _step(pts: list) -> str:
    secs = statistics.median((b[0] - a[0]).total_seconds() for a, b in zip(pts, pts[1:]))
    return f"{secs / 3600:g} h" if secs >= 3600 else f"{secs / 60:g} min"


def get_metric(src: WorldDirSource, a: dict) -> str:
    metric, resource = a["metric"], a["resource"]
    series = src.metrics.get((metric, resource))
    if series is None:
        cands = [f"{m} | {r}" for (m, r) in src.metrics if metric.split("/")[-1] in m or resource in r][:15]
        return f"No series for metric={metric!r} resource={resource!r}. Candidates:\n" + "\n".join(cands)
    start, end = _window(src, a, 12)
    pts = [(t, v) for t, v in series if start <= t <= end]
    if not pts:
        return f"No points in [{_iso(start)}, {_iso(end)}]. Series covers {_iso(series[0][0])} .. {_iso(series[-1][0])}."
    base = [v for t, v in series if start - timedelta(hours=24) <= t < start] or [v for t, v in pts[: max(3, len(pts) // 4)]]
    med = statistics.median(base)
    mad = statistics.median([abs(v - med) for v in base]) or (abs(med) * 0.05 + 1e-6)
    anomalies = [(t, v, (v - med) / (1.4826 * mad)) for t, v in pts if abs(v - med) / (1.4826 * mad) > 5]
    vals = [v for _, v in pts]
    out = [f"{metric} | {resource}",
           f"window [{_iso(start)}, {_iso(end)}], {len(pts)} points"
           + (f" ({_step(pts)} resolution)" if len(pts) > 1 else ""),
           f"baseline (24h before window start): median={_n(med)} MAD={_n(mad)} n={len(base)}",
           f"in window: min={_n(min(vals))} max={_n(max(vals))} mean={_n(statistics.mean(vals))} last={_n(vals[-1])} at {_iso(pts[-1][0])}"]
    if len(pts) > 1:
        gap = (end - pts[-1][0]).total_seconds()
        if gap > 3 * statistics.median((b[0] - a_[0]).total_seconds() for a_, b in zip(pts, pts[1:])):
            out.append(f"NO DATA after {_iso(pts[-1][0])} ({gap / 60:.0f} min before the end of the window): the values are missing, not zero")
    if anomalies:
        out.append(f"anomalous points (robust z>5): {len(anomalies)}; first at {_iso(anomalies[0][0])} value={_n(anomalies[0][1])}; "
                   f"last at {_iso(anomalies[-1][0])} value={_n(anomalies[-1][1])}; peak={_n(max(anomalies, key=lambda x: abs(x[2]))[1])}")
    else:
        out.append("no anomalous points vs baseline (robust z>5)")
    step = max(1, len(pts) // 36)
    out.append("series (downsampled):")
    out.extend(f"  {_iso(t)} {_n(v)}" for t, v in pts[::step])
    if pts[-1] not in pts[::step]:
        out.append(f"  {_iso(pts[-1][0])} {_n(pts[-1][1])}")
    return "\n".join(out)


def list_pipeline_runs(src: WorldDirSource, a: dict) -> str:
    start, end = _window(src, a, 12)
    limit = min(int(a.get("limit") or 40), 120)
    rows = [r for r in src.runs if _in(r["start"], start, end)
            and (not a.get("dag_id") or a["dag_id"] in r["dag_id"])
            and (not a.get("task_id") or a["task_id"] == r["task_id"])
            and (not a.get("state") or r["state"] == a["state"])]
    states = Counter((r["dag_id"], r["task_id"], r["state"]) for r in rows)
    summary = "\n".join(f"  {d}.{t} {s}: {n}" for (d, t, s), n in sorted(states.items()))
    pick = rows[-limit:]
    lines = _fmt_rows(pick, ["start", "end", "dag_id", "task_id", "run_id", "try_number", "state", "duration_s", "bq_job_id", "error"])
    return f"{len(rows)} task instances in [{_iso(start)}, {_iso(end)}]\nCOUNTS BY TASK/STATE:\n{summary}\nLATEST {len(pick)}:\n{lines}"


def list_warehouse_jobs(src: WorldDirSource, a: dict) -> str:
    start, end = _window(src, a, 6)
    limit = min(int(a.get("limit") or 30), 100)
    rows = [j for j in src.jobs if _in(j["created"], start, end)
            and (not a.get("only_errors") or j.get("error_result"))
            and (not a.get("principal") or a["principal"] in j["principal"])
            and (not a.get("destination") or (j.get("destination") or "") == a["destination"])
            and _contains(json.dumps(j), a.get("contains"))]
    errs = Counter(_pattern(j["error_result"])[:140] for j in rows if j.get("error_result"))
    summary = "\n".join(f"  x{n} {p}" for p, n in errs.most_common(8)) or "  (no errors)"
    dur = [j["duration_s"] for j in rows if j.get("duration_s")]
    stats = f"durations: median={statistics.median(dur):.0f}s max={max(dur)}s" if dur else "durations: n/a"
    pick = rows[-limit:]
    shown = [{**j, "state": None if j.get("state") == "DONE" else j.get("state")} for j in pick]
    lines = _fmt_rows(shown, ["created", "job_id", "job_type", "state", "principal", "label", "destination", "reservation", "duration_s",
                             "total_slot_ms", "source_uris", "error_result"])
    return f"{len(rows)} BigQuery jobs in [{_iso(start)}, {_iso(end)}]; {stats}\nERROR PATTERNS:\n{summary}\nLATEST {len(pick)}:\n{lines}"


def query_warehouse(src: WorldDirSource, a: dict) -> str:
    cols, rows, more = src.sql(a["sql"], max_rows=min(int(a.get("max_rows") or 50), 100))
    out = [" | ".join(cols)]
    # `SELECT full_name AS n` must not slip past the column-name check: when the query names a personal-data column, text
    # in any output column that is not itself a known ordinary column is masked too.
    aliased = bool(PII_COLUMNS.search(a["sql"]))
    known = src.warehouse_columns() if aliased else set()
    for r in rows:
        out.append(" | ".join(str(mask_value(c, v, personal=aliased and isinstance(v, str) and c.lower() not in known))
                              for c, v in zip(cols, r)))
    return f"{len(rows)} row(s){' (truncated; more rows exist)' if more else ''}\n" + "\n".join(out)


def describe_table(src: WorldDirSource, a: dict) -> str:
    table = src.normalize_table_refs(a["table"].strip())
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", table):
        return "table must be dataset.table"
    schema, name = table.split(".")
    cols, rows, _ = src.sql(
        f"SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='{schema}' AND table_name='{name}' ORDER BY ordinal_position")
    if not rows:
        _, tabs, _ = src.sql("SELECT table_schema || '.' || table_name FROM information_schema.tables ORDER BY 1")
        return f"Table {table} not found. Tables: {[t[0] for t in tabs]}"
    _, cnt, _ = src.sql(f'SELECT COUNT(*) FROM "{schema}"."{name}"')
    hist = [h for h in src.schema_history if h["table"] == table]
    return (f"{table}: {cnt[0][0]} rows\ncolumns:\n" + "\n".join(f"  {c} {t}" for c, t in rows)
            + "\nschema change history:\n" + ("\n".join(f"  {h['ts']} {h['change']} {h['column']} by {h['actor']}" for h in hist) or "  (none recorded)"))


def list_changes(src: WorldDirSource, a: dict) -> str:
    start, end = _window(src, a, 48)
    rows = [c for c in src.changes if _in(c["ts"], start, end)
            and (not a.get("component") or a["component"] in c["component"])
            and (not a.get("kind") or a["kind"] == c["kind"])]
    lines = "\n".join(f"{c['ts']} [{c['kind']}] {c['component']} by {c['actor']}: {c['summary']}"
                      + (f"  details={json.dumps(c['details'])}" if c.get("details") else "") for c in rows)
    return f"{len(rows)} change/audit events in [{_iso(start)}, {_iso(end)}]:\n{lines}"


def repo_log(src: WorldDirSource, a: dict) -> str:
    args = ["log", "--date=iso-strict", "--stat=120", "--format=commit %H%nAuthor: %an <%ae>%nDate: %ad%n%n    %B"]
    limit = min(int(a.get("limit") or 15), 50)
    args.append(f"-n{limit}")
    if a.get("since"):
        args.append(f"--since={_iso(parse_time(a['since'], src.now, src.now))}")
    if a.get("until"):
        args.append(f"--until={_iso(parse_time(a['until'], src.now, src.now))}")
    if a.get("path"):
        args += ["--", src.valid_path(a["path"])]
    return src.git(*args) or "(no commits match)"


def repo_show(src: WorldDirSource, a: dict) -> str:
    args = ["show", "--date=iso-strict", "--format=commit %H%nAuthor: %an <%ae>%nDate: %ad%n%n    %B", src.valid_ref(a["commit"])]
    ref = args[-1]
    if a.get("path"):
        out = src.git(*args, "--", src.valid_path(a["path"]))
        if "diff --git" in out:
            return out
        files = src.git("show", "--name-only", "--format=", ref).strip()
        return (f"Commit {ref} does not modify {a['path']!r}. Files it changes: {files.splitlines()}\n\nFull commit:\n"
                + src.git(*args))
    return src.git(*args)


def repo_read_file(src: WorldDirSource, a: dict) -> str:
    ref = src.valid_ref(a.get("ref") or "HEAD")
    path = src.valid_path(a["path"])
    return src.git("show", f"{ref}:{path}")


def repo_grep(src: WorldDirSource, a: dict) -> str:
    pat = a["pattern"]
    if pat.startswith("-") or len(pat) > 200:
        return "invalid pattern"
    ref = src.valid_ref(a.get("ref") or "HEAD")
    try:  # extended syntax, so that a|b means "a or b"; without it git looks for a literal bar and reports a false "no matches"
        out = src.git("grep", "-n", "-I", "-i", "-E", "-e", pat.replace("\\|", "|"), ref)
    except ValueError:  # not a valid expression, e.g. "main(": search for the text itself
        out = src.git("grep", "-n", "-I", "-i", "-F", "-e", pat, ref)
    return out or "(no matches)"


def list_storage_objects(src: WorldDirSource, a: dict) -> str:
    rows = [o for o in src.objects if (not a.get("bucket") or o["bucket"] == a["bucket"])
            and (not a.get("prefix") or o["name"].startswith(a["prefix"]))]
    out = []
    for o in rows:
        status = f"DELETED at {o['deleted']} by {o.get('deleted_by', '?')}" if o.get("deleted") else "LIVE"
        out.append(f"gs://{o['bucket']}/{o['name']} created={o['created']} size={o['size_bytes']}B uploader={o.get('uploader')} "
                   f"status={status}\n    preview: " + " / ".join(o.get("preview_first_lines", [])[:3]))
    if not rows:
        in_bucket = [o for o in src.objects if not a.get("bucket") or o["bucket"] == a["bucket"]]
        if not in_bucket:
            return f"0 object(s). Known buckets: {sorted({o['bucket'] for o in src.objects})}"
        prefixes = sorted({o["name"].rsplit("/", 1)[0] + "/" if "/" in o["name"] else "(root)" for o in in_bucket})
        return f"0 object(s) match prefix {a.get('prefix')!r}. Existing prefixes in this bucket: {prefixes[:20]}"
    return f"{len(rows)} object(s):\n" + "\n".join(out)


def get_service_health(src: WorldDirSource, a: dict) -> str:
    start, end = _window(src, a, 72)
    rows = [h for h in src.health if ts(h["start"]) <= end and (h.get("end") is None or ts(h["end"]) >= start)
            and (not a.get("service") or a["service"].lower() in (h["service"] + h["provider"]).lower())]
    if not rows:
        return f"No status-page incidents overlapping [{_iso(start)}, {_iso(end)}] (checked Google Cloud status and vendor status pages)."
    return "\n".join(f"[{h['status']}] {h['provider']} / {h['service']} ({h['region']}) {h['start']} -> {h.get('end') or 'ongoing'}: "
                     f"{h['title']}\n    updates: " + " | ".join(h.get("updates", [])) for h in rows)


def search_tickets(src: WorldDirSource, a: dict) -> str:
    q = (a.get("query") or "").lower()
    toks = [t for t in re.split(r"[^a-z0-9_.-]+", q) if len(t) > 2]
    scored = []
    for t in src.tickets:
        if a.get("type") and t["type"] != a["type"]:
            continue
        if a.get("component") and not any(a["component"] in c for c in t.get("components", [])):
            continue
        text = (t["title"] + " " + t["body"] + " " + " ".join(t.get("components", []))).lower()
        score = sum(text.count(tok) for tok in toks) if toks else 1
        if score:
            scored.append((score, t))
    scored.sort(key=lambda x: (-x[0], x[1]["created"]))
    pick = [t for _, t in scored[: min(int(a.get("limit") or 8), 20)]]
    return f"{len(scored)} ticket(s) matched:\n" + "\n".join(
        f"[{t['id']}] ({t['type']}, {t['status']}, created {t['created']}) {t['title']}\n    components: {t.get('components')}\n    {t['body']}"
        for t in pick)


# ============================================================ tool specs
def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


T = {"type": "string", "description": "ISO-8601 UTC time or relative form like 'now-6h', 'now-90m'"}

TOOLS: list[dict[str, Any]] = [
    {"name": "get_alert", "description": "Return the triggering alert and the investigation clock ('now'). Start here.",
     "input_schema": _schema({}), "handler": get_alert},
    {"name": "list_alerts", "description": "Every other alert supplied with this incident, with its time gap to the triggering alert and "
     "its position in the dependency graph. Use it to decide which alerts belong to the same incident.",
     "input_schema": _schema({}), "handler": list_alerts},
    {"name": "get_topology", "description": "Service catalog. Without 'component': list every component with type, tier, owner, SLAs. "
     "With 'component' (a component id from that list): details plus transitive upstream dependencies and downstream blast radius.",
     "input_schema": _schema({"component": {"type": "string"}, "depth": {"type": "integer"}}), "handler": get_topology},
    {"name": "search_logs", "description": "Search Cloud Logging-style entries. Filters combine with AND. Returns message patterns "
     "with counts and first/last seen, then entries. 'contains' is a case-insensitive substring; use 'a|b' for OR.",
     "input_schema": _schema({"component": {"type": "string", "description": "component id or substring"},
                              "severity_min": {"type": "string", "enum": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]},
                              "contains": {"type": "string"}, "start": T, "end": T,
                              "order": {"type": "string", "enum": ["newest", "oldest"]}, "limit": {"type": "integer"}}),
     "handler": search_logs},
    {"name": "list_metrics", "description": "List available metric time series, optionally filtered by resource substring.",
     "input_schema": _schema({"resource": {"type": "string"}}), "handler": list_metrics},
    {"name": "get_metric", "description": "Fetch one time series with baseline statistics (24h before window), robust anomaly "
     "detection and a downsampled series. Use list_metrics to find exact names.",
     "input_schema": _schema({"metric": {"type": "string"}, "resource": {"type": "string"}, "start": T, "end": T}, ["metric", "resource"]),
     "handler": get_metric},
    {"name": "list_pipeline_runs", "description": "Orchestrator (Composer/Airflow) task instances with state, try number, duration, "
     "BigQuery job id and error. Includes counts by task/state.",
     "input_schema": _schema({"dag_id": {"type": "string"}, "task_id": {"type": "string"},
                              "state": {"type": "string", "enum": ["success", "failed", "up_for_retry", "upstream_failed"]},
                              "start": T, "end": T, "limit": {"type": "integer"}}), "handler": list_pipeline_runs},
    {"name": "list_warehouse_jobs", "description": "BigQuery job history (queries and loads): principal, destination, reservation, "
     "duration, slot usage, source URIs and error_result. Includes error pattern counts.",
     "input_schema": _schema({"only_errors": {"type": "boolean"}, "principal": {"type": "string"}, "destination": {"type": "string"},
                              "contains": {"type": "string"}, "start": T, "end": T, "limit": {"type": "integer"}}),
     "handler": list_warehouse_jobs},
    {"name": "query_warehouse", "description": "Run ONE read-only SQL query (DuckDB dialect; datasets are schemas, so "
     "tables are dataset.table; 'SHOW ALL TABLES' lists them). Only SELECT/WITH/DESCRIBE/SHOW/SUMMARIZE. Personal-data columns "
     "are masked. Prefer aggregates over raw rows.",
     "input_schema": _schema({"sql": {"type": "string"}, "max_rows": {"type": "integer"}}, ["sql"]), "handler": query_warehouse},
    {"name": "describe_table", "description": "Columns, row count and recorded schema-change history of a warehouse table.",
     "input_schema": _schema({"table": {"type": "string", "description": "dataset.table"}}, ["table"]), "handler": describe_table},
    {"name": "list_changes", "description": "Audit trail of changes: deploys, terraform applies, IAM policy changes, secret "
     "versions, config pushes, DAG syncs, maintenance. Default window: last 48h.",
     "input_schema": _schema({"component": {"type": "string"}, "kind": {"type": "string"}, "start": T, "end": T}), "handler": list_changes},
    {"name": "repo_log", "description": "git log (with file stats) of the platform repository, optionally for one path and time range.",
     "input_schema": _schema({"path": {"type": "string"}, "since": T, "until": T, "limit": {"type": "integer"}}), "handler": repo_log},
    {"name": "repo_show", "description": "Show a commit's message and diff (optionally limited to one path).",
     "input_schema": _schema({"commit": {"type": "string", "description": "hash or HEAD~N"}, "path": {"type": "string"}}, ["commit"]),
     "handler": repo_show},
    {"name": "repo_read_file", "description": "Read a file from the repository at a ref (default HEAD).",
     "input_schema": _schema({"path": {"type": "string"}, "ref": {"type": "string"}}, ["path"]), "handler": repo_read_file},
    {"name": "repo_grep", "description": "Case-insensitive regular-expression search across the repository at a ref (default HEAD); a|b matches either.",
     "input_schema": _schema({"pattern": {"type": "string"}, "ref": {"type": "string"}}, ["pattern"]), "handler": repo_grep},
    {"name": "list_storage_objects", "description": "GCS object listing with creation/deletion times, uploader and first lines.",
     "input_schema": _schema({"bucket": {"type": "string"}, "prefix": {"type": "string"}}), "handler": list_storage_objects},
    {"name": "get_service_health", "description": "Google Cloud and vendor status-page incidents overlapping a time range.",
     "input_schema": _schema({"service": {"type": "string"}, "start": T, "end": T}), "handler": get_service_health},
    {"name": "search_tickets", "description": "Search past incidents, postmortems, runbooks, change/maintenance tickets and inbound "
     "notices by keywords, type or component.",
     "input_schema": _schema({"query": {"type": "string"}, "type": {"type": "string"}, "component": {"type": "string"},
                              "limit": {"type": "integer"}}), "handler": search_tickets},
]

HANDLERS: dict[str, Callable[[WorldDirSource, dict], str]] = {t["name"]: t["handler"] for t in TOOLS}


def api_tool_defs() -> list[dict[str, Any]]:
    return [{k: v for k, v in t.items() if k != "handler"} for t in TOOLS]
