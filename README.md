# Friday

Friday is a Windows voice assistant with a browser HUD, built on the Claude Agent SDK. Repository: [maxh8086/friday](https://github.com/maxh8086/friday).

![Friday HUD](docs/hud.png)
<sub>The HUD running with test data.</sub>

Based on [iTzDovit92x/jarvis](https://github.com/iTzDovit92x/jarvis) (MIT). The MIT licence and copyright notice are kept in [LICENSE](LICENSE).

## What this fork adds

- **Wake word: Friday.** Friday is an everyday word, so it can wake the assistant by accident.
- **Local hearing.** Whisper always hears you on this computer. Your voice is never sent to a cloud service.
- **Two engines for conversation.** Claude answers with Claude. Local answers with a model on Ollama on this computer, so nothing leaves the computer.
- **Model name on every reply.** Each answer shows who wrote it, for example "Friday · Claude Haiku" or "Friday · Gemma 4 E4B (local)".
- **Usage log.** Every Claude, Ollama, Whisper and Kokoro call is written to `data\usage\usage-YYYY-MM-DD.jsonl` (tokens in and out, audio seconds, timing, short error codes). No prompts, answers or keys are stored, and files older than 90 days are deleted.
- **Listening ends by itself** when you go quiet.
- **One long conversation**, kept across restarts.
- **Named background tasks** that run alongside the conversation.
- **Settings screen** for the default model, the local voice, speech speed (1.0x / 1.25x default / 1.5x) and follow-up listening (on by default: after a voice reply it listens for 8 s without the name; anything said then is taken as a request). All changes apply at once.
- **Whisper on the GPU**, with CPU fallback.
- **Status chips, a Test button**, and an amber screen when the server is down.
- **Layout:** Voice, Connection, System vitals and Study on the left; the Transcript on the right. Quick actions, the Python roadmap, AI wire and Directives are removed.
- **Web search Off** blocks searches for every turn and background task, and "research" is refused with a notice. The HUD's socket accepts only the HUD's own pages (localhost) that also carry the key from Friday's private link; other sites and programs without the key are refused.
- **PowerShell scripts**: `setup.ps1`, `run_hud.ps1` and `run_friday.ps1`.
- **Log file** at `phase1\data\friday.log`.

## How it works

Microphone -> Whisper (speech to text) -> Claude or Ollama (the brain) -> Kokoro (voice).

Friday opens the browser HUD for you with a private link. You can use the browser HUD or the terminal version.

## How the brains are split

Conversation runs on a local model in Ollama by default (Local is the default engine). Claude (through the Claude Agent SDK, using your Claude Code login) is chosen in the Connection panel or Settings. Claude runs on Haiku, and Sonnet only when you pick it; Opus is never used.

Background system tasks and code changes run on Claude. Research runs on two local models in Ollama.

## What's new in this version

### Wake word

While the HUD is idle, the assistant listens in short clips and starts listening when it hears its wake name. The wake name is always Friday. It is an everyday word and may wake it by accident. "Hey Friday" also works. It uses the Whisper model that is already loaded, so there is no extra model and no voice check. Anyone who says the name will wake it. It listens all the time, also while the assistant is speaking: saying the name then stops the speech and listens (headphones work best). To turn it off, set `ENABLED = False` in `phase1\wake.py`.

Limitation: words said in the same breath after the wake name are not captured as a command. Say the command after the assistant starts listening.

### Claude, Local and the default model

The Connection panel has a **Claude | Local** choice. Claude answers with Claude. Local answers with the Ollama model you pick next to it, and no cloud call is made for that answer. The choice is kept across restarts.

Settings has a **Default model** list: Claude (Haiku, Sonnet) and Ollama (local), taken from the chat models Ollama has installed. The pill, the footer and the Connection panel always show the engine and model in use. If Ollama is not running, the list says so.

Test checks the microphone, Kokoro, Whisper, Claude and Ollama, and reports each in one line. It does not send a request to Claude or to a model.

### Sessions and Usage tabs

- **Sessions:** live view of the Claude conversation, the local conversation, each background task, the research task and the local ears and voice, as a constellation with the same figures in a table.
- **Usage:** calls, tokens and recent calls for today, 7, 30 or 90 days. Wake-word checks are counted apart; their words are never kept.

### Whisper on the GPU

Whisper uses the GPU when it can (CUDA through ctranslate2). If the GPU is missing or fails on its first run, it falls back to the CPU. The device is shown in the Whisper status chip. Set `FRIDAY_DEVICE=cpu` to always use the CPU.

### One long conversation

Friday keeps one Claude conversation open. The MCP servers and hooks start once, not once per question. The conversation is saved to `phase1\data\claude_session.json` and resumes when Friday restarts.

Say "close the conversation" (or "new conversation") to end it. The next question then starts fresh. Switching between Haiku and Sonnet keeps the same conversation.

### Named background tasks

Say "run a background task: <what to do>", or "run a background task called alpha: <what to do>". Up to three run at once, each as its own Agent SDK query. When one finishes, Friday says so out loud, and the full answer appears in the transcript.

Background tasks are HUD-only. The terminal version does not run them. They can only use the tools your Claude Code settings already allow.

## Background research

Say "research <topic>", "research on <topic>", "research this: <topic>", or "research this" (the previous request). Friday answers at once, researches in the background, then speaks the answer and lists the sources in the transcript. The result line names the two models used. A local model (Ollama) searches, and a second one checks the draft. The topic is sent to several search engines (through ddgs), and the pages are fetched from this computer. Only public web pages are read.

## Setup

1. Use Windows, with Python 3.10+ on your PATH. Setup installs Python 3.12 for the speech libraries via uv.
2. Install Claude Code and sign in. Run `claude` once and log in.
3. Needed for the Local engine (the default) and research: install Ollama and pull a chat model, for example `ollama pull hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M`. Without Ollama, pick Claude in the Connection panel.
4. In `phase1\`, run `setup.ps1` once (right-click it and choose "Run with PowerShell", or run it from a PowerShell window; if Windows blocks it, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once).
5. Run `phase1\run_hud.ps1` for the HUD, or `phase1\run_friday.ps1` for the terminal version (same way as setup).

The first run downloads roughly 800 MB of speech models.

### Start at sign-in

To start Friday when you sign in to Windows, run the installer once from a Windows PowerShell window in `phase1`:

```
powershell -NoProfile -File .\install_logon_task.ps1
```

It registers a Scheduled Task named "Friday at logon" for your account. It starts 20 seconds after you sign in, runs in the background with no window, and keeps running on battery. Stop it with `powershell -NoProfile -File .\stop_friday.ps1`. The HUD opens in Google Chrome, and Friday greets you once with the time of day (good morning until 11:59, good afternoon until 16:59, then good evening), then asks in Hindi how you would like to proceed the day ahead. You can answer without saying "Friday". If you had an older `.cmd` file in the Startup folder that starts `run_hud.ps1`, the installer removes it after the task is registered, so Friday does not start twice, and prints what it removed.

The installer also registers "Friday on unlock". When you unlock or wake the computer, Friday greets you again (at most once in 10 minutes), starting first if it is not running. After `stop_friday.ps1` it stays stopped until you sign in or start it yourself.

To remove both tasks, run the same script with `-Remove`:

```
powershell -NoProfile -File .\install_logon_task.ps1 -Remove
```

## Privacy and secrets

No API keys, tokens or passwords are stored in this repository or by the app. Your vault, logs, saved conversation id and session files live in `phase1\data\` and `phase1\session\`, which are git-ignored. Optional personal details go in `phase1\about_me.txt`, also git-ignored. Do not paste keys into files you commit.

## Tests

```
cd phase1
.venv\Scripts\python.exe -m pytest
```

## Licence

MIT. See [LICENSE](LICENSE).
