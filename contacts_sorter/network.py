"""Networking over the sorted contacts: target companies, who can help, introduction paths and
introductions worth offering. Pure functions over people, labels and closeness; server.py loads
and saves. No model, no lookups, nothing leaves this computer.

Every classification here comes from job-title words and is a guess for you to check. Every
list says how many contacts it could not judge.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from . import normalize as nz
from .merge import Person
from .rules import INVESTOR_TITLE, RECRUITER, Label, _match, seniority
from .strength import band

MAX_TARGETS, MAX_ALIASES, MAX_KEYWORDS = 50, 20, 20
MAX_MUTUALS_TEXT = 100_000
LEVELS = {"Entry": 0, "Mid-level": 1, "No title": 1, "Senior": 2, "Manager & lead": 3, "VP & director": 4, "Executive": 5}
FUNCTIONS = ["engineering", "product", "design", "sales", "marketing", "hr", "finance", "operations", "consulting", "academia"]

# help type -> (label, what to ask for)
HELP = {
    "referral": ("Referral", "a referral or internal introduction for a specific role"),
    "hiring-manager": ("Hiring manager", "a short conversation about what their team needs"),
    "insider": ("Insider view", "15 minutes on what the team and company are really like"),
    "advice": ("Advice", "career advice from someone a step ahead on this path"),
    "connector": ("Connector", "one specific introduction, with a note they can forward"),
    "expert": ("Expert", "feedback from what they know"),
    "customer": ("Customer", "try it and give honest feedback, or a discovery conversation"),
    "investor": ("Investor", "a short conversation, or who at the firm fits"),
    "candidate": ("Candidate", "whether they or someone they know might be interested"),
    "reconnect": ("Reconnect", "catch up, with no ask"),
}
GOALS = {
    "job": ("Find a job", ["referral", "hiring-manager", "insider", "advice", "connector"]),
    "advice": ("Get advice", ["advice", "insider", "expert", "connector"]),
    "pitch": ("Pitch or sell", ["customer", "expert", "connector", "investor"]),
    "investors": ("Raise money", ["investor", "connector", "advice"]),
    "hiring": ("Hire someone", ["connector", "candidate", "insider"]),
    "cofounder": ("Find a co-founder", ["candidate", "connector", "advice"]),
    "reconnect": ("Reconnect", ["reconnect"]),
}
EMPTY = {"goal": {"type": "job", "functions": [], "level": "Manager & lead", "keywords": []}, "targets": [], "answers": {},
         "sign_off": ""}


# ---------- goal and target companies (data/networking.json) ----------

def path(data_dir: str) -> str:
    return os.path.join(data_dir, "networking.json")


def load(data_dir: str) -> dict:
    d = {}
    if os.path.exists(path(data_dir)):
        with open(path(data_dir), encoding="utf-8") as f:
            d = json.load(f)
    return {**json.loads(json.dumps(EMPTY)), **d}


def save(data_dir: str, d: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path(data_dir))


def _words(v, cap: int, what: str) -> list[str]:
    if not isinstance(v, list):
        raise ValueError(f"{what} must be a list")
    out: list[str] = []
    for x in v:
        if not isinstance(x, str):
            raise ValueError(f"{what} must be text")
        x = " ".join(x.split())
        if len(x) > 120:
            raise ValueError(f"'{x[:40]}...' is longer than 120 characters")
        if x and x.lower() not in {o.lower() for o in out}:
            out.append(x)
    if len(out) > cap:
        raise ValueError(f"At most {cap} {what.lower()}")
    return out


def clean(d: dict, old: dict) -> dict:
    """Check the goal form. Your answers about company names are kept for targets that remain."""
    if not isinstance(d, dict) or not isinstance(d.get("goal"), dict) or not isinstance(d.get("targets"), list):
        raise ValueError("Give a goal and a list of target companies")
    g = d["goal"]
    if g.get("type") not in GOALS:
        raise ValueError("Choose a goal")
    fns = _words(g.get("functions") or [], len(FUNCTIONS), "Functions")
    if any(f not in FUNCTIONS for f in fns):
        raise ValueError("Functions must be from: " + ", ".join(FUNCTIONS))
    if g.get("level") not in LEVELS or g["level"] == "No title":
        raise ValueError("Choose a level")
    targets = []
    for t in d["targets"]:
        if not isinstance(t, dict):
            raise ValueError("Bad target company")
        names = _words([t.get("name", ""), *(t.get("aliases") or [])], MAX_ALIASES + 1, "Names for one company")
        if not names:
            continue
        if not norm_company(names[0]):
            raise ValueError(f"'{names[0]}' does not look like a company name")
        if norm_company(names[0]) not in {norm_company(x["name"]) for x in targets}:
            targets.append({"name": names[0], "aliases": names[1:]})
    if len(targets) > MAX_TARGETS:
        raise ValueError(f"At most {MAX_TARGETS} target companies")
    keep = {norm_company(t["name"]) for t in targets}
    sign = _words([d.get("sign_off") or ""], 1, "Sign-off")
    return {"goal": {"type": g["type"], "functions": fns, "level": g["level"],
                     "keywords": _words(g.get("keywords") or [], MAX_KEYWORDS, "Keywords")},
            "targets": targets, "answers": {k: v for k, v in old.get("answers", {}).items() if k in keep},
            "sign_off": sign[0] if sign else ""}


# ---------- company names ----------

SUFFIX = re.compile(r"\b(incorporated|inc|llc|llp|ltd|limited|corporation|corp|plc|gmbh|pvt|private|pte|pty)\b")


def norm_company(s: str) -> str:
    """'Contoso Retail Pvt. Ltd.' -> 'contoso retail'. Works for any script."""
    s = unicodedata.normalize("NFKD", s or "").lower().replace("&", " and ")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = " ".join(re.sub(r"[\W_]+", " ", s).split())
    return " ".join(SUFFIX.sub(" ", s).split()) or s


class Companies:
    """Matches a job's company to your targets.

    sure    the same name once case, punctuation, spaces and 'Ltd' are ignored, or an alias
    check   one name inside the other ('Contoso' / 'Contoso Foods'): might be another company,
            so it is listed for you to answer, and your answer is remembered
    """

    def __init__(self, targets: list[dict], answers: dict):
        # (words, words without spaces) for each name, worked out once: this runs per company times per target
        self.targets = [(t["name"], answers.get(norm_company(t["name"]), {}),
                         [(n, n.replace(" ", "")) for n in map(norm_company, [t["name"], *t.get("aliases", [])]) if n])
                        for t in targets]
        self.seen: dict[str, tuple[list[str], list[str]]] = {}

    def match(self, company: str) -> tuple[list[str], list[str]]:
        if company not in self.seen:
            self.seen[company] = self._match(company)
        return self.seen[company]

    def _match(self, company: str) -> tuple[list[str], list[str]]:
        c = norm_company(company)
        sure, check = [], []
        if not c:
            return sure, check
        cj = c.replace(" ", "")
        for name, answers, forms in self.targets:
            ans = answers.get(c)
            if ans == "same" or any(cj == fj for _, fj in forms):
                sure.append(name)
            elif ans != "different" and any(_inside(f, fj, c, cj) or _inside(c, cj, f, fj) for f, fj in forms):
                check.append(name)
        return sure, check


def _inside(a: str, aj: str, b: str, bj: str) -> bool:
    """a is whole words inside b, or b starts with a once spaces go ('jp morgan' / 'jpmorgan chase')."""
    if len(aj) < 3 or aj not in bj:
        return False
    return f" {a} " in f" {b} " or (len(a) >= 6 and bj.startswith(aj))


# ---------- the network, read once per request ----------

@dataclass
class Net:
    people: list[Person]
    labels: dict[str, Label]
    extras: dict[str, dict]
    scores: dict[str, list]
    asks: dict[str, str] = field(default_factory=dict)      # person id -> why they cannot be asked now
    names: dict[str, list[str]] = field(default_factory=dict)   # person id -> other names from merged contacts

    def rel(self, p: Person) -> dict:
        return self.extras.get(p.id, {}).get("rel", {})

    def close(self, p: Person) -> int:
        return self.scores.get(p.id, [0])[0]

    def row(self, p: Person, **more) -> dict:
        s = self.close(p)
        return {"id": p.id, "name": p.name, "title": p.title, "company": p.company, "job_as_of": p.job_as_of,
                "job_remembered": p.job_remembered, "closeness": s, "band": band(s),
                "blocked": self.asks.get(p.id, ""), **more}


# ---------- who can help ----------

def _facts(net: Net, p: Person, cos: Companies, goal: dict) -> dict:
    lab, rel, title = net.labels.get(p.id), net.rel(p), p.title or ""
    cur, check = cos.match(p.company)
    past = list(dict.fromkeys(t for x in rel.get("past_companies", []) for t in cos.match(x)[0]))
    fn = next((t[9:] for t in (lab.tags if lab else []) if t.startswith("function:")), "")
    text = f"{title} | {p.company} | {rel.get('offers', '')}"
    level = seniority(title)
    cat = lab.primary if lab else ""
    return {"cur": cur, "past": [t for t in past if t not in cur], "check": check, "function": fn,
            "fmatch": bool(fn) and fn in goal["functions"], "kw": [k for k in goal["keywords"] if _match(text, [k])],
            "level": level, "rank": LEVELS[level], "investor": cat == "investors" or bool(INVESTOR_TITLE.search(title)),
            "recruiter": cat == "recruiters" or bool(RECRUITER.search(title)), "founder": cat == "founders_execs",
            "job": bool(title or p.company)}


def helps(f: dict, rel: dict, close: int, goal: dict) -> dict[str, tuple[int, str]]:
    """help type -> (relevance 0-100, reason). Entry rules are deliberate gates: a referral from
    someone who barely knows you is not offered, whatever their job."""
    out: dict[str, tuple[int, str]] = {}
    tie, kind = band(close), goal["type"]
    at = f"works at {f['cur'][0]}" if f["cur"] else f"used to work at {f['past'][0]}" if f["past"] else ""
    if f["cur"] and close >= 45 and 1 <= f["rank"] < 5:
        out["referral"] = (90 if f["fmatch"] else 70, f"{at}, {tie} tie")
    if f["cur"] and f["fmatch"] and f["rank"] >= 3:
        out["hiring-manager"] = (95, f"{f['level']} in {f['function']} at {f['cur'][0]}")
    if at:
        out["insider"] = (80 if f["cur"] else 60, at)
    elif f["fmatch"] and f["kw"]:
        out["insider"] = (60, f"{f['function']}, {', '.join(f['kw'])}")
    if (f["fmatch"] or f["kw"]) and f["rank"] >= max(LEVELS[goal["level"]], 3) and close >= 25:
        known = rel.get("history") == "confirmed"
        out["advice"] = (85 if known else 70, f"{f['level']} in {f['function'] or ', '.join(f['kw'])}"
                         + (", shared history" if known else ""))
    if rel.get("connector"):
        out["connector"] = (85, "you marked them as a connector")
    elif close >= 45 and (f["recruiter"] or f["investor"] or f["founder"] or f["rank"] >= 4):
        what = "recruiter" if f["recruiter"] else "investor" if f["investor"] else "founder or executive" if f["founder"] else f["level"]
        out["connector"] = (60, f"{what}, {tie} tie")
    if f["kw"]:
        out["expert"] = (60 + 10 * min(len(f["kw"]), 3), "works on " + ", ".join(f["kw"]))
    if kind == "pitch" and (f["fmatch"] or f["kw"]) and not f["investor"] and f["rank"] > 0:
        out["customer"] = (90 if f["fmatch"] and f["kw"] else 70, ", ".join(x for x in [f["function"], *f["kw"]] if x))
    if f["investor"]:
        out["investor"] = (90 if f["kw"] else 70, "investor" + (f", {', '.join(f['kw'])}" if f["kw"] else ""))
    if kind in ("hiring", "cofounder") and f["fmatch"] and not f["investor"]:
        out["candidate"] = (85 if f["kw"] else 70, f"{f['level']} in {f['function']}")
    if kind == "reconnect" and tie in ("medium", "weak") and (rel.get("history") == "confirmed" or rel.get("tier")):
        out["reconnect"] = (70, "you know them, and it has gone quiet" if rel.get("tier") in ("dormant", "weak")
                            else rel.get("shared") or "shared history")
    return out


def who(net: Net, cfg: dict, top: int = 25) -> dict:
    """Lists per kind of help, ordered 55% closeness and 45% relevance, both shown."""
    goal, cos = cfg["goal"], Companies(cfg["targets"], cfg["answers"])
    order = GOALS[goal["type"]][1]
    buckets: dict[str, list] = defaultdict(list)
    kinds: dict[str, list[str]] = {}
    cover = {t["name"]: {"now": 0, "before": 0, "strong": 0, "medium": 0, "weak": 0, "best": None} for t in cfg["targets"]}
    checks: dict[tuple[str, str], int] = defaultdict(int)
    no_job = excluded = 0
    for p in net.people:
        rel = net.rel(p)
        if rel.get("exclude"):
            excluded += 1
            continue
        f, s = _facts(net, p, cos, goal), net.close(p)
        if not f["job"]:
            no_job += 1
        for t in f["check"]:
            checks[(t, p.company)] += 1
        for t, when in [(t, "now") for t in f["cur"]] + [(t, "before") for t in f["past"]]:
            c = cover[t]
            c[when] += 1
            c[{"strong": "strong", "medium": "medium"}.get(band(s), "weak")] += 1
            if not c["best"] or s > c["best"]["closeness"]:
                c["best"] = net.row(p)
        got = {k: v for k, v in helps(f, rel, s, goal).items() if k in order}
        kinds[p.id] = list(got)
        for k, (relevance, why) in got.items():
            buckets[k].append((0.55 * s + 0.45 * relevance, p, relevance, why, (f["cur"] + f["past"] + [p.company])[0]))
    lists = []
    for k in order:
        rows = sorted(buckets[k], key=lambda r: (-r[0], r[1].name.lower()))
        lists.append({"kind": k, "label": HELP[k][0], "ask": HELP[k][1], "total": len(rows), "people": [
            net.row(p, rank=round(sc), relevance=rv, why=why, at=at, also=[HELP[x][0] for x in kinds[p.id] if x != k])
            for sc, p, rv, why, at in rows[:top]]})
    status = lambda c: "covered" if c["strong"] else "thin" if c["medium"] else "weak only" if c["weak"] else "no path"
    return {"lists": lists, "coverage": [dict(c, target=t, status=status(c)) for t, c in cover.items()],
            "check": [{"target": t, "company": c, "n": n} for (t, c), n in sorted(checks.items(), key=lambda x: -x[1])[:100]],
            "no_job": no_job, "excluded": excluded, "total": len(net.people)}


def answer(cfg: dict, target: str, company: str, verdict: str) -> dict:
    """Remember whether a similar company name is the target or another company."""
    t, c = norm_company(target if isinstance(target, str) else ""), norm_company(company if isinstance(company, str) else "")
    if t not in {norm_company(x["name"]) for x in cfg["targets"]} or not c:
        raise ValueError("That company is no longer in your targets")
    if verdict not in ("same", "different"):
        raise ValueError("Answer 'same' or 'different'")
    cfg["answers"].setdefault(t, {})[c] = verdict
    return cfg


# ---------- introduction paths ----------

NOISE = re.compile(r"\b(at|and|of|the|for|in|mutual|connections?|message|degree|follow(ers|ing)?|view|profile|connect|"
                   r"1st|2nd|3rd|engineer|manager|director|president|officer|founder|consultant|analyst|developer|"
                   r"designer|recruiter|lead|head|student|professor|specialist|area|region)\b", re.I)


def _pasted_names(text: str) -> list[str]:
    """Names out of whatever was pasted: one per line, or 'A, B and 12 other mutual connections'."""
    out: list[str] = []
    for line in text.splitlines():
        line = re.sub(r"\([^)]*\)", " ", line)
        line = re.sub(r"\b(and )?\d+ (other )?(mutual )?connections?\b|\b(are|is a) mutual connections?\b", " ", line, flags=re.I)
        for part in re.split(r"[,;•·|\t]|\s+and\s+", line):
            part = " ".join(part.split())
            if part and part not in out:
                out.append(part)
    return out


def paths(net: Net, target: str, company: str, text: str) -> dict:
    """Rank the mutual connections you pasted by how well placed they are to introduce you."""
    for v, what, cap in ((target, "The person's name", 200), (company, "The company", 200), (text, "The list", MAX_MUTUALS_TEXT)):
        if not isinstance(v, str) or len(v) > cap:
            raise ValueError(f"{what} is missing or too long")
    target, company = " ".join(target.split()), " ".join(company.split())
    if not target:
        raise ValueError("Who do you want to meet?")
    exact, loose = defaultdict(list), defaultdict(list)
    for p in net.people:
        for n in dict.fromkeys([p.name, *net.names.get(p.id, [])]):
            toks = nz.name_tokens(n)
            if len(toks) >= 2:
                if p not in exact[" ".join(toks)]:
                    exact[" ".join(toks)].append(p)
                if p not in loose[f"{toks[0]} {toks[-1]}"]:
                    loose[f"{toks[0]} {toks[-1]}"].append(p)

    def find(name: str) -> tuple[list[Person], bool]:
        toks = nz.name_tokens(name)
        if len(toks) < 2:
            return [], False
        hit = exact.get(" ".join(toks))
        near = not hit
        hit = hit or loose.get(f"{toks[0]} {toks[-1]}", [])
        return [p for p in hit if "linkedin" in p.sources] or hit, near      # mutuals are LinkedIn connections

    cos = Companies([{"name": company}] if company else [], {})
    direct = [net.row(p) for p in find(target)[0]]
    direct_ids = {d["id"] for d in direct}
    rows, unmatched, done, left_out = [], [], set(), 0
    for name in _pasted_names(text):
        hit, near = find(name)
        if not hit:
            toks = nz.name_tokens(name)
            if 2 <= len(toks) <= 4 and not NOISE.search(name) and not re.search(r"\d", name):
                unmatched.append(name)
            continue
        for p in hit:
            if p.id in done or p.id in direct_ids:
                continue
            done.add(p.id)
            if net.rel(p).get("exclude"):
                left_out += 1
                continue
            s, why = net.close(p), []
            sure, check = cos.match(p.company)
            bonus = 0
            if sure:
                bonus, why = 15, [f"works at {company} (+15)"]
            elif check:
                why = [f"works at {p.company}: the same company?"]
            if net.rel(p).get("history") == "confirmed":
                bonus += 10
                why.append("shared history you confirmed (+10)")
            rows.append(net.row(p, rank=min(100, s + bonus), why=why, reasons=net.scores.get(p.id, [0, []])[1],
                                group=" ".join(nz.name_tokens(name)), namesakes=len(hit), near=near))
    rows.sort(key=lambda r: (-r["rank"], r["name"].lower()))
    return {"target": target, "company": company, "direct": direct, "people": rows, "unmatched": unmatched[:50],
            "left_out": left_out, "weak": bool(rows) and max(r["closeness"] for r in rows) < 45}


# ---------- introductions worth offering ----------

GENERIC = set("a an and the for with help someone somebody people advice intro intros introduction introductions feedback "
              "looking need needs needing about into from who can could want wants get find finding new good great more some "
              "any his her their to of in on at or by is are be my me you your team teams work works working know knows "
              "person contact contacts share sharing offer offers offering experience expert experts".split())


def _topics(s: str) -> dict[str, str]:
    """stem -> word. 'architects' and 'architect' meet; generic words never match."""
    out = {}
    for w in re.findall(r"[^\W\d_][\w\-+#.]*", (s or "").lower()):
        w = w.strip(".-")
        if len(w) >= 2 and w not in GENERIC:
            out.setdefault(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w, w)
    return out


def pair_key(a: Person, b: Person) -> str:
    """Stable for as long as each side keeps at least its first source contact."""
    return f"{min(a.members)}>{min(b.members)}"


def pairs(net: Net, cap: int = 50) -> list[dict]:
    """A needs something B offers. Skips people at the same company: they can already talk."""
    live = [p for p in net.people if net.rel(p) and not net.rel(p).get("exclude")]
    offers = [(p, _topics(net.rel(p).get("offers", ""))) for p in live if net.rel(p).get("offers")]
    out = []
    for a in live:
        need = _topics(net.rel(a).get("needs", ""))
        if not need:
            continue
        for b, off in offers:
            shared = [need[k] for k in need if k in off]
            if a.id == b.id or not shared:
                continue
            if a.company and b.company and norm_company(a.company) == norm_company(b.company):
                continue
            out.append({"key": pair_key(a, b), "topic": ", ".join(shared), "rank": len(shared) * 20 + (net.close(a) + net.close(b)) / 10,
                        "needs": net.row(a, text=net.rel(a)["needs"]), "offers": net.row(b, text=net.rel(b)["offers"])})
    out.sort(key=lambda r: (-r["rank"], r["needs"]["name"].lower(), r["offers"]["name"].lower()))
    return out[:cap]
