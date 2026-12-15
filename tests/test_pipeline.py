"""All data here is fictional. No test calls Claude: a fake runner stands in for it."""
import csv
import json
import os

import pytest

from contacts_sorter import classify as cl
from contacts_sorter.export import write_all
from contacts_sorter.ingest import detect, load_file, load_paths, read_text
from contacts_sorter.merge import merge
from contacts_sorter.minimize import PrivacyError, assert_safe, payload, payload_lines
from contacts_sorter.rules import Label, Rules
from contacts_sorter.score import gold_template, score

HERE = os.path.dirname(__file__)
FX = os.path.join(HERE, "fixtures")
ROOT = os.path.dirname(HERE)
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = json.load(open(os.path.join(ROOT, "profile.example.json")))


def fx(name):
    return os.path.join(FX, name)


def everyone():
    contacts, _ = load_paths([FX])
    return contacts, merge(contacts, "IN")


# ---------- ingest ----------

def test_detects_formats():
    assert detect(read_text(fx("linkedin_connections_full.csv"))) == "linkedin"
    assert detect(read_text(fx("linkedin_connections_reduced.csv"))) == "linkedin"
    assert detect(read_text(fx("google_contacts.csv"))) == "google"
    assert detect(read_text(fx("google_contacts_legacy.csv"))) == "google"


def test_linkedin_full_format_skips_preamble_and_keeps_quoted_commas():
    cs, rep = load_file(fx("linkedin_connections_full.csv"))
    assert rep.rows == 7 and rep.loaded == 7 and not rep.missing_columns
    lee = next(c for c in cs if c.family == "Park")
    assert lee.company == "Adatum, Inc." and lee.title == "Head of Design, APAC"
    assert lee.connected_on == "2025-11-30"
    assert next(c for c in cs if c.given == "Meera").emails == ["meera_iyer_fict@gmail.com"]


def test_linkedin_reduced_format_after_dec_2026():
    cs, rep = load_file(fx("linkedin_connections_reduced.csv"))
    assert rep.missing_columns == ["Email Address", "Company", "Position"]
    assert rep.loaded == 2 and len(rep.skipped) == 1          # the empty row is reported, not dropped silently
    assert all(not c.company and not c.title for c in cs)
    assert cs[0].urls == ["https://www.linkedin.com/in/aarti-mehra-fict"]


def test_google_csv_bom_multivalue_and_labels():
    cs, rep = load_file(fx("google_contacts.csv"))
    assert rep.rows == 10 and rep.loaded == 9 and len(rep.skipped) == 1
    kabir = next(c for c in cs if c.given == "Kabir")
    assert kabir.emails == ["kabir@talentbridge.example", "kabir_sethi_fict@gmail.com"]
    mom = next(c for c in cs if c.name == "Mom")
    assert "* starred" in mom.groups
    assert next(c for c in cs if c.name == "Chotu Kirana Store").name  # nickname-only contact keeps a name


def test_google_legacy_headers():
    cs, _ = load_file(fx("google_contacts_legacy.csv"))
    assert cs[0].name == "Rohan Kapoor" and cs[0].company == "Fabrikam Cloud" and cs[0].title == "VP Engineering"


def test_ids_are_stable_across_runs():
    a, _ = load_file(fx("linkedin_connections_full.csv"))
    b, _ = load_file(fx("linkedin_connections_full.csv"))
    assert [c.id for c in a] == [c.id for c in b]


# ---------- merge ----------

def test_exact_email_merges_across_sources_and_prefers_linkedin_job():
    _, m = everyone()
    aarti = [p for p in m.people if p.name == "Aarti Mehra"]
    # full LinkedIn + reduced LinkedIn (same URL) + Google (same email) = one person
    assert len(aarti) == 1
    a = aarti[0]
    assert set(a.sources) == {"google", "linkedin"}
    assert a.company == "Northwind Analytics" and a.phones == ["+12025550111"]


def test_shared_landline_is_not_merged_but_sent_to_review():
    _, m = everyone()
    names = {p.name for p in m.people}
    assert "Office Landline" in names and "Vikram Bose" in names
    assert any(r["kind"] == "shared_key" and "Vikram Bose" in r["names"] for r in m.review)


def test_same_name_without_shared_key_is_only_suggested():
    _, m = everyone()
    kabirs = [p for p in m.people if p.name == "Kabir Sethi"]
    assert len(kabirs) == 2
    assert any(r["kind"] == "same_name" and r["names"] == ["Kabir Sethi", "Kabir Sethi"] for r in m.review)


# ---------- minimize: the privacy gate ----------

def test_payload_never_contains_phones_full_emails_notes_or_urls():
    _, m = everyone()
    lines, _ = payload_lines(m.people)
    text = "\n".join(lines)
    assert_safe(text, m.people)
    assert "@" not in text and "linkedin.com" not in text and "Pune" not in text
    assert "555" not in text
    assert "personal:gmail.com" in text and "northwind.example" in text


def test_gate_refuses_phone_number_hidden_in_a_name():
    _, m = everyone()
    p = m.people[0]
    p.phones = ["+12025550199"]
    with pytest.raises(PrivacyError):
        assert_safe('{"name": "Raj 202 555 0199"}', [p])
    with pytest.raises(PrivacyError):
        assert_safe('{"name": "someone@x.example"}', [p])


def test_scrub_removes_numbers_typed_into_names():
    _, m = everyone()
    p = m.people[0]
    p.name = "Raj Cab 2025550177"
    assert "#" in payload(p, "c1")["name"] and "2025550177" not in json.dumps(payload(p, "c1"))


# ---------- rules ----------

def labels_by_name(people, rules):
    return {p.name: rules.label(p) for p in people}


def test_rules():
    _, m = everyone()
    r = Rules(PROFILE, CATS)
    lab = labels_by_name(m.people, r)
    assert lab["Aarti Mehra"].primary == "current_colleagues" and lab["Aarti Mehra"].confidence == "high"
    assert lab["Meera Iyer"].primary == "former_colleagues" and lab["Meera Iyer"].confidence == "medium"
    assert lab["Sana Qureshi"].primary == "school_college"
    assert lab["Mom"].primary == "family" and lab["Mom"].confidence == "high"
    assert lab["Priya Nair"].primary == "family" and "your label" in lab["Priya Nair"].evidence
    assert lab["Ramesh Plumber"].primary == "services"
    assert lab["Chotu Kirana Store"].primary == "services"
    assert lab["Dev Malhotra"] is None and lab["Neha Gill"] is None     # left for Claude
    assert "seniority:director+" in lab["Lee, Jr. Park"].tags if lab["Lee, Jr. Park"] else True
    kab = [p for p in m.people if p.name == "Kabir Sethi" and p.title]
    assert r.label(kab[0]).primary == "recruiters"


def test_rules_do_not_fire_on_surnames_or_partial_family_words():
    from contacts_sorter.merge import Person
    r = Rules(PROFILE, CATS)
    assert r.label(Person(id="x", name="Anita Cook")) is None
    assert r.label(Person(id="y", name="Ramesh Bhaiya Dairy")) is None   # ambiguous: Claude decides
    assert r.label(Person(id="z", name="Mama ji")).primary == "family"


# ---------- classify, with a fake Claude ----------

def fake_runner(answer_fn):
    calls = []

    def run(prompt):
        calls.append(prompt)
        lines = [json.loads(l) for l in prompt.split("Contacts:\n", 1)[1].split("\n\nReply with")[0].splitlines()]
        return json.dumps({"type": "result", "is_error": False, "result": "",
                           "structured_output": {"items": [x for x in map(answer_fn, lines) if x]}})
    run.calls = calls
    return run


def test_classify_validates_evidence_and_unknown_categories(tmp_path):
    _, m = everyone()
    rest = [p for p in m.people if Rules(PROFILE, CATS).label(p) is None]
    cl.BACKOFF = 0

    def answer(d):
        if d["name"] == "Lee, Jr. Park":
            return {"ref": d["ref"], "primary": "industry_network", "confidence": "high", "evidence": "Head of Design",
                    "industry": "Cloud"}
        if d["name"] == "Neha Gill":
            return {"ref": d["ref"], "primary": "close_friends", "confidence": "high", "evidence": "best friend"}
        if d["name"] == "Dev Malhotra":
            return {"ref": d["ref"], "primary": "not_a_category", "confidence": "high", "evidence": "Dev"}
        return {"ref": d["ref"], "primary": "unsorted", "confidence": "low", "evidence": ""}

    run = fake_runner(answer)
    out = cl.classify(rest, CATS, PROFILE, runner=run, cache_dir=str(tmp_path), log=lambda s: None)
    by = {p.name: out[p.id] for p in rest}
    assert by["Lee, Jr. Park"].primary == "industry_network" and by["Lee, Jr. Park"].confidence == "high"
    assert "industry:cloud" in by["Lee, Jr. Park"].tags and "seniority:VP & director" in by["Lee, Jr. Park"].tags
    assert by["Neha Gill"].confidence == "low" and "not found" in by["Neha Gill"].evidence   # made-up evidence
    assert by["Dev Malhotra"].primary == "unsorted"                  # invalid key -> re-asked -> unsorted
    assert len(run.calls) == 3                                        # 1 batch + 2 retries for the bad answer
    for prompt in run.calls:
        assert "@" not in prompt.split("Contacts:\n", 1)[1]

    run2 = fake_runner(lambda d: pytest.fail("should come from cache"))
    again = cl.classify([p for p in rest if p.name == "Lee, Jr. Park"], CATS, PROFILE, runner=run2,
                        cache_dir=str(tmp_path), log=lambda s: None)
    assert list(again.values())[0].primary == "industry_network" and not run2.calls


def test_parse_items_falls_back_to_text_and_raises_on_errors():
    assert cl.parse_items(json.dumps({"result": 'Sure: {"items": [{"ref": "c1", "primary": "x"}]}'}))[0]["ref"] == "c1"
    assert cl.parse_items("garbage") == []
    with pytest.raises(cl.ClaudeError):
        cl.parse_items(json.dumps({"is_error": True, "result": "Authentication error"}))


def test_prompt_contains_guardrails():
    p = cl.build_prompt(['{"ref": "c1", "name": "A B"}'], CATS, PROFILE)
    assert "Never infer anything from the apparent ethnicity" in p and "Northwind Analytics" in p


# ---------- export and score ----------

def all_labels(m):
    r = Rules(PROFILE, CATS)
    return {p.id: (r.label(p) or Label("unsorted", "low", "", "rules")) for p in m.people}


def test_export_files(tmp_path):
    _, m = everyone()
    labels = all_labels(m)
    counts = write_all(str(tmp_path), m.people, labels, CATS, m.review)
    assert sum(counts.values()) == len(m.people)
    rows = list(csv.DictReader(open(tmp_path / "sorted.csv", encoding="utf-8")))
    assert len(rows) == len(m.people)
    vcf = (tmp_path / "by_category" / "family.vcf").read_text()
    assert vcf.count("BEGIN:VCARD") == counts["family"] and "CATEGORIES:Family" in vcf
    g = list(csv.DictReader(open(tmp_path / "google_import.csv", encoding="utf-8")))
    assert all(r["Labels"].startswith("CS: ") for r in g)


def test_score_gate(tmp_path):
    _, m = everyone()
    gold = tmp_path / "gold.csv"
    gold_template(str(gold), m.people, n=50)
    rows = list(csv.DictReader(open(gold, encoding="utf-8")))
    truth = {"Lee, Jr. Park": "industry_network", "Neha Gill": "friends"}
    rules_lab = all_labels(m)
    for r in rows:
        r["gold"] = truth.get(r["name"], rules_lab[r["person_id"]].primary)
    with open(gold, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    combined = dict(rules_lab)
    lee = next(p for p in m.people if p.name == "Lee, Jr. Park")
    neha = next(p for p in m.people if p.name == "Neha Gill")
    combined[lee.id] = Label("industry_network", "high", "Head of Design", "claude")
    combined[neha.id] = Label("friends", "high", "label: Friends", "claude")
    res = score(str(gold), m.people, combined, PROFILE, CATS)
    assert res["rules_plus_claude"]["useful_correct_rate"] > res["rules_only"]["useful_correct_rate"]
    assert res["rules_plus_claude"]["accuracy_on_sorted"] == 1.0


def test_classify_stops_when_claude_always_errors(tmp_path):
    _, m = everyone()
    rest = [p for p in m.people if Rules(PROFILE, CATS).label(p) is None]
    cl.BACKOFF = 0

    def broken(prompt):
        return json.dumps({"is_error": True, "result": "Authentication error"})
    with pytest.raises(cl.ClaudeError):
        cl.classify(rest, CATS, PROFILE, runner=broken, cache_dir=str(tmp_path), log=lambda s: None)
    assert not os.path.exists(tmp_path / "claude_sonnet.json")


def test_linkedin_name_only_contacts_are_never_sent():
    from contacts_sorter.rules import linkedin_name_only
    _, m = everyone()
    by = {p.name: p for p in m.people}
    assert linkedin_name_only(by["Tanvi Rao"]) and linkedin_name_only(by["Dev Malhotra"])
    assert not linkedin_name_only(by["Aarti Mehra"])            # merged with Google, has a job
    assert not linkedin_name_only(by["Lee, Jr. Park"])          # has company and title


def test_e164_reads_national_and_international_formats():
    # 555-01xx is reserved for fictional use in North America
    from contacts_sorter.normalize import e164
    assert e164("(202) 555-0122", "US") == "+12025550122"
    assert e164("+1 202-555-0111", "IN") == "+12025550111"
    assert e164("12345", "IN") is None
