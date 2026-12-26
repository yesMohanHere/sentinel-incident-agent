"""Read-only access to the systems under investigation.

`PlatformSource` is the adapter boundary. `WorldDirSource` reads an incident
bundle: a folder of plain files (the simulated platform, or an export of a real
one). The format is documented in docs/incident_format.md; only alert.json is
required, every other source is optional. A live-GCP adapter would implement the same methods with read-only
API scopes (logging.viewer, monitoring.viewer, bigquery.dataViewer/jobUser,
composer.user, cloudasset.viewer, source repo reader).

Read-only is enforced here, not just requested in a prompt:
  * files are only ever opened for reading;
  * DuckDB is opened with read_only=True, external access disabled and the
    configuration locked, and SQL must pass a statement allow-list;
  * git is invoked only with an allow-list of read-only subcommands and
    validated refs/paths (no option injection);
  * there is no shell, network or write tool exposed to the model at all.
"""

from __future__ import annotations

import atexit
import csv
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml

UTC = timezone.utc


class ReadOnlyViolation(Exception):
    pass


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str | None, now: datetime, default: datetime) -> datetime:
    """Accept ISO-8601 (with Z/offset) or 'now', 'now-90m', 'now-6h', 'now-2d'."""
    if not value:
        return default
    v = value.strip()
    m = re.fullmatch(r"now(?:\s*-\s*(\d+(?:\.\d+)?)\s*([smhd]))?", v)
    if m:
        if not m.group(1):
            return now
        n, unit = float(m.group(1)), m.group(2)
        units = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}
        return now - timedelta(**{units[unit]: n})
    v = v.replace("Z", "+00:00")
    dt = datetime.fromisoformat(v)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def ts(s: str) -> datetime:
    """Parse an ISO-8601 timestamp (Z, offset, fractional seconds or space separator); naive values are UTC."""
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        dt = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(UTC)


REQ = object()  # marker: field is required

# Fields every record of a source must have (missing optional fields are filled with these defaults).
# Keys marked REQ are required for a record to be usable; see docs/incident_format.md.
RECORD_FIELDS: dict[str, dict[str, Any]] = {
    "alerts.jsonl": {"alert_id": REQ, "fired_at": REQ, "resource": "unknown", "policy": "", "description": "", "source": ""},
    "logs.jsonl": {"ts": REQ, "severity": "INFO", "component": "unknown", "message": REQ, "labels": {}},
    "runs.jsonl": {"dag_id": REQ, "task_id": "", "run_id": "", "state": REQ, "start": REQ, "end": None, "try_number": 1},
    "jobs.jsonl": {"job_id": REQ, "created": REQ, "job_type": "QUERY", "principal": "", "state": "DONE", "destination": None},
    "changes.jsonl": {"ts": REQ, "kind": "change", "component": "unknown", "actor": "unknown", "summary": REQ, "details": {}},
    "service_health.jsonl": {"start": REQ, "end": None, "service": REQ, "provider": "", "region": "", "status": "", "title": "",
                             "updates": []},
    "tickets.jsonl": {"id": REQ, "type": "ticket", "created": "", "status": "", "title": REQ, "body": "", "components": []},
    "storage.jsonl": {"bucket": REQ, "name": REQ, "created": "", "size_bytes": 0, "preview_first_lines": []},
    "schema_history.jsonl": {"ts": REQ, "table": REQ, "change": REQ, "column": "", "actor": "unknown"},
}
TIME_FIELDS = {"alerts.jsonl": "fired_at", "logs.jsonl": "ts", "runs.jsonl": "start", "jobs.jsonl": "created", "changes.jsonl": "ts",
               "service_health.jsonl": "start", "schema_history.jsonl": "ts"}


_SQL_ALLOWED_START = re.compile(r"^\s*(select|with|describe|show|summarize|explain|from)\b", re.I)
_SQL_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|create|drop|alter|truncate|attach|detach|copy|export|import|install|load|pragma|set|reset|call|"
    r"checkpoint|vacuum|grant|revoke|use|begin|commit|rollback)\b|read_(csv|json|parquet|text|blob)|glob\s*\(|getenv\s*\(",
    re.I,
)
_GIT_REF = re.compile(r"^((HEAD|main|master)([~^]\d{0,3})?|[0-9a-fA-F]{4,40})$")
_GIT_PATH = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9_./ -]{1,200}$")


def _strip_sql_literals(sql: str) -> str:
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)


def check_sql_read_only(sql: str) -> None:
    body = _strip_sql_literals(sql).strip().rstrip(";")
    if ";" in body:
        raise ReadOnlyViolation("only a single statement is allowed")
    if not _SQL_ALLOWED_START.match(body):
        raise ReadOnlyViolation("only SELECT / WITH / DESCRIBE / SHOW / SUMMARIZE / EXPLAIN statements are allowed")
    m = _SQL_FORBIDDEN.search(body)
    if m:
        raise ReadOnlyViolation(f"forbidden keyword in read-only investigation: {m.group(0)!r}")


class WorldDirSource:
    """Read-only adapter over a world directory."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        if not (self.root / "alert.json").exists():
            raise FileNotFoundError(f"{self.root} is not an incident bundle (alert.json missing; see docs/incident_format.md)")
        self.manifest = self._json("manifest.json") if (self.root / "manifest.json").exists() else {}
        win = self.manifest.get("observation_window") or {}
        if win.get("end"):
            self.now = ts(win["end"])
        else:  # no manifest: the investigation clock is the newest timestamp in the bundle (or the alert time)
            times = self._all_times()
            self.now = max(times) if times else datetime.now(UTC)
        if win.get("start"):
            self.window_start = ts(win["start"])
        else:
            times = self._all_times()
            self.window_start = min(times) if times else self.now - timedelta(days=3)
        self.manifest.setdefault("platform", self.catalog.get("platform") or "(platform name not given)")

    def _all_times(self) -> list[datetime]:
        out = []
        for name, field in TIME_FIELDS.items():
            for r in self._records(name):
                try:
                    out.append(ts(r[field]))
                except (TypeError, ValueError):
                    pass
        out += [t for series in self.metrics.values() for t, _ in series]
        if self.alert.get("fired_at"):
            out.append(ts(self.alert["fired_at"]))
        return out

    # ----------------------------------------------------------- raw readers
    def _json(self, name: str) -> Any:
        with open(self.root / name, "r") as f:
            return json.load(f)

    def _jsonl(self, name: str) -> list[dict]:
        p = self.root / name
        if not p.exists():
            return []
        with open(p, "r") as f:
            return [json.loads(line) for line in f if line.strip()]

    def _records(self, name: str) -> list[dict]:
        """Records of one JSONL source with optional fields defaulted and unusable records (missing required
        fields or bad timestamps) dropped. `validate_bundle` reports what was dropped."""
        if name in self._rec_cache:
            return self._rec_cache[name]
        fields, tf, out = RECORD_FIELDS.get(name, {}), TIME_FIELDS.get(name), []
        for r in self._jsonl(name):
            if not isinstance(r, dict) or any(r.get(k) in (None, "") for k, d in fields.items() if d is REQ):
                continue
            for k, d in fields.items():
                if k not in r:
                    r[k] = d.copy() if isinstance(d, (dict, list)) else d
            if tf:
                try:
                    r[tf] = _iso(ts(r[tf]))
                except (TypeError, ValueError):
                    continue
            out.append(r)
        if tf:
            out.sort(key=lambda r: r[tf])
        self._rec_cache[name] = out
        return out

    @cached_property
    def _rec_cache(self) -> dict[str, list[dict]]:
        return {}

    @cached_property
    def _alert_file(self) -> list[dict]:
        """alert.json holds one alert, or a list of them (optionally under "alerts") when several fired."""
        raw = self._json("alert.json")
        if isinstance(raw, dict) and isinstance(raw.get("alerts"), list):
            raw = raw["alerts"]
        if isinstance(raw, dict):
            return [raw]
        return [a for a in raw if isinstance(a, dict)] if isinstance(raw, list) else []

    @cached_property
    def alert(self) -> dict:
        """The signal that starts the investigation: the only alert in alert.json, or the earliest."""
        def fired(a: dict) -> datetime:
            try:
                return ts(a["fired_at"])
            except (KeyError, TypeError, ValueError):
                return datetime.max.replace(tzinfo=UTC)
        return min(self._alert_file, key=fired, default={})

    @cached_property
    def other_alerts(self) -> list[dict]:
        """Alerts besides the primary one, from alerts.jsonl and alert.json, oldest first."""
        out: dict[str, dict] = {}
        for a in [*self._alert_file, *self._records("alerts.jsonl")]:
            aid = str(a.get("alert_id") or "")
            if a is self.alert or not aid or aid == str(self.alert.get("alert_id")):
                continue
            try:
                out.setdefault(aid, {**a, "fired_at": _iso(ts(a["fired_at"]))})
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(out.values(), key=lambda a: a["fired_at"])

    @cached_property
    def catalog(self) -> dict:
        p = self.root / "catalog.yaml"
        cat: dict = {}
        if p.exists():
            with open(p, "r") as f:
                cat = yaml.safe_load(f) or {}
        comps = []
        for c in cat.get("components") or []:
            if isinstance(c, dict) and c.get("id"):
                c = {"type": "component", "tier": "?", "owner": "unknown", "description": "", "upstream": [], **c}
                comps.append(c)
        cat["components"] = comps
        return cat

    @cached_property
    def logs(self) -> list[dict]:
        return self._records("logs.jsonl")

    @cached_property
    def runs(self) -> list[dict]:
        return self._records("runs.jsonl")

    @cached_property
    def jobs(self) -> list[dict]:
        return self._records("jobs.jsonl")

    @cached_property
    def changes(self) -> list[dict]:
        return self._records("changes.jsonl")

    @cached_property
    def health(self) -> list[dict]:
        return self._records("service_health.jsonl")

    @cached_property
    def tickets(self) -> list[dict]:
        return self._records("tickets.jsonl")

    @cached_property
    def objects(self) -> list[dict]:
        return self._records("storage.jsonl")

    @cached_property
    def schema_history(self) -> list[dict]:
        return self._records("schema_history.jsonl")

    @cached_property
    def metrics(self) -> dict[tuple[str, str], list[tuple[datetime, float]]]:
        out: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        p = self.root / "metrics.csv"
        if not p.exists():
            return out
        with open(p, "r", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    out.setdefault((row["metric"], row["resource"]), []).append((ts(row["ts"]), float(row["value"])))
                except (KeyError, TypeError, ValueError):
                    continue
        for series in out.values():
            series.sort()
        return out

    # ------------------------------------------------------------- warehouse
    @cached_property
    def _duck(self):
        """warehouse.duckdb (opened read-only), or warehouse/<dataset>.<table>.csv|parquet files loaded into an
        in-memory database (the source files are only read). External access is then disabled and the
        configuration locked, so model-written SQL cannot read files, reach the network or change settings."""
        import duckdb

        db = self.root / "warehouse.duckdb"
        if db.exists():
            return duckdb.connect(str(db), read_only=True,
                                  config={"enable_external_access": False, "lock_configuration": True})
        files = sorted(f for f in (self.root / "warehouse").glob("*") if f.suffix in (".csv", ".parquet")) \
            if (self.root / "warehouse").is_dir() else []
        if not files:
            raise ValueError("this incident bundle has no warehouse data (no warehouse.duckdb or warehouse/ folder)")
        con = duckdb.connect(":memory:", config={"TimeZone": "UTC"})  # global default, so cursors inherit it
        for f in files:
            parts = f.stem.split(".")
            if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z_]\w*", x) for x in parts):
                continue  # file names must be <dataset>.<table>.csv
            reader = "read_parquet" if f.suffix == ".parquet" else "read_csv_auto"
            con.execute(f'CREATE SCHEMA IF NOT EXISTS "{parts[0]}"')
            con.execute(f'CREATE TABLE "{parts[0]}"."{parts[1]}" AS SELECT * FROM {reader}(?)', [str(f)])
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        return con

    def normalize_table_refs(self, text: str) -> str:
        """Accept BigQuery-style names: `project.dataset.table` / project.dataset.table -> dataset.table."""
        project = re.escape(str(self.catalog.get("gcp_project", "")) or "\x00")
        text = re.sub(r"`(?:" + project + r"\.)?([A-Za-z_]\w*\.[A-Za-z_]\w*)`", r"\1", text)
        return re.sub(r"\b" + project + r"[.:]([A-Za-z_]\w*\.[A-Za-z_]\w*)", r"\1", text)

    def sql(self, query: str, max_rows: int = 100) -> tuple[list[str], list[tuple], bool]:
        query = self.normalize_table_refs(query)
        check_sql_read_only(query)
        cur = self._duck.cursor()
        try:
            res = cur.execute(query)
            cols = [d[0] for d in res.description] if res.description else []
            rows = res.fetchmany(max_rows + 1)
        finally:
            cur.close()
        return cols, rows[:max_rows], len(rows) > max_rows

    def warehouse_columns(self) -> set[str]:
        """Lower-case names of every column in the warehouse."""
        _, rows, _ = self.sql("SELECT DISTINCT lower(column_name) FROM information_schema.columns", max_rows=5000)
        return {r[0] for r in rows}

    # ------------------------------------------------------------------- git
    @cached_property
    def repo_dir(self) -> Path:
        """The platform repository: manifest 'repo_path' (a local clone, never modified), repo/ (a git checkout), or
        repo.bundle (a `git bundle` file, unpacked into a private temporary clone)."""
        if self.manifest.get("repo_path"):
            p = (self.root / self.manifest["repo_path"]).resolve()
            if (p / ".git").exists() or (p / "HEAD").exists():
                return p
            raise ValueError(f"manifest repo_path {p} is not a git repository")
        if (self.root / "repo" / ".git").exists():
            return self.root / "repo"
        bundle = self.root / "repo.bundle"
        if bundle.exists():
            tmp = Path(tempfile.mkdtemp(prefix="sentinel-repo-"))
            atexit.register(shutil.rmtree, tmp, True)
            subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(bundle), str(tmp / "repo")], check=True,
                           capture_output=True, timeout=60, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(tmp),
                                                                 "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
            clone = tmp / "repo"
            # a bundle made from one branch (`git bundle create f main`) has no HEAD: point the private clone at a branch it does have
            git = ["git", "-C", str(clone)]
            if subprocess.run([*git, "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, timeout=20).returncode:
                refs = subprocess.run([*git, "for-each-ref", "--format=%(refname)", "refs/remotes/origin"], capture_output=True, text=True,
                                      timeout=20).stdout.split()
                if refs:
                    best = next((r for n in ("main", "master") for r in refs if r.endswith("/" + n)), refs[0])
                    subprocess.run([*git, "update-ref", "HEAD", best], check=True, capture_output=True, timeout=20)
            return clone
        raise ValueError("this incident bundle has no code repository (no repo/, repo.bundle or manifest repo_path)")

    def git(self, *args: str) -> str:
        allowed = {"log", "show", "grep", "ls-tree"}
        if not args or args[0] not in allowed:
            raise ReadOnlyViolation(f"git subcommand not allowed: {args[:1]}")
        cmd = ["git", "--no-pager", "-c", "core.pager=cat", "-c", "color.ui=never", "-C", str(self.repo_dir), *args]
        env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "PATH": "/usr/bin:/bin:/usr/local/bin",
               "GIT_TERMINAL_PROMPT": "0", "HOME": "/nonexistent"}
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20, env=env)
        if p.returncode not in (0, 1):  # grep returns 1 for "no match"
            raise ValueError(p.stderr.strip()[:500] or f"git exited {p.returncode}")
        return p.stdout

    @staticmethod
    def valid_ref(ref: str) -> str:
        if not _GIT_REF.match(ref or ""):
            raise ValueError("ref must be HEAD, HEAD~N, main or a commit hash")
        return ref

    @staticmethod
    def valid_path(path: str) -> str:
        if not _GIT_PATH.match(path or ""):
            raise ValueError("invalid repository path")
        return path


# ------------------------------------------------------------------ bundle check
def validate_bundle(root: str | Path) -> tuple[list[tuple[str, str]], WorldDirSource | None]:
    """Check an incident bundle before investigating it. Returns ([(level, message)], source).
    level is OK, WARN (a source is missing or partly unusable; the agent will report it as missing evidence) or ERROR."""
    root = Path(root)
    out: list[tuple[str, str]] = []
    if not root.is_dir():
        return [("ERROR", f"{root} is not a directory")], None
    try:
        src = WorldDirSource(root)
        alert = src.alert
    except Exception as e:  # noqa: BLE001
        return [("ERROR", f"cannot load bundle: {type(e).__name__}: {e}")], None
    if not isinstance(alert, dict) or not alert:
        out.append(("ERROR", "alert.json must be a non-empty JSON object"))
    else:
        missing = [k for k in ("fired_at", "resource", "description") if not alert.get(k)]
        out.append(("WARN" if missing else "OK", "alert.json" + (f": recommended fields missing: {missing}" if missing else "")))
        if alert.get("fired_at"):
            try:
                ts(alert["fired_at"])
            except (TypeError, ValueError):
                out.append(("ERROR", f"alert.json fired_at is not an ISO-8601 time: {alert['fired_at']!r}"))
    out.append(("OK" if src.manifest.get("observation_window") else "WARN",
                f"investigation clock {_iso(src.now)}, telemetry from {_iso(src.window_start)}"
                + ("" if src.manifest.get("observation_window") else " (derived from the data: no manifest.json observation_window)")))
    comps = src.catalog["components"]
    out.append(("OK" if comps else "WARN", f"catalog.yaml: {len(comps)} components" if comps else
                "catalog.yaml missing or empty: no topology / blast radius; component names will not be checked"))
    if comps and alert.get("resource") and alert["resource"] not in {c["id"] for c in comps}:
        out.append(("WARN", f"alert resource {alert['resource']!r} is not a catalog component id"))
    for name, fields in RECORD_FIELDS.items():
        raw = src._jsonl(name) if (root / name).exists() else None
        if raw is None:
            out.append(("WARN", f"{name}: not provided"))
            continue
        kept = len(src._records(name))
        req = [k for k, d in fields.items() if d is REQ]
        level = "OK" if kept == len(raw) else ("ERROR" if kept == 0 and raw else "WARN")
        out.append((level, f"{name}: {kept}/{len(raw)} records usable" +
                    ("" if kept == len(raw) else f" (records need fields {req} and ISO-8601 times)")))
    n = sum(len(v) for v in src.metrics.values())
    out.append(("OK" if n else "WARN", f"metrics.csv: {len(src.metrics)} series, {n} points" if n else
                "metrics.csv: not provided (columns: ts,metric,resource,value)"))
    if alert.get("metric") and alert.get("resource") and n and (alert["metric"], alert["resource"]) not in src.metrics:
        out.append(("WARN", "the alert's metric/resource pair has no series in metrics.csv"))
    try:
        _, rows, _ = src.sql("SELECT table_schema || '.' || table_name FROM information_schema.tables "
                             "WHERE table_schema NOT IN ('information_schema', 'pg_catalog') ORDER BY 1", max_rows=100)
        out.append(("OK", f"warehouse: {len(rows)} tables: {', '.join(r[0] for r in rows[:12])}{' ...' if len(rows) > 12 else ''}"))
    except Exception as e:  # noqa: BLE001
        out.append(("WARN", f"warehouse: {e}"))
    try:
        n_commits = len(src.git("log", "--format=%H").split())
        out.append(("OK", f"repository: {n_commits} commits ({src.repo_dir})"))
    except Exception as e:  # noqa: BLE001
        out.append(("WARN", f"repository: {e}"))
    return out, src
