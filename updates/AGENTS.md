# Updater: notes for agents

Read [`README.md`](README.md) and [`docs/auto.md`](docs/auto.md) first. NAS access and the commit flow are in the owner's private homelab notes, not here: this repo is public.

## Rules

- **Never print `.env`.** It holds the mail and push tokens. Check a value by comparing it, not by showing it.
- **Standard library only.** It runs in a plain `python:3.14-alpine` container, with nothing installed.
- **Code can only say "manual".** A check in code may hold a release for a hand, never let one in. Only Workers AI answers "auto", and only when no check said "manual".
- **What Workers AI is shown must read the same each day.** Its answer is kept with a fingerprint of the question, and any change asks again. Strip times, thread names, counters and ordering from anything new (sort it, remove duplicates).
- **Never show a secret.** Everything shown goes to Cloudflare. `hide_secrets` hides only the value of a YAML or JSON key named like a secret, not a secret inside a sentence, so a file with secrets never goes in `context_files`.
- **Cut means manual.** A page or file too long to show whole adds a veto (`CUT_PAGE`, `CUT_CONTEXT`, `TOO_MANY_FILES`), so Workers AI never judges from half of it. The deprecation lines are the exception: they keep the 20 earliest versions, each cut at 500 characters.
- **What can't be read.** An inventory file or the current log that can't be read fails the question, and the release waits. A context file that can't be read is shown as `(could not be read: …)`, and Workers AI weighs that.
- **`state/` is not committed.** It holds verdicts, the journal and rollback copies with secrets.

## Adding a config field

1. Add it to `App` in `updater/config.py`, to `AUTO_FIELDS` if it needs `auto`, and validate it in `_app()` with a clear error.
2. Describe it in the comment block at the top of `config.toml`, and in `docs/auto.md` if it changes what Workers AI is shown.
3. Add an error case to `tests/test_config.py` and a behaviour test. The tests load the real `config.toml`, so a file a new setting reads needs a fixture in `FileDocker.paths`.

## Checks

- `cd updates && python3 -m unittest discover -s tests -t .`
- `sh update.sh --check` on the NAS, after the files are written back.
- Before reading new files from a live container, measure them read-only (size, no secrets) and check what the question would contain.
