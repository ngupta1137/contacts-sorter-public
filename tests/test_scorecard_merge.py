"""Duplicate merge answers, the accuracy scorecard and the setup check. All data is fictional."""
import csv
import json
import os

import pytest

from contacts_sorter import doctor, pipeline, score
from contacts_sorter import normalize as nz
from contacts_sorter.merge import Person, merge
from contacts_sorter.model import Contact
from contacts_sorter.rules import Label

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = {"region": "US", "employers": [], "schools": []}


def g(name, phone="", email="", company="", source="google"):
    return Contact(source, f"{name}|{phone}{email}", name=name, company=company,
                   phones=[phone] if phone else [], emails=[email] if email else [])


def li(name, slug, company="", title=""):
    return Contact("linkedin", slug, name=name, company=company, title=title,
                   urls=[f"https://www.linkedin.com/in/{slug}"])


# ---------- who counts as the same person ----------

@pytest.mark.parametrize("a,b,ok", [
    ("Ravi Kumar", "Sunita Kumar", False),        # family landline: a surname alone is not enough
    ("Aarti", "Aarti Mehta", True),
    ("Aarti Mehta", "Aarti S Mehta", True),
    ("Priya Nair", "Priya Menon", True),          # surname change, same first name
    ("R Sharma", "Rahul Sharma", True),
    ("R Sharma", "Rahul Verma", False),
    ("Mom", "Sunita Kumar", False),
    ("", "Anyone", True),
])
def test_names_compatible(a, b, ok):
    assert nz.names_compatible(a, b) is ok


def test_family_landline_goes_to_review_not_merged():
    m = merge([g("Ravi Kumar", "+1 202 555 0101"), g("Sunita Kumar", "+1 202 555 0101")], "US")
    assert len(m.people) == 2
    assert [r["kind"] for r in m.review] == ["shared_key"] and "phone number" in m.review[0]["reason"]


def test_same_name_suggestions():
    cs = [li("Kabir Sethi", "kabir-sethi-fict", "Harbor Labs"), g("Kabir S. Sethi", "+1 202 555 0102", company="harbor labs"),
          li("Anil Rao", "anil-rao-1"), li("Anil Rao", "anil-rao-2")]           # two LinkedIn profiles: two people
    cs += [g("Rahul Gupta", f"+1 202 555 01{10 + i}") for i in range(5)]       # too common to suggest
    m = merge(cs, "US")
    kinds = [(r["kind"], r["names"]) for r in m.review]
    assert kinds == [("same_name", ["Kabir Sethi", "Kabir S. Sethi"])]
    assert "same company" in m.review[0]["reason"] and m.common_names == 1


def test_decisions_merge_block_and_separate():
    a, b = li("Kabir Sethi", "kabir-sethi-fict"), g("Kabir Sethi", "+1 202 555 0102")
    m = merge([a, b], "US", {"same": [[a.id, b.id]], "different": []})
    assert len(m.people) == 1 and not m.review
    # "different" beats an exact shared key, and stops the suggestion
    x, y = g("Neha Gill", email="neha_fict@mail.example"), li("Neha Gill", "neha-gill-fict")
    y.emails = ["neha_fict@mail.example"]
    assert len(merge([x, y], "US").people) == 1
    m = merge([x, y], "US", {"same": [], "different": [[[x.id], [y.id]]]})
    assert len(m.people) == 2 and not m.review


def write_fixture(folder):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "Connections.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["First Name", "Last Name", "URL", "Email Address", "Company", "Position", "Connected On"])
        w.writerow(["Kabir", "Sethi", "https://www.linkedin.com/in/kabir-sethi-fict", "", "Harbor Labs", "Talent Partner", "01 Mar 2025"])
        w.writerow(["Meera", "Iyer", "https://www.linkedin.com/in/meera-iyer-fict", "meera@contoso.example", "Contoso", "Engineer", "02 Mar 2025"])
    with open(os.path.join(folder, "contacts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["First Name", "Last Name", "Labels", "E-mail 1 - Value", "Phone 1 - Value", "Organization Name", "Organization Title"])
        w.writerow(["Kabir", "Sethi", "* myContacts", "", "+1 202 555 0102", "", ""])
        w.writerow(["Meera", "Iyer", "* myContacts", "meera@contoso.example", "+1 202 555 0103", "", ""])
        w.writerow(["Ravi", "Kumar", "* myContacts", "", "+1 202 555 0101", "", ""])
        w.writerow(["Sunita", "Kumar", "* myContacts", "", "+1 202 555 0101", "", ""])
    return [folder]


def test_answers_remerge_now_and_survive_a_resort(tmp_path):
    data, out = str(tmp_path / "data"), str(tmp_path / "out")
    ins = write_fixture(str(tmp_path / "ex"))
    pipeline.run(ins, CATS, PROFILE, data, out, log=lambda s: None)
    st = pipeline._load(os.path.join(data, "state.json"))
    assert len(st["people"]) == 5                                     # Meera merged by email; Kabir and the Kumars not
    meera = next(p for p in st["people"] if p["name"] == "Meera Iyer")
    pipeline.move_many(data, [meera["id"]], "former_colleagues", CATS)
    kabir = next(r for r in st["review"] if r["kind"] == "same_name")
    kumars = next(r for r in st["review"] if r["kind"] == "shared_key")

    res = pipeline.decide(data, kabir["key"], "same", CATS, PROFILE)
    assert res["people"] == 4 and res["review"] == 1
    st = pipeline._load(os.path.join(data, "state.json"))
    k = next(p for p in st["people"] if p["name"] == "Kabir Sethi")
    assert sorted(k["sources"]) == ["google", "linkedin"] and st["labels"][k["id"]]["primary"] == "recruiters"
    assert st["labels"][meera["id"]]["by"] == "you"                    # untouched people keep labels and moves
    assert len(st["parts"]) == 4                                      # Kabir's 2 parts and Meera's 2

    pipeline.decide(data, kumars["key"], "different", CATS, PROFILE)
    pipeline.separate(data, meera["id"], meera["members"][0], CATS, PROFILE)
    with pytest.raises(ValueError):
        pipeline.decide(data, kumars["key"], "same", CATS, PROFILE)   # no longer suggested
    with open(os.path.join(out, "review.csv"), encoding="utf-8") as f:
        assert len(list(csv.reader(f))) == 1                           # header only

    pipeline.run(ins, CATS, PROFILE, data, out, log=lambda s: None)   # a re-sort keeps every answer
    st = pipeline._load(os.path.join(data, "state.json"))
    names = sorted(p["name"] for p in st["people"])
    assert names == ["Kabir Sethi", "Meera Iyer", "Meera Iyer", "Ravi Kumar", "Sunita Kumar"] and not st["review"]


def test_remerge_needs_saved_contacts(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "state.json").write_text(json.dumps({"people": [], "review": [], "labels": {}, "machine_labels": {}}))
    with pytest.raises(ValueError, match="Sort once more"):
        pipeline.remerge(str(data), CATS, PROFILE)


# ---------- scorecard ----------

def test_wilson_and_allocation():
    lo, hi = score.wilson(9, 10)
    assert round(lo, 3) == 0.596 and round(hi, 3) == 0.982
    assert score.wilson(0, 0) == (0.0, 1.0)
    a = score.allocate({"big": 1000, "mid": 50, "tiny": 3, "none": 0}, 200)
    assert a["tiny"] == 3 and a["mid"] >= 10 and sum(a.values()) == 200 and "none" not in a
    assert sum(score.allocate({"a": 5, "b": 5}, 200).values()) == 10   # never more than exist


def people_and_labels():
    people, labels = [], {}
    for i in range(60):
        cat = "recruiters" if i < 40 else "big_tech" if i < 55 else "unsorted"
        p = Person(id=f"p{i}", name=f"Person {i}", sources=["linkedin"], members=[f"m{i}"])
        people.append(p)
        labels[p.id] = Label(cat, "high", "x", "rules")
    labels["p0"] = Label("recruiters", "high", "moved by you", "you")
    return people, labels


def test_sampling_is_stratified_and_skips_your_moves():
    people, labels = people_and_labels()
    gd = {"labels": {}, "queue": []}
    n = score.sample(people, labels, gd, 20, seed=1)
    cats = [labels["p" + m[1:]].primary for m in gd["queue"]]
    assert n == 20 and "m0" not in gd["queue"]
    # floors (20 // 3 = 6 each), not plain proportions (recruiters would get 13 of 20)
    assert cats.count("big_tech") >= 6 and cats.count("unsorted") == 5 and cats.count("recruiters") <= 9
    assert score.sample(people, labels, gd, 100, category="unsorted") == 0   # all unsorted already queued


def test_scorecard_numbers_weighting_and_validation():
    people, labels = people_and_labels()
    gd = {"labels": {}, "queue": []}
    by = {p.id: p for p in people}
    keys = {c["key"] for c in CATS}
    for i in range(1, 11):                                             # recruiters: 9 of 10 right
        score.set_gold(gd, by[f"p{i}"], "recruiters" if i < 10 else "industry_network", keys)
    for i in range(40, 50):                                            # big tech: 5 of 10 right
        score.set_gold(gd, by[f"p{i}"], "big_tech" if i < 45 else "tech_leaders", keys)
    for i in range(55, 60):                                            # unsorted: 2 of 5 placeable
        score.set_gold(gd, by[f"p{i}"], "friends" if i < 57 else score.CANT_TELL, keys)
    score.set_gold(gd, by["p0"], "big_tech", keys)                     # your own move: not scored
    with pytest.raises(ValueError):
        score.set_gold(gd, by["p1"], "unsorted", keys)
    with pytest.raises(ValueError):
        score.set_gold(gd, by["p1"], "made_up", keys)

    sc = score.scorecard(people, labels, gd, CATS)
    per = {x["key"]: x for x in sc["categories"]}
    assert per["recruiters"]["precision"] == 0.9 and per["recruiters"]["size"] == 39
    assert per["big_tech"]["precision"] == 0.5 and per["big_tech"]["verdict"] == "below"
    # weighted by size: (39 * 0.9 + 15 * 0.5) / 54, not the plain 14/20
    assert round(sc["overall"]["estimate"], 4) == round((39 * 0.9 + 15 * 0.5) / 54, 4)
    assert sc["unsorted"]["could_sort"] == 2 and sc["unsorted"]["n"] == 2 and sc["cant_tell"] == 3
    assert sc["confusions"][0]["n"] == 5
    assert "Recruiters" in score.scorecard_text(sc)


def test_overall_range_is_not_falsely_narrow_with_few_labels():
    people, labels = people_and_labels()
    gd = {"labels": {}, "queue": []}
    keys = {c["key"] for c in CATS}
    score.set_gold(gd, people[1], "recruiters", keys)
    score.set_gold(gd, people[41], "big_tech", keys)
    o = score.scorecard(people, labels, gd, CATS)["overall"]
    assert o["estimate"] == 1.0 and o["lo"] < 0.6 and o["verdict"] == "too_few"


def test_gold_labels_survive_a_resort(tmp_path):
    data, out = str(tmp_path / "data"), str(tmp_path / "out")
    ins = write_fixture(str(tmp_path / "ex"))
    pipeline.run(ins, CATS, PROFILE, data, out, log=lambda s: None)
    st, people = pipeline._state(data)
    labels = {k: Label(**v) for k, v in st["labels"].items()}
    gd = score.load_gold(data)
    score.sample(people, labels, gd, 10)
    first = score.queue(people, gd)[0]
    score.set_gold(gd, first, "friends", {c["key"] for c in CATS})
    score.save_gold(data, gd)
    pipeline.run(ins, CATS, PROFILE, data, out, log=lambda s: None)
    _, people = pipeline._state(data)
    again = next(p for p in people if p.id == first.id)
    assert score.gold_of(score.load_gold(data), again) == "friends"
    assert first.id not in {p.id for p in score.queue(people, score.load_gold(data))}


# ---------- privacy: labels, answers and decisions never reach a model ----------

def test_gold_and_merge_files_are_never_sent(tmp_path):
    from tests.test_pipeline import fake_runner
    data, out = str(tmp_path / "data"), str(tmp_path / "out")
    os.makedirs(data)
    ins = write_fixture(str(tmp_path / "ex"))
    secret = "SENTINEL_LABEL_9471"
    with open(os.path.join(data, "gold.json"), "w") as f:
        json.dump({"labels": {"x": secret}, "queue": [secret]}, f)
    with open(os.path.join(data, "merge_decisions.json"), "w") as f:
        json.dump({"same": [[secret, "y"]], "different": []}, f)
    run = fake_runner(lambda d: {"ref": d["ref"], "primary": "unsorted", "confidence": "low", "evidence": ""})
    pipeline.run(ins, CATS, PROFILE, data, out, use_claude=True, runner=run, log=lambda s: None)
    assert run.calls and not any(secret in c for c in run.calls)
    for c in run.calls:
        assert "555" not in c and "@" not in c.split("Contacts:")[1]


# ---------- setup check ----------

def test_doctor_reports_and_fails_on_old_python(tmp_path):
    rows = doctor.checks(port=0, root=str(tmp_path))
    assert {r[1] for r in rows} >= {"python", "packages", "port", "data", "Claude"}
    assert all(r[0] in ("OK", "WARN", "FAIL", "INFO") for r in rows)
    assert doctor._py((3, 8, 10))[0] == "FAIL" and doctor._py((3, 13, 1))[0] == "OK"


def test_doctor_claude_rule_matches_classify(tmp_path):
    from contacts_sorter import classify as cl
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (b / "settings.json").write_text('{"allow_claude": true}')
    for setup in ['{"allow_claude": false}', "not json", None]:
        if setup is None:
            (a / "settings.json").unlink()
        else:
            (a / "settings.json").write_text(setup)
        assert doctor._claude_allowed([str(a), str(b)]) == cl.claude_allowed([str(a), str(b)])


def test_install_scripts_are_present_and_safe():
    ps = open(os.path.join(ROOT, "install.ps1"), encoding="utf-8").read()
    assert "Invoke-Expression" not in ps and "iex" not in ps.split()   # no running downloaded code as text
    assert "--scope user" in ps and "RunAs" not in ps                 # never asks for admin
    for keep in ("'data'", "'exports'", "'profile.json'", "'settings.json'"):
        assert keep in ps                                             # an update never overwrites your files
    assert b"\r\n" in open(os.path.join(ROOT, "install.bat"), "rb").read()
