# Change notes

Do not edit `CHANGELOG.md` or the version in a pull request. Instead, add one file here:

- Name it `<type>-<purpose>.md`, using the branch name with `/` written as `-` (for example `fix-screen-sizing.md` for branch `fix/screen-sizing`).
- Write one `- ` bullet per user-visible change, in plain words.
- Do not write a `## ` heading; CI adds it.

After the pull request is merged to `main`, CI runs `phase1/tools/release.py`, which gives the note the next version, puts it at the top of `CHANGELOG.md`, deletes the note and commits the result.
