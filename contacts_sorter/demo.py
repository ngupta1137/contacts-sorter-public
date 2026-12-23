"""Demo mode: fictional exports and a simulated Claude, so the dashboard can be seen (and
screen-recorded) without real contacts or a signed-in Claude Code.

Everything here is invented. Company names are made up and every email uses a .example
domain. The simulated Claude answers only from the fields it is sent, like the real prompt
asks, and the dashboard labels the run "Demo".
"""
from __future__ import annotations

import csv
import json
import os
import random
import time

FIRST = ["Aarav", "Ananya", "Vihaan", "Diya", "Kabir", "Isha", "Arjun", "Meera", "Rohan", "Sana", "Kiran", "Tara",
         "Nikhil", "Pooja", "Siddharth", "Riya", "Aditya", "Neha", "Varun", "Kavya", "Daniel", "Sofia", "Liam",
         "Mei", "Omar", "Elena", "Noah", "Aisha", "Lucas", "Hana", "Ravi", "Leela", "Farhan", "Zoya", "Ishaan"]
LAST = ["Mehra", "Sethi", "Iyer", "Kapoor", "Qureshi", "Malhotra", "Rao", "Nair", "Gill", "Bose", "Menon", "Shah",
        "Verma", "Chopra", "Pillai", "Dutta", "Joshi", "Bhat", "Khanna", "Saxena", "Fernandes", "Park", "Novak",
        "Okafor", "Lindqvist", "Moreau", "Tanaka", "Haddad", "Silva", "Kowalski"]
COMPANIES = [  # invented
    ("Northwind Analytics", "northwind.example"), ("Contoso Retail", "contoso.example"),
    ("Tallgrass Labs", "tallgrass.example"), ("Quillon Systems", "quillon.example"),
    ("Brightmere Health", "brightmere.example"), ("Kestrel Freight", "kestrel.example"),
    ("Marrowfield Capital", "marrowfield.example"), ("Lumenhaus Media", "lumenhaus.example"),
    ("Orbitly Cloud", "orbitly.example"), ("Saffron Grid Energy", "saffrongrid.example"),
]
RECRUIT_FIRMS = [("Talentbridge Search", "talentbridge.example"), ("Hirewell Partners", "hirewell.example")]
TITLES = ["Software Engineer", "Senior Product Manager", "Data Scientist", "Engineering Manager", "VP Engineering",
          "Head of Design", "Account Executive", "Marketing Lead", "Financial Analyst", "Operations Manager",
          "Principal Consultant", "Co-founder & CEO", "UX Researcher", "Staff Engineer", "Director of Sales"]
RECRUIT_TITLES = ["Talent Acquisition Lead", "Technical Recruiter", "Senior Sourcer", "Executive Search Partner"]
FAMILY = ["Mom", "Papa", "Mama ji", "Bua", "Nani", "Chachu", "Didi"]
SERVICES = ["Ramesh Plumber", "Sunil Electrician", "Chotu Kirana Store", "Dr Kapoor Clinic", "Asha Maid",
            "City Cab Raju", "Laundry Express", "Sharma Tuition", "Gupta Pharmacy", "AC Repair Vinod"]
COMMUNITY = ["Rakesh Society Secretary", "Sunday Cricket Club - Amit", "Temple Trust Office", "RWA President Gupta"]

DEMO_PROFILE = {
    "region": "IN",
    "employers": [
        {"name": "Northwind Analytics", "aliases": ["Northwind"], "domains": ["northwind.example"], "current": True,
         "years": "2022-"},
        {"name": "Contoso Retail", "aliases": ["Contoso"], "domains": ["contoso.example"], "current": False,
         "years": "2017-2021"},
    ],
    "schools": [{"name": "Lakeside Institute of Technology", "aliases": ["LIT"]}],
}


def write_exports(folder: str, n_linkedin: int = 110, n_google: int = 70, seed: int = 11) -> list[str]:
    rng = random.Random(seed)
    os.makedirs(folder, exist_ok=True)
    used = set()

    def name():
        while True:
            n = (rng.choice(FIRST), rng.choice(LAST))
            if n not in used:
                used.add(n)
                return n

    li_rows, shared = [], []
    for i in range(n_linkedin):
        f, l = name()
        slug = f"{f}-{l}-demo{i}".lower()
        r = rng.random()
        if r < 0.12:
            co, dom = rng.choice(RECRUIT_FIRMS)
            title = rng.choice(RECRUIT_TITLES)
        elif r < 0.20:
            co, title, dom = "Lakeside Institute of Technology", rng.choice(["Student", "Assistant Professor"]), ""
        elif r < 0.30:
            co, title, dom = "", "", ""       # name only, as in post-Dec-2026 exports
        else:
            co, dom = rng.choice(COMPANIES)
            title = rng.choice(TITLES)
        email = f"{f}.{l}@{dom}".lower() if dom and rng.random() < 0.35 else ""
        li_rows.append([f, l, f"https://www.linkedin.com/in/{slug}", email, co, title,
                        f"{rng.randint(1, 28):02d} {rng.choice(['Jan', 'Mar', 'Jun', 'Sep', 'Nov'])} {rng.randint(2015, 2026)}"])
        if email and len(shared) < 12:
            shared.append((f, l, email, co, title))

    # Two bursts of connections, as after a conference and a meetup, so the demo shows
    # "possible events". The calendar file below names the first one.
    for i in range(8, 26):
        li_rows[i][6] = f"{12 + i % 2:02d} Mar 2025"
    for i in range(40, 48):
        li_rows[i][6] = "05 Nov 2023"
    with open(os.path.join(folder, "calendar.ics"), "w", encoding="utf-8", newline="") as fh:
        fh.write("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//contacts-sorter demo//EN\r\n"
                 "BEGIN:VEVENT\r\nSUMMARY:Lakeside Data Summit 2025 (fictional)\r\n"
                 "DTSTART;VALUE=DATE:20250311\r\nDTEND;VALUE=DATE:20250314\r\nEND:VEVENT\r\n"
                 "BEGIN:VEVENT\r\nSUMMARY:Family holiday\r\n"
                 "DTSTART;VALUE=DATE:20250301\r\nDTEND;VALUE=DATE:20250320\r\nEND:VEVENT\r\n"
                 "END:VCALENDAR\r\n")
    with open(os.path.join(folder, "Connections.csv"), "w", newline="", encoding="utf-8") as fh:
        fh.write('Notes:\n"Demo file. Every name and company here is fictional."\n\n')
        w = csv.writer(fh)
        w.writerow(["First Name", "Last Name", "URL", "Email Address", "Company", "Position", "Connected On"])
        w.writerows(li_rows)

    g_rows = []
    # 555-0100 to 555-0199 is reserved for fiction in every North American area code, so no
    # demo number can belong to a real person. 5 area codes give 500 numbers.
    phone = iter([f"+1 {a} 555 {n:04d}" for a in (202, 213, 312, 415, 617) for n in range(100, 200)])

    def ph():
        try:
            return next(phone)
        except StopIteration:
            raise ValueError("The demo has 500 fictional phone numbers; ask for fewer Google contacts") from None
    for f, l, email, co, title in shared:                 # same people as LinkedIn: merged by email
        g_rows.append([f, l, "* myContacts", email, ph(), "", ""])
    # possible duplicates for the review screen: the same name saved without a shared email or
    # number, and two relatives on one landline (never merged on its own)
    for f, l, url, email, co, title, _ in [r for r in li_rows if r[4]][3:5]:
        g_rows.append([f, l, "* myContacts", "", ph(), co, ""])
    land = ph()
    g_rows.append(["Ravi", "Kumar", "* myContacts ::: Family", "", land, "", ""])
    g_rows.append(["Sunita", "Kumar", "* myContacts ::: Family", "", land, "", ""])
    for nm in FAMILY:
        g_rows.append([nm, "", "* myContacts ::: * starred", "", ph(), "", ""])
    for nm in SERVICES + COMMUNITY:
        g_rows.append([nm, "", "* myContacts", "", ph(), "", ""])
    while len(g_rows) < n_google:
        f, l = name()
        r = rng.random()
        if r < 0.45:
            g_rows.append([f, l, "* myContacts", f"{f}_{rng.randint(10, 99)}_demo@gmail.com".lower(), ph(), "", ""])
        elif r < 0.6:
            g_rows.append([f, l, "* myContacts ::: Family", "", ph(), "", ""])
        else:
            g_rows.append([f, l, "* myContacts", "", ph(), "", ""])
    with open(os.path.join(folder, "contacts.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["First Name", "Last Name", "Labels", "E-mail 1 - Value", "Phone 1 - Value",
                    "Organization Name", "Organization Title"])
        w.writerows(g_rows)
    return [folder]


DEMO_GOAL = {"goal": {"type": "job", "functions": ["product", "engineering"], "level": "Manager & lead", "keywords": ["data", "platform"]},
             "targets": [{"name": "Tallgrass Labs", "aliases": []}, {"name": "Orbitly", "aliases": []},
                         {"name": "Brightmere Health", "aliases": []}, {"name": "Willowmark Studios", "aliases": []}], "sign_off": "Sam"}


def seed_networking(data_dir: str, exports: list[str]) -> None:
    """A fictional goal and a few fictional answers, so the Networking tab has something to show.
    Written once: what you change in the demo stays until you delete data/demo."""
    from . import network, relationships
    from .ingest import load_paths
    if not os.path.exists(network.path(data_dir)):
        network.save(data_dir, network.clean(DEMO_GOAL, {}))
    if os.path.exists(relationships.path(data_dir)):
        return
    jobs = [c for c in load_paths(exports)[0] if c.source == "linkedin" and c.title]
    at = lambda co, n: [c for c in jobs if c.company == co][n]
    rel: dict = {}
    for c, facts in [
        (at("Tallgrass Labs", 0), {"tier": "close", "needs": "an introduction to someone in hospital procurement"}),
        (at("Tallgrass Labs", 1), {"tier": "warm"}),
        (at("Orbitly Cloud", 0), {"tier": "dormant", "history": "confirmed", "shared": "Contoso Retail"}),
        (at("Brightmere Health", 0), {"tier": "warm", "offers": "knows hospital procurement teams"}),
        (at("Hirewell Partners", 0), {"tier": "warm", "connector": True}),
        (at("Kestrel Freight", 0), {"tier": "warm", "past_companies": ["Brightmere Health"]})]:
        relationships.update(rel, {c.id: [c.id]}, facts)
    relationships.save(data_dir, rel)


def simulated_claude(delay: float = 1.1, seed: int = 3):
    """A stand-in for `claude -p` that answers from the sent fields only."""
    rng = random.Random(seed)

    def answer(d: dict) -> dict:
        ref, name, title, co = d["ref"], d.get("name", ""), d.get("title", ""), d.get("company", "")
        low = name.lower()
        if any(w in low for w in ("society", "club", "rwa", "temple", "trust")):
            word = next(w for w in ("Society", "Club", "RWA", "Temple", "Trust") if w.lower() in low)
            return {"ref": ref, "primary": "community", "confidence": "medium", "evidence": word}
        if title or co:
            return {"ref": ref, "primary": "industry_network", "confidence": "medium", "evidence": title or co,
                    "industry": "technology"}
        doms = d.get("email_domains", [])
        if any(x.startswith("personal:") for x in doms):
            return {"ref": ref, "primary": "friends", "confidence": "low", "evidence": doms[0]}
        return {"ref": ref, "primary": "unsorted", "confidence": "low", "evidence": ""}

    def run(prompt: str) -> str:
        time.sleep(delay * (0.6 + rng.random() * 0.8))
        body = prompt.split("Contacts:\n", 1)[1].split("\n\nReply with", 1)[0]
        items = [answer(json.loads(l)) for l in body.splitlines() if l.strip()]
        return json.dumps({"type": "result", "is_error": False, "result": "", "structured_output": {"items": items}})
    return run
