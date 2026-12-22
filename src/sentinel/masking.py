"""Masking of secrets, credentials and personal data.

Applied at the tool boundary: nothing reaches the model, the trace or the
reports before passing through `mask()`. Patterns are deliberately broad;
over-masking an identifier is cheaper than leaking a credential.
"""

from __future__ import annotations

import re
from typing import Callable

# A key that names a credential, in any common spelling: password, DB_PASSWORD, "client_secret", \"api_key\", accessToken.
# References to a secret (secret_id, secret_name, secret_version) do not match: they are evidence, not credentials.
_SECRET_KEY = (r"[A-Za-z0-9_.-]*(?:password|passwd|passphrase|pwd|secret|api[_-]?key|token|access[_-]?key|private[_-]?key|"
               r"signing[_-]?key|credentials?)(?:[_-]?(?:value|key|hash))?")
# Values that point at a credential instead of containing one: resource names, variable references, secret-store lookups.
_NOT_A_SECRET = re.compile(
    r"(?i)^(?:\[MASKED:|projects/[^/\s]+/secrets/|secret/|\$\{|\$\(|\{\{|<[a-z]|null\b|none\b|true\b|false\b|"
    r"os\.(?:environ|getenv)|getenv\(|var\.|local\.|data\.|module\.|google_secret_manager|"
    r"[a-z_][\w.]*(?:get_secret|access_secret|secret_version)[\w.]*\()")


def _mask_kv(m: re.Match[str]) -> str:
    value = m.group("quoted") if m.group("quoted") is not None else m.group("bare")
    if _NOT_A_SECRET.match(value):
        return m.group(0)
    q = m.group("q") or ""
    return f"{m.group('key')}{m.group('sep')}{q}[MASKED:secret]{q}"


def _mask_phone(m: re.Match[str]) -> str:
    return "[MASKED:phone]" if 9 <= len(re.sub(r"\D", "", m.group(0))) <= 15 else m.group(0)


def _mask_card(m: re.Match[str]) -> str:
    """Mask payment card numbers only: usual grouping, issuer digit 2-6 and a valid Luhn check digit. A run of digits can
    hold a card next to another number, so every run of whole groups is tried."""
    text = m.group(0)
    groups = list(re.finditer(r"\d+", text))
    for i in range(len(groups)):
        for j in range(len(groups), i, -1):
            sizes = [len(g.group()) for g in groups[i:j]]
            digits = "".join(g.group() for g in groups[i:j])
            grouped = len(sizes) == 1 or sizes in ([4, 6, 5], [4, 6, 4]) or (set(sizes[:-1]) == {4} and sizes[-1] <= 4)
            if not (13 <= len(digits) <= 19 and digits[0] in "23456" and grouped):
                continue
            total = sum(d if k % 2 == 0 else sum(divmod(2 * d, 10)) for k, d in enumerate(map(int, reversed(digits))))
            if total % 10 == 0:
                rest = text[groups[j - 1].end():]
                return text[:groups[i].start()] + "[MASKED:card]" + _CARD.sub(_mask_card, rest)
    return text


# digits after a decimal point are a fraction, not a card number
_CARD = re.compile(r"(?<![\w])(?<!\d\.)\d(?:[ -]?\d){12,}(?!\w)")

_RULES: list[tuple[str, re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[MASKED:private_key]"),
    ("auth_header", re.compile(r"(?i)\b((?:proxy-)?authorization\\?[\"']?\s*[:=]\s*\\?[\"']?)(basic|digest|token|apikey|negotiate)\s+[^\s\"'\\,;]{6,}"),
     r"\1\2 [MASKED:token]"),
    ("bearer", re.compile(r"(?i)\b(bearer)\s+(?!\[MASKED)[A-Za-z0-9._~+/=-]{8,}"), r"\1 [MASKED:token]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[MASKED:jwt]"),
    ("url_creds", re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@\"']*:[^/\s\"']+@"), r"\1[MASKED:credentials]@"),
    ("url_param", re.compile(r"(?i)([?&](?:key|sig|signature|code|auth|x-goog-signature|x-amz-signature|x-amz-credential)=)[^&\s\"'<>]{8,}"),
     r"\1[MASKED:secret]"),
    ("api_key_prefixed", re.compile(
        r"\b(?:(?:sk|pk|rk|th|ghp|gho|ghs|ghu|xox[abprs]|AKIA|ASIA)[_-]?(?:live|test|proj)?[_-]?[A-Za-z0-9]{16,}\b"
        r"|AIza[A-Za-z0-9_-]{20,}|GOCSPX-[A-Za-z0-9_-]{8,}|ya29\.[A-Za-z0-9_-]{10,}|github_pat_[A-Za-z0-9_]{20,}"
        r"|glpat-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{20,})"),
     "[MASKED:api_key]"),
    ("kv_secret", re.compile(
        r"(?i)(?<![A-Za-z0-9])(?P<key>" + _SECRET_KEY + r")(?P<sep>\\?[\"']?\s*(?::=|=>|[:=])\s*)"
        r"(?:(?P<q>\\?[\"'])(?P<quoted>(?:(?!(?P=q)).){4,}?)(?P=q)|(?P<bare>[^\s\"'\\,;&|)}\]]{6,}))"), _mask_kv),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[MASKED:email]"),
    # international numbers in any grouping (+91 98765 43210, +44 20 7946 0958), but not a diff line that adds a date
    ("phone", re.compile(r"(?<![\w.])\+(?!\d{4}-\d\d-\d\d)\d{1,3}[-\s.]\(?\d{2,5}\)?(?:[-\s.]?\d{2,5}){1,4}\b|(?<![\w.])(?<!^)\+\d{10,14}\b", re.M),
     _mask_phone),
    ("phone", re.compile(r"(?<![\w.])\d{1,3}[-\s]\(?\d{2,4}\)?[-\s]\d{3,4}[-\s]\d{3,4}\b"), "[MASKED:phone]"),
    ("phone", re.compile(r"(?<![\w.+-])[6-9]\d{4}[ -]\d{5}\b(?![-:.\d])"), "[MASKED:phone]"),
    # a bare 10-digit number is only a phone number when the text says so; otherwise it may be an id
    ("phone", re.compile(r"(?i)\b(phone|mobile|call|whatsapp|tel|contact)(\W{1,3}(?:\w+\W{1,3}){0,2}?)\d{10}\b"), r"\1\2[MASKED:phone]"),
    ("card", _CARD, _mask_card),
]

# Service-account and group identities are operationally essential evidence
# (e.g. "which principal lost a role") and are not personal data: keep them.
_KEEP_EMAIL = re.compile(r"(?i)\b[A-Za-z0-9._%+-]+@(?:[a-z0-9-]+\.)*gserviceaccount\.com\b|\bgroup:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\b")

# Column names that hold personal data in warehouse results.
PII_COLUMNS = re.compile(r"(?i)(email|phone|mobile|address|(?:first|last|full|middle|sur|customer|contact|recipient|sender|consignee|"
                         r"employee|driver|user|person)_?name|dob|birth|ssn|passport|national_id|aadhaar|pan_number)")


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
        def apply(m: re.Match[str], name: str = name, repl: str | Callable[[re.Match[str]], str] = repl) -> str:
            new = repl(m) if callable(repl) else m.expand(repl)
            if new != m.group(0):  # a rule may look at a match and decide to keep it
                counts[name] = counts.get(name, 0) + 1
            return new

        text = pat.sub(apply, text)
    for key, val in keep.items():
        text = text.replace(key, val)
    return text, counts


def mask_value(column: str, value: object, personal: bool = False) -> object:
    """Mask one warehouse cell. `personal` marks a column that carries personal data under another name (an SQL alias)."""
    if value is None:
        return None
    if personal or PII_COLUMNS.search(column):
        return "[MASKED:pii]"
    if isinstance(value, str):
        return mask(value)[0]
    return value
