# Mail list after chat, picker for voice commands, heard-only history: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Three fixes approved on 31 December 2026: keep the mail list after chat, let the local picker choose four commands, and keep only the spoken part of a dropped reply.

**Architecture:** Small changes in `server.py`'s request handler, four new tools in `intent.py`, and helpers in `conversations.py` that find and shorten a stored reply.

**Tech Stack:** Python, pytest, the existing `env` fixture from `tests/test_listening.py`.

**Spec:** `docs/PLAN.md` item 6.6 and the owner's request (items 2 and 3 have no design document).

## Global Constraints

- Public repo: no personal data in code, tests, commits or the PR.
- Never edit the version or `CHANGELOG.md`; add `changelog.d/fix-chat-focus-picker-history.md`.
- Do not restart Friday or switch the main folder's branch. Do not merge the PR.
- The exact phrases and the Windows Hello check stay as they are.
- All commands run from `phase1\` in the worktree; tests use the main folder's venv:
  `& C:\Users\vaibh\Downloads\Projects\Friday\phase1\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`
- Baseline on `c96298f`: 3850 passed, 4 skipped.

## Review Focus

- A paused reply that is resumed and spoken to the end stays stored whole (Task 3).
- A paused reply dropped by a command branch ("remind me", "new conversation") or by "bas" is shortened too (Task 3).
- "new conversation" picked while a reply is paused: the old reply is shortened in the old conversation, nothing lands in the new one (Tasks 2 and 3).
- A picked voice command on a work PC goes to chat, not to silence (Task 2).
- After chat, "archive it" still only asks yes or no; nothing changes without yes (Task 1).

---

### Task 1: Keep the mail list after chat (plan 6.6)

**Files:** Modify `phase1/server.py` (`handle`); test `phase1/tests/test_mail_followup.py`.

"Chat" means a request a model answers (`tier == 2`), and the yes or no to its web-search question. A fixed or vault answer ("what time is it") still drops the list, as `test_an_unrelated_request_ends_the_context` expects. The 3 minute limit (`MAIL_FOCUS_SECONDS`) is not extended.

- [ ] Write failing tests (fake `_ask_local` to return a plain reply):
  - `test_a_chat_request_keeps_the_mail_on_screen`: `show_bank`, ask a chat question, `mail_focus` is not None, then "explain it" explains a mail or asks which one; the chat model never receives mail text.
  - `test_a_web_search_yes_after_chat_keeps_the_mail_on_screen`: the chat turn opens the search question, "yes", `mail_focus` is not None.
  - `test_chat_does_not_extend_the_three_minutes`: `mail_focus["at"]` is unchanged after chat.
- [ ] Run `pytest tests/test_mail_followup.py`; expected: the first two FAIL (`mail_focus` is None).
- [ ] Implement: `keep_focus = True` where the Tier 2 engine branch starts, and for the answered asks of a chat request (not reminder, portfolio, broker or other command kinds).
- [ ] Run again; expected PASS. Commit `fix: keep the mail list after chat`.

### Task 2: The picker chooses the four commands

**Files:** Modify `phase1/intent.py`, `phase1/server.py`; test `phase1/tests/test_intent.py`.

**Produces:** tools `new_conversation`, `learn_voice`, `test_my_voice`, `test_other_voice` (no arguments); `Friday._new_conversation() -> str` (shared by the exact phrase and the picker); `Friday._start_voice_after_reply(kind, hindi)` (replaces `_enrol_after_reply`: waits for idle, then `start_voice_session(kind)`).

- The exact-phrase checks (`speakers.phrase`, `brain.is_close_command`) stay first and unchanged; the picker is reached only when they miss.
- Voice kinds: the handler records the turn, goes idle, schedules `_start_voice_after_reply` and returns, so the session starts as it does from the phrase. Windows Hello stays inside `start_voice_session` for enrol and test_owner. `test_other` has no Hello check today and gets none.
- `learn_voice` sets `enrol_offer_done`, so "Shall I learn your voice?" is not asked on top of it.
- On a work PC the three voice tools are treated as `none`.
- `SYSTEM` in `intent.py` gets one sentence per tool: call it only when the user asks Friday for exactly that.

- [ ] Write failing tests: `TOOL_NAMES` includes the four; `pick` returns each name; each picked request takes the same path as the phrase; enrol with Hello not passed starts no session; test_owner asks Hello; a work PC goes to chat; `new_conversation` starts one, ends the voice lock, stores nothing; the exact phrases still work with the picker off.
- [ ] Run `pytest tests/test_intent.py`; expected: new tests FAIL.
- [ ] Implement; run `pytest tests/test_intent.py tests/test_enrol_server.py tests/test_conversation_commands.py`; expected PASS. Commit `feat: the local picker can start a conversation or a voice session`.

### Task 3: Keep only what was spoken of a dropped reply

**Files:** Modify `phase1/conversations.py`, `phase1/pause_words.py`, `phase1/server.py`; test `phase1/tests/test_conversations.py`, `phase1/tests/test_pause_server.py`.

**Produces:**
- `conversations.mark() -> tuple[str, int]`: the current conversation's id and turn count.
- `conversations.reply_since(mark) -> tuple[str, int] | None`: the last assistant turn added after the mark.
- `conversations.trim_reply(ref, text) -> None`: that turn's text becomes `text`; empty `text` removes the turn. Its other keys (`private`, engine, model) stay.
- `pause_words.Kept.stored` (a ref or None) and `Kept.heard` (the spoken text, also for a private reply, used only to shorten its own private turn).

Behaviour:
- `handle` takes a mark at its start; `_keep_pause` records `stored = reply_since(mark)` when it keeps a pause.
- A dropped reply with a stored turn is shortened to `heard`; nothing is appended again. With no stored turn, it is appended as today.
- Dropped means: a new request that is not a resume (every branch, and before an engine reads the history), and "bas", "chup", "bye".
- A resume carries `stored` and `heard` forward; a stored continuation becomes the new `stored`.
- A reply spoken to the end is never shortened.

- [ ] Write failing tests: store helpers (shorten, remove when empty, not the current conversation, private stays private); a paused local reply dropped by a chat request leaves one assistant turn equal to the spoken part; nothing spoken leaves no assistant turn; dropped by a command branch and by "bas" is shortened; resumed to the end stays whole; paused twice keeps both spoken parts; the new request's engine context holds only the spoken part.
- [ ] `test_a_paused_ordinary_reply_is_still_saved` stays as it is (no stored turn).
- [ ] Run the two test files; expected: new tests FAIL.
- [ ] Implement; run them plus `tests/test_pause_resume_words.py tests/test_stream_speech.py tests/test_local_chat.py`; expected PASS. Commit `fix: a dropped reply keeps only what was spoken`.

### Task 4: Notes, verification, PR

- [ ] Add `changelog.d/fix-chat-focus-picker-history.md` with three bullets.
- [ ] Update `docs/PLAN.md`: remove row 6.6, add it to the finished item numbers, and add the other two changes to the Built table.
- [ ] Run the whole suite; check `git status` and `git diff origin/main --stat`; confirm no version or `CHANGELOG.md` change.
- [ ] If llama-server already has the local model loaded, call `intent.pick` with a few sample sentences (read only; no model load, no Friday restart) and report which were picked correctly. Otherwise report it as not tried.
- [ ] Fetch, merge `origin/main`, push, open the PR. Do not merge.
