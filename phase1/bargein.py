"""
Talking over Friday: while a reply is spoken, the microphone is still heard. A voice that is clearly louder
than the reply's own echo starts a capture; the captured words are then sorted by classify() into a stop,
a yes or no to an open question, a request, or noise that is ignored.

The detector works on 0.1 s blocks. Phase and echo level come from the speaker (Friday.speak), so the
echo of the reply is never taken for a voice. Nothing here logs what was heard.
"""

import collections
import difflib
import re

import numpy as np

import mute_command
import pause_words
import wake
import websearch

LOUD_FLOOR = 0.02            # a block must be above this to be loud while speaking
CANCELLED_LEVEL = 0.015      # while cancelling is proven (echo.trusted), this fixed level replaces the echo estimate
GAIN_REF_FLOOR = 0.02        # the reply must be playing this loud before its echo is measured
QUIET_TRIGGER_RMS = 0.015    # after the reply: two blocks above this start a capture
PRE_ROLL_BLOCKS = 8          # audio kept from before a trigger
GAIN_HISTORY = 30            # non-loud echo ratios remembered (kept across replies)
MIN_GAIN_SAMPLES = 5         # no trigger until this many echo ratios are known
LOUD_WINDOW = 5              # the last playing blocks checked for loudness
LOUD_NEEDED = 4              # this many loud blocks of the window trigger a capture
QUIET_NEEDED = 2             # consecutive loud blocks after the reply trigger a capture
END_QUIET_BLOCKS = 10        # 1.0 s below the capture's threshold ends it
MAX_CAPTURE_BLOCKS = 150     # 15 s at most
WORD_RUN = 3                 # an echo run of this many copied words is dropped
ECHO_SHARE = 0.6             # this share of words copied from the reply is an echo
FOLLOWUP_ECHO_MAX_WORDS = 5  # a follow-up with no name this short, mostly in the reply just spoken, is an echo

NOISE = {"", "you", "thank you", "bye", "thanks for watching"}
STOP_PHRASES = ("stop", "stop it", "stop talking", "ok stop", "okay stop", "please stop", "wait",
                "hold on", "quiet", "be quiet", "shut up", "enough", "thats enough", "thats all",
                "never mind", "thanks", "ruko", "रुको", "bas", "बस", "chup", "चुप",
                "रुक", "रुक जाओ", "रुक जा", "ruk", "ruk jao", "ruk ja",              # stop and hold: cut the reply
                "बस करो", "bas karo", "चुप हो जाओ", "chup ho jao", "चुप रहो", "chup raho")   # stop and close
SEARCH_WORDS = ("ok", "okay", "search")


def _rms(samples):
    return float(np.sqrt(np.mean(np.square(samples)))) if len(samples) else 0.0


DEVANAGARI_WORD = "\u0900-\u0963\u0966-\u097F"   # Devanagari letters, vowel signs and digits; the danda (U+0964, U+0965) is punctuation


def normalize(text):
    """Lower case words without punctuation: "That's enough!" becomes ["thats", "enough"]. Devanagari is kept,
    vowel signs included ("हाँ" stays whole); the Hindi full stop is dropped like other punctuation."""
    text = (text or "").lower().replace("\u2019", "'").replace("'", "")
    return " ".join("".join(ch if (ch.isalnum() or ch == " " or ("\u0900" <= ch <= "\u097f" and ch not in "\u0964\u0965"))
                            else " " for ch in text).split()).split()


STOP_WORDS = [tuple(normalize(phrase)) for phrase in sorted(STOP_PHRASES, key=len, reverse=True)]


class BargeDetector:
    """Finds a voice over the reply. feed(block) returns the captured audio when a capture ends, else None."""

    def __init__(self, rate, phase, ref, on_trigger, trusted=None, arrived=None):
        self.rate = rate
        self.phase = phase              # () -> "playing", "tail" or "quiet"
        self.ref = ref                  # () -> the highest 0.1 s level played in the last 0.6 s
        self.on_trigger = on_trigger    # () -> None; sets the hold, nothing else
        self.trusted = trusted          # () -> True while the echo cancelling is proven (echo.trusted), else None
        self.arrived = arrived          # () -> True once this sentence's echo can have reached the microphone, else None
        self.history = collections.deque(maxlen=GAIN_HISTORY)   # echo ratios rms / ref
        self.loud = collections.deque(maxlen=LOUD_WINDOW)       # loud flags of the last playing blocks
        self.pre = collections.deque(maxlen=PRE_ROLL_BLOCKS)    # (block, phase) before a trigger
        self.trigger_ratios = []        # ratios of the loud blocks behind the last trigger
        self.quiet_run = 0
        self.capturing = False
        self.capture = []
        self.capture_peak = 0.0
        self.capture_quiet = 0
        self.trigger_phase = None       # the phase when the last capture was triggered
        self.aborts = 0                 # counts abort() calls: a capture heard before an abort is dropped
        self.capture_gen = 0            # the abort count when the last capture was triggered
        self.threshold = None           # the loud threshold the last playing block was judged by (None: no estimate)
        self.stats = None               # talk-over numbers of the reply playing now (take_stats)

    def feed(self, block):
        block = np.asarray(block, np.float32)
        rms = _rms(block)
        if self.capturing:
            return self._capture(block, rms)
        phase = self.phase()
        if phase == "playing":
            triggered = self._playing(rms)
            self._count(rms, triggered)
        elif phase == "quiet":
            triggered = self._quiet(rms)
        else:                           # tail: the last of the reply, nothing triggers
            self.loud.clear()
            self.quiet_run = 0
            triggered = False
        if triggered:
            self._start(phase, block, rms)
        else:
            self.pre.append((block, phase))
        return None

    def _count(self, rms, triggered):
        """Numbers of the playing reply for the log (take_stats): never words or audio."""
        if self.stats is None:
            self.stats = {"blocks": 0, "peak": -1.0, "threshold": None, "loud": 0, "triggered": False}
        stats = self.stats
        stats["blocks"] += 1
        if rms > stats["peak"]:
            stats["peak"], stats["threshold"] = rms, self.threshold
        stats["loud"] = max(stats["loud"], sum(self.loud))
        stats["triggered"] = stats["triggered"] or triggered

    def take_stats(self):
        """The talk-over numbers since the last call: blocks, peak, threshold of the peak block, most loud blocks in
        one window, triggered. None when no playing block was seen. Taking them resets them."""
        stats, self.stats = self.stats, None
        return stats

    def _playing(self, rms):
        ref = self.ref()
        if self.trusted and self.trusted():
            # The echo is cancelled and proven so: what is left of it is below CANCELLED_LEVEL, and a louder block
            # is a voice. No echo estimate is needed, so loud blocks do not feed the gain history.
            self.threshold = CANCELLED_LEVEL
            loud = rms > CANCELLED_LEVEL
            if loud:
                self.loud.append(True)
                return sum(self.loud) >= LOUD_NEEDED
        else:
            gain = max(self.history) if len(self.history) >= MIN_GAIN_SAMPLES else None
            self.threshold = max(LOUD_FLOOR, 1.8 * gain * ref) if gain is not None else None
            loud = gain is not None and rms > self.threshold
            if loud:
                self.loud.append(True)
                self.trigger_ratios.append(rms / max(ref, GAIN_REF_FLOOR))
                self.trigger_ratios = self.trigger_ratios[-LOUD_WINDOW:]
                return sum(self.loud) >= LOUD_NEEDED
        self.loud.append(False)
        self.trigger_ratios = []
        if ref > GAIN_REF_FLOOR and (self.arrived is None or self.arrived()):   # before that, quiet is not her echo
            self.history.append(rms / ref)
        return False

    def _quiet(self, rms):
        self.loud.clear()
        self.quiet_run = self.quiet_run + 1 if rms > QUIET_TRIGGER_RMS else 0
        return self.quiet_run >= QUIET_NEEDED

    def _start(self, phase, block, rms):
        if phase == "playing":
            pre = [item for item, _ in self.pre]          # the reply's own echo is kept: it is the context
        else:
            pre = [item for item, was in self.pre if was != "playing"]
        self.capture = pre + [block]
        self.capture_peak = max([rms] + [_rms(item) for item in pre])
        self.capture_quiet = 0
        self.capturing = True
        self.trigger_phase = phase
        self.capture_gen = self.aborts
        if phase != "playing":
            self.trigger_ratios = []    # only the echo of a reply that is playing is a gain sample
        self.pre.clear()
        self.quiet_run = 0
        self.loud.clear()
        self.on_trigger()

    def _capture(self, block, rms):
        self.capture.append(block)
        self.capture_peak = max(self.capture_peak, rms)
        threshold = max(wake.SPEECH_RMS, 0.15 * self.capture_peak)
        self.capture_quiet = self.capture_quiet + 1 if rms < threshold else 0
        if self.capture_quiet >= END_QUIET_BLOCKS or len(self.capture) >= MAX_CAPTURE_BLOCKS:
            audio = np.concatenate(self.capture)
            self.capture = []
            self.capturing = False
            return audio
        return None

    def reject(self):
        """The capture was not a request: its loud levels become part of the echo history."""
        self.history.extend(self.trigger_ratios)
        self.trigger_ratios = []

    def abort(self):
        """Drop any capture in progress (the reply was stopped or cancelled)."""
        self.capture = []
        self.capturing = False
        self.capture_quiet = 0
        self.aborts += 1


class Ear:
    """The microphone's ear for the wake loop: the barge-in detector while Friday speaks (or is capturing),
    otherwise the ordinary utterance detector. barged is True when the returned audio is a barge-in."""

    def __init__(self, utterance_detector, barge, active, scan=None):
        self.detector = utterance_detector
        self.barge = barge
        self.active = active
        self.barged = False
        self.scan = scan              # (block) -> None, called with each block first (the stop-sound scan); None: no scan

    def feed(self, block):
        if self.scan is not None:
            self.scan(block)
        if self.barge.capturing or self.active():
            audio = self.barge.feed(block)
            if audio is None:
                return None
            self.barged = True
            return audio
        return self.detector.feed(block)


def _contiguous_prefix(words, spoken):
    """The longest run at the start of words that appears, in order, inside the spoken words."""
    best = 0
    for size in range(1, len(words) + 1):
        run = words[:size]
        if any(spoken[i:i + size] == run for i in range(len(spoken) - size + 1)):
            best = size
        else:
            break
    return best


_WORD_PART = rf"(?:[^\W_]|[{DEVANAGARI_WORD}])+"
TOKEN = re.compile(rf"{_WORD_PART}(?:['\u2019]{_WORD_PART})*")
GREETINGS = ("hey", "ok", "okay", "hi")


def _tokens(text):
    """The (start, end) of each word of text, apostrophes kept inside a word."""
    return [(m.start(), m.end()) for m in TOKEN.finditer(text or "")]


def _name_words():
    """The wake name as normalized words."""
    names = {normalize(wake.name())[0]} if normalize(wake.name()) else set()
    names.update(normalize(hindi)[0] for hindi in wake.HINDI_NAMES if normalize(hindi))   # "फ्राइडे" from the multilingual model
    return names


def _name_after_reply_words(words, start, spoken_words, names):
    """The index of the wake name when the reply never said the name and every word before it (from start) is a word
    the reply spoke: "wet Friday stop" with "wet" in the reply. The name then starts the request. None otherwise."""
    if any(w in names for w in spoken_words):
        return None                                  # the reply said the name: a name in the text is not settled here
    for index in range(start, len(words)):
        if words[index] in names:
            return index if all(w in spoken_words for w in words[start:index]) else None
    return None


def _request_start(text, spoken, echo_possible):
    """Where the request starts in text. When echo_possible, a leading run of the reply's words is dropped
    first (whether or not the name was heard); then the name after reply words only, a greeting and the wake name
    ("Hey Friday," or "Friday stop"). Returns (words, start): the normalized words of text and the index of the
    first word of the request."""
    words = [normalize(text[s:e])[0] for s, e in _tokens(text)]
    spoken_words = normalize(spoken)
    start = 0
    if echo_possible:
        run = _contiguous_prefix(words, spoken_words)
        if run >= WORD_RUN:
            start = run
    names = _name_words()
    named_at = _name_after_reply_words(words, start, spoken_words, names)
    if named_at is not None:
        start = named_at
    if start + 1 < len(words) and words[start] in GREETINGS and words[start + 1] in names:
        start += 1
    if start < len(words) and words[start] in names:
        start += 1
    return words, start


def request_text(text, spoken, echo_possible):
    """The request as it was said: the text after the leading echo of the reply, a greeting and the wake name."""
    _, start = _request_start(text, spoken, echo_possible)
    spans = _tokens(text)
    if start >= len(spans):
        return ""
    return (text or "")[spans[start][0]:].strip()


def strip_echo(text, spoken):
    """The text after the reply's own words at its start: a run of two or more words that appears, in order, in the
    spoken words. One shared leading word is not an echo and stays. Returns the text, stripped."""
    spans = _tokens(text)
    words = [normalize(text[start:end])[0] for start, end in spans]
    run = _contiguous_prefix(words, normalize(spoken))
    if run < 2:
        return (text or "").strip()
    if run >= len(spans):
        return ""
    return (text or "")[spans[run][0]:].strip()


def interruption(text, spoken):
    """What a talk-over said that may be a request: the text after any echo of the reply. "" when it is noise, when
    fewer than two words are left, or when most of its words are copied from the reply just spoken."""
    if " ".join(normalize(text)) in NOISE:
        return ""
    core = strip_echo(text, spoken)
    words = normalize(core)
    if len(words) < 2:
        return ""
    if _copied_share(words, normalize(spoken)) >= ECHO_SHARE:
        return ""
    return core


def _stop_match(words, spoken_words, named=False):
    """True when the words end with a stop phrase and the words before it are the reply's own. A stop phrase whose
    words are all copied from the reply just spoken is an echo of the reply, not a stop, unless the wake name was
    said (named): then the phrase follows the name and is a stop."""
    for phrase in STOP_WORDS:
        size = len(phrase)
        if tuple(words[-size:]) == phrase and all(w in spoken_words for w in words[:-size]):
            if not named and spoken_words and all(w in spoken_words for w in phrase):
                continue
            return True
    return False


def _copied_share(words, spoken_words):
    """The share of words that sit in runs of two or more words copied, in order, from the reply."""
    matched = sum(block.size for block in difflib.SequenceMatcher(None, words, spoken_words).get_matching_blocks()
                  if block.size >= 2)
    return matched / len(words) if words else 0.0


def is_reply_echo(text, spoken):
    """A follow-up with no name, at most FOLLOWUP_ECHO_MAX_WORDS words, most of whose words are in the reply just
    spoken: the reply's own tail heard again, not a request. A name in the text makes it a request."""
    if wake.heard_wake_word(text) and not wake.heard_wake_word(spoken):
        return False                                 # a name the reply did not say makes it a request
    words = normalize(text)
    if not words or len(words) > FOLLOWUP_ECHO_MAX_WORDS:
        return False
    spoken_words = set(normalize(spoken))
    if not spoken_words:
        return False
    return sum(w in spoken_words for w in words) / len(words) >= ECHO_SHARE


def reply_share(text, spoken):
    """Share (0..1) of the transcript's normalized words that also occur in the reply just spoken. None when the
    transcript or the spoken text has no words. Used for the turn record's reply_echo (words are never stored)."""
    words = normalize(text)
    spoken_words = set(normalize(spoken))
    if not words or not spoken_words:
        return None
    return sum(w in spoken_words for w in words) / len(words)


def word_overlap(a, b):
    """Jaccard overlap of two word sets (0..1). Both empty gives 0.0. Used for the turn record's repeat_prev."""
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def classify(text, spoken, question_open, echo_possible, pick_open=False, in_reply=False):
    """Sort a barge-in capture: "ignore", "name", "stop", "yes_no", or "request".
    spoken is the last two sentences of the reply; echo_possible is True when the capture began while it played.
    pick_open: a numbered "which one?" question is open (it is being read), so a lone number is a request.
    in_reply: the reply is in progress (any pause included). Then only a stop phrase or the name acts: an unnamed
    request, a yes or no and a list number are ignored."""
    from brain import is_close_command, parse_background_command   # the same commands the wake path knows
    import conversations
    raw = normalize(text)
    if " ".join(raw) in NOISE:
        return "ignore"
    spoken_words = normalize(spoken)
    named = wake.heard_wake_word(text) and not wake.heard_wake_word(spoken)
    all_words, start = _request_start(text, spoken, echo_possible)
    words = all_words[start:]
    if named and not words:
        return "name"
    if words and mute_command.phrase(" ".join(words)) is not None:
        return "request"                             # "mute yourself" over the reply is answered (mute_command.py)
    if in_reply and not named:
        if pause_words.is_pause(text, question_open):
            return "stop"                            # a pause word cuts the reply and keeps the window (pause_words.py)
        return "stop" if _stop_match(words, spoken_words) else "ignore"
    if pick_open and not named and conversations.parse_choice(" ".join(words)) is not None:
        return "request"                             # "two" answers the list being read: it is not noise
    if echo_possible and not named:
        if not words or (len(words) <= 2 and all(w in spoken_words for w in words)):
            return "ignore"
    if _stop_match(words, spoken_words, named):
        return "stop"
    core = " ".join(words)
    if question_open and core not in SEARCH_WORDS and websearch.answer_kind(core):
        return "yes_no"
    if named:
        return "request"
    if echo_possible and words and _copied_share(words, spoken_words) >= ECHO_SHARE:
        return "ignore"
    if len(words) < 2 and not (is_close_command(core) or parse_background_command(core)):
        return "ignore"
    return "request"
