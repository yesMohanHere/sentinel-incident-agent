"""Evidence store: every tool result the agent sees becomes a numbered,
immutable evidence item. Diagnoses may only cite these IDs, and every cited
quote must appear verbatim in the cited item, so claims are provably grounded in
data the agent actually retrieved."""

from __future__ import annotations

import difflib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class Evidence:
    id: str
    tool: str
    args: dict[str, Any]
    content: str
    retrieved_at: float
    masked: dict[str, int] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


ISO_TIME = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?\s?(Z|[+-]\d\d:?\d\d)?")
CLOCK_TIME = re.compile(r"(?<![\d:T+-])([01]?\d|2[0-3]):([0-5]\d)(?::\d\d)?(?![\d:])")


def utc_minute(m: re.Match[str]) -> str:
    """'YYYY-MM-DDTHH:MM' in UTC for an ISO_TIME match (times without an offset are read as UTC)."""
    off = m.group(3)
    if off and off != "Z":
        try:
            dt = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{off}").astimezone(timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            pass
    return f"{m.group(1)}T{m.group(2)}"


@dataclass
class Facts:
    """Checkable specifics that occur anywhere in the retrieved evidence."""

    text: str
    minutes: set[str]
    clock: set[str]
    numbers: set[str]


class EvidenceStore:
    def __init__(self) -> None:
        self.items: dict[str, Evidence] = {}
        self._facts: tuple[int, Facts] | None = None

    def facts(self) -> Facts:
        if self._facts is None or self._facts[0] != len(self.items):
            text = "\n".join(f"{json.dumps(e.args)}\n{e.content}" for e in self.items.values())  # a queried window is a known time
            minutes = {utc_minute(m) for m in ISO_TIME.finditer(text)} | {f"{m.group(1)}T{m.group(2)}" for m in ISO_TIME.finditer(text)}
            clock = {m[-5:] for m in minutes} | {f"{int(m.group(1)):02d}:{m.group(2)}" for m in CLOCK_TIME.finditer(text)}
            numbers = {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*\.?\d*", text)}
            self._facts = (len(self.items), Facts(text.lower(), minutes, clock, numbers))
        return self._facts[1]

    def add(self, tool: str, args: dict[str, Any], content: str, masked: dict[str, int], flags: list[str]) -> Evidence:
        eid = f"E{len(self.items) + 1}"
        ev = Evidence(eid, tool, args, content, time.time(), masked, flags)
        self.items[eid] = ev
        return ev

    def get(self, eid: str) -> Evidence | None:
        return self.items.get(eid)

    def verify_quote(self, eid: str, quote: str) -> bool:
        ev = self.items.get(eid)
        if ev is None:
            return False
        q = _norm(quote)
        if not q:
            return False
        if q in _norm(ev.content):
            return True
        # whitespace-insensitive (e.g. pretty-printed JSON quoted on one line): same characters, same order
        return re.sub(r"\s+", "", q) in re.sub(r"\s+", "", ev.content.lower())

    def align_quote(self, eid: str, quote: str, min_ratio: float = 0.8) -> str | None:
        """The real text a near-miss quote refers to, or None. The match must be close and must keep every number and
        identifier containing a digit, so a repair can fix wording but never change what the quote says."""
        best, ratio = self.nearest_text(eid, quote)
        if best is None or ratio < min_ratio:
            return None
        real = _norm(best)
        if any(tok not in real for tok in re.findall(r"[a-z0-9_.-]*\d[a-z0-9_.-]*", _norm(quote))):
            return None
        return best

    def nearest_text(self, eid: str, quote: str) -> tuple[str | None, float]:
        """Return the real text span in evidence `eid` that best matches `quote`.

        Small models often paraphrase slightly when quoting. Instead of trusting
        the paraphrase, we replace it with the closest actual line (or window of
        the same length) from the evidence; if nothing is close enough the
        citation is rejected. The stored quote is therefore always real data.
        """
        ev = self.items.get(eid)
        if ev is None or len(quote.strip()) < 8:
            return None, 0.0
        q = _norm(quote)
        best, best_r = None, 0.0
        for line in ev.content.splitlines():
            ln = re.sub(r"\s+", " ", line).strip()  # original case, collapsed whitespace
            if not ln:
                continue
            cands = [ln]
            if len(ln) > len(q) * 1.5:  # slide a window of the quote's length over long lines
                step = max(1, len(q) // 4)
                cands += [ln[i:i + len(q)] for i in range(0, len(ln) - len(q) + 1, step)]
            for c in cands:
                r = difflib.SequenceMatcher(None, q, c.lower(), autojunk=False).ratio()
                if r > best_r:
                    best, best_r = c, r
        return best, best_r

    @classmethod
    def from_list(cls, items: list[dict[str, Any]]) -> "EvidenceStore":
        """Evidence of an earlier revision; new items continue its numbering."""
        store = cls()
        for e in items:
            store.items[e["id"]] = Evidence(**e)
        return store

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.items.values()]
