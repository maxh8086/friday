# Work notes export and import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a work PC save chosen personal notes to one readable file; on a personal PC add them without replacing anything.

**Architecture:** `notes_export.py` collects, builds, checks and merges; it is stateless. The server passes messages to it; both HUD pages show a ticked preview.

**Tech Stack:** Python 3.12 standard library, pytest. No network, no model.

**Spec:** `docs/design/2027-01-01-work-export-design.md`

## Global Constraints

- Public repo: made-up data only. No test reads or writes `phase1/data`; no network.
- Export works only when `settings.profile() == "work"`, import only when `"personal"`.
- No note content in any log, turn log, conversation store or model request.
- Never offered: facts from mail or calendar, private facts, facts with an end that is not Person, Topic, Preference or Correction; to-dos, shift, daily log, anything DPAPI.
- File: `{"format": 1, "date": "YYYY-MM-DD", "roadmap", "study_log", "jobs", "words", "settings", "facts"}`, indented, UTF-8; name `friday-notes-YYYY-MM-DD.json`; at most 2 MB.
- Settings: `local_voice`, `voice_effect`, `speech_speed`, `listen_language`, `sounds`, `daily_summary`.
- Imported facts are saved with `private=True`, `source_kind="said"`.
- Work on branch `feat/notes-export`, cut from `feat/device-sync` (needs `kb_store.read_only`) with `docs/work-export-design` merged in. The PR targets `feat/device-sync` until 112 is merged, then `main`.
- Do not edit `CHANGELOG.md` or a version. Do not restart Friday.

## Review Focus

1. A sentence already saved as an open fact: import leaves it open.
2. A file edited by hand with a newline or `|` inside a job or study line: no extra lines appear.
3. Wrong shape, wrong format number, 3 MB, not JSON: refused, nothing written.
4. A hand-made export request naming the id of a private or project fact: it is not in the file.
5. Importing the same file twice: nothing added the second time.

---

### Task 1: Collect and build (work PC)

**Files:** Create `phase1/notes_export.py`, `phase1/tests/test_notes_export.py`. Modify `phase1/kb_store.py`.

**Produces:**
- `kb_store.exportable_facts() -> list[dict]`: `id`, `note`, `subject {type, name}`, `link`, `object {type, name}`; current facts only, filtered as in Global Constraints.
- `notes_export.preview() -> list[dict]`: `{id, section, text, ticked}`; ids `roadmap:N`, `study:N`, `jobs:N`, `words:N`, `fact:<link id>`, `settings:0`; all ticked except facts.
- `notes_export.build(ids: list[str], today: date) -> str`: the file text, from a fresh collection, so an unknown or no longer allowed id is ignored.
- `NotesError(Exception)` with a user sentence.

- [ ] Write failing tests: `test_preview_ticks_all_but_facts`; `test_mail_calendar_private_project_and_org_facts_never_offered`; `test_build_ignores_a_forbidden_id`; `test_unticked_items_are_absent`; `test_todos_shift_and_daily_log_absent`; `test_export_refused_on_personal_pc`.
- [ ] Run; expect fail. Implement; run; expect pass. Commit `feat: collect and save notes on a work PC`.

### Task 2: Check and merge (personal PC)

**Files:** Modify `phase1/notes_export.py`, `phase1/kb_store.py`, `phase1/memory.py`, `phase1/tests/test_notes_export.py`.

**Produces:**
- `kb_store.has_sentence(note: str) -> bool` (current facts); `kb_store.known_name(name: str) -> bool`.
- `notes_export.parse(text: str) -> dict`: the checked file, or `NotesError`; unknown type becomes `Topic`, unknown link `note`.
- `notes_export.import_preview(text) -> list[dict]`: `{id, section, text, new: bool, warning: str, ticked}`; `warning` is "Friday already knows a <name>" for a new fact naming a known person other than "You"; `ticked == new`, settings unticked.
- `notes_export.apply(text, ids) -> dict`: counts per section and `message`; checks the whole file before writing; skips existing items before calling `kb_store.remember`.

- [ ] Write failing tests: `test_import_adds_and_keeps_personal_items`; `test_twice_adds_nothing` (focus 5); `test_existing_open_fact_stays_open` (focus 1); `test_imported_fact_is_private_and_not_in_open_search`; `test_job_keeps_personal_status`; `test_roadmap_tick_from_either_side`; `test_newlines_and_pipes_removed` (focus 2); `test_bad_files_change_nothing` (focus 3); `test_same_name_warns`; `test_over_60_words_is_said`; `test_settings_only_when_ticked_and_bad_values_ignored`; `test_import_refused_on_work_pc_and_on_read_only_copy`.
- [ ] Run; expect fail. Implement; run; expect pass. Commit `feat: add exported notes on a personal PC`.

### Task 3: Server

**Files:** Modify `phase1/server.py`. Create `phase1/tests/test_notes_export_server.py`.

Messages: `export_preview` → `export_items {items}`; `export_build {ids}` → `export_file {name, text}`; `import_preview {text}` → `import_items {items}`; `import_apply {text, ids}` → `import_done {counts, message}`. Refusals answer with `error`. Only the asking page is answered; work runs in a thread; errors are logged by type only.

- [ ] Write failing tests: each message; wrong profile; `test_no_content_in_log_or_store`.
- [ ] Run; expect fail. Implement; run; expect pass. Commit `feat: notes export and import messages`.

### Task 4: Settings screen, notes and check

**Files:** Modify `phase1/hud/next.html`, `phase1/hud/index.html`, `docs/PLAN.md`. Create `phase1/tests/test_hud_notes_export.py`, `changelog.d/feat-notes-export.md`.

"Export my notes" (work PC only): Show → ticked list grouped by section → Save file (browser download). "Import my notes" (personal PC only): choose file → list with new/already there and warnings → Import → message, plus "Delete the file on both PCs." Content is shown with `textContent` only. Export note: "Check your company allows this before you take the file away."

- [ ] Write failing text tests for both pages; run; implement; run.
- [ ] Browser check with made-up data, no running Friday.
- [ ] Full suite; merge latest base; push; open the PR. Do not merge.

## Needs a real work PC

Choosing and moving the file between the two PCs; what a work browser allows to be downloaded.
