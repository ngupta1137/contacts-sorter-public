"""Possible events: days when you connected with many more people on LinkedIn than usual.

A conference, offsite or meetup shows up in a LinkedIn export as a burst of connections on
one to a few days. This finds those bursts from the "Connected On" dates alone and, if you
put a calendar export (.ics) in the same folder, suggests the calendar event that overlaps.
It is a hint, not proof: you name the event and decide who gets the tag. Everything runs
locally; the calendar file is read on this computer and never sent anywhere.
"""
from __future__ import annotations

import datetime as dt
import glob
import math
import os
import re
import statistics

from .merge import Person

HOT_FACTOR = 4          # a day is busy when it has at least this many times your usual day
HOT_MIN = 4             # ...and at least this many connections
EVENT_MIN = 6           # a burst must hold at least this many people
MAX_GAP_DAYS = 1        # busy days at most this far apart join one burst
BULK_DAY = 100          # one day this big is usually a contact import, not an event
CAL_BEFORE_DAYS = 3     # people often connect up to a few days after the event
CAL_MAX_DAYS = 14       # ignore calendar entries longer than this (holidays, projects)


def _day(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def detect(people: list[Person], calendar: list[dict] | None = None) -> list[dict]:
    """Bursts of LinkedIn connections, newest first. Each: key, start, end, count, ids,
    bulk (probably an import), calendar (suggested name or "")."""
    by_day: dict[dt.date, list[str]] = {}
    for p in people:
        d = _day(p.connected_on) if "linkedin" in p.sources else None
        if d:
            by_day.setdefault(d, []).append(p.id)
    if not by_day:
        return []
    # your usual busy day; with very few active days a median means nothing, so assume 1
    usual = statistics.median(len(v) for v in by_day.values()) if len(by_day) >= 30 else 1
    hot_at = max(HOT_MIN, math.ceil(HOT_FACTOR * usual))
    hot = sorted(d for d, v in by_day.items() if len(v) >= hot_at)

    groups: list[list[dt.date]] = []
    for d in hot:
        if groups and (d - groups[-1][-1]).days <= MAX_GAP_DAYS + 1:
            groups[-1].append(d)
        else:
            groups.append([d])

    out = []
    for g in groups:
        start, end = g[0], g[-1]
        ids = [i for d in sorted(by_day) if start <= d <= end for i in by_day[d]]
        if len(ids) < EVENT_MIN:
            continue
        biggest = max(len(by_day[d]) for d in g)
        out.append({"key": f"{start.isoformat()}..{end.isoformat()}", "start": start.isoformat(),
                    "end": end.isoformat(), "count": len(ids), "ids": ids, "bulk": biggest >= BULK_DAY,
                    "calendar": _calendar_match(start, end, calendar or [])})
    return sorted(out, key=lambda e: e["start"], reverse=True)


def _calendar_match(start: dt.date, end: dt.date, calendar: list[dict]) -> str:
    best, best_score = "", None
    for ev in calendar:
        a, b = _day(ev["start"]), _day(ev["end"])
        if not (a and b) or (b - a).days + 1 > CAL_MAX_DAYS:
            continue
        # the event must overlap the burst, or end at most a few days before it starts
        if a > end or b < start - dt.timedelta(days=CAL_BEFORE_DAYS):
            continue
        overlap = (min(b, end) - max(a, start)).days + 1
        score = (overlap, -((b - a).days))             # more overlap, then the shorter event
        if best_score is None or score > best_score:
            best, best_score = ev["name"], score
    return best


# ---------- calendar (.ics) ----------

def _unescape(s: str) -> str:
    return re.sub(r"\\([,;\\nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), s).strip()


def parse_ics(text: str) -> list[dict]:
    """VEVENTs as {name, start, end} with ISO dates. Times are cut to the date; all-day end
    dates (exclusive in iCalendar) are moved back one day. Unreadable entries are skipped."""
    lines: list[str] = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]                         # folded line
        else:
            lines.append(raw)
    events, cur = [], None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            start = cur.get("start")
            if start and cur.get("name"):
                end = cur.get("end") or start
                if cur.get("end_is_date") and end > start:
                    end = end - dt.timedelta(days=1)
                events.append({"name": cur["name"][:120], "start": start.isoformat(), "end": max(end, start).isoformat()})
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            prop = head.split(";", 1)[0].upper()
            if prop == "SUMMARY":
                cur["name"] = _unescape(value)
            elif prop in ("DTSTART", "DTEND"):
                m = re.match(r"(\d{4})(\d{2})(\d{2})", value.strip())
                if m:
                    try:
                        d = dt.date(int(m[1]), int(m[2]), int(m[3]))
                    except ValueError:
                        continue
                    cur["start" if prop == "DTSTART" else "end"] = d
                    if prop == "DTEND":
                        cur["end_is_date"] = "VALUE=DATE" in head.upper() or "T" not in value
    return events


def load_calendars(inputs: list[str], log=print) -> list[dict]:
    """Every .ics file in the given folders (or given directly)."""
    files = []
    for p in inputs:
        if os.path.isdir(p):
            files += sorted(glob.glob(os.path.join(p, "*.ics")))
        elif p.lower().endswith(".ics"):
            files.append(p)
    events = []
    for f in files:
        with open(f, encoding="utf-8", errors="replace") as fh:
            got = parse_ics(fh.read())
        log(f"{os.path.basename(f)} [calendar]: {len(got)} events read (used only to name connection bursts)")
        events += got
    return events
