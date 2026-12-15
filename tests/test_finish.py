"""Phone vCards, send cap, change tracking, CRM export, saved views. All data is fictional."""
import csv
import json
import os
import shutil

import pytest

from contacts_sorter import demo, pipeline
from contacts_sorter.ingest import detect, load_file, load_paths, read_text
from contacts_sorter.merge import merge

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
VCF = os.path.join(HERE, "fixtures_vcf", "phone_contacts.vcf")
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = json.load(open(os.path.join(ROOT, "profile.example.json")))


def test_vcard_versions_quoted_printable_and_folding():
    assert detect(read_text(VCF)) == "phone"
    cs, rep = load_file(VCF)
    assert (rep.rows, rep.loaded, len(rep.skipped)) == (5, 4, 1)
    by = {c.name: c for c in cs}
    assert "René Künz" in by                                         # Android 2.1 quoted-printable UTF-8
    a = by["Aarti Mehra"]
    assert (a.company, a.title, a.emails, a.groups) == ("Northwind Analytics", "Senior Product Manager",
                                                        ["aarti.mehra@northwind.example"], ["Colleagues", "Mentors"])
    assert a.notes == "Met at the offsite, 2024" and a.source == "phone"
    assert by["Ravi Office"].phones == ["+1-202-555-0102"]           # vCard 4.0 tel: URI
    assert "Long Folded Name" in by


def test_phone_vcard_merges_with_linkedin_and_gets_phone_rules(tmp_path):
    shutil.copy(VCF, tmp_path)
    shutil.copy(os.path.join(HERE, "fixtures", "linkedin_connections_full.csv"), tmp_path)
    contacts, reports = load_paths([str(tmp_path)])
    assert {r.fmt for r in reports} == {"phone", "linkedin"}
    m = merge(contacts, "IN")
    aarti = next(p for p in m.people if p.name == "Aarti Mehra")
    assert set(aarti.sources) == {"linkedin", "phone"}
    res = pipeline.run([str(tmp_path)], CATS, PROFILE, str(tmp_path / "d"), str(tmp_path / "o"), log=lambda s: None)
    ravi = next(p for p in res["people"] if p.name == "Ravi Office")
    assert res["labels"][ravi.id].primary == "work_contacts"        # phone saved-name rule applies to vCards
    assert "how:In your phone and on LinkedIn" in res["labels"][aarti.id].tags


def _li(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["First Name", "Last Name", "URL", "Email Address", "Company", "Position", "Connected On"])
        w.writerows(rows)


def test_change_tracking_and_reduced_export_guard(tmp_path):
    ex = tmp_path / "ex"
    ex.mkdir()
    a = ["Asha", "Rao", "https://www.linkedin.com/in/asha-demo", "", "Harbor Logistics", "Analyst", "01 Jan 2024"]
    b = ["Ben", "Ito", "https://www.linkedin.com/in/ben-demo", "", "Pinecrest Health", "Engineer", "02 Jan 2024"]
    c = ["Cara", "Lim", "https://www.linkedin.com/in/cara-demo", "", "Brightloop", "Designer", "03 Jan 2024"]
    _li(ex / "Connections.csv", [a, b])
    run = lambda: pipeline.run([str(ex)], CATS, PROFILE, str(tmp_path / "d"), str(tmp_path / "o"), log=lambda s: None)
    run()
    a2 = a[:4] + ["Bluegate Capital", "Senior Analyst", a[6]]
    _li(ex / "Connections.csv", [a2, c])                             # Asha moved, Ben gone, Cara new
    res = run()
    st = json.load(open(tmp_path / "d" / "state.json"))
    ch = st["changes"]
    names = {p.id: p.name for p in res["people"]}
    assert [names[i] for i in ch["new"]] == ["Cara Lim"]
    assert {names[i]: v for i, v in ch["changed"].items()} == {
        "Asha Rao": "Analyst at Harbor Logistics -> Senior Analyst at Bluegate Capital"}
    assert ch["gone"] == ["Ben Ito"] and ch["gone_count"] == 1
    rows = list(csv.DictReader(open(tmp_path / "o" / "changes.csv", encoding="utf-8")))
    assert {r["change"] for r in rows} == {"new", "job change", "no longer in your exports"}
    # a newer export without Company and Position must not look like everyone changed jobs
    _li(ex / "Connections.csv", [a2[:4] + ["", "", a[6]], c[:4] + ["", "", c[6]]])
    run()
    assert json.load(open(tmp_path / "d" / "state.json"))["changes"]["changed"] == {}


def test_send_cap_keeps_the_rest_unsent(tmp_path):
    ins = demo.write_exports(str(tmp_path / "ex"))
    sent = []

    def runner(prompt):
        lines = prompt.split("Contacts:\n", 1)[1].split("\n\nReply", 1)[0].splitlines()
        sent.extend(lines)
        return json.dumps({"structured_output": {"items": [
            {"ref": json.loads(l)["ref"], "primary": "unsorted", "confidence": "low", "evidence": ""} for l in lines]}})
    res = pipeline.run(ins, CATS, demo.DEMO_PROFILE, str(tmp_path / "d"), str(tmp_path / "o"), use_claude=True,
                       runner=runner, max_send=5, log=lambda s: None)
    assert len(sent) == 5
    held = [l for l in res["labels"].values() if l.evidence.startswith("not sent: over your limit of 5")]
    assert held and all(l.primary == "unsorted" for l in held)


def test_crm_export(tmp_path):
    ins = demo.write_exports(str(tmp_path / "ex"))
    pipeline.run(ins, CATS, demo.DEMO_PROFILE, str(tmp_path / "d"), str(tmp_path / "o"), log=lambda s: None)
    raw = open(tmp_path / "o" / "crm.csv", "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf")                            # Excel opens UTF-8 correctly
    rows = list(csv.DictReader(open(tmp_path / "o" / "crm.csv", encoding="utf-8-sig")))
    assert rows[0].keys() >= {"First Name", "Last Name", "Email", "Phone", "Company", "Job Title", "Category",
                              "Seniority", "Your Tags", "Relationship Strength"}
    assert len(rows) == len(json.load(open(tmp_path / "d" / "state.json"))["people"])
