"""Command line.

  python -m contacts_sorter sort exports/                 read, merge, sort by rules, write data/out/ (nothing sent)
  python -m contacts_sorter sort exports/ --with-claude   also ask Claude (off by default; needs settings.json)
  python -m contacts_sorter serve [--demo]                 live dashboard on http://127.0.0.1:8766
  python -m contacts_sorter preview                       print exactly what would be sent to Claude
  python -m contacts_sorter move <person_id> <category>   fix one label by hand (survives re-runs)
  python -m contacts_sorter gold-template --n 200         make gold.csv for you to label
  python -m contacts_sorter score gold.csv                M0 gate: rules vs rules+Claude
  python -m contacts_sorter scorecard                     per-category precision from labels made on screen
  python -m contacts_sorter duplicates                    list possible duplicates
  python -m contacts_sorter merge <key> same|different    answer one (remembered for future sorts)
  python -m contacts_sorter doctor                        check this computer can run it (writes nothing)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import classify as cl
from . import pipeline, score
from .merge import Person
from .minimize import payload_lines
from .rules import Label

ROOT = os.getcwd()
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _default(name: str) -> str:
    """Use the file in the current folder if there is one, else the repo's copy, so the
    commands work from any folder."""
    return name if os.path.exists(name) else os.path.join(REPO, name)
DATA = os.path.join(ROOT, "data")
STATE = os.path.join(DATA, "state.json")


def _load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def load_categories(path: str) -> list[dict]:
    cats = _load(path)
    if not cats:
        sys.exit(f"{path} is missing or empty")
    keys = [c["key"] for c in cats]
    if len(keys) != len(set(keys)) or "unsorted" not in keys:
        sys.exit(f"{path}: keys must be unique and include 'unsorted'")
    return cats


def load_profile(path: str | None) -> dict:
    if path and os.path.exists(path):
        return _load(path)
    if path and path != "profile.json":
        sys.exit(f"{path} not found")
    print("No profile.json: colleague and school rules are off. Copy profile.example.json to profile.json "
          "to turn them on.", file=sys.stderr)
    return {"region": "IN", "employers": [], "schools": []}


def cmd_sort(a):
    cats = load_categories(a.categories)
    profile = load_profile(a.profile)
    try:
        if a.with_claude and not cl.claude_allowed():
            raise cl.ClaudeError(cl.OFF_MESSAGE)
        res = pipeline.run(a.inputs, cats, profile, DATA, a.out, use_claude=a.with_claude, model=a.model,
                           local_model=a.local_model, max_send=a.max_send)
    except (ValueError, cl.ClaudeError) as e:
        sys.exit(str(e))
    names = {c["key"]: c["label"] for c in cats}
    print(f"\nWrote {os.path.join(a.out, 'sorted.csv')}" + (f" ({res['overrides']} of your manual moves applied)" if res["overrides"] else ""))
    for c in cats:
        if res["counts"].get(c["key"]):
            print(f"  {names[c['key']]:26} {res['counts'][c['key']]}")


def _state():
    st = _load(STATE)
    if not st:
        sys.exit("Run `sort` first.")
    people = [Person.from_dict(d) for d in st["people"]]
    return st, people


def cmd_preview(a):
    st, people = _state()
    machine = st["machine_labels"]
    sent = [p for p in people if machine.get(p.id, {}).get("by") != "rules"]
    lines, _ = payload_lines(sent[: a.n])
    print(f"# {len(sent)} contacts go to Claude. First {len(lines)}, exactly as sent:")
    print("\n".join(lines))


def cmd_move(a):
    cats = load_categories(a.categories)
    try:
        p = pipeline.move(DATA, a.person_id, a.category, cats)
    except ValueError as e:
        sys.exit(f"{e}. Categories: {', '.join(c['key'] for c in cats)}; person_id is the last column of sorted.csv")
    print(f"{p.name} -> {a.category}. Files in {DATA}/out updated.")


def cmd_serve(a):
    from . import server
    server.serve(port=a.port, open_browser=not a.no_browser, categories_path=a.categories,
                 profile_path=a.profile, demo=a.demo)


def cmd_gold(a):
    _, people = _state()
    n = score.gold_template(a.path, people, a.n)
    print(f"Wrote {a.path} with {n} people. Fill the `gold` column with a category key, then run `score {a.path}`.")


def cmd_score(a):
    st, people = _state()
    labels = {k: Label(**v) for k, v in st["machine_labels"].items()}
    res = score.score(a.gold, people, labels, load_profile(a.profile), load_categories(a.categories))
    print(score.report(res))


def cmd_scorecard(a):
    st, people = _state()
    labels = {k: Label(**v) for k, v in st["labels"].items()}
    g = score.load_gold(DATA)
    if not g["labels"]:
        sys.exit("No labels yet. Open the dashboard and press Check accuracy to label a sample.")
    print(score.scorecard_text(score.scorecard(people, labels, g, load_categories(a.categories))))


def cmd_duplicates(a):
    st, _ = _state()
    items = [r for r in st.get("review", []) if "key" in r]
    if not items:
        print("No possible duplicates" + (" (sort again to list them with this version)" if st.get("review") else ""))
    for r in items:
        print(f"{r['key']}  {' | '.join(r['names'])}  ({r['reason']})")


def cmd_merge(a):
    try:
        res = pipeline.decide(DATA, a.key, a.verdict, load_categories(a.categories), load_profile(a.profile))
    except ValueError as e:
        sys.exit(str(e))
    print(f"Done. {res['people']} people, {res['review']} possible duplicates left. Files in {DATA}/out updated.")


def cmd_doctor(a):
    from . import doctor
    sys.exit(doctor.main(port=a.port))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="contacts_sorter", description="Sort contacts into categories, locally.")
    ap.add_argument("--categories", default=_default("categories.json"))
    ap.add_argument("--profile", default="profile.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sort", help="read exports, merge, label, write files")
    s.add_argument("inputs", nargs="+", help="export files, .zip exports, or a folder of them (LinkedIn, Google, phone .vcf, Outlook CSV, Telegram result.json, Facebook JSON)")
    s.add_argument("--out", default=os.path.join("data", "out"))
    s.add_argument("--with-claude", action="store_true",
                   help="also send minimized contacts to Claude; refused unless settings.json allows it")
    s.add_argument("--rules-only", action="store_true", help="the default; kept for old scripts")
    s.add_argument("--max-send", type=int, metavar="N",
                   help="send at most N contacts to Claude or the local model; the rest stay Unsorted")
    s.add_argument("--local-model", metavar="NAME",
                   help="also ask a local Ollama model on this computer, e.g. llama3.2 (nothing leaves the machine)")
    s.add_argument("--model", default=cl.MODEL)
    s.set_defaults(fn=cmd_sort)
    s = sub.add_parser("serve", help="open the live dashboard on http://127.0.0.1:8766")
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8766)))
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--demo", action="store_true", help="fictional contacts and a simulated Claude")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("preview", help="print what would be sent to Claude")
    s.add_argument("--n", type=int, default=20)
    s.set_defaults(fn=cmd_preview)
    s = sub.add_parser("move", help="fix one label by hand")
    s.add_argument("person_id")
    s.add_argument("category")
    s.set_defaults(fn=cmd_move)
    s = sub.add_parser("gold-template", help="sample people for hand labelling")
    s.add_argument("--n", type=int, default=200)
    s.add_argument("--path", default="gold.csv")
    s.set_defaults(fn=cmd_gold)
    s = sub.add_parser("score", help="score labels against gold.csv")
    s.add_argument("gold")
    s.set_defaults(fn=cmd_score)
    s = sub.add_parser("scorecard", help="accuracy per category from your on-screen labels")
    s.set_defaults(fn=cmd_scorecard)
    s = sub.add_parser("duplicates", help="list possible duplicates")
    s.set_defaults(fn=cmd_duplicates)
    s = sub.add_parser("merge", help="answer a possible duplicate: same or different")
    s.add_argument("key")
    s.add_argument("verdict", choices=["same", "different"])
    s.set_defaults(fn=cmd_merge)
    s = sub.add_parser("doctor", help="check Python, packages, port and optional helpers")
    s.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8766)))
    s.set_defaults(fn=cmd_doctor)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
