"""Merge the same person across files and sources.

Policy (a false merge is worse than a missed one):
  auto-merge  only on an exact shared key (E.164 phone, email, LinkedIn URL) AND names
              that could be the same person (normalize.names_compatible).
  review      exact key but conflicting names (shared landline, info@ inbox), and same
              full name across sources with no shared key (LinkedIn rows have no phone).
Nothing in review is merged until the person says so.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from . import normalize as nz
from .model import Contact


@dataclass
class Person:
    id: str
    name: str
    company: str = ""
    title: str = ""
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)      # E.164 where it parsed, raw otherwise
    urls: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    connected_on: str = ""
    members: list[str] = field(default_factory=list)      # Contact ids

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Person":
        return cls(**d)


@dataclass
class MergeResult:
    people: list[Person]
    review: list[dict]          # {"kind", "reason", "ids": [contact ids], "names": [...]}

    def summary(self, n_contacts: int) -> str:
        merged = n_contacts - len(self.people)
        return (f"{n_contacts} contacts -> {len(self.people)} people "
                f"({merged} merged automatically, {len(self.review)} possible matches for review)")


def keys_for(c: Contact, region: str) -> list[str]:
    ks = []
    for p in c.phones:
        e = nz.e164(p, region)
        if e:
            ks.append("tel:" + e)
    ks += ["mail:" + e for e in map(nz.email, c.emails) if e]
    ks += ["li:" + u for u in map(nz.linkedin_url, c.urls) if u]
    return ks


def merge(contacts: list[Contact], region: str = "IN") -> MergeResult:
    idx = {c.id: c for c in contacts}
    parent = {c.id: c.id for c in contacts}
    names = {c.id: [c.name] for c in contacts}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_key: dict[str, list[str]] = defaultdict(list)
    for c in contacts:
        for k in dict.fromkeys(keys_for(c, region)):
            by_key[k].append(c.id)

    review, conflicted = [], set()
    for k, ids in by_key.items():
        for other in ids[1:]:
            a, b = find(ids[0]), find(other)
            if a == b:
                continue
            if any(nz.names_compatible(x, y) for x in names[a] for y in names[b]):
                parent[b] = a
                names[a] += names.pop(b)
            else:
                pair = tuple(sorted((ids[0], other)))
                if pair not in conflicted:
                    conflicted.add(pair)
                    review.append({"kind": "shared_key", "reason": f"same {k.split(':')[0]} but different names",
                                   "ids": list(pair), "names": [idx[i].name for i in pair]})

    groups: dict[str, list[Contact]] = defaultdict(list)
    for c in contacts:
        groups[find(c.id)].append(c)

    people = [_person(members, region) for members in groups.values()]

    # Same full name, different sources, no shared key: suggest, never merge.
    by_name: dict[str, list[Person]] = defaultdict(list)
    for p in people:
        toks = nz.name_tokens(p.name)
        if len(toks) >= 2:
            by_name[" ".join(sorted(toks))].append(p)
    for key, ps in by_name.items():
        if len(ps) > 1 and len({s for p in ps for s in p.sources}) > 1:
            review.append({"kind": "same_name", "reason": "same name in different sources, no shared phone/email/URL",
                           "ids": [p.id for p in ps], "names": [p.name for p in ps]})

    return MergeResult(people, review)


def _person(members: list[Contact], region: str) -> Person:
    # LinkedIn usually has the current job; Google usually has the name the person uses.
    members = sorted(members, key=lambda c: (c.source not in ("google", "phone"), c.id))
    li = [c for c in members if c.source == "linkedin"]
    job_src = next((c for c in li if c.company or c.title), None) or \
        next((c for c in members if c.company or c.title), None)
    name = max((c.name for c in members), key=lambda n: (len(nz.name_tokens(n)), len(n)), default="")

    def union(attr, fn=lambda x: x):
        out = []
        for c in members:
            for v in getattr(c, attr):
                v = fn(v) or v
                if v not in out:
                    out.append(v)
        return out

    ids = sorted(c.id for c in members)
    return Person(
        id="p_" + hashlib.sha1("|".join(ids).encode()).hexdigest()[:10],
        name=name,
        company=job_src.company if job_src else "",
        title=job_src.title if job_src else "",
        emails=union("emails", nz.email),
        phones=union("phones", lambda p: nz.e164(p, region)),
        urls=union("urls"),
        groups=union("groups"),
        sources=sorted({c.source for c in members}),
        connected_on=next((c.connected_on for c in li if c.connected_on), ""),
        members=ids,
    )
