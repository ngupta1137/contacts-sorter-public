"""Outreach you send yourself: limits, starter drafts, checks, a send queue, a log, and
introductions between two of your contacts. Lives in data/outreach.json.

The app never sends anything. "Open" only opens your own LinkedIn, WhatsApp, text or email app;
you paste or press send there, then tell the log you did.

Limits, enforced here and not only in the page:
  - one open ask per person
  - no new ask within 60 days of the last message, unless they replied warmly
  - one follow-up, from 7 days after the message; after that, close it
  - at most 15 approved messages waiting to be sent
  - a changed message needs approving again
  - in an introduction, the second person is asked only after the first said yes, and neither
    is named to the other until both have
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
from urllib.parse import quote, unquote, urlparse

from . import normalize as nz
from .merge import Person
from .network import HELP

WAIT_DAYS, FOLLOW_FROM, FOLLOW_TO, CLOSE_AFTER, QUEUE_MAX, RATE_MIN = 60, 7, 10, 7, 15, 20
MAX_MESSAGE, MAX_REASON = 4000, 500
CHANNELS = {"linkedin": "LinkedIn", "whatsapp": "WhatsApp", "text": "Text message", "email": "Email"}
OUTCOMES = {"warm": "Replied warmly", "replied": "Replied", "met": "Met or spoke", "declined": "Declined", "closed": "Closed, no reply"}
KINDS = {**{k: v[0] for k, v in HELP.items()}, "introduction": "Ask for an introduction",
         "intro-offer": "Offer an introduction", "intro-check": "Check before introducing", "other": "Something else"}
GIVES = {"intro-offer"}          # an offer to help is not an ask, so it neither uses nor needs the budget


def path(data_dir: str) -> str:
    return os.path.join(data_dir, "outreach.json")


def load(data_dir: str) -> dict:
    d = {}
    if os.path.exists(path(data_dir)):
        with open(path(data_dir), encoding="utf-8") as f:
            d = json.load(f)
    return {"asks": d.get("asks", []), "intros": d.get("intros", [])}


def save(data_dir: str, d: dict) -> None:
    os.makedirs(data_dir, exist_ok=True)
    tmp = path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path(data_dir))


def _day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def last_sent(a: dict) -> str:
    return max(a.get("sent") or "", (a.get("follow") or {}).get("sent") or "")


# ---------- the ask budget ----------

def blocked(asks: list[dict], members, today: dt.date, ignore: str = "") -> str:
    """Why this person cannot be asked now, or "" when they can."""
    ms = set(members)
    wait = ""
    for a in asks:
        if a["id"] == ignore or a["kind"] in GIVES or not ms & set(a["members"]):
            continue
        if not a.get("sent"):
            return "You already have a message to them in progress"
        if not a.get("outcome"):
            return f"Your message of {a['sent']} is still open"
        if a["outcome"] not in ("warm", "met"):
            free = _day(last_sent(a)) + dt.timedelta(days=WAIT_DAYS)
            if today < free:
                wait = max(wait, free.isoformat())
    return f"You asked them recently. Wait until {wait}" if wait else ""


def get(d: dict, ask_id) -> dict:
    a = next((a for a in d["asks"] if a["id"] == ask_id), None)
    if not a:
        raise ValueError("That message is no longer in the log")
    return a


# ---------- drafts ----------

def first_name(name: str) -> str:
    return next((w for w in (name or "").split() if nz.name_tokens(w)), "") or "there"


def _ask_line(kind: str, ctx: dict) -> str:
    co = ctx.get("company") or "[company]"
    who = ctx.get("target") or "[the person you want to meet]"
    topic = ctx.get("topic") or "[topic]"
    return {
        "referral": f"I am looking at [the role] at {co}. Would you be comfortable referring me, or pointing me to the right person?",
        "hiring-manager": f"I am interested in what your team does at {co}. Would you have 15 minutes to tell me what you need most right now?",
        "insider": f"Could I ask you for 15 minutes on what working at {co} is really like?",
        "advice": "You are a step ahead of me on a path I am considering: [the path]. Would you have 15 minutes to share what you would do differently?",
        "connector": "I am trying to meet [the kind of person]. Is there one person you would suggest I speak to? I can send a short note for you to forward.",
        "expert": "I am working on [what you are working on] and would value your view on one thing: [your one question]",
        "customer": "I am working on [what it does, in one line]. Would you try it and tell me honestly what does not work?",
        "investor": "I am working on [what it does, in one line]. Would you be open to a short conversation?",
        "candidate": "I am looking for [the role, in one line]. Would you, or someone you know, be interested in hearing more?",
        "reconnect": "No ask from me. I would simply like to hear how you are.",
        "introduction": f"I would like to meet {who}" + (f" at {ctx['company']}" if ctx.get("company") else "") + ". "
                        "Would you be comfortable checking with them first whether they are open to a short call? "
                        "If you do not know them well, no problem at all.\n\nHere is a note you can forward:\n"
                        "[Who you are, what you would like from them and why them, in three sentences]",
        "intro-offer": f"I know someone who may be able to help with {topic}. Would you like an introduction? If so, I will check with them first.",
        "intro-check": f"Someone I know is looking for help with {topic}, and I thought of you. Would you be open to an introduction? No problem at all if not.",
    }.get(kind, "[What you would like to ask]")


def draft(p: Person, kind: str, rel: dict, reason: str, ctx: dict, sign_off: str = "") -> str:
    """A starting point. It states only what you confirmed or typed: anything else is a [gap] that
    you must fill, and approval is refused while a gap remains."""
    parts = [f"Hi {first_name(p.name)},"]
    if rel.get("tier") == "dormant":
        parts.append("It has been a while, and I hope you are well.")
    if rel.get("history") == "confirmed" and rel.get("shared") and rel.get("tier") not in ("close", "warm"):
        parts.append(f"We know each other from {rel['shared']}.")
    if reason or kind not in ("intro-offer", "intro-check"):
        parts.append(reason or "[Why them, in your own words: one real detail]")
    text = "\n\n".join(x for x in (parts[0], " ".join(parts[1:]), _ask_line(kind, ctx)) if x)
    return text + (f"\n\n{sign_off}" if sign_off else "")


STOCK = ["hope this finds you well", "hope this email finds you", "pick your brain", "touch base", "circle back", "just checking in",
         "keep an eye out", "synergy", "synergies", "to whom it may concern", "low-hanging fruit", "open to anything",
         "quick favor", "quick favour", "i know you are busy", "i know you're busy", "leverage your network"]
PRIVATE = re.compile(r"\b(closeness|tie[- ]strength|relationship strength|(weak|strong|medium|cold|dormant) tie|hiring-manager list|"
                     r"contacts sorter)\b", re.I)


def checks(text: str, channel: str, senior: bool = False) -> dict:
    """errors stop approval; warnings are advice. The word limits are rules of thumb."""
    errors, warnings = [], []
    if not text.strip():
        errors.append("The message is empty")
    gaps = re.findall(r"\[[^\]\n]{2,}\]", text)
    if gaps:
        errors.append("Fill in or remove: " + "; ".join(gaps[:4]))
    m = PRIVATE.search(text)
    if m:
        errors.append(f"'{m.group(0)}' is private to you. Take it out")
    body, words = text.lower().replace("\u2019", "'"), len(text.split())
    cap = {"linkedin": 60, "whatsapp": 50, "text": 40, "email": 80}[channel] if senior else \
        {"linkedin": 100, "whatsapp": 80, "text": 60, "email": 150}[channel]
    if words > cap:
        warnings.append(f"{words} words. Aim for {cap} or fewer on {CHANNELS[channel]}" + (" to a senior person" if senior else ""))
    stock = [s for s in STOCK if re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", body)]
    if stock:
        warnings.append("Stock phrases: " + ", ".join(stock))
    if text.count("?") > 1:
        warnings.append(f"{text.count('?')} questions. Ask for one thing")
    return {"errors": errors, "warnings": warnings, "words": words}


# ---------- links that open your own apps ----------

def linkedin_link(urls: list[str]) -> str:
    """Only a real linkedin.com/in/ profile, rebuilt from its parts; exports are untrusted text."""
    for u in urls:
        try:
            x = urlparse(u if "://" in u else "https://" + u)
            host = (x.hostname or "").lower()
        except ValueError:
            continue
        m = re.fullmatch(r"/in/([^/]+)/?.*", x.path)
        if x.scheme in ("http", "https") and (host == "linkedin.com" or host.endswith(".linkedin.com")) and m:
            return "https://www.linkedin.com/in/" + quote(unquote(m.group(1)), safe="")
    return ""


def _mobile(p: Person) -> str:
    return next((x for x in p.phones if re.fullmatch(r"\+\d{8,15}", x)), "")


def channels(p: Person) -> list[str]:
    out = ["linkedin"] if linkedin_link(p.urls) else []
    if _mobile(p):
        out += ["whatsapp", "text"]
    if any(nz.email(e) for e in p.emails):
        out.append("email")
    return out


def link(p: Person, channel: str, text: str, subject: str = "") -> str:
    if channel == "linkedin":
        return linkedin_link(p.urls)
    if channel in ("whatsapp", "text"):
        n = _mobile(p)
        if not n:
            return ""
        return f"https://wa.me/{n[1:]}?text={quote(text, safe='')}" if channel == "whatsapp" else f"sms:{n}?&body={quote(text, safe='')}"
    mail = next((e for e in map(nz.email, p.emails) if e), "")
    return f"mailto:{quote(mail, safe='@')}?subject={quote(subject, safe='')}&body={quote(text, safe='')}" if mail else ""


# ---------- one message, from draft to outcome ----------

def _message(v) -> str:
    if not isinstance(v, str) or len(v) > MAX_MESSAGE:
        raise ValueError(f"A message is at most {MAX_MESSAGE} characters")
    return v.replace("\r\n", "\n").strip()


def create(d: dict, p: Person, kind: str, channel: str, reason: str, ctx: dict, rel: dict, sign_off: str, today: dt.date,
           intro: str = "") -> dict:
    if kind not in KINDS or (kind in ("intro-offer", "intro-check") and not intro):
        raise ValueError("Choose what to ask for")
    if channel not in channels(p):
        raise ValueError(f"No {CHANNELS.get(channel, 'such')} address for {p.name or 'this person'} in your contacts")
    if rel.get("exclude"):
        raise ValueError("You asked to leave them out of networking")
    if not isinstance(reason, str) or len(reason) > MAX_REASON:
        raise ValueError(f"The reason is at most {MAX_REASON} characters")
    why = "" if kind in GIVES else blocked(d["asks"], p.members, today)
    if why:
        raise ValueError(why)
    ctx = {k: " ".join(v.split())[:200] for k, v in (ctx or {}).items() if k in ("company", "target", "topic") and isinstance(v, str)}
    a = {"id": "a_" + secrets.token_hex(6), "members": p.members, "name": p.name, "kind": kind, "channel": channel, "ctx": ctx,
         "message": draft(p, kind, rel, " ".join(reason.split()), ctx, sign_off), "approved": False,
         "created": today.isoformat(), "sent": "", "band": "", "outcome": "", "closed": "", "follow": None}
    if intro:
        a["intro"] = intro
    d["asks"].append(a)
    return a


def _live(a: dict) -> dict:
    """The part being written now: the follow-up once there is one, else the message itself."""
    return a["follow"] if a.get("follow") else a


def queued(d: dict) -> list[dict]:
    return [a for a in d["asks"] if not a.get("outcome") and _live(a)["approved"] and not _live(a)["sent"]]


def edit(d: dict, ask_id, message, channel, avail: list[str]) -> dict:
    a = get(d, ask_id)
    x = _live(a)
    if x["sent"] or a["outcome"]:
        raise ValueError("Already sent. The log keeps what you sent")
    if channel not in avail:
        raise ValueError("They have no address for that in your contacts")
    x["message"], a["channel"], x["approved"] = _message(message), channel, False
    return a


def approve(d: dict, ask_id, message, senior: bool) -> dict:
    """Approves exactly the wording passed in, so what you read is what is queued."""
    a = get(d, ask_id)
    x = _live(a)
    if x["sent"] or a["outcome"]:
        raise ValueError("Already sent")
    if _message(message) != x["message"]:
        raise ValueError("Save your changes first, then approve")
    bad = checks(x["message"], a["channel"], senior)["errors"]
    if bad:
        raise ValueError(". ".join(bad))
    if not x["approved"] and len(queued(d)) >= QUEUE_MAX:
        raise ValueError(f"{QUEUE_MAX} messages are already waiting. Send some first")
    x["approved"] = True
    return a


def sent(d: dict, ask_id, band: str, today: dt.date) -> dict:
    a = get(d, ask_id)
    x = _live(a)
    if x["sent"] or a["outcome"]:
        raise ValueError("Already marked as sent")
    if not x["approved"]:
        raise ValueError("Approve the wording first")
    if x is a and a["kind"] not in GIVES:
        why = blocked(d["asks"], a["members"], today, ignore=a["id"])
        if why:
            raise ValueError(why)
    x["sent"] = today.isoformat()
    if x is a:
        a["band"] = band                 # as it was that day, so later changes do not rewrite the reply rate
    return a


def unsend(d: dict, ask_id, today: dt.date) -> dict:
    """For a mistaken click, on the same day only."""
    a = get(d, ask_id)
    x = _live(a)
    if a["outcome"] or x["sent"] != today.isoformat():
        raise ValueError("Only a message marked as sent today can be undone")
    x["sent"] = ""
    return a


def follow_up(d: dict, ask_id, today: dt.date) -> dict:
    a = get(d, ask_id)
    if not a["sent"] or a["outcome"]:
        raise ValueError("Only an open message can be followed up")
    if a.get("follow"):
        raise ValueError("One follow-up is the limit. If they do not reply, close it")
    if a["kind"] in GIVES:
        raise ValueError("An offer needs no follow-up")
    due = _day(a["sent"]) + dt.timedelta(days=FOLLOW_FROM)
    if today < due:
        raise ValueError(f"Too soon. You can follow up from {due.isoformat()}")
    a["follow"] = {"message": f"Hi {first_name(a['name'])},\n\n[One new or useful detail, or cut this line]\n\n"
                              "My message from last week may have been buried. If now is not a good time, no problem at all.",
                   "approved": False, "sent": ""}
    return a


def outcome(d: dict, ask_id, what, today: dt.date) -> dict:
    a = get(d, ask_id)
    if what == "":                       # reopen after a mistaken click
        if a["outcome"]:
            others = blocked(d["asks"], a["members"], today, ignore=a["id"]) if a["kind"] not in GIVES else ""
            if "progress" in others or "open" in others:
                raise ValueError("You have a newer message to them, so this one cannot be reopened")
            a["outcome"] = a["closed"] = ""
        return a
    if what not in OUTCOMES:
        raise ValueError("Choose an outcome")
    if not a["sent"]:
        raise ValueError("Mark it as sent first, or discard it")
    if a.get("follow") and not a["follow"]["sent"]:
        a["follow"] = None               # an unsent follow-up is moot once there is an outcome
    a["outcome"], a["closed"] = what, today.isoformat()
    return a


def discard(d: dict, ask_id) -> None:
    a = get(d, ask_id)
    if a.get("follow") and not a["follow"]["sent"]:
        a["follow"] = None
    elif a["sent"]:
        raise ValueError("A sent message stays in the log. Close it instead")
    else:
        d["asks"].remove(a)


def stage(a: dict, today: dt.date) -> str:
    """draft, queued, waiting, follow (due), late, last (follow-up sent, wait), close (time to close), done"""
    if a["outcome"]:
        return "done"
    x = _live(a)
    if not x["sent"]:
        return "queued" if x["approved"] else "draft"
    age = (today - _day(x["sent"])).days
    if x is not a or a["kind"] in GIVES:
        return "close" if age >= CLOSE_AFTER else "last"
    return "waiting" if age < FOLLOW_FROM else "follow" if age <= FOLLOW_TO else "late"


def reply_rate(asks: list[dict]) -> dict:
    """Replies by closeness when sent. Counts settled messages only, and says nothing below 20."""
    done = [a for a in asks if a.get("sent") and a.get("outcome")]
    n_sent = sum(1 for a in asks if a.get("sent"))
    out = {"sent": n_sent, "settled": len(done), "need": RATE_MIN, "bands": []}
    if len(done) >= RATE_MIN:
        for b in ("strong", "medium", "weak", "cold"):
            xs = [a for a in done if a["band"] == b]
            if xs:
                out["bands"].append({"band": b, "n": len(xs), "replied": sum(1 for a in xs if a["outcome"] != "closed")})
    return out


# ---------- introductions between two of your contacts ----------

def start_intro(d: dict, key: str, needs: Person, offers: Person, topic: str, today: dt.date) -> dict:
    if any(i["key"] == key for i in d["intros"]):
        raise ValueError("You already started this introduction")
    i = {"id": "i_" + secrets.token_hex(6), "key": key, "topic": topic[:200], "created": today.isoformat(), "done": "",
         "needs": {"members": needs.members, "name": needs.name, "answer": ""},
         "offers": {"members": offers.members, "name": offers.name, "answer": ""}}
    d["intros"].append(i)
    return i


def get_intro(d: dict, intro_id) -> dict:
    i = next((i for i in d["intros"] if i["id"] == intro_id), None)
    if not i:
        raise ValueError("That introduction is no longer in the log")
    return i


def may_ask(i: dict, side: str) -> None:
    if side not in ("needs", "offers"):
        raise ValueError("Bad side")
    if i["done"]:
        raise ValueError("This introduction is finished")
    if side == "offers" and i["needs"]["answer"] != "yes":
        raise ValueError(f"Ask {i['needs']['name']} first. Nobody is approached about them until they say yes")


def answer_intro(d: dict, intro_id, side, yes, today: dt.date) -> dict:
    i = get_intro(d, intro_id)
    may_ask(i, side)
    if not isinstance(yes, bool):
        raise ValueError("Answer yes or no")
    i[side]["answer"] = "yes" if yes else "no"
    if side == "needs" and not yes:
        i["offers"]["answer"] = ""
    if not yes:
        i["done"] = "declined"
    for a in list(d["asks"]):
        if a.get("intro") == i["id"] and a["kind"] == ("intro-offer" if side == "needs" else "intro-check") and not a["outcome"]:
            if a["sent"]:
                outcome(d, a["id"], "warm" if yes else "declined", today)
            else:
                d["asks"].remove(a)
    return i


def finish_intro(d: dict, intro_id, what) -> None:
    i = get_intro(d, intro_id)
    if what == "remove":
        d["intros"].remove(i)
        d["asks"] = [a for a in d["asks"] if a.get("intro") != i["id"] or a["sent"]]
    elif what == "introduced":
        if not (i["needs"]["answer"] == i["offers"]["answer"] == "yes"):
            raise ValueError("Both people have to say yes first")
        i["done"] = "introduced"
    else:
        raise ValueError("Bad action")


def intro_text(i: dict, sign_off: str = "") -> str:
    """The message to both, only once both agreed. Names only: no numbers or addresses."""
    if not (i["needs"]["answer"] == i["offers"]["answer"] == "yes"):
        return ""
    a, b = i["needs"]["name"], i["offers"]["name"]
    return (f"Hi {first_name(a)} and {first_name(b)},\n\nYou both said yes to an introduction, so here it is.\n\n"
            f"{a}: [one line on who they are]\n{b}: [one line on who they are]\n\n"
            f"The topic is {i['topic']}. I will leave you two to take it from here." + (f"\n\n{sign_off}" if sign_off else ""))
