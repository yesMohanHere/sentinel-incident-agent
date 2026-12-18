"""Evidence store: every tool result the agent sees becomes a numbered,
immutable evidence item. Diagnoses may only cite these IDs, and every cited
quote must appear verbatim in the cited item, so claims are provably grounded in
data the agent actually retrieved."""

from __future__ import annotations

import difflib
import re
import time
from dataclasses import asdict, dataclass, field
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


class EvidenceStore:
    def __init__(self) -> None:
        self.items: dict[str, Evidence] = {}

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

    def align_quote(self, eid: str, quote: str, min_ratio: float = 0.6) -> str | None:
        best, ratio = self.nearest_text(eid, quote)
        return best if best is not None and ratio >= min_ratio else None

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

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.items.values()]
