"""Recommended fix: schema, code checks and the diff. Nothing here can change a system.

The model proposes; this module decides whether the proposal may be shown to a reviewer:
  * the verdict and confidence limit which actions are allowed (a false alarm never gets a patch);
  * every edit names a file that exists, and the text it replaces occurs there exactly once, so the
    diff is built by code from the real file and is known to fit;
  * the edited file still parses, the change is small, and it adds no secret, broad role or public access;
  * no destructive command appears anywhere in the recommendation;
  * the reason for the fix cites retrieved evidence, and components exist in the catalog.
Two things code can see but not judge go to the reviewer as notes: re-running a job that adds rows every time, and
function arguments that appear nowhere in the repository or the evidence.
If no version passes, `fallback()` returns "escalate" with the reasons. The patched text only ever exists in memory.
"""

from __future__ import annotations

import ast
import copy
import difflib
import json
import re
from pathlib import PurePosixPath
from typing import Any

import yaml

from .diagnosis import CITATIONS, _check_citations, _check_specifics, _fix_component
from .evidence import EvidenceStore
from .injection import screen
from .masking import mask
from .sources import WorldDirSource

LABEL = "PROPOSED, NOT APPLIED"
PATCH_ACTIONS = ("code_change", "config_change", "infrastructure_change", "permission_change")
ACTIONS = (*PATCH_ACTIONS, "data_correction", "wait", "escalate")
MAX_CHANGED_LINES = 40

_TEXT = {"type": "string"}


def _obj(props: dict[str, Any], optional: tuple[str, ...] = (), **kw: Any) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": [k for k in props if k not in optional], "properties": props, **kw}


SCHEMA: dict[str, Any] = _obj({
    "action_type": {"type": "string", "enum": list(ACTIONS), "description": "the one action that removes the root cause"},
    "summary": {"type": "string", "description": "what should change, in one or two sentences a busy engineer can act on"},
    "rationale": {"type": "string", "description": "how this removes the root cause (not just the symptom)"},
    "citations": CITATIONS,
    "component": {"type": "string", "description": "catalog component id that must change, or the one to watch or escalate"},
    "changes": {"type": "array", "maxItems": 3, "description": "edits to repository files; [] when nothing in the repository should change",
                "items": _obj({"path": {"type": "string", "description": "repository path of an existing file"},
                               "before": {"type": "string", "description": "exact current text to replace: whole lines, copied with their "
                                          "indentation, enough of them to occur only once in the file"},
                               "after": {"type": "string", "description": "the replacement text"},
                               "explanation": _TEXT})},
    "no_patch_reason": {"type": "string", "description": "if changes is [] for a code, config, infrastructure or permission change: why there is "
                        "no file to edit; otherwise empty"},
    "steps": {"type": "array", "minItems": 1, "maxItems": 6, "items": _TEXT,
              "description": "what the engineer does, in order, including repair of data already damaged"},
    "follow_ups": {"type": "array", "maxItems": 3, "description": "separate later work, e.g. a check that would have caught this",
                   "items": _obj({"action_type": {"type": "string", "enum": list(ACTIONS)}, "description": _TEXT})},
    "risks": {"type": "array", "minItems": 1, "maxItems": 4, "items": _obj({
        "risk": _TEXT, "likelihood": {"type": "string", "enum": ["low", "medium", "high"]}, "mitigation": _TEXT})},
    "impacted_components": {"type": "array", "maxItems": 8, "items": _TEXT, "description": "catalog ids this action affects"},
    "impact": {"type": "string", "description": "what the action changes for those components and their users, and the cost of not acting"},
    "validation": {"type": "array", "minItems": 1, "maxItems": 5, "description": "how to prove it worked, before and after release",
                   "items": _obj({"check": _TEXT, "expected": _TEXT})},
    "rollback": _obj({"how": _TEXT, "when": {"type": "string", "description": "the observation that should trigger the rollback"}}),
    "alternatives": {"type": "array", "maxItems": 3, "items": _obj({"option": _TEXT, "why_not": _TEXT})},
    "urgency": {"type": "string", "enum": ["now", "today", "planned", "none"]},
    "preconditions": {"type": "array", "maxItems": 4, "items": _TEXT,
                      "description": "what the engineer must confirm first; required when confidence in the diagnosis is not high"},
}, optional=("no_patch_reason",))


# ------------------------------------------------------------------ what is allowed
def allowed_actions(diag: dict[str, Any], diagnosis_errors: list[str]) -> tuple[list[str], str]:
    """The actions this diagnosis can support, and why."""
    verdict = (diag.get("detection") or {}).get("verdict")
    level = (diag.get("confidence") or {}).get("level")
    if diagnosis_errors:
        return ["escalate"], "the diagnosis did not pass its evidence check"
    if verdict == "false_alarm":
        return ["wait"], "the alert is a false alarm: nothing needs fixing"
    if verdict != "real_incident":
        return ["wait", "escalate"], "it is not clear that this is a real incident"
    if level not in ("high", "medium"):
        return ["wait", "escalate"], "confidence in the root cause is low"
    return list(ACTIONS), ("the root cause is well supported" if level == "high" else
                           "confidence is medium: list what the engineer must confirm first")


def build_schema(allowed: list[str]) -> dict[str, Any]:
    schema = copy.deepcopy(SCHEMA)
    schema["properties"]["action_type"]["enum"] = allowed
    if not set(allowed) & set(PATCH_ACTIONS):
        schema["properties"]["changes"]["maxItems"] = 0
    return schema


# ------------------------------------------------------------------ edits and diff
class EditError(ValueError):
    pass


def read_repo_file(src: WorldDirSource, path: str) -> str:
    return src.git("show", f"HEAD:{src.valid_path(path)}")


def apply_edits(src: WorldDirSource, changes: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """{path: (current text, edited text)} in memory. Raises EditError with a message the model can act on."""
    out: dict[str, tuple[str, str]] = {}
    for i, c in enumerate(changes):
        path, before, after = str(c.get("path") or ""), str(c.get("before") or "").strip("\n"), str(c.get("after") or "").strip("\n")
        where = f"changes[{i}] ({path})"
        if path not in out:
            try:
                text = read_repo_file(src, path)
            except Exception:  # noqa: BLE001 - missing file, invalid path or no repository
                raise EditError(f"{where}: no such file in the repository at HEAD; use a path from the file list") from None
            out[path] = (text, text)
        current = out[path][1]
        if "[MASKED" in before or "[MASKED" in after:
            raise EditError(f"{where}: do not edit a line that holds a masked value; describe that change in steps")
        if not before.strip():
            raise EditError(f"{where}: before is empty; copy the lines to replace")
        if before == after:
            raise EditError(f"{where}: before and after are the same")
        n = current.count(before)
        if n == 0:
            line = next((x for x in before.splitlines() if x.strip()), "")
            near = difflib.get_close_matches(line, current.splitlines(), n=1, cutoff=0.5)
            raise EditError(f"{where}: before does not occur in the file; copy it exactly, with its indentation."
                            + (f" Closest line: {mask(near[0])[0]!r}" if near else ""))
        if n > 1:
            raise EditError(f"{where}: before occurs {n} times; include neighbouring lines so that it occurs once")
        out[path] = (out[path][0], current.replace(before, after, 1))
    return out


def unified_diff(files: dict[str, tuple[str, str]]) -> str:
    parts = []
    for path, (old, new) in files.items():
        parts += [x if x.endswith("\n") else x + "\n\\ No newline at end of file\n" for x in difflib.unified_diff(
            old.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{path}", f"b/{path}")]
    return "".join(parts)


def _changed_lines(diff: str) -> int:
    return sum(1 for x in diff.splitlines() if x[:1] in "+-" and not x.startswith(("+++", "---")))


def _parse_problem(path: str, old: str, new: str) -> str:
    """Why the edited file no longer parses, or ''. Files that did not parse before are not judged."""
    def problem(text: str) -> str:
        try:
            if path.endswith(".py"):
                ast.parse(text)
            elif path.endswith((".yaml", ".yml")):
                list(yaml.safe_load_all(text))
            elif path.endswith(".json"):
                json.loads(text)
            elif path.endswith((".tf", ".sql")):
                for a, b in ("()", "{}", "[]"):
                    if text.count(a) != text.count(b):
                        return f"unbalanced {a}{b}"
        except (SyntaxError, ValueError, yaml.YAMLError) as e:
            return str(e).splitlines()[0][:160]
        return ""
    return "" if problem(old) else problem(new)


# ------------------------------------------------------------------ safety screens
_DESTRUCTIVE = re.compile("|".join(f"(?:{p})" for p in (
    r"\b(?:bq|gsutil|gcloud|kubectl|terraform|aws|az)\s[^\n;|.]{0,60}\b(?:rm|rb|delete|destroy)\b",
    r"\brm\s+-[a-z]*[rf]", r"\bdrop\s+(?:table|schema|database|view|dataset)\b", r"\btruncate\s+table\b",
    r"\bdelete\s+from\s+[`\w.-]+(?![^;]*\bwhere\b)", r"\bgit\s+push\b[^\n]{0,60}(?:--force|\s-f\b)", r"\bgit\s+reset\s+--hard\b")), re.I)
_TOO_BROAD = re.compile(r"roles/(?:owner|editor)\b|roles/[\w.]+\.admin\b|\ballUsers\b|\ballAuthenticatedUsers\b|0\.0\.0\.0/0")


def _new_matches(rx: re.Pattern[str], old: str, new: str) -> list[str]:
    seen = [m.group(0).lower() for m in rx.finditer(old)]
    out = []
    for m in rx.finditer(new):
        if m.group(0).lower() in seen:
            seen.remove(m.group(0).lower())
        else:
            out.append(m.group(0))
    return out


def prose(r: dict[str, Any]) -> list[tuple[str, str]]:
    """Every free-text field of a recommendation, with its location."""
    rb = r.get("rollback") or {}
    out = [("summary", r.get("summary")), ("rationale", r.get("rationale")), ("impact", r.get("impact")), ("no_patch_reason", r.get("no_patch_reason")),
           ("rollback.how", rb.get("how")), ("rollback.when", rb.get("when"))]
    out += [(f"steps[{i}]", s) for i, s in enumerate(r.get("steps") or [])]
    out += [(f"preconditions[{i}]", s) for i, s in enumerate(r.get("preconditions") or [])]
    for name, keys in (("changes", ("explanation",)), ("follow_ups", ("description",)), ("risks", ("risk", "mitigation")),
                       ("validation", ("check", "expected")), ("alternatives", ("option", "why_not"))):
        out += [(f"{name}[{i}].{k}", x.get(k)) for i, x in enumerate(r.get(name) or []) for k in keys]
    return [(f"recommendation.{w}", str(t)) for w, t in out if t]


# ------------------------------------------------------------------ validator
_PATH = re.compile(r"(?<![\w/.:-])[\w.-]+(?:/[\w.-]+)+\.[A-Za-z]\w{0,7}\b(?![\w/])")


def _missing_paths(old: str, new: str, repo: set[str]) -> list[str]:
    """Repository paths that an edit introduces but that do not exist. Only folders the repository has are considered."""
    top = {p.split("/")[0] for p in repo if "/" in p}
    return sorted({p for p in set(_PATH.findall(new)) - set(_PATH.findall(old)) if p.split("/")[0] in top and p not in repo})


def validate_recommendation(r: dict[str, Any], src: WorldDirSource, store: EvidenceStore, catalog_ids: set[str], allowed: list[str],
                            confidence: str, repairs: list[str]) -> tuple[list[str], str]:
    """Check (and conservatively repair) a recommendation in place. Returns (blocking errors, masked diff)."""
    errors: list[str] = []
    action, changes = r.get("action_type"), r.get("changes") or []
    if action not in allowed:
        errors.append(f"action_type: {action!r} is not allowed here; choose from {allowed}")
    for field in ("summary", "rationale", "impact"):
        if not str(r.get(field) or "").strip():
            errors.append(f"{field}: required")
    for field in ("steps", "risks", "validation"):
        if not r.get(field):
            errors.append(f"{field}: give at least one")
    rb = r.get("rollback") or {}
    if not (str(rb.get("how") or "").strip() and str(rb.get("when") or "").strip()):
        errors.append("rollback: say how to undo the action and what observation should trigger it")
    if confidence == "medium" and action not in ("wait", "escalate") and not r.get("preconditions"):
        errors.append("preconditions: confidence in the diagnosis is medium, so list what the engineer must confirm before acting")
    _check_citations(r.get("citations"), "recommendation.citations", store, errors, repairs=repairs)
    texts = prose(r)
    _check_specifics(texts, store, errors)

    if catalog_ids:
        r["component"] = _fix_component(str(r.get("component") or ""), catalog_ids)
        if r["component"] not in catalog_ids | {"unknown"}:
            errors.append(f"component: {r['component']!r} is not a catalog component id")
        r["impacted_components"] = [_fix_component(c, catalog_ids) for c in r.get("impacted_components") or []]
        if bad := [c for c in r["impacted_components"] if c not in catalog_ids]:
            errors.append(f"impacted_components: not catalog ids: {bad}")

    for where, text in texts:
        if m := _DESTRUCTIVE.search(text):
            errors.append(f"{where}: destructive command {m.group(0)!r} may not be recommended; describe a reversible way "
                          "(rebuild from source, restore, or write to a new table and compare)")
        if m := _TOO_BROAD.search(text):
            if m.group(0).lower() not in store.facts().text:
                errors.append(f"{where}: {m.group(0)!r} is broader access than the fix needs")

    diff = ""
    if changes and action not in PATCH_ACTIONS:
        errors.append(f"changes: {action} must not edit files; use [] or choose the matching change type")
    elif changes:
        try:
            files = apply_edits(src, changes)
        except EditError as e:
            errors.append(str(e))
        else:
            raw = unified_diff(files)
            diff = mask(raw)[0]
            if _changed_lines(raw) > MAX_CHANGED_LINES:
                errors.append(f"changes: {_changed_lines(raw)} changed lines; propose the smallest edit that removes the root cause")
            repo = set(src.git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
            for path, (old, new) in files.items():
                if gone := _missing_paths(old, new, repo):
                    errors.append(f"changes ({path}): refers to files that are not in the repository: {gone}")
                if why := _parse_problem(path, old, new):
                    errors.append(f"changes ({path}): the edited file no longer parses: {why}")
                if found := _new_matches(_DESTRUCTIVE, old, new):
                    errors.append(f"changes ({path}): adds a destructive command: {found[0]!r}")
                if found := _new_matches(_TOO_BROAD, old, new):
                    errors.append(f"changes ({path}): adds access that is too broad: {found[0]!r}")
                if sum(mask(new)[1].values()) > sum(mask(old)[1].values()):
                    errors.append(f"changes ({path}): adds a value that looks like a secret or personal data")
                if set(screen(new)) - set(screen(old)):
                    errors.append(f"changes ({path}): adds text addressed to automated agents")
    elif action in PATCH_ACTIONS and not str(r.get("no_patch_reason") or "").strip():
        errors.append("changes: give the edit, or say in no_patch_reason why no repository file holds this setting")
    return errors, diff


# ------------------------------------------------------------------ what a reviewer must look at
_APPENDS = re.compile(r"\binsert\s+into\s+`?([\w.-]+)|\bWRITE_APPEND\b|\.insert_rows(?:_json)?\(|\bif_exists\s*=\s*['\"]append['\"]", re.I)
_REPLACES = re.compile(r"\bmerge\s+(?:into\s+)?[`\w]|\bdelete\s+from\b|\bon\s+conflict\b", re.I)
_CLOCK = re.compile(r"\bcurrent_(?:timestamp|date|datetime)\b|\bnow\s*\(|\butcnow\b", re.I)
_RERUN = re.compile(r"\bre-?(?:run|trigger|execut|load|process)|\bbackfill|\btrigger\b|\bclear(?:ing)?\b[^.]{0,60}\b(?:task|run)", re.I)


def _grep(src: WorldDirSource, *args: str) -> list[str]:
    try:
        return [p.removeprefix("HEAD:") for p in src.git("grep", "-lI", *args).splitlines()]
    except Exception:  # noqa: BLE001 - there may be no repository
        return []


def _job_name(path: str) -> str:
    """What people call the job in this file: jobs/fx_sync/main.py is fx_sync."""
    p = PurePosixPath(path)
    return p.parent.name if p.stem in ("main", "app", "job", "run", "handler", "index", "__init__") and p.parent.name else p.stem


def appending_jobs(src: WorldDirSource, named_in: str | None = None, limit: int = 8) -> list[str]:
    """Repository files whose job adds rows every time it runs, so that repeating a run is not harmless.
    With `named_in`, only jobs which that text names: by file, by target table, or by a file that uses them (a DAG and its SQL)."""
    out = []
    for path in _grep(src, "-iE", r"insert[[:space:]]+into|WRITE_APPEND|insert_rows|if_exists[[:space:]]*=", "HEAD", "--", "*.sql", "*.py"):
        text = read_repo_file(src, path)
        found = _APPENDS.search(text)
        if named_in is not None and found:
            users = _grep(src, "-F", PurePosixPath(path).name, "HEAD")
            names = {_job_name(p) for p in (path, *users)} | ({found.group(1).split(".")[-1]} if found.group(1) else set())
            if not any(re.search(rf"\b{re.escape(n.replace('_', '-'))}\b", named_in.replace("_", "-")) for n in names):
                continue
        if found and not _REPLACES.search(text):
            out.append(f"{path} adds rows" + (f" to {found.group(1)}" if found.group(1) else "") + " each time it runs"
                       + (", and uses the current time" if _CLOCK.search(text) else ""))
    return out[:limit]


def unfamiliar_arguments(r: dict[str, Any], src: WorldDirSource, store: EvidenceStore) -> list[str]:
    """Keyword arguments an edit starts to pass that appear nowhere in the repository or the evidence: they may not exist."""
    def names(text: str) -> tuple[set[str], set[str]]:
        try:
            nodes = list(ast.walk(ast.parse(text)))
        except SyntaxError:
            return set(), set()
        return ({k.arg for n in nodes if isinstance(n, ast.Call) for k in n.keywords if k.arg},
                {a.arg for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for a in (*n.args.args, *n.args.kwonlyargs)})

    try:
        files = apply_edits(src, r.get("changes") or [])
    except EditError:
        return []
    new = {k for path, (old, text) in files.items() if path.endswith(".py") for k in names(text)[0] - names(old)[0] - names(text)[1]}

    def known(name: str) -> bool:
        if re.search(rf"\b{re.escape(name.lower())}\b", store.facts().text):
            return True
        return bool(_grep(src, "-w", name, "HEAD"))
    return sorted(k for k in new if not known(k))


def reviewer_notes(r: dict[str, Any], src: WorldDirSource, store: EvidenceStore) -> list[str]:
    notes = []
    repeats = " ".join(str(s) for s in r.get("steps") or [] if _RERUN.search(str(s)))
    if repeats and (jobs := appending_jobs(src, repeats)):
        notes.append("The steps repeat a run. Not every job is safe to repeat: " + "; ".join(jobs)
                     + ". Check for rows of the same period before and after.")
    if args := unfamiliar_arguments(r, src, store):
        notes.append("The edit passes arguments that appear nowhere in the repository or the evidence: " + ", ".join(args)
                     + ". Confirm that they exist in the installed version.")
    return notes


def _masked(x: Any) -> Any:
    if isinstance(x, str):
        return mask(x)[0]
    if isinstance(x, list):
        return [_masked(v) for v in x]
    return {k: _masked(v) for k, v in x.items()} if isinstance(x, dict) else x


def fallback(diag: dict[str, Any], allowed: list[str], why: str, owner: str = "") -> dict[str, Any]:
    """A safe recommendation written by code when none from the model may be shown."""
    rc = diag.get("root_cause") or {}
    wait = allowed == ["wait"]
    who = owner or "the owning team"
    return {
        "action_type": "wait" if wait else "escalate",
        "summary": ("No change is needed. Keep watching the alerting metric." if wait else
                    f"Escalate to {who} with this diagnosis. Sentinel has no fix it can stand behind."),
        "rationale": why, "citations": (rc.get("citations") or [])[:1] or (diag.get("detection") or {}).get("citations") or [],
        "component": rc.get("component") or "unknown", "changes": [], "no_patch_reason": "",
        "steps": ["Confirm that the metric stays normal over its next cycle."] if wait else
                 [f"Hand this package to {who}.", "Obtain the missing evidence listed in the diagnosis.",
                  "Send the package back with what you learn, or decide on a fix."],
        "follow_ups": [], "risks": [{"risk": "The condition returns." if wait else "The impact continues until someone acts.",
                                     "likelihood": "low" if wait else "medium", "mitigation": "Reopen the incident if the alert fires again."
                                     if wait else "Escalate now and keep consumers informed."}],
        "impacted_components": [], "impact": "Nothing is changed.",
        "validation": [{"check": "The alerting metric", "expected": "It stays within its threshold."}],
        "rollback": {"how": "Nothing to undo: no change is proposed.", "when": "Not applicable."},
        "alternatives": [], "urgency": "none" if wait else "now", "preconditions": [], "written_by": "runtime fallback",
    }


def finish(r: dict[str, Any], diff: str, errors: list[str], repairs: list[str], attempts: int, src: WorldDirSource, why: str) -> dict[str, Any]:
    """Add what the code knows: the label, the diff, the owner and the check result."""
    owner = next((str(c.get("owner") or "") for c in src.catalog["components"] if c["id"] == r.get("component")), "")
    out = {"label": LABEL, "written_by": "model", **_masked(r), "patch": diff, "owner": owner}
    out["checks"] = {"passed": not errors, "attempts": attempts, "errors": errors, "repairs": repairs, "allowed_because": why}
    return out
