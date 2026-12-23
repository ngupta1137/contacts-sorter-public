"""Local model through a fake Ollama on 127.0.0.1, and relationship strength. Fictional data only."""
import csv
import datetime as dt
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from contacts_sorter import demo, local_model, pipeline, strength
from contacts_sorter.merge import Person
from contacts_sorter.rules import Label

ROOT = os.path.dirname(os.path.dirname(__file__))
CATS = json.load(open(os.path.join(ROOT, "categories.json")))


@pytest.fixture()
def ollama(monkeypatch):
    """A stand-in for Ollama: lists one model and answers every contact as industry_network,
    quoting the title or company as evidence."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, obj):
            b = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            self._send({"models": [{"name": "llama3.2:latest"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            lines = body["messages"][0]["content"].split("Contacts:\n", 1)[1].split("\n\nReply", 1)[0].splitlines()
            items = []
            for line in lines:
                d = json.loads(line)
                ev = d.get("title") or d.get("company") or ""
                items.append({"ref": d["ref"], "primary": "industry_network" if ev else "unsorted",
                              "confidence": "medium" if ev else "low", "evidence": ev})
            self._send({"message": {"role": "assistant", "content": json.dumps({"items": items})}, "done": True})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(local_model, "HOST", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:9")      # must be ignored
    monkeypatch.setenv("http_proxy", "http://proxy.invalid:9")
    yield seen
    srv.shutdown()


def test_refuses_anything_not_on_this_computer():
    with pytest.raises(local_model.LocalModelError, match="this computer"):
        local_model.runner("llama3.2", host="http://192.168.1.20:11434")
    assert local_model.models(host="http://ollama.example:11434") == []


def test_no_ollama_means_no_models():
    assert local_model.models(host="http://127.0.0.1:9") == []


def test_unknown_model_is_refused(ollama):
    with pytest.raises(local_model.LocalModelError, match="ollama pull mistral"):
        local_model.runner("mistral")


def test_model_name_without_tag_means_latest(ollama):
    # README tells people to run --local-model llama3.2; Ollama lists it as llama3.2:latest
    run = local_model.runner("llama3.2")
    run('Contacts:\n{"ref": "c1", "title": "Engineer"}\n\nReply')
    assert ollama[-1]["model"] == "llama3.2:latest"


def test_local_model_sorts_what_rules_leave(ollama, tmp_path):
    ins = demo.write_exports(str(tmp_path / "exports"))
    res = pipeline.run(ins, CATS, demo.DEMO_PROFILE, str(tmp_path / "data"), str(tmp_path / "out"),
                       local_model="llama3.2:latest", log=lambda s: None)
    by_local = [l for l in res["labels"].values() if l.by == "local"]
    assert by_local and any(l.primary == "industry_network" for l in by_local)
    body = ollama[0]
    assert body["stream"] is False and body["format"]["required"] == ["items"] and body["options"]["temperature"] == 0
    sent = "\n".join(b["messages"][0]["content"] for b in ollama)
    assert "@" not in sent.split("Contacts:")[1] and "555" not in sent           # same privacy gate as Claude
    assert os.path.exists(tmp_path / "data" / "local_llama3.2_latest.json")    # Windows-safe cache name
    with pytest.raises(ValueError, match="not both"):
        pipeline.run(ins, CATS, demo.DEMO_PROFILE, str(tmp_path / "d2"), str(tmp_path / "o2"), use_claude=True,
                     local_model="llama3.2:latest", log=lambda s: None)


# ---------- relationship strength ----------

def test_strength_points_and_reasons():
    today = dt.date(2026, 12, 15)
    p = Person(id="p", name="Asha Rao", sources=["linkedin", "google"], phones=["+12025550123"],
               groups=["* starred", "Mentors"], connected_on="2026-03-01", members=["m"])
    s, why = strength.score(p, Label("current_colleagues", "high", "", "you"),
                            {"tags": ["Mentor", "Summit", "Q1"], "note": "x", "follow_up": "2027-01-01"}, today)
    assert s == 90 and why[0] == "in your phone and on LinkedIn (+25)"
    assert not any("tag" in w or "note" in w or "follow" in w for w in why)      # bookkeeping is not closeness
    assert "connected on LinkedIn in the last year (+10)" in why
    bare = Person(id="q", name="B", sources=["linkedin"], connected_on="2015-01-01", members=["n"])
    assert strength.score(bare, Label("industry_network", "medium", "", "rules"), {}, today) == (0, [])
    mid = Person(id="r", name="C", sources=["linkedin"], connected_on="2024-06-01", members=["o"])
    assert strength.score(mid, None, {"note": "met at summit"}, today)[0] == 5


def test_top_150_file_and_ranking(tmp_path):
    ins = demo.write_exports(str(tmp_path / "exports"))
    data, out = str(tmp_path / "data"), str(tmp_path / "out")
    res = pipeline.run(ins, CATS, demo.DEMO_PROFILE, data, out, log=lambda s: None)
    rows = list(csv.DictReader(open(os.path.join(out, "top_150.csv"), encoding="utf-8")))
    assert 0 < len(rows) <= 150
    scores = [int(r["strength"]) for r in rows]
    assert scores == sorted(scores, reverse=True) and rows[0]["why"]
    # a note is bookkeeping and moves nobody; marking them close does
    nobody = next(p for p in res["people"] if strength.score(p, res["labels"][p.id], {})[0] == 0)
    pipeline.note(data, nobody.id, "Met at the summit", "2027-01-10", CATS)
    sorted_rows = {r["person_id"]: r for r in csv.DictReader(open(os.path.join(out, "sorted.csv"), encoding="utf-8"))}
    assert int(sorted_rows[nobody.id]["strength"]) == 0
    pipeline.relate(data, [nobody.id], {"tier": "close"}, CATS)
    rows = list(csv.DictReader(open(os.path.join(out, "top_150.csv"), encoding="utf-8")))
    row = next(r for r in rows if r["person_id"] == nobody.id)
    assert (row["strength"], row["closeness"], row["why"]) == ("90", "strong", "you marked them close")
    pipeline.relate(data, [nobody.id], {"exclude": True}, CATS)
    rows = list(csv.DictReader(open(os.path.join(out, "top_150.csv"), encoding="utf-8")))
    assert nobody.id not in {r["person_id"] for r in rows}
