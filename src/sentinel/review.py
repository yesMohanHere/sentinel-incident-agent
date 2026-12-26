"""Local review page: list the packages, read one, and approve, reject or send it back.

Standard library only, bound to this machine. It changes nothing but the package's own gate record, and a package that is
sent back starts a new read-only investigation. Requests from other sites are refused (Host and Origin checks, form token).
"""

from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import gate
from .evidence import EvidenceStore
from .html import CSP, e, page, render_html
from .report import ACTION, STATUS

MAX_BODY = 20_000


class ReviewApp:
    """Packages below `root`; `resume(run_dir, request, out_dir)` investigates again when one is sent back."""

    def __init__(self, root: str | Path, resume: Callable[[Path, str, Path], Any] | None = None):
        self.root, self.resume, self.token = Path(root), resume, secrets.token_urlsafe(24)
        self.jobs: dict[str, dict[str, str]] = {}  # new run name -> {"from", "error"}
        self._lock = threading.Lock()

    def runs(self) -> dict[str, Path]:
        """Name -> directory. Requests are looked up here, so a request can never name another path."""
        found = [self.root] if (self.root / gate.PACKAGE).exists() else [p.parent for p in self.root.rglob(gate.PACKAGE)]
        found.sort(key=lambda p: (p / gate.PACKAGE).stat().st_mtime, reverse=True)
        return {str(p.relative_to(self.root)) if p != self.root else p.name: p for p in found}

    # ------------------------------------------------------------ pages
    def index(self) -> str:
        rows = []
        for name, path in self.runs().items():
            try:
                p = gate.load(path)
                s, status = p["summary"], p["gate"]["status"]
            except (gate.GateError, KeyError, ValueError):
                continue
            rows.append(f'<tr><td><a href="/p/{quote(name, safe="")}">{e(p["incident"].get("policy") or name)}</a><div class="soft small">{e(name)}</div></td>'
                        f'<td>{e(STATUS.get(status, status).capitalize())}</td><td>{e(s.get("severity"))}</td>'
                        f'<td>{e(ACTION.get(s.get("action_type"), ""))}</td><td>{e((s.get("confidence") or {}).get("level"))}</td></tr>')
        running = [f'<p>Investigating again: <a href="/p/{quote(n, safe="")}">{e(n)}</a></p>' for n, j in self.jobs.items() if not j.get("error") and not j.get("done")]
        table = ('<div class="scroll"><table><tr><th>Incident</th><th>Decision</th><th>Severity</th><th>Recommendation</th><th>Confidence</th></tr>'
                 + "".join(rows) + "</table></div>") if rows else "<p>No packages yet. Run <code>sentinel investigate &lt;bundle&gt;</code> first.</p>"
        return page("Sentinel: packages to review", "<h1>Packages to review</h1><p class='soft'>Approving a package lets an engineer make the change. "
                    "Sentinel never applies one.</p>" + "".join(running) + table, refresh=10 if running else 0)

    def show(self, name: str, error: str = "", typed: dict[str, str] | None = None) -> str | None:
        nav = '<p class="small"><a href="/">All packages</a></p>'
        path = self.runs().get(name)
        if path is None:
            job = self.jobs.get(name)
            if job is None:
                return None
            if job.get("error"):
                return page("Investigation failed", f'{nav}<h1>The new investigation failed</h1><div class="error">{e(job["error"])}</div>'
                            f'<p>The earlier package is kept. Start it again with <code>sentinel resume {e(self.root / job["from"])}</code>.</p>')
            return page("Investigating again", f"{nav}<h1>Investigating again</h1><p>Sentinel is following up on the request, starting from the evidence it already has. "
                        "This page opens the new revision when it is ready.</p>", refresh=4)
        package = gate.load(path)
        store = EvidenceStore.from_list(json.loads((path / "evidence.json").read_text()))
        usage = json.loads((path / "usage.json").read_text())
        form = self._form(name, package, error, typed or {}) if package["gate"]["status"] == gate.PENDING else ""
        if nxt := next((n for n, j in self.jobs.items() if j["from"] == name), None):
            nav = f'<p class="small"><a href="/">All packages</a> · <a href="/p/{quote(nxt, safe="")}">Newer revision</a></p>'
        return render_html(package, store, usage, form, nav)

    def _form(self, name: str, package: dict[str, Any], error: str, typed: dict[str, str]) -> str:
        return (f'<form class="box" method="post" action="/p/{quote(name, safe="")}"><h2>Your decision</h2>' + (f'<div class="error" role="alert">{e(error)}</div>' if error else "")
                + f'<input type="hidden" name="token" value="{self.token}"><input type="hidden" name="seen" value="{gate.content_hash(package)}">'
                f'<div class="formgrid"><div><label for="by">Your name</label><input type="text" id="by" name="reviewer" required maxlength="120" value="{e(typed.get("reviewer"))}"></div>'
                f'<div><label for="note">Reason or request (needed to reject or send back)</label><textarea id="note" name="note" rows="2" maxlength="4000">{e(typed.get("note"))}</textarea></div></div>'
                '<div class="buttons"><button class="go" name="decision" value="approve">Approve</button><button name="decision" value="reject">Reject</button>'
                '<button name="decision" value="investigate">Send back for investigation</button></div></form>')

    # ---------------------------------------------------------- decisions
    def decide(self, name: str, form: dict[str, str]) -> str:
        """Record the decision and return where to go next. Raises GateError with a message for the reviewer."""
        path = self.runs().get(name)
        if path is None:
            raise gate.GateError("no such package")
        with self._lock:
            package = gate.decide(path, form.get("decision", ""), form.get("reviewer", ""), form.get("note", ""), form.get("seen") or None)
            if form.get("decision") != "investigate" or self.resume is None:
                return name
            out = gate.next_revision_dir(path)
            new = str(out.relative_to(self.root)) if out.is_relative_to(self.root) else out.name
            self.jobs[new] = {"from": name}
            request = package["gate"]["decision"]["note"]
        threading.Thread(target=self._investigate, args=(path, request, out, new), daemon=True).start()
        return new

    def _investigate(self, path: Path, request: str, out: Path, new: str) -> None:
        try:
            assert self.resume is not None
            self.resume(path, request, out)
            self.jobs[new]["done"] = "yes"
        except Exception as err:  # noqa: BLE001 - shown to the reviewer
            self.jobs[new]["error"] = f"{type(err).__name__}: {err}"


def make_server(app: ReviewApp, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, location: str = "") -> None:
            data = body.encode()
            self.send_response(code)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("Content-Security-Policy", CSP + "; frame-ancestors 'none'"), ("X-Content-Type-Options", "nosniff"),
                         ("Referrer-Policy", "same-origin")):
                self.send_header(k, v)
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(data)

        def _ours(self) -> bool:
            """The request was addressed to this server by name (blocks DNS rebinding)."""
            return self.headers.get("Host", "") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def _name(self) -> str | None:
            path = urlsplit(self.path).path
            return unquote(path[3:]) if path.startswith("/p/") else None

        def do_GET(self) -> None:  # noqa: N802
            if not self._ours():
                return self._send(403, page("Refused", "<h1>Refused</h1>"))
            name = self._name()
            body = app.index() if urlsplit(self.path).path == "/" else app.show(name) if name else None
            self._send(200 if body else 404, body or page("Not found", '<h1>No such package</h1><p><a href="/">All packages</a></p>'))

        def do_POST(self) -> None:  # noqa: N802
            size, name = int(self.headers.get("Content-Length") or 0), self._name()
            origin = self.headers.get("Origin")
            if not self._ours() or not name or not 0 < size <= MAX_BODY or (origin and origin != f"http://{self.headers.get('Host')}"):
                return self._send(403, page("Refused", "<h1>Refused</h1>"))
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(size).decode("utf-8", "replace")).items()}
            if not secrets.compare_digest(form.get("token", "").encode(), app.token.encode()):
                return self._send(403, page("Refused", "<h1>This form is out of date</h1><p>Go back, reload the page and decide again.</p>"))
            try:
                nxt = app.decide(name, form)
            except gate.GateError as err:
                return self._send(400, app.show(name, str(err), form) or page("Not found", "<h1>No such package</h1>"))
            self._send(303, "", f"/p/{quote(nxt, safe='')}")

        def log_message(self, *a: Any) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
