"""The ask limits, message checks, links and double opt-in. Fictional data."""
import datetime as dt
import json

import pytest

from contacts_sorter import outreach as ot
from contacts_sorter.merge import Person

D0 = dt.date(2026, 12, 23)
day = lambda n: D0 + dt.timedelta(days=n)
A = Person(id="a", name="Dr. Asha Rao", title="CEO", urls=["https://www.linkedin.com/in/asha-rao"], phones=["+12025550123"],
           emails=["asha@contoso.example"], members=["m1", "m2"])
B = Person(id="b", name="Ben Li", urls=["https://www.linkedin.com/in/ben"], members=["m3"])


def new(d, p=A, kind="insider", today=D0, **k):
    return ot.create(d, p, kind, k.pop("channel", "linkedin"), k.pop("reason", "I saw your talk."),
                     k.pop("ctx", {"company": "Contoso Retail"}), k.pop("rel", {}), "Sam", today, **k)


def send(d, a, today=D0):
    x = a["follow"] or a
    ot.edit(d, a["id"], "Hello, one question?", "linkedin", ["linkedin"])
    ot.approve(d, a["id"], "Hello, one question?", False)
    assert x["approved"]
    return ot.sent(d, a["id"], "strong", today)


def fresh():
    return {"asks": [], "intros": []}


def test_one_open_ask_and_sixty_days():
    d = fresh()
    a = new(d)
    with pytest.raises(ValueError, match="in progress"):
        new(d)
    split = Person(id="z", name="Asha Rao", urls=A.urls, members=["m2"])           # same human after a re-sort or a split
    with pytest.raises(ValueError, match="in progress"):
        new(d, split)
    new(d, B)
    send(d, a)
    with pytest.raises(ValueError, match="still open"):
        new(d, today=day(90))                                                    # open stays open, however old
    ot.outcome(d, a["id"], "closed", day(20))
    with pytest.raises(ValueError, match="2027-02-21"):
        new(d, today=day(59))
    assert new(d, today=day(60))


@pytest.mark.parametrize("result,free", [("warm", True), ("met", True), ("replied", False), ("declined", False), ("closed", False)])
def test_only_a_warm_reply_frees_them_early(result, free):
    d = fresh()
    ot.outcome(d, send(d, new(d))["id"], result, day(2))
    assert (ot.blocked(d["asks"], A.members, day(3)) == "") is free


def test_a_warm_reply_does_not_excuse_a_later_cold_one():
    d = fresh()
    ot.outcome(d, send(d, new(d))["id"], "warm", day(1))
    ot.outcome(d, send(d, new(d, today=day(2)), day(2))["id"], "closed", day(20))
    assert "Wait until 2027-02-23" in ot.blocked(d["asks"], A.members, day(21))


def test_one_follow_up_from_day_seven_then_close():
    d = fresh()
    a = send(d, new(d))
    assert [ot.stage(a, day(n)) for n in (0, 6, 7, 10, 11)] == ["waiting", "waiting", "follow", "follow", "late"]
    with pytest.raises(ValueError, match="2026-12-30"):
        ot.follow_up(d, a["id"], day(6))
    ot.follow_up(d, a["id"], day(7))
    assert ot.stage(a, day(7)) == "draft"
    with pytest.raises(ValueError, match="Fill in"):                             # the follow-up needs your words too
        ot.approve(d, a["id"], a["follow"]["message"], False)
    send(d, a, day(8))
    assert (a["sent"], a["follow"]["sent"]) == ("2026-12-23", "2026-12-31")
    with pytest.raises(ValueError, match="limit"):
        ot.follow_up(d, a["id"], day(30))
    assert [ot.stage(a, day(n)) for n in (14, 15)] == ["last", "close"]
    ot.outcome(d, a["id"], "closed", day(15))
    assert "2027-03-01" in ot.blocked(d["asks"], A.members, day(16))             # counted from the last message


def test_nothing_is_queued_without_approval_of_the_exact_words():
    d = fresh()
    a = new(d)
    with pytest.raises(ValueError, match="Approve"):
        ot.sent(d, a["id"], "strong", D0)
    with pytest.raises(ValueError, match="Save your changes"):
        ot.approve(d, a["id"], a["message"] + "!", False)
    ot.approve(d, a["id"], a["message"], False)
    assert ot.queued(d) == [a]
    ot.edit(d, a["id"], a["message"] + " Thanks", "email", ot.channels(A))
    assert ot.queued(d) == []
    ot.approve(d, a["id"], a["message"], False)
    ot.sent(d, a["id"], "strong", D0)
    for f in (lambda: ot.edit(d, a["id"], "x", "email", ["email"]), lambda: ot.sent(d, a["id"], "x", D0), lambda: ot.discard(d, a["id"])):
        with pytest.raises(ValueError):
            f()
    with pytest.raises(ValueError):
        ot.unsend(d, a["id"], day(1))
    ot.unsend(d, a["id"], D0)
    ot.discard(d, a["id"])
    assert d["asks"] == []


def test_queue_holds_fifteen():
    d = fresh()
    for i in range(16):
        a = new(d, Person(id=f"q{i}", name=f"Q {i}", urls=B.urls, members=[f"q{i}"]))
        if i < 15:
            ot.approve(d, a["id"], a["message"], False)
    with pytest.raises(ValueError, match="15 messages"):
        ot.approve(d, a["id"], a["message"], False)


def test_drafts_never_invent():
    guess = {"tier": "dormant"}
    t = ot.draft(A, "referral", guess, "", {})
    assert t.startswith("Hi Asha,") and "[Why them" in t and "[company]" in t and "We know each other" not in t
    known = ot.draft(A, "advice", {"history": "confirmed", "shared": "Contoso Retail"}, "I liked your post.", {})
    assert "We know each other from Contoso Retail." in known
    for kind in ot.KINDS:
        text = ot.draft(A, kind, {"tier": "weak"}, "x", {"company": "Contoso Retail", "target": "Zed Novak", "topic": "cloud"})
        assert not any(e for e in ot.checks(text, "email")["errors"] if "private" in e)
        assert text.count("?") <= 1 and not ot.checks(text, "email")["warnings"]


def test_checks():
    c = ot.checks("I hope this finds you well. Can we talk? When? [topic]", "text")
    assert c["errors"] == ["Fill in or remove: [topic]"] and len(c["warnings"]) == 2
    assert ot.checks("As a weak tie, hello", "text")["errors"]
    assert ot.checks("", "text")["errors"] == ["The message is empty"]
    long = "word " * 70
    assert ot.checks(long, "linkedin", senior=True)["warnings"] and not ot.checks(long, "linkedin")["warnings"]


@pytest.mark.parametrize("url,want", [
    ("https://www.linkedin.com/in/asha-rao?x=1", "https://www.linkedin.com/in/asha-rao"), ("in.linkedin.com/in/asha/", "https://www.linkedin.com/in/asha"),
    ("https://www.linkedin.com/in/%E0%A4%86", "https://www.linkedin.com/in/%E0%A4%86"),
    ("https://evil.example/linkedin.com/in/asha", ""), ("https://linkedin.com.evil.example/in/asha", ""), ("https://linkedin.com@evil.example/in/a", ""),
    ("javascript:alert(1)//linkedin.com/in/a", ""), ("https://www.linkedin.com/company/x", ""), ("http://[bad", "")])
def test_only_real_linkedin_profiles_are_linked(url, want):
    assert ot.linkedin_link([url]) == want


def test_links_escape_the_message():
    msg = "Hi & bye?\n#1 100%"
    assert ot.link(A, "whatsapp", msg) == "https://wa.me/12025550123?text=Hi%20%26%20bye%3F%0A%231%20100%25"
    assert ot.link(A, "text", msg).startswith("sms:+12025550123?&body=Hi%20%26")
    assert ot.link(A, "email", msg, "A&B") == "mailto:asha@contoso.example?subject=A%26B&body=Hi%20%26%20bye%3F%0A%231%20100%25"
    odd = Person(id="o", name="O", emails=["a?bcc=x@y.example"], phones=["98100"], members=["o"])
    assert ot.link(odd, "email", "m").startswith("mailto:a%3Fbcc%3Dx@y.example?") and ot.channels(odd) == ["email"]


def test_reply_rate_waits_for_twenty_settled():
    asks = [{"sent": "2026-01-01", "outcome": "warm" if i % 4 == 0 else "closed", "band": "strong"} for i in range(19)]
    asks.append({"sent": "2026-01-01", "outcome": "", "band": "weak"})
    assert ot.reply_rate(asks)["bands"] == []
    asks[-1]["outcome"] = "declined"
    assert ot.reply_rate(asks)["bands"] == [{"band": "strong", "n": 19, "replied": 5}, {"band": "weak", "n": 1, "replied": 1}]


def test_introductions_need_both_yeses_in_order():
    d = fresh()
    i = ot.start_intro(d, "k", A, B, "cloud", D0)
    with pytest.raises(ValueError):
        ot.start_intro(d, "k", A, B, "cloud", D0)
    with pytest.raises(ValueError, match="first"):
        ot.may_ask(i, "offers")
    with pytest.raises(ValueError, match="first"):
        ot.answer_intro(d, i["id"], "offers", True, D0)
    a = ot.create(d, A, "intro-offer", "linkedin", "", {"topic": "cloud"}, {}, "", D0, intro=i["id"])
    assert "Ben" not in a["message"] and not ot.checks(a["message"], "linkedin")["errors"]
    assert ot.blocked(d["asks"], A.members, D0) == ""                            # offering help does not use up the ask
    ot.approve(d, a["id"], a["message"], False)
    ot.sent(d, a["id"], "strong", D0)
    ot.answer_intro(d, i["id"], "needs", True, D0)
    assert a["outcome"] == "warm" and ot.intro_text(i) == ""
    b = ot.create(d, B, "intro-check", "linkedin", "", {"topic": "cloud"}, {}, "", D0, intro=i["id"])
    assert "Asha" not in b["message"] and "Rao" not in b["message"]
    with pytest.raises(ValueError, match="Both"):
        ot.finish_intro(d, i["id"], "introduced")
    ot.answer_intro(d, i["id"], "offers", True, D0)                              # answered in person: unsent draft is dropped
    assert b not in d["asks"]
    text = ot.intro_text(i, "Sam")
    assert "Hi Asha and Ben," in text and "contoso.example" not in text and "555" not in text
    ot.finish_intro(d, i["id"], "introduced")
    assert i["done"] == "introduced"


def test_intro_messages_only_exist_inside_an_introduction():
    with pytest.raises(ValueError):
        new(fresh(), kind="intro-check")


def test_files_round_trip(tmp_path):
    d = fresh()
    new(d)
    ot.save(str(tmp_path), d)
    assert ot.load(str(tmp_path)) == json.loads(json.dumps(d))
