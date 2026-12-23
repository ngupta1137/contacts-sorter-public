"""Deterministic first pass. Free, instant, explainable; Claude only sees what this leaves.

Each rule yields a Label with the evidence it used, in order of precedence (see
Rules._candidates). The first one whose category applies to the contact wins:
LinkedIn contacts get the professional set, phone (Google) contacts the personal set,
someone in both gets both ("sources" in categories.json). A category removed from
categories.json is skipped. Tags (seniority, function, how you know them) are filters
for the dashboard, never categories.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .merge import Person
from .model import ADDRESS_BOOKS, NAME_ONLY_SOURCES, PERSONAL_SOURCES
from .normalize import name_tokens


@dataclass
class Label:
    primary: str
    confidence: str            # high | medium | low
    evidence: str
    by: str                    # rules | claude | you
    tags: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


RECRUITER = re.compile(r"\b(recruit\w*|executive search|talent acquisition|talent partner|sourcer|sourcing|headhunt\w*|staffing|"
                       r"hiring (manager|partner)|people partner|hr business partner|placement)\b", re.I)
FAMILY_WORDS = {
    "mom", "mother", "mum", "mummy", "mommy", "maa", "ma", "amma", "ammi", "mammi", "dad", "father", "papa", "pappa",
    "daddy", "pitaji", "abba", "appa", "bhaiya", "bhai", "didi", "dada", "dadi", "nana", "nani", "mama", "mami",
    "mausi", "masi", "mausa", "chacha", "chachi", "chachu", "bua", "fufa", "phupha", "tauji",
    "grandma", "grandpa", "granny", "uncle", "aunty", "auntie", "aunt", "sis", "sister", "bro", "brother",
    "wifey", "hubby", "wife", "husband", "beta", "beti", "jiju", "bhabhi", "devar", "nanad", "sasur", "saas",
    "my", "ji", "home",
}
FAMILY_CORE = FAMILY_WORDS - {"my", "ji", "home", "bhai", "bro", "sis", "uncle", "aunty", "auntie", "aunt", "didi"}
SERVICE = re.compile(r"\b(plumber|electrician|carpenter|maid|cab|taxi|salon|parlou?r|"
                     r"clinic|hospital|pharmacy|chemist|medical|dentist|courier|delivery|milk|dhobi|laundry|"
                     r"tailor|mechanic|garage|gas|cylinder|bank|insurance|broker|tutor|tuition|pest|ac repair|"
                     r"repair|service|services|travels|kirana|store|shop|caterer|florist|physio|gym trainer)\b",
                     re.I)

FUNCTION = [("engineering", r"engineer|developer|\bsde\b|devops|architect|programmer|data scien|machine learning|\bml\b"),
            ("design", r"design|\bux\b|\bui\b"), ("product", r"\bproducts?\b(?! marketing)|\bpm\b"),
            ("sales", r"\bsales\b|account (executive|manager)|business development|\bbd\b"),
            ("marketing", r"marketing|growth|brand|content"), ("hr", r"\bhr\b|human resources|people|talent|recruit"),
            ("finance", r"financ|account(ant|ing)|controller|cfo|investment|analyst, (equity|credit)"),
            ("operations", r"operations|supply chain|logistics"), ("consulting", r"consult"),
            ("academia", r"professor|lecturer|teacher|student|research")]


# Titles. Whole words, case-insensitive. Each pattern was written against the failure cases in
# tests/test_rules.py (Product Owner, Vice President, Investor Relations, Assistant to the CEO).
NOT_EXEC = re.compile(r"\b(assistant|executive assistant|\bea\b|office of|secretary|intern)\b", re.I)
EXEC = re.compile(r"\b(founder|co-?founder|cofounder|founding partner|proprietor|chairman|chairwoman|chairperson|"
                  r"chief [a-z&]+(?: [a-z&]+)? officer|ceo|cto|cfo|coo|cmo|cpo|cio|ciso|cso|cro|cdo|chro|caio|"
                  r"(?<!vice )(?<!vice-)president|managing director|(?<!product )(?<!process )(?<!business )owner)\b", re.I)
INVESTOR_TITLE = re.compile(r"\b(venture capital\w*|venture partner|vc|angel investor|angel|investor(?! relations)|"
                            r"general partner|limited partner|private equity|investment (?:partner|principal|team))\b", re.I)
FUND_COMPANY = re.compile(r"\b(ventures|venture partners|venture capital|capital partners|vc|private equity|"
                          r"angel network|family office|investments|fund)\b|\bcapital$", re.I)
FUND_ROLE = re.compile(r"\b(partner|principal|associate|analyst|investment\w*|managing director|investor|"
                       r"vice president|vp)\b", re.I)
CONSULT_COMPANY = re.compile(r"\b(consulting|consultancy|consultants|advisory)\b", re.I)
CONSULTANCIES = ["McKinsey", "McKinsey & Company", "Boston Consulting Group", "BCG", "Bain", "Bain & Company",
                 "Deloitte", "Accenture", "PwC", "PricewaterhouseCoopers", "EY", "Ernst & Young", "KPMG",
                 "Kearney", "A.T. Kearney", "Oliver Wyman", "Roland Berger", "Strategy&", "L.E.K.", "LEK Consulting",
                 "ZS Associates", "Alvarez & Marsal", "FTI Consulting", "Booz Allen", "Booz Allen Hamilton"]
BIG_TECH = ["Google", "Alphabet", "DeepMind", "Google DeepMind", "Microsoft", "Amazon", "AWS", "Amazon Web Services",
            "Apple", "Meta", "Facebook", "Instagram", "WhatsApp", "Netflix", "NVIDIA", "Salesforce", "Oracle", "Adobe",
            "IBM", "Intel", "Cisco", "SAP", "Uber", "LinkedIn", "OpenAI", "Anthropic", "Samsung", "Qualcomm",
            "ServiceNow", "Atlassian", "Snowflake", "Databricks", "Stripe", "Airbnb", "X Corp", "Twitter", "ByteDance",
            "TikTok", "Tesla", "Intuit", "VMware", "Dell", "HP", "Hewlett Packard Enterprise", "Workday", "PayPal"]
LEADER = re.compile(r"\b(vp|svp|evp|avp|vice president|director|head|principal|distinguished|fellow|staff|"
                    r"engineering manager|chief architect|lead architect)\b", re.I)
TECH_FUNC = re.compile(r"\b(engineer\w*|software|platform|data|ai|a\.i\.|artificial intelligence|machine learning|"
                       r"ml|genai|gen ai|generative ai|llm|deep learning|technology|tech|cloud|security|infrastructure|"
                       r"devops|sre|architect\w*|analytics|product|research scientist|applied scientist|it)\b", re.I)
NOT_TECH = re.compile(r"\b(marketing|sales|hr|human resources|finance|legal|recruit\w*|talent)\b", re.I)
MAX_KEYWORD_RULES = 200


def _match(text: str, names: list[str]) -> str | None:
    """Whole-word, case-insensitive match of any name inside text; returns the name matched."""
    for n in names:
        if n and re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text, re.I):
            return n
    return None


PHONE_COMMUNITY = re.compile(r"\b(neighbou?r|society|rwa|flat|apartments?|apt|tower|colony|residency|"
                             r"temple|mandir|gurudwara|church|mosque|masjid|satsang|club|association|ngo|"
                             r"volunteer|cricket|football|badminton|yoga)\b", re.I)
PHONE_SCHOOL = re.compile(r"\b(school|college|clg|hostel|batch|batchmate|classmate|alumni|university|teacher|"
                          r"professor|prof)\b", re.I)
PHONE_WORK = re.compile(r"\b(office|work|colleague|coworker|co-worker|ex-?colleague|boss)\b", re.I)
PHONE_CLIENT = re.compile(r"\b(client|customer|vendor|supplier)\b", re.I)

# Seniority from the job title alone. First match wins, top to bottom.
SENIORITY_LEVELS = [
    ("Executive", re.compile(r"\b(founder|co-?founder|cofounder|chief [a-z&]+(?: [a-z&]+)? officer|ceo|cto|cfo|coo|"
                             r"cmo|cpo|cio|ciso|cro|cdo|chro|caio|(?<!vice )(?<!vice-)president|chairman|chairwoman|"
                             r"chairperson|managing director|managing partner|(?<!talent )(?<!people )(?<!business )"
                             r"(?<!channel )(?<!venture )partner(?! manager)|(?<!product )(?<!process )(?<!business )owner)\b", re.I)),
    ("VP & director", re.compile(r"\b(vp|svp|evp|avp|vice president|vice-president|director|head of|head|"
                                 r"general manager|gm|venture partner)\b", re.I)),
    ("Manager & lead", re.compile(r"\b(manager|lead|team lead|supervisor|mgr)\b", re.I)),
    ("Senior", re.compile(r"\b(senior|sr|principal|staff|distinguished|fellow|architect|expert)\b", re.I)),
    ("Entry", re.compile(r"\b(intern|internship|trainee|junior|jr|graduate|apprentice|student|fresher|"
                         r"entry level|entry-level)\b", re.I)),
]
SENIORITY_ORDER = [n for n, _ in SENIORITY_LEVELS] + ["Mid-level", "No title"]


# Product, program, project and account managers usually manage work, not people.
IC_MANAGER = re.compile(r"\b(product|program|programme|project|account) (manager|mgr)\b", re.I)


def seniority(title: str) -> str:
    """A level from the title's words. 'Mid-level' means a title with no seniority word."""
    if not (title or "").strip():
        return "No title"
    if re.search(r"\b(assistant to|executive assistant|office of|secretary to)\b", title, re.I):
        return "Mid-level"                     # Executive Assistant to the CEO
    title = IC_MANAGER.sub(r"\1", title)
    for name, rx in SENIORITY_LEVELS:
        if rx.search(title):
            return name
    return "Mid-level"


def _years(spec) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})?\s*", str(spec or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 9999)


def tags_for(p: Person, profile: dict | None = None) -> list[str]:
    """Filters for the dashboard, never categories: seniority, function, how you know them."""
    t = p.title or ""
    tags = ["seniority:" + seniority(t)]
    for name, pat in FUNCTION:
        if re.search(pat, t, re.I):
            tags.append("function:" + name)
            break
    if "linkedin" in p.sources and (ADDRESS_BOOKS & set(p.sources)):
        tags.append("how:In your phone and on LinkedIn")
    if "facebook" in p.sources:
        tags.append("how:Facebook friend")
    year = int(p.connected_on[:4]) if p.connected_on[:4].isdigit() else None
    if year:
        tags.append(f"connected:{year}")
        for kind, items in (("at", (profile or {}).get("employers", [])), ("at", (profile or {}).get("schools", []))):
            for it in items:
                span = _years(it.get("years"))
                if span and span[0] <= year <= span[1]:
                    tags.append(f"how:Connected while you were {kind} {it['name']}")
    return tags


def kinds(p: Person) -> set[str]:
    """Which category sets apply: LinkedIn contacts get professional categories, phone,
    Google, Outlook, Telegram and Facebook contacts get personal ones, someone in both gets both."""
    k = set()
    if "linkedin" in p.sources:
        k.add("linkedin")
    if PERSONAL_SOURCES & set(p.sources) or not p.sources:
        k.add("phone")
    return k


class Rules:
    def __init__(self, profile: dict, categories: list[dict], fallback: bool = False):
        self.cats = {c["key"]: c for c in categories}
        self.profile = profile
        self.employers = profile.get("employers", [])
        self.schools = profile.get("schools", [])
        self.fallback = fallback
        # Your own rules: [{"category": key, "words": [...]}]. Unknown categories are skipped.
        self.keyword_rules = [r for r in profile.get("keyword_rules", [])[:MAX_KEYWORD_RULES]
                              if r.get("category") in self.cats and r.get("category") != "unsorted" and r.get("words")]

    def allowed(self, key: str, p: Person) -> bool:
        """The category exists and belongs to one of this contact's sets. A category with
        no "sources" in categories.json applies to everyone."""
        c = self.cats.get(key)
        if not c:
            return False
        src = c.get("sources")
        return not src or bool(set(src) & kinds(p))

    def label(self, p: Person) -> Label | None:
        for lab in self._candidates(p):
            if self.allowed(lab.primary, p):
                lab.tags = tags_for(p, self.profile)
                return lab
        return None

    def _candidates(self, p: Person):
        """Every rule that fires, in order of precedence. label() keeps the first one whose
        category applies to this contact's source."""
        title, company, name = p.title or "", p.company or "", p.name or ""
        phone = "phone" in kinds(p)

        # 1. The person's own Google label, when it names a category.
        for g in p.groups:
            g0 = g.lstrip("* ").strip().lower()
            for key, c in self.cats.items():
                if key == "unsorted":
                    continue
                if g0 in (key.replace("_", " "), c["label"].lower()) or (key == "family" and g0 in ("family", "relatives")):
                    yield Label(key, "high", f"your label: {g.lstrip('* ')}", "rules")

        # 2. Your own keyword rules win over every built-in rule.
        for r in self.keyword_rules:
            for field_name, text in (("company", company), ("title", title), ("name", name),
                                     ("label", " | ".join(p.groups))):
                hit = _match(text, r["words"])
                if hit:
                    yield Label(r["category"], "high", f"your rule: {field_name} has '{hit}'", "rules")

        # 3. Recruiters by title.
        if RECRUITER.search(title):
            yield Label("recruiters", "high", f"title: {title}", "rules")

        # 4. Employers, by email domain (strong) or company name.
        domains = {e.split("@", 1)[1] for e in p.emails if "@" in e}
        for emp in self.employers:
            names = [emp["name"], *emp.get("aliases", [])]
            key = "current_colleagues" if emp.get("current") else "former_colleagues"
            hit_dom = next((d for d in emp.get("domains", []) if d.lower() in domains), None)
            if hit_dom:
                yield Label(key, "high", f"email domain: {hit_dom}", "rules")
            elif _match(company, names):
                yield Label(key, "high" if emp.get("current") else "medium", f"company: {company}", "rules")

        # 5. Schools named in company or title (students, alumni groups, teachers).
        for s in self.schools:
            hit = _match(f"{company} | {title}", [s["name"], *s.get("aliases", [])])
            if hit:
                yield Label("school_college", "medium", f"company/title names your school: {hit}", "rules")

        # 6. Family: the whole name is relationship words ("Mom", "Mama ji", "Papa home").
        toks = name_tokens(name)
        if toks and all(t in FAMILY_WORDS for t in toks) and any(t in FAMILY_CORE for t in toks):
            yield Label("family", "high", f"name: {name}", "rules")

        # 7. Phone contacts: words you typed into the saved name ("Ravi Office", "Neha College",
        #    "Sharma ji Society"). Only for phone contacts: on LinkedIn the name is the person's own.
        if phone:
            for rx, key in ((PHONE_CLIENT, "clients_partners"), (PHONE_WORK, "work_contacts"),
                            (PHONE_SCHOOL, "school_college"), (PHONE_COMMUNITY, "community")):
                m = rx.search(name)
                if m:
                    yield Label(key, "medium", f"saved name has '{m.group(0)}': {name}", "rules")

        # 8. Service words in the name, only when there is no job on record.
        if not company and not title:
            if SERVICE.search(name):
                yield Label("services", "medium", f"name: {name}", "rules")

        if not (title or company):
            return

        # 9. Investors: an explicit investing title, or an investing role at a fund.
        if INVESTOR_TITLE.search(title):
            yield Label("investors", "high", f"title: {title}", "rules")
        elif company and FUND_COMPANY.search(company) and FUND_ROLE.search(title):
            yield Label("investors", "medium", f"company: {company}; title: {title}", "rules")

        # 10. Founders and CXOs.
        if EXEC.search(title) and not NOT_EXEC.search(title):
            yield Label("founders_execs", "high", f"title: {title}", "rules")

        # 11. Consulting firms.
        if company:
            hit = _match(company, CONSULTANCIES)
            if hit or CONSULT_COMPANY.search(company):
                yield Label("consulting", "high" if hit else "medium", f"company: {company}", "rules")

        # 12. Big tech.
        if company and _match(company, BIG_TECH):
            yield Label("big_tech", "high", f"company: {company}", "rules")

        # 13. Tech and AI leaders: a senior title in a tech function.
        if LEADER.search(title) and TECH_FUNC.search(title) and not NOT_TECH.search(title):
            yield Label("tech_leaders", "high", f"title: {title}", "rules")

        # 14. Anyone else with a job on record: LinkedIn -> industry network, phone -> work.
        #     Only when Claude is off, so Claude still sees these when it is on.
        if self.fallback:
            what = f"company: {company}" if company else f"title: {title}"
            yield Label("industry_network", "medium", f"has a job on record, no closer match ({what})", "rules")
            yield Label("work_contacts", "medium", f"has a job on record, no closer match ({what})", "rules")


def linkedin_name_only(p: Person) -> bool:
    """A LinkedIn or Facebook contact with nothing but a name (every LinkedIn export after
    20 Dec 2026, and every Facebook friend not also in an address book). No model may infer
    from names, so sending these would cost money and privacy for a guaranteed Unsorted.
    They are filed as Unsorted locally and never sent."""
    return bool(p.sources) and set(p.sources) <= NAME_ONLY_SOURCES \
        and not (p.company or p.title or p.emails or p.groups)


def name_only_reason(p: Person) -> str:
    src = " or ".join(s.capitalize() if s != "linkedin" else "LinkedIn" for s in sorted(p.sources))
    return f"{src} name only: nothing to sort on"
