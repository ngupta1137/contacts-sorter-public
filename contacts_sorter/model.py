"""The one record every parser produces."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field


@dataclass
class Contact:
    source: str                      # "linkedin", "google" or "phone" (vCard)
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

    def __post_init__(self):
        if not self.id:
            digest = hashlib.sha1(f"{self.source}|{self.source_key}".encode()).hexdigest()
            self.id = f"{self.source[:2]}_{digest[:10]}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Contact":
        return cls(**d)
