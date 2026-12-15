"""Possible events, your tags, notes, follow-ups and bulk moves. All data here is fictional."""
import csv
import json
import os

import pytest

from contacts_sorter import demo, events, notes, pipeline
from contacts_sorter.merge import Person

ROOT = os.path.dirname(os.path.dirname(__file__))
CATS = json.load(open(os.path.join(ROOT, "categories.json")))


def li(i, day):
    return Person(id=f"p{i}", name=f"Person {i}", sources=["linkedin"], connected_on=day, members=[f"m{i}"])


def background(n=60):
    # one connection a day, spread over 2024: the usual pace
    return [li(1000 + k, f"2024-{1 + k % 12:02d}-{1 + k % 27:02d}") for k in range(n)]


def test_detects_a_two_day_burst_and_ignores_normal_days():
    ppl = background() + [li(i, "2025-03-12") for i in range(7)] + [li(10 + i, "2025-03-13") for i in range(5)]
    got = events.detect(ppl)
    assert len(got) == 1
    e = got[0]
    assert (e["start"], e["end"], e["count"], e["bulk"]) == ("2025-03-12", "2025-03-13", 12, False)
    assert set(e["ids"]) == {f"p{i}" for i in range(7)} | {f"p{10 + i}" for i in range(5)}


def test_small_bursts_and_phone_contacts_are_not_events():
    ppl = background() + [li(i, "2025-03-12") for i in range(4)]            # below EVENT_MIN
    ppl += [Person(id=f"g{i}", name="G", sources=["google"], connected_on="2025-05-01") for i in range(20)]
    assert events.detect(ppl) == []


def test_bulk_import_day_is_flagged():
    got = events.detect(background() + [li(i, "2023-01-09") for i in range(150)])
    assert got[0]["bulk"] is True


def test_a_file_with_only_a_few_days_still_finds_bursts():
    got = events.detect([li(i, "2024-01-01") for i in range(300)] + [li(400 + i, "2024-02-01") for i in range(2)])
    assert [(e["start"], e["bulk"]) for e in got] == [("2024-01-01", True)]


def test_calendar_names_the_burst_and_skips_long_entries():
    ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Family holiday\r\nDTSTART;VALUE=DATE:20250301\r\n"
           "DTEND;VALUE=DATE:20250320\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:Data Summit\\, Day 1-2\r\n"
           "DTSTART;TZID=Asia/Kolkata:20250310T090000\r\nDTEND;TZID=Asia/Kolkata:20250311T180000\r\n"
           "END:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:Lon\r\n g name\r\nDTSTART:20240101T100000Z\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nSUMMARY:Broken\r\nDTSTART:2024\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    cal = events.parse_ics(ics)
    assert [c["name"] for c in cal] == ["Family holiday", "Data Summit, Day 1-2", "Long name"]
    assert cal[0]["end"] == "2025-03-19"                     # all-day end is exclusive
    ppl = background() + [li(i, "2025-03-12") for i in range(8)]
    assert events.detect(ppl, cal)[0]["calendar"] == "Data Summit, Day 1-2"   # ended a day before: still matches
    far = [li(i, "2025-06-12") for i in range(8)]
    assert events.detect(background() + far, cal)[0]["calendar"] == ""


def test_tags_notes_and_follow_ups_validate():
    ann = {"tags": {}, "notes": {}, "events": {}}
    notes.tag(ann, {"p1": ["m1", "m2"]}, ["Mentor", "  Met at  Summit "], [])
    assert ann["tags"] == {"m1": ["Mentor", "Met at Summit"], "m2": ["Mentor", "Met at Summit"]}
    notes.tag(ann, {"p1": ["m1", "m2"]}, [], ["Mentor"])
    assert notes.view(ann, ["m1", "m2"])["tags"] == ["Met at Summit"]
    for bad in ("", "x" * 41, "<b>"):
        with pytest.raises(ValueError):
            notes.tag(ann, {"p1": ["m1"]}, [bad], [])
    with pytest.raises(ValueError):
        notes.tag(ann, {"p1": ["m1"]}, "Mentor", [])           # not a list
    notes.set_note(ann, ["m1", "m2"], " Talked about hiring ", "2027-01-31")
    assert notes.view(ann, ["m2", "m1"]) == {"tags": ["Met at Summit"], "note": "Talked about hiring",
                                              "follow_up": "2027-01-31"}
    with pytest.raises(ValueError, match="2027-01-31"):
        notes.set_note(ann, ["m1"], "x", "31/01/2027")
    notes.set_note(ann, ["m1", "m2"], "", "")
    assert ann["notes"] == {}


def test_end_to_end_on_demo_data(tmp_path):
    ins = demo.write_exports(str(tmp_path / "exports"))
    data, out = str(tmp_path / "data"), str(tmp_path / "out")
    pipeline.run(ins, CATS, demo.DEMO_PROFILE, data, out, log=lambda s: None)
    st = json.load(open(os.path.join(data, "state.json")))
    named = [e for e in st["events"] if e["calendar"]]
    assert named and named[0]["calendar"].startswith("Lakeside Data Summit")    # demo calendar.ics
    e = named[0]

    assert pipeline.name_event(data, e["key"], "Lakeside Data Summit", CATS) == e["count"]
    pid = e["ids"][0]
    pipeline.note(data, pid, "Asked about the data team", "2027-02-01", CATS)
    unsorted = [k for k, v in st["labels"].items() if v["primary"] == "unsorted"][:3]
    assert pipeline.move_many(data, unsorted, "community", CATS) == 3
    with pytest.raises(ValueError):
        pipeline.move_many(data, unsorted, "nope", CATS)
    with pytest.raises(ValueError):
        pipeline.tag(data, ["no-such-id"], ["x"], [], CATS)

    rows = {r["person_id"]: r for r in csv.DictReader(open(os.path.join(out, "sorted.csv"), encoding="utf-8"))}
    assert rows[pid]["your_tags"] == "Lakeside Data Summit" and rows[pid]["follow_up"] == "2027-02-01"
    assert rows[pid]["note"] == "Asked about the data team"
    assert all(rows[i]["category"] == "Community" and rows[i]["decided_by"] == "you" for i in unsorted)
    vcf = "".join(open(os.path.join(out, "by_category", f), encoding="utf-8").read()
                  for f in os.listdir(os.path.join(out, "by_category")))
    assert "Lakeside Data Summit" in vcf and "NOTE:Asked about the data team\\nFollow up: 2027-02-01" in vcf

    # a re-run keeps tags, notes and moves (they are stored per source contact)
    pipeline.run(ins, CATS, demo.DEMO_PROFILE, data, out, log=lambda s: None)
    rows = {r["person_id"]: r for r in csv.DictReader(open(os.path.join(out, "sorted.csv"), encoding="utf-8"))}
    assert rows[pid]["your_tags"] == "Lakeside Data Summit" and rows[unsorted[0]]["category"] == "Community"


def test_claude_payload_has_no_bookkeeping_fields():
    from contacts_sorter.minimize import payload
    p = Person(id="p", name="A B", company="Harbor", title="CTO", emails=["a@harbor.example"], groups=["Friends"],
               sources=["google"], connected_on="2025-03-12", members=["m"])
    assert set(payload(p, "c1")) <= {"ref", "name", "company", "title", "email_domains", "connected", "sources",
                                     "labels", "starred"}
