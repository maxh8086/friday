# Later phase: discussion record

30 December 2026. Discussion only: no design, no code, not reviewed. Starts after the work already in docs/PLAN.md is built. Two ideas touched here already exist in part: echo cancellation (v0.2.60) and study notes from a picture (v0.2.77). Checked against the code on 31 December 2026.

## Portability

Targets: laptops with AMD or Intel integrated graphics, no graphics card, or a Mac. Assume 8 to 16 GB memory and internet access. Features, commands and privacy rules are the same in every profile, with one difference: in Light + online, what is said goes to the cloud as text. Speech recognition (Whisper) runs on the laptop in that profile, and meeting audio stays local.

| Profile | Memory | Hears and answers | Notes |
|---|---|---|---|
| Standard | 16 GB | Gemma 4 E4B, local | |
| Light | 8 GB | Gemma 4 E2B, local | Shorter chat context. Extras off. |
| Light + online | 8 GB (if Light is too slow) | Whisper hears. Claude or ChatGPT answers. | Text goes to the cloud. Each user needs an own account. |

- A work computer in Work mode stays local.
- First start checks memory and graphics, suggests a profile, runs a short speed test, and lets the user change it.
- Order: Standard, Light, then Mac.
- Mac needs a port. Scripts, tray, saved sign-ins and settings checks are Windows-only. Needs an installer.
- Memory figures are unverified estimates.

## Meetings (online calls)

- Capture microphone and computer sound as two tracks: "you" and "others".
- Consent:
  - Ask "Have you told everyone?" before recording.
  - Give a notice to paste into the chat. It matches the settings.
  - Show an on-screen mark with Pause and Stop.
  - "Off the record" pauses capture.
- Languages: English, Hinglish, and Marathi mixed with English. Marathi is new to Friday.
- Speech models to compare on own recordings before choosing: Whisper, Gemma, SraVaani.
- Wake word is off while recording.
- Processing happens after the call.
- Notes are in English: summary, decisions, actions. Each has the original line.
- The user reviews before anything is saved.

### Meeting audio

| Mode | What is kept |
|---|---|
| B (default) | Short clips around decisions and actions |
| C (picked meetings) | Full audio |

- Clips, full C audio and transcript: kept 14 days. Deletable sooner.
- In B, full audio is kept until review ends, at most 24 hours (suggested).
- Audio is stored as encrypted files outside the database, with one key per meeting. The database holds pointers only.
- Audio is never searched and never sent to cloud engines. It opens only after an identity check.
- No voice embeddings of other participants.

### Meetings on a work computer (discussion outline)

- Target: work calls on a work laptop (AMD or Intel integrated graphics, 8 to 16 GB). Recording needs permission from the organisation and the participants.
- Work mode, fully local: no Claude, ChatGPT or Google. No network is used to capture or process.
- Capture microphone and system sound (Windows loopback). No models are loaded during the call.
- After the call, when idle or plugged in:
  - Transcribe. The speech model is to be chosen by test; Whisper can run on the processor.
  - Summarise in sections with the local Gemma (E4B on 16 GB, E2B on 8 GB).
- Review in the Friday screen.
- Audio and transcript are encrypted with Windows protection. They open only after Windows Hello. Kept 14 days.
- Notes are stored locally with scope work. They can be exported as a file to paste into OneNote by hand (no Microsoft sign-in).
- Action items become local reminders.
- To check on the work laptop: install permission, security software, memory, graphics support.

### Start, echo and batching (discussed)

- Start:
  - When another app starts using the microphone, Friday shows a pop-up with Start, Not this one, and Never for this app.
  - It never records by itself. Start still asks about consent.
  - When the app releases the microphone, Friday asks to stop.
  - Work mode has no Google calendar, so detection relies on microphone use. To be tested on Windows.
- Speaker leakage:
  - Warn when sound plays through speakers and suggest headphones.
  - Echo cancellation, using the system track as the reference.
  - Drop microphone lines that repeat the other track at the same time.
- Batching: transcript and summary both run in batches after the call. Batches are cut at pauses and can resume if stopped.
- Review stays short.

### Vocabulary for transcription (discussed)

- A vector database does not change what the speech model hears.
- A prefilled word list can help with names and terms:
  1. Pass a short list relevant to the meeting to the speech model. faster-whisper has `initial_prompt` and `hotwords`; both have a limited length. Using a Gemma prompt is untested.
  2. After transcription, match doubtful words against the full list by spelling and sound, keeping the original.
  3. Store each user correction as a wrong-to-right pair and reuse it.
- The list is seeded from existing memory (people, projects), imported documents and user-added terms. It is kept per scope.
- It helps names and jargon, not general Marathi understanding.
- Unverified until measured with and without the list.
- Mother tongue: at first start the user picks one (Hindi, Hinglish or Marathi; more than one is allowed). The matching word list is loaded. Users can add, remove and switch lists later.
- Chosen data: AI4Bharat Aksharantar (transliteration pairs, for matching Latin and Devanagari spellings). Decided by the owner on 30 December 2026.
  - Licence: CC-BY for the manual part, CC0 for the mined part. Some catalogues disagree; to be checked on the official card.
  - Allowed: CC-BY and CC0 data (owner's yes). Code and models stay MIT, Apache or BSD.
  - CC-BY needs an attribution notice.
- Excluded: share-alike and non-commercial data. So Google Dakshina (CC BY-SA 4.0) and L3Cube HingCorpus and MeCorpus (CC BY-NC-SA 4.0 as reported, non-commercial) are not used.
- No ready Hinglish word list was found.

## Lectures and study help

- For all kinds of users. Online or in a classroom (assumed).
- Capture sound. Import slides and PDFs.
- Ask permission before recording. Audio follows the meeting rule.
- Escalation to Claude or Codex may be used to fix uncertain transcript parts. Lectures only, never office meetings. Text only, not audio. It asks first, as in the escalation ladder. Corrections are marked as suggestions.
- Study help uses the user's own material:
  - notes
  - answers that point to the source
  - simple explanations in the user's language mix
  - quizzes and revision
  - maths and units checked with a real tool
  - hints before answers
  - says when something is not in the notes

### Walkthrough: one lecture

- Record with permission.
- Import slides first and seed the word list from them.
- Batch transcription after class.
- Notes by topic, with links to the slide or time.
- The student checks a short list of doubtful terms.
- Study by questions, quiz and revision.
- Validate:
  - answers match the source
  - terms are transcribed correctly
  - classroom audio is good enough at a distance

### Screen capture during online lectures (owner likes the idea)

- With permission, capture only the lecture window.
- Take a picture when the slide changes.
- Read its text on the laptop. The method is to be tested.
- Match each picture to the audio by time.
- Seed the word list from the text.
- Show the capture mark. The user can delete any picture.
- Suggested: pictures used in notes stay with the notes. Other pictures follow the 14-day rule.
- In a classroom there is no screen, so import slides or photos instead.
- Owner decision: screen capture may also be used in meetings. Content follows the same taxonomy. This replaces "lectures only".
- In meetings, captured pictures are encrypted, kept 14 days, and never sent to cloud engines.
- Text read from the pictures is classified like transcript lines:
  - confidential text never enters notes or search
  - secrets are removed from the text
  - a picture with a secret is offered for deletion
  - unsure means confidential
- Embeddings cannot rebuild a picture, and Friday has no image generator. So Friday stores instead:
  - the extracted text
  - tables
  - a structured description of diagrams (for example Mermaid)
- From that stored description Friday draws its own version. The drawing is marked as a redrawing and is checked against the original while the original still exists.
- Image embeddings for search would need an extra model. Not decided.

## Classification

- Use the owner's taxonomy: scope work, personal, shared. Work and personal never mix.
- One sensitivity scale, merged with the mail design: secret, confidential, private, internal, public.
- Confidential is shown at review. It is never written to notes or search. It stays only in the encrypted 14-day transcript and audio.
- Secrets are removed from the transcript. A spoken secret stays in audio until expiry or deletion, so review offers delete.
- Unsure means confidential.
- Learning may make Friday more careful by itself. Becoming less careful needs a yes.
- New record types and meeting kinds need a yes.

## Retention (editable in settings)

| Item | Kept for | Notes |
|---|---|---|
| Lecture notes | 3 years | Review |
| Domain knowledge | 5 years | Review |
| Decisions, constraints, scope changes | 2 years, or 90 days after replaced | Archived |
| Open actions | Until done + 30 days | Overdue stay flagged |
| Meeting notes | 14 days, up to 60 | Open actions can be kept |
| Personal scratch | 60 days (30 to 90) | |
| Transcripts and recordings | 14 days | |

- Real use (in an accepted answer) restarts the period for lecture and domain knowledge only. It never restarts it for recordings or transcripts.
- Items can be pinned.

### Review reminders

- Reminders: first Monday, next Monday, then the weekend ending that second week.
- One list.
- A reminder not seen does not count.

### No answer

- No answer: archive.
- Friday cannot answer from archived items.
- The notice says so. It gives the deletion date and how to restore (by voice or in Settings).
- "Don't show again" is offered after one month of use or 21 notices, whichever comes first.
- Archive lasts 1 year (adjustable), then permanent deletion.
- Restoring starts a new period.

## Self-improvement

- Friday changes how it handles conversation by itself, then tells the user.
- Changes are recorded, undoable, reversed if failures rise, and bounded.
- Changes to mail, files or other outside things ask first.
- Safety and privacy limits ask first.
- It never edits its own code or learns from its own replies, except keeping its answer to a web search.

## Knowledge graph (draft template)

- Keep the existing SQLite thing and link tables and the ontology. No graph database.
- Each item holds one piece of information in plain words, with its quote and source. Links are loose pointers to related items. They are for reference only.
- Template for one item:

```yaml
item:
  text: "one plain sentence Friday may say"
  quote: "the exact words from the source"
  source:
    kind: said|meeting|lecture|document|mail|calendar|web  # see Rules
    ref: "where to find it: page address, document name or meeting id"
  date: YYYY-MM-DD
  type: Person|Organisation|Project|Topic|Task|Preference|Correction|Event|Meeting|Lecture|Decision|Risk|Question|Concept|Document
  labels:
    claim_status: verified_fact|spoken_claim|assumption|tentative|cross-checked|superseded|disputed  # cross-checked is proposed
    status: suggested|confirmed|refused
    scope: work|personal|shared
    sensitivity: internal|private|public  # confidential and secret are never stored
  valid_from, ended_at, last_used, use_count, pinned
related:  # reference only, never stated as fact, no confirmation needed
  - link: works_on  # one allowed link, or "note"
    hint: "optional name of the related item, e.g. a person or project"
```

### Types

| Kind | Names |
|---|---|
| Existing | Person, Organisation, Project, Topic, Task, Preference, Correction, Event |
| Proposed new | Meeting, Lecture, Decision, Risk, Question, Concept, Document |

### Links

| Kind | Names |
|---|---|
| Existing | works_on, helps_with, member_of, likes, dislikes, about, attends, corrects (speaker design adds relative_of) |
| Proposed new | decided_in, assigned_to, depends_on, conflicts_with, supersedes, explained_in, prerequisite_of, part_of |

### Rules

- Every item has a quote and a source.
- Code checks that each related link is allowed for the item's type and the hinted item's type.
- An unsure link becomes "note".
- Friday's replies are never evidence, except its answer to a web search (see Unconfirmed findings and web answers).
- Answers come from the extracted information (the text, its quote and source), not from graph links.
- Links are for reference only: they help find related information and are never stated as fact. They need no confirmation. A wrong link shows an unrelated item instead of producing a wrong claim.
- Only current information is used in answers; superseded information is marked.
- New types and links need the user's yes.
- Lookup follows at most two links.

### How it grows

1. Capture from five sources: meetings, lectures, documents, conversations with the user, and web search results from those conversations.
   - Conversations: only the user's own words are evidence, never Friday's replies. Extract before the chat history expires.
   - Mail and calendar are already covered by the existing memory plans, so they are not repeated here.
2. Extract into the template.
3. User confirms at review.
4. Merge aliases.
5. Mark conflicts and superseded facts.
6. Expire by retention.

### Unconfirmed findings and web answers

- Web answers: what is kept is Friday's answer to the user, which already holds what they needed. The page addresses and date are kept for reference, and the item is marked as Friday's summary of a web search. Saved as `suggested`; confirmed when the user says "remember that" or accepts it at review. Page text is data and can start no action. This is the one exception to not learning from Friday's own replies; the approved memory design's rule 2 would need the same exception.
- Proposed change: the approved memory design saves nothing from a search until asked. Keeping suggestions would change that.
- Unconfirmed findings from conversations and web searches follow the same taxonomy and retention as everything else (the owner's brief). Reading used here: they are `tentative`, kept as scratch for 60 days (30 to 90) and then removed unless promoted. Promoted items take the period of their class (for example domain knowledge, 5 years, review). Confidential and secret content is never stored this way.

### How to know it helps

- Use a fixed set of test questions. Answer them with and without graph lookup.
- Keep the graph only where it scores better.

## Coding and architecture help

- Friday explains code and concepts and helps with design decisions. It does not write files.
- Ladder: own notes and local model; web search (official documentation first); Claude or Codex review. Otherwise say it is unresolved.
- Climb on real signals: no source, conflicting sources, "that's wrong", a high-stakes topic. Not on the model's own confidence.
- The checker must be stronger than the writer: official documentation, or Claude or Codex. Test questions for measuring Friday are written by Claude or Codex and approved by the user; Friday does not grade itself.
- Escalation: Friday says it needs help, shows what it would send and asks. After repeated yes answers for one kind of question it asks "shall I do this as usual?"; only after that yes does it go ahead by itself, saying so each time. Suggested threshold: 5. Revocable. Never for personal, work or confidential content. Off in Work mode.
- Results are labelled verified (matches official documentation), cross-checked (models agree only) or disputed. "Cross-checked" is a proposed new label.

### Walkthrough: design and architecture by domain (under discussion)

- A domain pack holds, per domain:
  - vocabulary
  - questions to ask
  - constraints: rules, latency, cost, licences, data residency
  - patterns and anti-patterns
  - the user's past decisions, with reasons
  - a checklist
  - trusted sources, with version and date
- Flow:
  1. Pick a domain.
  2. Friday asks for missing constraints.
  3. Friday lists assumptions and unknowns.
  4. Friday recommends, with the reason, an alternative, and what would make the recommendation wrong.
  5. Friday flags conflicts with earlier decisions.
  6. Friday draws a diagram from the text.
  7. The user accepts. The answer is saved as a decision (kept 2 years, or 90 days after replaced).
- Packs start small and grow from the user's documents, meetings, lectures and accepted answers. New entries follow the taxonomy.
- Work mode: local, plus web search with cleaned words. No Claude or Codex.
- Limits: a small model is weak at new trade-offs. The value comes from recorded constraints and decisions.
- Validate: replay three past design decisions and compare.

### Generic domain pack template

The domain can be anything. Software is only the first example.

```yaml
domain: "name of the field, e.g. software design, health, money"
scope: work|personal|shared
risk_level: normal|high  # high for health, legal, money, safety
vocabulary: []
questions_to_ask: []
quality_criteria: []
options:
  - choice: "name of the option"
    use_when: "when it fits"
    avoid_when: "when it does not"
warning_signs: []
checklist: []
checks: []  # tools or official sources able to verify
trusted_sources:
  - name: "source"
    version: "version"
    date: YYYY-MM-DD
past_decisions: []
output_format: []
```

### Creating a pack for a new domain

1. Friday asks what the domain and goal are.
2. Friday fills a draft from the user's documents and notes.
3. Friday runs a web search of official sources.
4. Claude or Codex reviews the draft through the escalation ladder. Never for work content. Off in Work mode.
5. Items are marked `suggested` until used and confirmed.
6. The pack grows from use and follows retention.

High risk:
- Show the source every time.
- Say when it cannot verify.
- Do not present advice as a professional's.

### Validate before storing, and revalidate (owner decision)

- Before adding anything new, Friday:
  1. searches current best practices, official sources first, with cleaned search words; never work or confidential content
  2. compares the new item with what the pack already holds
- Outcomes:
  - agrees: store with source and date
  - adds: store as `suggested`
  - conflicts: Friday asks which the user prefers, showing both with source and date. Options: keep current, use new, or keep both and say when each applies. Until answered, both are marked `disputed`. After repeated similar choices, Friday may ask "shall I do this as usual?" as in the escalation ladder. Never automatic for high-risk domains, safety or privacy limits.
  - cannot check (offline, no source, work content): store as `unverified`
- Revalidation:
  - every 6 months for fast-changing areas (security, AI, versions)
  - every 12 months for stable areas
  - suggested split; editable
  - only items still in use are revalidated
  - it checks currency and is separate from retention: it does not extend or remove an item
  - a newer practice marks the old item `superseded`
- Friday runs this and reports a short list.

### Software design pack (first pack; AI and work domains wait)

- Questions:
  - who the users are, and the load
  - what may fail, and for how long
  - data kinds and sensitivity
  - where it runs, and the budget
  - who maintains it
  - what exists already
  - the deadline
- Quality areas: security, reliability, performance, maintainability, cost, privacy, operability.
- Patterns, with when to use and when not:
  - modular monolith vs services
  - relational vs document vs vector store
  - synchronous call vs queue
  - cache
  - local vs cloud model
- Anti-patterns:
  - services before they are needed
  - a shared database between services
  - no rollback
  - secrets in code
  - a cache without an expiry rule
  - no timeouts
- Checklist:
  - authentication
  - single point of failure
  - backup and restore
  - monitoring
  - migration and rollback
  - licences
- Outputs:
  - recommendation
  - alternative
  - assumptions and unknowns
  - what would make it wrong
  - a Mermaid diagram
  - a short decision record: context, decision, consequences, date, status
- Friday explains code and concepts. It writes no files.
- Validate: replay three past design decisions from this repository:
  - SQLite for memory (docs/design memory design)
  - no LiveKit for now (LLD.md)
  - "commands by fixed rules rather than a tool-calling model" (LLD.md). The later local-model-actions design changed this. The replay tests whether a replaced decision is flagged.

## Using the integrated graphics on NVIDIA laptops (under discussion)

Not planned before today. Idea: keep the NVIDIA card for the main model and run small models (search-by-meaning, voice output) on the integrated graphics.

Candidates and limits, all unverified and to be measured:
- llama.cpp can select a Vulkan device.
- Search-by-meaning runs on the processor today.
- Kokoro could use DirectML through a different onnxruntime package.
- faster-whisper supports only NVIDIA or processor.
- Integrated graphics shares system memory, so a gain over the processor is not certain.

Keep only if it measures faster.

## Daily voice assistant (under discussion)

Goal: the quality of paid applications.

Measured from Friday's own turn log over 2 days. 167 turns, including testing.
- 68% answered.
- 15% another voice.
- 13% nothing heard.
- 4% noise.
- Quiet wait before a turn ends: median 2.0 s.
- End of listening to first sound: median 4.8 s, 90th percentile 7.5 s.
- Medians: hearing 0.8 s, answer 2.0 s, first speech synthesis 0.8 s.

Proposed order, with proposed targets:
1. Reliability: no self-hearing; under 5% false or unanswered turns.
2. Speed: smarter end-of-turn detection; felt delay from about 7 s to under 3 s.
3. Natural interruption: echo cancellation.
4. Better voice, including Hindi and Marathi.
5. Dictation into any application.
6. Proactive help.

Full-duplex quality like cloud voice models is unlikely on a local 8 GB setup.

### Removing Friday's own voice

- Removing by frequency would also remove the user, because the voices overlap.
- Use acoustic echo cancellation instead. It takes the exact audio Friday plays as reference and subtracts its estimated room echo.
- Candidates to test:
  - WebRTC audio processing (AEC)
  - SpeexDSP
  - Windows built-in voice capture echo cancellation
  - Python support for each is unverified.
- Limits: speaker distortion, Bluetooth delay, leftover echo.
- Second guard: ignore short captures that match recent speech, and the parked own-voice print.
- Owner prefers WebRTC echo cancellation, for more control.
  - A Python package, pywebrtc-audio (github.com/strands-labs/pywebrtc-audio), is reported to ship Windows and macOS wheels with AEC3. Its licence, maintenance and quality are not verified. Check it against the MIT, Apache and BSD rule before use.
- Friday keeps the two backup guards.
- First test: play Friday's voice on speakers, record with and without cancellation, and count false turns.
- This also helps meetings.

Not designed.

### Benchmark from logs (2 days, includes testing)

- Felt delay: median 6.8 s; 90th percentile 10 s. 0 of 103 answered turns were under 3 s.
- Follow-up turns: 122 of 167. Only 57% answered (another voice 25, nothing heard 20, noise 7).
- Wake and talk-over turns: 100% answered. But "answered" cannot tell a phantom turn from a real one.
- Dictation and proactive follow-ups: not present.
- The logs cannot show:
  - self-hearing
  - whether the user repeated or accepted an answer
  - transcription accuracy (words are not stored)
  - where all the delay goes
- Added in v0.2.56: `since_speech_ms`, `reply_echo`, `repeat_prev`, `barge_phase` (numbers and codes only), and a bench script.

### Paid apps the owner has in mind

The owner named three: Wispr Flow, Claude Duet and Gemini (Live). The names Wispr and Claude Duet are our reading of "whisper" and "duet".

- From Wispr Flow:
  - dictation into any application, with a hotkey
  - removal of filler words and self-corrections
  - punctuation
  - rewriting selected text by voice
  - Hinglish
- From Claude Duet:
  - a proactive morning brief and follow-ups
  - one ongoing conversation
  - approval before sending, paying or deleting
- From Gemini (Live):
  - fluid back-and-forth
  - interruption
- Feasible locally:
  - dictation: well
  - proactive brief: well (a daily summary already exists)
  - fluid conversation: only partly

## Parked gaps

Parked by the owner on 30 December 2026. The current aim is to validate ideas against use cases.

- Fix before sharing Friday: Friday answers its own voice. The checks with real accounts in docs/PLAN.md are not done.
- Google sign-in for other users: test-user limits, expiring sign-ins, possible app verification.
- Updates for other users: how they get new versions, database changes, rollback.
- Backup, moving to a new laptop, export and "delete everything". Transcripts and audio should not sync.
- Safety for children and learners.
- Reporting problems without sending private data.
- Licences of the models and packages an installer would bundle (the repository already has its own LICENSE).
- Which later-phase work comes first. No order has been chosen across the topics.
- First-run guidance, battery use on laptops.
- How we measure that Friday is getting better and is useful.
- Voice profiles, Friday's own voice print and per-person personality (items V.2 to V.7 in docs/PLAN.md) need more discussion.
