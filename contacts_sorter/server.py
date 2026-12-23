"""Local dashboard: http://127.0.0.1:8766

Listens on 127.0.0.1 only. Rejects requests whose Host is not localhost (DNS rebinding) and
POSTs whose Origin is another site (a web page cannot start a sort or move a contact).
The page polls /api/events for the live run; no data leaves this machine except the
Claude calls made by classify.py.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import classify as cl
from . import demo, pipeline
from . import local_model, network, notes, outreach, score, strength
from . import profile as prof

STATIC = os.path.join(os.path.dirname(__file__), "dashboard")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml"}


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.run_id = 0
        self.events: list[dict] = []
        self.running = False
        self.log: list[str] = []

    def start(self):
        with self.lock:
            if self.running:
                return False
            self.run_id += 1
            self.events, self.log, self.running = [], [], True
            return True

    def emit(self, e: dict):
        with self.lock:
            e = dict(e, seq=len(self.events))
            self.events.append(e)

    def since(self, n: int) -> list[dict]:
        with self.lock:
            return self.events[n:]


class App:
    def __init__(self, root: str, categories_path: str, profile_path: str, demo_default: bool):
        self.root = root
        self.categories_path = categories_path
        self.profile_path = profile_path
        self.demo_default = demo_default
        self.job = Job()
        self.net_lock = threading.Lock()      # one networking change at a time: two tabs cannot overwrite each other
        self.mode = "demo" if demo_default else "real"

    def data_dir(self, mode=None):
        mode = mode or self.mode
        return os.path.join(self.root, "data", "demo") if mode == "demo" else os.path.join(self.root, "data")

    def categories(self):
        with open(self.categories_path, encoding="utf-8") as f:
            return json.load(f)

    def profile(self, mode):
        if mode == "demo":
            return demo.DEMO_PROFILE
        if os.path.exists(self.profile_path):
            with open(self.profile_path, encoding="utf-8") as f:
                return json.load(f)
        return {"region": "IN", "employers": [], "schools": []}

    def state(self) -> dict:
        st_path = os.path.join(self.data_dir(), "state.json")
        st = None
        if os.path.exists(st_path):
            with open(st_path, encoding="utf-8") as f:
                st = json.load(f)
        from .merge import Person
        people = [pipeline.person_view(Person.from_dict(d)) for d in st["people"]] if st else []
        return {
            "mode": self.mode, "categories": self.categories(), "running": self.job.running,
            "run_id": self.job.run_id, "people": people, "labels": st["labels"] if st else {},
            "review": len(st["review"]) if st else 0, "out": st.get("out") if st else None,
            "parts": (st or {}).get("parts", {}),
            "gold": self._gold_counts(st),
            "inputs": st.get("inputs") if st else [], "has_profile": os.path.exists(self.profile_path),
            **self._bookkeeping(st),
            "local_models": local_model.models(),
            "events": self._events(st),
            "changes": (st or {}).get("changes"), "sorted_at": (st or {}).get("sorted_at"),
            "views": self._views(),
            "claude_allowed": cl.claude_allowed([self.root, cl.REPO]),
        }

    def sort(self, body: dict):
        mode = "demo" if body.get("demo") else "real"
        inputs = [os.path.expanduser(p) for p in body.get("inputs", []) if p.strip()]
        if mode == "real" and not inputs:
            raise ValueError("Give the folder or .zip that holds your exports (LinkedIn, Google, phone, Outlook, Telegram or Facebook)")
        for p in inputs:
            if not os.path.exists(p):
                raise ValueError(f"Not found: {p}")
        use_claude = bool(body.get("use_claude"))
        local = body.get("local_model") or None
        if local and mode == "real" and local not in local_model.models():
            raise ValueError(f"The local model {local!r} is not installed in Ollama")
        if local and use_claude:
            raise ValueError("Choose Claude or the local model, not both")
        max_send = body.get("max_send")
        if max_send in ("", None):
            max_send = None
        elif not isinstance(max_send, int) or isinstance(max_send, bool) or not 1 <= max_send <= 100000:
            raise ValueError("The limit must be a whole number from 1 to 100000")
        if use_claude and mode == "real" and not cl.claude_allowed([self.root, cl.REPO]):
            raise ValueError(cl.OFF_MESSAGE)
        if not self.job.start():
            raise ValueError("A sort is already running")
        self.mode = mode
        data = self.data_dir(mode)

        def work():
            try:
                runner, ins, batch, claude_on, local_on = None, inputs, None, use_claude, local
                if mode == "demo":
                    # fictional contacts and a simulated Claude: nothing leaves the computer
                    ins = demo.write_exports(os.path.join(data, "exports"))
                    demo.seed_networking(data, ins)
                    runner, batch, claude_on, local_on = (demo.simulated_claude(float(os.environ.get("CS_DEMO_DELAY", 1.1))),
                                                          12, True, None)
                pipeline.run(ins, self.categories(), self.profile(mode), data, os.path.join(data, "out"),
                             use_claude=claude_on, local_model=local_on, runner=runner, emit=self.job.emit,
                             max_send=max_send if mode == "real" else None,
                             batch_size=batch,
                             log=lambda s: self.job.emit({"type": "log", "text": str(s)}))
            except (ValueError, cl.ClaudeError) as e:
                self.job.emit({"type": "error", "text": str(e)})
            except Exception as e:  # keep the server up and show the error on the page
                traceback.print_exc()
                self.job.emit({"type": "error", "text": f"{type(e).__name__}: {e}"})
            finally:
                self.job.running = False
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True, "run_id": self.job.run_id, "mode": mode}

    def get_profile(self) -> dict:
        return {"profile": prof.load(self.profile_path), "exists": os.path.exists(self.profile_path),
                "path": os.path.abspath(self.profile_path)}

    def save_profile(self, body: dict) -> dict:
        d = prof.clean(body.get("profile"), self.categories())
        prof.save(self.profile_path, d)
        return {"ok": True, "profile": d, "path": os.path.abspath(self.profile_path)}

    def _bookkeeping(self, st, ids=None) -> dict:
        """Your tags and notes, and relationship strength, for everyone (or the given ids)."""
        if not st:
            return {"ann": {}, "strength": {}}
        from .merge import Person
        from .rules import Label
        people = [Person.from_dict(d) for d in st["people"]]
        if ids is not None:
            people = [p for p in people if p.id in set(ids)]
        ex = pipeline.extras(people, self.data_dir())
        labels = {k: Label(**v) for k, v in st["labels"].items()}
        sc = strength.all_scores(people, labels, ex)
        if ids is not None:
            sc = {i: sc.get(i, [0, []]) for i in ids}
        return {"ann": ex, "strength": sc}

    def _after(self, ids) -> dict:
        st = pipeline._load(os.path.join(self.data_dir(), "state.json"))
        return self._bookkeeping(st, ids)["strength"]

    def _events(self, st) -> list[dict]:
        if not st:
            return []
        named = notes.load(self.data_dir())["events"]
        return [dict(b, name=named.get(b["key"], "")) for b in st.get("events", [])]

    VIEW_KEYS = {"name": str, "search": str, "tag": str, "low": bool, "from": str}

    def _views(self) -> list[dict]:
        return pipeline._load(os.path.join(self.data_dir(), "views.json"), [])

    def save_views(self, body: dict):
        views = body.get("views")
        if not isinstance(views, list) or len(views) > 50:
            raise ValueError("At most 50 saved views")
        clean = []
        for v in views:
            if not isinstance(v, dict):
                raise ValueError("Bad view")
            item = {k: v.get(k, False if t is bool else "") for k, t in self.VIEW_KEYS.items()}
            if any(not isinstance(item[k], t) for k, t in self.VIEW_KEYS.items()):
                raise ValueError("Bad view")
            item["name"] = " ".join(item["name"].split())[:60]
            if not item["name"] or any(len(item[k]) > 200 for k in ("search", "tag", "from")):
                raise ValueError("A view needs a name of up to 60 characters")
            clean.append(item)
        pipeline._save(os.path.join(self.data_dir(), "views.json"), clean)
        return {"ok": True, "views": clean}

    def _busy(self):
        if self.job.running:
            raise ValueError("Wait for the sort to finish")

    def move_many(self, body: dict):
        self._busy()
        n = pipeline.move_many(self.data_dir(), body.get("person_ids"), body.get("category", ""), self.categories())
        return {"ok": True, "moved": n, "strength": self._after(body["person_ids"])}

    def tag(self, body: dict):
        self._busy()
        n = pipeline.tag(self.data_dir(), body.get("person_ids"), body.get("add") or [], body.get("remove") or [],
                         self.categories())
        return {"ok": True, "tagged": n, "strength": self._after(body["person_ids"])}

    def note(self, body: dict):
        self._busy()
        v = pipeline.note(self.data_dir(), body.get("person_id", ""), body.get("text", ""), body.get("follow_up", ""),
                          self.categories())
        return {"ok": True, "ann": v, "strength": self._after([body["person_id"]])}

    def name_event(self, body: dict):
        self._busy()
        n = pipeline.name_event(self.data_dir(), body.get("key", ""), body.get("name", ""), self.categories(),
                                body.get("person_ids"))
        st = pipeline._load(os.path.join(self.data_dir(), "state.json"))
        ids = next((b["ids"] for b in st.get("events", []) if b["key"] == body.get("key")), [])
        return {"ok": True, "tagged": n, "strength": self._after(ids)}

    # ---------- duplicates ----------
    def _people(self):
        from .rules import Label
        st, people = pipeline._state(self.data_dir())
        return st, people, {k: Label(**v) for k, v in st["labels"].items()}

    def review(self) -> dict:
        st, people, _ = self._people()
        by = {p.id: p for p in people}
        items = []
        for r in st.get("review", []):
            if "key" not in r or not all(i in by for i in r["ids"]):
                continue                          # a sort from an older version: sort again to answer these
            items.append({"key": r["key"], "kind": r["kind"], "reason": r["reason"],
                          "people": [pipeline.person_view(by[i]) for i in r["ids"]]})
        return {"items": items, "common_names": st.get("common_names", 0)}

    def decide(self, body: dict):
        self._busy()
        res = pipeline.decide(self.data_dir(), body.get("key", ""), body.get("verdict", ""), self.categories(),
                              self.profile(self.mode))
        return {"ok": True, "people": res["people"], "review": res["review"]}

    def separate(self, body: dict):
        self._busy()
        res = pipeline.separate(self.data_dir(), body.get("person_id", ""), body.get("member", ""), self.categories(),
                                self.profile(self.mode))
        return {"ok": True, "people": res["people"], "review": res["review"]}

    # ---------- networking: local only, no model is ever called from here ----------
    def _net(self, today) -> tuple[network.Net, dict]:
        st, people, labels = self._people()
        ex = pipeline.extras(people, self.data_dir())
        log = outreach.load(self.data_dir())
        touched = {m for a in log["asks"] for m in a["members"]}
        asks = {}
        for p in people:
            if touched and not touched.isdisjoint(p.members):
                why = outreach.blocked(log["asks"], p.members, today)
                if why:
                    asks[p.id] = why
        parts = st.get("parts", {})
        names = {p.id: [parts[m][1] for m in p.members if m in parts] for p in people if len(p.members) > 1}
        return network.Net(people, labels, ex, strength.all_scores(people, labels, ex), asks, names), log

    @staticmethod
    def _find(net: network.Net, pid):
        p = next((x for x in net.people if x.id == pid), None)
        if not p:
            raise ValueError("No such person")
        return p

    def net_get(self, what: str) -> dict:
        today = dt.date.today()
        net, log = self._net(today)
        cfg = network.load(self.data_dir())
        if what == "closest":
            ranked = strength.top(net.people, net.scores, len(net.people), net.extras)
            marked = [p for p in net.people if net.rel(p).get("tier")]
            guesses = [p for p in ranked if strength.history_guess(net.labels.get(p.id)) and not net.rel(p).get("history")
                       and not net.rel(p).get("tier")]
            row = lambda p: net.row(p, why=net.scores.get(p.id, [0, []])[1], rel=net.rel(p),
                                    guess=strength.history_guess(net.labels.get(p.id)))
            return {"marked": [row(p) for p in sorted(marked, key=lambda p: -net.close(p))],
                    # people with a job first: family rarely needs marking to be found
                    "suggested": [row(p) for p in sorted((p for p in ranked if not net.rel(p).get("tier")),
                                                         key=lambda p: not (p.title or p.company))[:40]],
                    "guesses": [row(p) for p in guesses[:30]], "guesses_total": len(guesses),
                    "excluded": [row(p) for p in net.people if net.rel(p).get("exclude")]}
        if what == "who":
            return dict(network.who(net, cfg), config={k: cfg[k] for k in ("goal", "targets", "sign_off")},
                        goals={k: v[0] for k, v in network.GOALS.items()}, functions=network.FUNCTIONS,
                        levels=[x for x in network.LEVELS if x != "No title"])
        if what == "outreach":
            by = {m: p for p in net.people for m in p.members}
            items = []
            for a in log["asks"]:
                p = next((by[m] for m in a["members"] if m in by), None)
                x = a["follow"] or a
                items.append(dict(a, stage=outreach.stage(a, today), kind_label=outreach.KINDS[a["kind"]],
                                  text=x["message"], ok=x["approved"], checks=self._checks(net, p, a),
                                  person=net.row(p) if p else None, channels=outreach.channels(p) if p else [],
                                  link=outreach.link(p, a["channel"], x["message"]) if p else ""))
            return {"asks": items, "rate": outreach.reply_rate(log["asks"]), "queue_max": outreach.QUEUE_MAX,
                    "channels": outreach.CHANNELS, "outcomes": outreach.OUTCOMES, "today": today.isoformat()}
        if what == "intros":
            started = {i["key"] for i in log["intros"]}
            return {"pairs": [x for x in network.pairs(net) if x["key"] not in started],
                    "intros": [dict(i, text=outreach.intro_text(i, cfg["sign_off"]),
                                    asks={a["kind"]: outreach.stage(a, today) for a in log["asks"] if a.get("intro") == i["id"]})
                               for i in log["intros"]],
                    "recorded": sum(1 for p in net.people if net.rel(p).get("needs") or net.rel(p).get("offers"))}
        raise ValueError("Unknown page")

    @staticmethod
    def _senior(p) -> bool:
        from .rules import seniority
        return bool(p) and seniority(p.title) in ("Executive", "VP & director")

    def _checks(self, net, p, a) -> dict:
        return outreach.checks((a["follow"] or a)["message"], a["channel"], self._senior(p))

    def net_relate(self, body: dict):
        self._busy()
        with self.net_lock:
            n = pipeline.relate(self.data_dir(), body.get("person_ids"), body.get("changes"), self.categories())
            st = pipeline._load(os.path.join(self.data_dir(), "state.json"))
            res = self._bookkeeping(st, body["person_ids"])
        return {"ok": True, "changed": n, "strength": res["strength"],
                "rel": {i: res["ann"].get(i, {}).get("rel", {}) for i in body["person_ids"]}}

    def net_paths(self, body: dict):
        net, _ = self._net(dt.date.today())
        return network.paths(net, body.get("target", ""), body.get("company", ""), body.get("text", ""))

    def net_goal(self, body: dict):
        with self.net_lock:
            network.save(self.data_dir(), network.clean(body, network.load(self.data_dir())))
        return {"ok": True}

    def net_company(self, body: dict):
        with self.net_lock:
            network.save(self.data_dir(), network.answer(network.load(self.data_dir()), body.get("target"), body.get("company"),
                                                         body.get("verdict")))
        return {"ok": True}

    def net_ask(self, body: dict):
        """One step in a message's life: new, edit, approve, sent, unsend, follow_up, outcome, discard."""
        self._busy()
        today, act = dt.date.today(), body.get("act")
        with self.net_lock:
            net, d = self._net(today)
            a = None
            if act == "new":
                p = self._find(net, body.get("person_id"))
                a = outreach.create(d, p, body.get("kind", ""), body.get("channel", ""), body.get("reason") or "", body.get("ctx") or {},
                                    net.rel(p), network.load(self.data_dir())["sign_off"], today)
            else:
                a = outreach.get(d, body.get("id"))
                p = next((x for x in net.people if set(x.members) & set(a["members"])), None)
                if act == "edit":
                    outreach.edit(d, a["id"], body.get("message"), body.get("channel"), outreach.channels(p) if p else [a["channel"]])
                elif act == "approve":
                    outreach.approve(d, a["id"], body.get("message"), self._senior(p))
                elif act == "sent":
                    outreach.sent(d, a["id"], strength.band(net.close(p)) if p else "cold", today)
                elif act == "unsend":
                    outreach.unsend(d, a["id"], today)
                elif act == "follow_up":
                    outreach.follow_up(d, a["id"], today)
                elif act == "outcome":
                    outreach.outcome(d, a["id"], body.get("outcome"), today)
                elif act == "discard":
                    outreach.discard(d, a["id"])
                else:
                    raise ValueError("Unknown step")
            outreach.save(self.data_dir(), d)
        return {"ok": True, "id": a["id"]}

    def net_intro(self, body: dict):
        """Steps of an introduction: start, ask (draft the question to one side), answer, introduced, remove."""
        self._busy()
        today, act = dt.date.today(), body.get("act")
        with self.net_lock:
            net, d = self._net(today)
            if act == "start":
                x = next((x for x in network.pairs(net) if x["key"] == body.get("key")), None)
                if not x:
                    raise ValueError("That match is no longer there")
                outreach.start_intro(d, x["key"], self._find(net, x["needs"]["id"]), self._find(net, x["offers"]["id"]), x["topic"], today)
            elif act == "ask":
                i, side = outreach.get_intro(d, body.get("id")), body.get("side")
                outreach.may_ask(i, side)
                kind = "intro-offer" if side == "needs" else "intro-check"
                if any(a.get("intro") == i["id"] and a["kind"] == kind for a in d["asks"]):
                    raise ValueError("You already have that message under Outreach")
                p = next((x for x in net.people if set(x.members) & set(i[side]["members"])), None)
                if not p:
                    raise ValueError("They are no longer in your contacts")
                outreach.create(d, p, kind, body.get("channel", "") or next(iter(outreach.channels(p)), ""), "", {"topic": i["topic"]},
                                net.rel(p), network.load(self.data_dir())["sign_off"], today, intro=i["id"])
            elif act == "answer":
                outreach.answer_intro(d, body.get("id"), body.get("side"), body.get("yes"), today)
            else:
                outreach.finish_intro(d, body.get("id"), act)
            outreach.save(self.data_dir(), d)
        return {"ok": True}

    # ---------- accuracy scorecard ----------
    def _gold_counts(self, st) -> dict:
        if not st:
            return {"labelled": 0, "queued": 0}
        g = score.load_gold(self.data_dir())
        return {"labelled": len(g["labels"]), "queued": len(g["queue"])}

    def gold(self) -> dict:
        from .rules import Rules
        _, people, labels = self._people()
        g = score.load_gold(self.data_dir())
        q = score.queue(people, g)
        rules = Rules({}, self.categories())
        cats = [c for c in self.categories() if c["key"] != "unsorted"]
        # blind: the category the sorter gave is NOT sent, so it cannot anchor your answer
        items = [dict(pipeline.person_view(p), choices=[c["key"] for c in cats if rules.allowed(c["key"], p)])
                 for p in q[:50]]
        return {"items": items, "left": len(q), "labelled": sum(1 for p in people if score.gold_of(g, p)),
                "scorecard": score.scorecard(people, labels, g, self.categories())}

    def gold_sample(self, body: dict):
        self._busy()
        n = body.get("n", 200)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 2000:
            raise ValueError("Choose 1 to 2000 contacts to label")
        cat = body.get("category") or None
        if cat and cat not in {c["key"] for c in self.categories()}:
            raise ValueError(f"Unknown category {cat!r}")
        _, people, labels = self._people()
        g = score.load_gold(self.data_dir())
        added = score.sample(people, labels, g, n, cat)
        score.save_gold(self.data_dir(), g)
        return dict(self.gold(), added=added)

    def gold_label(self, body: dict):
        self._busy()
        _, people, _ = self._people()
        p = next((x for x in people if x.id == body.get("person_id")), None)
        if not p:
            raise ValueError("No such person")
        v = body.get("gold", "")
        if not isinstance(v, str):
            raise ValueError("Bad label")
        g = score.load_gold(self.data_dir())
        score.set_gold(g, p, v, {c["key"] for c in self.categories()})
        score.save_gold(self.data_dir(), g)
        return {"ok": True}

    def move(self, body: dict):
        p = pipeline.move(self.data_dir(), body.get("person_id", ""), body.get("category", ""), self.categories())
        return {"ok": True, "name": p.name, "strength": self._after([p.id])}


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost", "::1")

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode())

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            u = urlparse(self.path)
            if u.path == "/api/state":
                return self._json(app.state())
            if u.path == "/api/profile":
                return self._json(app.get_profile())
            if u.path in ("/api/review", "/api/gold"):
                try:
                    return self._json(app.review() if u.path == "/api/review" else app.gold())
                except ValueError as e:
                    return self._json({"ok": False, "error": str(e)}, 400)
            if u.path.startswith("/api/net/"):
                try:
                    return self._json(app.net_get(u.path[len("/api/net/"):]))
                except ValueError as e:
                    return self._json({"ok": False, "error": str(e)}, 400)
            if u.path == "/api/events":
                q = parse_qs(u.query)
                n = int(q.get("since", ["0"])[0])
                return self._json({"run_id": app.job.run_id, "running": app.job.running, "events": app.job.since(n)})
            name = "index.html" if u.path in ("/", "/index.html") else u.path.lstrip("/")
            path = os.path.normpath(os.path.join(STATIC, name))
            if not path.startswith(STATIC + os.sep) or not os.path.isfile(path):
                return self._send(404, b"not found", "text/plain")
            with open(path, "rb") as f:
                self._send(200, f.read(), TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost", "::1"):
                return self._send(403, b"forbidden", "text/plain")
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._send(415, b"json only", "text/plain")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                u = urlparse(self.path).path
                if u == "/api/sort":
                    return self._json(app.sort(body))
                if u == "/api/move":
                    return self._json(app.move(body))
                if u == "/api/profile":
                    return self._json(app.save_profile(body))
                routes = {"/api/views": app.save_views, "/api/move_many": app.move_many, "/api/tag": app.tag, "/api/note": app.note,
                          "/api/event": app.name_event, "/api/merge": app.decide, "/api/separate": app.separate,
                          "/api/gold/sample": app.gold_sample, "/api/gold/label": app.gold_label,
                          "/api/net/relate": app.net_relate, "/api/net/paths": app.net_paths, "/api/net/goal": app.net_goal,
                          "/api/net/company": app.net_company, "/api/net/ask": app.net_ask, "/api/net/intro": app.net_intro}
                if u in routes:
                    return self._json(routes[u](body))
                return self._send(404, b"not found", "text/plain")
            except ValueError as e:
                return self._json({"ok": False, "error": str(e)}, 400)
    return H


class ExclusiveServer(ThreadingHTTPServer):
    """Refuse to share the port with a running copy.

    Python's HTTPServer sets SO_REUSEADDR. On Windows that lets a second server bind a
    port another server is still listening on, so the browser can silently talk to an
    old copy; so on Windows we do not set it (Windows then refuses a duplicate listener).
    On Mac and Linux SO_REUSEADDR never allows two listeners, and it is what lets the
    server restart right after being closed, so we keep it there."""
    allow_reuse_address = os.name != "nt"


def serve(port=8766, open_browser=True, categories_path="categories.json", profile_path="profile.json",
          demo=False, root=None):
    app = App(root or os.getcwd(), categories_path, profile_path, demo)
    try:
        httpd = ExclusiveServer(("127.0.0.1", port), make_handler(app))
    except OSError:
        sys.exit(f"Port {port} is already in use, probably by another copy of the contacts sorter. "
                 f"Close that window (or its terminal) first, or run with PORT={port + 1}.")
    url = f"http://127.0.0.1:{port}/" + ("?demo=1" if demo else "")
    print(f"Contacts sorter dashboard: {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return httpd
