"""Dashboard server: demo run end to end, manual move, and the localhost-only guards."""
import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from contacts_sorter import server

ROOT = os.path.dirname(os.path.dirname(__file__))


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CS_DEMO_DELAY", "0")
    shutil.copy(os.path.join(ROOT, "categories.json"), tmp_path / "categories.json")
    app = server.App(str(tmp_path), str(tmp_path / "categories.json"), str(tmp_path / "profile.json"), False)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", tmp_path
    httpd.shutdown()


def call(url, body=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=h)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def wait_done(url):
    for _ in range(200):
        ev = call(url + "/api/events?since=0")
        if not ev["running"] and any(e["type"] in ("done", "error") for e in ev["events"]):
            return ev["events"]
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_demo_run_streams_labels_then_move(base):
    url, tmp = base
    assert call(url + "/api/sort", {"demo": True})["mode"] == "demo"
    events = wait_done(url)
    kinds = [e["type"] for e in events]
    assert "error" not in kinds, [e for e in events if e["type"] == "error"]
    people = next(e for e in events if e["type"] == "people")["people"]
    labelled = {}
    for e in events:
        if e["type"] == "labels":
            labelled.update(e["labels"])
    assert set(labelled) == {p["id"] for p in people}                 # every contact lands exactly somewhere
    assert sum(1 for e in events if e["type"] == "labels") >= 3       # streamed in several groups, not one dump
    st = call(url + "/api/state")
    assert st["mode"] == "demo" and len(st["people"]) == len(people)

    pid = people[0]["id"]
    assert call(url + "/api/move", {"person_id": pid, "category": "community"})["ok"]
    st = call(url + "/api/state")
    assert st["labels"][pid]["primary"] == "community" and st["labels"][pid]["by"] == "you"
    sorted_csv = (tmp / "data" / "demo" / "out" / "sorted.csv").read_text()
    assert pid in sorted_csv and "moved by you" in sorted_csv


def test_rejects_foreign_host_and_origin(base):
    url, _ = base
    for kwargs in ({"headers": {"Host": "evil.example"}}, {"body": {"demo": True}, "headers": {"Origin": "https://evil.example"}}):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(url + ("/api/sort" if "body" in kwargs else "/api/state"), kwargs.get("body"), kwargs["headers"])
        assert e.value.code == 403


def test_real_run_needs_existing_folder(base):
    url, _ = base
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url + "/api/sort", {"inputs": ["/no/such/folder"]})
    assert e.value.code == 400


def test_static_files_cannot_escape_dashboard_folder(base):
    url, _ = base
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(url + "/../server.py", timeout=5)
    assert e.value.code == 404
    assert b"Contacts sorter" in urllib.request.urlopen(url + "/", timeout=5).read()


def test_real_run_is_rules_only_and_refuses_claude(base):
    url, tmp = base
    fixtures = os.path.join(ROOT, "tests", "fixtures")
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url + "/api/sort", {"inputs": [fixtures], "use_claude": True})
    assert e.value.code == 400 and b"switched off" in e.value.read()
    assert call(url + "/api/state")["claude_allowed"] is False
    call(url + "/api/sort", {"inputs": [fixtures]})
    events = wait_done(url)
    assert not any(e["type"] == "phase" and e["phase"] == "claude" for e in events)
    st = call(url + "/api/state")
    assert all(l["by"] != "claude" for l in st["labels"].values())


def test_second_server_cannot_share_the_port(tmp_path):
    first = server.ExclusiveServer(("127.0.0.1", 0), server.make_handler(
        server.App(str(tmp_path), os.path.join(ROOT, "categories.json"), "p.json", False)))
    port = first.server_address[1]
    try:
        with pytest.raises(SystemExit) as e:
            server.serve(port=port, open_browser=False, categories_path=os.path.join(ROOT, "categories.json"),
                         root=str(tmp_path))
        assert "already in use" in str(e.value)
    finally:
        first.server_close()


def test_restart_right_after_close_works(tmp_path):
    # Closing and reopening on the same port must not be blocked (TIME_WAIT on Mac/Linux).
    import socket as s
    h = server.make_handler(server.App(str(tmp_path), os.path.join(ROOT, "categories.json"), "p.json", False))
    first = server.ExclusiveServer(("127.0.0.1", 0), h)
    port = first.server_address[1]
    threading.Thread(target=first.serve_forever, daemon=True).start()
    c = s.create_connection(("127.0.0.1", port)); c.sendall(b"GET /api/events HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n"); c.recv(100); c.close()
    first.shutdown(); first.server_close()
    second = server.ExclusiveServer(("127.0.0.1", port), h)
    second.server_close()


def test_profile_form_saves_locally_and_is_used_by_the_next_sort(base):
    url, tmp = base
    assert call(url + "/api/profile")["exists"] is False
    r = call(url + "/api/profile", {"profile": {"region": "IN", "employers": [], "schools": [],
                                                "keyword_rules": [{"category": "Community", "words": ["Lakeview"]}]}})
    assert r["ok"] and json.load(open(tmp / "profile.json"))["keyword_rules"][0]["category"] == "community"
    got = call(url + "/api/profile")
    assert got["exists"] and got["profile"]["keyword_rules"][0]["words"] == ["Lakeview"]
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url + "/api/profile", {"profile": {"keyword_rules": [{"category": "Pals", "words": ["x y"]}]}})
    assert e.value.code == 400
    with pytest.raises(urllib.error.HTTPError) as e:   # another website cannot write your profile
        call(url + "/api/profile", {"profile": {}}, {"Origin": "https://evil.example"})
    assert e.value.code == 403


def test_tags_notes_events_and_bulk_move_over_http(base):
    url, tmp = base
    call(url + "/api/sort", {"demo": True})
    wait_done(url)
    st = call(url + "/api/state")
    ev = next(e for e in st["events"] if e["calendar"])
    assert call(url + "/api/event", {"key": ev["key"], "name": "Summit"})["tagged"] == ev["count"]
    pid = ev["ids"][0]
    assert call(url + "/api/note", {"person_id": pid, "text": "hi", "follow_up": "2027-01-01"})["ann"]["note"] == "hi"
    assert call(url + "/api/tag", {"person_ids": [pid], "add": ["Mentor"]})["tagged"] == 1
    some = list(st["labels"])[:5]
    assert call(url + "/api/move_many", {"person_ids": some, "category": "community"})["moved"] == 5
    st = call(url + "/api/state")
    assert st["ann"][pid]["tags"] == ["Summit", "Mentor"] and st["ann"][pid]["follow_up"] == "2027-01-01"
    assert next(e for e in st["events"] if e["key"] == ev["key"])["name"] == "Summit"
    assert all(st["labels"][i]["primary"] == "community" for i in some)
    for path, body in (("/api/tag", {"person_ids": [pid], "add": ["<x>"]}),
                       ("/api/note", {"person_id": pid, "follow_up": "soon"}),
                       ("/api/move_many", {"person_ids": "all", "category": "community"}),
                       ("/api/event", {"key": "1999-01-01..1999-01-02", "name": "x"})):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(url + path, body)
        assert e.value.code == 400
    with pytest.raises(urllib.error.HTTPError) as e:     # another website cannot tag your contacts
        call(url + "/api/tag", {"person_ids": [pid], "add": ["x"]}, {"Origin": "https://evil.example"})
    assert e.value.code == 403


def test_state_has_strength_and_actions_return_it(base):
    url, tmp = base
    call(url + "/api/sort", {"demo": True})
    wait_done(url)
    st = call(url + "/api/state")
    assert st["strength"] and all(v[0] > 0 for v in st["strength"].values())
    assert isinstance(st["local_models"], list)
    pid = next(i for i in st["labels"] if i not in st["strength"])
    r = call(url + "/api/tag", {"person_ids": [pid], "add": ["Mentor"]})
    assert r["strength"][pid][0] == 10 and "your tags: Mentor (+10)" in r["strength"][pid][1]
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url + "/api/sort", {"inputs": [str(tmp)], "local_model": "not-installed"})
    assert e.value.code == 400


def test_saved_views_and_send_limit_validation(base):
    url, tmp = base
    call(url + "/api/sort", {"demo": True})
    wait_done(url)
    r = call(url + "/api/views", {"views": [{"name": " Execs  at events ", "tag": "seniority:Executive", "low": False,
                                             "search": "", "from": ""}]})
    assert r["views"][0]["name"] == "Execs at events"
    assert call(url + "/api/state")["views"] == r["views"]
    for bad in ([{"name": ""}], [{"name": "x", "low": "yes"}], "nope"):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(url + "/api/views", {"views": bad})
        assert e.value.code == 400
    for bad in (0, -1, "50", 2.5, True):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(url + "/api/sort", {"inputs": [str(tmp)], "max_send": bad})
        assert e.value.code == 400


def test_accuracy_labelling_is_blind_and_duplicates_can_be_answered(base):
    url, tmp = base
    call(url + "/api/sort", {"demo": True})
    wait_done(url)
    r = call(url + "/api/gold/sample", {"n": 30})
    assert r["added"] == 30 and r["left"] == 30
    item = r["items"][0]
    # the category the sorter chose is not sent to the labelling screen, so it cannot anchor you
    assert not {"label", "labels", "primary", "evidence", "confidence", "by"} & set(item)
    assert item["choices"] and "unsorted" not in item["choices"]
    call(url + "/api/gold/label", {"person_id": item["id"], "gold": item["choices"][0]})
    g = call(url + "/api/gold")
    assert g["left"] == 29 and g["scorecard"]["labelled"] == 1
    assert os.path.exists(tmp / "data" / "demo" / "gold.json")
    for bad in ({"n": 0}, {"n": "200"}, {"n": 10, "category": "nope"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(url + "/api/gold/sample", bad)
        assert e.value.code == 400
    with pytest.raises(urllib.error.HTTPError):
        call(url + "/api/gold/label", {"person_id": item["id"], "gold": "unsorted"})

    rv = call(url + "/api/review")
    st = call(url + "/api/state")
    assert len(rv["items"]) == st["review"]
    assert len(rv["items"]) == 3                       # the demo seeds a family landline and two same names
    landline = next(i for i in rv["items"] if i["kind"] == "shared_key")
    res = call(url + "/api/merge", {"key": landline["key"], "verdict": "different"})
    assert res["review"] == 2
    same = next(i for i in call(url + "/api/review")["items"] if i["kind"] == "same_name")
    res = call(url + "/api/merge", {"key": same["key"], "verdict": "same"})
    assert res["review"] == 1 and res["people"] == len(st["people"]) - 1
    st2 = call(url + "/api/state")
    merged = next(p for p in st2["people"] if p["id"] not in {x["id"] for x in st["people"]})
    assert sorted(merged["sources"]) == ["google", "linkedin"] and merged["id"] in st2["labels"]
    assert all(m in st2["parts"] for m in merged["members"])
    call(url + "/api/separate", {"person_id": merged["id"], "member": merged["members"][0]})
    assert len(call(url + "/api/state")["people"]) == len(st["people"])
    with pytest.raises(urllib.error.HTTPError):
        call(url + "/api/merge", {"key": "r_missing", "verdict": "same"})
