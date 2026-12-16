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
    """True when two names could be the same person. Guards exact-key merges against shared
    numbers and shared inboxes (a family landline, info@company.example).

    Compatible: one side empty; same tokens; one name's tokens inside the other's
    ("Aarti" / "Aarti Mehta", "Aarti Mehta" / "Aarti S Mehta"); the same first name of 3+
    letters (a surname change); or an initial plus the same last name ("R Sharma" / "Rahul Sharma").
    A shared surname alone is NOT enough: "Ravi Kumar" and "Sunita Kumar" on one family
    landline are two people, so that pair goes to review instead of being merged."""
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return True
    sa, sb = set(ta), set(tb)
    if sa == sb or sa <= sb or sb <= sa:
        return True
    fa, fb = ta[0], tb[0]
    if fa == fb and len(fa) >= 3:
        return True
    if len(ta) > 1 and len(tb) > 1 and ta[-1] == tb[-1] and min(len(fa), len(fb)) == 1 and \
            (fa.startswith(fb) or fb.startswith(fa)):
        return True
    return False


def first_last(name: str) -> str | None:
    """Blocking key for suggesting duplicates: 'aarti mehta' for 'Dr. Aarti S. Mehta'.
    None for single-word names, which are too ambiguous to suggest on."""
    t = name_tokens(name)
    return f"{t[0]} {t[-1]}" if len(t) >= 2 else None
