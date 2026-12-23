# Contacts sorter

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25396802.svg)](https://doi.org/10.5281/zenodo.25396802)

Thousands of contacts across LinkedIn, your phone, Google, Outlook, Telegram and Facebook, and no idea who is who? This tool reads the export files you download from those services, merges duplicates, and sorts everyone into categories such as Current colleagues, Recruiters, Founders, Family and Services. You review the result on a local dashboard and get clean files back.

**It runs on your own computer. By default no contact leaves it.** It never signs in to, writes to or scrapes any service.

![The dashboard sorting fictional contacts](docs/preview.gif)

<sub>Demo mode: every contact is fictional.</sub>

## What it does for you

- **Sorts your whole network into categories.** Professional ones for LinkedIn (colleagues, clients, founders and CXOs, investors, consulting, big tech, tech and AI leaders, recruiters, school) and personal ones for phone contacts (family, friends, services, community). You can edit the categories and add your own rules.
- **Reads six sources, and .zip files as they come.** LinkedIn, Google Contacts (phone contacts that sync to Google), iPhone or Android vCard files, Outlook, Telegram and Facebook.
- **Finds the same person across sources.** Merges only on an exact email, phone or LinkedIn URL with a compatible name. Anything less certain is shown to you as a possible duplicate to confirm or reject.
- **Live dashboard.** Watch contacts land in their category, click anyone to see why, move them, tag them, add a note and a follow-up date, act on many at once, and save searches as views.
- **Your strongest 150.** One closeness score for everyone, with the reasons shown. Mark the people you know best and your answer replaces the score.
- **Networking, without a cloud service.** See who can help with a goal at your target companies, find who could introduce you to someone, draft and log messages you send yourself with limits that stop you over-asking, and spot people worth introducing to each other. No AI, no lookups, nothing sent. See [Networking](docs/GUIDE.md#networking).
- **Keeps the jobs LinkedIn no longer exports.** Sort a full export once and later name-only exports keep those jobs, with an "as of" date.
- **Spot changes.** Sort again with a newer export to see who is new and who changed jobs.
- **Possible events.** Days you connected with many people at once (a conference, an offsite), named from your calendar file if you add one.
- **Network map.** Your top companies, functions, seniority and connection years at a glance.
- **Check its accuracy.** Label a sample yourself and get a per-category scorecard.
- **Take it anywhere.** `sorted.csv`, a CRM-ready `crm.csv`, a Google Contacts import file and one vCard per category.
- **Optional AI for the leftovers.** A local model on your own computer (Ollama), or Claude. Both are off by default; see [Privacy](#privacy-in-one-minute).

## Get started in 5 minutes

**You need** Python 3.9 or newer ([python.org](https://www.python.org/downloads/); on Windows tick "Add python.exe to PATH"; on a Mac run `xcode-select --install`). Nothing else.

**1. Download.** Click the green **Code** button on this page, then **Download ZIP**, and unzip it. (Or `git clone https://github.com/ngupta1137/contacts-sorter-public.git`.)

**2. Start it.**

| Windows | Mac or Linux |
|---|---|
| Double-click **`install.bat`** in the unzipped folder. It sets everything up, adds a **Contacts Sorter** shortcut and opens the dashboard. If Windows says "Windows protected your PC", choose **More info > Run anyway** (the script is not signed; you can read [`install.ps1`](install.ps1) first). | Open Terminal in the folder and run `./start.sh` |

The dashboard opens in your browser at `http://127.0.0.1:8766`. The first start takes a minute while it installs.

**3. Try it with no data of your own.** Press **Watch the demo**, or paste the full path of this project's **`samples`** folder and press **Start sorting**. The samples are fictional files in every supported format.

**4. Tell it about you.** Press **Your profile** and add your current and past employers, your schools and your phone's country. This is what lets it recognise your colleagues and classmates. It stays on your computer.

**5. Sort your own contacts.** Download your exports (next section), put them in one folder, paste that folder's path and press **Start sorting**.

**6. Review and fix.** Click a contact to see the evidence, use **Move to** to fix it (your fixes are remembered), and check **Possible duplicates** at the top. Your results are in the folder shown on screen (`data/out/`).

When you are done, close the terminal window that opened with the dashboard so it stops.

Something not working? Run `.\start.bat --check` (Windows) or `./start.sh --check` (Mac, Linux) and paste its output into a [bug report](https://github.com/ngupta1137/contacts-sorter-public/issues/new/choose). It contains no contact data.

## Getting your exports

| Source | Where to get it | File to use |
|---|---|---|
| LinkedIn | Settings > Data privacy > Get a copy of your data > Connections | `Connections.csv` |
| Google Contacts and Android phones | [contacts.google.com](https://contacts.google.com) > Export > Google CSV | the `.csv` |
| iPhone | Settings > Contacts > Accounts to sync with Google, then use Google; or iCloud.com > Contacts > Export vCard | `.csv` or `.vcf` |
| Outlook / Hotmail | Outlook.com > People > Manage contacts > Export contacts | the `.csv` |
| Telegram | Telegram Desktop > Settings > Advanced > Export Telegram data. Tick only **Contacts list**, format **JSON** | `result.json` |
| Facebook | Accounts Center > Download your information, format **JSON**, friends and contacts only | the `.zip` |

You can drop the `.zip` files in as they are. WhatsApp and Instagram have no contacts export, so they are not supported. Note: from 20 December 2026 LinkedIn's export no longer includes email, company or position. Older exports still work fully. Sort one once and the jobs in it are remembered for later exports; without one, newer exports sort mostly by name, so more people land in Unsorted. Details for each source are in the [full guide](docs/GUIDE.md#getting-your-exports).

## Privacy in one minute

| Mode | How it is turned on | What leaves your computer |
|---|---|---|
| Rules only (default) | nothing to do | nothing |
| Local AI model | install [Ollama](https://ollama.com), then tick it on the start screen | nothing: it only talks to 127.0.0.1 |
| Claude | create `settings.json` with `{"allow_claude": true}`, then tick it | name, company, title, email *domain*, connection month and your labels. Never phone numbers, full emails, addresses or notes |

Networking uses no AI in any mode. When you press **Open** on a message you wrote, your browser hands that person's profile link, number or address (and, except for LinkedIn, the message) to LinkedIn, WhatsApp, your text app or your email app. Nothing opens by itself.

Contacts with only a name from LinkedIn or Facebook are never sent to any AI, and the AI is told not to guess anything from a name. Your exports, results and profile are plain files on your disk and are kept out of git. The full privacy model is in the [guide](docs/GUIDE.md#privacy-model).

## Feedback and ideas

This tool gets better with real use. Please tell us what works, what breaks and what you wish it did:

- **[Share feedback or an idea](https://github.com/ngupta1137/contacts-sorter-public/issues/new/choose)**: pick bug report, feature idea, "my export was not recognised" or general feedback. The dashboard has a **Feedback** button that opens the same page.
- **Never paste real contacts** into an issue. For a file problem, the header row and made-up values are enough.
- Pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Good to know

- **Status:** a personal project, provided as is under the MIT license. It has automated tests on fictional data on Windows, Mac and Linux, and has been used on real exports on Windows. Accuracy on your contacts is not measured until you use **Check accuracy**. See [what is not tested](docs/GUIDE.md#what-is-not-tested).
- **Command line, all options, how the rules work, accuracy measurement:** [full guide](docs/GUIDE.md).
- **Citing it:** GitHub's **Cite this repository** button (right sidebar) gives a ready citation from [`CITATION.cff`](CITATION.cff). Every release is archived on Zenodo under DOI [10.5281/zenodo.25396802](https://doi.org/10.5281/zenodo.25396802), which always points to the latest version.
- **Credits:** the design is adapted from [kairothq/claude-photo-sorter](https://github.com/kairothq/claude-photo-sorter) (MIT). Not affiliated with LinkedIn, Google, Microsoft, Telegram, Meta or Anthropic.
