"""Read-only access to the systems under investigation.

`PlatformSource` is the adapter boundary. `WorldDirSource` reads a world
directory (the simulated platform, or an export of a real one in the same
format). A live-GCP adapter would implement the same methods with read-only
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

import csv
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml

UTC = timezone.utc


class ReadOnlyViolation(Exception):
    pass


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
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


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
        if not (self.root / "manifest.json").exists():
            raise FileNotFoundError(f"{self.root} is not a world directory (manifest.json missing)")
        self.manifest = self._json("manifest.json")
        self.now = ts(self.manifest["observation_window"]["end"])
        self.window_start = ts(self.manifest["observation_window"]["start"])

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

    @cached_property
    def alert(self) -> dict:
        return self._json("alert.json")

    @cached_property
    def catalog(self) -> dict:
        with open(self.root / "catalog.yaml", "r") as f:
            return yaml.safe_load(f)

    @cached_property
    def logs(self) -> list[dict]:
        return self._jsonl("logs.jsonl")

    @cached_property
    def runs(self) -> list[dict]:
        return self._jsonl("runs.jsonl")

    @cached_property
    def jobs(self) -> list[dict]:
        return self._jsonl("jobs.jsonl")

    @cached_property
    def changes(self) -> list[dict]:
        return self._jsonl("changes.jsonl")

    @cached_property
    def health(self) -> list[dict]:
        return self._jsonl("service_health.jsonl")

    @cached_property
    def tickets(self) -> list[dict]:
        return self._jsonl("tickets.jsonl")

    @cached_property
    def objects(self) -> list[dict]:
        return self._jsonl("storage.jsonl")

    @cached_property
    def schema_history(self) -> list[dict]:
        return self._jsonl("schema_history.jsonl")

    @cached_property
    def metrics(self) -> dict[tuple[str, str], list[tuple[datetime, float]]]:
        out: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        with open(self.root / "metrics.csv", "r", newline="") as f:
            for row in csv.DictReader(f):
                out.setdefault((row["metric"], row["resource"]), []).append((ts(row["ts"]), float(row["value"])))
        return out

    # ------------------------------------------------------------- warehouse
    @cached_property
    def _duck(self):
        import duckdb

        return duckdb.connect(
            str(self.root / "warehouse.duckdb"),
            read_only=True,
            config={"enable_external_access": False, "lock_configuration": True},
        )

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

    # ------------------------------------------------------------------- git
    def git(self, *args: str) -> str:
        allowed = {"log", "show", "grep", "ls-tree"}
        if not args or args[0] not in allowed:
            raise ReadOnlyViolation(f"git subcommand not allowed: {args[:1]}")
        cmd = ["git", "--no-pager", "-c", "core.pager=cat", "-c", "color.ui=never", "-C", str(self.root / "repo"), *args]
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
