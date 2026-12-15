"""One sorting run, shared by the CLI and the dashboard.

emit(event) is called as work happens, so a UI can show contacts landing in categories live:
  {"type": "phase", "phase": "read|merge|rules|claude|write", "text": ...}
  {"type": "people", "people": [...], "review": n}       everyone, before any label
  {"type": "labels", "labels": {person_id: label}}       a group of decided contacts
  {"type": "done", "counts": {...}, "out": path}
"""
from __future__ import annotations

import datetime as dt
import json
import os
from typing import Callable

from . import classify as cl
from . import events as ev
from . import export
from . import notes
from .ingest import load_paths
from .merge import Person, merge
from .rules import Label, Rules, linkedin_name_only, tags_for

Emit = Callable[[dict], None]
LOCAL_BATCH = int(os.environ.get("CS_LOCAL_BATCH", 20))    # small models do better on short lists


def _load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def person_view(p: Person) -> dict:
    """What the dashboard shows for a person (it runs on 127.0.0.1 only)."""
    return {"id": p.id, "name": p.name, "company": p.company, "title": p.title, "sources": p.sources,
            "emails": p.emails, "phones": p.phones, "urls": p.urls, "members": p.members}


def apply_overrides(people: list[Person], labels: dict[str, Label], overrides: dict[str, str]) -> int:
    n = 0
    for p in people:
        hit = next((overrides[m] for m in p.members if m in overrides), None)
        if hit:
            labels[p.id] = Label(hit, "high", "moved by you", "you", labels[p.id].tags if p.id in labels else [])
            n += 1
    return n


def run(inputs: list[str], categories: list[dict], profile: dict, data_dir: str, out_dir: str,
        use_claude: bool = False, model: str = cl.MODEL, runner: cl.Runner | None = None,
        emit: Emit = lambda e: None, log=print, batch_size: int | None = None,
        local_model: str | None = None, max_send: int | None = None) -> dict:
    """use_claude sends what rules leave to Claude; local_model (an Ollama model name) sends it
    to a model on this computer instead. Both off by default; never both."""
    if use_claude and local_model:
        raise ValueError("Choose Claude or the local model, not both")
    ai = "claude" if use_claude else "local" if local_model else None
    emit({"type": "phase", "phase": "read", "text": "Reading your exports"})
    contacts, reports = load_paths(inputs)
    for r in reports:
        log(r.summary() if r.fmt != "ignored" else f"ignored {os.path.basename(r.path)} (not a contacts file)")
    if not contacts:
        raise ValueError("No contacts found in " + ", ".join(inputs))

    emit({"type": "phase", "phase": "merge", "text": f"Merging {len(contacts)} contacts"})
    m = merge(contacts, profile.get("region", "IN"))
    log(m.summary(len(contacts)))
    emit({"type": "people", "people": [person_view(p) for p in m.people], "review": len(m.review),
          "files": [r.summary() for r in reports if r.fmt != "ignored"]})

    overrides = _load(os.path.join(data_dir, "overrides.json"), {})

    def send(labels: dict[str, Label]):
        if not labels:
            return
        shown = dict(labels)
        apply_overrides([p for p in m.people if p.id in shown], shown, overrides)
        emit({"type": "labels", "labels": {k: v.to_dict() for k, v in shown.items()}})

    emit({"type": "phase", "phase": "rules", "text": "Applying rules"})
    rules = Rules(profile, categories, fallback=not ai)
    labels: dict[str, Label] = {}
    rest, name_only = [], 0
    for p in m.people:
        lab = rules.label(p)
        if lab:
            labels[p.id] = lab
        elif linkedin_name_only(p):
            labels[p.id] = Label("unsorted", "low", "LinkedIn name only: nothing to sort on", "rules",
                                 tags_for(p, profile))
            name_only += 1
        else:
            rest.append(p)
    send(labels)
    log(f"Rules labelled {len(labels) - name_only}; {name_only} LinkedIn name-only contacts filed as Unsorted "
        f"without sending; {len(rest)} left" + (
            " for Claude" if ai == "claude" else " for the local model (stays on this computer)" if ai
            else " as Unsorted (Claude and the local model are off; nothing was sent)"))

    held = []
    if rest and ai and max_send is not None and len(rest) > max_send:
        rest, held = rest[:max_send], rest[max_send:]
        log(f"Sending only {len(rest)} contacts (your limit); {len(held)} stay Unsorted and were not sent")
    if rest and ai:
        who = "Claude" if ai == "claude" else f"The local model ({local_model})"
        emit({"type": "phase", "phase": "claude", "text": f"{who} is sorting {len(rest)} contacts",
              "total": len(rest), "ai": ai})
        if ai == "local":
            from . import local_model as lm
            runner = runner or lm.runner(local_model)
        got = cl.classify(rest, categories, profile, runner=runner, cache_dir=data_dir,
                          model=local_model if ai == "local" else model, log=log, on_batch=send,
                          batch_size=batch_size or (LOCAL_BATCH if ai == "local" else None),
                          workers=1 if ai == "local" else None, by=ai)
        labels.update(got)
    why = "the AI gave no answer" if ai else "no rule matched"
    leftover = {p.id: Label("unsorted", "low", why, "none", tags_for(p, profile)) for p in rest if p.id not in labels}
    leftover.update({p.id: Label("unsorted", "low", f"not sent: over your limit of {max_send}", "none",
                                 tags_for(p, profile)) for p in held})
    labels.update(leftover)
    send(leftover)

    emit({"type": "phase", "phase": "write", "text": "Writing files"})
    machine = {k: v.to_dict() for k, v in labels.items()}
    n_ov = apply_overrides(m.people, labels, overrides)
    bursts = ev.detect(m.people, ev.load_calendars(inputs, log))
    if bursts:
        log(f"Possible events: {len(bursts)} bursts of LinkedIn connections")
    changes = compare(_load(os.path.join(data_dir, "state.json")), m.people)
    if changes:
        log(f"Since your last sort ({changes['since'] or 'earlier'}): {len(changes['new'])} new, "
            f"{len(changes['changed'])} changed job, {changes['gone_count']} no longer in your exports")
    _save(os.path.join(data_dir, "state.json"), {
        "people": [p.to_dict() for p in m.people], "review": m.review, "machine_labels": machine,
        "labels": {k: v.to_dict() for k, v in labels.items()}, "inputs": inputs, "out": out_dir,
        "events": bursts, "changes": changes, "sorted_at": dt.datetime.now().isoformat(timespec="minutes")})
    counts = export.write_all(out_dir, m.people, labels, categories, m.review, extras(m.people, notes.load(data_dir)),
                              changes)
    emit({"type": "done", "counts": counts, "out": os.path.abspath(out_dir), "overrides": n_ov})
    return {"people": m.people, "labels": labels, "counts": counts, "overrides": n_ov}


def compare(prev: dict | None, people: list[Person]) -> dict | None:
    """What changed since the last sort: new people, job changes, people no longer exported.
    Job changes are only counted when both sorts have a company or title for that person,
    so a newer LinkedIn export without those columns does not look like everyone moved."""
    if not prev or not prev.get("people"):
        return None
    before = {}
    for d in prev["people"]:
        for mid in d.get("members", []):
            before[mid] = d
    new, changed = [], {}
    for p in people:
        olds = [before[mid] for mid in p.members if mid in before]
        if not olds:
            new.append(p.id)
            continue
        old = olds[0]
        was = (old.get("company", ""), old.get("title", ""))
        now = (p.company, p.title)
        if any(was) and any(now) and [x.lower() for x in was] != [x.lower() for x in now]:
            fmt = lambda t, c: " at ".join(x for x in (t, c) if x)
            changed[p.id] = f"{fmt(was[1], was[0])} -> {fmt(now[1], now[0])}"
    now_members = {m for p in people for m in p.members}
    gone = [d["name"] for d in prev["people"] if not any(mid in now_members for mid in d.get("members", []))]
    return {"since": prev.get("sorted_at", ""), "new": new, "changed": changed, "gone": gone[:1000],
            "gone_count": len(gone)}


def extras(people: list[Person], ann: dict) -> dict[str, dict]:
    out = {}
    for p in people:
        v = notes.view(ann, p.members)
        if v:
            out[p.id] = v
    return out


def _state(data_dir: str):
    st = _load(os.path.join(data_dir, "state.json"))
    if not st:
        raise ValueError("Nothing sorted yet")
    people = [Person.from_dict(d) for d in st["people"]]
    return st, people


def _members(people: list[Person], person_ids) -> dict[str, list[str]]:
    if not isinstance(person_ids, list) or not person_ids:
        raise ValueError("Choose at least one contact")
    by = {p.id: p.members for p in people}
    missing = [i for i in person_ids if i not in by]
    if missing:
        raise ValueError(f"No such person: {missing[0]}")
    return {i: by[i] for i in person_ids}


def _rewrite(data_dir: str, st: dict, people: list[Person], categories: list[dict]) -> None:
    if st.get("out"):
        labels = {k: Label(**v) for k, v in st["labels"].items()}
        export.write_all(st["out"], people, labels, categories, st["review"], extras(people, notes.load(data_dir)),
                         st.get("changes"))


def move(data_dir: str, person_id: str, category: str, categories: list[dict]) -> Person:
    """Record a manual fix. It is stored per source contact so it survives re-runs, and it
    rewrites the output files right away."""
    st, people = _state(data_dir)
    move_many(data_dir, [person_id], category, categories)
    return next(p for p in people if p.id == person_id)


def move_many(data_dir: str, person_ids: list[str], category: str, categories: list[dict]) -> int:
    if category not in {c["key"] for c in categories}:
        raise ValueError(f"Unknown category {category!r}")
    st, people = _state(data_dir)
    members = _members(people, person_ids)
    ov = _load(os.path.join(data_dir, "overrides.json"), {})
    for pid, ms in members.items():
        for mid in ms:
            ov[mid] = category
        old = st["labels"].get(pid)
        st["labels"][pid] = Label(category, "high", "moved by you", "you", old["tags"] if old else []).to_dict()
    _save(os.path.join(data_dir, "overrides.json"), ov)
    _save(os.path.join(data_dir, "state.json"), st)
    _rewrite(data_dir, st, people, categories)
    return len(members)


def tag(data_dir: str, person_ids: list[str], add: list[str], remove: list[str], categories: list[dict]) -> int:
    st, people = _state(data_dir)
    ann = notes.load(data_dir)
    n = notes.tag(ann, _members(people, person_ids), add or [], remove or [])
    notes.save(data_dir, ann)
    _rewrite(data_dir, st, people, categories)
    return n


def note(data_dir: str, person_id: str, text: str, follow_up: str, categories: list[dict]) -> dict:
    st, people = _state(data_dir)
    members = _members(people, [person_id])[person_id]
    ann = notes.load(data_dir)
    notes.set_note(ann, members, text, follow_up)
    notes.save(data_dir, ann)
    _rewrite(data_dir, st, people, categories)
    return notes.view(ann, members)


def name_event(data_dir: str, key: str, name: str, categories: list[dict], person_ids: list[str] | None = None) -> int:
    """Tag everyone in a connection burst (or the chosen ones from it) with the event's name."""
    st, people = _state(data_dir)
    burst = next((b for b in st.get("events", []) if b["key"] == key), None)
    if not burst:
        raise ValueError("That event is no longer in the latest sort")
    ids = [i for i in (person_ids or burst["ids"]) if i in set(burst["ids"])]
    name = notes.clean_tag(name)
    ann = notes.load(data_dir)
    n = notes.tag(ann, _members(people, ids), [name], [])
    ann["events"][key] = name
    notes.save(data_dir, ann)
    _rewrite(data_dir, st, people, categories)
    return n
