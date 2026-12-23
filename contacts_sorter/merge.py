"""Merge the same person across files and sources.

Policy (a false merge is worse than a missed one):
  auto-merge  only on an exact shared key (E.164 phone, email, LinkedIn URL) AND names
              that could be the same person (normalize.names_compatible: a shared surname
              alone is not enough).
  review      exact key but conflicting names (shared landline, info@ inbox), and the same
              first and last name with no shared key (LinkedIn rows have no phone).
Nothing in review is merged until the person says so. Their answers ("same person",
"different people", "separate this one") are kept per source contact in
data/merge_decisions.json, so they survive re-runs and newer exports.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from . import normalize as nz
from .model import ADDRESS_BOOKS, Contact

MAX_NAME_GROUP = 4     # more people than this share a first and last name: too common to suggest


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
    job_as_of: str = ""              # how old a LinkedIn job is, see job_memory.py
    job_remembered: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Person":
        return cls(**d)


@dataclass
class MergeResult:
    people: list[Person]
    review: list[dict]          # {"key", "kind", "reason", "ids": [person ids], "names", "members": [[...], [...]]}
    common_names: int = 0       # name groups too large to suggest

    def summary(self, n_contacts: int) -> str:
        merged = n_contacts - len(self.people)
        extra = f"; {self.common_names} very common names not suggested" if self.common_names else ""
        return (f"{n_contacts} contacts -> {len(self.people)} people "
                f"({merged} merged, {len(self.review)} possible matches for review{extra})")


def empty_decisions() -> dict:
    return {"same": [], "different": []}


def review_key(a: list[str], b: list[str]) -> str:
    sides = sorted(["|".join(sorted(a)), "|".join(sorted(b))])
    return "r_" + hashlib.sha1("#".join(sides).encode()).hexdigest()[:12]


def keys_for(c: Contact, region: str) -> list[str]:
    ks = []
    for p in c.phones:
        e = nz.e164(p, region)
        if e:
            ks.append("tel:" + e)
    ks += ["mail:" + e for e in map(nz.email, c.emails) if e]
    ks += ["li:" + u for u in map(nz.linkedin_url, c.urls) if u]
    return ks


def merge(contacts: list[Contact], region: str = "IN", decisions: dict | None = None) -> MergeResult:
    decisions = decisions or empty_decisions()
    # The same LinkedIn row in a full and a reduced export shares one id: both copies stay in
    # `contacts` so neither's fields are lost, and they land in the same person.
    idx: dict[str, Contact] = {c.id: c for c in contacts}
    parent = {i: i for i in idx}
    names = {i: [idx[i].name] for i in idx}
    mem = {i: {i} for i in idx}
    different = [(set(a), set(b)) for a, b in decisions.get("different", [])]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def blocked(ra, rb) -> bool:
        A, B = mem[ra], mem[rb]
        return any((A & x and B & y) or (A & y and B & x) for x, y in different)

    def union(ra, rb):
        parent[rb] = ra
        names[ra] += names.pop(rb)
        mem[ra] |= mem.pop(rb)

    # 1. what the person confirmed as one person
    for group in decisions.get("same", []):
        ids = [i for i in group if i in idx]
        for other in ids[1:]:
            a, b = find(ids[0]), find(other)
            if a != b and not blocked(a, b):
                union(a, b)

    # 2. exact shared keys
    by_key: dict[str, list[str]] = defaultdict(list)
    for c in contacts:
        for k in dict.fromkeys(keys_for(c, region)):
            by_key[k].append(c.id)
    conflicts: list[tuple[str, str, str]] = []
    for k, ids in by_key.items():
        for other in ids[1:]:
            a, b = find(ids[0]), find(other)
            if a == b or blocked(a, b):
                continue
            if any(nz.names_compatible(x, y) for x in names[a] for y in names[b]):
                union(a, b)
            else:
                conflicts.append((ids[0], other, k.split(":")[0]))

    groups: dict[str, list[Contact]] = defaultdict(list)
    for c in contacts:
        groups[find(c.id)].append(c)
    people = [_person(members, region) for members in groups.values()]
    person_of = {m: p for p in people for m in p.members}

    review, seen = [], set()

    def suggest(kind, reason, pa: Person, pb: Person):
        if pa.id == pb.id:
            return
        key = review_key(pa.members, pb.members)
        if key in seen:
            return
        seen.add(key)
        review.append({"key": key, "kind": kind, "reason": reason, "ids": [pa.id, pb.id],
                       "names": [pa.name, pb.name], "members": [pa.members, pb.members]})

    label = {"tel": "phone number", "mail": "email", "li": "LinkedIn URL"}
    for a, b, k in conflicts:
        pa, pb = person_of[a], person_of[b]
        if not blocked(find(a), find(b)):
            suggest("shared_key", f"same {label.get(k, k)} but different names", pa, pb)

    # 3. same first and last name, no shared key: suggest, never merge
    by_name: dict[str, list[Person]] = defaultdict(list)
    for p in people:
        k = nz.first_last(p.name)
        if k:
            by_name[k].append(p)
    common = 0
    same_name = []
    for key, ps in by_name.items():
        if len(ps) < 2:
            continue
        if len(ps) > MAX_NAME_GROUP:
            common += 1
            continue
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                pa, pb = ps[i], ps[j]
                la = {nz.linkedin_url(u) for u in pa.urls} - {None}
                lb = {nz.linkedin_url(u) for u in pb.urls} - {None}
                if la and lb and not la & lb:
                    continue            # two different LinkedIn profiles are two people
                if pa.sources == pb.sources == ["facebook"]:
                    continue            # two entries in one friends list are two people
                if blocked(find(pa.members[0]), find(pb.members[0])):
                    continue
                same_co = bool(pa.company and pb.company and pa.company.strip().lower() == pb.company.strip().lower())
                same_name.append((not same_co, pa, pb, same_co))
    for _, pa, pb, same_co in sorted(same_name, key=lambda t: t[0]):
        suggest("same_name", "same name and same company, no shared phone, email or URL" if same_co
                else "same name, no shared phone, email or URL", pa, pb)

    return MergeResult(people, review, common)


def _person(members: list[Contact], region: str) -> Person:
    # LinkedIn usually has the current job; Google usually has the name the person uses.
    members = sorted(members, key=lambda c: (c.source not in ADDRESS_BOOKS, c.id))
    li = [c for c in members if c.source == "linkedin"]
    # Two full LinkedIn exports in one folder: the newer one has the current job.
    job_src = max((c for c in li if c.company or c.title), key=lambda c: c.job_as_of, default=None) or \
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

    ids = sorted({c.id for c in members})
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
        job_as_of=job_src.job_as_of if job_src else "",
        job_remembered=bool(job_src and job_src.job_remembered),
    )
