"""M0 gate: score the labels against a gold set the user labels by hand.

  gold-template  samples N people (stratified by source) into gold.csv with an empty `gold` column
  score          compares gold to rules-only and to rules + Claude, against the plan's thresholds

Thresholds (from the approved plan, section 8):
  accuracy on contacts not marked Unsorted        >= 0.90
  precision of high-confidence labels             >= 0.95
  LinkedIn rows with company or title, coverage   >= 0.60
  Claude must add >= 10 points of useful-correct rate over rules alone, or it is dropped.
"""
from __future__ import annotations

import csv
import random
from collections import Counter

from .merge import Person
from .rules import Label, Rules

THRESHOLDS = {"accuracy_on_sorted": 0.90, "high_precision": 0.95, "linkedin_job_coverage": 0.60}
CLAUDE_MIN_GAIN = 0.10


def gold_template(path: str, people: list[Person], n: int = 200, seed: int = 7) -> int:
    rng = random.Random(seed)
    by_src: dict[str, list[Person]] = {}
    for p in people:
        by_src.setdefault("+".join(p.sources), []).append(p)
    total = len(people)
    pick: list[Person] = []
    for src, ps in sorted(by_src.items()):
        k = max(1, round(n * len(ps) / total)) if total else 0
        pick += rng.sample(ps, min(k, len(ps)))
    rng.shuffle(pick)
    pick = pick[:n]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["person_id", "name", "company", "title", "sources", "gold"])
        for p in pick:
            w.writerow([p.id, p.name, p.company, p.title, "+".join(p.sources), ""])
    return len(pick)


def _metrics(gold: dict[str, str], pred: dict[str, Label], people: dict[str, Person]) -> dict:
    n = len(gold)
    sorted_ids = [i for i in gold if pred[i].primary != "unsorted"]
    correct_sorted = sum(pred[i].primary == gold[i] for i in sorted_ids)
    high = [i for i in gold if pred[i].confidence == "high" and pred[i].primary != "unsorted"]
    li_job = [i for i in gold if "linkedin" in people[i].sources and (people[i].company or people[i].title)]
    return {
        "n": n,
        "coverage": len(sorted_ids) / n if n else 0.0,
        "accuracy_on_sorted": correct_sorted / len(sorted_ids) if sorted_ids else 0.0,
        "high_precision": (sum(pred[i].primary == gold[i] for i in high) / len(high)) if high else None,
        "useful_correct_rate": correct_sorted / n if n else 0.0,
        "overall_accuracy": sum(pred[i].primary == gold[i] for i in gold) / n if n else 0.0,
        "linkedin_job_coverage": (sum(pred[i].primary != "unsorted" for i in li_job) / len(li_job)) if li_job else None,
        "confusions": Counter((gold[i], pred[i].primary) for i in sorted_ids if pred[i].primary != gold[i]).most_common(8),
    }


def score(gold_path: str, people: list[Person], labels: dict[str, Label], profile: dict,
          categories: list[dict]) -> dict:
    keys = {c["key"] for c in categories}
    by_id = {p.id: p for p in people}
    gold, bad = {}, []
    for row in csv.DictReader(open(gold_path, encoding="utf-8")):
        g = (row.get("gold") or "").strip()
        if not g:
            continue
        if g not in keys or row["person_id"] not in by_id:
            bad.append(f"{row.get('name')}: '{g}'")
            continue
        gold[row["person_id"]] = g
    rules = Rules(profile, categories, fallback=True)  # what a rules-only run gives
    rules_only = {i: (rules.label(by_id[i]) or Label("unsorted", "low", "", "rules")) for i in gold}
    combined = {i: labels[i] for i in gold if i in labels}
    missing = [i for i in gold if i not in labels]
    for i in missing:
        combined[i] = rules_only[i]
    r, c = _metrics(gold, rules_only, by_id), _metrics(gold, combined, by_id)
    checks = []
    for k, t in THRESHOLDS.items():
        v = c[k]
        checks.append((k, v, t, None if v is None else v >= t))
    gain = c["useful_correct_rate"] - r["useful_correct_rate"]
    checks.append(("claude_gain_points", gain, CLAUDE_MIN_GAIN, gain >= CLAUDE_MIN_GAIN))
    return {"rules_only": r, "rules_plus_claude": c, "checks": checks, "invalid_rows": bad,
            "unlabelled": len(missing)}


def report(res: dict) -> str:
    def pct(v):
        return "n/a" if v is None else f"{v * 100:.1f}%"
    r, c = res["rules_only"], res["rules_plus_claude"]
    out = [f"Gold rows scored: {c['n']}" + (f" ({len(res['invalid_rows'])} rows with an unknown category ignored)"
                                          if res["invalid_rows"] else "")]
    out.append(f"{'metric':28} {'rules only':>12} {'rules+Claude':>14}")
    for k in ("coverage", "accuracy_on_sorted", "high_precision", "useful_correct_rate", "overall_accuracy",
              "linkedin_job_coverage"):
        out.append(f"{k:28} {pct(r[k]):>12} {pct(c[k]):>14}")
    out.append("")
    out.append("Gate (rules+Claude):")
    for k, v, t, ok in res["checks"]:
        mark = "n/a " if ok is None else ("PASS" if ok else "FAIL")
        out.append(f"  {mark}  {k}: {pct(v)} (needs {pct(t)})")
    if c["confusions"]:
        out.append("Most common mistakes (gold -> predicted):")
        out += [f"  {g} -> {p}: {n}" for (g, p), n in c["confusions"]]
    return "\n".join(out)


# ---------- on-screen scorecard: blind labels kept in data/gold.json ----------
#
# Why stratified by predicted category: a plain random 200 gives a big category 60 labels
# and a small one 2, so per-category precision would be noise. Every category gets a floor
# of labels; the overall accuracy is then re-weighted by each category's real size.
# Labels are stored per source contact, so they survive re-runs. They are never sent anywhere.

import datetime as _dt
import json as _json
import math
import os as _os

CANT_TELL = "cant_tell"
TARGET = THRESHOLDS["accuracy_on_sorted"]
FLOOR = 10            # labels per category before spreading the rest by size
MIN_N = 5             # below this a category says "too few labels"
MIN_OVERALL = 30      # and the overall figure gives no verdict


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a proportion; honest at small n where k/n +- 2SE is not."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def gold_path(data_dir: str) -> str:
    return _os.path.join(data_dir, "gold.json")


def load_gold(data_dir: str) -> dict:
    p = gold_path(data_dir)
    d = {}
    if _os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            d = _json.load(f)
    return {"labels": d.get("labels", {}), "queue": d.get("queue", [])}


def save_gold(data_dir: str, g: dict) -> None:
    _os.makedirs(data_dir, exist_ok=True)
    tmp = gold_path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        _json.dump(g, f, indent=1, ensure_ascii=False)
    _os.replace(tmp, gold_path(data_dir))


def gold_of(g: dict, p: Person) -> str | None:
    return next((g["labels"][m] for m in p.members if m in g["labels"]), None)


def scorable(labels: dict[str, Label], pid: str) -> bool:
    """Your own moves are right by definition, so they are neither sampled nor scored."""
    lab = labels.get(pid)
    return bool(lab) and lab.by != "you"


def allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    """Floor per category, then the rest of the budget by size, never more than a category holds."""
    cats = [c for c, s in sizes.items() if s > 0]
    if not cats or n <= 0:
        return {}
    floor = min(FLOOR, max(1, n // len(cats)))
    out = {c: min(sizes[c], floor) for c in cats}
    left = n - sum(out.values())
    while left > 0:
        room = {c: sizes[c] - out[c] for c in cats if sizes[c] > out[c]}
        if not room:
            break
        total = sum(sizes[c] for c in room)
        step = {c: min(room[c], max(1, math.floor(left * sizes[c] / total))) for c in room}
        for c in sorted(step, key=lambda c: -sizes[c]):
            take = min(step[c], left)
            out[c] += take
            left -= take
            if left == 0:
                break
    return out


def sample(people: list[Person], labels: dict[str, Label], g: dict, n: int = 200,
           category: str | None = None, seed: int | None = None) -> int:
    """Add up to n people to the labelling queue, stratified by the category they were given.
    With category, only from that column (to tighten one category's range)."""
    rng = random.Random(seed)
    queued = set(g["queue"])
    strata: dict[str, list[Person]] = {}
    for p in people:
        if not scorable(labels, p.id) or gold_of(g, p) is not None or p.members[0] in queued:
            continue
        c = labels[p.id].primary
        if category and c != category:
            continue
        strata.setdefault(c, []).append(p)
    alloc = allocate({c: len(v) for c, v in strata.items()}, n)
    pick = []
    for c, k in alloc.items():
        pick += rng.sample(strata[c], k)
    rng.shuffle(pick)
    g["queue"] += [p.members[0] for p in pick]
    return len(pick)


def queue(people: list[Person], g: dict) -> list[Person]:
    """People still to label, in queue order. Queue entries are source contact ids, so the
    queue survives a re-sort; anyone no longer in the exports drops out."""
    by_member = {m: p for p in people for m in p.members}
    out, seen = [], set()
    for m in g["queue"]:
        p = by_member.get(m)
        if p and p.id not in seen and gold_of(g, p) is None:
            seen.add(p.id)
            out.append(p)
    return out


def set_gold(g: dict, p: Person, value: str, keys: set[str]) -> None:
    if value and value != CANT_TELL and (value not in keys or value == "unsorted"):
        raise ValueError(f"Unknown category {value!r}")
    for m in p.members:
        g["labels"].pop(m, None)
    if value:
        g["labels"][p.members[0]] = value
        g.setdefault("updated", _dt.datetime.now().isoformat(timespec="seconds"))


def _ac(k: int, n: int) -> float:
    return (k + 2) / (n + 4)


def verdict(lo: float, hi: float, n: int, target: float = TARGET, min_n: int = MIN_N) -> str:
    if n < min_n:
        return "too_few"
    if lo >= target:
        return "meets"
    if hi < target:
        return "below"
    return "unclear"


def scorecard(people: list[Person], labels: dict[str, Label], g: dict, categories: list[dict]) -> dict:
    names = {c["key"]: c["label"] for c in categories}
    size: Counter = Counter(labels[p.id].primary for p in people if scorable(labels, p.id))
    rows: dict[str, list[tuple[str, str]]] = {}
    cant, by_who = 0, {}
    for p in people:
        gv = gold_of(g, p)
        if gv is None or not scorable(labels, p.id):
            continue
        if gv == CANT_TELL:
            cant += 1
            continue
        lab = labels[p.id]
        rows.setdefault(lab.primary, []).append((gv, lab.by))
        if lab.primary != "unsorted":
            w = by_who.setdefault(lab.by, [0, 0])
            w[0] += gv == lab.primary
            w[1] += 1

    per = []
    for c in categories:
        k = c["key"]
        if k == "unsorted" or not size.get(k):
            continue
        r = rows.get(k, [])
        n, ok = len(r), sum(gv == k for gv, _ in r)
        lo, hi = wilson(ok, n)
        per.append({"key": k, "label": names[k], "size": size[k], "n": n, "correct": ok,
                    "precision": ok / n if n else None, "lo": lo, "hi": hi, "verdict": verdict(lo, hi, n)})

    # overall accuracy of sorted contacts: each category's precision weighted by its real size
    covered = [x for x in per if x["n"]]
    sorted_total = sum(x["size"] for x in per)
    w_total = sum(x["size"] for x in covered)
    overall = None
    if covered and w_total:
        est = sum(x["size"] * x["precision"] for x in covered) / w_total
        # Agresti-Coull (k+2)/(n+4) per category: a category at 10 of 10 is not certain, and the
        # plain p(1-p) would give it zero variance and a falsely narrow overall range.
        var = sum((x["size"] / w_total) ** 2 * _ac(x["correct"], x["n"]) * (1 - _ac(x["correct"], x["n"])) / (x["n"] + 4)
                  for x in covered)
        mid = sum(x["size"] * _ac(x["correct"], x["n"]) for x in covered) / w_total
        half = 1.96 * math.sqrt(var)
        lo, hi = max(0.0, mid - half), min(1.0, mid + half)
        n_all = sum(x["n"] for x in covered)
        overall = {"estimate": est, "lo": min(lo, est), "hi": max(hi, est), "n": n_all,
                   "share_covered": w_total / sorted_total if sorted_total else 0.0,
                   "verdict": verdict(min(lo, est), max(hi, est), n_all, min_n=MIN_OVERALL)}

    un = rows.get("unsorted", [])
    missed = sum(1 for gv, _ in un if gv != "unsorted")
    unsorted = {"size": size.get("unsorted", 0), "n": len(un), "could_sort": missed,
                "rate": missed / len(un) if un else None, **dict(zip(("lo", "hi"), wilson(missed, len(un))))}

    deciders = []
    for who, (ok, n) in sorted(by_who.items()):
        lo, hi = wilson(ok, n)
        deciders.append({"by": who, "n": n, "correct": ok, "precision": ok / n, "lo": lo, "hi": hi})

    conf = Counter((k, gv) for k, r in rows.items() if k != "unsorted" for gv, _ in r if gv != k)
    labelled = sum(len(r) for r in rows.values())
    return {"target": TARGET, "labelled": labelled, "cant_tell": cant, "overall": overall, "categories": per,
            "unsorted": unsorted, "deciders": deciders,
            "confusions": [{"given": names.get(a, a), "should_be": names.get(b, b), "n": n}
                           for (a, b), n in conf.most_common(8)]}


def scorecard_text(sc: dict) -> str:
    pct = lambda v: "n/a" if v is None else f"{v * 100:.0f}%"
    out = [f"Labelled {sc['labelled']} people ({sc['cant_tell']} marked can't tell, not scored)."]
    o = sc["overall"]
    if o:
        out.append(f"Sorted contacts correct: {pct(o['estimate'])} (95% range {pct(o['lo'])} to {pct(o['hi'])}), "
                   f"target {pct(sc['target'])}: {o['verdict'].replace('_', ' ')}. "
                   f"Covers categories holding {pct(o['share_covered'])} of sorted contacts.")
    out.append(f"{'category':28} {'size':>6} {'labelled':>8} {'precision':>9}  95% range     verdict")
    for x in sc["categories"]:
        out.append(f"{x['label'][:28]:28} {x['size']:>6} {x['n']:>8} {pct(x['precision']):>9}  "
                   f"{pct(x['lo']):>4} to {pct(x['hi']):>4}  {x['verdict'].replace('_', ' ')}")
    u = sc["unsorted"]
    if u["n"]:
        out.append(f"Unsorted that you could place: {u['could_sort']} of {u['n']} labelled ({pct(u['rate'])}).")
    for d in sc["deciders"]:
        out.append(f"Decided by {d['by']}: {pct(d['precision'])} right of {d['n']} (range {pct(d['lo'])} to {pct(d['hi'])})")
    if sc["confusions"]:
        out.append("Most common mistakes (given -> should be):")
        out += [f"  {c['given']} -> {c['should_be']}: {c['n']}" for c in sc["confusions"]]
    return "\n".join(out)
