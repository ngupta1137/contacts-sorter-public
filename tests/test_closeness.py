"""Closeness: your answer wins, shared history counts once, records survive merges. Fictional data."""
import datetime as dt

import pytest

from contacts_sorter import relationships as rl
from contacts_sorter import strength
from contacts_sorter.merge import Person
from contacts_sorter.rules import Label, seniority, tags_for

TODAY = dt.date(2026, 12, 23)
P = Person(id="p", name="Asha Rao", sources=["linkedin"], connected_on="2019-05-01", members=["m1"])
GUESS = ["how:Connected while you were at Contoso Retail"]


def s(lab, **rel):
    return strength.score(P, lab, {"rel": rel}, TODAY)


def test_your_answer_is_the_score():
    lab = Label("family", "high", "", "you", GUESS)
    assert [s(lab, tier=t)[0] for t in rl.TIERS] == [90, 70, 45, 20]
    assert [strength.band(x) for x in (90, 70, 69, 45, 44, 25, 24, 0)] == \
        ["strong", "strong", "medium", "medium", "weak", "weak", "cold", "cold"]


def test_shared_history_is_counted_once_and_a_guess_is_labelled():
    other, former = Label("industry_network", "low", "", "rules", GUESS), Label("former_colleagues", "medium", "", "rules", GUESS)
    assert s(other) == (8, ["possible shared history (not confirmed): Contoso Retail (+8)"])
    assert s(former)[0] == 10                                        # category 10 beats guess 8; never 18
    assert s(former, history="confirmed", shared="Contoso Retail") == (25, ["you confirmed shared history: Contoso Retail (+25)"])
    assert s(former, history="rejected")[0] == 0
    assert s(Label("friends", "high", "", "you", GUESS), history="confirmed")[0] == 40


def test_merged_records_keep_leave_out_and_newest_answer():
    rel = {}
    rl.update(rel, {"a": ["m1"]}, {"tier": "close", "exclude": True})
    rl.update(rel, {"b": ["m2"]}, {"tier": "warm", "needs": "a cloud architect"})
    v = rl.view(rel, ["m1", "m2"])
    assert v == {"tier": "warm", "needs": "a cloud architect", "exclude": True}
    rl.update(rel, {"ab": ["m1", "m2"]}, {"tier": "", "exclude": False})
    assert rl.view(rel, ["m1", "m2"]) == {"needs": "a cloud architect"} == rl.view(rel, ["m1"])
    rl.update(rel, {"ab": ["m1", "m2"]}, {"needs": ""})
    assert rel == {}


@pytest.mark.parametrize("bad", [{}, None, {"tier": "best"}, {"nope": 1}, {"needs": "x" * 301}, {"exclude": "yes"},
                                 {"past_companies": "Contoso"}, {"history": "maybe"}])
def test_bad_records_are_refused(bad):
    with pytest.raises(ValueError):
        rl.update({}, {"a": ["m"]}, bad)


@pytest.mark.parametrize("title,level,func", [
    ("Production Supervisor", "Manager & lead", None), ("Senior PM, Payments", "Senior", "product"),
    ("Product Manager", "Mid-level", "product"), ("Senior Product Manager", "Senior", "product"),
    ("Director, Product Management", "VP & director", "product"), ("Product Designer", "Mid-level", "design"),
    ("Product Marketing Manager", "Manager & lead", "marketing"), ("Luxury Retail Buyer", "Mid-level", None),
    ("Account Manager", "Mid-level", "sales"), ("Engineering Manager", "Manager & lead", "engineering")])
def test_level_and_function(title, level, func):
    got = [t[9:] for t in tags_for(Person(id="x", name="X", title=title)) if t.startswith("function:")]
    assert (seniority(title), got) == (level, [func] if func else [])


def test_newest_answer_wins_when_the_clock_does_not_move(monkeypatch):
    """Windows clocks can tick every 15 ms, and any clock can be set back."""
    class Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 23, 12, 0, 0)

    monkeypatch.setattr(rl.dt, "datetime", Frozen)
    rel = {}
    for i, tier in enumerate(["close", "warm", "weak"]):
        rl.update(rel, {"x": [f"m{i}"]}, {"tier": tier})
    assert rl.view(rel, ["m0", "m1", "m2"]) == {"tier": "weak"}
