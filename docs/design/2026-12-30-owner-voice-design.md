# The owner's voice before private things

**Status:** reviewed by six reviewers, their findings folded in. **Approved** on 30 December 2026. Stage 3a, enrolment and voice testing, is built (v0.2.95); nobody is refused yet. Stage 2 is partly done and the thresholds are not set, so stage 3b is not started. Checked against the code on 31 December 2026.

This replaces stage 3 of [the speaker profiles design](2026-12-29-speaker-profiles-design.md). Its stage 2
(measurement) still comes first. Its stage 4 (relatives) is left for later and will use Windows Hello as its owner
check.

## Why

Anyone near the microphone can say "Friday, read my mail" and hear it. Anyone can also say "open private items" and
put the Windows Hello prompt on the screen. Hello stops them there, but they should not get that far.

## Terms

| Term | Meaning |
|---|---|
| **Voice print** | Numbers describing a voice, made by the speaker model already installed. |
| **Enrolled** | The owner has saved a voice print. |
| **Verdict** | Friday's judgement of one spoken clip: **owner**, **other** or **unsure**. |
| **Guest request** | A spoken request whose verdict is other or unsure. |
| **Private things** | Mail, calendar, memory, reminders, tasks, past conversations, commands, confirmations. |
| **Private items** | The things already behind Windows Hello: portfolio, private facts and private turns. |
| **Voice lock** | The existing feature that follows one caller during a conversation. Not changed. |

## Goals and non-goals

- **Goals:** private things are served by voice only to the owner. Private items still need Windows Hello as well. The
  owner always has a way through: typing, the Talk button, or saying it again.
- **Non-goals:** a security lock; naming family members; Friday's own voice print; a personality per person.
- **Anti-goals:** a recording of anyone kept on disk; a voice match ever replacing Windows Hello.

## Decided by the owner (30 December 2026)

1. Voice first, then Windows Hello. Hello is still required for private items.
2. The owner's voice is also required for mail, calendar, memory and reminders.
3. The owner check at enrolment is Windows Hello, not the Google sign-in.

Everything marked **(my call)** was proposed by the assistant and not discussed.

## Approaches considered

| Approach | Trade-off | Choice |
|---|---|---|
| Voice, then Hello | Two checks; an unsure voice needs a click or typing | **picked** |
| Voice alone opens private things (the earlier design) | Quicker; a recording of the owner could open them | not picked |
| Hello only, as today | No new work; anyone's voice reaches mail and calendar | not picked |

## Behaviour

### The verdict

| Verdict | When |
|---|---|
| **owner** | score at or above the upper threshold |
| **other** | score below the lower threshold |
| **unsure** | in between, under 1 second of speech, no readable voice, or an unusable print or speaker model |

The score is the cosine similarity between the clip and the average of the enrolment sentences. The voice lock's
thresholds are not reused.

Typed text, HUD buttons and the listen started by the Talk button count as the owner. Follow-ups and talk-over after
it are judged like any spoken request. Before enrolment there is no verdict and Friday behaves as today.

### Guest requests

A guest request never reaches Friday's normal routes. **(my call)** This is an allow-list, so a new feature is closed
to guests unless someone opens it.

| A guest says | Friday does |
|---|---|
| "stop" or a hold phrase | Stops, as today. Nothing else is cleared or ended. |
| Something that looks like a private thing | Says "That needs the owner's voice." |
| Anything else | Answers with the local model only, with no history, memory, recall, `about_me.txt`, owner name or tools. Nothing is stored. |

- Claude and ChatGPT never receive a guest request: their sessions hold what the owner said.
- If the local model is not available, the guest gets the refusal line.
- Matching "looks like a private thing" only picks the wording. A miss goes to a model that holds nothing.

### The way through when unsure

When the verdict is **unsure**, a **Yes, it's me** button appears for 30 seconds. Clicking it runs the held request as
if typed, so private items still go to Hello. No spoken word presses it. After 30 seconds the request is dropped; say
it again or type it. A verdict of **other** gets no button. **(my call)**

### Spoken "yes" to a question

Questions are only asked of the owner. A spoken yes keeps the v0.2.68 rule (it must match the voice that asked; a bare
"yes" under one second is refused), and is also refused when its verdict is **other**.

### The 5 minutes after Hello

Opening private items does not open them to every voice. A spoken request still needs the owner's verdict.

### Enrolment

*Changed on 30 December 2026 at the owner's request: Friday runs it herself, by voice. Not yet reviewed.*

1. It starts when the owner says "enrol my voice" or "Friday, meri awaaz yaad rakho", presses **Enrol my voice** in
   Settings, or says yes when Friday, finding no owner saved, offers to learn their voice. It also starts from the
   first-meeting questions (speaker profiles design) when the name given matches the owner's: "Kya aap hi <owner name>
   hain?"
2. Windows Hello must verify, with a fresh prompt even if private items are already open. So starting by voice cannot
   make a visitor the owner. If it fails or is cancelled, nothing is saved for the owner.
3. Friday speaks each of five short sentences, English and Hindi, and listens after she finishes. No key is pressed.
   Each needs at least 2 seconds of speech and is asked again if not **(my call)**.
4. Friday saves one vector per sentence. No audio is kept. She then asks the owner the first-meeting questions, all in
   one sitting.

**Measuring other voices** is also done by voice, whenever it suits: "Friday, test this voice", and another person or
the TV speaks. Friday records the score only. Until the thresholds are set from these scores and approved by the owner,
scores are logged and **nobody is refused**. This replaces the scripted measurement run as the way stage 2 is done; the
script stays for anyone who wants it **(my call)**.

**Delete my voice**, also in Settings and also behind a fresh Hello prompt, turns the whole check off. There is no
separate on/off setting. **(my call)** A failed or cancelled Hello check changes nothing; the earlier design's
"private lock" is dropped.

## Storage (my call)

One file, `phase1\data\voice_owner.bin`, holding the vectors and the speaker model's file name, protected with
`google_auth.protect` (Windows DPAPI). A file that exists but cannot be read, or was made by another model, gives
**unsure**. Vectors are never sent to a model or written to a log; the log records the verdict and score only.

## Where it goes in the code (all under `phase1\`)

- **New `speakers.py`:** enrol, load, delete, `verdict(audio, rate)`, using `voicelock.load_embedder` and
  `voicelock.speech_part`. It is separate from `VoiceLock`, which holds one conversation's print in memory.
- **`server.py`:** the verdict is passed as an argument from the clip to `handle()`, never kept on `self`:
  `stop_listening`, `_followup_heard`, the one-breath path, `_heard_during_reply`, `_interrupt_with`,
  `_answer_interrupt`, `answer_question`. A voice source with no verdict is **unsure**. One check at the top of
  `handle()` sends a guest request down its own short path. The speaker model also loads when a print exists, even if
  the voice lock setting is off. New HUD messages for enrol, delete and the button.
- **`winhello.py`:** enrolment and deletion call `verify()` directly, not `Gate.unlock()`.
- **`voicelock.py` and `README.md`:** update "voice prints are never written to disk" and the "Voice lock off" log
  lines.
- **`hud\index.html`:** enrolment screen, the two Settings buttons, the button on the refusal line.

## Stages

| Stage | What you get | Done when | State |
|---|---|---|---|
| 2. Measure | Scores from "test this voice" (or the script in `phase1\spikes\`) for the owner, another person and the TV, in Hindi and English, quiet and noisy. It writes scores only. | The assistant proposes the two thresholds from the scores and the owner approves them; they are written here. At those values the owner is **owner** in at least 9 of 10 tries, and nobody else and no TV clip is **owner** **(my call)**. If not, stop and rethink. | partly: owner only (plan V.2) |
| 3a. Enrol | Voice-guided enrolment, storage, "test this voice", the verdict logged. Nothing is refused yet. | The thresholds are approved (stage 2), and over at least 30 of the owner's spoken requests none is logged **other** and at most 3 in 30 **unsure** **(my call)**. | code v0.2.95; its "done when" is not met |
| 3b. Refuse | Guest requests, the button. | Tests cover owner, other, unsure and typed for each voice source, and show a guest request reaching no route and no cloud engine. | not built (plan V.3) |

Tests use a fake embedder and a fake Hello check, and run with
`.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` from `phase1\`.

## Risks

- A recording of the owner, or a relative who sounds alike, may pass. Private items still need Hello.
- Short commands of under a second, such as "next" or "two", are **unsure** even from the owner.
- Typed text, Talk and the button are not judged: someone at the unlocked computer can use them.
- Anyone who knows the Windows PIN can enrol their own voice.
- DPAPI protects against other Windows accounts only. Deleting the file turns the check off.
- What Friday says on its own is not covered: reminders, the daily summary, the first look, follow-ups and research
  results are spoken whoever is in the room, and the HUD shows what is on it to anyone looking.

## Left to the builder

The wording of the five sentences, the HUD layout, and names in the code.
