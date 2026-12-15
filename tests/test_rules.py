"""Richer rules, your own keyword rules and the profile form. All people here are fictional."""
import json
import os

import pytest

from contacts_sorter import profile as prof
from contacts_sorter.merge import Person
from contacts_sorter import classify as cl
from contacts_sorter.rules import Rules, seniority, tags_for

ROOT = os.path.dirname(os.path.dirname(__file__))
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = json.load(open(os.path.join(ROOT, "profile.example.json")))


def who(title="", company="", name="Sam Lee", sources=("linkedin",), **kw):
    return Person(id="x", name=name, title=title, company=company, sources=list(sources), **kw)


def phone(name, title="", company="", **kw):
    return who(title, company, name, sources=("google",), **kw)


def key(p, profile=PROFILE, fallback=True):
    lab = Rules(profile, CATS, fallback=fallback).label(p)
    return lab.primary if lab else None


@pytest.mark.parametrize("title,company,want", [
    ("Co-Founder & CEO", "Brightloop Labs", "founders_execs"),
    ("Founder", "", "founders_execs"),
    ("Chief Technology Officer", "Pinecrest Health", "founders_execs"),
    ("Managing Director", "Harbor Logistics", "founders_execs"),
    ("Product Owner", "Harbor Logistics", "industry_network"),           # not an owner of the business
    ("Vice President, Engineering", "Harbor Logistics", "tech_leaders"),  # not a president
    ("Executive Assistant to the CEO", "Harbor Logistics", "industry_network"),
    ("Partner", "Peakstone Ventures", "investors"),
    ("Angel Investor", "", "investors"),
    ("Investor Relations Manager", "Harbor Logistics", "industry_network"),
    ("Associate", "Bluegate Capital", "investors"),
    ("Senior Consultant", "Deloitte", "consulting"),
    ("Engagement Manager", "Willow Advisory", "consulting"),
    ("Software Engineer", "Google", "big_tech"),
    ("Director of AI", "Harbor Logistics", "tech_leaders"),
    ("Head of Data Science", "Pinecrest Health", "tech_leaders"),
    ("Staff Engineer", "Pinecrest Health", "tech_leaders"),
    ("Director of Marketing", "Pinecrest Health", "industry_network"),
    ("Software Engineer", "Harbor Logistics", "industry_network"),
    ("Technical Recruiter", "Google", "recruiters"),
    ("Executive Search Partner", "Hirewell Partners", "recruiters"),                      # recruiter beats big tech
    ("Founder", "Northwind Analytics", "current_colleagues"),             # your employer beats founder
])
def test_professional_segments(title, company, want):
    assert key(who(title, company)) == want


def test_fallback_only_when_claude_is_off():
    p = who("Software Engineer", "Harbor Logistics")
    assert key(p, fallback=True) == "industry_network"
    assert key(p, fallback=False) is None            # left for Claude when Claude is on
    assert key(who("", "")) is None                  # no job on record: stays Unsorted


def test_name_alone_never_picks_a_work_category():
    # a name that happens to contain a keyword must not become a founder or big tech contact
    assert key(who(name="Google Founder")) is None


def test_your_keyword_rules_win_and_unknown_categories_are_skipped():
    profile = dict(PROFILE, keyword_rules=[
        {"category": "clients_partners", "words": ["Harbor Logistics"]},
        {"category": "community", "words": ["Society"]},
        {"category": "no_such_category", "words": ["Founder"]},
    ])
    assert key(who("Co-Founder", "Harbor Logistics"), profile) == "clients_partners"
    assert key(phone("Ravi Society Guard"), profile) == "community"
    assert key(who(name="Ravi Society Guard"), profile) is None        # community is not a LinkedIn category
    assert key(who("Founder", "Brightloop Labs"), profile) == "founders_execs"
    lab = Rules(profile, CATS).label(who("", "Harbor Logistics Pvt Ltd"))
    assert lab.evidence == "your rule: company has 'Harbor Logistics'"
    assert key(who("", "Harborview"), profile) == "industry_network"   # whole words only


def test_removed_category_rules_are_skipped():
    cats = [c for c in CATS if c["key"] not in ("founders_execs", "big_tech")]
    lab = Rules(PROFILE, cats, fallback=True).label(who("Founder", "Google"))
    assert lab.primary == "industry_network"


# ---------- profile form ----------

def test_profile_clean_resolves_labels_and_checks_fields():
    d = prof.clean({"region": "us", "employers": [
        {"name": " Northwind  Analytics ", "aliases": ["Northwind", "northwind"], "domains": ["@Northwind.example"],
         "current": True}],
        "schools": [{"name": "Lakeside Institute", "aliases": ["LIT"]}],
        "keyword_rules": [{"category": "Investors & VCs", "words": ["Peak Fund", "x"], "from": "rules"},
                          {"category": "clients_partners", "words": ["Harbor"], "from": "clients"}]}, CATS)
    assert d["region"] == "US"
    assert d["employers"][0] == {"name": "Northwind Analytics", "aliases": ["Northwind"],
                                 "domains": ["northwind.example"], "current": True}
    assert d["keyword_rules"][0] == {"category": "investors", "words": ["Peak Fund"], "from": "rules"}
    with pytest.raises(ValueError, match="Unknown category"):
        prof.clean({"keyword_rules": [{"category": "Pals", "words": ["a b"]}]}, CATS)
    with pytest.raises(ValueError, match="Unknown category"):
        prof.clean({"keyword_rules": [{"category": "Unsorted", "words": ["a b"]}]}, CATS)
    with pytest.raises(ValueError, match="2-letter"):
        prof.clean({"region": "India"}, CATS)
    with pytest.raises(ValueError, match="domains"):
        prof.clean({"employers": [{"name": "A", "domains": ["not a domain"]}]}, CATS)
    with pytest.raises(ValueError, match="longer than"):
        prof.clean({"schools": [{"name": "x" * 500}]}, CATS)


# ---------- LinkedIn and phone category sets ----------

def test_linkedin_and_phone_get_their_own_categories():
    assert key(who(name="Mom")) is None                              # family is not a LinkedIn category
    assert key(phone("Mom")) == "family"
    assert key(phone("Amit", "Software Engineer", "Harbor Logistics")) == "work_contacts"
    assert key(who("Software Engineer", "Harbor Logistics")) == "industry_network"
    assert key(phone("Priya", "Co-Founder", "Brightloop Labs")) == "work_contacts"   # founders is LinkedIn-only
    both = who("Co-Founder", "Brightloop Labs", name="Priya Nair", sources=("linkedin", "google"))
    assert key(both) == "founders_execs"
    assert key(phone("Technical Recruiter Sam", "Technical Recruiter")) == "recruiters"   # in both sets


@pytest.mark.parametrize("name,want", [
    ("Ravi Office", "work_contacts"), ("Neha Ex-Colleague", "work_contacts"), ("Kiran Client", "clients_partners"),
    ("Arjun College", "school_college"), ("Meera Hostel", "school_college"), ("Sharma ji Society", "community"),
    ("Flat 402 Rao", "community"), ("Ramesh Plumber", "services"), ("Sam Lee", None),
])
def test_phone_saved_name_words(name, want):
    assert key(phone(name), fallback=False) == want


# ---------- tags: seniority and how you know them ----------

@pytest.mark.parametrize("title,want", [
    ("Co-Founder & CEO", "Executive"), ("Chief Operating Officer", "Executive"), ("Partner", "Executive"),
    ("Talent Partner", "Mid-level"), ("Product Owner", "Mid-level"), ("Vice President, Sales", "VP & director"),
    ("Head of Design", "VP & director"), ("Associate Director", "VP & director"), ("Senior Engineering Manager", "Manager & lead"),
    ("Tech Lead", "Manager & lead"), ("Senior Software Engineer", "Senior"), ("Principal Engineer", "Senior"),
    ("Data Analyst", "Mid-level"), ("Software Engineering Intern", "Entry"), ("Junior Designer", "Entry"),
    ("Executive Assistant to the CEO", "Mid-level"), ("", "No title"),
])
def test_seniority_from_title(title, want):
    assert seniority(title) == want


def test_how_you_know_them_tags():
    profile = {"employers": [{"name": "Contoso Retail", "years": "2018-2021"}, {"name": "Northwind", "years": "2022-"}],
               "schools": [{"name": "Lakeside Institute", "years": "2010-2014"}]}
    p = who("Software Engineer", "Harbor Logistics", connected_on="2019-05-02", sources=("linkedin", "google"))
    t = tags_for(p, profile)
    assert "seniority:Mid-level" in t and "connected:2019" in t
    assert "how:Connected while you were at Contoso Retail" in t
    assert "how:In your phone and on LinkedIn" in t
    assert not any("Northwind" in x or "Lakeside" in x for x in t)
    assert "how:Connected while you were at Northwind" in tags_for(who(connected_on="2026-01-01"), profile)


def test_claude_cannot_put_a_linkedin_contact_in_a_phone_category(tmp_path):
    people = [who("Analyst", "Harbor Logistics", name="Sam Lee")]
    cats = json.load(open(os.path.join(ROOT, "categories.json")))
    cl.BACKOFF = 0

    def run(prompt):
        ref = json.loads(prompt.split("Contacts:\n", 1)[1].splitlines()[0])["ref"]
        return json.dumps({"structured_output": {"items": [
            {"ref": ref, "primary": "family", "confidence": "high", "evidence": "Analyst"}]}})
    out = cl.classify(people, cats, PROFILE, runner=run, cache_dir=str(tmp_path), log=lambda s: None)
    lab = out["x"]
    assert lab.primary == "unsorted" and "not a category for this contact's source" in lab.evidence
    assert "(phone contacts only)" in cl.build_prompt(["{}"], cats, PROFILE)


def test_profile_years():
    d = prof.clean({"employers": [{"name": "A", "years": "2018 - now"}, {"name": "B", "years": "2015-2017"}],
                    "schools": [{"name": "S", "years": "2010-2014"}]}, CATS)
    assert [e.get("years") for e in d["employers"]] == ["2018-", "2015-2017"] and d["schools"][0]["years"] == "2010-2014"
    with pytest.raises(ValueError, match="2018-2021"):
        prof.clean({"employers": [{"name": "A", "years": "since 2018"}]}, CATS)
    with pytest.raises(ValueError, match="before the start"):
        prof.clean({"employers": [{"name": "A", "years": "2020-2018"}]}, CATS)
