"""What only you know about a contact: how close you are, whether you really share history,
what they need and can offer, and who to leave out. Lives in data/relationships.json.

Stored per source contact, like tags and moves, so it survives re-sorts and merges. Never sent
anywhere and never put in a message: minimize.payload does not read this file.
"""
from __future__ import annotations

import datetime as dt
import json
import os

TIERS = ("close", "warm", "dormant", "weak")
HISTORY = ("confirmed", "rejected")
MAX_TEXT = 300
MAX_PAST = 20
FIELDS = ("tier", "history", "shared", "needs", "offers", "past_companies", "connector", "exclude")


def path(data_dir: str) -> str:
    return os.path.join(data_dir, "relationships.json")


def load(data_dir: str) -> dict[str, dict]:
    if not os.path.exists(path(data_dir)):
        return {}
    with open(path(data_dir), encoding="utf-8") as f:
        return json.load(f)


def save(data_dir: str, rel: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rel, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path(data_dir))


def view(rel: dict, members: list[str]) -> dict:
    """One person's record. After a merge two records can meet: the newest answer wins field by
    field, and "leave them out" wins over everything, because that is the costly one to lose."""
    recs = sorted((rel[m] for m in members if m in rel), key=lambda r: r.get("updated", ""), reverse=True)
    out = {}
    for f in FIELDS:
        v = next((r[f] for r in recs if r.get(f)), None)
        if v:
            out[f] = v
    return out


def _text(v, what: str) -> str:
    if not isinstance(v, str):
        raise ValueError(f"{what} must be text")
    v = " ".join(v.split())
    if len(v) > MAX_TEXT:
        raise ValueError(f"{what} is at most {MAX_TEXT} characters")
    return v


def clean(changes) -> dict:
    """Check a set of changes. An empty value clears the field."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Nothing to change")
    out = {}
    for k, v in changes.items():
        if k == "tier":
            if v and v not in TIERS:
                raise ValueError(f"Closeness must be one of: {', '.join(TIERS)}")
            out[k] = v or ""
        elif k == "history":
            if v and v not in HISTORY:
                raise ValueError("History must be confirmed or rejected")
            out[k] = v or ""
        elif k in ("needs", "offers", "shared"):
            out[k] = _text(v or "", k.capitalize())
        elif k == "past_companies":
            if not isinstance(v, list) or len(v) > MAX_PAST:
                raise ValueError(f"Past companies must be a list of at most {MAX_PAST}")
            out[k] = list(dict.fromkeys(x for x in (_text(x, "A past company") for x in v) if x))
        elif k in ("connector", "exclude"):
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false")
            out[k] = v
        else:
            raise ValueError(f"Unknown field {k!r}")
    return out


def update(rel: dict, members_by_person: dict[str, list[str]], changes) -> int:
    changes = clean(changes)
    # Always later than every stored answer, even when the clock ticks slowly or was set back.
    now = dt.datetime.now()
    last = max((r.get("updated", "") for r in rel.values()), default="")
    if last:
        now = max(now, dt.datetime.fromisoformat(last) + dt.timedelta(microseconds=1))
    now = now.isoformat(timespec="microseconds")
    for members in members_by_person.values():
        rec = {k: v for k, v in {**view(rel, members), **changes}.items() if v}
        for m in members:
            if rec:
                rel[m] = dict(rec, updated=now)
            else:
                rel.pop(m, None)
    return len(members_by_person)
