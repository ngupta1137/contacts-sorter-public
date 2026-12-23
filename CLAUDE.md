# Contacts sorter: instructions for the agent

Sorts LinkedIn, Google, phone, Outlook, Telegram and Facebook contact exports into categories. Read README.md first.

## Ground rules
1. Never write to LinkedIn, Google or a phone. Output is files in `data/out/` only.
2. Never commit `data/`, `exports/`, `profile.json`, `gold*.csv` or any real contact file. Test fixtures must be fictional (`.example` domains).
3. Anything sent to Claude goes through `minimize.payload` and `minimize.assert_safe`. Do not add fields to the payload without updating the privacy tests.
4. Claude must not infer from names (ethnicity, gender, religion, caste). LinkedIn and Facebook name-only contacts are never sent.
5. No scraping or browser automation of LinkedIn.
6. Networking (`network.py`, `outreach.py`, `relationships.py`) is local rules only: no model, no lookups, no sending. The ask limits and double opt-in live in `outreach.py`, not only in the page.

## Commands
`python -m pytest -q` runs everything with a fake Claude. See `contacts_sorter/cli.py` for the CLI.
