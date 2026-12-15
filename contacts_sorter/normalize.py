"""Canonical forms used for merging. Nothing here leaves the machine."""
from __future__ import annotations

import re
import unicodedata

import phonenumbers

HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "er", "ca", "adv", "sir", "shri", "smt"}


def e164(raw: str, region: str = "IN") -> str | None:
    """Phone to E.164, or None when it does not parse as a valid number for that region."""
    try:
        n = phonenumbers.parse(raw, region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(n):
        return None
    return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.E164)


def email(raw: str) -> str | None:
    e = raw.strip().lower()
    return e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None


def linkedin_url(raw: str) -> str | None:
    m = re.search(r"linkedin\.com/in/([^/?#\s]+)", raw, re.I)
    return f"linkedin.com/in/{m.group(1).lower()}" if m else None


def name_tokens(name: str) -> list[str]:
    """Lowercase ASCII-folded tokens without honorifics: 'Dr. Aarti  Mehta' -> ['aarti', 'mehta']."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    toks = re.findall(r"[^\W\d_]+", s)
    return [t for t in toks if t not in HONORIFICS]


def names_compatible(a: str, b: str) -> bool:
    """True when two names could be the same person: one side empty, or they share a token
    of 3+ letters. Guards exact-key merges against shared numbers and shared inboxes
    (a family landline, info@company.example)."""
    ta, tb = set(name_tokens(a)), set(name_tokens(b))
    if not ta or not tb:
        return True
    return any(len(t) >= 3 for t in ta & tb) or ta == tb
