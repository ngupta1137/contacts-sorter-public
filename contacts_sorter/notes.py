"""Your own tags, notes and follow-up dates: bookkeeping that lives in data/annotations.json.

Stored per source contact (like your category moves), so they survive re-runs and merges.
Never sent to Claude: minimize.payload does not read this file.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re

MAX_TAG = 40
MAX_TAGS_PER_CALL = 10
MAX_NOTE = 2000
TAG_OK = re.compile(r"^[^\x00-\x1f<>]{1,40}$")


def path(data_dir: str) -> str:
    return os.path.join(data_dir, "annotations.json")


def load(data_dir: str) -> dict:
    p = path(data_dir)
    d = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    return {"tags": d.get("tags", {}), "notes": d.get("notes", {}), "events": d.get("events", {})}


def save(data_dir: str, ann: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(ann, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path(data_dir))


def clean_tag(t) -> str:
    if not isinstance(t, str):
        raise ValueError("A tag must be text")
    t = " ".join(t.split())
    if not t:
        raise ValueError("A tag cannot be empty")
    if not TAG_OK.match(t):
        raise ValueError(f"Tags are at most {MAX_TAG} characters, without < or >")
    return t


def view(ann: dict, members: list[str]) -> dict:
    """What one person carries: tags from any of their source contacts, the newest note."""
    tags: list[str] = []
    for m in members:
        for t in ann["tags"].get(m, []):
            if t not in tags:
                tags.append(t)
    notes = [ann["notes"][m] for m in members if m in ann["notes"]]
    note = max(notes, key=lambda n: n.get("updated", "")) if notes else {}
    out = {}
    if tags:
        out["tags"] = tags
    if note.get("text"):
        out["note"] = note["text"]
    if note.get("follow_up"):
        out["follow_up"] = note["follow_up"]
    return out


def tag(ann: dict, members_by_person: dict[str, list[str]], add: list[str], remove: list[str]) -> int:
    if not isinstance(add, list) or not isinstance(remove, list):
        raise ValueError("Tags must be a list")
    add = [clean_tag(t) for t in add][:MAX_TAGS_PER_CALL]
    remove = [clean_tag(t) for t in remove][:MAX_TAGS_PER_CALL]
    if not (add or remove):
        raise ValueError("Give a tag to add or remove")
    n = 0
    for members in members_by_person.values():
        for m in members:
            cur = [t for t in ann["tags"].get(m, []) if t not in remove]
            for t in add:
                if t not in cur:
                    cur.append(t)
            if cur:
                ann["tags"][m] = cur
            else:
                ann["tags"].pop(m, None)
        n += 1
    return n


def set_note(ann: dict, members: list[str], text, follow_up) -> None:
    text = (text or "") if isinstance(text, str) else ""
    text = text.strip()
    if len(text) > MAX_NOTE:
        raise ValueError(f"Notes are at most {MAX_NOTE} characters")
    follow_up = (follow_up or "").strip() if isinstance(follow_up, str) else ""
    if follow_up:
        try:
            dt.date.fromisoformat(follow_up)
        except ValueError:
            raise ValueError("Follow-up date must look like 2027-01-31") from None
    for m in members:
        ann["notes"].pop(m, None)
    if text or follow_up:
        # kept on the first source contact; view() reads any of them
        ann["notes"][members[0]] = {"text": text, "follow_up": follow_up,
                                    "updated": dt.datetime.now().isoformat(timespec="seconds")}
