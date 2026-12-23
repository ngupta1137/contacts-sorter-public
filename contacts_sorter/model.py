"""The one record every parser produces."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field

# Address books: names the user saved themselves (phone, Google, Outlook, Telegram's synced
# phone contacts). These get the personal category set, like a phone contact.
ADDRESS_BOOKS = frozenset({"google", "phone", "outlook", "telegram"})
# Sources that get personal categories (family, friends, services...). Facebook friends are
# personal, but the name is the friend's own, not one the user chose.
PERSONAL_SOURCES = ADDRESS_BOOKS | {"facebook"}
# Sources whose name-only contacts are never sent to any model: the name is the person's own
# public name, so the only thing a model could do with it is infer from the name.
NAME_ONLY_SOURCES = frozenset({"linkedin", "facebook"})


@dataclass
class Contact:
    source: str                      # "linkedin", "google", "phone" (vCard), "outlook", "telegram", "facebook"
    source_key: str                  # stable key inside the source (URL, email, phone or name)
    name: str = ""
    given: str = ""
    family: str = ""
    company: str = ""
    title: str = ""
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)   # raw as exported; normalize.py adds E.164
    urls: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)   # Google labels, never sent raw (see minimize.py)
    notes: str = ""                  # kept locally only, never sent to Claude
    connected_on: str = ""           # LinkedIn "Connected On", ISO date
    id: str = ""
    job_as_of: str = ""              # newest connection date in the LinkedIn file that held the job
    job_remembered: bool = False     # job came from an earlier export (job_memory.py)

    def __post_init__(self):
        if not self.id:
            digest = hashlib.sha1(f"{self.source}|{self.source_key}".encode()).hexdigest()
            self.id = f"{self.source[:2]}_{digest[:10]}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Contact":
        return cls(**d)
