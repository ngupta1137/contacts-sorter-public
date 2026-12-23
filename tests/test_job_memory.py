"""Jobs from an earlier LinkedIn export survive the reduced export. All data is fictional."""
import csv
import itertools
import json
import os

import pytest

from contacts_sorter import pipeline

ROOT = os.path.dirname(os.path.dirname(__file__))
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = {"region": "US", "employers": [], "schools": []}
FULL = ["First Name", "Last Name", "URL", "Email Address", "Company", "Position", "Connected On"]
SHORT = ["First Name", "Last Name", "URL", "Connected On"]
PEOPLE = [("Asha", "Rao", "asha", "asha@northwind.example", "Northwind Analytics", "Data Scientist", "02 Mar 2024"),
          ("Ben", "Li", "ben", "", "Contoso Retail", "Head of Design", "05 Nov 2025"),
          ("Cara", "Diaz", "cara", "", "", "", "01 Jan 2020")]


def write(path, people=PEOPLE, full=True):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FULL if full else SHORT)
        for g, s, slug, mail, co, title, on in people:
            url = f"https://www.linkedin.com/in/{slug}" if slug else ""
            w.writerow([g, s, url, mail, co, title, on] if full else [g, s, url, on])
    return str(path)


def sort(tmp, *files):
    res = pipeline.run(list(files), CATS, PROFILE, str(tmp / "data"), str(tmp / "out"), log=lambda s: None)
    return {p.name: p for p in res["people"]}, res


def changes(tmp):
    return json.load(open(tmp / "data" / "state.json"))["changes"]


def test_reduced_export_keeps_jobs_over_many_sorts(tmp_path):
    old, new = write(tmp_path / "old.csv"), write(tmp_path / "new.csv", full=False)
    sort(tmp_path, old)
    for _ in range(3):                              # contacts.json is overwritten each time; the memory is not
        by, _r = sort(tmp_path, new)
        a = by["Asha Rao"]
        assert (a.company, a.title, a.emails) == ("Northwind Analytics", "Data Scientist", ["asha@northwind.example"])
        assert a.job_remembered and a.job_as_of == "2025-11-05"
        assert by["Cara Diaz"].company == "" and not by["Cara Diaz"].job_remembered
        assert changes(tmp_path)["changed"] == {}
    row = next(r for r in csv.DictReader(open(tmp_path / "out" / "sorted.csv", encoding="utf-8")) if r["name"] == "Ben Li")
    assert row["job_as_of"] == "2025-11-05"


@pytest.mark.parametrize("order", list(itertools.permutations(["old", "newer", "short"])))
def test_every_file_order_keeps_the_newest_job(tmp_path, order):
    moved = [("Asha", "Rao", "asha", "", "Tallgrass Labs", "Director", "02 Mar 2024"),
             ("Dev", "Nair", "dev", "", "Orbitly Cloud", "Engineer", "01 Feb 2026")]
    f = {"old": write(tmp_path / "old.csv"), "newer": write(tmp_path / "newer.csv", moved),
         "short": write(tmp_path / "short.csv", PEOPLE + moved[1:], full=False)}
    by, _ = sort(tmp_path, *[f[k] for k in order])                      # together
    assert (by["Asha Rao"].company, by["Ben Li"].company) == ("Tallgrass Labs", "Contoso Retail")
    assert not by["Asha Rao"].job_remembered
    one = tmp_path / "seq"
    one.mkdir()
    for k in order:                                                     # one after another
        by, _ = sort(one, f[k])
    by, _ = sort(one, f["short"])
    assert by["Ben Li"].company == "Contoso Retail" and by["Asha Rao"].company
    assert by["Dev Nair"].company == "Orbitly Cloud"


def test_sorting_other_files_in_between_forgets_nothing(tmp_path):
    phone = tmp_path / "phone.vcf"
    phone.write_text("BEGIN:VCARD\nVERSION:3.0\nFN:Asha Rao\nEMAIL:asha@northwind.example\nTEL:+12025550123\nEND:VCARD\n")
    sort(tmp_path, write(tmp_path / "old.csv"))
    sort(tmp_path, str(phone))
    by, res = sort(tmp_path, write(tmp_path / "new.csv", full=False), str(phone))
    assert by["Ben Li"].company == "Contoso Retail"
    assert by["Asha Rao"].sources == ["linkedin", "phone"]              # the remembered email still joins them
    assert len(res["people"]) == 3


def test_a_real_job_in_the_export_wins_and_is_a_change(tmp_path):
    sort(tmp_path, write(tmp_path / "old.csv"))
    moved = [PEOPLE[0][:4] + ("Tallgrass Labs", "Director", "02 Mar 2024")]
    by, _ = sort(tmp_path, write(tmp_path / "new.csv", moved))
    assert by["Asha Rao"].company == "Tallgrass Labs" and not by["Asha Rao"].job_remembered
    assert list(changes(tmp_path)["changed"].values()) == ["Data Scientist at Northwind Analytics -> Director at Tallgrass Labs"]


def test_never_brings_people_back_and_never_guesses_by_name(tmp_path):
    nolink = [("Ravi", "Kumar", "", "", "Contoso Retail", "Buyer", "01 Jan 2024")]
    sort(tmp_path, write(tmp_path / "old.csv", PEOPLE + nolink))
    by, _ = sort(tmp_path, write(tmp_path / "new.csv", PEOPLE[:1] + nolink, full=False))
    assert set(by) == {"Asha Rao", "Ravi Kumar"}
    assert by["Ravi Kumar"].company == ""                               # a bare name could be someone else


def test_first_sort_after_updating_uses_the_last_sort(tmp_path):
    sort(tmp_path, write(tmp_path / "old.csv"))
    data = tmp_path / "data"
    os.remove(data / "job_memory.json")
    raw = json.load(open(data / "contacts.json"))
    for c in raw:                                                       # as an older version wrote it
        c.pop("job_as_of"), c.pop("job_remembered")
    json.dump(raw, open(data / "contacts.json", "w"))
    by, _ = sort(tmp_path, write(tmp_path / "new.csv", full=False))
    assert by["Asha Rao"].company == "Northwind Analytics" and by["Asha Rao"].job_as_of == "2025-11-05"
