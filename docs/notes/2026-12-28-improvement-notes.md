# Friday: what could be done better

**State of each item** (Checked against the code on 31 December 2026):

| Items | State |
|---|---|
| 1 | v0.2.12 |
| 2 | v0.2.17 for chat; background tasks still load your settings |
| 3 | v0.2.16 |
| 4 | open for `/` (plan item 1.6); `/next` uses system fonts |
| 5 | v0.2.19 |
| 6 | v0.2.20, v0.2.21 |
| 7 | no measurement recorded |
| 8 | v0.2.9 |
| 9 | v0.2.10, v0.2.11 |
| 10 | scorer in v0.2.18; no result recorded (plan item 0.6) |
| 11 | false wakes counted since v0.2.9; a wake-word model is plan item 5.6 |
| 12, 15 | open (plan item 5.7) |
| 13 | v0.2.29 to v0.2.32 |
| 14 | open (plan item 5.10) |
| 16, 17 | v0.2.15 |
| 18 to 22 | v0.2.14 (some names in the code still say `ollama`) |
| 23, 24 | v0.2.13 |
| 25 | open (plan item 5.8) |
| 26 | tray v0.2.26; still Windows only |


**Out of date (kept for history).** Most of this was built later, with other version numbers. For current state and order see [the master plan](../PLAN.md).

Date: 2026-12-28. Base: `main` (`55b5235`, v0.2.2). Notes only, nothing has been fixed.

**Basis:** **Checked** = read in the code or repository today. **Reported** = from the comparison session, not rechecked. **Idea** = a suggestion, not a fault.
**Size:** S (small), M (medium), L (large). Sizes are estimates.

## Security and privacy

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 1 | `/ws` accepts a connection with no `Origin` header and asks for no token (`server.py:1924`). A new client is sent the open command question with its id, and `command_answer` is accepted from any client. So a local program could start a background task and approve its own command. | Require the `Origin` header and a per-run token. | Checked (by reading, not tried) | S |
| 2 | Chat and background turns load your user, project and local Claude settings (`brain.py:51`, `:318`), so your global `CLAUDE.md` rules can reach Friday. The tool hook still blocks tools outside Friday's list. | Use `setting_sources=[]`, as the one-off question already does (`brain.py:457`). `test_brain.py:136` expects `user` today, so confirm why before changing it. | Checked | S |
| 3 | `data\log.jsonl` keeps request and reply text with no expiry. | Expire it, like conversations and the usage log. | Reported in the v0.2.3 design note | S |
| 4 | The HUD loads Google Fonts (`hud/index.html:7`). | Ship the fonts with the HUD. | Checked | S |

The risk in item 1 is limited: the server listens on 127.0.0.1 only, and a program already running as you can usually run commands anyway. It matters for sandboxed programs or other accounts on the PC.

## Speed

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 5 | Listening waits for 5 s of quiet (`SILENCE_SECONDS`). The code calls this your choice. | Make it a setting, or end sooner when the sentence is complete. | Checked | S / M |
| 6 | The whole reply is produced before speaking starts (`local_chat.py` uses `stream: False`; Claude partial messages are not requested). | Speak each sentence as it arrives. | Checked. Already named as the batch after v0.2.5 | L |
| 7 | A typical Claude chat turn used about 60,000 input tokens, cached included. Item 2 is the likely cause, not confirmed. | Measure before and after item 2. | Reported | S |
| 8 | Timings are not recorded well enough to measure delay. | Turn log. | Planned: v0.2.3 | - |
| 9 | No sound when listening starts or stops; words said in one breath with "Friday" are lost. | Sounds and one-breath commands. | Planned: v0.2.4, v0.2.5 | - |

Latency figures from the comparison session (27–28 December logs): hearing 0.6 s median, replies 1.1 s (Haiku) and 3.1 s (local Gemma). Its 7–9 s to first sound is an estimate.

## Hearing

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 10 | No figures show that Gemma beats Whisper on Hinglish. | Record a small set of your own clips and score both. | Reported | M |
| 11 | "Friday" is an everyday word and can wake it by accident. | Count false wakes from the turn log, then consider a dedicated wake-word model. | Idea | M |
| 12 | Gemma uses about 5 GB of graphics memory, and a large research model can push it out. | Offer a smaller research model by default on 8 GB cards. | Reported by the project's own README | M |

## Features

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 13 | No email, calendar or other connectors. | Add one read-only connector first. | Idea | L |
| 14 | Claude runs in Friday's own session folder (`server.py:229`), so background tasks edit there, not in your projects. | Let a task name an approved folder. Item 1 should be fixed first. | Checked | M |
| 15 | The Local engine's only tool is web search. | Add read-only file search. | Idea | L |

## Setup and documents

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 16 | llama-server, `models.ini` and the model files are not in the repo. | Add a sample `models.ini` and name the files to download. | Checked | M |
| 17 | 4 of 12 packages in `requirements.txt` are pinned, and `pytest` is installed with the app. | Lock versions; move test packages to their own file. | Checked | S |
| 18 | README says "Whisper always hears you"; by default Gemma hears requests. | Correct it. | Reported | S |
| 19 | README says the conversation is saved to `claude_session.json`; it is now in `data\conversations\`. | Correct it. | Checked | S |
| 20 | README says background tasks use only what your Claude settings allow; the code gives them a fixed set with file edits and shell commands. | Correct it. | Checked (`brain.py:44`) | S |
| 21 | "Nothing leaves the computer" for Local needs limits: web search, research, background tasks and fonts go online. | State the limits. | Checked | S |
| 22 | `phase1/README.md` and parts of `server.py` still say Ollama. | Rename to llama-server. | Checked | S / M |

## Code and repository

| # | Observation | Better | Basis | Size |
|---|---|---|---|---|
| 23 | No CI. The tests run only by hand. | Run `pytest` on each pull request. | Checked | S |
| 24 | No git tags for released versions. | Tag each release on its merge commit. | Checked (local repo) | S |
| 25 | `server.py` is 2,086 lines and `hud/index.html` 1,696. | Split by job, a piece at a time. | Checked size; the advice is an idea | L |
| 26 | Windows only, and the screen is a browser tab. | A tray app, later. | Idea | L |

## Suggested order

1. Item 1 (security).
2. Items 2 and 7 (settings and tokens).
3. Items 18–21 (README) and 23 (CI).
4. Let v0.2.3 to v0.2.5 land, then item 6 (streaming) and item 5.

The v0.2.3 to v0.2.5 plan (branch `feat/v0.2.3-turn-log`, in its own worktree) edits `server.py`, so other `server.py` fixes need to be coordinated with it.

Not checked: GitHub branch protection, and whether chat turns can read files outside their folder.
