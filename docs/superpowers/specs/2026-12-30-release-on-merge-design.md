# Design: CI assigns the version after merge

Status: approach approved by the owner on 30 December 2026 ("CI releases on merge"). Unreviewed (small change, no EGM). **Built in v0.2.93.** Checked against the code on 31 December 2026.

## Why

Every PR edited the version constant, three tests repeating it and the top of `CHANGELOG.md`, so each merge
conflicted the other open PRs.

## Approaches

1. Tests read the constant, notes under `## Unreleased`: smallest, but `CHANGELOG.md` still conflicts.
2. One note file per PR, a script run by the merger: no conflicts, one manual step.
3. **Picked:** as 2, with CI running the script after each merge: no conflicts, no manual step. A bot commits
   to `main` (not protected), which is the one exception to changes-by-PR.

## Design

- The version is written only in `CHANGELOG.md` headings. No PR edits `CHANGELOG.md` or a version.
- Each PR adds `changelog.d/<type>-<purpose>.md` (branch name, `/` written as `-`) holding `- ` bullet lines.
  `changelog.d/README.md` says so and is not a note.
- `turnlog.VERSION` is the first `## vX.Y.Z` heading of `CHANGELOG.md`, `"0.0.0"` if that cannot be read.
- `phase1/tools/release.py`, standard library only:
  - `release(root: Path) -> list[str]`: for each note (`changelog.d/*.md` except `README.md`, sorted by name)
    assign the next patch above the **highest** version heading, insert
    `## vX.Y.Z (branch `type/purpose`)`, a blank line, the note's text and a blank line above the first
    `## v` heading, delete the note, and return the new versions (oldest first). The newest is on top.
    No notes: change nothing, return `[]`. UTF-8, `\n` line endings.
  - The branch name turns the first `-` into `/` when the first part is one of `feat fix docs chore ci
    refactor test perf`; otherwise the file name is used as it is.
  - An empty note, or one with a line starting `## `, raises `ValueError` before anything is written.
  - `python phase1/tools/release.py` runs it on the repository root and prints each new version.
- `.github/workflows/release.yml` replaces `tag.yml`. On push to `main`: run the script; if it changed
  anything, commit `release: vX.Y.Z` as `github-actions[bot]` and push; if the push is rejected, fetch,
  reset to `origin/main` and run again (at most 5 tries). Then tag the top heading if that tag is missing
  (an existing tag is never moved or deleted). `concurrency: release`, `cancel-in-progress: false`,
  `permissions: contents: write`. A push made with `GITHUB_TOKEN` starts no other workflow, so no loop.

## Known limits

- Two merges released in one run get a version each, but only the newest is tagged.
- A PR opened before this change that still adds its own heading must be updated to a note file.

## Not changed

Existing changelog entries, `tests.yml`, the turn log's fields, app behaviour.

## Tests

`phase1/tests/test_release.py` covers the script (on a temporary folder), the version reading, the fallback,
and that every note now in `changelog.d/` is valid. The three tests stop repeating the number.

Acceptance, from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`
