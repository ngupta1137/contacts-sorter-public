"""Build the only data that leaves the machine, and refuse to send anything else.

Sent per person: a short reference (c1, c2...), name, company, title, email domains,
month connected on LinkedIn, sources, the person's own Google labels and a starred flag.
Never sent: phone numbers, full email addresses, postal addresses, notes, URLs, birthdays.

assert_safe() is a hard gate: classify.py calls it on every prompt before sending.
"""
from __future__ import annotations

import json
import re

from .merge import Person

SYSTEM_LABELS = {"* mycontacts", "mycontacts", "* other contacts", "imported on"}
PERSONAL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "outlook.com", "live.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "rediffmail.com", "ymail.com",
    "msn.com", "zoho.com", "gmx.com",
}

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
DIGIT_RUN = re.compile(r"\d[\d\s().\-+/]*\d")       # digits with phone-style separators between them
MIN_DIGITS = 7


class PrivacyError(RuntimeError):
    pass


def scrub(s: str) -> str:
    s = EMAIL_RE.sub("[email]", s or "")
    return DIGIT_RUN.sub(lambda m: "#" if _ndigits(m.group(0)) >= MIN_DIGITS else m.group(0), s).strip()


def _ndigits(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def _labels(groups: list[str]) -> tuple[list[str], bool]:
    starred, out = False, []
    for g in groups:
        low = g.lower().strip()
        if low in ("* starred", "starred"):
            starred = True
        elif low in SYSTEM_LABELS or low.startswith(("imported on", "* imported")):
            continue
        else:
            out.append(scrub(g.lstrip("* ")))
    return out, starred


def payload(p: Person, ref: str) -> dict:
    domains = sorted({e.split("@", 1)[1] for e in p.emails if "@" in e})
    d = {"ref": ref, "name": scrub(p.name)}
    if p.company:
        d["company"] = scrub(p.company)
    if p.title:
        d["title"] = scrub(p.title)
    if domains:
        d["email_domains"] = [("personal:" + x if x in PERSONAL_DOMAINS else x) for x in domains]
    if p.connected_on[:7]:
        d["connected"] = p.connected_on[:7]
    d["sources"] = p.sources
    labels, starred = _labels(p.groups)
    if labels:
        d["labels"] = labels
    if starred:
        d["starred"] = True
    return d


def payload_lines(people: list[Person]) -> tuple[list[str], dict[str, str]]:
    """JSON lines to send, and ref -> person id (kept locally)."""
    lines, refs = [], {}
    for i, p in enumerate(people, start=1):
        ref = f"c{i}"
        refs[ref] = p.id
        lines.append(json.dumps(payload(p, ref), ensure_ascii=False))
    return lines, refs


def assert_safe(text: str, people: list[Person]) -> None:
    """Raise PrivacyError if text contains an email address, a long digit run, or any of
    these people's phone numbers (last 7 digits) or email local parts."""
    problems = []
    if EMAIL_RE.search(text):
        problems.append("an email address")
    runs = [re.sub(r"\D", "", r) for r in DIGIT_RUN.findall(text)]
    if any(len(r) >= MIN_DIGITS for r in runs):
        problems.append("a run of 7+ digits")
    low = text.lower()
    for p in people:
        for ph in p.phones:
            tail = re.sub(r"\D", "", ph)[-7:]
            if len(tail) == 7 and any(tail in r for r in runs):
                problems.append(f"a phone number of {p.id}")
        for e in p.emails:
            local = e.split("@", 1)[0].lower()
            # a local part equal to a name token (priya@...) is already present as the name
            if len(local) >= 6 and local in low and local not in p.name.lower().replace(" ", ""):
                problems.append(f"an email local part of {p.id}")
    if problems:
        raise PrivacyError("Refusing to send: payload contains " + "; ".join(sorted(set(problems))))
