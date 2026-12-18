"""Masking of secrets, credentials and personal data.

Applied at the tool boundary: nothing reaches the model, the trace or the
reports before passing through `mask()`. Patterns are deliberately broad;
over-masking an identifier is cheaper than leaking a credential.
"""

from __future__ import annotations

import re

_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[MASKED:private_key]"),
    ("bearer", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [MASKED:token]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[MASKED:jwt]"),
    ("api_key_prefixed", re.compile(r"\b(?:sk|pk|rk|th|ghp|gho|xox[abp]|AKIA|AIza)[_-]?(?:live|test)?[_-]?[A-Za-z0-9]{16,}\b"),
     "[MASKED:api_key]"),
    ("kv_secret", re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token|access[_-]?key)(\s*[:=]\s*)(['\"]?)[^\s'\",;]{6,}\3"),
     r"\1\2[MASKED:secret]"),
    ("url_creds", re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@"), r"\1[MASKED:credentials]@"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[MASKED:email]"),
    ("phone", re.compile(r"(?<![\w.])\+?\d{1,3}[-\s]\(?\d{2,4}\)?[-\s]\d{3,4}[-\s]\d{3,4}\b"), "[MASKED:phone]"),
    ("card", re.compile(r"\b(?:\d[ -]?){13,19}\b(?=\D|$)"), "[MASKED:card]"),
]

# Service-account and group identities are operationally essential evidence
# (e.g. "which principal lost a role") and are not personal data: keep them.
_KEEP_EMAIL = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@(?:[a-z0-9-]+\.)?(?:iam\.)?gserviceaccount\.com\b|"
                         r"\b(?:cloudbuild|terraform-ci|secret-rotator|sa-[a-z-]+|group:[^\s]+)@[A-Za-z0-9.-]+\b")

# Column names that hold personal data in warehouse results.
PII_COLUMNS = re.compile(r"(?i)(email|phone|mobile|address|first_?name|last_?name|full_?name|dob|birth|ssn|passport|national_id)")


def mask(text: str) -> tuple[str, dict[str, int]]:
    """Return masked text and counts of what was masked, by rule."""
    counts: dict[str, int] = {}
    keep: dict[str, str] = {}

    def protect(m: re.Match[str]) -> str:
        key = f"\x00K{len(keep)}\x00"
        keep[key] = m.group(0)
        return key

    text = _KEEP_EMAIL.sub(protect, text)
    for name, pat, repl in _RULES:
        text, n = pat.subn(repl, text)
        if n:
            counts[name] = counts.get(name, 0) + n
    for key, val in keep.items():
        text = text.replace(key, val)
    return text, counts


def mask_value(column: str, value: object) -> object:
    if value is None:
        return None
    if PII_COLUMNS.search(column):
        return "[MASKED:pii]"
    if isinstance(value, str):
        return mask(value)[0]
    return value
