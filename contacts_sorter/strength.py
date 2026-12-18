"""Relationship strength: a 0-100 score from signals already on this computer.

It ranks who you are most likely to actually know, so the dashboard can show your top 150
instead of 13,000 names. It is a transparent sum of fixed points, each shown as a reason; it
is not a prediction model and has not been checked against anyone's real relationships.
Nothing here is sent anywhere.
"""
from __future__ import annotations

import datetime as dt

from .merge import Person
from .model import ADDRESS_BOOKS
from .rules import Label

TOP_N = 150
CATEGORY_POINTS = {"family": 30, "close_friends": 30, "friends": 15, "current_colleagues": 15,
                   "clients_partners": 15, "former_colleagues": 10, "school_college": 5, "community": 5}


def score(p: Person, lab: Label | None, extra: dict | None = None, today: dt.date | None = None) -> tuple[int, list[str]]:
    extra = extra or {}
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
    if lab and lab.primary in CATEGORY_POINTS:
        pts.append((CATEGORY_POINTS[lab.primary], f"category: {lab.primary.replace('_', ' ')}"))
    if lab and lab.by == "you":
        pts.append((5, "you filed them yourself"))
    tags = extra.get("tags", [])
    if tags:
        pts.append((min(20, 10 * len(tags)), f"your tags: {', '.join(tags[:3])}"))
    if extra.get("note"):
        pts.append((15, "you wrote a note"))
    if extra.get("follow_up"):
        pts.append((10, f"follow up by {extra['follow_up']}"))
    try:
        days = (today - dt.date.fromisoformat(p.connected_on[:10])).days if p.connected_on else None
    except ValueError:
        days = None
    if days is not None and 0 <= days <= 365:
        pts.append((10, "connected on LinkedIn in the last year"))
    elif days is not None and 365 < days <= 3 * 365:
        pts.append((5, "connected on LinkedIn in the last 3 years"))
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


def top(people: list[Person], scores: dict[str, list], n: int = TOP_N) -> list[Person]:
    ranked = sorted((p for p in people if p.id in scores), key=lambda p: (-scores[p.id][0], p.name.lower()))
    return ranked[:n]
