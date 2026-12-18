"""Outlook CSV, Telegram JSON, Facebook JSON and .zip exports. All data is fictional
(.example domains, 555-01xx numbers)."""
import json
import os
import shutil
import zipfile

import pytest

from contacts_sorter import pipeline
from contacts_sorter.ingest import detect, load_file, load_paths, read_text
from contacts_sorter.merge import merge
from contacts_sorter.minimize import assert_safe, payload_lines
from contacts_sorter.rules import Rules, kinds, linkedin_name_only, tags_for

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(HERE)
MORE = os.path.join(HERE, "fixtures_more")
FB = os.path.join(MORE, "fb")
OUTLOOK = os.path.join(MORE, "outlook_contacts.csv")
TELEGRAM = os.path.join(MORE, "result.json")
FRIENDS = os.path.join(FB, "connections", "friends", "your_friends.json")
BOOK = os.path.join(FB, "personal_information", "other_personal_information", "contacts_uploaded_from_your_phone.json")
CATS = json.load(open(os.path.join(ROOT, "categories.json")))
PROFILE = json.load(open(os.path.join(ROOT, "profile.example.json")))


def zip_folder(folder, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for d, _, files in os.walk(folder):
            for f in files:
                p = os.path.join(d, f)
                z.write(p, os.path.relpath(p, folder).replace(os.sep, "/"))
        z.writestr("media/photo.jpg", b"\xff\xd8\xff not a photo")
    return str(dest)


# ---------- Outlook ----------

def test_outlook_csv_reads_job_title_not_honorific():
    assert detect(read_text(OUTLOOK)) == "outlook"
    cs, rep = load_file(OUTLOOK)
    assert (rep.fmt, rep.rows, rep.loaded, len(rep.skipped)) == ("outlook", 4, 3, 1)
    by = {c.name: c for c in cs}
    a = by["Aarti Mehra"]
    assert (a.source, a.company, a.title) == ("outlook", "Northwind Analytics", "Senior Product Manager")
    assert a.emails == ["aarti.mehra@northwind.example"]
    assert a.phones == ["+1 202-555-0111"]                       # mobile, never the fax column
    assert a.groups == ["Colleagues"]
    s = by["Sanjay K Verma"]
    assert s.title == "Physician" and s.groups == ["Services", "Health"] and s.notes == "Family doctor"
    assert by["Bunty"].phones == ["+1 202-555-0152"]             # nickname only


def test_existing_formats_are_not_mistaken_for_outlook():
    for f in ("linkedin_connections_full.csv", "linkedin_connections_reduced.csv", "google_contacts.csv",
              "google_contacts_legacy.csv"):
        assert detect(read_text(os.path.join(HERE, "fixtures", f))) in ("linkedin", "google")


# ---------- Telegram ----------

def test_telegram_contacts_list_only():
    assert detect(read_text(TELEGRAM)) == "telegram"
    cs, rep = load_file(TELEGRAM)
    assert (rep.rows, rep.loaded, len(rep.skipped)) == (4, 3, 1)
    by = {c.name: c for c in cs}
    assert "Not A Contact" not in by                             # frequent_contacts is not the contacts list
    assert by["José Núñez"].phones == ["+1 202 555 0154"]        # non-ASCII round-trips
    assert all(c.source == "telegram" and c.phones for c in cs)


# ---------- Facebook ----------

def test_facebook_friends_fix_encoding_and_hold_only_names():
    assert detect(read_text(FRIENDS)) == "facebook"
    cs, rep = load_file(FRIENDS)
    assert (rep.rows, rep.loaded, len(rep.skipped)) == (5, 4, 1)
    names = sorted(c.name for c in cs)
    assert names == ["Kabir Sethi", "Meera Iyer", "Meera Iyer", "René Künz"]   # "RenÃ© KÃ¼nz" fixed
    assert all(c.source == "facebook" and not (c.phones or c.emails or c.company or c.connected_on) for c in cs)
    assert len({c.id for c in cs}) == 4                          # two friends with one name stay two


def test_facebook_uploaded_contacts_are_phone_contacts():
    cs, rep = load_file(BOOK)
    assert (rep.rows, rep.loaded) == (3, 2)
    by = {c.name: c for c in cs}
    assert by["Mom"].source == "phone" and by["Mom"].phones == ["+1 202-555-0122"]
    assert by["Ramesh Plumber"].emails == ["ramesh@plumbing.example"] and by["Ramesh Plumber"].phones == ["202 555 0133"]


def test_facebook_folder_ignores_removed_friends_requests_and_messages():
    contacts, reports = load_paths([FB])
    names = {c.name for c in contacts}
    assert "Gone Friend" not in names and "Pending Person" not in names and "You" not in names
    read = sorted(os.path.basename(r.path) for r in reports if r.fmt != "ignored")
    assert read == ["contacts_uploaded_from_your_phone.json", "your_friends.json"]
    assert len(contacts) == 6


def test_zip_export_is_read_in_memory(tmp_path):
    z = zip_folder(FB, tmp_path / "facebook-export.zip")
    contacts, reports = load_paths([z])
    assert len(contacts) == 6 and {c.source for c in contacts} == {"facebook", "phone"}
    assert all("!" in r.path for r in reports)
    assert sorted(os.listdir(tmp_path)) == ["facebook-export.zip"]           # nothing extracted


def test_zip_limits_and_bad_zip(tmp_path, monkeypatch):
    from contacts_sorter import ingest
    z = zip_folder(FB, tmp_path / "fb.zip")
    monkeypatch.setattr(ingest, "ZIP_MEMBER_MAX", 50)
    contacts, reports = load_paths([z])
    assert not contacts and all(r.fmt == "ignored" for r in reports)
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="not a readable .zip"):
        load_paths([str(bad)])


def test_linkedin_zip_with_top_folder(tmp_path):
    z = tmp_path / "Basic_LinkedInDataExport.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(os.path.join(HERE, "fixtures", "linkedin_connections_full.csv"), "Export/Connections.csv")
        zf.writestr("Export/Invitations.csv", "From,To,Sent At\n")
    contacts, reports = load_paths([str(z)])
    assert contacts and {r.fmt for r in reports} == {"linkedin"}


# ---------- merge, categories, privacy ----------

def everyone(tmp_path):
    for f in (OUTLOOK, TELEGRAM):
        shutil.copy(f, tmp_path)
    shutil.copy(os.path.join(HERE, "fixtures_vcf", "phone_contacts.vcf"), tmp_path)
    shutil.copy(os.path.join(HERE, "fixtures", "linkedin_connections_full.csv"), tmp_path)
    contacts, reports = load_paths([str(tmp_path), zip_folder(FB, tmp_path.parent / "fb.zip")])
    return merge(contacts, "US")


def test_sources_merge_on_shared_phone_and_email(tmp_path):
    m = everyone(tmp_path)
    aarti = [p for p in m.people if p.name == "Aarti Mehra"]
    assert len(aarti) == 1
    assert {"outlook", "telegram", "phone", "linkedin"} <= set(aarti[0].sources)
    assert "how:In your phone and on LinkedIn" in tags_for(aarti[0])


def test_facebook_friend_never_auto_merges_on_name_only(tmp_path):
    m = everyone(tmp_path)
    kabirs = [p for p in m.people if p.name == "Kabir Sethi"]
    assert any(p.sources == ["facebook"] for p in kabirs)
    fb_meeras = {p.id for p in m.people if p.name == "Meera Iyer" and p.sources == ["facebook"]}
    assert len(fb_meeras) == 2
    assert not any(set(r["ids"]) == fb_meeras for r in m.review)     # two friends in one list are two people
    assert any(r["kind"] == "same_name" and set(r["ids"]) & fb_meeras for r in m.review)  # but may be the LinkedIn one


def test_new_sources_get_personal_categories(tmp_path):
    m = everyone(tmp_path)
    rules = Rules(PROFILE, CATS)
    for p in m.people:
        if set(p.sources) <= {"outlook", "telegram", "facebook"}:
            assert kinds(p) == {"phone"}
            assert not rules.allowed("founders_execs", p) and rules.allowed("family", p)


def test_facebook_name_only_is_never_sent(tmp_path):
    m = everyone(tmp_path)
    fb_only = [p for p in m.people if p.sources == ["facebook"]]
    assert fb_only and all(linkedin_name_only(p) for p in fb_only)
    assert "how:Facebook friend" in tags_for(fb_only[0])


def test_payload_from_new_sources_has_no_new_fields_or_contact_details(tmp_path):
    m = everyone(tmp_path)
    lines, _ = payload_lines(m.people)
    text = "\n".join(lines)
    assert_safe(text, m.people)
    assert "@" not in text and "555" not in text and "Family doctor" not in text
    allowed = {"ref", "name", "company", "title", "email_domains", "connected", "sources", "labels", "starred"}
    for line in lines:
        assert set(json.loads(line)) <= allowed


def test_end_to_end_never_sends_facebook_only_friends(tmp_path):
    ex = tmp_path / "ex"
    ex.mkdir()
    shutil.copy(OUTLOOK, ex)
    shutil.copy(TELEGRAM, ex)
    z = zip_folder(FB, tmp_path / "fb.zip")
    sent = []

    def runner(prompt):
        lines = prompt.split("Contacts:\n", 1)[1].split("\n\nReply", 1)[0].splitlines()
        sent.extend(lines)
        return json.dumps({"structured_output": {"items": [
            {"ref": json.loads(l)["ref"], "primary": "unsorted", "confidence": "low", "evidence": ""} for l in lines]}})
    res = pipeline.run([str(ex), z], CATS, PROFILE, str(tmp_path / "d"), str(tmp_path / "o"), use_claude=True,
                       runner=runner, log=lambda s: None)
    blob = "\n".join(sent)
    for name in ("Kabir Sethi", "Meera Iyer", "René Künz"):
        assert name not in blob
    assert "555" not in blob and "@" not in blob
    fb_labels = [l for l in res["labels"].values() if l.evidence == "Facebook name only: nothing to sort on"]
    assert len(fb_labels) == 4 and all(l.primary == "unsorted" for l in fb_labels)


def test_zip_in_folder_and_its_unzipped_copy_are_read_once(tmp_path):
    ex = tmp_path / "ex"
    shutil.copytree(FB, ex / "facebook")
    zip_folder(FB, ex / "facebook-export.zip")
    contacts, reports = load_paths([str(ex)])
    assert len(contacts) == 6
    assert sum("same file" in " ".join(r.skipped) for r in reports) == 2
