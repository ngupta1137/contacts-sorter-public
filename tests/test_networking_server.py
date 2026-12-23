"""Networking through the real server: a whole journey, with every outside connection refused.
Fictional data only."""
import json
import os
import socket
import subprocess
import threading
import urllib.error

import pytest

from contacts_sorter import classify, local_model, pipeline
from test_server import base, call, wait_done  # noqa: F401  (base is a fixture)


@pytest.fixture()
def offline(monkeypatch):
    """Refuse any connection that is not this computer, any program start, and any model call."""
    tried = []
    real = socket.socket.connect

    def connect(self, addr):
        if self.family in (socket.AF_INET, socket.AF_INET6) and addr[0] not in ("127.0.0.1", "::1", "localhost"):
            tried.append(addr)
            raise OSError("outside connection refused by the test")
        return real(self, addr)

    def no(*a, **k):
        tried.append(a)
        raise AssertionError("not allowed in networking")

    monkeypatch.setattr(socket.socket, "connect", connect)
    yield tried, lambda: [monkeypatch.setattr(subprocess, "Popen", no), monkeypatch.setattr(classify, "classify", no),
                          monkeypatch.setattr(local_model, "runner", no)]
    assert tried == []


def ready(url):
    call(url + "/api/sort", {"demo": True})
    wait_done(url)


def refused(url, path, body):
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url + path, body)
    assert e.value.code == 400
    return json.loads(e.value.read())["error"]


def test_the_whole_journey_offline(base, offline):
    url, tmp = base
    ready(url)
    offline[1]()
    ask = lambda **b: call(url + "/api/net/ask", b)
    get = lambda what: call(url + "/api/net/" + what)

    # closest
    c = get("closest")
    assert len(c["marked"]) == 6 and c["suggested"][0]["company"]
    pid = next(p["id"] for p in c["suggested"] if "linkedin" in next(x for x in call(url + "/api/state")["people"] if x["id"] == p["id"])["sources"])
    r = call(url + "/api/net/relate", {"person_ids": [pid], "changes": {"tier": "close"}})
    assert r["strength"][pid][0] == 90 and r["rel"][pid] == {"tier": "close"}
    assert len(get("closest")["marked"]) == 7

    # who can help
    w = get("who")
    cov = {x["target"]: x["status"] for x in w["coverage"]}
    assert cov["Orbitly"] == "no path" and w["check"][0]["company"] == "Orbitly Cloud"
    call(url + "/api/net/company", {"target": "Orbitly", "company": "Orbitly Cloud", "verdict": "same"})
    w = get("who")
    assert {x["target"]: x["status"] for x in w["coverage"]}["Orbitly"] == "thin" and w["check"] == []
    person = w["lists"][0]["people"][0]

    # a path, then the message to the introducer
    p = call(url + "/api/net/paths", {"target": "Zed Novak", "company": "Tallgrass Labs", "text": person["name"]})
    assert p["people"][0]["id"] == person["id"]
    aid = ask(act="new", person_id=person["id"], kind="introduction", channel="linkedin", reason="", ctx={"target": "Zed Novak"})["id"]
    assert "in progress" in refused(url, "/api/net/ask", {"act": "new", "person_id": person["id"], "kind": "advice", "channel": "linkedin"})
    draft = get("outreach")["asks"][0]
    assert "Fill in" in refused(url, "/api/net/ask", {"act": "approve", "id": aid, "message": draft["text"]})
    ask(act="edit", id=aid, message="Would you ask Zed for me?", channel="linkedin")
    ask(act="approve", id=aid, message="Would you ask Zed for me?")
    a = get("outreach")["asks"][0]
    assert a["stage"] == "queued" and a["link"].startswith("https://www.linkedin.com/in/")
    ask(act="sent", id=aid)
    assert "Too soon" in refused(url, "/api/net/ask", {"act": "follow_up", "id": aid})
    assert "still open" in next(x for x in get("who")["lists"][0]["people"] if x["id"] == person["id"])["blocked"]
    ask(act="outcome", id=aid, outcome="warm")

    # an introduction between two contacts
    i = lambda **b: call(url + "/api/net/intro", b)
    pair = get("intros")["pairs"][0]
    i(act="start", key=pair["key"])
    iid = get("intros")["intros"][0]["id"]
    refused(url, "/api/net/intro", {"act": "ask", "id": iid, "side": "offers"})
    i(act="ask", id=iid, side="needs")
    i(act="answer", id=iid, side="needs", yes=True)
    i(act="answer", id=iid, side="offers", yes=True)
    done = get("intros")
    assert done["pairs"] == [] and pair["needs"]["name"] in done["intros"][0]["text"]
    i(act="introduced", id=iid)

    # a second sort keeps all of it, and none of it is in the exported files
    assert os.path.exists(tmp / "data" / "demo" / "outreach.json")
    for f in ("sorted.csv", "crm.csv", "google_import.csv"):
        text = (tmp / "data" / "demo" / "out" / f).read_text(encoding="utf-8")
        assert "hospital procurement" not in text and "Zed" not in text


def test_answers_survive_a_new_sort(base):
    url, _ = base
    ready(url)
    pid = call(url + "/api/net/closest")["suggested"][0]["id"]
    call(url + "/api/net/relate", {"person_ids": [pid], "changes": {"tier": "warm", "exclude": True}})
    ready(url)
    c = call(url + "/api/net/closest")
    assert pid in {p["id"] for p in c["excluded"]} and pid not in {p["id"] for p in c["suggested"]}


def test_two_tabs_cannot_overwrite_each_other(base):
    url, _ = base
    ready(url)
    ids = [p["id"] for p in call(url + "/api/net/closest")["suggested"][:12]]
    ts = [threading.Thread(target=call, args=(url + "/api/net/relate", {"person_ids": [i], "changes": {"tier": "warm"}})) for i in ids]
    [t.start() for t in ts], [t.join() for t in ts]
    assert set(ids) <= {p["id"] for p in call(url + "/api/net/closest")["marked"]}


def test_networking_data_never_reaches_a_model(base, monkeypatch):
    url, tmp = base
    ready(url)
    from contacts_sorter.minimize import payload_lines
    data = str(tmp / "data" / "demo")
    _, people = pipeline._state(data)
    lines, _ = payload_lines(people)
    sent = "\n".join(lines).lower()
    for private in ("procurement", "connector", "job_as_of", "job_remembered", "dormant", "willowmark"):
        assert private not in sent


def test_bad_requests_are_explained(base):
    url, _ = base
    refused(url, "/api/net/paths", {"target": "x"})            # nothing sorted yet
    ready(url)
    for path, body in [("/api/net/relate", {"person_ids": ["nope"], "changes": {"tier": "close"}}), ("/api/net/relate", {}),
                       ("/api/net/goal", {}), ("/api/net/company", {"target": "x"}), ("/api/net/ask", {"act": "boom", "id": "x"}),
                       ("/api/net/ask", {"act": "new", "person_id": "x"}), ("/api/net/intro", {"act": "introduced", "id": "x"}),
                       ("/api/net/paths", {"target": "Zed Novak", "text": 5})]:
        assert refused(url, path, body)
    with pytest.raises(urllib.error.HTTPError):
        call(url + "/api/net/nope")
