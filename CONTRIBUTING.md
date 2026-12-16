# Contributing

Issues and pull requests are welcome. This is a personal project provided as is, so there is no promised response time.

## Ground rules

- Use only fictional data in code, tests, issues and pull requests: `.example` domains, North American 555-01xx phone numbers, made-up names. Never paste rows from a real export; describe a parsing problem with the header row and invented values.
- Anything that can reach Claude or a local model goes through `minimize.payload` and `minimize.assert_safe`. A new field in the payload needs a matching privacy test.
- No scraping or browser automation of LinkedIn or any other site.
- `python -m pytest -q` must pass.

## Publish guard (for maintainers and anyone pushing here)

`.githooks/pre-push` refuses a push when the history did not start from this repository's first commit (for example a branch from a private copy), when a commit's author or committer email is not a GitHub or Anthropic noreply address, or when a commit contains a word from your local denylist. Turn it on once per clone:

```bash
git config core.hooksPath .githooks
```

Optional denylist: put one word or phrase per line (your personal email, home folder path, employer names) in `.git/info/publish-denylist`. That file lives inside `.git`, so it is never committed or pushed.

On Windows, Git for Windows runs the hook with its own `sh`, so it works from PowerShell too.
