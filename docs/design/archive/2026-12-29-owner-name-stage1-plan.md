# Friday knows your name (stage 1) Implementation Plan

**Status:** built in v0.2.51. Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded).

> **For agentic workers:** one task. A Haiku subagent writes the tests, then the code; Sonnet runs the tests and
> reviews the diff. Steps use checkbox (`- [ ]`) syntax.

**Goal:** every engine's instructions include the owner's name, so "क्या तुम मेरा नाम जानती हो" is answered with it.

**Architecture:** `talk.system_prompt` takes the owner's name. `server.py` builds the instructions in one function, used
per request for Local and refreshed for Claude and ChatGPT when the name is saved.

**Tech Stack:** Python, pytest. No new dependency.

**Spec:** [2026-12-29-speaker-profiles-design.md](../2026-12-29-speaker-profiles-design.md), stage 1 only.

## Global Constraints

- Name source: `settings.call_name()` (the saved name, else the Windows first name).
- Claude and ChatGPT get the first name only (first word); Local gets the whole name.
- The voice lock's behaviour does not change. No voice prints, lock or sign-in in this stage.
- Version 0.2.51 (0.2.50 is taken by `feat/v0.2.50-local-picker`), branch `feat/v0.2.51-owner-name`.
- Tests use made-up names; the repository is public.
- Test command, from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`.

## Review Focus

- No name at all (nothing saved, no Windows name): the instructions say nothing about a name, not an empty one.
- A name changed on the settings screen: the next Local and Claude answers use it without a restart.
- A cleared name: falls back to the Windows first name.
- A conversation where Friday already said it did not know the name: the instruction overrides that earlier reply.
- A Devanagari name: kept unchanged, including for the cloud first-word cut.

---

### Task 1: The owner's name in the instructions

**Files:**
- Modify: `phase1/talk.py` (`system_prompt`, and the prompt the terminal mode passes to its engines)
- Modify: `phase1/server.py` (the three `talk.system_prompt(wake.name())` calls; the `user_name` save)
- Modify: `phase1/turnlog.py` (`VERSION`), the version asserts in `phase1/tests/test_turnlog.py`, `test_one_breath.py`,
  `test_profile.py`, and `CHANGELOG.md`
- Test: `phase1/tests/test_owner_name.py` (new)

**Interfaces:**
- Produces: `talk.system_prompt(name: str, owner: str = "") -> str`
- Produces: `server.instructions(cloud: bool = False) -> str`

- [x] **Step 1: Write the failing tests**

```python
import server, settings, talk

def test_prompt_names_the_owner():
    prompt = talk.system_prompt("Friday", "Asha Rao")
    assert "The person you are talking with is called Asha Rao." in prompt
    assert "even if an earlier reply said you did not know it" in prompt

def test_prompt_without_owner_is_unchanged():
    assert talk.system_prompt("Friday") == talk.system_prompt("Friday", "")
    assert "is called" not in talk.system_prompt("Friday")

def test_local_gets_the_whole_name_and_cloud_the_first(monkeypatch):
    monkeypatch.setattr(settings, "call_name", lambda: "आशा राव")
    assert "is called आशा राव." in server.instructions()
    assert "is called आशा." in server.instructions(cloud=True)
    assert "राव" not in server.instructions(cloud=True)
```

Add one more test in the style of `tests/test_listening.py` (its fake brain records `prompt_calls`): saving
`user_name` over the HUD socket calls `set_system_prompt` with the new name, and sets `chatgpt.system_prompt`.

- [x] **Step 2: Run them and see them fail**

Run: `.venv\Scripts\python.exe -m pytest tests\test_owner_name.py -q -p no:cacheprovider`
Expected: FAIL (`system_prompt` takes one argument; `server` has no `instructions`).

- [x] **Step 3: Implement the two signatures**

The owner sentence, exactly: `The person you are talking with is called {owner}. Say so when asked, even if an earlier
reply said you did not know it.` Use `instructions()` for Local (per request, keeping the appended `note`) and
`instructions(cloud=True)` for Claude and ChatGPT, at start and after `settings.save_user_name`
(`brain.set_system_prompt` blocks: call it with `asyncio.to_thread`, as `set_web_mode` is).

- [x] **Step 4: Version and changelog**

`VERSION = "0.2.51"`, update the three asserts, add the `## v0.2.51 (branch ...)` entry at the top of `CHANGELOG.md`.

- [x] **Step 5: Run everything**

Run: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`
Expected: all pass.

- [x] **Step 6: Commit**

`feat(v0.2.51): Friday knows your name`

## Notes

- A ChatGPT conversation already open keeps its old instructions until the next one starts.
- `feat/v0.2.50-local-picker` also changes `server.py` and the version lines. If it merges first, merge `main` into this
  branch before the pull request.
