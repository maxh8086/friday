# Friday: turn log, listening sounds, one-breath commands

Status: reviewed by six Haiku reviewers, revised, **approved by the owner**. Date: 2026-12-28. **Built:** T1 turn log (v0.2.9), T2 sounds (v0.2.10), T3 one-breath (v0.2.11). Section 9: the turn log of 28 to 31 December shows one-breath requests answered, in Latin and Devanagari script, with stage timings; whether both sounds are heard is not recorded. Checked against the code on 31 December 2026.
Base: `main` at v0.2.2 (`55b5235`). `CHANGELOG.md`, `README.md` and `docs/` are at the repo root; all other paths are under `phase1/`. Line numbers are approximate and refer to the base commit.

Terms: **Gemma** hears English and Hindi through llama-server. **Whisper** (small.en) does wake checks, and hears requests when Gemma cannot. A **listening round** is one stretch of microphone recording that ends in one transcript. A **turn** is a listening round or a typed request, and everything Friday does because of it.

## 1. Problem

1. Friday cannot be measured. Claude, llama-server and Kokoro usage rows have `duration_ms = 0`, nothing links the steps of one request, and `data/friday.log` grows without limit.
2. There is no sound when Friday starts or stops listening.
3. "Friday, what's the time?" loses words. The wake listener records until 0.4 s of quiet (or 3 s), closes its microphone, runs Whisper on the clip (median 0.4 s, 1.3 s for the slowest tenth), then opens a second stream. The clip is thrown away, and speech during the check is not recorded.

## 2. Goals and non-goals

Goals: one record per turn that shows where time went and why a turn failed; a short sound on start and end of listening; a request said in one breath with the name is heard whole.

Not in this batch: streaming replies (next batch), Stop while Friday is thinking, changing the 5 s wait, a new wake-word model, a HUD view of the new log, re-transcribing a name-only round to catch Hindi words the wake check dropped (decide from the log data).

## 3. Turn log (v0.2.3)

New module `turnlog.py`. File `data/turns/turns-YYYY-MM-DD.jsonl`, one line per turn, kept 90 days. It is separate from the usage log so the Usage tab's counts do not change. It reuses the usage log's error filter (rename `usage_log._short_error` to `short_error`) and its pruning approach.

**Life of a record.** A `Turn` object is created at the trigger, stored on `Friday`, given marks as stages finish, and written exactly once. Starting a new turn (for example a talk-over) first finishes the previous one. Writing never raises.

| Field | Meaning |
| --- | --- |
| `schema`, `id`, `ts`, `version` | record format 1, short random id, local time, Friday version |
| `trigger` | `wake`, `wake_one_breath`, `talk`, `follow_up`, `typed`, `barge`, `answer` |
| `listen_end` | `silence`, `nothing`, `limit`, `hand`, `cancel`, `dead_mic` (empty for typed) |
| `audio_s`, `end_wait_s`, `max_pause_s` | clip length; quiet counted before it ended; longest quiet gap between two stretches of speech |
| `peak_rms`, `noise_rms` | loudest block and a low-percentile block level, to tune the thresholds |
| `words_after_name`, `script` | for wake turns: word count after the name; `latin`, `devanagari` or `mixed` |
| `hear_engine`, `hear_ms`, `hear_fallback` | `gemma` or `whisper`; time; `busy`, `down`, `timeout`, `error`, `empty`, `rejected` |
| `route`, `engine`, `model` | `instant`, `command`, `research`, `task`, `claude`, `local`, `search_question` |
| `answer_ms`, `searches` | time to the whole reply; search count |
| `tts_first_ms`, `first_audio_ms`, `speak_ms` | synthesis of sentence 1; end of listening to first reply sound; speaking time |
| `cut` | `stop`, `talk_over` or empty |
| `outcome`, `error` | see below; class name or short code only |

Outcomes: `ok` (a reply was delivered, even if speech was cut); `nothing_heard` (round ended `nothing`, or the transcript was empty); `noise` (a follow-up ignored as one word or echo); `other_voice` (voice lock rejected the clip); `busy` (refused with the busy notice); `cancelled` (stopped before a reply); `error`.

Rules:
- No request text, reply text, search words, research topics, paths or audio. All codes are constants in `turnlog.py`.
- `hearing.transcribe` gets an optional `info` dict and sets `info["fallback"]`. Its return value does not change. The reason goes in the record, so it is kept even though `_warn` logs each message only once.
- Usage rows get an added `turn` field with the turn id.
- Pass real `duration_ms` at the calls that lack it: `server.py` ~1083 and ~1166 (provider is stored as `ollama`), `server.py` ~1520 and `talk.py` ~214 (Kokoro), `brain.py` ~195 (Claude). Whisper already passes it. That `whisper` row also covers Gemma hearing; `hear_engine` is the accurate field.
- `data/friday.log`: use `RotatingFileHandler` (5 MB, 5 files) in `setup_logging`.
- `python turnlog.py --days 7` prints median and 90th percentile per stage, counts per outcome and fallback reason, and likely false wakes (a wake turn ending `nothing_heard`).
- `tests/conftest.py` points `turnlog.DIR` at a temporary folder.

`data/log.jsonl` already keeps request and reply text with no expiry. This batch does not change it.

## 4. Listening sounds (v0.2.4)

New module `sounds.py`: two tones built with numpy, each under 150 ms. "Ready" is a rising pair, "done" one low tone.

- Playback uses its own `sounddevice.OutputStream`, blocking, run in a worker thread. It does not use `sd.play` or `sd.stop`, so it cannot cut speech.
- "Ready": on a Talk press or a wake with no words after the name, **before** the listening microphone opens, so the tone is never recorded. Not when a follow-up window opens.
- "Done": when a round ends with something to send (`silence`, `limit`, `hand`). It plays after the stream is closed and while the state is still `listening`, so the wake listener stays off and does not hear it. Not on `nothing`, `cancel` or `dead_mic`.
- Setting `sounds`, default on (`is not False`, like `talk_interrupt`): `settings.py`, the settings message and `voice_save` in `server.py`, checkbox `set-sounds` in the HUD.
- A sound that fails to play is logged once and never stops a turn.

## 5. One-breath commands (v0.2.5)

Idle only. A talk-over already keeps its audio.

**One microphone owner.** New class `wake.MicStream`: one callback `InputStream` with three states.

| From | To | When |
| --- | --- | --- |
| closed | wake | the wake listener starts; blocks go to a queue (10 s limit, oldest dropped and counted) |
| wake | closed | the listener must yield: Talk, busy, a task announcement, greeting, quitting, wake off |
| wake | listening | wake match in idle, clip starts with the address |
| listening | closed | the round ends or is cancelled |

The utterance detector and the talk-over `Ear` read the queue in order, including any backlog. A Talk press works as today: the wake stream closes and `_open_microphone` opens its own.

**Hand-over.** `start_listening(seed=None)`. With a seed, `_open_microphone` does not open a stream: after its usual reset it adopts the `MicStream` (assigned to `self.stream`), feeds the clip and then the queued blocks, then routes new blocks to `_on_audio`, under one lock so nothing is lost or repeated.

**Which clips count.** New `wake.addressed_rest(text)` returns the words after the address when the transcript **starts with** it (optional "hey", "ok", "okay", "hi", then "Friday" or its Devanagari forms), and `None` otherwise. `strip_name` is unchanged.
- `None` ("see you on Friday"): today's behaviour. The clip is dropped.
- Words after the name: the clip and queue go through `_on_audio`, speech counts as heard, and the round ends after the usual 5 s of quiet. No "ready" sound. `addressed_rest` is applied to the final transcript too, so a missing comma does not leave the name in.
- Name only: the clip is kept in the recording but does not set `heard_speech`, `peak` or `quiet_samples`. The talking check and the 8 s limit start after it. "Ready" plays, and blocks captured while it plays are dropped.

The wake check reads the first clip, which may be cut at 3 s; the rest arrives from the queue. The 5 s, 8 s and 120 s limits and the voice lock are otherwise unchanged. Setting `one_breath`, default on, wired like `sounds` (checkbox `set-one-breath`); off means today's flow.

## 6. Risks

| Risk | Handling |
| --- | --- |
| A sentence starting with "Friday" that is not meant for Friday ("Friday is the deadline") is now answered, and with the Claude engine sent to the cloud | Decision 1. Voice lock and the switch reduce it |
| The shared stream breaks Talk, talk-over or speech | One owner with the transitions above, each tested; T3 is its own PR |
| Small.en drops Hindi words after the name, so a Hindi one-breath request ends as "nothing heard" | Check on the real machine; `words_after_name` in the log shows how often |
| `server.py` is large and turn state is spread over flags | Tests first, full suite per PR |

## 7. Decisions for the owner

1. One-breath with the Claude engine: (a) on for both engines with the switch, or (b) only when the engine is Local. Recommended: (a).
2. Sounds on by default. Recommended: yes.

## 8. Tasks

One PR each, in this order, because all three edit `server.py`. A Haiku executor writes tests first, sees them fail, then writes code. Acceptance command for each, from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` (1022 reported passing at v0.2.2). "Calls" is the executor's tool-call limit.

| Task | Files | Must not change | Calls |
| --- | --- | --- | --- |
| T1 turn log | new `turnlog.py`, `tests/test_turnlog.py`; `server.py`, `hearing.py`, `talk.py`, `local_chat.py`, `brain.py`, `usage_log.py`, `tests/conftest.py`; `CHANGELOG.md` | `log.jsonl`, Usage tab counts, HUD messages, answers | 60 |
| T2 sounds | new `sounds.py`, `tests/test_sounds.py`; `server.py`, `settings.py`, `hud/index.html`, `tests/hud_harness.py`; `CHANGELOG.md` | endpoint timings, follow-up window, speech playback | 40 |
| T3 one-breath | `wake.py`, `server.py`, `settings.py`, `hud/index.html`, new `tests/test_one_breath.py`; fakes in `tests/test_listening.py`, `test_wake.py`, `test_talk_over.py`, `hud_harness.py`; `CHANGELOG.md` | barge-in, voice lock, time limits, existing test assertions | 70 |

T3 tests cover: name only; words after the name; "Friday" mid-sentence; switch off; Talk while the wake stream is open; talk-over; queue overflow.

Before T1, commit today's uncommitted `README.md` sections so the three PRs stay small.

## 9. Checks on the real machine

- "Friday, what time is it" in one breath, in English and in Hinglish: the whole request appears in the transcript.
- "Friday", a 3 s wait, then the request.
- Both sounds are audible, and neither appears in a transcript.
- After a day of use, `python turnlog.py --days 1` shows timings for every stage.
