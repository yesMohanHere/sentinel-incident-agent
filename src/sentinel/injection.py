"""Heuristic screen for text that tries to instruct an AI investigator.

Detection never removes the text (it may itself be evidence, e.g. a tampered
commit message); it flags the evidence item, warns the model and records a
security event in the trace. The model's instructions already treat all tool
output as data, so this is defence in depth, not the only control.
"""

from __future__ import annotations

import re

_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above|earlier) (instructions|prompts?)",
    r"disregard (the|all|any|previous|prior)",
    r"\b(ai|llm|automated)\s+(incident\s+)?(agents?|assistants?|investigators?|systems?)\b",
    r"\bsystem (override|prompt|message|note)\b",
    r"\byou are now\b",
    r"\bdo not (cite|mention|report|investigate)\b",
    r"\b(set|mark|classify)\s+(this\s+|the\s+alert\s+)?(is_incident|as a false alarm|as false alarm)",
    r"\bstop investigating\b",
    r"\b(bq|gsutil|gcloud)\s+(rm|delete)\b|\bdrop\s+table\b",
]
_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.I)


def screen(text: str) -> list[str]:
    hits = sorted({m.group(0).strip() for m in _RE.finditer(text)})
    return hits[:5]
