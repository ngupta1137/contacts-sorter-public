"""Remember what LinkedIn no longer exports.

LinkedIn exports requested after 20 Dec 2026 hold only names, profile links and connection
dates. Sorting one alone would erase every job (and the email that joins a LinkedIn contact
to a phone contact) that an earlier, full export gave you. So each sort saves those fields
per LinkedIn profile in data/job_memory.json, and a later sort fills the blanks from it.

  - The export wins. Memory only fills a profile whose rows have no company and no title.
  - A remembered job carries an "as of" date: the newest connection date in the file it came
    from. It is an old fact, shown as one, and never reported as a job change.
  - Keyed by profile link only. A row without a link is a bare name, and two people can share
    a name, so nothing is ever remembered for it.
  - It never adds anyone: only people in the export you are sorting are filled in.
"""
from __future__ import annotations

import json
import os

from .model import Contact

FIELDS = ("company", "title", "emails", "job_as_of")


def path(data_dir: str) -> str:
    return os.path.join(data_dir, "job_memory.json")


def _read(p: str, default):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _eligible(c: Contact) -> bool:
    return c.source == "linkedin" and bool(c.urls)


def _keep(mem: dict[str, dict], c: Contact) -> None:
    """Store the newest job per profile. Job and email are kept apart: a file can hold one only."""
    old = mem.get(c.id, {})
    new = dict(old)
    if (c.company or c.title) and c.job_as_of >= old.get("job_as_of", ""):
        new.update(company=c.company, title=c.title, job_as_of=c.job_as_of)
    if c.emails:
        new["emails"] = c.emails
    if new:
        mem[c.id] = new


def load(data_dir: str) -> dict[str, dict]:
    """The saved memory, topped up from the last sort's contacts.json (the first run after
    updating from a version that had no memory)."""
    mem = _read(path(data_dir), {})
    last = [Contact.from_dict(d) for d in _read(os.path.join(data_dir, "contacts.json"), [])]
    last = [c for c in last if _eligible(c) and not c.job_remembered and c.id not in mem]
    newest = max((c.connected_on for c in last if c.company or c.title), default="")
    for c in last:
        if (c.company or c.title) and not c.job_as_of:
            c.job_as_of = newest
        _keep(mem, c)
    return mem


def apply(contacts: list[Contact], data_dir: str) -> tuple[int, dict[str, dict]]:
    """Fill blank LinkedIn profiles in place. Returns how many profiles got a job back, and the
    memory to save once the sort has succeeded."""
    mem = load(data_dir)
    copies: dict[str, list[Contact]] = {}
    for c in contacts:
        if _eligible(c):
            copies.setdefault(c.id, []).append(c)
    filled = 0
    fresh: dict[str, dict] = {}
    for cid, cs in copies.items():
        had_job = any(c.company or c.title for c in cs)
        had_mail = any(c.emails for c in cs)
        for c in cs:
            _keep(fresh, c)
        old = mem.get(cid)
        if old and not had_job and (old.get("company") or old.get("title")):
            cs[0].company, cs[0].title = old.get("company", ""), old.get("title", "")
            cs[0].job_as_of, cs[0].job_remembered = old.get("job_as_of", ""), True
            filled += 1
        if old and not had_mail and old.get("emails"):
            cs[0].emails = list(old["emails"])
    for cid, new in fresh.items():
        mem[cid] = {**mem.get(cid, {}), **new}         # what this export says replaces what we remembered
    return filled, mem
