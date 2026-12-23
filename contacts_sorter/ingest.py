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
  outlook   Outlook CSV (Outlook.com People > Manage contacts > Export contacts, or Outlook
            desktop). Headers such as "First Name", "E-mail Address", "Mobile Phone", "Company",
            "Job Title", "Categories". "Title" there is Mr/Dr, not a job.
  telegram  result.json from Telegram Desktop > Settings > Advanced > Export Telegram data,
            format "Machine-readable JSON", with "Contacts list" ticked. Names as the user saved
            them, and phone numbers.
  facebook  JSON from Facebook "Download your information": the friends list (name and date
            added, nothing else) and contacts uploaded from the user's phone (names and numbers,
            only if contact sync was ever on). Files are recognised by their JSON shape, not their
            name, because Meta renames them between export versions. Removed friends, friend
            requests, followers and everything else in the export are ignored.

A .zip export can be given as is. Only the .csv, .vcf and contact-like .json files inside it
are read, in memory; nothing is extracted to disk.

Each loader reports what it skipped, so row counts can be checked against the file.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import zipfile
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
    return decode(open(path, "rb").read())


def decode(raw: bytes) -> str:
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
    if re.match(r"\s*[\[{]", head):
        return _detect_json(text)
    if re.search(r"^First Name,Last Name,(URL|Email Address)", head, re.M):
        return "linkedin"
    if "E-mail 1 - Value" in head or "Organization Name" in head or "Organization 1 - Name" in head \
            or ("Given Name" in head and "Group Membership" in head):
        return "google"
    first = head.split("\n", 1)[0]
    if "E-mail Address" in first or ("First Name" in first and ("Mobile Phone" in first or "Job Title" in first)):
        return "outlook"
    return None


def _json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def _detect_json(text: str) -> str | None:
    data = _json(text)
    if isinstance(data, dict) and isinstance(data.get("contacts"), dict) \
            and isinstance(data["contacts"].get("list"), list):
        return "telegram"
    if _fb_lists(data):
        return "facebook"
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
    # The file has no export date; the newest connection in it is the latest day it can vouch for.
    newest = max((c.connected_on for c in out), default="")
    for c in out:
        if c.company or c.title:
            c.job_as_of = newest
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


def load_outlook(text: str, path: str = "contacts.csv") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "outlook")
    reader = csv.DictReader(io.StringIO(text))
    cols = reader.fieldnames or []
    email_cols = [c for c in cols if re.fullmatch(r"E-mail( \d)? Address", c or "")]
    phone_cols = [c for c in cols if c and re.search(r"Phone( \d)?$", c) and "Fax" not in c]
    out = []
    for i, row in enumerate(reader, start=1):
        rep.rows += 1
        given = _first(row, "First Name")
        family = _first(row, "Last Name")
        name = _clean(" ".join(x for x in (given, _first(row, "Middle Name"), family, _first(row, "Suffix")) if x))
        name = name or _first(row, "Nickname", "Display Name")
        emails = [e.lower() for e in _multi(row, email_cols) if "@" in e]
        phones = _multi(row, phone_cols)
        company = _first(row, "Company")
        if not (name or emails or phones or company):
            rep.skipped.append(f"row {i}: empty")
            continue
        groups = [g.strip() for g in re.split(r"[;,]", _first(row, "Categories")) if g.strip()]
        key = (emails[0] if emails else "") or (phones[0] if phones else "") or f"{name.lower()}|{company.lower()}"
        out.append(Contact(
            source="outlook", source_key=key, name=name or company, given=given, family=family,
            company=company, title=_first(row, "Job Title"), emails=emails, phones=phones,
            urls=_multi(row, [c for c in ("Web Page", "Personal Web Page") if c in cols]), groups=groups,
            notes=_first(row, "Notes"),
        ))
    rep.loaded = len(out)
    return _unique_ids(out), rep


def load_telegram(text: str, path: str = "result.json") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "telegram")
    out = []
    for i, c in enumerate(_json(text)["contacts"]["list"], start=1):
        rep.rows += 1
        if not isinstance(c, dict):
            rep.skipped.append(f"contact {i}: not a contact record")
            continue
        given, family = _clean(c.get("first_name")), _clean(c.get("last_name"))
        name = _clean(f"{given} {family}")
        phone = _clean(c.get("phone_number"))
        if not (name or phone):
            rep.skipped.append(f"contact {i}: empty")
            continue
        out.append(Contact(source="telegram", source_key=phone or name.lower(), name=name or phone,
                           given=given, family=family, phones=[phone] if phone else []))
    rep.loaded = len(out)
    return _unique_ids(out), rep


# Facebook "Download your information". Keys seen in exports since 2018 (secondary sources,
# Meta does not document them): friends / friends_v2 for current friends, address_book for
# uploaded phone contacts. Lists under any other key (deleted_friends_v2, sent_requests_v2,
# received_requests_v2, rejected_requests_v2, followers, following...) are not your friends.
_FB_FRIENDS = re.compile(r"^friends(_v\d+)?$")
_FB_BOOK = re.compile(r"address_book|contacts_uploaded|uploaded_contacts")


def _fb_fix(s) -> str:
    """Facebook writes UTF-8 bytes as if each byte were a character ("JosÃ©" for "José")."""
    s = s if isinstance(s, str) else ""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def _fb_lists(data, depth: int = 0) -> list[tuple[str, list]]:
    """(kind, list) for every friends or address-book list in a Facebook JSON file."""
    found: list[tuple[str, list]] = []
    if depth > 3 or not isinstance(data, dict):
        return found
    for k, v in data.items():
        key = str(k).lower()
        if isinstance(v, list) and v and all(isinstance(x, dict) and "name" in x for x in v[:20]):
            if _FB_FRIENDS.match(key):
                found.append(("friend", v))
            elif _FB_BOOK.search(key):
                found.append(("book", v))
        elif isinstance(v, dict) and (_FB_BOOK.search(key) or depth == 0):
            found += _fb_lists(v, depth + 1)
    return found


def _fb_points(x: dict) -> list[str]:
    pts = []
    for d in x.get("details") or []:
        if isinstance(d, dict):
            v = _clean(_fb_fix(d.get("contact_point")))
            if v and v not in pts:
                pts.append(v)
    return pts


def load_facebook(text: str, path: str = "your_friends.json") -> tuple[list[Contact], LoadReport]:
    rep = LoadReport(path, "facebook")
    out = []
    for kind, items in _fb_lists(_json(text)):
        for i, x in enumerate(items, start=1):
            rep.rows += 1
            name = _clean(_fb_fix(x.get("name")))
            pts = _fb_points(x) if kind == "book" else []
            emails = [p.lower() for p in pts if "@" in p]
            phones = [p for p in pts if "@" not in p and re.search(r"\d{5}", re.sub(r"\D", "", p))]
            if not (name or emails or phones):
                rep.skipped.append(f"{kind} {i}: empty")
                continue
            if kind == "friend":
                out.append(Contact(source="facebook", source_key="friend|" + name.lower(), name=name))
            else:
                # Uploaded contacts are your own phone's address book, so they count as phone contacts.
                key = (emails[0] if emails else "") or (phones[0] if phones else "") or name.lower()
                out.append(Contact(source="phone", source_key="fb|" + key, name=name or key,
                                   emails=emails, phones=phones))
    rep.loaded = len(out)
    return _unique_ids(out), rep


LOADERS = {"linkedin": load_linkedin, "google": load_google, "phone": load_vcard, "outlook": load_outlook,
           "telegram": load_telegram, "facebook": load_facebook}
WHAT = ("not a LinkedIn Connections.csv, Google or Outlook contacts CSV, vCard (.vcf), Telegram result.json "
        "or Facebook friends / contacts JSON")
# Limits for files inside a .zip, read in memory: a contact export is a few MB at most.
ZIP_MEMBER_MAX = 200 * 1024 * 1024
ZIP_TOTAL_MAX = 1024 * 1024 * 1024
# JSON files in folders and zips are only opened when the name looks like contacts; a Facebook
# export holds thousands of message and activity files. A .json file given by name is always read.
JSON_HINT = re.compile(r"friend|address_book|contact|^result\.json$", re.I)
IGNORE_JSON = re.compile(r"removed|deleted|rejected|sent_|received_|request|follow|suggest", re.I)


def load_text(text: str, path: str) -> tuple[list[Contact], LoadReport]:
    fmt = detect(text)
    if fmt is None:
        raise ValueError(f"{path}: {WHAT}")
    return LOADERS[fmt](text, path)


def load_file(path: str) -> tuple[list[Contact], LoadReport]:
    return load_text(read_text(path), path)


def _wanted(name: str, top: bool) -> bool:
    """Should a file found inside a folder or zip be read? top: directly in the folder given."""
    base = os.path.basename(name)
    low = base.lower()
    if low.endswith((".csv", ".vcf")):
        return top or "contact" in low or "connection" in low
    if low.endswith(".zip"):
        return top
    if low.endswith(".json"):
        return bool(JSON_HINT.search(base)) and not IGNORE_JSON.search(base)
    return False


def _walk(folder: str) -> list[str]:
    """CSV, vCard and .zip files directly in the folder, plus contact-named files in
    subfolders up to 6 deep: Facebook and Telegram exports nest theirs."""
    out = []
    root_depth = folder.rstrip(os.sep).count(os.sep)
    for d, subs, files in os.walk(folder):
        depth = d.rstrip(os.sep).count(os.sep) - root_depth
        if depth >= 6:
            subs[:] = []
        subs.sort()
        out += [os.path.join(d, f) for f in sorted(files) if _wanted(f, depth == 0)]
    return out


def _zip_texts(path: str):
    """(display name, text) for the wanted files in a zip, read in memory with size limits."""
    total = 0
    with zipfile.ZipFile(path) as z:
        for info in sorted(z.infolist(), key=lambda i: i.filename):
            name = info.filename
            if info.is_dir() or name.lower().endswith(".zip") or not _wanted(name, "/" not in name.strip("/")):
                continue
            if info.file_size > ZIP_MEMBER_MAX or total + info.file_size > ZIP_TOTAL_MAX:
                yield name, None
                continue
            with z.open(info) as f:
                raw = f.read(ZIP_MEMBER_MAX + 1)
            total += len(raw)
            yield name, (decode(raw) if len(raw) <= ZIP_MEMBER_MAX else None)


def load_paths(paths: list[str]) -> tuple[list[Contact], list[LoadReport]]:
    """Files, .zip exports, or folders (CSV and vCard files at the top, contact files below)."""
    items: list[tuple[str, bool]] = []          # (path, given by name)
    for p in paths:
        if os.path.isdir(p):
            items += [(f, False) for f in _walk(p)]
        else:
            items.append((p, True))
    contacts, reports = [], []
    seen: set[str] = set()

    def take(text, shown, explicit):
        digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        if digest in seen:
            # The same file twice, e.g. a .zip and its unzipped folder side by side
            reports.append(LoadReport(shown, "ignored", skipped=["same file as one already read"]))
            return
        seen.add(digest)
        try:
            cs, rep = load_text(text, shown)
        except ValueError as e:
            if not explicit:
                # Exports hold many other files; skip those quietly but say so
                reports.append(LoadReport(shown, "ignored", skipped=[str(e)]))
                return
            raise
        contacts.extend(cs)
        reports.append(rep)

    for f, explicit in items:
        if f.lower().endswith(".zip"):
            try:
                members = list(_zip_texts(f))
            except zipfile.BadZipFile:
                raise ValueError(f"{f}: not a readable .zip file")
            except (RuntimeError, NotImplementedError):
                raise ValueError(f"{f}: this .zip is password-protected or uses unsupported compression; unzip it first")
            for name, text in members:
                shown = f"{f}!{name}"
                if text is None:
                    reports.append(LoadReport(shown, "ignored", skipped=["too large to be a contacts file"]))
                else:
                    take(text, shown, False)
            continue
        take(read_text(f), f, explicit)
    return contacts, reports
