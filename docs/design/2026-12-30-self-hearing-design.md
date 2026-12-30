# Friday hearing itself (PLAN item V.5)

**Status:** written 30 December 2026, not reviewed. **Step 1 is built** (v0.2.59), approved by the user. Steps 2 and 3 are not approved.

## Problem

Friday takes its own voice as the user talking: it stops mid-reply, answers itself and starts again. Turn log, 28 to
30 December (numbers only): 23 replies cut by talk-over, 10 of 25 turns on 30 December against 11 of 90 on the 29th.

## What Friday does today

- A sound over the reply **pauses** speech (`hold`). If it is rejected as noise, the sentence is played again from its
  start. So pause-and-carry-on already exists.
- A rejected capture is heard a second time; two or more words that are not mostly copied from the reply cut the reply
  and start a new turn (`_handle_barge`, `bargein.interruption`).
- After a sentence, Friday treats the speaker as silent after `TAIL_SECONDS` = 0.2 s.
- There is no echo cancellation. `bargein.py` estimates echo from loudness only, and only while a sentence is playing.

## Test, 30 December

28 s of Friday's voice played on the laptop's output (a Bluetooth soundbar, voice `hf_alpha`, current volume) and
recorded with its microphone. A second computer voice was added to the recording afterwards at the user's usual
loudness. The recording was deleted after the test.

- **Delay from playing to hearing: 694 ms** (697 to 701 ms in separate stretches).
- **Tail:** with the 0.2 s allowance her own voice would trigger after 8 of 8 sentences; 0.5 s: 7 of 8; 0.8 s: 0 of 8.
- **WebRTC echo cancellation** (`pywebrtc-audio` 0.2.0, Apache-2.0, 0.5 MB), Friday's voice alone:

| | Talk-over triggers | Its own words heard by small.en |
|---|---|---|
| No cancellation | 8 | 69 of 79 |
| Cancellation, reference not aligned | 7 | 42 of 79 |
| Cancellation, reference aligned to the delay | 0 | 0 of 79 |

- **Second voice over it**, best single setting (reference moved 574 ms, noise suppression on, trigger level 0.01):
  both spoken lines noticed, 8 of 11 words heard, no trigger on Friday alone. Pass mark was 70% of words.

**This is a narrow pass.** One recording, one speaker, one volume; a computer voice mixed in afterwards, not a person in
the room; the setting was chosen after seeing the results; other settings missed one line or both. The delay was
measured with a full-duplex stream, not with Friday's own `sd.play` path.

Measured afterwards with Friday's own path (`sd.play`, wait for the length, `sd.stop`), six sentences: she is still
heard 0.27 to 0.46 s after the sentence counts as finished. So 0.2 s is too short, and 0.9 s leaves margin.

## Design

Three steps, each usable alone, built in this order.

### Step 1: cover the speaker delay (no new package)

- `TAIL_SECONDS` 0.2 → 0.9 s.
- The follow-up listen after a reply starts no sooner than the same 0.9 s after the last sentence.
- Cost: a word said within 0.9 s after a sentence may be missed. A longer remark is noticed a moment late. With the
  usual 0.5 to 1.0 s pause between sentences, talk-over works mainly while she is speaking.
- With sounds on, the first follow-up window chimes when Friday can hear: the sound, then 0.5 s for the speaker, then the
  microphone (asked for by the user during the build).
- Later, the value comes from the measured delay (step 2) instead of a constant.

Check: the tail test above; then by ear, a long reply with nobody speaking is not cut.

### Step 2: echo cancellation

- New `phase1/echo.py`. Reference: the samples Friday hands to `sd.play`, resampled to 16 kHz, with their start time.
- Delay: found by matching the microphone against the reference during the first sentence, kept per output device,
  measured again when the device changes. No good match: Friday behaves as after step 1.
- Microphone blocks go through `AudioProcessor` (echo cancellation, high pass, noise suppression) in 10 ms frames
  before the talk-over detector, the voice check and transcription.
- While cancelling, the talk-over detector uses a fixed level in place of its echo estimate. The level is set from a
  test with the user's own voice.
- The package is pinned and optional: missing or failing, Friday runs without it.

### Step 3: cut only on good evidence, and resume in place

- A reply is cut for a new request only when the cancelled signal holds a voice and the words are not from the reply.
  Stop phrases and the name work as today.
- After a false alarm, speech resumes from where it paused, not from the start of the sentence.

## Pass mark before steps 2 and 3 are accepted

On the user's speakers, with the user's voice:

1. Ten sentences played with nobody speaking: no reply cut.
2. Ten interruptions spoken over Friday: at least eight noticed, and the request understood.

## If it fails

1. **Only the name interrupts:** while speaking, only "Friday" or "Friday, stop" act.
2. **Another canceller:** SpeexDSP, or the Windows one (which may not work with a Bluetooth speaker). Each tested first.
3. **No building:** "Interrupt by talking" off, Esc or Stop to cut a reply; wired headphones remove the echo.

## Not in this design

Friday's own voice print (V.6), speaker profiles, meetings, and listening for the name while Friday is silent.
