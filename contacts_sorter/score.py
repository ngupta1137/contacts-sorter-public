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
