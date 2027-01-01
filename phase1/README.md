# Friday - Phase 1: Talk to it

Push-to-talk voice chat: microphone -> Whisper -> Claude Code (Haiku) or llama-server on this computer -> Kokoro voice.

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

## Tray icon and hotkey

While the HUD server runs, Friday has a tray icon (`tray.py`). Right-click it for **Talk** (also **Ctrl+Space**, the same as the HUD's Talk button), **Stop**, **Open Friday** and **Quit**. Double-click opens the HUD. Quit stops the server and leaves Friday off until you start it again. While Friday runs, other programs no longer get Ctrl+Space (code-editor autocomplete and input-language switching often use it). To use another key, set `"hotkey"` in `data\preferences.json`, for example `"ctrl+alt+f"`: ctrl, alt, shift or win, then space, a letter, a digit or f1 to f24. It is read at start. If another program already holds the key, the icon still works and the hotkey is left off. To turn the tray and the hotkey off, set `"tray": false` in `data\preferences.json`; `--no-tray` does the same for one run.

## Google calendar and mail

Friday can read today's calendar and mail, and change mail when you press a button on the HUD. Nothing is sent. "Delete" means Trash, never a permanent delete.

- The mail table (from "check my mail", "clean up my mail", or the Mail pop-up) has filters (Today, All, Unread, LinkedIn, Promotions and social, search), a tick box and an action per row (Trash, Archive, Mark read, Mark unread, Remind me), and "all in this filter", which asks for the count first. Starred, important, replied, bills and LinkedIn comment or request mail are left alone by "all". So is mail about money due, a renewal, an account, a ticket, support, an order, a course or a job reply, whether by "all", a bulk button, or a cleanup rule; the offers from the same sender still move.
- **Cleanup rules** (Settings "Clean up mail by my rules", off by default). A rule moves only the mail of its own category: promotions or social, each with its own Trash or Archive, after a 7-day preview. Its panel ("show my mail rules", or the Mail pop-up) shows senders and subjects, so it opens only for the owner: private items unlocked, your own voice saying the request, or Windows Hello. A voice pass lasts 5 minutes and does not unlock private items. Stop refuses one category of one sender.
- Voice never changes mail. "Clean up my mail" and "delete my mail" open the table; "undo today's cleanup" offers the Undo button.
- Undo puts back the last change, or today's changes, as they were. Friday keeps an encrypted list of its own changes for 45 days, so an undo touches only what Friday did.
- "Daily summary", or the first greeting of the day, says today's event and mail counts and what Friday moved or archived. Settings can turn off the greeting part.
- The greeting says your name. It comes from "What should I call you?" in Settings; with nothing saved it is your Windows first name (never your login name). Clear the box to use the Windows name again.
- **The first look.** After you connect Google, or say or type "look at my mail again", Friday reads your last 30 days of mail once and shows what it learned on a screen: senders in groups, a tick box each, and Trash, Archive and Tag buttons. Nothing changes until you press a button and Confirm. **Save my choices** keeps what you ticked; **Not now** saves nothing.
- The first look reads your tag names and can add your own tags when you confirm. It never creates, renames or deletes a tag. Only your choices are kept; last month's mail is held in memory for the screen.
- Google asks you to approve changing mail (`gmail.modify`). If you signed in before v0.2.32, mail stays read-only until you press **Connect Google** again.

1. Create the client at https://console.cloud.google.com/auth/overview/personal. Choose a Desktop app and download the JSON in that dialog. Google shows the secret only once.
2. In that project, enable the **Gmail API**, the **Google Calendar API** and the **Google Sheets API**.
3. Save the downloaded file as `phase1\data\google_client.json`, restart Friday, and press **Connect Google** in Settings.

If Personal mode is not offered: set the audience to External, **publish the app** (do not leave it in Testing, or the sign-in expires every 7 days), create a Desktop client, and at sign-in continue past "Google hasn't verified this app".

Google asks you to approve reading your calendar, reading and changing your mail (labels and Trash only: Friday has no code that sends or deletes mail), and using the files Friday itself makes in Drive (the quote sheet and the portfolio backup).

**Reminders on your calendar (v0.2.41).** Google also asks you to allow `calendar.app.created`. With it, Friday copies each reminder (not timers) to a secondary calendar named **Friday** in your Google Calendar, so every PC signed in to the same account says it, and your phone's calendar app can notify too. Only that Friday calendar can be written: Friday cannot change your other calendars. If you signed in before v0.2.41, press **Connect Google** once more to allow it; until then nothing is copied. Announcing a reminder keeps its event, so other PCs still say it; cancelling a reminder deletes its event. Timers stay on this computer. `data\reminders.json` stays the working list, so reminders still ring offline, and changes made offline are sent when Google can be reached again. Nothing is sent to a model.

**Your to-do list on your calendar.** Each open task on your list is also an all-day event in the Friday calendar, on its day. Say "add call the bank tomorrow to my list" (also "today", "day after tomorrow" or "on Friday", at the end); with no day it is today. Ticking a task off deletes its event, and deleting the event on your phone ticks the task off. An all-day event you add to the Friday calendar joins your list; its words are not included in what a model is told about your open tasks. A chat turn that names a task or reminder made on Google stays on screen and with the local model, and is not sent to Claude or ChatGPT as earlier chat. Tasks naming a medicine, and the two starter examples, are not sent. Your open tasks are sent at the first sync.

What you can say: "what's on my calendar", "check my mail", "show my LinkedIn mail", "clean up my mail", "undo today's cleanup", "daily summary". With mail on the screen: "read the second one", "tell me more", "next one", "archive it" (v0.2.63).

The sign-in happens on Google's page in the browser, where a passkey (Windows Hello) works. Friday never sees it. Friday stores only the client and the sign-in, both encrypted for this Windows user (`data\google_client.bin` and `data\google_token.bin`). What it reads is shown on the HUD and is never sent to a model or saved in the logs.

To learn your habits, Friday keeps each mail's sender and subject (never the text) in `data\memory.db`, subjects for 90 days, with counts of what you did with it: read, Trash, archive, restore and replied. That file is not encrypted. It checks a minute after it starts, at most once a day after that, and after a mail request. Say "forget about <sender>" to remove what was counted. Gmail does not say when a change was made, so a bulk change (such as "mark all as read") is only left out when Friday can tell it was one.

## Personal or work computer

- The first time Friday opens its window, it asks: **My personal computer** or **A work computer**. The choice is saved once, and Friday does not ask again.
- Until you choose, Friday treats the computer as a work computer. That is the safe default.
- **Personal:** Claude, ChatGPT and Google are on, as before.
- **Work, or not chosen yet:** Claude (chat, "ask Claude", background tasks), ChatGPT (chat, sign-in) and Google (calendar, mail, sign-in, summary) are off. The local model, memory, reminders, research and web search stay on. Claude Code is not needed.
- Outlook is not connected yet.
- Signing in to ChatGPT on an office computer is not supported yet.
- To change the choice, close Friday and remove the `"profile"` line from `data\preferences.json`. Then open Friday again and choose.
- Ask your company before installing Friday on a work computer.
## ChatGPT (the third engine)

Choose **ChatGPT** under Connection, or in the Default model list. Open Settings and press **Sign in with ChatGPT**.
A page opens in your browser and signs you in with your ChatGPT plan. Friday never sees your password.

- **Chat only.** ChatGPT gets the earlier chat of the conversation. It never gets your mail, calendar or private facts.
  Codex's commands, files, browser and plugins are switched off, and every request Codex makes to Friday is declined.
- **No web search** with ChatGPT.
- **Plan limits apply.** Your ChatGPT plan's allowance is shared with your other Codex use. When it runs out, Friday
  says it couldn't answer just now.
- Codex keeps its own settings folder, `data\chatgpt_home`, and uses an empty working folder, `data\chatgpt_work`.
- The bundled Codex takes about 555 MB of disk space.
- After you update the `openai-codex` package, run `.venv\Scripts\python.exe chatgpt_lockcheck.py` by hand. It must
  print PASS before you use ChatGPT.


## Web search

Settings > Web search: Ask me first (default), Search automatically, or Off.
- Ask first: Friday asks "Should I search the web for ...?" with Yes and No. Nothing is sent until you say yes.
- Automatic: Friday searches when a question needs recent facts. Sources are listed under the reply, never spoken.
- Claude uses WebSearch only; Local uses one web_search tool, 2 pages per search, at most 2 searches.
- Search words go to several engines through ddgs (DuckDuckGo, Brave, Yahoo, Mojeek, Startpage, Wikipedia, Grokipedia); pages are fetched from this computer. Only the search count is logged.
- Off blocks web search for every turn and background task, whatever your Claude settings allow. WebFetch is never used by Friday.
- In Ask first, a declined question logs only "Asked before searching the web.", never the search words.

## Tools Friday may use

- Chat turns: Read, Grep and Glob, plus WebSearch when web search is on. Nothing else; no MCP servers, messaging or scheduling.
- Background tasks: Read, Grep, Glob, Edit, Write and Bash, and no web tools.
- A hook checks every tool call, so a settings allow rule cannot add a tool.

## Conversation history (conversations.py)

- One file per conversation in `data\conversations`. A conversation unused for 3 days is archived, and an archived one is deleted 7 days later. The current conversation is never removed.
- The first request becomes the title. Opening an archived conversation makes it active again.
- The Local engine cannot change anything. Asked to delete, reset, edit, send or create something, it is told to say it cannot, and for tasks to say 'tick off' and the name or use the boxes on the screen. "Add a task ..." and "tick off ..." still work: the app does those itself.
- Asking about earlier chat (Local engine only): "what did we talk about this morning" or "maine kal kya pucha tha" puts the saved chat, with local times, into the Local prompt, filtered by day, part of the day, a time ("around 1 pm") or an hour range ("between 2 and 3"). A question that names a day or time is answered from that record alone. When nothing was saved for that time, Friday is told to say so.
- Claude and Local both read and write this store. Claude resumes its saved session and is sent the turns the Local engine made since (once, as an "earlier in this conversation" block, at most 20 exchanges). On the first start the old Claude session and `local_history.json` are imported once.
- The sweep runs at startup and hourly. It deletes a Claude transcript only when no other conversation file records that session, and a transcript already gone counts as deleted. Imported turns take their time from `data\log.jsonl` when the words match; otherwise no time is shown.
- Commands, by voice or typed: **list conversations** (then say a number), **resume the last conversation**, **resume <words from a title>** (asks which one if several match), **archive this conversation**. The Transcript shows the current conversation, with the time of each turn; its **New** button and the Sessions tab's Conversations list switch and archive them.
- Background tasks get no pre-approved tools: edits run inside the task folder only, under the data folder they are refused, and shell commands are refused until the owner approves them.

## Caller voice lock (voicelock.py)

- Saying "Friday" while idle locks Friday to that voice until the conversation ends (the follow-up window closes, the reply has no follow-up, or "close"). Follow-ups, talk-over and wake words from another voice are ignored.
- Uses the speaker model `models\speaker\wespeaker_en_voxceleb_CAM++.onnx` through `sherpa-onnx`; `setup.ps1` downloads it and checks its SHA-256. Without the model or package, Friday works as before and logs one warning.
- Voice prints stay in memory and are never written to disk. Typed text and the Tap to talk button are not checked. Setting `voice_lock` turns it off. The HUD's Reset voice lock button releases the print; the next "Friday" locks to that voice (the setting stays on).
- Talk-over: while a reply is in progress (pauses included), "stop" or the name is acted on, from any voice. An unnamed request talked over the reply stops it and Friday listens, keeping the words already said (the reply's own echo is removed from them); with the voice lock on, only the locked voice can do this. Yes/no or a list number without the name is ignored, and so is a follow-up with no name that repeats the reply's last words.
- It is a noise filter, not a security control: two people talking at once, a TV or a recording can pass or block it.

## Owner's voice (speakers.py)

Friday can learn the owner's voice: say "enrol my voice" (or press Enrol my voice in Settings) and repeat the five
sentences. Windows Hello confirms it is you first.

- `phase1\data\voice_owner.bin`: the averaged voice print only, protected with Windows DPAPI. No audio is kept.
- `phase1\data\voice_scores.csv`: time, kind (request, owner or other) and score only. No vectors, no audio.
- To delete: Settings, Delete my voice (Windows Hello), or stop Friday and delete both files. Deleting the print
  does not touch the score log.

## Ask Claude from Local (askclaude.py)

- With the Local engine, say "ask Claude ...", "Claude se pucho ..." or "क्लॉड से पूछो ..." and the rest of the sentence is the question. With nothing after it, the previous request is used. A summary or explanation of the last Local answer that used web search also sends that search text.
- Friday shows exactly what will be sent and asks "Send this to Claude?" with Yes and No. Nothing is sent until you say yes. The question expires after 30 seconds, like the web search question.
- Claude (Haiku, never Opus) answers with no tools and without the saved Claude session. The reply is read as written, labelled Claude, and stored in the conversation.
- Privacy: Local answers are generated on this computer. History is shared, so switching to Claude sends the conversation, including Local turns, to Claude.

## Background research

Say "research <topic>", "research on <topic>", "research this: <topic>", or "research this" (the previous request). With Web search Off, research is refused with a spoken notice. A sentence that reads as a statement ("research methods are hard") is not a command. Friday answers at once, researches in the background, then speaks the answer and lists the sources in the transcript. The result line names the two models used. A local model (llama-server) searches, and a second one checks the draft. The topic is sent to several search engines through ddgs (DuckDuckGo, Brave, Yahoo, Mojeek, Startpage, Wikipedia, Grokipedia), and the pages are fetched from this computer. Only public web pages are read. Models are set in `data\preferences.json` (`research_search_model`, `research_refine_model`).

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
the HUD in your browser with a private link (`http://localhost:8765/#key=...`, made new each run). Typing `http://localhost:8765` alone works only in a browser that has already opened that link during this run.

- Tap the **Tap to talk** button (or press **Space**), speak. Listening ends by itself when you stop talking, or tap again to send right away. **Esc** cancels or stops speech.
- The Quick actions, Python roadmap, AI wire and Directives panels were removed. The transcript fills the right column; Voice, Connection, System vitals and Study are on the left.
- **Haiku / Sonnet** at the top switches the Claude model.
- **Local hearing:** everything is heard on this computer: Whisper (small.en) for the wake word and English, Gemma for Hinglish.
- **Hinglish listening:** with Voice > Listen in set to "English and Hindi" (the default), your speech is transcribed by Gemma (the default local model, through llama-server) on this computer. It uses about 5 GB of graphics memory. llama-server unloads Gemma 10 minutes after its last use, so Friday loads it again whenever a listen starts (Talk, the wake word, a follow-up) and after a failed request; the load runs while you are speaking. Silence is skipped first by the voice-activity check, so Gemma only hears speech. Hindi is written in Devanagari and English in Latin letters.
- **Another large model swaps Gemma out.** Friday keeps Gemma loaded only between uses. Choosing a different large Local model (for example Qwen3.5 9B), or running research, which refines with Qwen, can make llama-server evict Gemma, because 8 GB of graphics memory cannot hold both. Gemma is loaded again at the next listen, which may evict the other model, and that model loads again on its next use. Each swap is slower; a clip that arrives before Gemma has reloaded falls back to small.en.
- If Gemma cannot hear a request (llama-server is down, the model is missing, the reply is too slow, empty or not a transcript), Friday logs one warning per distinct failure and hears that request with the English Whisper model (small.en). The wake word always uses small.en.
- Hindi speech is spoken with Hindi phonemes (misaki's Hindi rules, Apache-2.0), so Devanagari text is read as Hindi.
- A Hindi request said in the same breath as "Friday" is handled with the name dropped from the text; the English result is kept if nothing is left.
- Hindi words work for stop (ruko, रुको, bas, बस, chup, चुप), close (band karo, बंद करो) and yes/no (haan, हाँ, हां / nahi, नहीं).
- "English only" turns Hinglish off: only the English model is used, and Gemma is not called for hearing.
- **Claude | Local** (Connection panel) picks who answers. Claude answers with Claude. Local answers with the llama-server model chosen next to it, on this computer, with no cloud call. Cloud models (a `-cloud` tag, or a remote host reported by the server) are not offered as Local. The choice is kept across restarts. The pill shows the engine and model in use; Offline means the server is not reachable.
- **Every reply shows its model**, for example "Friday · Claude Haiku", "Friday · instant" or "Friday · Gemma 4 E4B (local)".
- **Default model** (Settings): Claude (Haiku, Sonnet) or a llama-server model. It applies at once and is kept across restarts. If llama-server is not running, the list says so.
- **Usage log:** every Claude, llama-server, Whisper and Kokoro call goes to `data\usage\usage-YYYY-MM-DD.jsonl` (tokens, audio seconds, errors; no text or keys). Files older than 90 days are deleted.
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

Open `hud/next.html?demo` straight in a browser to see it with sample data, no server needed. `/` and `/next` serve `hud/next.html`; `/classic` serves the old `hud/index.html` (it loads nothing from the web).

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

Run the tests: `.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`, then `.venv\Scripts\python.exe -m pytest`

## Memory (kb_commands.py, kb_store.py)

Friday keeps facts you tell it in `data\memory.db`. A fact is your own sentence, stored as you said it. Saving needs the local model running (llama-server), because the model turns the sentence into one fact.

**Search by meaning.** A question can find a fact in other words ("who is coaching me on machine learning?" finds "Ravi is helping me with SVM"). It needs the embedding model file `embeddinggemma-300M-Q8_0.gguf` in `phase1\data\models\`. Friday starts a llama-server for it on this computer's processor, on port 11435, and never uses the graphics card for it. Without the model or the server, word search works as before. The sqlite-vec package (in requirements.txt) is needed too.

| Say | Hindi or Hinglish |
| --- | --- |
| "Remember that Ravi helps with the SVM project" | "याद रखो कि रवि SVM पर काम करता है" / "yaad rakho ki Ravi ..." |
| "Forget that about Ravi" (Friday asks yes or no first) | "Ravi के बारे में भूल जाओ" / "Ravi ke baare mein bhool jao" |
| "What do you know about Ravi?" | "Ravi के बारे में क्या पता है" / "Ravi ke baare mein kya pata hai" |
| "How do you know that?" (right after a fact) | "यह तुम्हें कैसे पता" / "tumhe kaise pata" |
| "That's wrong, Priya is helping me with SVM" (right after a fact, the whole sentence) | "गलत है, प्रिया SVM में मेरी मदद कर रही है" / "galat hai, Priya SVM mein meri help kar rahi hai" |

"Remember to ..." is a task or a reminder, not a memory. Forgetting removes the fact; the chat transcript still shows the words.

**Price alerts.** Say "watch Reliance" or set a sell target. While Friday and the PC run, she checks every 5 minutes in market hours, says only that there is a private notification, and tells you after a yes ("short" and "silent" also work; "price alerts" tells what is waiting). Prices come from Google Finance, or from Zerodha after "use zerodha" and a daily "login zerodha". She never places an order or creates an alert in a broker account.

**Save from the recent talk.** Say "save what we found" or just "remember that" after a web answer or something you said. The local model picks the item by its number, Friday reads the exact words back with the source, and saves only after you say yes. "Friday private" saves it as private; "no" saves nothing. Passwords, PINs and ID numbers are refused and never sent to a model or written to a log. Mail, calendar and portfolio turns are never offered. Confidential things (health, money, phone, address, date of birth) ask for private or not confidential first.

## End-to-end voice tests (tests/e2e)

- Voice round trip with real Kokoro and Whisper (needs models): `set FRIDAY_E2E=1` and `set FRIDAY_MODELS=<models folder>`, then `.venv\Scripts\python.exe -m pytest tests\e2e -q -s`.
- Hinglish score on your own clips: put `NAME.wav` and `NAME.txt` in `tests\e2e\clips\`, then `.venv\Scripts\python.exe tests\e2e\score_hinglish.py`.
- First-audio benchmark (needs llama-server running): `.venv\Scripts\python.exe tests\e2e\bench_first_audio.py`.
