"""In-memory model of a simulated data-platform "world" and its on-disk format.

A world is a directory of plain files that an investigator (human or agent) can
read. It deliberately mirrors the telemetry a real GCP data platform exposes:

    world/
      manifest.json         platform name, observation window (no ground truth)
      alert.json            the abnormal signal that started the investigation
      alerts.jsonl          other alerts that fired around the same time
      catalog.yaml          components, owners, tiers, SLAs, dependencies
      logs.jsonl            Cloud Logging-style entries
      metrics.csv           ts,metric,resource,value (Cloud Monitoring-style)
      runs.jsonl            orchestrator (Composer/Airflow) task runs
      jobs.jsonl            BigQuery job history
      changes.jsonl         audit trail: deploys, terraform applies, IAM, secrets, config
      service_health.jsonl  GCP / vendor status-page incidents
      tickets.jsonl         past incidents, runbooks, change & maintenance tickets
      storage.jsonl         GCS object listing with content previews
      schema_history.jsonl  warehouse DDL / schema changes
      warehouse.duckdb      the data warehouse (datasets as DuckDB schemas)
      repo/                 git repository of the platform's code and config

Ground truth for generated scenarios is written OUTSIDE the world directory so
an agent pointed at the world can never read it.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

UTC = timezone.utc


def iso(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


@dataclass
class Commit:
    ts: datetime
    author: str
    message: str
    files: dict[str, str | None]  # path -> new content (None = delete)


@dataclass
class Table:
    schema: list[tuple[str, str]]  # (column, duckdb type)
    rows: list[tuple] = field(default_factory=list)


@dataclass
class World:
    platform: str
    t_start: datetime
    t_end: datetime
    alert: dict[str, Any] = field(default_factory=dict)
    other_alerts: list[dict] = field(default_factory=list)
    catalog: dict[str, Any] = field(default_factory=dict)
    logs: list[dict] = field(default_factory=list)
    metrics: dict[tuple[str, str], list[tuple[datetime, float]]] = field(default_factory=dict)
    runs: list[dict] = field(default_factory=list)
    jobs: list[dict] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)
    health: list[dict] = field(default_factory=list)
    tickets: list[dict] = field(default_factory=list)
    objects: list[dict] = field(default_factory=list)
    schema_history: list[dict] = field(default_factory=list)
    tables: dict[str, Table] = field(default_factory=dict)
    commits: list[Commit] = field(default_factory=list)

    # ------------------------------------------------------------------ helpers
    def log(self, ts: datetime, severity: str, component: str, message: str, **labels: Any) -> None:
        self.logs.append(
            {
                "ts": iso(ts),
                "severity": severity,
                "component": component,
                "message": message,
                "labels": labels,
            }
        )

    def series(self, metric: str, resource: str) -> list[tuple[datetime, float]]:
        return self.metrics.setdefault((metric, resource), [])

    def set_metric(self, metric: str, resource: str, points: list[tuple[datetime, float]]) -> None:
        self.metrics[(metric, resource)] = points

    def change(self, ts: datetime, kind: str, component: str, actor: str, summary: str, **details: Any) -> None:
        self.changes.append(
            {"ts": iso(ts), "kind": kind, "component": component, "actor": actor, "summary": summary, "details": details}
        )

    def repo_file(self, path: str) -> str | None:
        """Latest committed content of a repo file."""
        content: str | None = None
        for c in sorted(self.commits, key=lambda c: c.ts):
            if path in c.files:
                content = c.files[path]
        return content

    # ------------------------------------------------------------------- output
    def save(self, out: Path) -> None:
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        (out / "manifest.json").write_text(
            json.dumps(
                {
                    "platform": self.platform,
                    "observation_window": {"start": iso(self.t_start), "end": iso(self.t_end)},
                    "format_version": 1,
                },
                indent=2,
            )
        )
        (out / "alert.json").write_text(json.dumps(self.alert, indent=2))
        _jsonl(out / "alerts.jsonl", self.other_alerts)
        (out / "catalog.yaml").write_text(yaml.safe_dump(self.catalog, sort_keys=False))
        _jsonl(out / "logs.jsonl", sorted(self.logs, key=lambda r: r["ts"]))
        _jsonl(out / "runs.jsonl", sorted(self.runs, key=lambda r: r["start"]))
        _jsonl(out / "jobs.jsonl", sorted(self.jobs, key=lambda r: r["created"]))
        self._save_repo(out / "repo")
        _jsonl(out / "changes.jsonl", sorted(self._link_commits(out / "repo"), key=lambda r: r["ts"]))
        _jsonl(out / "service_health.jsonl", sorted(self.health, key=lambda r: r["start"]))
        _jsonl(out / "tickets.jsonl", sorted(self.tickets, key=lambda r: r["created"]))
        _jsonl(out / "storage.jsonl", sorted(self.objects, key=lambda r: (r["bucket"], r["name"])))
        _jsonl(out / "schema_history.jsonl", sorted(self.schema_history, key=lambda r: r["ts"]))
        with open(out / "metrics.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ts", "metric", "resource", "value"])
            for (metric, resource), pts in sorted(self.metrics.items()):
                for ts, v in sorted(pts):
                    w.writerow([iso(ts), metric, resource, round(v, 3)])
        self._save_warehouse(out / "warehouse.duckdb")

    def _link_commits(self, repo: Path) -> list[dict]:
        """Like a real CI/CD audit trail, merge events carry the merged commit's SHA."""
        log = subprocess.run(["git", "-C", str(repo), "log", "--format=%H%x1f%s"], capture_output=True, text=True, check=True).stdout
        by_subject: dict[str, str] = {}
        for line in log.splitlines():
            sha, subj = line.split("\x1f", 1)
            by_subject.setdefault(subj.strip(), sha)
        out = []
        for c in self.changes:
            if c.get("kind") == "commit_merged":
                subj = str(c.get("summary") or c.get("message") or "").strip()
                sha = by_subject.get(subj)
                if sha:
                    c = {**c, "details": {**(c.get("details") or {}), "commit": sha[:12]}}
            out.append(c)
        return out

    def _save_warehouse(self, path: Path) -> None:
        import tempfile

        import duckdb

        con = duckdb.connect(str(path))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for name, table in self.tables.items():
                    schema, tname = name.split(".")
                    con.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                    cols = ", ".join(f'"{c}" {t}' for c, t in table.schema)
                    con.execute(f'CREATE TABLE "{schema}"."{tname}" ({cols})')
                    if not table.rows:
                        continue
                    fp = Path(tmp) / f"{name}.csv"
                    with open(fp, "w", newline="") as f:
                        w = csv.writer(f)
                        for row in table.rows:
                            w.writerow(["\\N" if v is None else v for v in row])
                    types = ", ".join(f"'{c}': '{t}'" for c, t in table.schema)
                    con.execute(f'INSERT INTO "{schema}"."{tname}" SELECT * FROM read_csv(?, header=false, nullstr=\'\\N\', '
                                f'columns={{{types}}})', [str(fp)])
        finally:
            con.close()

    def _save_repo(self, path: Path) -> None:
        path.mkdir()
        env = dict(os.environ)
        env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"})

        def git(*args: str, extra: dict[str, str] | None = None) -> None:
            e = dict(env)
            if extra:
                e.update(extra)
            subprocess.run(["git", "-C", str(path), *args], check=True, env=e, capture_output=True)

        git("init", "-q", "-b", "main")
        for c in sorted(self.commits, key=lambda c: c.ts):
            for rel, content in c.files.items():
                fp = path / rel
                if content is None:
                    if fp.exists():
                        fp.unlink()
                else:
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    fp.write_text(content)
            git("add", "-A")
            name, _, email = c.author.partition(" <")
            date = iso(c.ts)
            git(
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                c.message,
                extra={
                    "GIT_AUTHOR_NAME": name,
                    "GIT_AUTHOR_EMAIL": email.rstrip(">") or "dev@example.com",
                    "GIT_COMMITTER_NAME": name,
                    "GIT_COMMITTER_EMAIL": email.rstrip(">") or "dev@example.com",
                    "GIT_AUTHOR_DATE": date,
                    "GIT_COMMITTER_DATE": date,
                },
            )


def _jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)
