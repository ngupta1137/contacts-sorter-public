"""The samples/ folder the README tells new users to try: every source must be read from it,
and it must stay fictional. The dashboard's Feedback link must carry no data."""
import os
import re

from contacts_sorter.ingest import load_paths

ROOT = os.path.dirname(os.path.dirname(__file__))
SAMPLES = os.path.join(ROOT, "samples")


def test_samples_folder_reads_every_source():
    contacts, _ = load_paths([SAMPLES])
    sources = {c.source for c in contacts}
    assert {"linkedin", "google", "phone", "outlook", "telegram", "facebook"} <= sources


def test_samples_are_fictional():
    for d, _, files in os.walk(SAMPLES):
        for f in files:
            text = open(os.path.join(d, f), encoding="utf-8").read()
            for email in re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text):
                assert email.endswith(".example") or email == "gmail.com", (f, email)
            for user in re.findall(r"([\w.+-]+)@gmail\.com", text):
                assert "_" in user, (f, user)       # Gmail forbids underscores, so these cannot exist
            for num in re.findall(r"\+1[ -]?\(?202\)?[ -]?(\d{3})", text):
                assert num == "555", (f, num)


def test_feedback_link_carries_no_data():
    html = open(os.path.join(ROOT, "contacts_sorter", "dashboard", "index.html"), encoding="utf-8").read()
    links = re.findall(r'href="(https://[^"]+)"', html)
    assert "https://github.com/ngupta1137/contacts-sorter-public/issues/new/choose" in links
    assert all("?" not in u and "#" not in u for u in links)
