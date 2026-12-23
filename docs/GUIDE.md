# Contacts sorter: full guide

The [README](../README.md) has the short version. This page has every option, how the sorting works, the privacy model and what is not tested.

## What you need

- **Python 3.9 or newer.** Windows: install from [python.org](https://www.python.org/downloads/) and tick "Add python.exe to PATH". Mac: `xcode-select --install` gives you `python3`.
- **Git**, or download the ZIP from the green Code button on GitHub.
- Your exports (see [Getting your exports](#getting-your-exports)). Nothing else. Claude Code and Ollama are only needed for the optional helpers.

## Install on Windows (one double-click)

Download the ZIP from the green Code button, unzip it, and double-click **`install.bat`**. It finds Python 3.9 or newer (and offers to install Python 3.13 for your user only with `winget` if there is none, after you type Y), creates `.venv\`, installs the one package it needs, adds a **Contacts Sorter** shortcut to your Desktop and Start menu, runs the setup check and opens the dashboard. It needs no admin rights. Windows may show "Windows protected your PC" because the script is not signed: choose **More info > Run anyway** only after reading [`install.ps1`](../install.ps1); it is about 130 lines. Run it again to update: your `data\`, `exports\`, `profile.json` and `settings.json` are kept.

## Setup check (Mac, Windows, Linux)

`./start.sh --check` or `.\start.bat --check` reports, without starting anything: Python version, whether the packages are installed, whether the results folder is writable, whether port 8766 is free, whether Ollama is running, and whether Claude is allowed and installed. It works before the first install, prints OK, WARN, FAIL or INFO per line, and exits with an error if anything would stop the sorter. Paste its output (it holds no contact data) into an issue if something does not work.

## The dashboard

**Mac or Linux**

```bash
git clone https://github.com/ngupta1137/contacts-sorter-public.git
cd contacts-sorter-public
./start.sh --demo      # first run installs into .venv/, then opens http://127.0.0.1:8766
./start.sh             # same, for your own exports
```

**Windows (PowerShell or Command Prompt)**

```powershell
git clone https://github.com/ngupta1137/contacts-sorter-public.git
cd contacts-sorter-public
.\start.bat --demo
.\start.bat
```

On Windows the command-line tools below are `.venv\Scripts\python.exe -m contacts_sorter ...` instead of `.venv/bin/python -m contacts_sorter ...`.

If it does not open: port busy, add `--port 8767` (`./start.sh --demo --port 8767` or `.\start.bat --demo --port 8767`). The page says "Server not reachable": the terminal running the start script was closed or shows an error. When you are done, close that terminal window (or press Ctrl+C) so the server stops.

Paste the folder holding your exports and press **Start sorting**, or press **Watch the demo**. Contacts start in **Incoming** and fly into their category as each decision lands: rules first (instant), then Claude batch by batch. Each chip shows its source (LinkedIn, Google, both), a confidence dot, and who decided (rule, Claude, you). Click a contact to see the evidence and **Move to** another category; the fix is remembered and the files are rewritten. **Replay** re-runs the animation for screen recording (`?d=3` slows it down). Light and dark mode. The server listens on 127.0.0.1 only and refuses other hosts and cross-site requests.

## Quick start (command line, Mac or Linux; on Windows use `.venv\Scripts\python.exe` and `copy`)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp profile.example.json profile.json     # add your employers and schools (stays on your computer)
mkdir exports                            # put your exports (or their .zip files) here
.venv/bin/python -m contacts_sorter sort exports/                # rules only, nothing sent
.venv/bin/python -m contacts_sorter preview                      # exactly what Claude would see
.venv/bin/python -m contacts_sorter sort exports/ --with-claude  # only if settings.json allows Claude
```

Results land in `data/out/`: `sorted.csv` (everyone, with category, confidence, who decided, evidence), `by_category/*.vcf`, `google_import.csv`, and `review.csv` (possible duplicates not merged).

## Optional: a local AI model (nothing leaves your computer)

A free model running on your own computer through [Ollama](https://ollama.com) can sort the contacts the rules leave. It gets the same minimized fields Claude would (see [Privacy model](#privacy-model)), but the request goes to `127.0.0.1:11434`, so nothing leaves the machine; any other address is refused and proxy settings are bypassed.

Windows:
1. Install Ollama from [ollama.com/download](https://ollama.com/download) (`OllamaSetup.exe`, no admin rights needed; Windows 10 22H2 or newer, per [Ollama's Windows docs](https://docs.ollama.com/windows)). It runs in the background.
2. In PowerShell: `ollama pull llama3.2` (check the download size on the model's page first).
3. Close and re-run `.\start.bat`. The start screen shows **Also ask the local AI model on this computer** with your installed models. It is unticked by default.

Command line: `sort exports/ --local-model llama3.2`. **Send at most N**: whenever Claude is allowed or a local model is installed, the start screen shows a limit that starts at 50, so a first run is small. On the command line there is no limit unless you pass `--max-send N`. Contacts over the limit stay Unsorted and are not sent. Batches of 20 (`CS_LOCAL_BATCH`), one at a time; expect it to be much slower than rules, depending on your hardware. When the AI is on, contacts that rules-only would file as Industry network or Work & business go to the model instead. LinkedIn contacts with only a name are still never sent: no model may guess from a name. Answers must quote evidence from the fields, as with Claude, and are cached per model.

## Closeness and your top 150

Each contact has one closeness score from 0 to 100, used everywhere in the app.

**Your answer wins.** Under **Networking > Closest people**, or on any contact's card, mark someone Close (90), Warm (70), Dormant (45) or Weak (20) and that is the score.

**Otherwise it is a sum of signals on your computer:** in your phone and on LinkedIn (+25), starred in Google (+20), a Google label of yours (+10), a saved phone number (+10), category (family or close friends +30, friends, current colleagues or clients +15, former colleagues +10, school or community +5), shared history you confirmed (+25) or that is only guessed from connection dates (+8), connected on LinkedIn in the last year (+10) or 3 years (+5). A colleague or school category and shared history say the same thing, so only the larger counts. Tags, notes, follow-up dates and moves do not count: they say you are working on a contact, not that you know them.

Bands: strong 70 or more, medium 45, weak 25, cold below that. The card shows the reasons; **Top 150** lists the strongest; `top_150.csv` and the `strength` column in `sorted.csv` carry it. The points are a judgement, not a prediction, and have not been checked against real relationships. With a LinkedIn export alone few signals exist, so marking people is what makes it useful.

**Changed from version 1.0:** tags, notes, follow-up dates and moves used to raise the score, so the order of your Top 150 will shift.

## Networking

Press **Networking** at the top after a sort. Everything runs on your computer with fixed rules: no Claude, no local model, no lookups. The app never opens or reads LinkedIn and never sends a message.

**Closest people.** Mark the 20 to 30 people you know best. The other column lists people you may have worked or studied with, guessed from the date you connected (add years to your employers and schools in **Your profile**). Confirm or reject; a guess counts for little.

**Who can help.** Set a goal, up to 50 target companies with their other names, functions, a level and keywords. You get:
- **Your reach at each target:** covered (a strong tie), thin (a medium tie at best), weak only, or no path.
- **Same company?** Similar names ("Orbitly" and "Orbitly Cloud") are not counted until you answer, and your answer is remembered.
- **Lists by kind of help,** depending on the goal: referral, hiring manager, insider view, advice, connector, expert, customer, investor, candidate, reconnect. Order is 55% closeness and 45% fit, both shown. A referral needs at least a medium tie. Someone in several lists is flagged so you pick one ask.
- **How many contacts could not be judged** because no job is on record. Seniority and function are guessed from job-title words.

**Introduction paths.** Paste a person's mutual connections, which you copied from LinkedIn yourself. Names are matched to your contacts and ranked by closeness, +15 if they work at the person's company, +10 for shared history you confirmed. It warns when every mutual is a weak tie, asks which contact you mean when several share a name, and lists names it could not match.

**Outreach.** A draft starts from a template and never invents a reason, a memory or a mutual: whatever is missing is a `[gap]`, and a message with a gap cannot be approved. You approve the exact wording, then press **Open** or **Copy**, send it in your own app, and press **I sent it**. The app enforces:
- one open ask per person, and no new one for 60 days after your last message unless they replied warmly or you met;
- one follow-up, from 7 days after the message, then close;
- at most 15 approved messages waiting, and a changed message needs approving again.

It warns about length, stock phrases and more than one question. The word limits are rules of thumb. The reply rate by closeness appears only after 20 finished messages.

**Introductions to offer.** On a contact's card, write what they need or can offer. People whose words match are suggested, except at the same company. The person who needs help is asked first, the second only after a yes, and neither draft names the other. The message to both appears once both agree.

Your answers are in `data/relationships.json`, `data/networking.json` (goal and targets) and `data/outreach.json` (messages and log). They survive new sorts and are not written to the exported files, except that closeness sets the `strength` values and the reasons in `top_150.csv`, which can name shared history. Delete a file to forget it. **Leave them out of networking** on a card removes someone from these lists and the Top 150.

## Optional: Claude

Off unless you create `settings.json` with `{"allow_claude": true}` in the folder you run the program from or in the repo folder (it is gitignored). Without that file the program refuses to start `claude` at all, whatever the flags or dashboard ticks. With it, the dashboard shows an "Also ask Claude" box (unticked by default) and the CLI accepts `--with-claude`.

You also need [Claude Code](https://claude.com/claude-code) installed and signed in. Calls run as `claude -p` on your own Claude plan, with tools, MCP servers and saved sessions turned off. Before the first Claude run, read [Privacy model](#privacy-model), and check your Claude data settings: Anthropic's retention for consumer plans depends on whether "Help improve Claude" is on ([Claude Code data usage](https://code.claude.com/docs/en/data-usage)). Start with a small run (`--max-send 50`).

## Getting your exports

- **LinkedIn:** Settings > Data privacy > Get a copy of your data > Connections. You get `Connections.csv`. From **20 December 2026** LinkedIn removes Email Address, Company and Position from this file ([TechRadar](https://techradar.com/pro/if-you-havent-downloaded-your-linkedin-connections-yet-do-it-now-on-december-20-your-exported-spreadsheet-will-lose-three-of-its-most-useful-columns-forever)). Both formats are read. Name-only rows are filed as Unsorted **without being sent to Claude**, because Claude is not allowed to infer anything from a name.
- **Google Contacts / phone:** contacts.google.com > Export > Google CSV. Android phones usually sync to Google already; iPhones can sync to Google under Settings > Contacts > Accounts.
- **Outlook / Hotmail:** Outlook.com > People > Manage contacts > Export contacts ([Microsoft](https://support.microsoft.com/en-US/outlook/export-contacts-from-outlook-com-or-outlook-on-the-web)). You get a `.csv`. The job comes from "Job Title"; "Title" in that file is Mr or Dr and is ignored. Outlook exports in other languages may use other column names and are not read yet.
- **Telegram:** Telegram Desktop > Settings > Advanced > Export Telegram data. Tick only **Contacts list**, choose **Machine-readable JSON**, and use `result.json` ([format](https://core.telegram.org/import-export)). You get names as you saved them and phone numbers. Tick nothing else: a full export with chats can be very large.
- **Facebook:** Accounts Center > Your information and permissions > Download your information, format **JSON**, friends and contacts information only. Give the `.zip` or the unzipped folder. Two things are read: your friends list (name only; Facebook gives nothing else about a friend) and contacts uploaded from your phone, if contact sync was ever on (names and numbers, treated as phone contacts). Removed friends, friend requests, followers, messages and everything else are ignored. Meta renames these files between export versions and does not document them, so files are recognised by their contents; if yours is not picked up, open an issue with the file *names* only.
- **Not supported:** WhatsApp has no contact export (it uses your phone's contacts: export those). Instagram exports hold usernames, not contacts. Live sign-in to Facebook or Instagram is not possible: Meta's friends API only ever returned friends who use the same app. Nothing in this tool signs in to any service.
- **.zip exports:** give the path of the .zip itself. Only the contact files inside are read, in memory; nothing is unzipped to disk.

**Facebook friends are name-only.** Like name-only LinkedIn rows, they are never sent to Claude or the local model and are filed as Unsorted. They are only merged with a phone, Google or LinkedIn contact when you confirm it under Possible duplicates (a name alone never auto-merges), and then carry the tag "Facebook friend".

## Categories: LinkedIn and phone sets

LinkedIn can't tell you who is family, so each category in `categories.json` has `"sources"`. LinkedIn contacts get the professional set: current and former colleagues, clients and partners, founders and CXOs, investors and VCs, consulting, big tech, tech and AI leaders, industry network, recruiters, school and college. Phone, Google, Outlook, Telegram and Facebook contacts get the personal set: family, close friends, friends, colleagues, clients, work and business, recruiters, services, school and college, community. Someone in both files can get either. The dashboard only shows the columns for the files you loaded, and an answer from Claude outside a contact's set is filed as Unsorted.

## Tags and filters

Tags are filters, not categories. The dashboard's filter box lists them with counts:
- **Seniority** from the job title's words: Executive, VP & director, Manager & lead, Senior, Mid-level (a title with no seniority word), Entry, No title.
- **How you know them**: "In your phone and on LinkedIn", "Facebook friend", and "Connected while you were at X" when you give years for an employer or school in your profile (the LinkedIn connection date falls in those years). That is a hint, not proof that you met there.
- **Function** (engineering, sales and so on) and **year connected** on LinkedIn.

## Phone contacts (vCard)

Put `.vcf` files in the same folder: iPhone (iCloud.com > Contacts > Export vCard, or share contacts from the Contacts app), Android (Contacts > Fix & manage > Export to file), Outlook. vCard 2.1, 3.0 and 4.0 are read, including quoted-printable names from older Android phones. They merge with LinkedIn and Google on the same email, phone or LinkedIn URL, and get the phone categories and the saved-name rules.

## Possible duplicates

The same person often sits in LinkedIn, your phone and Google. They are merged on their own only on an exact shared email, phone number or LinkedIn URL **and** names that could be the same person: one name inside the other ("Aarti" and "Aarti Mehta"), the same first name, or an initial and the same last name. A shared surname alone is not enough, so two relatives on one family landline are never merged on their own.

Everything else that looks alike is listed under **Possible duplicates** (click the number at the top): the same number or email with different names, and the same first and last name with nothing shared, same company first. Names shared by more than 4 people are too common to suggest. Two different LinkedIn profiles are never suggested. For each pair, answer **Same person: merge** or **Different people**. A merged person's card lists the contacts it was made from, each with **Not the same person: separate**. Answers are kept per source contact in `data/merge_decisions.json`, apply at once (no re-sort, no AI call: a merged person gets the rules' answer, else the strongest label one of their parts had), and hold for every future sort. Command line: `duplicates` lists them, `merge <key> same|different` answers one.

## Re-runs: what changed

Sort again with a newer export and the filter box offers **Since your last sort: New** and **Changed job** (old and new title and company on the card); `changes.csv` lists new people, job changes and people no longer in your exports. A job change is only counted when both sorts have a company or title, so an export made after 20 December 2026 without those columns does not look like everyone moved. Your tags, notes and moves carry over.

**LinkedIn jobs are remembered.** Each sort saves every LinkedIn job and email by profile link in `data/job_memory.json`. When a later export has none (the format since 20 December 2026), they are filled back in, marked with an "as of" date: the newest connection date in the file they came from. They are never reported as a job change, people missing from the new export are not brought back, and rows without a profile link are not matched. If you already sorted a name-only export with version 1.0 and the jobs vanished, sort your old full export once, or keep both files in one folder. Remembered details count like any others, so they are in what Claude would get if you turn Claude on.

## Saved views, network map, CRM export

- **Saved views**: set a search, a filter and a column, then **Save view**. Stored in `data/views.json`.
- **Network map**: top companies, categories, seniority, function and connection years as bars; click one to show those contacts.
- **crm.csv**: one row per person with plain column names (First Name, Last Name, Email, Phone, Company, Job Title, LinkedIn URL, Category, Seniority, Your Tags, Relationship Strength, Note, Follow Up, Connected On, Source, Job As Of), saved so Excel shows accents correctly. Import it into Google Sheets (File > Import), HubSpot, Notion or another CRM and map the columns there.

## Possible events, your tags, notes and follow-ups

- **Possible events.** Days when you connected with many more LinkedIn people than usual (at least 4 times your usual day and 4 people, joined across a quiet day, 6 people or more in total) are listed under **Possible events**. Put a calendar export (`.ics`) in the same folder and the calendar entry that overlaps (or ended up to 3 days before) is suggested as the name; entries longer than 14 days are ignored. A day with 100 or more is flagged as a probable contact import. Name it and **Tag all**, then untag anyone you did not meet there. This is a hint from dates, not proof.
- **Your tags.** Add or remove free-form tags on a contact's card, or tag everything the filters show from the bulk bar. Filter by them in the filter box.
- **Bulk triage.** The bar above the board acts on every contact your search and filters show, in one column or all: **Move them** or **Tag them**. More than 25 needs a second click.
- **Notes and follow-ups.** A note and a "follow up by" date per contact; filter by "Follow-up due".

Tags, notes and follow-ups are kept per source contact in `data/annotations.json`, survive re-runs, are written to `sorted.csv` (your_tags, note, follow_up) and to the vCards (CATEGORIES, NOTE), and are never sent to Claude.

## Your profile

Open **Your profile** on the start screen: current and past employers (name, short names, email domain, years), schools, clients and partners, and your own rules (`Investors: Peak Fund, Seedstage`). It is saved to `profile.json` on your computer and used from the next sort. The same file can be edited by hand (see `profile.example.json`).

## How it works

1. **Ingest** (`ingest.py`): detects each file's format, reports rows loaded and skipped, and which columns are missing.
2. **Merge** (`merge.py`): merges automatically only on an exact phone (E.164), email or LinkedIn URL **and** compatible names. A shared landline or a same-named person goes to **Possible duplicates** and `review.csv`, never merged until you say so (see [Possible duplicates](#possible-duplicates)).
3. **Rules** (`rules.py`), first match wins: your own Google labels; your own keyword rules from the profile; recruiter titles; your employers (by email domain or company); your schools; names that are only relationship words ("Mom", "Mama ji"); words you typed into a phone contact's name ("Ravi Office", "Neha College", "Sharma ji Society"); service words ("Plumber", "Kirana Store"); then, from title and company, investors, founders and CXOs, consulting firms, big tech, and tech and AI leaders. With Claude off, anyone else with a job goes to Industry network (LinkedIn) or Work & business (phone), so only contacts with nothing but a name stay Unsorted.
4. **Claude** (`classify.py`): the rest go to `claude -p` on your plan, 150 per batch, no tools, no MCP, no saved session. Each answer must name a known category and quote its evidence from the fields sent; evidence that is not in the fields drops to low confidence. If Claude fails on every try, the run stops instead of filing everyone as Unsorted. Answers are cached, so re-runs only pay for changes.
5. **Your fixes**: `python -m contacts_sorter move <person_id> <category>` (person_id is the last column of `sorted.csv`). Fixes are stored per source contact and survive re-runs.

## Privacy model

| Mode | How you turn it on | What leaves your computer |
|---|---|---|
| Rules only (default) | nothing to do | nothing |
| Local AI model | tick it in the dashboard, or `--local-model NAME` | nothing: requests go to Ollama on 127.0.0.1, any other address is refused, proxy settings are bypassed |
| Claude | create `settings.json`, then tick it or pass `--with-claude` | the fields below, sent to Anthropic through your `claude` CLI |

**Sent per contact** (built in `minimize.payload`): a short reference (c1, c2...), name, company, title, email **domains** only (webmail marked `personal:`), the month you connected on LinkedIn, sources (linkedin, google, phone), your own Google labels, and a starred flag.

**Sent once per batch, about you:** the names of your current and past employers and your schools from your profile, and each category's label and rule from `categories.json`.

**Never sent:** phone numbers, full email addresses, postal addresses, birthdays, URLs, notes, your tags, follow-up dates, and LinkedIn contacts that have only a name. `minimize.assert_safe()` checks every batch before it is sent and refuses if it finds an email address, a run of 7 or more digits, or any of that batch's phone numbers or email local parts. Run `python -m contacts_sorter preview` to see the exact lines.

**Networking** calls no model in any mode. The only way a detail leaves is an **Open** button you press on a message you approved: LinkedIn gets the profile link, WhatsApp, your text app or your email app get the number or address and the message.

**Names.** Claude and the local model are told not to infer ethnicity, religion, gender, caste or nationality from a name, and every answer must quote its evidence from the fields sent. That instruction lowers the risk; it is not a guarantee.

**Limits of this design.** Names, employers and titles are personal data about other people. If you switch Claude on, you are sending your contacts' data to a third party, and it is your responsibility to be comfortable with that under the law where you live. The local files (`data/`, exports, `profile.json`) are plain text on your disk, so keep disk encryption on. The dashboard listens on 127.0.0.1 only and rejects other hosts and cross-site requests, but any program already running as you on the same computer can read those files.

## Measuring accuracy

**On screen (recommended).** After a sort, press **Check accuracy**, then **Pick 200 contacts to label**. You see one contact at a time, **without the category the sorter gave them** (so it cannot anchor your answer), and press a number key for the right category, 0 for "can't tell" or S to skip. About 200 takes 15 to 20 minutes. The scorecard then shows, per category: its size, how many you checked, the share that was right and a 95% range (Wilson interval), against the 90% target: **Meets** only when the whole range is above 90%, **Below** when it is all under, **Unsure** in between, **Too few** under 5 labels. **+10** adds ten more from one category to narrow its range.

How the sample is drawn: each category gets up to 10 labels first (all of it if smaller), then the rest of the budget by size. A plain random 200 would give a big category 60 labels and a small one 2. The overall "right category" figure re-weights each category by its real size, and gives no verdict below 30 labels. It also shows how many Unsorted contacts you could have placed (what the sorter misses), the precision of rules and of the AI separately, and the most common mistakes. Your own moves are neither sampled nor scored. Labels are kept per source contact in `data/gold.json`, so they survive re-sorts (the scorecard always scores the latest sort), never move anyone and are never sent anywhere. `python -m contacts_sorter scorecard` prints the same table.

Two limits: 200 labels give each category a range of roughly plus or minus 15 to 25 points, enough to find a broken category, not to compare two close ones; and you are the judge, so the score measures agreement with you.

**With a spreadsheet** (also compares rules alone with rules plus Claude):

```bash
.venv/bin/python -m contacts_sorter gold-template --n 200   # writes gold.csv
# fill the gold column with category keys from categories.json (about 20 minutes)
.venv/bin/python -m contacts_sorter score gold.csv
```

It compares rules alone with rules plus Claude against these targets: accuracy on sorted contacts of at least 90%, high-confidence precision of at least 95%, coverage of at least 60% on LinkedIn rows that have a company or title, and at least 10 points of gain from Claude. If Claude does not add 10 points on your gold set, rules alone are the better choice for you.

## What is not tested

- The Claude path has not been validated against real Claude output. The classifier is tested with a fake Claude. The structured-output field name (`structured_output`) has a text fallback, but a first real run should be small (`--max-send 50`, `CS_BATCH=50`).
- No real Ollama model has been tested for accuracy or speed; tests use a fake local server.
- `start.sh` has not been run on a Mac. `install.ps1` and `install.bat` have been parse-checked and their Python detection tested with PowerShell 7 on Linux, not run end to end on Windows. The GitHub Actions workflow tests Windows and macOS with Python 3.9 and 3.13 once Actions are enabled for the repository.
- Parsers are tested on hand-made files that follow the published formats, not on real exports. Report any "not a contacts file" error with the header row (not the data).
- Accuracy is unmeasured until you label a sample (see [Measuring accuracy](#measuring-accuracy)). The title rules are tested on hand-picked titles, including the traps (Product Owner, Vice President, Investor Relations, Executive Assistant to the CEO), not on a sample of real titles. The company lists for consulting and big tech are short and fixed; add your own with "Your own rules".

- Networking is tested on fictional contacts only. Nobody has checked its lists against a real network, and no reply rate has been measured. The closeness points, the 55/45 weighting and the 60-day, 7-day and 15-message limits are judgements. Opening WhatsApp, text and email apps from the links was checked by the link's form, not by sending a message. LinkedIn's copied mutual-connections text is not a documented format, so matching looks only for names.

## Files you keep private

`data/` (including `gold.json`, `merge_decisions.json` and `contacts.json`), `exports/`, `profile.json`, `settings.json` and `gold*.csv` are gitignored, so a fork or pull request will not pick them up by accident. Do not paste real rows into an issue; describe the problem with the header row and made-up values.

## Credits and license

MIT, see [LICENSE](../LICENSE). The design is adapted from [kairothq/claude-photo-sorter](https://github.com/kairothq/claude-photo-sorter) (MIT): local only, `claude -p` on your own plan, editable categories with a rule the model reads, and manual fixes that win.

Not affiliated with LinkedIn, Google or Anthropic. It reads export files you download yourself; it does not scrape or automate any website.
