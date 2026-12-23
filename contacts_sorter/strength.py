"""Closeness: one 0-100 score for how well you know someone, used everywhere in the app.

If you marked a person (close, warm, dormant, weak), your answer is the score. Otherwise it is
a transparent sum of fixed points from signals already on this computer, each shown as a
reason. It is not a prediction model and has not been checked against anyone's real
relationships. Your own bookkeeping (tags, notes, follow-up dates, moves) does not count: it
says you are working on a contact, not that you know them well.
Nothing here is sent anywhere, and the score never appears in a message.
"""
from __future__ import annotations

import datetime as dt

from .merge import Person
from .model import ADDRESS_BOOKS
from .rules import Label

TOP_N = 150
TIER_SCORE = {"close": 90, "warm": 70, "dormant": 45, "weak": 20}
CATEGORY_POINTS = {"family": 30, "close_friends": 30, "friends": 15, "current_colleagues": 15,
                   "clients_partners": 15, "former_colleagues": 10, "school_college": 5, "community": 5}
SHARED_CATEGORIES = {"current_colleagues", "former_colleagues", "school_college"}   # say the same thing as shared history
CONFIRMED, GUESSED = 25, 8
WHILE_AT = "how:Connected while you were at "


def band(score: int) -> str:
    return "strong" if score >= 70 else "medium" if score >= 45 else "weak" if score >= 25 else "cold"


def history_guess(lab: Label | None) -> list[str]:
    """Employers and schools you may share, from connection dates. A hint, not a fact: recruiters
    and vendors connect during a job too."""
    return list(dict.fromkeys(t[len(WHILE_AT):] for t in (lab.tags if lab else []) if t.startswith(WHILE_AT)))


def score(p: Person, lab: Label | None, extra: dict | None = None, today: dt.date | None = None) -> tuple[int, list[str]]:
    rel = (extra or {}).get("rel", {})
    if rel.get("tier") in TIER_SCORE:
        return TIER_SCORE[rel["tier"]], [f"you marked them {rel['tier']}"]
    today = today or dt.date.today()
    pts: list[tuple[int, str]] = []
    if "linkedin" in p.sources and (ADDRESS_BOOKS & set(p.sources)):
        pts.append((25, "in your phone and on LinkedIn"))
    if p.phones:
        pts.append((10, "you saved their number"))
    groups = [g.strip() for g in p.groups]
    if any(g.lstrip("* ").lower() == "starred" for g in groups):
        pts.append((20, "starred in Google"))
    own = [g for g in groups if not g.startswith("*")]
    if own:
        pts.append((10, f"your Google label: {own[0]}"))

    cat = (CATEGORY_POINTS.get(lab.primary, 0), f"category: {lab.primary.replace('_', ' ')}") if lab else (0, "")
    guess = history_guess(lab)
    hist = (0, "")
    if rel.get("history") == "confirmed":
        hist = (CONFIRMED, "you confirmed shared history" + (f": {rel['shared']}" if rel.get("shared") else ""))
    elif rel.get("history") != "rejected" and guess:
        hist = (GUESSED, f"possible shared history (not confirmed): {guess[0]}")
    if lab and lab.primary in SHARED_CATEGORIES:
        if rel.get("history") == "rejected" and lab.by != "you":
            cat = (0, "")
        pts.append(max(cat, hist, key=lambda x: x[0]))          # one fact, counted once
    else:
        pts += [cat, hist]

    try:
        days = (today - dt.date.fromisoformat(p.connected_on[:10])).days if p.connected_on else None
    except ValueError:
        days = None
    if days is not None and 0 <= days <= 365:
        pts.append((10, "connected on LinkedIn in the last year"))
    elif days is not None and 365 < days <= 3 * 365:
        pts.append((5, "connected on LinkedIn in the last 3 years"))
    pts = [x for x in pts if x[0]]
    total = min(100, sum(n for n, _ in pts))
    return total, [f"{why} (+{n})" for n, why in sorted(pts, key=lambda x: -x[0])]


def all_scores(people: list[Person], labels: dict[str, Label], extras: dict[str, dict]) -> dict[str, list]:
    """person id -> [score, reasons] for everyone with a score above 0."""
    today = dt.date.today()
    out = {}
    for p in people:
        s, why = score(p, labels.get(p.id), extras.get(p.id), today)
        if s:
            out[p.id] = [s, why]
    return out


def top(people: list[Person], scores: dict[str, list], n: int = TOP_N, extras: dict | None = None) -> list[Person]:
    """The closest n, without anyone you asked to leave out."""
    extras = extras or {}
    ranked = sorted((p for p in people if p.id in scores and not extras.get(p.id, {}).get("rel", {}).get("exclude")), key=lambda p: (-scores[p.id][0], p.name.lower()))
    return ranked[:n]
