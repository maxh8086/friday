# A short "yes" from another voice must not confirm (v0.2.68)

**Status:** approved by the owner on 30 December 2026, **not reviewed** (no EGM review). **Built in v0.2.68.** Checked against the code on 31 December 2026. The gap was found by reading
the code and has not been reproduced by voice.

## The gap

`voicelock.VoiceLock.accepts` passes every clip with under 1 second of speech unless it says "Friday". A plain "yes" is
usually that short, so during a locked conversation another person's "yes" can answer Friday's open question. After the
lock ends, whoever says "Friday" next gets a new lock and can answer a question that is still open.

A wrong "yes" can send a web search or a question to Claude, change mail (the mail group and follow-up questions), or
delete remembered facts ("Forget this?"). Portfolio confirmation (v0.2.64, another branch) uses the same ask store.
The HUD's buttons, typed answers and background command approval are not affected.

## Rule

When a question is opened while the voice lock holds a print, a copy of that print stays with the question, in memory
only. A **spoken yes** to it counts only when the clip matches that copy and either has at least 1 s of speech or says
the name ("Friday, yes" / "Friday, हाँ").

Otherwise nothing runs: the question stays open, and Friday says once per question
"Say 'Friday, yes', or tap Yes." / "'Friday, हाँ' कहिए, या Yes दबाइए।" ("Forget this?" has no button, so it says only
"Say 'Friday, yes'.")

- "No" and "stop" are accepted from anyone, as before.
- No copy (voice lock off, no speaker model, question asked by typed text or the Talk button): behaviour is unchanged.
- A typed "yes" or a Talk-button round is accepted: that person is at the computer.
- Every spoken route is covered: the follow-up window, a listen round, and a named "yes" over the reply.

## Limits

- A noise filter, not security: a recording or a similar voice can pass.
- The owner's own short "yes" now needs the name or the button.
- Whether "Friday, yes" (often under 1 s) matches reliably is **not measured**. Try it by voice before release.
- Speaker profiles stage 3 (V.3) replaces this for private things with a saved owner print.
