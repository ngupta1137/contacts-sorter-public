"""Your profile (profile.json): employers, schools, clients and your own keyword rules.

The dashboard form writes it through clean(), which checks every field, so a typo cannot
break a sort. The file stays on this computer and is gitignored.
"""
from __future__ import annotations

import json
import os
import re

LIMITS = {"employers": 50, "schools": 50, "keyword_rules": 200, "names": 20, "words": 100, "chars": 120}
YEARS = re.compile(r"^(19|20)\d{2}\s*-\s*((19|20)\d{2}|now|present)?$", re.I)
DOMAIN = re.compile(r"^@?([a-z0-9-]+\.)+[a-z]{2,}$", re.I)
EMPTY = {"region": "IN", "employers": [], "schools": [], "keyword_rules": []}


def _text(v) -> str:
    if not isinstance(v, str):
        raise ValueError("Every entry must be text")
    v = " ".join(v.split())
    if len(v) > LIMITS["chars"]:
        raise ValueError(f"'{v[:40]}...' is longer than {LIMITS['chars']} characters")
    return v


def _texts(v, cap: int) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError("Expected a list")
    out = []
    for x in v:
        x = _text(x)
        if x and x.lower() not in {o.lower() for o in out}:
            out.append(x)
    return out[:cap]


def _cat_key(name: str, categories: list[dict]) -> str:
    n = name.strip().lower()
    for c in categories:
        if n in (c["key"], c["key"].replace("_", " "), c["label"].lower()) and c["key"] != "unsorted":
            return c["key"]
    names = ", ".join(c["label"] for c in categories if c["key"] != "unsorted")
    raise ValueError(f"Unknown category '{name}'. Use one of: {names}")


def _years(v) -> str:
    """'2018-2021', '2018-' or '2018-now' (still there). Empty when not given."""
    v = _text(v or "")
    if not v:
        return ""
    if not YEARS.match(v):
        raise ValueError(f"Years '{v}' should look like 2018-2021, or 2018-now if you are still there")
    a, b = [x.strip() for x in v.split("-", 1)]
    if b.isdigit() and int(b) < int(a):
        raise ValueError(f"Years '{v}': the end is before the start")
    return f"{a}-{b if b.isdigit() else ''}"


def clean(d: dict, categories: list[dict]) -> dict:
    if not isinstance(d, dict):
        raise ValueError("Profile must be an object")
    region = _text(d.get("region") or "IN").upper()
    if not re.fullmatch(r"[A-Z]{2}", region):
        raise ValueError("Phone country must be a 2-letter code, for example IN or US")
    employers = []
    for e in (d.get("employers") or [])[:LIMITS["employers"]]:
        name = _text(e.get("name", ""))
        if not name:
            continue
        domains = [x.lstrip("@").lower() for x in _texts(e.get("domains"), LIMITS["names"])]
        if any(not DOMAIN.match(x) for x in domains):
            raise ValueError(f"'{name}': email domains look like company.com")
        item = {"name": name, "aliases": _texts(e.get("aliases"), LIMITS["names"]),
                "domains": domains, "current": bool(e.get("current"))}
        if _years(e.get("years")):
            item["years"] = _years(e.get("years"))
        employers.append(item)
    schools = []
    for s in (d.get("schools") or [])[:LIMITS["schools"]]:
        name = _text(s.get("name", ""))
        if name:
            item = {"name": name, "aliases": _texts(s.get("aliases"), LIMITS["names"])}
            if _years(s.get("years")):
                item["years"] = _years(s.get("years"))
            schools.append(item)
    rules = []
    for r in (d.get("keyword_rules") or [])[:LIMITS["keyword_rules"]]:
        words = [w for w in _texts(r.get("words"), LIMITS["words"]) if len(w) >= 2]
        if not words:
            continue
        rule = {"category": _cat_key(_text(r.get("category", "")), categories), "words": words}
        if r.get("from") in ("clients", "rules"):
            rule["from"] = r["from"]
        rules.append(rule)
    return {"region": region, "employers": employers, "schools": schools, "keyword_rules": rules}


def load(path: str) -> dict:
    if not os.path.exists(path):
        return dict(EMPTY)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path: str, d: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
