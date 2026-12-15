"""Read contact exports into Contact records.

Supported:
  linkedin  Connections.csv from LinkedIn's "Get a copy of your data". Reads both the
            format with Email Address, Company, Position and the reduced format LinkedIn
            ships from 20 Dec 2026 (First Name, Last Name, URL, Connected On).
  google    Google Contacts export, "Google CSV" (current and legacy headers). This is
            also the route for phone contacts that sync to Google.
  phone     vCard (.vcf) files, as exported by iPhone (iCloud, or Contacts > share), Android
            (Contacts > Export) and Outlook. vCard 2.1, 3.0 and 4.0, including the
            quoted-printable names some Android phones write.

Each loader reports what it skipped, so row counts can be checked against the file.
"""
from __future__ import annotations

import csv
import io
import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from .model import Contact

MULTI = " ::: "  # Google joins several values in one cell with this


@dataclass
class LoadReport:
    path: str
    fmt: str
    rows: int = 0
    loaded: int = 0
    skipped: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)

    def summary(self) -> str:
        s = f"{os.path.basename(self.path)} [{self.fmt}]: {self.loaded} of {self.rows} rows loaded"
        if self.skipped:
            s += f", {len(self.skipped)} skipped"
        if self.missing_columns:
            s += f"; columns not in this export: {', '.join(self.missing_columns)}"
        return s


def read_text(path: str) -> str:
    raw = open(path, "rb").read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def detect(text: str) -> str | None:
    head = text[:4000]
    if re.match(r"\s*BEGIN:VCARD", head, re.I):
        return "phone"
    if re.search(r"^First Name,Last Name,(URL|Email Address)", head, re.M):
        return "linkedin"
    if "E-mail 1 - Value" in head or "Organization Name" in head or "Organization 1 - Name" in head \
            or ("Given Name" in head and "Group Membership" in head):
        return "google"
    return None


def _iso_date(s: str) -> str:
    s = (s or "").strip()
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return s


def _clean(s) -> str:
    return " ".join((s or "").split())


def _unique_ids(contacts: list[Contact]) -> list[Contact]:
    """Two rows can share a source key (same name, no URL). Keep both, with distinct ids."""
    seen: dict[str, int] = {}
    for c in contacts:
        n = seen.get(c.id, 0)
        seen[c.id] = n + 1
        if n:
            c.id = f"{c.id}_{n}"
    return contacts


def load_linkedin(text: str, path: str = "Connections.csv") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "linkedin")
    lines = text.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if l.startswith("First Name,Last Name")), None)
    if start is None:
        raise ValueError(f"{path}: no 'First Name,Last Name' header; is this LinkedIn's Connections.csv?")
    reader = csv.DictReader(io.StringIO("".join(lines[start:])))
    cols = reader.fieldnames or []
    rep.missing_columns = [c for c in ("Email Address", "Company", "Position") if c not in cols]
    out = []
    for i, row in enumerate(reader, start=1):
        rep.rows += 1
        given, family = _clean(row.get("First Name")), _clean(row.get("Last Name"))
        name = _clean(f"{given} {family}")
        url = _clean(row.get("URL")).rstrip("/")
        if not name and not url:
            rep.skipped.append(f"row {i}: no name and no URL")
            continue
        email = _clean(row.get("Email Address")).lower()
        out.append(Contact(
            source="linkedin", source_key=url or name.lower(), name=name, given=given, family=family,
            company=_clean(row.get("Company")), title=_clean(row.get("Position")),
            emails=[email] if email else [], urls=[url] if url else [],
            connected_on=_iso_date(row.get("Connected On", "")),
        ))
    rep.loaded = len(out)
    return _unique_ids(out), rep


def _cols(cols: list[str], pattern: str) -> list[str]:
    return [c for c in cols if re.fullmatch(pattern, c)]


def _first(row: dict, *names: str) -> str:
    for n in names:
        if _clean(row.get(n)):
            return _clean(row.get(n))
    return ""


def _multi(row: dict, cols: list[str]) -> list[str]:
    vals = []
    for c in cols:
        for v in (row.get(c) or "").split(MULTI):
            v = _clean(v)
            if v and v not in vals:
                vals.append(v)
    return vals


def load_google(text: str, path: str = "contacts.csv") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "google")
    reader = csv.DictReader(io.StringIO(text))
    cols = reader.fieldnames or []
    email_cols = _cols(cols, r"E-mail \d+ - Value")
    phone_cols = _cols(cols, r"Phone \d+ - Value")
    url_cols = _cols(cols, r"Website \d+ - Value")
    out = []
    for i, row in enumerate(reader, start=1):
        rep.rows += 1
        given = _first(row, "First Name", "Given Name")
        family = _first(row, "Last Name", "Family Name")
        name = _first(row, "Name") or _clean(" ".join(
            x for x in (_first(row, "Name Prefix"), given, _first(row, "Middle Name", "Additional Name"),
                        family, _first(row, "Name Suffix")) if x))
        name = name or _first(row, "Nickname", "File As")
        emails = [e.lower() for e in _multi(row, email_cols)]
        phones = _multi(row, phone_cols)
        company = _first(row, "Organization Name", "Organization 1 - Name")
        if not (name or emails or phones or company):
            rep.skipped.append(f"row {i}: empty")
            continue
        groups = [g.strip() for g in _first(row, "Labels", "Group Membership").split(MULTI) if g.strip()]
        key = (emails[0] if emails else "") or (phones[0] if phones else "") or f"{name.lower()}|{company.lower()}"
        out.append(Contact(
            source="google", source_key=key, name=name or company, given=given, family=family,
            company=company, title=_first(row, "Organization Title", "Organization 1 - Title"),
            emails=emails, phones=phones, urls=_multi(row, url_cols), groups=groups,
            notes=_first(row, "Notes"),
        ))
    rep.loaded = len(out)
    return _unique_ids(out), rep


def _vunescape(v: str) -> str:
    return re.sub(r"\\([,;\\nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v).strip()


def _qp(v: str, charset: str) -> str:
    import quopri
    try:
        return quopri.decodestring(v.encode("latin-1", "replace")).decode(charset or "utf-8", "replace")
    except LookupError:
        return quopri.decodestring(v.encode("latin-1", "replace")).decode("utf-8", "replace")


def _vlines(text: str) -> list[str]:
    out: list[str] = []
    qp_open = False
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if qp_open and out:                        # quoted-printable soft line break
            out[-1] = out[-1][:-1] + raw
        elif raw[:1] in (" ", "\t") and out:      # folded line
            out[-1] += raw[1:]
        else:
            out.append(raw)
        qp_open = "QUOTED-PRINTABLE" in out[-1].upper().split(":", 1)[0] and out[-1].endswith("=")
    return out


def load_vcard(text: str, path: str = "contacts.vcf") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "phone")
    out, cur = [], None
    for line in _vlines(text):
        up = line.strip().upper()
        if up == "BEGIN:VCARD":
            cur = {"emails": [], "phones": [], "urls": [], "groups": []}
            rep.rows += 1
            continue
        if up == "END:VCARD" and cur is not None:
            name = cur.get("fn") or " ".join(x for x in (cur.get("given"), cur.get("family")) if x)
            name = name or cur.get("nick", "")
            if not (name or cur["emails"] or cur["phones"] or cur.get("org")):
                rep.skipped.append(f"card {rep.rows}: empty")
            else:
                key = (cur["emails"][0] if cur["emails"] else "") or (cur["phones"][0] if cur["phones"] else "") \
                    or f"{name.lower()}|{cur.get('org', '').lower()}"
                out.append(Contact(source="phone", source_key=key, name=name or cur.get("org", ""),
                                   given=cur.get("given", ""), family=cur.get("family", ""),
                                   company=cur.get("org", ""), title=cur.get("title", ""), emails=cur["emails"],
                                   phones=cur["phones"], urls=cur["urls"], groups=cur["groups"],
                                   notes=cur.get("note", "")))
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        head, value = line.split(":", 1)
        parts = head.split(";")
        prop = parts[0].split(".")[-1].upper()            # "item1.TEL" -> "TEL"
        params = ";".join(parts[1:]).upper()
        if "QUOTED-PRINTABLE" in params:
            m = re.search(r"CHARSET=([\w-]+)", params)
            value = _qp(value, m.group(1).lower() if m else "utf-8")
        if prop == "FN":
            cur["fn"] = _clean(_vunescape(value))
        elif prop == "N":
            f = [_vunescape(x) for x in re.split(r"(?<!\\);", value)] + [""] * 5
            cur["family"], cur["given"] = _clean(f[0]), _clean(" ".join(x for x in (f[1], f[2]) if x))
        elif prop == "NICKNAME":
            cur["nick"] = _clean(_vunescape(value))
        elif prop == "ORG":
            cur["org"] = _clean(_vunescape(re.split(r"(?<!\\);", value)[0]))
        elif prop == "TITLE":
            cur["title"] = _clean(_vunescape(value))
        elif prop == "EMAIL" and value.strip():
            cur["emails"].append(_vunescape(value).lower())
        elif prop == "TEL" and value.strip():
            cur["phones"].append(_vunescape(value).replace("tel:", ""))
        elif prop == "URL" and value.strip():
            cur["urls"].append(_vunescape(value))
        elif prop == "CATEGORIES":
            cur["groups"] += [g.strip() for g in re.split(r"(?<!\\),", _vunescape(value)) if g.strip()]
        elif prop == "NOTE":
            cur["note"] = _vunescape(value)
    rep.loaded = len(out)
    return _unique_ids(out), rep


LOADERS = {"linkedin": load_linkedin, "google": load_google, "phone": load_vcard}


def load_file(path: str) -> tuple[list[Contact], LoadReport]:
    text = read_text(path)
    fmt = detect(text)
    if fmt is None:
        raise ValueError(f"{path}: not a LinkedIn Connections.csv, Google Contacts CSV or vCard (.vcf)")
    return LOADERS[fmt](text, path)


def load_paths(paths: list[str]) -> tuple[list[Contact], list[LoadReport]]:
    """Files, or folders scanned one level deep for .csv and .vcf files."""
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += sorted(os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith((".csv", ".vcf")))
        else:
            files.append(p)
    contacts, reports = [], []
    for f in files:
        try:
            cs, rep = load_file(f)
        except ValueError as e:
            if os.path.isdir(paths[0]) and f not in paths:
                # LinkedIn archives hold many other CSVs; skip those quietly but say so
                reports.append(LoadReport(f, "ignored", skipped=[str(e)]))
                continue
            raise
        contacts += cs
        reports.append(rep)
    return contacts, reports
