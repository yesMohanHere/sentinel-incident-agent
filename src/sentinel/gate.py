"""The human approval gate.

Every package ends here with status `pending_approval`. Only a person can move it, once, to one of three states:

    pending_approval -> approved | rejected | returned_for_investigation

There is no "applied" state: Sentinel cannot apply a change, and approval only tells an engineer that they may make it
through their normal process. The agent has no tool that reaches this module. Each decision stores who, when, why and a
hash of the content that was reviewed, so a package edited afterwards no longer matches its decision.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .masking import mask

PACKAGE = "approval_package.json"
PENDING = "pending_approval"
DECISIONS = {"approve": "approved", "reject": "rejected", "investigate": "returned_for_investigation"}
MEANING = {
    PENDING: "Waiting for an engineer. Nothing has been changed.",
    "approved": "An engineer may now make this change through the normal process. Sentinel does not apply it.",
    "rejected": "The recommendation was turned down. Nothing has been changed.",
    "returned_for_investigation": "Sent back for more investigation. Nothing has been changed.",
}
_MUTABLE = ("gate",)  # everything else is what the reviewer saw


class GateError(RuntimeError):
    pass


def content_hash(package: dict[str, Any]) -> str:
    body = {k: v for k, v in package.items() if k not in _MUTABLE}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def new_gate() -> dict[str, Any]:
    return {"status": PENDING, "meaning": MEANING[PENDING], "allowed_decisions": list(DECISIONS), "decision": None}


def load(run_dir: str | Path) -> dict[str, Any]:
    path = Path(run_dir) / PACKAGE
    if not path.exists():
        raise GateError(f"no {PACKAGE} in {run_dir}")
    return json.loads(path.read_text())


@contextmanager
def _locked(run_dir: Path) -> Iterator[None]:
    with open(run_dir / ".gate.lock", "w") as f:  # two reviewers must not both decide
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def write(run_dir: str | Path, package: dict[str, Any]) -> None:
    path = Path(run_dir) / PACKAGE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(package, indent=2, default=str))
    os.replace(tmp, path)


def decide(run_dir: str | Path, decision: str, reviewer: str, note: str = "", seen_hash: str | None = None) -> dict[str, Any]:
    """Record one human decision. Raises GateError if the package was already decided or changed since it was shown."""
    run_dir = Path(run_dir)
    if decision not in DECISIONS:
        raise GateError(f"unknown decision {decision!r}; choose one of {list(DECISIONS)}")
    reviewer, note = " ".join(reviewer.split())[:120], mask(note.strip()[:4000])[0]
    if not reviewer:
        raise GateError("a decision needs the reviewer's name")
    if decision != "approve" and not note:
        raise GateError("say why it is rejected" if decision == "reject" else "say what should be investigated")
    with _locked(run_dir):
        package = load(run_dir)
        status = package["gate"]["status"]
        if status != PENDING:
            raise GateError(f"this package was already decided: {status}")
        digest = content_hash(package)
        if seen_hash and seen_hash != digest:
            raise GateError("the package changed since it was shown; reload it and review it again")
        new = DECISIONS[decision]
        package["gate"] = {**package["gate"], "status": new, "meaning": MEANING[new], "decision": {
            "decision": decision, "reviewer": reviewer, "note": note, "content_sha256": digest,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}}
        write(run_dir, package)
        with open(run_dir / "trace.jsonl", "a") as f:
            f.write(json.dumps({"t": datetime.now().timestamp(), "type": "gate", **package["gate"]["decision"], "status": new}) + "\n")
    from .report import render_files

    render_files(run_dir)
    return package


def next_revision_dir(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    base = run_dir.name.rsplit("-r", 1)[0] if run_dir.name.rsplit("-r", 1)[-1].isdigit() else run_dir.name
    n = 2
    while (run_dir.parent / f"{base}-r{n}").exists():
        n += 1
    return run_dir.parent / f"{base}-r{n}"
