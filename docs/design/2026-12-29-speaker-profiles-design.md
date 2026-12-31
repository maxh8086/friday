# Friday knows who is speaking

**Status:** reviewed by six reviewers, their findings folded in; the owner check for work computers was settled
after the review. **Approved.** Stage 1 (v0.2.51) and owner enrolment (v0.2.95) are built; the rest is not. All names are made up. Stage 3 is replaced by
[the owner voice design](2026-12-30-owner-voice-design.md) (approved).

## Why

Friday does not know its owner's name or family. The name setting reaches only the greeting; the model is never told
it. The voice lock (`voicelock.py`) compares voices but forgets them when Friday goes idle.

## Terms

| Term | Meaning |
|---|---|
| **Voice print** | Numbers describing a voice (an embedding), made by the speaker model already installed. |
| **Owner** | The person whose Friday this is. |
| **Owner check** | A sign-in that proves it is the owner: Google sign-in on a personal computer, the Windows Hello prompt on a work computer. |
| **Private lock** | A saved state in which nobody gets private things. Not the voice lock, which follows the caller and is unchanged. |
| **Private things** | Mail, calendar, memory, reminders, tasks, past conversations, commands and yes-or-no confirmations. |

## Goals and non-goals

- **Goals:** Friday calls each known person by name, knows how they are related to the owner, asks a new voice for its
  name, and keeps the owner's private things for the owner. It works on personal and work computers.
- **Not goals:** a security lock; separate mail, calendar or memory per person; training a model; keeping recordings;
  an online Microsoft sign-in.

## Approaches considered

| Approach | Trade-off | Choice |
|---|---|---|
| Voice prints from the installed speaker model, stored on this laptop | No new download; accuracy on Hindi not tested | **picked** |
| EmbeddingGemma | Text only: it cannot read a voice | ruled out |
| Keep recordings and compare again each time | Family recordings on disk; slower | not picked; a new model means enrolling again |

Owner check on a work computer (Google is switched off there):

| Approach | Trade-off | Choice |
|---|---|---|
| Windows Hello prompt (PIN or fingerprint) | No setup by IT and no internet; proves the Windows account, not the Office one | **picked by the owner** |
| Microsoft Office sign-in | Needs an app registration | ruled out: the owner cannot register one |

## Behaviour

### Owner name (stage 1)

Every request's instructions include the owner's name (`settings.call_name()`: the saved name, else the Windows first
name).

### Becoming the owner (stage 3)

While no owner was ever set, Friday behaves as it does today, and after the next spoken "Friday" it asks: "I don't know
your voice yet. What's your name?"

1. The name must match `settings.call_name()`, ignoring capitals; a Hindi spelling of the same name counts. No match:
   the speaker stays a guest.
2. The owner check, in the browser. **Personal:** Google must already be connected, and the same account must sign in
   (its address is read from Gmail's profile; no new permission). **Work:** the Windows Hello prompt (PIN or
   fingerprint), required. Windows checks what is typed; Friday gets only yes or no. There is no password prompt. Until
   Windows Hello is set up, private things stay unavailable there, also by typed text and the Talk button.
3. Five short sentences, English and Hindi. Friday saves the voice prints and marks **owner set**.

If put off, Friday asks again after its next start; the settings screen has **Enrol my voice**. Enrolment loads the
speaker model even when the voice lock setting is off.

**Once an owner was set, a missing voice print never opens anything:** after a deleted or outdated print, private
things need typed text or the Talk button (when not locked) until the owner enrols again.

### The private lock (stage 3)

Friday locks when Google refuses its saved sign-in (expired or withdrawn; personal computers), when an owner check it asked for
fails, is cancelled or is not finished within 5 minutes, or when a different account signs in. Then:

- the owner's voice prints are deleted (relatives' prints are kept);
- private things are locked for everyone, including typed text and the Talk button;
- only a passed owner check unlocks it. The owner then enrols the voice again.

On a personal computer Friday checks the Google sign-in at start and before each private thing that uses Google.
No internet or a server error is not a refusal and locks nothing. The lock survives a restart.

### A new voice (stage 4)

*Changed on 30 December 2026 at the owner's request. These changes are not yet reviewed or approved. Items marked
(my call) were proposed by the assistant.*

**When.** A voice that does not match the owner or a saved guest addresses Friday by name. Talk or a TV without
"Friday" is never questioned. A voice Friday is only unsure about is not asked, so the owner with a cold is not
treated as a stranger **(my call)**.

**Asking the name.** Friday answers what a guest may have, then asks, in the speaker's language:

- "Waise tum mujhe <owner name> to nahi lag rahe. Kya naam hai tumhara?"
- "You don't sound like <owner name>. What's your name?"

The line is fixed text, so it tells the speaker the owner's name; no model is given it **(my call)**.

**Recording the voice.** Friday asks "Should I remember your voice?" On no, nothing is saved and the question waits
until Friday restarts. On yes, it asks further questions, such as how the person is related to the owner, until it has
enough speech: each answer needs at least 5 words, and a shorter one is asked again. The person is saved as a
**guest** with their name.

**Relation.** What a guest says their relation is stays unconfirmed, and unlocks nothing, until the owner approves it
with Windows Hello.

The owner is never asked while the visitor is there. A claimed relation is raised in the owner's morning brief the next
day, and approved then with Windows Hello (the owner's decision). Until then the guest counts as "everyone else".

**First-meeting questions** (asked for by the owner, 30 December 2026). Used when Friday does not know the voice, one
at a time, in Hinglish or English. They are open questions, so the answers give more speech and more to go on. Anyone
can say "skip" or "baad mein". The name question above and these replace the single relation question.

| When | # | Friday asks | She learns |
|---|---|---|---|
| First visit | 1 | "May I know, main kis se baat kar rahi hoon?" | Name |
| First visit | 2 | "Kya main aapki voice yaad rakhun?" (on no, she stops) | Permission |
| First visit | 3 | "Waise aap karte kya ho? Thoda batao." | Age group, work or study |
| First visit | 4 | "<owner name> se aapki pehchaan kaise hui?" | Relation |
| Later, one a visit | 5 | "Aapka normal din kaisa hota hai?" | Routine |
| Later | 6 | "Free time mein kya karna sabse zyada pasand hai?" | Interests |
| Later | 7 | "Aajkal kis cheez mein busy ho ya kya seekh rahe ho?" | Current focus |
| Later | 8 | "Main kis cheez mein help karun toh aapko sabse useful lagegi?" | What they want from her |
| Later | 9 | "Jawab short chahiye ya detail mein?" | Answer length |
| Later | 10 | "Baat professional rakhun ya casual?" | Tone |

- **A child** is asked, in place of 4 onwards: "Kaunsi class mein ho?", "Favourite game kaunsa hai?" and "School mein
  sabse mazedaar kya lagta hai?"
- **A name that matches the owner's** skips question 4. Friday asks "Kya aap hi <owner name> hain?" and checks with
  Windows Hello. A pass saves the voice as the owner's and carries on; a fail or cancel leaves a guest of that name,
  who unlocks nothing and is asked question 4.
- **Picked up without asking:** Hindi, English or Hinglish, and whether they talk briefly or at length.
- **Not asked:** address, phone number, school name, or when the house is empty. A routine is kept only in broad words
  such as school, office or home **(my call)**.
- The answers shape only how Friday talks to that person. They unlock nothing. They are part of the text record, and the
  owner can see and delete them.

**What they do, and age group.** One of the further questions is "Waise tum karte kya ho?" ("So what do you do?").
Friday takes the age group from the answer: **child**, **teen**, **adult** or **elder** (school, college, a job,
retired). If the answer does not settle it, she asks "bachche, teen, bade ya buzurg?" **(my call)**, and if still
unclear she talks as to an adult **(my call)**. Age is never guessed from the voice. The group is saved with the guest
and changes only how Friday talks; it unlocks nothing.

| Group | How Friday talks (examples, my call) |
|---|---|
| Child | Simple and playful: "Hi <name>! Aaj school mein kya hua?" |
| Teen | Casual, like a friend: "Hey <name>! Kya scene hai aaj?" |
| Adult | The greetings below |
| Elder | Respectful, with "aap": "Namaste <name> ji, aap kaise hain?" |

A child's or teen's voice is saved like anyone else's, on their own yes, with no approval from the owner (the owner's
decision, 30 December 2026). This includes visiting children; the owner can delete any saved guest.

**How long a voice is kept** (the owner's decision, 30 December 2026). A child's or teen's voice is deleted one year
after their last visit, everyone else's three years after it. Every recognised visit starts the period again. The
owner's own voice and family voices never expire, at any age. Family means a relation the owner has approved with
Windows Hello, so a guest cannot stay for ever by claiming it **(my call)**. Guests with no age group count as
"everyone else" **(my call)**.

**What expiry removes** (the owner's decision). Only the voice print is deleted. The text record stays: name, relation,
age group and last visit. Such a person is a new voice again; if they give the same name, Friday asks whether they
are the one she knew, and on a yes saves their voice to the old record **(my call)**.

**In the chat.** A guest's lines carry their name, or "Guest" before they give one.

### Greeting a known guest (stage 4)

When a saved guest says "Friday" again, she greets them by name, in their language, once per visit. The local model
writes the greeting from only the name, the time since they last spoke and the time of day. If it is busy or
unavailable, a fixed line is used:

| Since the last visit | Hindi or Hinglish | English |
|---|---|---|
| Same day | "Hi <name>, aur batao, batao." | "Hey <name>!" |
| 1 to 2 days | "Hi <name>, kya chal raha hai aaj?" | "Hi <name>, how are you doing today?" |
| 3 to 14 days | "Kaise ho <name>, kahan the itne din?" | "Hi <name>, where have you been?" (my call) |
| Longer | "Arre <name>, kaafi time baad! Kaise ho?" | "<name>, it's been a while! How are you?" (my call) |
| First visit of the morning | "Good morning <name>, aaj kaise ho?" (my call) | "Good morning <name>, how are you doing today?" |

The morning line wins over the same-day and 1 to 2 day lines **(my call)**. Friday keeps each guest's last visit time
for this.

### Banter (stage 4)

*Asked for by the owner, 30 December 2026. Not yet reviewed.* The lines are examples of the style; the local model may
write new ones like them from the person's name, group and relation only. Casual lines are for a personal computer; on
a work computer Friday is formal.

**Wife or girlfriend**

- "Arre <name>! <owner> ko bulaun, ya aaj aap mujhse hi gossip karne aayi ho?"
- "Aaj <owner> ne tareef ki, ya woh kaam bhi mujhe karna padega?"
- "Sach batao, <owner> ghar pe bhi itna hi bhoolta hai?"
- "Aap aa gayin, ab ghar ki asli boss se baat hogi."
- "<name>, ek baat batao: remote kahan hai, ye <owner> ko pata hota hai ya sirf aapko?"
- "Aaj <owner> ki shikayat likhni hai? Main register khol loon, naya wala, purana bhar gaya... mazaak tha!"

**Children**

- A child she recognises: "Ruko ruko... ye awaaz toh pehchani hui hai! <name>, tum ho na?"
- A child she does not know: "Ye kaun baat kar raha hai? Apna naam batao, main sun rahi hoon."
- "Arre, ye kaun baat kar raha hai? Sher? Billi? Ya apna <name>?"
- "<name>! Password batao... mazaak kar rahi hoon, bas ek joke sunao."
- "Homework ho gaya? Main kisi ko nahi bataungi... par poochungi zaroor."
- "Paani piya? Superheroes bhi paani peete hain."
- "Riddle time: aisi kaunsi cheez hai jo jitni sukhati hai, utni geeli hoti hai?" (towel)
- "Breaking news! Aaj <name> ne abhi tak ek bhi joke nahi sunaya. Poori duniya wait kar rahi hai."
- "Agar tum ek din ke liye meri jagah le lo, toh sabse pehle kya karoge? Chhutti bolna allowed nahi!"

**Elders**

- "Namaste <name> ji. Aaj tabiyat kaisi hai?"
- "Chai ho gayi aapki? Paani bhi peete rahiyega."
- "Aapke zamane ka koi kissa sunaiye na, mujhe sunna accha lagta hai."
- "<name> ji, ek raaz ki baat: mujhe bhi naye phone ke saare button samajh nahi aate."
- "Aap aaye toh ghar mein discipline aa gaya. <owner> bhi seedhe baithe hain... shayad."

**Friends**

- "Oye <name>! <owner> se udhaar wapas lene aaye ho kya?"
- "Kahan the? Main toh samjhi naya assistant rakh liya aapne."
- "<name>! Aa gaye? Fridge ko alert bhej doon?"
- "Aaj kaam se aaye ho ya sirf chai ke liye? Honest jawab pe extra biscuit."

**Office** (formal, light)

- "Good morning, <name>. How may I help?"
- "Good morning, <name>. Meeting se pehle chai, yeh meri official salah hai."
- "Welcome back, <name>. Aapki inbox ne aapko bahut miss kiya, main bas keh rahi hoon."

**Limits (proposed by the assistant)**

- No jokes about looks, weight, age, money or former partners, and nothing that hints at jealousy or secrets.
- Friday never makes things up about the owner.
- Partner lines start only after the owner has approved the relation.
- "Mazaak nahi" turns teasing off for that person.
- At most one playful line in a visit, and none when the person sounds upset or hurried.
- No line says "Friday", so she cannot wake herself.

### Keeping the thread (stage 4)

*Asked for by the owner, 30 December 2026. Not yet reviewed.* A line that code starts, such as a greeting, a tease or a
question, is useless if the model does not know it was said: the reply to it then drifts off topic.

1. **One way to speak.** A single function says a line and saves it to the conversation, so no spoken line is left out.
   Today yes-or-no questions are only shown on screen and never saved.
2. **A short note to the model** with each request: who is speaking, their relation, and what Friday just did. For
   example: "You're talking to Priya, the owner's wife. You just teased her about the remote. She may answer in kind."
3. **Code starts it, the model continues it.** The opening line may be fixed; the answer to the person's reply always
   comes from the model.

A guest's conversation and notes hold only their own talk, never the owner's.

### Relatives (stage 4)

Only the owner sets a relationship, by voice ("Sunita is my mother") or on the settings screen. Friday runs the owner
check every time one is added, changed or removed, and every time a person or their voice print is deleted. It saves
only after the check passes; otherwise it locks. A name a guest gives unlocks nothing.

## Access

| Speaker | General chat and "stop" | Private things |
|---|---|---|
| Owner's voice | yes | yes |
| Typed text, Talk button | yes | yes |
| Enrolled relative, guest, unknown voice | yes | no |
| Anyone while locked | yes | no |

One gate in `server.py` covers every route: `handle()` and `answer_question()`. A spoken clip under 1 second is not
identified, so it cannot confirm anything private. The HUD's Reset voice lock button and the end of the voice lock do
not clear the private lock.

## Storage

- `data\memory.db`, through `kb_store.py`: a new table `voice_print` (id, thing_id, vec as float32, model file name,
  created_at), several rows per person. Added with `CREATE TABLE IF NOT EXISTS`; the schema version stays 1.
- **Owner state** (owner set, locked, Google address) is in a file protected by
  Windows, as the Google token is, so editing the database cannot unlock Friday.
- **Relationships:** a new link `relative_of` (Person to Person) in `kb_ontology.LINKS`, the relation word in `note`,
  always stored as private.
- A print made by a different speaker model is ignored, and Friday asks to enrol again.
- Voice prints are never sent to a model or written to the log. The Claude and ChatGPT engines get the owner's first
  name only; relatives' names go to the Local model only.

## Matching

Compare a clip with each person's average print. A match needs a score above a threshold **and** a clear lead over the
next person; otherwise the speaker is unknown. Both numbers are not measured yet.

## Stages

| Stage | What you get | Main files (`phase1\`) | Done when | State |
|---|---|---|---|---|
| 1 | Friday knows your name | `talk.py` (`system_prompt`), `server.py` | a test finds the name in the instructions | v0.2.51 |
| 2 | Measurement only: owner, relatives, TV, Hindi and English on this laptop | new script | scores and thresholds written here; **if voices do not separate, we stop and rethink** | partly: only the owner is scored; no thresholds (plan V.2) |
| 3 | Owner enrolment, Google and Windows Hello owner check, private lock, access gate | new `speakers.py` (uses `voicelock.load_embedder`), new `windows_check.py`; `kb_store.py`, `server.py`, `google_auth.py`, `hud\index.html` | tests for every route in the access table and every lock cause | replaced by the owner voice design |
| 4 | Recognising relatives, new voices, relationships | `speakers.py`, `server.py`, `kb_ontology.py` | tests for guest, relative, refused and cancelled cases | not built (plan V.4) |

Each stage runs `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` from `phase1\`. The voice lock's
behaviour must not change. Stage 3 updates the "never written to disk" lines in `voicelock.py` and `phase1\README.md`.

## Risks

- A sign-in in a browser already signed in can take one click, so someone at your unlocked computer may pass it.
- A recording of the owner, or a relative who sounds alike, may pass the voice match.
- Typed text and the Talk button are not checked by voice.
- A Google app left in "testing" status signs out often; each time locks Friday and needs a new voice enrolment.
- On a work computer, anyone who knows your Windows Hello PIN, or has a fingerprint enrolled on it, passes.
- `about_me.txt` goes to every engine, so relatives written there reach Claude.

## To check in stage 3, on the work computer

That Python can open the Windows Hello prompt there (it may need one new package), and that company rules allow it.
