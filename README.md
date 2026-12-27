# Jarvis

Jarvis is a Windows voice assistant with a browser HUD, built on the Claude Agent SDK.

Based on [iTzDovit92x/jarvis](https://github.com/iTzDovit92x/jarvis) (MIT). The MIT licence and copyright notice are kept in [LICENSE](LICENSE).

![Jarvis HUD](docs/hud.png)
<sub>The HUD with demo data. The orb changes colour and motion with Jarvis's state.</sub>

![Orb states](docs/orb-states.png)
<sub>Idle, listening, thinking, speaking. The orb swells with your voice and ripples while Jarvis talks.</sub>

## How it works

Microphone -> Whisper (speech to text) -> Claude Agent SDK (the brain) -> Kokoro (voice).

You can use the browser HUD at http://localhost:8765 or the terminal version.

## Built on the Claude Agent SDK

Jarvis uses the `claude-agent-sdk` Python package. Claude is the brain. In `phase1\brain.py`, one `ClaudeSDKClient` stays connected to Claude Code's engine through `claude-agent-sdk`. The SDK uses your existing Claude Code login, so no keys are stored in this repo.

Whisper handles hearing and Kokoro handles speaking. Claude does the thinking and calls tools.

## What's new in this version

### Wake word

While the HUD is idle, Jarvis listens in short clips and starts listening when it hears the single word "Jarvis". "Hey Jarvis" also works. It uses the Whisper model that is already loaded, so there is no extra model and no voice check. Anyone who says the word will wake it. To turn it off, set `ENABLED = False` in `phase1\wake.py`.

Limitation: words said in the same breath after "Jarvis" are not captured as a command. Say the command after Jarvis starts listening.

### One long conversation

Jarvis keeps one Claude conversation open. The MCP servers and hooks start once, not once per question. The conversation is saved to `phase1\data\claude_session.json` and resumes when Jarvis restarts.

Say "close the conversation" (or "new conversation") to end it. The next question then starts fresh. Switching between Haiku and Sonnet keeps the same conversation.

### Named background tasks

Say "run a background task: <what to do>", or "run a background task called alpha: <what to do>". Up to three run at once, each as its own Agent SDK query. When one finishes, Jarvis says so out loud, and the full answer appears in the transcript.

Background tasks are HUD-only. The terminal version does not run them. They can only use the tools your Claude Code settings already allow.

## Setup

1. Use Windows, with Python 3.10+ on your PATH. Setup installs Python 3.12 for the speech libraries via uv.
2. Install Claude Code and sign in. Run `claude` once and log in.
3. In `phase1\`, double-click `setup.bat` once.
4. Double-click `phase1\run_hud.bat` for the HUD, or `phase1\run_jarvis.bat` for the terminal version.

The first run downloads roughly 800 MB of speech models.

## Privacy and secrets

No API keys, tokens or passwords are stored in this repository. Your vault, logs, saved conversation id and session files live in `phase1\data\` and `phase1\session\`, which are git-ignored. Optional personal details go in `phase1\about_me.txt`, also git-ignored. Do not paste keys into files you commit.

## Tests

```
cd phase1
.venv\Scripts\python.exe -m pytest
```

## Licence

MIT. See [LICENSE](LICENSE).
