"""Investigation playbooks: one YAML file per failure class.

A playbook is a method, never an answer: which questions separate this class
from its neighbours, which read-only checks answer them, what confirms it and
what rules it out. The runtime
  * builds the failure-domain list (prompt and output schema) from the files;
  * hands the agent the playbook of each hypothesis it opens;
  * hands over the optional `remediation` guidance when a fix is recommended;
  * uses `other` (generic.yaml) for hypotheses that fit no class.

Adding a failure class is adding a file: here, or in a folder passed with
`--playbooks` / SENTINEL_PLAYBOOKS. No agent code changes. See docs/playbooks.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

FALLBACK = "other"
_LISTS = ("signals", "questions", "checks", "confirms", "rules_out")


@dataclass(frozen=True)
class Playbook:
    id: str
    title: str
    definition: str
    signals: tuple[str, ...]
    questions: tuple[str, ...]
    checks: tuple[str, ...]
    confirms: tuple[str, ...]
    rules_out: tuple[str, ...]
    source: str
    remediation: tuple[str, ...] = ()  # optional: how to choose a fix for this class

    def render(self) -> str:
        parts = [f"PLAYBOOK {self.id}: {self.title}"]
        for name in _LISTS[1:]:
            parts.append(f"{name.replace('_', ' ')}:\n" + "\n".join(f"- {x}" for x in getattr(self, name)))
        return "\n".join(parts)


    def render_remediation(self) -> str:
        return f"{self.id}: {self.title}\n" + "\n".join(f"- {x}" for x in self.remediation)


def _text(x: object) -> str:
    if isinstance(x, dict):  # an unquoted "word: rest" list item is parsed by YAML as a mapping
        x = "; ".join(f"{k}: {v}" for k, v in x.items())
    return " ".join(str(x).split())


def _load(path: Path) -> Playbook:
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: a playbook must be a YAML mapping")
    missing = [k for k in ("id", "title", "definition", *_LISTS) if not raw.get(k)]
    if missing:
        raise ValueError(f"{path}: missing or empty fields: {missing}")
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", str(raw["id"])):
        raise ValueError(f"{path}: id must be lower_snake_case")
    for k in _LISTS:
        if not isinstance(raw[k], list):
            raise ValueError(f"{path}: {k} must be a list")
    fix = raw.get("remediation") or []
    if not isinstance(fix, list):
        raise ValueError(f"{path}: remediation must be a list")
    return Playbook(id=raw["id"], title=str(raw["title"]), definition=" ".join(str(raw["definition"]).split()), source=path.name,
                    remediation=tuple(_text(x) for x in fix),
                    **{k: tuple(_text(x) for x in raw[k]) for k in _LISTS})


def load_playbooks(extra: str | Path | None = None) -> dict[str, Playbook]:
    """Built-in playbooks plus those in `extra`; an extra file with an existing id replaces that playbook."""
    books = {p.id: p for p in (_load(f) for f in sorted(Path(__file__).parent.glob("*.yaml")))}
    if extra:
        files = sorted(Path(extra).glob("*.yaml"))
        if not files:
            raise ValueError(f"no *.yaml playbooks in {extra}")
        books.update({p.id: p for p in (_load(f) for f in files)})
    if FALLBACK not in books:
        raise ValueError(f"the generic fallback playbook (id: {FALLBACK}) is missing")
    books[FALLBACK] = books.pop(FALLBACK)  # keep the fallback last
    return books


def remediation_guide(books: dict[str, Playbook], domain: str) -> str:
    """Fix guidance of one class; a class without its own gets the generic one."""
    book = books.get(domain)
    return (book if book and book.remediation else books[FALLBACK]).render_remediation()


def domain_guide(books: dict[str, Playbook]) -> str:
    """The failure-domain section of the system prompt."""
    return "\n".join(f"- {b.id}: {b.definition} Typical signals: {'; '.join(b.signals)}." for b in books.values())
