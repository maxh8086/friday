"""
Pause words: a word such as "wait", "ruko" or "sorry" said over Friday's reply, or in the follow-up window, pauses her
instead of ending the conversation. The pause stops the speech; the follow-up window stays open so the user can add
or correct. "no" and "nahi" pause only when no yes/no question or pick is open. "bas", "chup", "thanks", "never mind"
and "bye" are not here: they still end as before.

is_pause matches a whole short utterance made only of pause words and harmless fillers ("arey", "ok", "haan"),
with or without the wake name. is_resume matches the fast-path phrases that carry on a paused reply.
"""

import re

import wake

PAUSE_SILENCE_SECONDS = 3.0     # after a pause, Friday waits this long for the next words; silence resumes the reply

# Pause units, longest first so "hold on" and "no no" match before their parts. Each is a tuple of words.
PAUSE_UNITS = (
    ("arey", "ruko"), ("are", "ruko"), ("अरे", "रुको"), ("hold", "on"), ("ek", "minute"), ("एक", "मिनट"),
    ("ek", "second"), ("one", "second"), ("no", "no"), ("रुक", "जाओ"), ("रुक", "जा"), ("ruk", "jao"), ("ruk", "ja"),
    ("wait",), ("stop",), ("ruko",), ("रुको",), ("रुक",), ("ruk",), ("sorry",), ("no",), ("nahi",), ("नहीं",),
)
YES_NO_UNITS = frozenset({("no", "no"), ("no",), ("nahi",), ("नहीं",)})
FILLERS = frozenset({"arey", "are", "अरे", "ok", "okay", "haan", "हाँ", "please", "यार", "yaar", "अब", "ab"})
LEADING_FILLERS = frozenset({"sorry", "ok", "okay", "haan", "हाँ", "सॉरी", "please"})

RESUME_PHRASES = frozenset({
    "continue", "carry on", "go on", "go ahead", "please continue", "resume", "keep going", "as you were saying",
    "aage bolo", "aage batao", "bolo", "haan bolo", "boliye", "jaari rakho", "chalu rakho", "theek hai bolo",
    "आगे बोलो", "आगे बताओ", "बोलो", "हाँ बोलो", "जारी रखो",
})


def _tokens(text):
    """The cleaned words of a request, the wake name removed: lower case, punctuation dropped, Devanagari kept."""
    core = wake.strip_name(text or "").lower().replace("\u2019", "'")
    core = re.sub(r"[^a-z' \u0900-\u0963\u0966-\u097F]", " ", core)
    return core.split()


def is_pause(text, question_open=False):
    """True when the whole utterance is pause words (and fillers). "no" and "nahi" count only when no yes/no
    question or pick is open. A pause word inside a longer sentence does not count ("wait, what time is it")."""
    tokens = _tokens(text)
    units = []
    i = 0
    while i < len(tokens):
        for unit in PAUSE_UNITS:
            if tuple(tokens[i:i + len(unit)]) == unit:
                units.append(unit)
                i += len(unit)
                break
        else:
            if tokens[i] in FILLERS:
                i += 1
                continue
            return False
    if not units:
        return False
    if all(unit in YES_NO_UNITS for unit in units) and question_open:
        return False
    return True


def is_resume(text):
    """True when the words are a resume phrase, with a leading "sorry", "ok" or "haan" allowed. Only the fast path:
    anything looser is for the picker (intent.py)."""
    tokens = _tokens(text)
    while tokens and tokens[0] in LEADING_FILLERS:
        if " ".join(tokens) in RESUME_PHRASES:
            return True
        tokens = tokens[1:]
    return " ".join(tokens) in RESUME_PHRASES


class Kept:
    """The unspoken part of a reply a pause cut. sentences: what was not spoken, in order. generation_cut: the model
    had not finished, so its rest must be asked for again. question: the request the reply answers."""

    def __init__(self, sentences=(), generation_cut=False, question="", spoken="", stored=None, heard=""):
        self.sentences = list(sentences)
        self.generation_cut = bool(generation_cut)
        self.question = question or ""
        self.spoken = spoken or ""      # what was spoken in full before the cut: the model continues after it
        self.stored = stored            # (conversation id, turn index) of the reply as stored, or None (conversations.py)
        self.heard = heard or ""        # what was spoken of that reply: all of it, also for a private reply


def silence_passed(last_words_at, now, seconds=PAUSE_SILENCE_SECONDS):
    """True when the user has been silent for `seconds` since their last words (monotonic seconds)."""
    return now - last_words_at >= seconds


def continue_prompt(question, said):
    """The request to the engine after a cut reply that had not finished: continue it from where it stopped."""
    return ("Friday was interrupted while answering the request below and was silent for a while. Continue the "
            "answer from where it stopped, saying only the rest and not repeating what was already said.\n"
            f"Request: {question}\nSaid so far: {said}")


INTERRUPTED_NOTE = ("(Friday was interrupted while answering the last request and that reply is dropped. "
                    "Answer the request below as new.)")


def interrupted_text(text):
    """The request as the engine gets it after a cut reply was dropped: a short note, then the user's words."""
    return f"{INTERRUPTED_NOTE} {text}"
