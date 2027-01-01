# Memory sync to a second PC (OneDrive folder) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A second PC of the same profile restores Friday's memory from encrypted copies in the OneDrive folder, and only one PC writes memory.

**Architecture:** `sync_files.py` holds the file names, the encryption and the folder. `kb_sync.py` holds roles, claims, copies and restore. `kb_store` gets one read-only switch, so a secondary cannot write memory from any caller.

**Tech Stack:** Python 3.12, standard library (`sqlite3`, `hashlib.scrypt`), `cryptography==51.0.1` (AES-GCM), pytest. No network code.

**Spec:** `docs/design/2026-12-29-friday-device-sync-design.md` sections 3 to 10.

## Where this differs from the spec (decided 2027-01-01)

- The owner chose the **OneDrive folder** for both profiles (section 1a said Google Drive for Personal). Google Drive is not built.
- A **Work** PC syncs through the work OneDrive. This is the copies only: classic Outlook (plan item 4.1) is not started. The company's permission is not confirmed.
- Section 5's "newer database version" check compares tables and columns, because `SCHEMA_VERSION` stays 1 when tables are added.
- A secondary blocks every memory write, not only remember, forget and correct.
- Copied: exactly section 6's list. Not copied, left as a follow-up: `vault/`, medicines, news, portfolio, picture notes, `hearing_words.txt`.
- "Start fresh" and "Set a new passphrase" are one action: a PC with no memory uploads an empty one.

## Global Constraints

- The repo is public: made-up data only in code, tests and docs.
- No test reads or writes the real OneDrive folder or `phase1/data`; no test uses the network.
- Memory, passphrase and device name never go to a model, the request log, the turn log, the conversation store or a log line.
- Nothing is written to the folder until the user presses "Turn on sync".
- Folder by profile: Personal `%OneDriveConsumer%\Friday sync`, Work `%OneDriveCommercial%\Friday sync`. Never `%OneDrive%`, and never the other profile's folder. No profile chosen: no sync.
- Key: scrypt n=2**15, r=8, p=1, maxmem 64 MiB, 32 bytes, random 16-byte salt; AES-GCM with a fresh 12-byte nonce per file.
- Passphrase: at least 10 characters, typed twice when it is set.
- Check interval 900 s. Kept: the newest copy and the last one of each of the previous 7 days.
- Settings copied: `local_voice`, `voice_effect`, `speech_speed`, `listen_language`, `sounds`, `daily_summary`.
- `meta` keys that stay on each PC: `llama_server_path`.
- Do not edit `CHANGELOG.md` or a version. Do not restart Friday.
- Test command, from `phase1`: `..\..\..\..\phase1\.venv\Scripts\python.exe -m pytest tests -q`

## Review Focus

1. A copy or claim that OneDrive has only half synced, or cannot download offline: nothing changes, tried again later.
2. No OneDrive, or only the other profile's OneDrive: sync cannot be turned on and says why.
3. A second PC turns sync on before the first PC's files arrive: the earlier claim wins; the later PC becomes secondary, keeps its memory as `.unsent` and asks for the passphrase.
4. A restore while Friday is writing memory: the database stays readable, no partial restore.
5. The passphrase appearing in a log, an error message or a reply: it never does.

---

### Task 1: File format and folder

**Files:** Create `phase1/sync_files.py`, `phase1/tests/test_sync_files.py`. Modify `phase1/requirements.txt` (add `cryptography==51.0.1`).

**Interfaces, produces:**
- `new_salt() -> bytes`; `derive_key(passphrase: str, salt: bytes) -> bytes`
- `seal(kind: str, profile: str, salt: bytes, key: bytes, payload: bytes) -> bytes`: magic `FRIDAYSYNC1\n`, one JSON header line (`format`, `kind`, `profile`, `salt`, `nonce`), ciphertext; the header is the AES-GCM associated data.
- `header(blob: bytes) -> dict`; `open_sealed(blob: bytes, kind: str, profile: str, key: bytes) -> bytes`
- `SyncError(Exception)` with a sentence safe to show; `BadFile(SyncError)`, `OtherProfile(SyncError)`
- `Name(kind, generation: int, at_ms: int, device: str)` named tuple; `filename(name) -> str` gives `claim-000001-<at_ms 13 digits>-<12 hex>.fsy` (`copy-` likewise); `parse(filename) -> Name | None`
- `onedrive_folder(profile: str, env=os.environ) -> Path | None`: `\Friday sync` under `OneDriveConsumer` (`"personal"`) or `OneDriveCommercial` (`"work"`) when that is an existing folder; any other profile gives `None`.
- `Folder(path)`: `list() -> list[Name]` (foreign names ignored; missing folder is empty), `read(name) -> bytes`, `write(name, data)` (temporary file, then rename; never overwrites), `delete(name)`. `OSError` becomes `SyncError`.

- [ ] Write the failing tests: `test_seal_round_trip`; `test_wrong_key_is_bad_file`; `test_truncated_file_is_bad_file`; `test_changed_header_is_bad_file`; `test_other_profile_refused`; `test_other_kind_refused`; `test_no_plain_text_in_sealed_file` (payload `b"Asha likes tea"` absent); `test_names_round_trip_and_foreign_names_ignored` (including OneDrive's `claim-...-PCNAME.fsy` conflict copy); `test_onedrive_folder_follows_the_profile` (each profile gets only its own variable; `OneDrive` alone or an empty profile gives `None`).
- [ ] Run `pytest tests/test_sync_files.py -q`; expect import failure.
- [ ] Implement; run; expect all pass.
- [ ] Commit `feat: sync file format and OneDrive folder`.

### Task 2: Memory store: read-only, snapshot, restore

**Files:** Modify `phase1/kb_store.py`. Create `phase1/tests/test_kb_sync_store.py`.

**Interfaces, produces:**
- `set_read_only(flag: bool)`, `read_only() -> bool`: `_open` runs `PRAGMA query_only=ON` after the schema check; a write raises `KBError`.
- `snapshot(target: Path)`: SQLite backup of the live database into `target`.
- `unknown_layout(source: Path) -> bool`: True when `source` has a table or column a fresh database of this Friday lacks.
- `restore_from(source: Path)`: SQLite backup of `source` into the live database, keeping the local `llama_server_path`; works while read-only.
- `keep_unsent() -> Path`: snapshot to `memory.db.unsent`, or `.unsent-2`, `-3` when taken.

- [ ] Write the failing tests: `test_read_only_refuses_remember_and_forget`; `test_read_only_still_searches`; `test_count_asked_is_quiet_when_read_only`; `test_snapshot_then_restore_gives_same_facts`; `test_restore_keeps_local_llama_path`; `test_extra_table_or_column_is_unknown_layout`; `test_older_layout_is_accepted`; `test_keep_unsent_never_overwrites`; `test_restore_while_another_connection_reads` (Review Focus 4).
- [ ] Run, expect fail; implement; run, expect pass. Commit `feat: read-only and restore in the memory store`.

### Task 3: Roles, claims and copies

**Files:** Create `phase1/kb_sync.py`, `phase1/tests/test_kb_sync.py`. Modify `phase1/tests/conftest.py` (autouse: `kb_sync.STATE` in `tmp_path`, `OneDriveConsumer`, `OneDriveCommercial` and `OneDrive` removed from the environment).

**Interfaces:**
- Consumes Tasks 1 and 2; `settings.profile()`; `google_auth.protect/unprotect` (DPAPI, faked in tests as elsewhere).
- `STATE = data/sync.bin`: DPAPI JSON `device`, `name`, `passphrase`, `role` (`"primary"` | `"secondary"` | `"locked"`), `generation`, `copy` (last file uploaded or restored), `digest`, `saved_at`. `locked`: the saved passphrase no longer opens the newest claim; memory stays read-only.
- Produces:
  - `status() -> dict`: `on`, `role`, `name`, `last_saved` (device name and time of the newest copy), `folder_ok`, `has_claim`, `message`
  - `turn_on(passphrase, name)`, `make_primary(passphrase)`, `new_passphrase(passphrase)`, `turn_off()`
  - `tick(now=None) -> str | None`: one check; returns a notice to show, or None
  - `apply_at_start()`: sets `kb_store.set_read_only` from `STATE`, without touching the folder
- All raise `sync_files.SyncError` with the user's sentence; `turn_on`, `make_primary` and `new_passphrase` change nothing when they fail.

Rules: owner claim = highest generation, then earlier time, then lower device id. A copy counts only when its generation and device are those of the winning claim of that generation; the newest is the highest (generation, time). A primary re-reads claims before every upload and uploads only when the digest of database plus settings changed. A secondary downloads only a newer copy.

- [ ] Write the failing tests, with two temporary "PCs" sharing one temporary folder: `test_first_pc_writes_generation_1_and_a_copy`; `test_second_pc_becomes_secondary_and_keeps_unsent`; `test_wrong_passphrase_changes_nothing`; `test_short_passphrase_refused`; `test_secondary_pulls_newer_copy_only`; `test_settings_travel`; `test_take_over_adds_next_generation`; `test_old_primary_demotes_before_upload_and_keeps_unsent`; `test_take_over_fails_cleanly_when_copy_unreadable`; `test_new_passphrase_locks_other_pc_until_typed`; `test_new_passphrase_on_empty_pc_starts_fresh`; `test_newer_layout_refused_with_update_message`; `test_same_generation_earlier_claim_wins` (Review Focus 3); `test_losers_copy_is_ignored`; `test_retention_keeps_newest_and_seven_days`; `test_retention_never_deletes_foreign_files`; `test_half_synced_newest_copy_changes_nothing` (Review Focus 1); `test_no_onedrive_cannot_turn_on` (Review Focus 2); `test_work_pc_uses_only_the_work_folder`; `test_no_profile_cannot_turn_on`; `test_copy_from_other_profile_refused`; `test_no_readable_text_in_folder`.
- [ ] Run, expect fail; implement; run, expect pass. Commit `feat: sync roles, claims and encrypted copies`.

### Task 4: What a secondary must not do

**Files:** Modify `phase1/kb_commands.py`, `mail_habits.py`, `kb_calendar.py`, `mail_rules.py`, `mail_first_look.py`, `kb_summaries.py`. Create `phase1/tests/test_sync_secondary.py`.

**Interfaces:** Consumes `kb_store.read_only()`. Produces `kb_commands.READ_ONLY_TEXT = "This PC has a copy. Make it primary in Settings to change it."` and its Hindi form.

- [ ] Write the failing tests, each with `kb_store.set_read_only(True)`: remember, forget, correct, a save answer and a suggestion answer reply `READ_ONLY_TEXT` and ask no yes/no; questions still answer; `mail_habits.due`, `start_background`, `kb_calendar.due`, `start_background`, `mail_rules.due`, `mail_first_look.pending` are False; `mail_rules.run` moves nothing; summaries are not rebuilt; **a mail button action (Archive, fake Google) still works and can be undone** (`add_friday_changes` is skipped, not raised).
- [ ] Run, expect fail; implement; run, expect pass. Commit `feat: a secondary writes no memory and runs no rules`.

### Task 5: Server

**Files:** Modify `phase1/server.py`. Create `phase1/tests/test_sync_server.py`.

**Interfaces:** Consumes Task 3. WebSocket in: `sync_status`, `sync_on {passphrase, repeat, name}`, `sync_primary {passphrase}`, `sync_passphrase {passphrase, repeat}`, `sync_off`. Out: `{"type": "sync", ...status()}`, with `error` on a refusal. `sync_loop` ticks at start and every 900 s in a worker thread; `apply_at_start()` runs in `lifespan` before any other loop starts. Mail rules panel answers and first-look saves reply `READ_ONLY_TEXT` on a secondary.

- [ ] Write the failing tests: messages reach `kb_sync`; mismatched `repeat` refused; `test_passphrase_in_no_log_reply_or_store` (Review Focus 5); a tick error is logged by type only and the loop goes on; a secondary is read-only before the mail loop's first tick.
- [ ] Run, expect fail; implement; run, expect pass. Commit `feat: sync messages and loop`.

### Task 6: Settings screen

**Files:** Modify `phase1/hud/next.html` (default screen) and `phase1/hud/index.html` (`/classic`). Create `phase1/tests/test_hud_sync.py`.

A "Memory on another PC" block: state line, device name, two password inputs (`autocomplete="new-password"`), buttons Turn on sync, Make this PC primary, Set a new passphrase (confirm first), Turn off. Shown once the computer's kind is chosen. Inputs are cleared after sending. Note under it: "Friday saves an encrypted copy of its memory and a few settings in your OneDrive (your work OneDrive on a work computer). Without the passphrase it cannot be opened. On another PC, wait for the Friday sync folder to appear before turning sync on."

- [ ] Write the failing text tests for both pages: the ids, `type="password"`, the five message types, the note.
- [ ] Run, expect fail; implement; run, expect pass.
- [ ] Check both pages in the browser against a test server with a fake `kb_sync` status (layout only).
- [ ] Commit `feat: sync in Settings`.

### Task 7: Notes and verification

**Files:** Create `changelog.d/feat-device-sync.md`. Modify `docs/PLAN.md` (2.2 row) and the design document (status line and the OneDrive choice).

- [ ] Write the note and doc lines, stating what is untried: a real second PC.
- [ ] Run the full suite; `git status`, `git diff origin/main --stat`.
- [ ] Merge latest `origin/main` if it moved, run the suite again, push, open the PR. Do not merge.

## Needs a real second PC (stated in the PR)

OneDrive, personal and work, actually carrying the files between PCs; whether the company allows it; how long that takes; Files On-Demand downloading on read; the take-over and demotion across two machines; DPAPI and Windows sign-in on the second PC; the calendar showing on both (section 9).
