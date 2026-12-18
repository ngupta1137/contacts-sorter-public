"""Label what the rules left, with Claude Code running headless on the user's own plan.

Mechanism
  - Payloads come only from minimize.py and pass minimize.assert_safe() before sending.
  - Batches of BATCH people, WORKERS in parallel, prompt on stdin (no argument-length limit).
  - `claude -p --tools "" --no-session-persistence --strict-mcp-config --setting-sources ""`:
    no tools, no MCP servers, no project settings, and no local transcript of contact data.
  - --json-schema asks for structured output; the text result is parsed as a fallback.
  - Every answer is validated: known ref, known category, confidence in high/medium/low.
    Evidence must be copied from that person's fields; if it is not found there the label
    is kept but marked low confidence ("evidence not found in fields").
  - Missing refs are re-asked up to RETRIES times; after that they are Unsorted.
  - Results are cached per person payload + categories + model, so re-runs only pay for changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from .merge import Person
from .minimize import assert_safe, payload
from .rules import Label, Rules, tags_for

BATCH = int(os.environ.get("CS_BATCH", 150))
WORKERS = int(os.environ.get("CS_WORKERS", 4))
RETRIES = 2
BACKOFF = float(os.environ.get("CS_BACKOFF", 8))
MODEL = os.environ.get("CS_MODEL", "sonnet")
CONF = {"high", "medium", "low"}
NO_ANSWER = "no valid answer"

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "ref": {"type": "string"},
            "primary": {"type": "string"},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
            "evidence": {"type": "string"},
            "industry": {"type": "string"},
        },
        "required": ["ref", "primary", "confidence", "evidence"],
    }}},
    "required": ["items"],
}

Runner = Callable[[str], str]


class ClaudeError(RuntimeError):
    pass


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = "settings.json"
OFF_MESSAGE = ("Claude is switched off, so no contact is sent anywhere. To allow it, create settings.json "
               'next to categories.json containing {"allow_claude": true}, then run with --with-claude.')


def claude_allowed(folders: list[str] | None = None) -> bool:
    """Claude is off unless a local settings.json says {"allow_claude": true}. The file is
    gitignored, so a fresh clone can never call Claude."""
    for d in folders or [os.getcwd(), REPO]:
        path = os.path.join(d, SETTINGS)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f).get("allow_claude") is True
            except (ValueError, OSError, AttributeError):
                return False
    return False


def claude_cli(model: str = MODEL, timeout: int = 900) -> Runner:
    # The only place this program starts `claude`. Hard gate: refuse unless allowed.
    if not claude_allowed():
        raise ClaudeError(OFF_MESSAGE)
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeError("The `claude` command was not found. Install Claude Code from claude.com/claude-code, "
                          "or leave Claude off (the default).")

    def run(prompt: str) -> str:
        r = subprocess.run(
            [exe, "-p", "--model", model, "--tools", "", "--no-session-persistence", "--strict-mcp-config",
             "--setting-sources", "", "--output-format", "json", "--json-schema", json.dumps(SCHEMA)],
            input=prompt, capture_output=True, text=True, timeout=timeout)
        return r.stdout or r.stderr
    return run


def build_prompt(lines: list[str], categories: list[dict], profile: dict) -> str:
    only = {("linkedin",): " (LinkedIn contacts only)", ("phone",): " (phone contacts only)"}
    cats = "\n".join(f"- {c['key']}: {c['label']}{only.get(tuple(c.get('sources') or ()), '')}. {c['rule']}"
                     for c in categories)
    cur = [e["name"] for e in profile.get("employers", []) if e.get("current")]
    past = [e["name"] for e in profile.get("employers", []) if not e.get("current")]
    schools = [s["name"] for s in profile.get("schools", [])]
    return f"""You sort one person's contacts into categories. Each line below is one contact as JSON.

About the user (the owner of these contacts):
- current employer: {", ".join(cur) or "not given"}
- past employers: {", ".join(past) or "not given"}
- schools: {", ".join(schools) or "not given"}

Categories (key: label. rule):
{cats}

Field meanings: "email_domains" are the domains of the contact's email addresses ("personal:" marks
webmail such as gmail.com). "connected" is the month they connected on LinkedIn. "labels" are labels
the user gave this contact in Google or Outlook. "sources" says where the contact came from: "linkedin"
contacts can only get categories not marked phone-only; "google", "phone", "outlook", "telegram" and
"facebook" contacts only categories not marked LinkedIn-only; a contact from both kinds can get any.
A "facebook" source means a Facebook friend, which is not by itself evidence of a close friendship.

Rules you must follow:
1. Decide only from the fields given. Do not use outside knowledge about real people.
2. Never infer anything from the apparent ethnicity, religion, gender, caste or nationality of a name.
3. "evidence" must be text copied exactly from one of that contact's field values, for example
   the title "Talent Acquisition Lead" or the name "Plumber Ramesh". No paraphrase.
4. If the fields do not clearly support a category, answer "unsorted" with confidence "low" and evidence "".
   A LinkedIn contact with only a name is unsorted. Unsorted is a correct answer, not a failure.
5. confidence: "high" when one field states it outright, "medium" when it is a reasonable reading,
   "low" otherwise.
6. "industry" (optional): one or two words for the contact's industry when company or title makes it clear.
7. Answer for every ref exactly once.

Contacts:
{chr(10).join(lines)}

Reply with JSON only: {{"items": [{{"ref": "c1", "primary": "<category key>", "confidence": "...", "evidence": "...", "industry": "..."}}]}}"""


def parse_items(raw: str) -> list[dict]:
    try:
        res = json.loads(raw)
    except ValueError:
        res = {"result": raw}
    if isinstance(res, dict) and res.get("is_error"):
        raise ClaudeError(str(res.get("result", "Claude returned an error"))[:300])
    data = res.get("structured_output") if isinstance(res, dict) else None
    if not data:
        text = res.get("result", "") if isinstance(res, dict) else str(res)
        if isinstance(text, (dict, list)):
            data = text
        else:
            m = re.search(r"\{.*\}", str(text), re.S)
            try:
                data = json.loads(m.group(0)) if m else {}
            except ValueError:
                data = {}
    items = data.get("items", []) if isinstance(data, dict) else data
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _norm(s: str) -> str:
    return " ".join(str(s).lower().split())


def _fields_text(d: dict) -> str:
    vals = []
    for k, v in d.items():
        if k == "ref":
            continue
        vals += v if isinstance(v, list) else [str(v)]
    return _norm(" | ".join(map(str, vals)))


def validate(item: dict, sent: dict, cat_keys: set[str]) -> Label | None:
    primary = str(item.get("primary", "")).strip()
    if primary not in cat_keys:
        return None
    conf = str(item.get("confidence", "low")).lower()
    conf = conf if conf in CONF else "low"
    ev = str(item.get("evidence", "")).strip()
    tags = []
    if item.get("industry") and primary != "unsorted":
        tags.append("industry:" + _norm(item["industry"])[:40])
    if primary == "unsorted":
        return Label("unsorted", "low", "", "claude", tags)
    if not ev:
        return Label("unsorted", "low", "no evidence given", "claude", tags)
    if _norm(ev) not in _fields_text(sent):
        return Label(primary, "low", f"evidence not found in fields: {ev}"[:200], "claude", tags)
    return Label(primary, conf, ev[:200], "claude", tags)


def cache_key(sent: dict, categories: list[dict], model: str, profile: dict) -> str:
    body = {k: v for k, v in sent.items() if k != "ref"}
    blob = json.dumps([body, categories, model, profile.get("employers"), profile.get("schools")], sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()


def classify(people: list[Person], categories: list[dict], profile: dict, runner: Runner | None = None,
             cache_dir: str | None = None, model: str = MODEL, log=lambda s: print(s, file=sys.stderr, flush=True),
             on_batch: Callable[[dict[str, Label]], None] | None = None,
             batch_size: int | None = None, workers: int | None = None, by: str = "claude") -> dict[str, Label]:
    """Returns person id -> Label for every person given. on_batch (optional) receives each
    batch's labels as soon as that batch is validated, for live progress. by is "claude" or
    "local" (a local model through Ollama, see local_model.py): it names who decided."""
    who = "Claude" if by == "claude" else "The local model"
    cat_keys = {c["key"] for c in categories}
    cache = {}
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "_", model)          # "llama3.2:3b" is not a Windows file name
    cache_path = os.path.join(cache_dir, f"{by}_{safe_model}.json") if cache_dir else None
    if cache_path and os.path.exists(cache_path):
        cache = json.load(open(cache_path))

    out: dict[str, Label] = {}
    todo: list[Person] = []
    keys: dict[str, str] = {}
    for p in people:
        k = cache_key(payload(p, "c0"), categories, model, profile)
        keys[p.id] = k
        if k in cache:
            out[p.id] = Label(**cache[k])
        else:
            todo.append(p)
    if todo:
        runner = runner or claude_cli(model)
    log(f"{who}: {len(out)} from cache, {len(todo)} to label in batches of {batch_size or BATCH}")
    by_id = {p.id: p for p in people}

    fits = Rules(profile, categories)

    def finish(labels: dict[str, Label]) -> dict[str, Label]:
        for pid, lab in labels.items():
            if lab.primary != "unsorted" and not fits.allowed(lab.primary, by_id[pid]):
                # e.g. "family" for a LinkedIn-only contact: not a category for that source
                labels[pid] = lab = Label("unsorted", "low", f"{who} chose {lab.primary}, which is not a "
                                          "category for this contact's source", by, lab.tags)
            lab.tags = list(dict.fromkeys(tags_for(by_id[pid], profile) + lab.tags))
            lab.by = by
        return labels

    if out and on_batch:
        on_batch(finish(dict(out)))

    def run_batch(batch: list[Person]) -> dict[str, Label]:
        got: dict[str, Label] = {}
        pending = batch
        errors = 0
        for attempt in range(RETRIES + 1):
            if not pending:
                break
            if attempt:
                time.sleep(BACKOFF * attempt)        # busy or rate-limited: wait, then ask again
            sent = {f"c{i}": payload(p, f"c{i}") for i, p in enumerate(pending, start=1)}
            refs = {f"c{i}": p for i, p in enumerate(pending, start=1)}
            lines = [json.dumps(d, ensure_ascii=False) for d in sent.values()]
            prompt = build_prompt(lines, categories, profile)
            assert_safe("\n".join(lines), pending)      # hard gate: raises, never sends
            try:
                items = parse_items(runner(prompt))
            except ClaudeError as e:
                log(f"  batch try {attempt + 1}: {e}")
                errors += 1
                items = []
            for it in items:
                ref = str(it.get("ref", ""))
                if ref in refs and refs[ref].id not in got:
                    lab = validate(it, sent[ref], cat_keys)
                    if lab:
                        got[refs[ref].id] = lab
            pending = [p for p in pending if p.id not in got]
            if pending and attempt < RETRIES:
                log(f"  re-asking for {len(pending)} contacts {who} skipped or answered badly")
        if errors == RETRIES + 1:
            # Every try failed (signed out, plan limit, outage): stop instead of filing everyone as Unsorted.
            raise ClaudeError(f"{who} failed on every try for a batch; nothing was labelled. Last error is above.")
        for p in pending:
            got[p.id] = Label("unsorted", "low", NO_ANSWER, by)
        return got

    size = batch_size or BATCH
    batches = [todo[i:i + size] for i in range(0, len(todo), size)]
    with ThreadPoolExecutor(max(1, workers or WORKERS)) as ex:
        futs = [ex.submit(run_batch, b) for b in batches]
        for n, f in enumerate(as_completed(futs), start=1):
            res = finish(f.result())
            out.update(res)
            log(f"  batch {n}/{len(batches)} done")
            if on_batch:
                on_batch(res)

    for pid, lab in out.items():
        if lab.evidence != NO_ANSWER:
            cache[keys[pid]] = lab.to_dict()
    if cache_path:
        os.makedirs(cache_dir, exist_ok=True)
        json.dump(cache, open(cache_path, "w"), indent=1)
    return out
