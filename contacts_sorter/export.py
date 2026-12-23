"""Write results. Never writes to LinkedIn, Google or the phone: only files in the output folder.

  sorted.csv           everyone, with category, confidence, who decided, and the evidence
  by_category/*.vcf    one vCard 3.0 file per category, importable into phone or Google
  google_import.csv    Google Contacts CSV with a "CS: <category>" label on each contact.
                       Importing it into an account that already holds these contacts
                       creates duplicates; use Google's Merge & fix afterwards.
  review.csv           possible duplicates the tool did not merge
  top_150.csv          the 150 strongest relationships (strength.py), with the reasons
  crm.csv              one row per person with plain column names, for Google Sheets, HubSpot,
                       Notion or Excel (map the columns when you import)
  changes.csv          since your last sort: new people, job changes, people no longer exported
"""
from __future__ import annotations

import csv
import os
import re

from .merge import Person
from .rules import Label
from .strength import all_scores, band, top


def _vesc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def vcard(p: Person, category_label: str, extra: dict | None = None) -> str:
    extra = extra or {}
    parts = p.name.split()
    given, family = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (p.name, "")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{_vesc(p.name)}", f"N:{_vesc(family)};{_vesc(given)};;;"]
    if p.company:
        lines.append(f"ORG:{_vesc(p.company)}")
    if p.title:
        lines.append(f"TITLE:{_vesc(p.title)}")
    lines += [f"EMAIL;TYPE=INTERNET:{e}" for e in p.emails]
    lines += [f"TEL:{t}" for t in p.phones]
    lines += [f"URL:{u}" for u in p.urls]
    if extra.get("note") or extra.get("follow_up"):
        note = extra.get("note", "") + (f"\nFollow up: {extra['follow_up']}" if extra.get("follow_up") else "")
        lines.append(f"NOTE:{_vesc(note.strip())}")
    cats = ",".join(_vesc(x) for x in [category_label, *extra.get("tags", [])])
    lines += [f"CATEGORIES:{cats}", "END:VCARD"]
    return "\r\n".join(lines) + "\r\n"


def write_all(out_dir: str, people: list[Person], labels: dict[str, Label], categories: list[dict],
              review: list[dict], extra: dict[str, dict] | None = None, changes: dict | None = None) -> dict[str, int]:
    """extra: person id -> {tags, note, follow_up, rel}, your own bookkeeping (pipeline.extras)."""
    extra = extra or {}
    scores = all_scores(people, labels, extra)
    os.makedirs(os.path.join(out_dir, "by_category"), exist_ok=True)
    cat_label = {c["key"]: c["label"] for c in categories}
    order = {c["key"]: i for i, c in enumerate(categories)}
    rows = sorted(people, key=lambda p: (order.get(labels[p.id].primary, 99), p.name.lower()))
    counts: dict[str, int] = {}

    with open(os.path.join(out_dir, "sorted.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["category", "confidence", "decided_by", "evidence", "name", "company", "title", "emails",
                    "phones", "linkedin", "sources", "tags", "your_tags", "note", "follow_up", "strength", "job_as_of", "person_id"])
        for p in rows:
            lab = labels[p.id]
            counts[lab.primary] = counts.get(lab.primary, 0) + 1
            w.writerow([cat_label.get(lab.primary, lab.primary), lab.confidence, lab.by, lab.evidence, p.name,
                        p.company, p.title, "; ".join(p.emails), "; ".join(p.phones),
                        next((u for u in p.urls if "linkedin.com" in u), ""), "+".join(p.sources),
                        "; ".join(lab.tags), "; ".join(extra.get(p.id, {}).get("tags", [])),
                        extra.get(p.id, {}).get("note", ""), extra.get(p.id, {}).get("follow_up", ""),
                        scores.get(p.id, [0])[0], p.job_as_of, p.id])

    with open(os.path.join(out_dir, "crm.csv"), "w", newline="", encoding="utf-8-sig") as f:   # BOM: Excel reads UTF-8
        w = csv.writer(f)
        w.writerow(["First Name", "Last Name", "Email", "Phone", "Company", "Job Title", "LinkedIn URL", "Category",
                    "Seniority", "Your Tags", "Relationship Strength", "Note", "Follow Up", "Connected On", "Source", "Job As Of"])
        for p in rows:
            lab, ex = labels[p.id], extra.get(p.id, {})
            parts = p.name.split()
            first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (p.name, "")
            sen = next((t.split(":", 1)[1] for t in lab.tags if t.startswith("seniority:")), "")
            w.writerow([first, last, p.emails[0] if p.emails else "", p.phones[0] if p.phones else "", p.company,
                        p.title, next((u for u in p.urls if "linkedin.com" in u), ""),
                        cat_label.get(lab.primary, lab.primary), sen, "; ".join(ex.get("tags", [])),
                        scores.get(p.id, [0])[0], ex.get("note", ""), ex.get("follow_up", ""), p.connected_on,
                        " + ".join(p.sources), p.job_as_of])

    by_id = {p.id: p for p in people}
    with open(os.path.join(out_dir, "changes.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["change", "name", "detail", "person_id"])
        if changes:
            for pid in changes["new"]:
                w.writerow(["new", by_id[pid].name if pid in by_id else "", "", pid])
            for pid, what in changes["changed"].items():
                w.writerow(["job change", by_id[pid].name if pid in by_id else "", what, pid])
            for name in changes["gone"]:
                w.writerow(["no longer in your exports", name, "", ""])

    with open(os.path.join(out_dir, "top_150.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "strength", "closeness", "name", "category", "company", "title", "why", "person_id"])
        for i, p in enumerate(top(people, scores, extras=extra), start=1):
            w.writerow([i, scores[p.id][0], band(scores[p.id][0]), p.name, cat_label.get(labels[p.id].primary, labels[p.id].primary),
                        p.company, p.title, "; ".join(scores[p.id][1]), p.id])

    for key in counts:
        fname = re.sub(r"[^a-z0-9]+", "_", key) + ".vcf"
        with open(os.path.join(out_dir, "by_category", fname), "w", encoding="utf-8", newline="") as f:
            for p in rows:
                if labels[p.id].primary == key:
                    f.write(vcard(p, cat_label.get(key, key), extra.get(p.id)))

    with open(os.path.join(out_dir, "google_import.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["First Name", "Last Name", "Organization Name", "Organization Title", "E-mail 1 - Value",
                    "E-mail 2 - Value", "Phone 1 - Value", "Phone 2 - Value", "Website 1 - Value", "Labels"])
        for p in rows:
            parts = p.name.split()
            first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (p.name, "")
            em, ph = p.emails + ["", ""], p.phones + ["", ""]
            w.writerow([first, last, p.company, p.title, em[0], em[1], ph[0], ph[1],
                        p.urls[0] if p.urls else "", f"CS: {cat_label.get(labels[p.id].primary)} ::: * myContacts"])

    with open(os.path.join(out_dir, "review.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["kind", "reason", "names", "ids"])
        for r in review:
            w.writerow([r["kind"], r["reason"], " | ".join(r["names"]), " ".join(r["ids"])])
    return counts
