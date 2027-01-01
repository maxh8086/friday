# Friday

Friday is a Windows voice assistant with a browser HUD, built on the Claude Agent SDK. Repository: [maxh8086/friday](https://github.com/maxh8086/friday).

![Friday HUD](docs/hud.png)

**Plan and status:** [docs/PLAN.md](docs/PLAN.md), everything built and planned, in order.
<sub>The HUD running with test data.</sub>

Based on [iTzDovit92x/jarvis](https://github.com/iTzDovit92x/jarvis) (MIT). The MIT licence and copyright notice are kept in [LICENSE](LICENSE).

## What this fork adds

- **Wake word: Friday.** Friday is an everyday word, so it can wake the assistant by accident.
- **Local hearing.** By default Gemma (through llama-server) hears your requests on this computer; Whisper does the wake-word check and is the fallback. Your voice is never sent to a cloud service.
- **Two engines for conversation.** Claude answers with Claude. Local answers with a model served by llama-server on this computer, so ordinary conversation stays on this computer. Web search, research and background tasks go online, and the HUD loads Google Fonts.
- **Model name on every reply.** Each answer shows who wrote it, for example "Friday · Claude Haiku" or "Friday · Gemma 4 E4B (local)".
- **Usage log.** Every Claude, llama-server, Whisper and Kokoro call is written to `data\usage\usage-YYYY-MM-DD.jsonl` (tokens in and out, audio seconds, timing, short error codes). No prompts, answers or keys are stored, and files older than 90 days are deleted.
- **Listening ends by itself** when you go quiet.
- **One long conversation**, kept across restarts.
- **Named background tasks** that run alongside the conversation.
- **Settings screen** for the default model, the local voice, speech speed (1.0x / 1.25x default / 1.5x) and follow-up listening (on by default: after a voice reply it listens for 8 s without the name; anything said then is taken as a request), and **End my turn after quiet of** (1.5, 2, 3 or 5 s; 2 s by default) for how long silence must last, once you have spoken, before your turn ends, also in a follow-up. **Speak while the reply is written** (on by default; Local and Claude) speaks each sentence as the model writes it (with Claude only when web search is Search automatically or Off, and never for a Hindi or Hinglish request); turn it off to hear the whole reply once it is complete. All changes apply at once.
- **Tray icon and hotkey.** Ctrl+Space is the Talk button from any program; the tray icon has Talk, Stop, Open Friday and Quit (details in `phase1\README.md`).
- **Whisper on the GPU**, with CPU fallback.
- **Status chips, a Test button**, and an amber screen when the server is down.
- **Layout:** Voice, Connection, System vitals and Study on the left; the Transcript on the right. Quick actions, the Python roadmap, AI wire and Directives are removed.
- **Web search Off** blocks searches for every turn and background task, and "research" is refused with a notice. The HUD's socket accepts only the HUD's own pages (localhost) that also carry the key from Friday's private link; other sites and programs without the key are refused.
- **PowerShell scripts**: `setup.ps1`, `run_hud.ps1` and `run_friday.ps1`.
- **Log file** at `phase1\data\friday.log`.

## How it works

Microphone -> Gemma or Whisper (speech to text) -> Claude or llama-server (the brain) -> Kokoro (voice).

Friday opens the browser HUD for you with a private link. You can use the browser HUD or the terminal version.

## How the brains are split

Conversation runs on a local model served by llama-server by default (Local is the default engine). Claude (through the Claude Agent SDK, using your Claude Code login) is chosen in the Connection panel or Settings. Claude runs on Haiku, and Sonnet only when you pick it; Opus is never used.

Background system tasks and code changes run on Claude. Research runs on two local models in llama-server.

## Architecture (current)

How the pieces fit as of v0.2.2 (`main`). Diagrams are Mermaid and render on GitHub. Local models run in `llama-server` on this computer; the only AI cloud calls are to Claude, through the Claude Agent SDK; web search and research also fetch public web pages.

### Components and processes

```mermaid
flowchart LR
  subgraph PC["This computer"]
    HUD["Browser HUD<br/>hud/next.html<br/>http://localhost:8765"]
    SRV["server.py<br/>FastAPI + Friday class<br/>one turn at a time"]
    MIC["Microphone<br/>sounddevice"]
    WAKE["wake.py<br/>wake word, small.en Whisper"]
    HEAR["hearing.py<br/>Gemma clips, small.en fallback"]
    VL["voicelock.py + bargein.py<br/>speaker check, talk-over"]
    ROUTER["router.py<br/>Tier 1: instant vault answers"]
    LOCAL["local_chat.py + websearch.py<br/>Local engine"]
    RES["research.py<br/>background thread"]
    LLAMA["llama.py<br/>OpenAI-style /v1 client"]
    RS["llama-server<br/>127.0.0.1:11434<br/>models.ini presets"]
    VOICE["Kokoro voice<br/>talk.py, hindi.py, normalizer.py"]
    STORE[("data/<br/>conversations, preferences,<br/>usage, log, vault")]
  end
  CLAUDE["Claude<br/>brain.py via Claude Agent SDK<br/>Haiku or Sonnet (never Opus)"]
  SPK["Speakers"]

  MIC --> WAKE
  MIC --> HEAR
  MIC --> VL
  HUD <-->|"WebSocket /ws"| SRV
  WAKE --> SRV
  HEAR --> SRV
  SRV --> ROUTER
  SRV -->|"engine = claude"| CLAUDE
  SRV -->|"engine = local"| LOCAL
  SRV --> RES
  LOCAL --> LLAMA
  RES --> LLAMA
  HEAR --> LLAMA
  LLAMA -->|"HTTP"| RS
  SRV --> VOICE --> SPK
  SRV --> STORE
  LOCAL --> STORE
  CLAUDE --> STORE
```

| Process or service | Where | Notes |
| --- | --- | --- |
| `server.py` | Python, started by `run_hud.ps1` or the sign-in task | Serves the HUD on port 8765. Only localhost origins may open its socket. |
| HUD | Browser tab (Chrome is preferred) | Sends typed text, button taps and settings; shows state, transcript and panels. |
| `llama-server` | Started outside this repo (`AI\start_llama_server.bat`), port 11434 | Router mode: one preset per model in `AI\models.ini`. Loads a model on first use and unloads it after idle time. |
| Claude | Cloud, through the Claude Agent SDK and the user's Claude Code login | Runs Claude's own tools only (see the tools section). No Claude call is made by the Local engine. |
| Task Scheduler | "Friday at logon" and "Friday on unlock" | Installed by `install_logon_task.ps1`; `stop_friday.ps1` stops it until the next sign-in. |

### One voice turn

```mermaid
sequenceDiagram
  autonumber
  participant U as You
  participant H as HUD
  participant S as server.py
  participant R as router.py
  participant M as Claude or llama-server
  participant V as Kokoro

  U->>H: say "Friday, ..." (or type, or Tap to talk)
  H->>S: text or audio result over WebSocket
  S->>S: strip the name, stop any open follow-up window
  S->>R: route(text)
  alt instant answer (vault, time, tasks, study log)
    R-->>S: reply, no model used
  else model answer
    S->>M: question + "where things stand" context
    opt model wants web search and setting is Ask first
      M-->>S: search wanted (query)
      S->>H: "Should I search the web for ...?" Yes / No, 30 s
      U->>H: Yes
      S->>M: search results, then the answer
    end
    M-->>S: reply
  end
  S->>H: transcript line with the model that answered
  S->>V: speak sentence by sentence
  V-->>U: spoken reply (talk-over can cut it)
  S->>H: state idle; follow-up window opens after a voice reply
```

### Listening states

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Listening: "Friday" heard, Talk button or Space
  Listening --> Working: 2 s of quiet after your words (a setting), Tap to send, or typed text
  Listening --> Idle: nothing heard for 8 s, or 120 s limit
  Working --> Speaking: reply ready
  Speaking --> Listening: "Friday" or a talk-over captured
  Speaking --> Idle: reply finished, no follow-up
  Speaking --> FollowUp: voice reply and follow-up is on
  FollowUp --> Working: words heard, then the same quiet (no name needed)
  FollowUp --> Idle: nothing said for 8 s, or the 20 s window ends
```

### How a request is answered

1. **Tier 1, `router.py`.** Instant rules answer from the vault with no model. A new rule is a small function in `RULES`.
2. **Commands** handled before any model: conversation commands (list, resume, archive, close), background tasks, research, numbered choices, and the "yes or no" answer to a search question.
3. **Tier 2, the saved engine.** `Claude` goes to `brain.py`; `Local` goes to `local_chat.py`, which calls `llama-server` and can run one `web_search` tool (at most 2 searches, 2 pages each).
4. **Web search** has three settings: Ask first (default, nothing is sent until you say yes), Search automatically, or Off (blocks searches in every turn and background task).
5. **Speech.** Sentences are normalised (`normalizer.py`, `pronunciations.json`), Hindi text uses Hindi phonemes (`hindi.py`), then Kokoro speaks them. The transcript keeps the text as written.

### Background research

```mermaid
flowchart LR
  T["say: research + topic<br/>Friday answers at once"] --> Q["Search model<br/>Gemma by default<br/>web_search, up to 3 rounds"]
  Q --> P["Read the top 3 public pages<br/>3,500 characters each"]
  P --> F["Refine model<br/>Qwen3.5 9B by default<br/>checks and tightens the draft"]
  F --> A["Spoken answer + sources<br/>in the transcript"]
```

Research runs one at a time in its own thread, with a six-minute limit. Only public http(s) pages are fetched; web text is treated as data, never as instructions.

### Models

| Job | Model (llama-server preset) | Used by |
| --- | --- | --- |
| Local conversation, web search tool | `gemma-4-e4b-friday` (Gemma 4 E4B, with the audio projector) | `local_chat.py` |
| Hinglish hearing | the same Gemma preset, sent audio clips (8 s limit) | `hearing.py` |
| Research search | Gemma by default (`research_search_model`) | `research.py` |
| Research refine | Qwen3.5 9B by default (`research_refine_model`) | `research.py` |
| Claude conversation | Haiku by default, Sonnet when chosen | `brain.py` |
| Wake word and English fallback | Whisper `small.en` on the GPU, CPU fallback | `wake.py`, `talk.py` |
| Voice | Kokoro (`hf_alpha`, `hf_beta`, `bm_george`) | `talk.py` |
| Caller voice check | sherpa-onnx speaker model (`models\speaker`) | `voicelock.py` |

A large model can evict Gemma from GPU memory; the next listen reloads it, and a clip that arrives too early falls back to small.en.

### Where data lives

| Path (under `phase1\`) | Holds | Kept |
| --- | --- | --- |
| `data\conversations\` | one file per conversation (Claude and Local turns) | archived after 3 days unused, deleted 7 days after archiving |
| `data\claude_session.json` | the old Claude session id, read once by the first-start import | legacy; no longer written |
| `data\medicines.bin` | medicines per person and whether each dose was taken (**encrypted** for your Windows user) | 90 days for records |
| `data\preferences.json` | settings: engine, models, voice, web search, follow-up | forever; never holds a key |
| `data\usage\usage-YYYY-MM-DD.jsonl` | calls, tokens, audio seconds, error codes (no text, no keys) | 90 days |
| `data\log.jsonl`, `data\friday.log` | request log for the panels; the run log | kept |
| `data\vault\` | directives, study log, roadmap, jobs, daily notes (markdown) | yours to edit |
| `data\memory.db` | things and facts you told Friday; mail senders and subjects, and counts of what you did with mail (no mail text) | until you say forget; subjects 90 days; **not encrypted** |
| `data\models\embeddinggemma-300M-Q8_0.gguf` | optional embedding model for search by meaning (see `phase1/README.md`) | yours; not in git; without it word search only |

Only the search count is logged for web search; search words and research topics are not written to disk. Voice prints live in memory only.

### Google (calendar and mail)

Friday reads your calendar and mail, and changes mail only when you press a button or say yes to a spoken question. Delete means Trash. Mail text is never sent to Claude or ChatGPT. When you ask to have one person's mail explained, such as "explain Meera Kulkarni's mail" or "मीरा कुलकर्णी का ईमेल समझाओ", Friday reads that one mail (its plain text, or the visible text of the formatted version when the plain one is only a stub; at most 8,000 characters, never attachments, and links are left out) and the local model on this PC explains it in at most four sentences, or up to six points for a newsletter. Nothing from that text is saved, and a sign-in code or password mail is shown on the screen only. The local model on this PC may also read the sender and subject of mail that the fixed rules cannot sort into a group. Say a group name, such as "let's check banking mails first", to see one group of today's mail, or "skip these" to leave it as it is. While mail is on the screen, "read the second one", "the one about the electricity bill", "tell me more", "next one" and "archive it" refer to that mail (for 3 minutes; the action asks yes or no first). To learn your habits, Friday keeps each mail's sender and subject (never the text) on this computer, subjects for 90 days. It also keeps an encrypted list of what it changed, so it can undo, and the reminders you add.

A question about your mail or calendar that is not one of the fixed commands, such as "anything from the bank?" or "am I busy at 4?", gets "I last checked your mail 40 minutes ago. Shall I check now?" with Yes and No. Nothing is read until you say yes, and no model is asked.

Friday counts what you do with mail (read, trash, archive, restore, replied) by sender and category, and those counts go into `data\memory.db`. That file is not encrypted. Say "forget about <sender>" to remove a sender, its mails and the counts about it; Friday asks yes or no first.

### Portfolio quotes

Ask "market ka kya status hai?" or "BEL ka kya haal hai?" and Friday reads the price with the time it was quoted. Prices come from a Google Sheet that Friday creates in your Drive; the sheet holds only company symbols and Google's price formulas. Friday downloads the NSE equity and ETF lists to match names to symbols, and NSE sees this computer's address. A company Friday has not seen before is confirmed with yes or no first. Only the local model answers these turns, and they are stored private. Needs Google connected. Prices can lag by up to about 11 minutes; older quotes in market hours are reported as unavailable. Holdings, CDSL mail, alerts and news are not built yet, and BSE-only companies are unavailable.

### Notes and known gaps

- **Limits that keep turns finishing:** Claude answers in 180 s, a background task in 900 s; Local answers in 180 s; the local model gets at most `ROUNDS + 3` calls per question; research has a six-minute cap.
- **Background tasks** get Read, Grep, Glob, Edit, Write and Bash. A hook refuses writes under `data\` and asks the owner before each shell command. Chat turns get Read, Grep, Glob and WebSearch only, and no MCP servers.
- **Talk-over and voice lock are noise filters, not security.** They do not identify who is speaking reliably and do not protect against a recording.
- **Not in the repo:** `llama-server`, its `models.ini`, and the GGUF files live in `Downloads\Projects\AI`. Friday assumes they are running at `LLAMA_SERVER_URL` (default `http://127.0.0.1:11434`).

## Workflow

Each step of a voice turn sits where it does for one of three reasons: cheap checks run before expensive ones; decisions that must not wait for a model are made before the model; and anything that leaves the computer, or that you can hear, comes last and only after you have allowed it. The order below is the order in `server.py` (`handle()`, `wake_loop()`) and the listening code.

| # | Step (component) | Why it sits here |
| --- | --- | --- |
| 1 | **Wake word** (`wake.py`, small.en) | Runs all the time while idle, so it uses the smallest model that already loads. Nothing is transcribed until the name is heard. |
| 2 | **Find speech** (voice-activity check in `hearing.py`, `wake.SPEECH_RMS`) | Silence is removed before any transcription. Gemma never gets silence to invent text from, and the wake listener does not wake on noise. |
| 3 | **Voice lock check** (`voicelock.py`) | Before a clip is acted on, so follow-ups, talk-over and wake words from a different voice are dropped. Skipped when the lock is off. |
| 4 | **Transcribe** (Gemma via `llama-server`, 8 s limit; small.en fallback) | Routing needs text. Gemma is used because it measured better on Hinglish. The 8 s limit and the fallback keep a reply coming when Gemma is slow, unloaded or down. |
| 5 | **Clean the text** (strip "Friday", Hindi stop and yes/no words) | Done before routing, so "Friday, what time is it" routes the same as "what time is it". |
| 6 | **Urgent words first** (`websearch.route_answer`) | "stop", and a yes or no to an open search question, are checked before the busy refusal. Friday must stop talking when told, even while it is still busy. |
| 7 | **Commands** (conversations, background tasks, research, numbered choices, "close the conversation") | These change state: which conversation is open, which task runs, whether research starts. They are checked before the router, and a sentence that is only a statement ("research methods are hard") is not taken as a command. |
| 8 | **Tier 1 router** (`router.py`) | Vault and time answers need no model, cost nothing and work when `llama-server` or Claude is down. Anything it does not match goes on to a model. |
| 9 | **Tier 2 engine** (`brain.py` for Claude, `local_chat.py` for Local) | One engine answers, chosen in Settings. Local never falls back to Claude, so a Local answer makes no cloud call. Claude gets the memory context. In "Ask first" mode the model may want the web, but the question is spoken first and the search runs only after a yes. |
| 10 | **Show, then log** (`say_line`, `log`, usage log) | The full text goes to the transcript before speech, so the screen is complete even if the voice is cut off. The log is written before speech for the same reason. |
| 11 | **Speak** (`normalizer.py`, `hindi.py`, Kokoro, `bargein.py`) | Speech is the slowest step and the only one you can cut, so it comes last. Sentences play as they are ready. Friday's own voice is measured as echo, so it is not taken as you talking over it. While she speaks, her voice is removed from the microphone (`speaker.py`, `echo.py`, WebRTC). |
| 12 | **Follow-up window** (`server.py`, chime) | Opens only after a voice reply, once the speaker has finished (it plays a little late) so Friday does not hear the tail of its own voice. With sounds on it chimes first: that is when it can hear you; with sounds off it waits 0.9 s. A typed reply does not open it. |
| 13 | **Idle, status to the HUD** | Stats and panels are sent just before speech. The idle state is set after the reply has been spoken or cut off, and the follow-up window opens only then. |

Why not other orders:

- **A model first would be slower and wrong for commands.** Stop, yes/no and "close the conversation" would wait for a model, and a model could answer a command as a request.
- **Speech last, not first.** The transcript and the log do not depend on audio, and talk-over needs the voice running to measure echo.
- **Routing before the model.** Vault answers are instant and free, and the model is only used for what the router does not know.

## What's new in this version

### Wake word

While the HUD is idle, the assistant listens in short clips and starts listening when it hears its wake name. The wake name is always Friday. It is an everyday word and may wake it by accident. "Hey Friday" also works. It uses the Whisper model that is already loaded, so there is no extra model and no voice check. Anyone who says the name will wake it. It listens all the time, also while the assistant is speaking: saying the name then stops the speech and listens (headphones work best). To turn it off, set `ENABLED = False` in `phase1\wake.py`.

You can say the name and the request in one breath ("Friday, what time is it"), or the name alone, then the request after the ready sound. The setting "Say the request with the name" turns one-breath requests off.

### Claude, Local and the default model

The Connection panel has a **Claude | Local** choice. Claude answers with Claude. Local answers with the llama-server model you pick next to it, and no cloud call is made for that answer. The choice is kept across restarts.

Settings has a **Default model** list: Claude (Haiku, Sonnet) and local models, taken from the chat models llama-server has loaded as presets. The pill, the footer and the Connection panel always show the engine and model in use. If llama-server is not running, the list says so.

Test checks the microphone, Kokoro, Whisper, Claude and llama-server, and reports each in one line. It does not send a request to Claude or to a model.

### Sessions and Usage tabs

- **Sessions:** live view of the Claude conversation, the local conversation, each background task, the research task and the local ears and voice, as a constellation with the same figures in a table.
- **Usage:** calls, tokens and recent calls for today, 7, 30 or 90 days. Wake-word checks are counted apart; their words are never kept.

### Whisper on the GPU

Whisper uses the GPU when it can (CUDA through ctranslate2). If the GPU is missing or fails on its first run, it falls back to the CPU. The device is shown in the Whisper status chip. Set `FRIDAY_DEVICE=cpu` to always use the CPU.

### One long conversation

Friday keeps one Claude conversation open. The MCP servers and hooks start once, not once per question. Its turns are saved in `phase1\data\conversations\` (one file per conversation), and the open conversation resumes when Friday restarts.

Say "close the conversation" (or "new conversation") to end it. The next question then starts fresh. Switching between Haiku and Sonnet keeps the same conversation.

### Private items

Say "unlock private items" (or type it) to open private items after a Windows Hello check; they stay open for 5 minutes, then close again, and a Windows lock closes them at once. "Lock private items" closes them early. Private items are the lines Friday saves when it changes mail (sender and action, never the subject or text), saved facts from mail and calendar, and replies made with either. While closed, a private line shows as "Private item (locked)" in the Transcript and the Local model gets none of them; Claude and ChatGPT never get them. Asking what Friday knows about someone, or to forget or correct a private fact, asks for Hello; ordinary chat never does.

### Learning from your Chrome searches

Off until you turn it on in Settings, where you also pick the Chrome profile. Friday then reads a copy of that profile's history on this computer (search words, page titles, site names and times, from the moment you turned it on) and deletes the copy. Only the model on this computer reads it: never Claude, ChatGPT or web search. After a topic turns up 3 times on 2 days, Friday saves "you have been looking into it" as a private item, then asks whether you know it (or, if you choose, saves her guess). A reply that uses such a topic cannot search the web; asking her to search leaves the topics out. Banking, health, sex and sign-in pages are skipped by word lists, which can miss things, and you can list more sites to skip. The word lists that skip sensitive pages are best effort. Say "what have you learned from browsing", "pause browsing learning" or "forget what you learned from browsing".

Say "mute yourself" (or "go on mute", "mute karo", "apna mic band karo", or the Hindi forms) to mute Friday: she says one short line, then the Mute button shows muted. Only the Mute button unmutes her; there is no voice or typed unmute.

Say "wait", "ruko", "sorry" or "stop" over a reply to pause Friday: she stops at once and says nothing while you talk. If you then say nothing for 3 seconds, she carries on from where she stopped; say "continue" to carry on at once. Any other words are a new request, and the paused reply is dropped. "Bas", "chup" and "bye" still end the conversation.

This is a gate in Friday, not a lock on the data: nothing is encrypted, so another program under your Windows account can read the saved files. The live mail and calendar panels are not behind it. To try the check by itself, run `python -m winhello` from `phase1`.

### Named background tasks

Say "run a background task: <what to do>", or "run a background task called alpha: <what to do>". Up to three run at once, each as its own Agent SDK query. When one finishes, Friday says so out loud, and the full answer appears in the transcript.

Background tasks are HUD-only. The terminal version does not run them. They get a fixed set of tools (`brain.BACKGROUND_TOOLS`: Read, Grep, Glob, Edit, Write and Bash), not the tools your Claude Code settings allow. Each shell command needs your yes, and writes under `data\` are refused.

### Reminders and timers

Say or type, for example:

- "remind me to call the bank in 20 minutes", "in 2 hours remind me to stretch", "in an hour and a half", "in half an hour"
- "remind me to join the call at 5 pm", "at 17:30", "at noon", "at midnight", "tomorrow at 9 am"
- "set a timer for 10 minutes", "set a 10 minute timer"
- Hindi and Hinglish, after a while only: "10 मिनट बाद chai याद दिलाना", "आधे घंटे बाद", "10 minute baad chai yaad dilana"
- "what are my reminders", "cancel the reminder to call the bank", "cancel the timer", "cancel all reminders"
- Other wordings of mail, calendar, the daily summary, the reminder list and new reminders (English, Hindi, Hinglish): the local model
  picks the action when no fixed phrase matches. "Understand other wordings" in Settings turns it off.

Friday reads back each new reminder and asks yes or no; it keeps the reminder only after yes. A time with no am or pm is the next time the clock shows it. A reminder request the fixed wordings cannot read may go to the local model, which reads its words and time. When it cannot be understood, Friday says so and gives these forms. When a reminder is due, Friday shows it, plays the ready sound if sounds are on, and says it, once. More than two minutes late, it says "You missed a reminder at 3 pm: ..." instead. Reminders are kept in `data\reminders.json` by the HUD only; the terminal version says "Reminders work in the HUD."

### Medicines

Friday keeps each person's medicines, asks whether each dose was taken, and records the answer. She reminds and records only: she never advises on a dose or a medicine. Say or type, in English, Hinglish or Hindi (Devanagari gets Hindi replies, Hinglish gets Hinglish, English gets English; names are kept as typed):

- **Add by voice or typing.** "add medicine", "set a medicine reminder", "meri dawai yaad rakho", or "remind me to take BP medicine at 9 am" (a clock time, or none) start a short dialog: the name ("Please tell me the name of the medicine and what you take it for."), the reason ("What is it for? Say skip to leave it out."), the time, the follow-up choice, what Friday says aloud (the name, the reason, your own words such as "dopahar wali dawai", or the time of day when you say skip), then a read-back for yes or no. To change a label, add the medicine again. A one-off ("in 20 minutes", "tomorrow") stays an ordinary reminder, and so does "remind me to buy medicine". A full sentence such as "add medicine BP ki goli for Papa for BP at 9 am" or "Papa ki dawai, vitamin D BP ke liye, subah 9 baje" needs no questions for the parts it has.
- **Times.** An exact time is used as said ("9 am", "9.30 pm"). An approximate part of the day is asked with its meal: morning (before or after breakfast: 8 am or 9 am), afternoon (lunch: 1 pm or 2 pm), evening (evening tea: 5 pm or 6 pm), night (dinner: 8 pm or 9 pm). "after breakfast" said directly is not asked again. Friday reads the time back and asks you to confirm it ("I'll remind at 9 am. Is that right, or tell me another time?"). Several parts are asked one after another. A count such as "morning 1" or "1-0-1" is kept and shown as you said it; Friday never asks for it or suggests it.
- **Follow-up.** "Shall I follow up after each reminder, or only if you miss it?" "each" (also the answer for an unclear reply) asks at the time, one hour and two hours later, and marks the dose missed at three hours. "only if you miss it" reminds at the time ("Papa, subah wali dawai ka time ho gaya."), asks "subah wali dawai le li?" once at two hours if nothing was recorded, and marks it missed at three hours. "le li" and "skip" are accepted at any time after the time.
- **At three hours with nothing recorded**, a missed dose is asked once: "Papa, subah wali dawai kitne baje li?". A time ("9:30", "10 baje") records the dose taken at that time, "abhi li" records it taken now, "nahi li" or "not taken" keeps it missed, "skip" skips it. Two minutes without an answer leaves it missed. The owner is told about a missed dose only after "not taken" or no answer, and not at all when a time was given; if nobody could be asked by the end of the day, the news says "I couldn't ask."
- **Stop and records.** "stop medicine BP ki goli for Papa", "Papa ki dawaiyan", "Papa ki dawai ka record", "did Papa take the medicine", "meri dawai ka record" (names and times only). The records show the reason and the follow-up choice.
- **Records need Windows Hello.** Every records request ("list medicines", "medicine records", "Papa ki dawai ka record", "my records") asks for it. "my records" are the owner's; "medicine records" is everyone's.
- **When asked:** "haan", "le li", "baad mein", "skip", with a name if you like ("Papa, haan").
- **Every question waits 60 seconds** for the next sentence; "cancel" or "no" drops it, and a sentence that is another command or a question is handled as usual.

At a medicine's time Friday asks by the label you chose when adding it: the time of day by default ("Papa, subah wali dawai le li?"; subah, dopahar, shaam or raat), the reason ("Papa, BP ki dawai le li?"), the medicine name ("Papa, Telma le li?"), or your own words ("Papa, safed goli le li?"). Several medicines asked together name each label once, and a time of day covers the rest. The missed-dose news to you uses the same label. She asks only while someone is at the computer (keyboard, mouse or a request in the last five minutes), and only while this PC is on and Friday is running: for anything important, set a phone alarm too.

Records are the owner's only: an elder has no access by name. Each elder is told once, when added, that their records are kept here and the owner can see them. Everything stays on this PC in `data\medicines.bin`, encrypted for your Windows user: medicine sentences use fixed wordings, reach no model, and are not logged, written to the daily note or stored in the conversation. A plain one-off reminder that names a medicine is not copied to Google Calendar; a reminder that names a medicine with a clock time (or none) is a registration, not a reminder. The terminal version says "Medicines work in the HUD."

## Background research

```mermaid
flowchart LR
  T["say: research + topic<br/>Friday answers at once"] --> Q["Search model<br/>Gemma by default<br/>web_search, up to 3 rounds"]
  Q --> P["Read the top 3 public pages<br/>3,500 characters each"]
  P --> F["Refine model<br/>Qwen3.5 9B by default<br/>checks and tightens the draft"]
  F --> A["Spoken answer + sources<br/>in the transcript"]
```

Research runs one at a time in its own thread, with a six-minute limit. Only public http(s) pages are fetched; web text is treated as data, never as instructions.

### Models

| Job | Model (llama-server preset) | Used by |
| --- | --- | --- |
| Local conversation, web search tool | `gemma-4-e4b-friday` (Gemma 4 E4B, with the audio projector) | `local_chat.py` |
| Hinglish hearing | the same Gemma preset, sent audio clips (8 s limit) | `hearing.py` |
| Research search | Gemma by default (`research_search_model`) | `research.py` |
| Research refine | Qwen3.5 9B by default (`research_refine_model`) | `research.py` |
| Claude conversation | Haiku by default, Sonnet when chosen | `brain.py` |
| Wake word and English fallback | Whisper `small.en` on the GPU, CPU fallback | `wake.py`, `talk.py` |
| Voice | Kokoro (`hf_alpha`, `hf_beta`, `bm_george`) | `talk.py` |
| Caller voice check | sherpa-onnx speaker model (`models\speaker`) | `voicelock.py` |

A large model can evict Gemma from GPU memory; the next listen reloads it, and a clip that arrives too early falls back to small.en.

### Where data lives

| Path (under `phase1\`) | Holds | Kept |
| --- | --- | --- |
| `data\conversations\` | one file per conversation (Claude and Local turns) | archived after 3 days unused, deleted 7 days after archiving |
| `data\claude_session.json` | the old Claude session id, read once by the first-start import | legacy; no longer written |
| `data\medicines.bin` | medicines per person and whether each dose was taken (**encrypted** for your Windows user) | 90 days for records |
| `data\preferences.json` | settings: engine, models, voice, web search, follow-up | forever; never holds a key |
| `data\usage\usage-YYYY-MM-DD.jsonl` | calls, tokens, audio seconds, error codes (no text, no keys) | 90 days |
| `data\log.jsonl`, `data\friday.log` | request log for the panels; the run log | kept |
| `data\vault\` | directives, study log, roadmap, jobs, daily notes (markdown) | yours to edit |
| `data\memory.db` | things and facts you told Friday; mail senders and subjects, and counts of what you did with mail (no mail text) | until you say forget; subjects 90 days; **not encrypted** |
| `data\models\embeddinggemma-300M-Q8_0.gguf` | optional embedding model for search by meaning (see `phase1/README.md`) | yours; not in git; without it word search only |

Only the search count is logged for web search; search words and research topics are not written to disk. Voice prints live in memory only.

### Google (calendar and mail)

Friday reads your calendar and mail, and changes mail only when you press a button, say yes to a spoken question, or through a mail rule while "Clean up mail by my rules" is on. Delete means Trash. Mail text is never sent to Claude or ChatGPT. When you ask to have one person's mail explained, such as "explain Meera Kulkarni's mail" or "मीरा कुलकर्णी का ईमेल समझाओ", Friday reads that one mail (its plain text, or the visible text of the formatted version when the plain one is only a stub; at most 8,000 characters, never attachments, and links are left out) and the local model on this PC explains it in at most four sentences, or up to six points for a newsletter. Nothing from that text is saved, and a sign-in code or password mail is shown on the screen only. The local model on this PC may also read the sender and subject of mail that the fixed rules cannot sort into a group. Say a group name, such as "let's check banking mails first", to see one group of today's mail, or "skip these" to leave it as it is. While mail is on the screen, "read the second one", "the one about the electricity bill", "tell me more", "next one" and "archive it" refer to that mail (for 3 minutes; the action asks yes or no first). To learn your habits, Friday keeps each mail's sender and subject (never the text) on this computer, subjects for 90 days. It also keeps an encrypted list of what it changed, so it can undo, and the reminders you add.

Friday counts what you do with mail (read, trash, archive, restore, replied) by sender and category, and those counts go into `data\memory.db`. That file is not encrypted. Say "forget about <sender>" to remove a sender, its mails and the counts about it; Friday asks yes or no first.

When you nearly always delete or archive one sender's promotions or social mail, Friday asks whether to clean it up. A yes starts a 7-day preview, shown by "show my mail rules". Mail moves only while Settings "Clean up mail by my rules" is on (off by default). Restore a mail a rule moved and the rule pauses.

The same can be done by voice (English, Hindi or Hinglish). With the first look open: "save my mail choices", "trash their mail now" or "archive their mail now" (or "these mails"). At any time: "turn mail cleanup on" or "off", and "undo last action" or "undo today's cleanup". Moving, undoing and switching cleanup on ask yes or no first; switching it on also asks for Windows Hello.

Ask "what did I do this week?", "my habits for the last 30 days" or "पिछले 30 दिन की आदतें बताओ" for a summary of your mail, meetings and the people and projects you asked about (7, 30, 90, 180 or 365 days). It needs the private-items unlock and goes to no model.

### Portfolio quotes

Ask "market ka kya status hai?" or "BEL ka kya haal hai?" and Friday reads the price with the time it was quoted. Prices come from a Google Sheet that Friday creates in your Drive; the sheet holds only company symbols and Google's price formulas. Friday downloads the NSE equity and ETF lists to match names to symbols, and NSE sees this computer's address. A company Friday has not seen before is confirmed with yes or no first. Only the local model answers these turns, and they are stored private. Needs Google connected. Prices can lag by up to about 11 minutes; older quotes in market hours are reported as unavailable. News is not built yet, and BSE-only companies are unavailable. Say "import demat mails" to follow the companies named in CDSL's transaction mail of the last year: Friday asks your permission first, reads those mails with program code only, and asks "watchlist or portfolio?" for each new company.

### Notes and known gaps

- **Limits that keep turns finishing:** Claude answers in 180 s, a background task in 900 s; Local answers in 180 s; the local model gets at most `ROUNDS + 3` calls per question; research has a six-minute cap.
- **Background tasks** get Read, Grep, Glob, Edit, Write and Bash. A hook refuses writes under `data\` and asks the owner before each shell command. Chat turns get Read, Grep, Glob and WebSearch only, and no MCP servers.
- **Talk-over and voice lock are noise filters, not security.** They do not identify who is speaking reliably and do not protect against a recording.
- **Not in the repo:** `llama-server`, its `models.ini`, and the GGUF files live in `Downloads\Projects\AI`. Friday assumes they are running at `LLAMA_SERVER_URL` (default `http://127.0.0.1:11434`).

## Workflow

Each step of a voice turn sits where it does for one of three reasons: cheap checks run before expensive ones; decisions that must not wait for a model are made before the model; and anything that leaves the computer, or that you can hear, comes last and only after you have allowed it. The order below is the order in `server.py` (`handle()`, `wake_loop()`) and the listening code.

| # | Step (component) | Why it sits here |
| --- | --- | --- |
| 1 | **Wake word** (`wake.py`, small.en) | Runs all the time while idle, so it uses the smallest model that already loads. Nothing is transcribed until the name is heard. |
| 2 | **Find speech** (voice-activity check in `hearing.py`, `wake.SPEECH_RMS`) | Silence is removed before any transcription. Gemma never gets silence to invent text from, and the wake listener does not wake on noise. |
| 3 | **Voice lock check** (`voicelock.py`) | Before a clip is acted on, so follow-ups, talk-over and wake words from a different voice are dropped. Skipped when the lock is off. |
| 4 | **Transcribe** (Gemma via `llama-server`, 8 s limit; small.en fallback) | Routing needs text. Gemma is used because it measured better on Hinglish. The 8 s limit and the fallback keep a reply coming when Gemma is slow, unloaded or down. |
| 5 | **Clean the text** (strip "Friday", Hindi stop and yes/no words) | Done before routing, so "Friday, what time is it" routes the same as "what time is it". |
| 6 | **Urgent words first** (`websearch.route_answer`) | "stop", and a yes or no to an open search question, are checked before the busy refusal. Friday must stop talking when told, even while it is still busy. |
| 7 | **Commands** (conversations, background tasks, research, numbered choices, "close the conversation") | These change state: which conversation is open, which task runs, whether research starts. They are checked before the router, and a sentence that is only a statement ("research methods are hard") is not taken as a command. |
| 8 | **Tier 1 router** (`router.py`) | Vault and time answers need no model, cost nothing and work when `llama-server` or Claude is down. Anything it does not match goes on to a model. |
| 9 | **Tier 2 engine** (`brain.py` for Claude, `local_chat.py` for Local) | One engine answers, chosen in Settings. Local never falls back to Claude, so a Local answer makes no cloud call. Claude gets the memory context. In "Ask first" mode the model may want the web, but the question is spoken first and the search runs only after a yes. |
| 10 | **Show, then log** (`say_line`, `log`, usage log) | The full text goes to the transcript before speech, so the screen is complete even if the voice is cut off. The log is written before speech for the same reason. |
| 11 | **Speak** (`normalizer.py`, `hindi.py`, Kokoro, `bargein.py`) | Speech is the slowest step and the only one you can cut, so it comes last. Sentences play as they are ready. Friday's own voice is measured as echo, so it is not taken as you talking over it. While she speaks, her voice is removed from the microphone (`speaker.py`, `echo.py`, WebRTC). |
| 12 | **Follow-up window** (`server.py`, chime) | Opens only after a voice reply, once the speaker has finished (it plays a little late) so Friday does not hear the tail of its own voice. With sounds on it chimes first: that is when it can hear you; with sounds off it waits 0.9 s. A typed reply does not open it. |
| 13 | **Idle, status to the HUD** | Stats and panels are sent just before speech. The idle state is set after the reply has been spoken or cut off, and the follow-up window opens only then. |

Why not other orders:

- **A model first would be slower and wrong for commands.** Stop, yes/no and "close the conversation" would wait for a model, and a model could answer a command as a request.
- **Speech last, not first.** The transcript and the log do not depend on audio, and talk-over needs the voice running to measure echo.
- **Routing before the model.** Vault answers are instant and free, and the model is only used for what the router does not know.

## What's new in this version

### Wake word

While the HUD is idle, the assistant listens in short clips and starts listening when it hears its wake name. The wake name is always Friday. It is an everyday word and may wake it by accident. "Hey Friday" also works. It uses the Whisper model that is already loaded, so there is no extra model and no voice check. Anyone who says the name will wake it. It listens all the time, also while the assistant is speaking: saying the name then stops the speech and listens (headphones work best). To turn it off, set `ENABLED = False` in `phase1\wake.py`.

You can say the name and the request in one breath ("Friday, what time is it"), or the name alone, then the request after the ready sound. The setting "Say the request with the name" turns one-breath requests off.

### Claude, Local and the default model

The Connection panel has a **Claude | Local** choice. Claude answers with Claude. Local answers with the llama-server model you pick next to it, and no cloud call is made for that answer. The choice is kept across restarts.

Settings has a **Default model** list: Claude (Haiku, Sonnet) and local models, taken from the chat models llama-server has loaded as presets. The pill, the footer and the Connection panel always show the engine and model in use. If llama-server is not running, the list says so.

Test checks the microphone, Kokoro, Whisper, Claude and llama-server, and reports each in one line. It does not send a request to Claude or to a model.

### Sessions and Usage tabs

- **Sessions:** live view of the Claude conversation, the local conversation, each background task, the research task and the local ears and voice, as a constellation with the same figures in a table.
- **Usage:** calls, tokens and recent calls for today, 7, 30 or 90 days. Wake-word checks are counted apart; their words are never kept.

### Whisper on the GPU

Whisper uses the GPU when it can (CUDA through ctranslate2). If the GPU is missing or fails on its first run, it falls back to the CPU. The device is shown in the Whisper status chip. Set `FRIDAY_DEVICE=cpu` to always use the CPU.

### One long conversation

Friday keeps one Claude conversation open. The MCP servers and hooks start once, not once per question. Its turns are saved in `phase1\data\conversations\` (one file per conversation), and the open conversation resumes when Friday restarts.

Say "close the conversation" (or "new conversation") to end it. The next question then starts fresh. Switching between Haiku and Sonnet keeps the same conversation.

### Private items

Say "unlock private items" (or type it) to open private items after a Windows Hello check; they stay open for 5 minutes, then close again, and a Windows lock closes them at once. "Lock private items" closes them early. Private items are the lines Friday saves when it changes mail (sender and action, never the subject or text), saved facts from mail and calendar, and replies made with either. While closed, a private line shows as "Private item (locked)" in the Transcript and the Local model gets none of them; Claude and ChatGPT never get them. Asking what Friday knows about someone, or to forget or correct a private fact, asks for Hello; ordinary chat never does.

Say "mute yourself" (or "go on mute", "mute karo", "apna mic band karo", or the Hindi forms) to mute Friday: she says one short line, then the Mute button shows muted. Only the Mute button unmutes her; there is no voice or typed unmute.

Say "wait", "ruko", "sorry" or "stop" over a reply to pause Friday: she stops at once and says nothing while you talk. If you then say nothing for 3 seconds, she carries on from where she stopped; say "continue" to carry on at once. Any other words are a new request, and the paused reply is dropped. "Bas", "chup" and "bye" still end the conversation.

This is a gate in Friday, not a lock on the data: nothing is encrypted, so another program under your Windows account can read the saved files. The live mail and calendar panels are not behind it. To try the check by itself, run `python -m winhello` from `phase1`.

### Named background tasks

Say "run a background task: <what to do>", or "run a background task called alpha: <what to do>". Up to three run at once, each as its own Agent SDK query. When one finishes, Friday says so out loud, and the full answer appears in the transcript.

Background tasks are HUD-only. The terminal version does not run them. They get a fixed set of tools (`brain.BACKGROUND_TOOLS`: Read, Grep, Glob, Edit, Write and Bash), not the tools your Claude Code settings allow. Each shell command needs your yes, and writes under `data\` are refused.

### Reminders and timers

Say or type, for example:

- "remind me to call the bank in 20 minutes", "in 2 hours remind me to stretch", "in an hour and a half", "in half an hour"
- "remind me to join the call at 5 pm", "at 17:30", "at noon", "at midnight", "tomorrow at 9 am"
- "set a timer for 10 minutes", "set a 10 minute timer"
- Hindi and Hinglish, after a while only: "10 मिनट बाद chai याद दिलाना", "आधे घंटे बाद", "10 minute baad chai yaad dilana"
- "what are my reminders", "cancel the reminder to call the bank", "cancel the timer", "cancel all reminders"
- Other wordings of mail, calendar, the daily summary, the reminder list and new reminders (English, Hindi, Hinglish): the local model
  picks the action when no fixed phrase matches. "Understand other wordings" in Settings turns it off.

Friday reads back each new reminder and asks yes or no; it keeps the reminder only after yes. A time with no am or pm is the next time the clock shows it. A reminder request the fixed wordings cannot read may go to the local model, which reads its words and time. When it cannot be understood, Friday says so and gives these forms. When a reminder is due, Friday shows it, plays the ready sound if sounds are on, and says it, once. More than two minutes late, it says "You missed a reminder at 3 pm: ..." instead. Reminders are kept in `data\reminders.json` by the HUD only; the terminal version says "Reminders work in the HUD."

### Medicines

Friday keeps each person's medicines, asks whether each dose was taken, and records the answer. She reminds and records only: she never advises on a dose or a medicine. Say or type, in English, Hinglish or Hindi:

- "add medicine BP ki goli for Papa at 9 am", "Papa ki dawai, BP ki goli, subah 9 baje", "my medicine vitamin D at 9 am and 9 pm" (read back, saved only on yes)
- "stop medicine BP ki goli for Papa", "Papa ki BP ki goli band karo" (on yes)
- "Papa ki dawaiyan", "what medicines does Papa take", "Papa ki dawai ka record", "did Papa take the medicine", "meri dawai ka record"
- "list medicines", "medicine records", "Papa ki dawai ka record", "my records": after Windows Hello (the owner's; "medicine records" is everyone's)
- When asked: "haan", "le li", "baad mein", "skip", with a name if you like ("Papa, haan")

At the medicine's time Friday asks by the label you chose when adding it (the time of day by default), again after one and two hours, and at three hours records it as missed and tells you. She asks only while someone is at the computer (keyboard, mouse or a request in the last five minutes), and only while this PC is on and Friday is running: for anything important, set a phone alarm too.

Records are the owner's only, behind Windows Hello; each elder is told once, when added, that the owner can see their records. Everything stays on this PC: medicine sentences use fixed wordings, reach no model, and are not logged or stored in the conversation. A plain reminder that names a medicine is not copied to Google Calendar. The terminal version says "Medicines work in the HUD."

## Background research

Say "research <topic>", "research on <topic>", "research this: <topic>", or "research this" (the previous request). Friday answers at once, researches in the background, then speaks the answer and lists the sources in the transcript. The result line names the two models used. A local model (served by llama-server) searches, and a second one checks the draft. The topic is sent to several search engines (through ddgs), and the pages are fetched from this computer. Only public web pages are read.

## Setup

1. Use Windows, with Python 3.10+ on your PATH. Setup installs Python 3.12 for the speech libraries via uv.
2. Install Claude Code and sign in. Run `claude` once and log in.
3. Needed for the Local engine (the default) and research: run `llama-server` on port 11434 with the models in its `models.ini` (the Gemma preset is `gemma-4-e4b-friday`). Friday connects to `LLAMA_SERVER_URL`, which defaults to `http://127.0.0.1:11434`. The repo does not install llama-server or the model files. For its `models.ini`, start from `phase1\models.sample.ini` (replace the `C:/path/to/models/` paths). Without llama-server, pick Claude in the Connection panel.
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

## Technical implementation details

[LLD.md](LLD.md) compares proposed voice and model techniques (barge-in and full duplex, reasoning depth, KV cache type, a second small model, WebRTC with LiveKit, Gemini Live) with what Friday does today, with a recommendation for each.

## Privacy and secrets

No API keys, tokens or passwords are stored in this repository or by the app. Your vault, logs, saved conversation id and session files live in `phase1\data\` and `phase1\session\`, which are git-ignored. Optional personal details go in `phase1\about_me.txt`, also git-ignored. Do not paste keys into files you commit.

## Tests

Install the test packages once (`requirements-dev.txt` adds pytest to the runtime pins), then run:

```
cd phase1
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
```
## Licence

MIT. See [LICENSE](LICENSE).
