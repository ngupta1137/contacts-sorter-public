"""Target companies, who can help, introduction paths, introductions to offer. Fictional data."""
import pytest

from contacts_sorter import network as nw
from contacts_sorter.merge import Person
from contacts_sorter.rules import Label, tags_for


def person(i, name, title="", company="", sources=("linkedin",)):
    return Person(id=f"p{i}", name=name, title=title, company=company, sources=list(sources), members=[f"m{i}"])


def net(rows, asks=None):
    """rows: (person, closeness, rel, category)"""
    ppl = [r[0] for r in rows]
    return nw.Net(ppl, {p.id: Label(cat, "high", "", "rules", tags_for(p)) for p, _, _, cat in rows},
                  {p.id: {"rel": rel} for p, _, rel, _ in rows if rel}, {p.id: [s, ["why"]] for p, s, _, _ in rows if s}, asks or {})


def cfg(kind="job", targets=("Contoso Retail",), functions=("product",), keywords=(), level="Manager & lead"):
    return nw.clean({"goal": {"type": kind, "functions": list(functions), "keywords": list(keywords), "level": level},
                     "targets": [t if isinstance(t, dict) else {"name": t} for t in targets]}, {})


@pytest.mark.parametrize("company,sure,check", [
    ("Contoso Retail", 1, 0), ("CONTOSO RETAIL PVT. LTD.", 1, 0), ("ContosoRetail", 1, 0), ("Contoso", 0, 1),
    ("Contoso Retail Foods", 0, 1), ("Contosoft", 0, 0), ("Retail", 0, 1), ("CTR", 1, 0), ("", 0, 0), ("AI", 0, 0)])
def test_company_names(company, sure, check):
    m = nw.Companies([{"name": "Contoso Retail", "aliases": ["CTR"]}], {}).match(company)
    assert (len(m[0]), len(m[1])) == (sure, check)


def test_an_answer_about_a_company_name_is_remembered_and_survives_an_edit():
    c = cfg()
    nw.answer(c, "Contoso Retail", "Contoso", "same")
    nw.answer(c, "Contoso Retail", "Contoso Retail Foods", "different")
    m = nw.Companies(c["targets"], c["answers"])
    assert m.match("Contoso")[0] == ["Contoso Retail"] and m.match("contoso retail foods") == ([], [])
    again = nw.clean({"goal": c["goal"], "targets": [{"name": "Contoso Retail"}, {"name": "Orbitly Cloud"}]}, c)
    assert again["answers"] == c["answers"]
    assert nw.clean({"goal": c["goal"], "targets": []}, c)["answers"] == {}
    with pytest.raises(ValueError):
        nw.answer(c, "Orbitly Cloud", "x", "same")


ROWS = [
    (person(1, "Asha Rao", "Senior Product Manager", "Contoso Retail"), 90, {}, "industry_network"),
    (person(2, "Ben Li", "Director of Product", "Contoso Retail"), 0, {}, "industry_network"),
    (person(3, "Cara Diaz", "Senior Product Manager", "Contoso Retail"), 44, {}, "industry_network"),
    (person(4, "Dev Nair", "Engineer", "Orbitly Cloud"), 70, {"past_companies": ["Contoso Retail Ltd"]}, "industry_network"),
    (person(5, "Eli Park", "Talent Partner", "Hirewell Partners"), 45, {}, "recruiters"),
    (person(6, "Fay Kim", "VP Product", "Contoso Retail"), 90, {"exclude": True}, "industry_network"),
    (person(7, "Gia Shah"), 90, {}, "unsorted"),
    (person(8, "Hugo Moreau", "Buyer", "Contoso Foods"), 0, {}, "industry_network"),
    (person(9, "Ines Silva", "Intern", "Contoso Retail"), 90, {}, "industry_network"),
]


def lists(res):
    return {x["kind"]: [r["name"] for r in x["people"]] for x in res["lists"]}


def test_who_can_help_with_a_job():
    r = nw.who(net(ROWS, {"p1": "Your message of 2026-12-01 is still open"}), cfg())
    got = lists(r)
    assert got["referral"] == ["Asha Rao"]                       # 44 is not enough, an intern cannot refer, excluded is out
    assert got["hiring-manager"] == ["Ben Li"]
    assert "Dev Nair" in got["insider"]
    assert got["connector"] == ["Eli Park"]
    assert "Fay Kim" not in str(r["lists"]) and r["excluded"] == 1 and r["no_job"] == 1
    asha = r["lists"][0]["people"][0]
    assert (asha["closeness"], asha["relevance"], asha["rank"]) == (90, 90, 90) and asha["also"] == ["Insider view"]
    assert asha["blocked"].startswith("Your message")
    c = r["coverage"][0]
    assert (c["now"], c["before"], c["strong"], c["weak"], c["status"]) == (4, 1, 3, 2, "covered")
    assert r["check"] == []                                      # 'Contoso Foods' only shares a word


def test_coverage_words():
    def status(*close):
        rows = [(person(i, f"A{i} B", "Buyer", "Contoso Retail"), s, {}, "industry_network") for i, s in enumerate(close)]
        return nw.who(net(rows), cfg())["coverage"][0]["status"]
    assert [status(70, 0), status(45), status(44), status()] == ["covered", "thin", "weak only", "no path"]


def test_keywords_are_whole_words_and_other_goals_have_lists():
    rows = [(person(1, "Asha Rao", "Chairman", "Tallgrass Retail"), 50, {}, "founders_execs"),
            (person(2, "Ben Li", "AI Researcher", "Orbitly Cloud"), 50, {}, "industry_network"),
            (person(3, "Cara Diaz", "Partner", "Marrowfield Capital"), 50, {}, "investors")]
    r = lists(nw.who(net(rows), cfg("pitch", keywords=["AI"])))
    assert r["expert"] == ["Ben Li"] and r["customer"] == ["Ben Li"] and r["investor"] == ["Cara Diaz"]
    for g in nw.GOALS:
        assert [x["kind"] for x in nw.who(net(rows), cfg(g))["lists"]] == nw.GOALS[g][1]


@pytest.mark.parametrize("change", [{"goal": {"type": "x"}}, {"goal": None}, {"targets": "a"}, {"targets": [{"name": "..."}]},
                                    {"targets": [{"name": f"Co{i}"} for i in range(51)]}])
def test_bad_goals_are_refused(change):
    ok = {"goal": {"type": "job", "functions": [], "keywords": [], "level": "Senior"}, "targets": []}
    nw.clean(ok, {})
    with pytest.raises(ValueError):
        nw.clean({**ok, **change}, {})


PASTE = """Asha Rao
Asha Rao, PhD
\u2022 1st degree connection
Senior Product Manager at Contoso Retail
Message
Dr. Dev K. Nair (He/Him)
Cara Diaz, Priya Menon and 12 other mutual connections
Gia Shah"""


def test_paths_rank_and_report_what_did_not_match():
    twin = (person(20, "Cara Diaz", "Buyer", "Lumenhaus Media"), 10, {}, "industry_network")
    phone = (person(21, "Gia Shah", sources=("google",)), 90, {}, "friends")
    rows = [r if r[0].id != "p3" else (r[0], 44, {"history": "confirmed"}, r[3]) for r in ROWS] + [twin, phone]
    r = nw.paths(net(rows), "Zed Novak", "Contoso Retail", PASTE)
    assert [(p["name"], p["rank"]) for p in r["people"]] == [("Asha Rao", 100), ("Gia Shah", 90), ("Dev Nair", 70),
                                                             ("Cara Diaz", 69), ("Cara Diaz", 10)]
    by = {p["id"]: p for p in r["people"]}
    assert by["p7"]["namesakes"] == 1 and "p21" not in by        # the phone-only namesake is not a LinkedIn mutual
    assert by["p3"]["namesakes"] == 2 and by["p4"]["near"] and not by["p1"]["near"]
    assert r["unmatched"] == ["Priya Menon"] and not r["weak"] and r["direct"] == []


def test_paths_when_you_know_them_or_only_weakly_know_the_mutuals():
    n = net(ROWS)
    r = nw.paths(n, "Asha Rao", "", "Cara Diaz\nFay Kim")
    assert [d["name"] for d in r["direct"]] == ["Asha Rao"] and r["weak"] and r["left_out"] == 1
    assert nw.paths(n, "Zed Novak", "", "")["people"] == []
    with pytest.raises(ValueError):
        nw.paths(n, " ", "", "Asha Rao")


def test_introductions_to_offer():
    rows = [(person(1, "Asha Rao", company="Contoso Retail"), 50, {"needs": "Looking for cloud architects"}, "friends"),
            (person(2, "Ben Li", company="Orbitly Cloud"), 50, {"offers": "Cloud architect advice"}, "friends"),
            (person(3, "Cara Diaz", company="Contoso Retail Ltd"), 50, {"offers": "cloud architect"}, "friends"),
            (person(4, "Dev Nair"), 50, {"offers": "looking for help, work advice"}, "friends"),
            (person(5, "Eli Park"), 90, {"offers": "cloud", "exclude": True}, "friends")]
    got = nw.pairs(net(rows))
    assert [(x["needs"]["name"], x["offers"]["name"], x["topic"]) for x in got] == [("Asha Rao", "Ben Li", "cloud, architects")]
