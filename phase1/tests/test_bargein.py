"""
Tests for bargein.py: talking over Friday while it speaks. The detector hears the microphone in 0.1 s
blocks; the phase (playing, tail, quiet) and the echo level come from the speaker, here faked.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_bargein.py
"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein  # noqa: E402

RATE = 16000
BLOCK = np.ones(RATE // 10, np.float32)   # 0.1 s


def block(level):
    return (BLOCK * level).astype(np.float32)


class Speaker:
    """A fake speaker: the phase and the played level are set by the test."""

    def __init__(self, phase="quiet", level=0.0):
        self.current = phase
        self.level = level
        self.triggers = 0

    def phase(self):
        return self.current

    def ref(self):
        return self.level

    def on_trigger(self):
        self.triggers += 1


def detector(speaker):
    return bargein.BargeDetector(RATE, speaker.phase, speaker.ref, speaker.on_trigger)


def warm_up(det, speaker, level=0.1, blocks=6):
    """Steady echo of the reply: it must never be taken for speech."""
    speaker.current, speaker.level = "playing", level
    for _ in range(blocks):
        assert det.feed(block(level)) is None
    return det


def test_silence_then_steady_echo_never_triggers():
    speaker = Speaker()
    det = detector(speaker)
    speaker.current, speaker.level = "quiet", 0.0
    for _ in range(5):
        det.feed(block(0.0))
    warm_up(det, speaker, level=0.1, blocks=40)

    assert speaker.triggers == 0


def test_louder_speech_over_the_echo_triggers():
    speaker = Speaker()
    det = warm_up(detector(speaker), speaker, level=0.1)
    for _ in range(4):
        det.feed(block(0.5))

    assert speaker.triggers == 1
    assert det.capturing and det.trigger_phase == "playing"


def test_no_trigger_before_five_echo_blocks_are_known():
    speaker = Speaker()
    det = detector(speaker)
    speaker.current, speaker.level = "playing", 0.1
    for _ in range(4):
        det.feed(block(0.5))

    assert speaker.triggers == 0


def test_quiet_phase_triggers_after_two_loud_blocks():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)
    det.feed(block(0.02))
    assert speaker.triggers == 0
    det.feed(block(0.02))

    assert speaker.triggers == 1
    assert det.trigger_phase == "quiet"


def test_tail_never_triggers():
    speaker = Speaker(phase="tail")
    det = detector(speaker)
    for _ in range(10):
        det.feed(block(0.9))

    assert speaker.triggers == 0


def test_capture_ends_after_one_second_of_quiet():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)
    det.feed(block(0.2))
    det.feed(block(0.2))
    audio = None
    for _ in range(10):
        got = det.feed(block(0.0))
        if got is not None:
            audio = got
    assert audio is not None
    assert len(audio) >= 12 * RATE // 10
    assert det.capturing is False


def test_capture_is_capped_at_fifteen_seconds():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)
    det.feed(block(0.2))
    det.feed(block(0.2))
    audio = None
    for _ in range(200):
        got = det.feed(block(0.2))
        if got is not None:
            audio = got
            break
    assert audio is not None
    assert len(audio) <= 151 * RATE // 10


def test_abort_drops_the_capture():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)
    det.feed(block(0.2))
    det.feed(block(0.2))
    det.abort()

    assert det.capturing is False
    assert det.feed(block(0.0)) is None


def test_reject_adds_the_trigger_level_to_the_history():
    speaker = Speaker()
    det = warm_up(detector(speaker), speaker, level=0.1)
    for _ in range(4):
        det.feed(block(0.5))
    det.abort()
    before = max(det.history)
    det.reject()

    assert max(det.history) > before


def test_ear_hands_over_to_the_old_detector_when_not_speaking():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)
    fed = []

    class Old:
        def feed(self, value):
            fed.append(value)
            return None

    ear = bargein.Ear(Old(), det, active=lambda: False)
    ear.feed(block(0.0))

    assert len(fed) == 1 and ear.barged is False


def test_ear_marks_barged_when_a_capture_finishes():
    speaker = Speaker(phase="quiet")
    det = detector(speaker)

    class Old:
        def feed(self, value):
            return None

    ear = bargein.Ear(Old(), det, active=lambda: True)
    ear.feed(block(0.2))
    ear.feed(block(0.2))
    utterance = None
    for _ in range(10):
        got = ear.feed(block(0.0))
        if got is not None:
            utterance = got
    assert utterance is not None
    assert ear.barged is True


# ----- classify ------------------------------------------------------------------

@pytest.fixture
def name():
    import wake
    return wake


def test_classify_ignores_noise_words(name):
    for text in ("", "you", "Thank you.", "bye", "Thanks for watching"):
        assert bargein.classify(text, "", False, False) == "ignore"


def test_classify_named_with_nothing_else_is_name(name):
    assert bargein.classify("Friday", "", False, False) == "name"


def test_classify_drops_an_echo_copied_from_the_speech(name):
    spoken = "the weather in London today is mild and wet"
    assert bargein.classify("the weather in London today", spoken, False, True) == "ignore"


def test_classify_stop_words(name):
    assert bargein.classify("stop", "", False, False) == "stop"
    assert bargein.classify("Please stop.", "", False, False) == "stop"
    assert bargein.classify("hold on", "", False, False) == "stop"
    assert bargein.classify("that's enough", "", False, False) == "stop"


def test_classify_stop_after_words_from_the_speech(name):
    spoken = "Your meeting moves to three"
    assert bargein.classify("your meeting moves to three stop", spoken, False, True) == "stop"


def test_classify_yes_over_an_open_question(name):
    assert bargein.classify("yes please", "Should I search the web?", True, False) == "yes_no"


def test_classify_bare_ok_is_not_a_yes_to_a_search(name):
    assert bargein.classify("okay", "Should I search the web?", True, False) != "yes_no"


def test_classify_named_request(name):
    assert bargein.classify("Friday what is the time", "", False, False) == "request"


def test_classify_echo_mostly_copied_is_ignored(name):
    spoken = "one two three four five six seven"
    assert bargein.classify("two three four five", spoken, False, True) == "ignore"


def test_classify_one_word_is_ignored(name):
    assert bargein.classify("hmm", "", False, False) == "ignore"


def test_classify_a_real_sentence_is_a_request(name):
    assert bargein.classify("what time is it in Paris", "", False, False) == "request"


REPLY = "Should I search the web for the weather?"


def test_classify_echo_then_name_and_stop_is_a_stop(name):
    assert bargein.classify("Should I search the web for the weather? Friday, stop.", REPLY, True, True) == "stop"


def test_classify_echo_then_name_alone_is_name(name):
    assert bargein.classify("Should I search the web for the weather? Friday", REPLY, True, True) == "name"


def test_classify_name_then_stop_without_a_comma_is_a_stop(name):
    assert bargein.classify("Friday stop", "", False, False) == "stop"


def test_request_text_drops_the_echo_and_the_name_and_keeps_the_words(name):
    assert bargein.request_text("Should I search the web for the weather? Yes, please.", REPLY, True) == "Yes, please."
    assert bargein.request_text("Friday, what time is it", "", False) == "what time is it"
    assert bargein.request_text("Hey Friday.", "", False) == ""


def test_classify_and_request_text_keep_the_phrase_when_no_echo_fits(name):
    assert bargein.request_text("Thanks a lot", "Should I search the web?", True) == "Thanks a lot"
