# The local model picks the action when no fixed phrase matches

**Status:** approved by the owner on 29 December 2026; reviewed by six reviewers, their findings folded in. Stage 1 is
being built; stage 2 is not built. All examples are made up.

## Why

Friday (the voice assistant in this repository) has commands that match fixed phrasings. Other wordings, above all
Hindi and Hinglish ("क्या कोई नए emails हैं"), match nothing, and the model says it cannot
([plan](../PLAN.md) item 1.2). Adding phrases one by one does not end.

**Terms.** *llama-server*: the program on this computer that runs local models. *Gemma*: the local model Friday hears
with, which stays loaded. *Engine*: the model that chats (Local, Claude or ChatGPT). *Picker*: the new short call in
which Gemma chooses an action. *Stage*: one pull request.

## Goals and non-goals

- **Goal:** other wordings of a few commands work, in English, Hindi and Hinglish.
- **Decided by the owner:** the local model picks; Claude is not used, nor ChatGPT; no MCP, plain tools inside Friday.
- **Not goals:** archive, Trash, undo, cancel, memory writes, background tasks or web search by this route; more than
  one action per request.

## Behaviour

- Fixed phrases work as today, at once.
- "anything new in my inbox", "koi naya mail aaya kya" → today's mail opens, as for "check my mail".
- "aaj meri koi meeting hai kya" → today's calendar.
- "what is a calendar year" → an ordinary answer, as today.
- Stage 2: "mujhe 6 baje paani peene ka yaad dilana" → "Set a reminder at 6:00 PM: paani peena. Yes or no?"

## Approaches considered

| Approach | Gain | Cost | Chosen |
|---|---|---|---|
| **A. A short picking call before the answer** | works whichever engine chats; small, testable; the chat prompt is unchanged | about 0.3 s on turns no fixed phrase matched | **yes** |
| B. Add the actions to the Local chat call | no added delay | only works when Local chats; changes how it chats | no |
| C. More fixed phrases | instant | never complete, above all in Hindi | no |

## Actions

| Tool | Arguments | What runs | Stage |
|---|---|---|---|
| `show_mail` | `which`: `today` or `linkedin` | `_google_reply("mail", which)`, as "check my mail" does | 1 |
| `show_calendar` | none | `_google_reply("calendar", "today")` | 1 |
| `daily_summary` | none | `_google_reply("daily", "summary")`, built by code, no model | 1 |
| `list_reminders` | none | a new public `reminders.listing()` | 1 |
| `set_reminder` | `what`, `when` | see below | 2 |

Mail opens in the same table as today, with its buttons; nothing changes without a press. The promotions-and-social
review is left out: it is a clean-up screen.

## Implementation

**Where.** In `server.py` `handle`, in the last branch, only after every fixed match and the vault router have found
nothing, and before any engine. Requests over 300 characters, and yes/no answers, are not sent to it.

**The call.** New `phase1/intent.py`: `llama.call("/v1/chat/completions", …, timeout=3)` with a fixed instruction,
the current date and time, the user's words and the tool list; temperature 0, thinking off, at most 80 tokens; no
history, memory or mail. The reply is read with `llama.reply`. It never calls `local_chat.turn`.

**Model.** Gemma (`settings.DEFAULT_LOCAL_MODEL`), and only if llama-server says it is already loaded. The picker
never loads or unloads a model. So if another model is in memory, a typed request is not picked; a spoken one is,
because hearing has just loaded Gemma.

**Checking the reply.** Only the first call counts. An unknown tool, a bad argument or a malformed reply counts as no
tool call.

**Running it.** The fixed Google branch of `handle` moves into one method that both the fixed match and the picker
use, so the same rules apply: on a work computer Google is off; not connected says so; the turn is private (not
stored, not logged with its words, not kept for "ask Claude"); mail counting starts for mail. **The result never goes
to any model**, so an email cannot instruct the picker.

**No tool call:** the turn goes on exactly as today.

## When it cannot work

llama-server is not running, Gemma is not loaded or cannot call tools, the call takes over 3 s (it shares the server
with research and hearing), or the reply is malformed: the turn goes on as today and nothing is announced. The turn
log records the outcome as one code, `tool`: a tool name, `none` or `skipped`; never words or arguments.

A saved setting **"Understand other wordings"** (`understand_wordings`, on by default) turns it off.

## Stage 2: reminders (to be detailed before building)

The model can invent details: asked only "reminder सेट कर सकती हो", it returned `when="now"`. So:

- `what` must be words the user said; `when` must give a time in the future and within a year, using the parsers in
  `reminders.py` where they can read it. Otherwise Friday asks what and when, and stores nothing.
- Every picked reminder is read back and stored only on **yes**, then copied to the calendar as today.
- The yes/no is a new kind of question with **its own branch** in `_answer_ask`. Without one, a yes would fall into
  the branch that asks Claude.

## Changes needed (stage 1)

| File | Change |
|---|---|
| `phase1/intent.py` (new) | tool list, the picking call, checking the reply; no side effects |
| `phase1/server.py` | call it; the shared Google method; save and send the setting |
| `phase1/reminders.py` | `listing()` |
| `phase1/turnlog.py` | the `tool` code |
| `phase1/settings.py`, `hud/index.html` | the setting |
| `phase1/tests/test_intent.py` (new) | fake model replies |
| `phase1/tests/e2e/score_intent.py` (new) | run a phrase list against the real model and print the score |
| `docs/PLAN.md`, `CHANGELOG.md`, `README.md` | the item and what it does |

## Test before release

- With a fake model: each tool runs its action; no tool call leaves today's path; bad names and arguments are ignored;
  nothing from mail or calendar is sent to a model; a timeout, an unloaded model or a stopped server changes nothing;
  a work computer gets no mail or calendar.
- With the real model (`score_intent.py`): at least 50 phrases in English, Hindi and Hinglish, half of which must
  trigger **nothing**. Stage 1 ships when at least 90% are right and no "nothing" phrase triggers an action.

## Limits

- One action per request; "check mail and my calendar" opens one.
- Mail, calendar, summary and reminder-list replies are in Hindi when asked in Hindi; error sentences are in English.
- It overlaps the [check-first](2026-12-29-check-first-offer-design.md) draft: clear other wordings are handled here,
  which leaves check-first the unclear ones.

## Appendix: first measurement (29 December 2026)

A throwaway run on this PC with Gemma: **25 of 25** phrases picked correctly (16 wanting an action, 9 wanting none),
median 0.29 s, slowest 0.58 s. It is **not** a release result: phrases written by the builder, typed text, one run,
no `daily_summary`, and speech-to-text mistakes untested.
