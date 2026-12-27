# Friday - Phase 1: Talk to it

Push-to-talk voice chat: microphone -> Whisper -> Claude Code (Haiku) or Ollama on this computer -> Kokoro voice.

## Quick way

1. Run **setup.ps1** (once): right-click it and choose "Run with PowerShell", or run it from a PowerShell window. If Windows blocks it, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
2. Run **run_friday.ps1** the same way whenever you want to talk to Friday.

## Setup by hand (same thing, if you'd rather type it)

Open PowerShell in this folder:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks the activate script, run this once first:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## Run

```powershell
.venv\Scripts\Activate.ps1
python talk.py
```

The first run downloads the voice model (about 350 MB) and Whisper (about 500 MB), so it takes a few minutes.

- Press **Enter** to talk, then **Enter** again when you're done.
- Or type a message and press Enter.
- Type **q** to quit.

## Web search

Settings > Web search: Ask me first (default), Search automatically, or Off.
- Ask first: Friday asks "Should I search the web for ...?" with Yes and No. Nothing is sent until you say yes.
- Automatic: Friday searches when a question needs recent facts. Sources are listed under the reply, never spoken.
- Claude uses WebSearch only; Local uses one web_search tool, 2 pages per search, at most 2 searches.
- Search words go to several engines through ddgs (DuckDuckGo, Brave, Yahoo, Mojeek, Startpage, Wikipedia, Grokipedia); pages are fetched from this computer. Only the search count is logged.
- Off blocks web search for every turn and background task, whatever your Claude settings allow. WebFetch is never used by Friday.
- In Ask first, a declined question logs only "Asked before searching the web.", never the search words.

## Background research

Say "research <topic>", "research on <topic>", "research this: <topic>", or "research this" (the previous request). With Web search Off, research is refused with a spoken notice. A sentence that reads as a statement ("research methods are hard") is not a command. Friday answers at once, researches in the background, then speaks the answer and lists the sources in the transcript. The result line names the two models used. A local model (Ollama) searches, and a second one checks the draft. The topic is sent to several search engines through ddgs (DuckDuckGo, Brave, Yahoo, Mojeek, Startpage, Wikipedia, Grokipedia), and the pages are fetched from this computer. Only public web pages are read. Models are set in `data\preferences.json` (`research_search_model`, `research_refine_model`).

## Pronunciations (pronunciations.json)

Friday reads its words through normalizer.py before Kokoro speaks them. To teach it how to say a name,
add an entry to `pronunciations.json` next to talk.py, for example `"kubectl": "cube control"`. Save the
file; the next sentence picks up the change, with no restart. Keys written in lower case match any case,
a key with capitals matches that exact case, and only whole words are replaced. A broken file means no
replacements, with one warning in the log. The text on screen and in the transcript is never changed.

## Things to tweak (top of talk.py)

| Setting | What it does |
| --- | --- |
| `VOICE` | `bm_george`, `bm_lewis`, `bm_daniel` or `bm_fable` |
| `WHISPER_MODEL` | `base.en` is faster; `small.en` copes better with a Scottish accent |
| `CLAUDE_MODEL` | `haiku` for quick answers, `sonnet` for smarter but slower ones (the HUD's default model overrides this) |

## Python you'll learn reading this file

- `subprocess.run` - calling another program (Claude Code) from Python
- `sounddevice.InputStream` with a callback - recording audio in the background
- `numpy` arrays - audio is just a long list of numbers
- `re` (regular expressions) - cleaning text and splitting sentences
- `pathlib.Path` - working with files and folders

## The HUD (interface)

Run **run_hud.ps1** (right-click it and choose "Run with PowerShell", or run it from a PowerShell window; if Windows blocks it, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once). It installs the extra packages the first time, starts the server and opens
http://localhost:8765 in your browser.

- Tap the **Tap to talk** button (or press **Space**), speak. Listening ends by itself when you stop talking, or tap again to send right away. **Esc** cancels or stops speech.
- The Quick actions, Python roadmap, AI wire and Directives panels were removed. The transcript fills the right column; Voice, Connection, System vitals and Study are on the left.
- **Haiku / Sonnet** at the top switches the Claude model.
- **Local hearing:** Whisper always hears you on this computer.
- **Claude | Local** (Connection panel) picks who answers. Claude answers with Claude. Local answers with the Ollama model chosen next to it, on this computer, with no cloud call. Ollama cloud models (a `-cloud` tag, or a remote host) are not offered as Local. The choice is kept across restarts. The pill shows the engine and model in use; Offline means the server is not reachable.
- **Every reply shows its model**, for example "Friday · Claude Haiku", "Friday · instant" or "Friday · Gemma 4 E4B (local)".
- **Default model** (Settings): Claude (Haiku, Sonnet) or an Ollama model. It applies at once and is kept across restarts. If Ollama is not running, the list says so.
- **Usage log:** every Claude, Ollama, Whisper and Kokoro call goes to `data\usage\usage-YYYY-MM-DD.jsonl` (tokens, audio seconds, errors; no text or keys). Files older than 90 days are deleted.
- Say **Friday** (just the word) while the HUD is idle and it starts listening. It also listens while Friday is speaking: saying the name interrupts it (headphones work best). The HUD shows what it heard for 4 seconds. The wake name is always Friday; Friday is an everyday word and may wake it by accident. It stops by itself when you go quiet, or when you tap the button. Set `wake.ENABLED = False` in wake.py to turn this off.
- **Local voice** (Settings): Indian female 1 or 2 (Kokoro `hf_alpha` / `hf_beta`, default) or British male (`bm_george`). **Autotune** (off by default, since it distorted the voice; tick it to turn on) pitch-corrects the local voice to the C major pentatonic scale. Changes apply at once. **Speech speed** (Settings) is 1.0x, 1.25x (default) or 1.5x, with the pitch kept. **Follow-up listening** (Settings, on by default) listens for 8 s after a voice reply without the name; anything said then is taken as a request, and "stop" or "thanks" ends it.
- **Tabs:** *Command* is the main screen. *Sessions* shows live conversations (Claude and local), background tasks, research and the local voice as a constellation, with the same figures in a table. *Usage* shows calls, tokens, a daily chart and recent calls for today, 7, 30 or 90 days; wake checks are counted apart and their words are never kept.
- Friday keeps one conversation going. Say **close the conversation** (or **new conversation**) to end it; the next question starts fresh. Quitting Friday keeps it, so the next start picks it up again.
- Say **run a background task: <what to do>** (or **run a background task called alpha: <what to do>**). Up to three can run at once. Friday says out loud when one finishes.

Where the panels get their numbers:

| Panel | Source |
| --- | --- |
| Requests today, Avg reply | `data/log.jsonl`, written automatically after every request |
| Study streak, study hours, applications, roadmap, directives, AI wire | The vault in `data/vault/`, updated by voice or edited by hand |

Open `hud/index.html?demo` straight in a browser to see it with sample data, no server needed.

## Phase 2: memory and instant answers

Your memory lives in `data/vault/` as plain markdown. Open that folder in Obsidian ("Open folder as vault") or edit the files in Notepad.

| File | What's in it |
| --- | --- |
| `directives.md` | Your to-do list |
| `shift.md` | This week's shift |
| `learning/study-log.md` | One line per study session |
| `learning/roadmap.md` | Python topics; tick them off as you go |
| `jobs/pipeline.md` | Jobs you've applied for |
| `wire.md` | AI wire items |
| `daily/` | One note per day with everything you asked Friday |

`router.py` holds the instant-answer rules. Each rule is a small function; add your own to the `RULES` list.

Run the tests: `.venv\Scripts\python.exe -m pytest`
