# Friday: conversation history, caller voice lock, Hindi and Hinglish

Status: approved by the owner on 2026-12-27. **Built in v0.2.0.** Still open: the voice lock values (0.30 and 0.50 in `voicelock.py`) are the untuned starting values (plan item V.8), and no result is recorded for the Hindi pass mark in section 6 (plan item 0.6). Paths are under `phase1\`. Checked against the code on 31 December 2026.

## Problems

1. Friday keeps one conversation per engine (`brain.py:94-122`, `local_chat.py:163-185`). Older ones cannot be listed or reopened.
2. Claude and Local histories are separate, so work done on one is unknown to the other.
3. Claude files its transcript under the folder path. Renaming the project folder would lose the conversation.
4. Anyone's voice is taken as a command, including background talk.
5. Friday hears and matches commands in English only.
6. Friday's Claude can message other Claude sessions on the computer. With anyone able to call it, that must be blocked.

## Decisions already made by the owner

- One shared conversation history across Claude and Local. Local turns are therefore sent to Claude when the engine is switched.
- A conversation unused for 3 days is archived automatically. An archived one is deleted 7 days after it was archived.
- Voice lock uses `models\speaker\wespeaker_en_voxceleb_CAM++.onnx` through `sherpa-onnx` 2.0.4 (both installed; `sherpa-onnx==2.0.4` goes in `requirements.txt` and the model download into `setup.ps1`).
- Anyone may call Friday. No enrolment and no stored names.

## 1. Block tools that reach outside (first)

An allow-list, not a block-list: `brain.py` sets `tools=[...]` and `strict_mcp_config=True`, and a `PreToolUse` hook on every tool denies anything not listed (settings allow rules can bypass `can_use_tool`). It applies to chat and background turns, and a test pins the exact set. Chat has `Read`, `Grep`, `Glob` and, per the web setting, `WebSearch`. Background tasks add `Edit`, `Write` and `Bash`. No MCP servers and no messaging or scheduling tools. The owner confirmed this list.

## 2. Conversation store (new `conversations.py`)

- One file per conversation: `data\conversations\<id>.json` with `id`, `title`, `created`, `last_used`, `archived_at`, `claude_session`, `claude_seen`, and `turns` (`role`, `text`, `engine`, `model`, `ts`). Git already ignores `data\`.
- `data\conversations\current` holds the current id. Writes go to a temporary file and are renamed, so a crash cannot leave half a file.
- The store is the record of what was said. Claude's own transcript is only a cache.
- API: `create()`, `current()`, `append(turn)`, `list(archived=False)`, `find(words)`, `open(id)`, `archive(id)`, `sweep(now)`.
- Title: the first request, cut to 60 characters.
- `sweep` runs at startup and hourly. Not current and `last_used` older than 3 days: set `archived_at`. `archived_at` older than 7 days: delete the file, and the Claude transcript with the SDK's `delete_session`. The current conversation is never touched.
- Opening an archived conversation makes it active again (`archived_at` cleared, `last_used` now).
- Stored turns: requests and replies, including instant replies, research answers and background task results. The web search permission question is not stored. The terminal version (`talk.py`) uses the same store.
- Safety: one lock around append, open and sweep. Replace files with `os.replace`. `sweep` deletes the Claude transcript first, then the file, and retries on the next run if it fails.
- First start: import the current Claude session (`get_session_messages`) and `local_history.json` as two conversations. The Claude one becomes current, with `claude_seen` equal to its turn count and `last_used` now. A marker file stops a second import. If an import fails, the old files stay.

## 3. Both engines use the store

- Local: builds its messages from the last 20 exchanges of the current conversation.
- Claude: resumes `claude_session` when it has one. `claude_seen` counts the turns that session has seen and advances only after a successful reply. Unseen turns (made by Local) are sent as a labelled "earlier in this conversation" block before the request, at most 20 exchanges and 12,000 characters, saying when older ones were left out.
- A new session is started, seeded the same way, only when the old one cannot be resumed: its transcript is missing, or the CLI reports that no such conversation exists. Any other error keeps the id and is reported (today `brain.py:239-243` drops it on any error).
- "new conversation" and "close" start a new one and delete nothing. They must match the whole utterance, not any part of a sentence (`brain.py:34-37`, `server.py:64-77`).

## 4. Commands and HUD

- Voice or typed: "list conversations", "resume the last conversation", "resume <words from the title>", "archive this conversation". More than one match: Friday reads numbered titles and asks which. While that question is open a single word such as "two" is accepted (follow-ups under two words are normally dropped, `server.py:324`).
- Sessions tab: a list with title, last used and state, with Open and Archive buttons, and an Archived filter that shows the deletion date.

## 5. Caller voice lock (new `voicelock.py`)

- Saying "Friday" while idle starts a lock from the wake clip. The first command of at least 1 s is averaged into it.
- While locked, follow-ups, talk-over and wake words are accepted only if the voice matches (cosine similarity). Starting values, to be tuned on real recordings: 0.30 against the wake clip alone, 0.50 once a command is included.
- Clips under 1 s are not rejected for voice, except another "Friday". "stop" is always obeyed.
- The lock ends when Friday returns to idle (the follow-up window closes) or on "close". The next "Friday" locks to whoever says it.
- Typed text and the Tap to talk button are not checked. A rejected clip is ignored silently and logged with its score, never its audio.
- A rejected clip does not extend the follow-up window, so background talk cannot hold the lock.
- The wake-only value lets some other voices through. The step is not done until both values are tuned on real recordings.
- Voice prints stay in memory and are never written to disk.
- Setting `voice_lock`, on by default. The HUD shows "Locked to caller".
- If the model or package is missing, Friday works as now and says so once in the log.
- Measured with computer voices: 34 ms per clip on the CPU. Wake clip against a later command: same voice 0.32 to 0.55, other voice up to 0.39. With a command included: same voice 0.62 to 0.74, other voice up to 0.49.
- Limits: two people speaking at once, a TV, or a recording can pass or block it. It is a noise filter, not a security control. It does not remove background noise from a command.

## 6. Hindi and Hinglish

- Hearing: the cached multilingual `small` model detects the language of a request, limited to English or Hindi (Urdu counts as Hindi). English is transcribed by `small.en` as now. Hindi is transcribed by `small`. The wake check stays English.
- Setting `listen_language`: "English and Hindi" (default) or "English only".
- Replies: add to the system prompt: when the user speaks Hindi or Hinglish, answer in Hindi written in Devanagari, keeping technical words in Latin letters.
- Detection covers commands, follow-ups, talk-over and yes/no clips. A clip under 1 s uses the previous request's language. Both models load at startup.
- Commands, as test strings. Stop: "ruko", "रुको", "bas", "बस", "chup", "चुप". Close: "band karo", "बंद करो". Yes: "haan", "हाँ", "हां". No: "nahi", "नहीं".
- Fix the patterns that strip Hindi (`brain.py:34`, `bargein.py:44-47,189`, `websearch.py:24-32`, `server.py:64-77`; `server.py:77` removes every Devanagari character).
- Speech: already fixed (`talk.synthesize_local`), with a Devanagari reminder added to Hindi requests (`hindi.py`).
- Pass mark: the owner says 20 Hindi and Hinglish sentences and most are understood.
- Known limit: `small` is weak at Hindi. If it is not good enough, `large-v3-turbo` (1.62 GB download) is a separate decision.

## Privacy note for the README

"Local answers are generated on this computer. History is shared, so switching to Claude sends the conversation, including Local turns, to Claude."

## Build order

| Step | Content | Depends on | Shipped |
|---|---|---|---|
| 1 | Block outside tools | none | v0.2.0 |
| 2 | `conversations.py`, sweep, import | none | v0.2.0 |
| 3 | Engines use the store | 2 | v0.2.0 |
| 4 | Commands and Sessions tab | 3 | v0.2.0 |
| 5 | Voice lock | none | v0.2.0; values not tuned |
| 6 | Hindi hearing, prompt and commands | none | v0.2.0 |

Each step has tests with fake audio, fake models and a temporary data folder. The tests cannot be run by the build session here; the owner runs `.venv\Scripts\python.exe -m pytest -q`. Each step is also checked in the test copy (`tests\hud_harness.py`).

## 7. Ask Claude from the Local engine

- Triggered only by the owner's words: "ask Claude ...", "Claude se pucho ...", "क्लॉड से पूछो ...". Gemma does not decide by itself.
- The question is the rest of the sentence, or the previous request when nothing follows. If the previous reply used web search and the request is to summarise or explain it, the search text goes with it.
- Friday shows exactly what will be sent and asks "Send this to Claude?" (Yes and No buttons, or voice or typing; it expires like the web search question). Only the shown text is sent.
- Claude (Haiku; never Opus) is called with no tools. It writes the final answer in the language of the request, Hindi in Devanagari. Friday reads it as written, labelled as Claude's, and stores it in the conversation.

Already built before this design was approved: Hinglish listening with Gemma (`hearing.py`), which replaces the Whisper routing described in section 6, and Hindi speech rules (`hindi.py`).
