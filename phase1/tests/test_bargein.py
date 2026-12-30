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


# ----- talk-over while a reply is in progress (in_reply) --------------------------

REPLY_SENTENCE = "Your meeting moves to three o'clock"


def test_in_reply_an_unnamed_request_is_ignored(name):
    assert bargein.classify("what time is it in Paris", "", False, False, in_reply=True) == "ignore"


def test_in_reply_a_quiet_phase_capture_of_the_reply_is_ignored(name):
    assert bargein.classify("meeting moves to three", REPLY_SENTENCE, False, False, in_reply=True) == "ignore"
    assert bargein.classify("Your meeting moves to three", REPLY_SENTENCE, False, False, in_reply=True) == "ignore"


def test_in_reply_a_yes_or_a_list_number_without_the_name_is_ignored(name):
    assert bargein.classify("yes please", "Should I search the web?", True, False, in_reply=True) == "ignore"
    assert bargein.classify("two", "", False, False, pick_open=True, in_reply=True) == "ignore"


def test_in_reply_stop_and_the_name_still_act(name):
    assert bargein.classify("stop", "", False, False, in_reply=True) == "stop"
    assert bargein.classify("Friday stop", "", False, False, in_reply=True) == "stop"
    assert bargein.classify("Friday", "", False, False, in_reply=True) == "name"


def test_in_reply_a_named_request_and_a_named_yes_are_still_acted_on(name):
    assert bargein.classify("Friday what is the time", "", False, False, in_reply=True) == "request"
    assert bargein.classify("Friday yes please", "Should I search the web?", True, False, in_reply=True) == "yes_no"


def test_in_reply_a_stop_word_copied_from_the_reply_is_not_a_stop(name):
    spoken = "Your meeting is at three. Thanks for asking."
    assert bargein.classify("thanks", spoken, False, False, in_reply=True) == "ignore"


def test_a_stop_word_copied_from_the_reply_is_not_a_stop_outside_a_reply(name):
    spoken = "Your meeting is at three. Thanks for asking."
    assert bargein.classify("thanks", spoken, False, True) != "stop"


# ----- the follow-up echo check ------------------------------------------------------

ECHO_SPOKEN = "the weather in London today is mild and wet"


def test_a_short_unnamed_copy_of_the_reply_is_a_reply_echo(name):
    assert bargein.is_reply_echo("mild and wet", ECHO_SPOKEN)
    assert bargein.is_reply_echo("London is mild", ECHO_SPOKEN)


def test_a_real_follow_up_question_is_not_a_reply_echo(name):
    assert not bargein.is_reply_echo("and how about Paris tomorrow", ECHO_SPOKEN)


def test_a_named_or_long_text_is_never_a_reply_echo(name):
    assert not bargein.is_reply_echo("Friday, mild and wet", ECHO_SPOKEN)
    assert not bargein.is_reply_echo("the weather in London today is mild and wet", ECHO_SPOKEN)
    assert not bargein.is_reply_echo("", ECHO_SPOKEN)


def test_a_repeated_name_the_reply_said_is_still_a_reply_echo(name):
    assert bargein.is_reply_echo("Friday today", "It is Friday today.")
    assert not bargein.is_reply_echo("Friday, what is the time", "It is Friday today.")


# ----- the stop phrase and the name, said after a few words the reply spoke -----------------

@pytest.mark.parametrize("echo_possible", [True, False])
def test_a_stop_after_reply_words_and_the_name_is_a_stop(name, echo_possible):
    spoken = "It will be wet today"
    assert bargein.classify("wet Friday stop", spoken, False, echo_possible, in_reply=True) == "stop"
    assert bargein.request_text("wet Friday stop", spoken, echo_possible) == "stop"


@pytest.mark.parametrize("echo_possible", [True, False])
def test_a_name_after_reply_words_with_nothing_after_is_a_name(name, echo_possible):
    spoken = "It will be wet today"
    assert bargein.classify("wet Friday", spoken, False, echo_possible, in_reply=True) == "name"


@pytest.mark.parametrize("echo_possible", [True, False])
def test_a_named_request_after_reply_words_keeps_the_request(name, echo_possible):
    spoken = "It will be wet today"
    assert bargein.request_text("wet Friday what time is it", spoken, echo_possible) == "what time is it"


def test_a_name_the_reply_said_does_not_start_a_request_after_reply_words(name):
    spoken = "It will be Friday, wet today"
    assert bargein.classify("wet Friday what is it", spoken, False, True, in_reply=True) == "ignore"


def test_a_named_stop_is_a_stop_even_when_the_reply_has_the_stop_word(name):
    spoken = "Please stop the car here"
    assert bargein.classify("Friday stop", spoken, False, True, in_reply=True) == "stop"


# ----- the talk-over echo strip and the interruption (Part A) ---------------------

INTERRUPT_SPOKEN = "Your meeting moves to three o'clock"


def test_strip_echo_keeps_a_real_question(name):
    assert bargein.strip_echo("what time is it in Paris", INTERRUPT_SPOKEN) == "what time is it in Paris"


def test_strip_echo_removes_a_run_of_the_replys_words_from_the_start(name):
    text = "your meeting moves to three o'clock what is the weather in Paris"
    assert bargein.strip_echo(text, INTERRUPT_SPOKEN) == "what is the weather in Paris"


def test_strip_echo_keeps_one_shared_leading_word(name):
    assert bargein.strip_echo("your plans for tomorrow", INTERRUPT_SPOKEN) == "your plans for tomorrow"


def test_interruption_keeps_a_real_question(name):
    assert bargein.interruption("what time is it in Paris", INTERRUPT_SPOKEN) == "what time is it in Paris"


def test_interruption_refuses_the_replys_own_words(name):
    assert bargein.interruption("your meeting moves to three o'clock", INTERRUPT_SPOKEN) == ""


def test_interruption_refuses_one_word_noise(name):
    assert bargein.interruption("you", INTERRUPT_SPOKEN) == ""
    assert bargein.interruption("yes", INTERRUPT_SPOKEN) == ""


def test_interruption_keeps_only_the_users_words_after_the_echo(name):
    text = "your meeting moves to three o'clock what is the weather in Paris"
    assert bargein.interruption(text, INTERRUPT_SPOKEN) == "what is the weather in Paris"


def test_interruption_keeps_a_hindi_question(name):
    assert bargein.interruption("आज मौसम कैसा है", INTERRUPT_SPOKEN) == "आज मौसम कैसा है"


def _trusted_detector(speaker, trusted):
    return bargein.BargeDetector(RATE, speaker.phase, speaker.ref, speaker.on_trigger, trusted=lambda: trusted)


def test_trusted_cancelling_uses_the_fixed_level_for_a_quieter_voice():
    """While cancelling is trusted, the residual echo is below CANCELLED_LEVEL and a voice at 0.018 triggers
    at once, with no gain samples. Without trust the loud floor (0.02) applies and it does not trigger."""
    for trusted, expected in ((True, 1), (False, 0)):
        speaker = Speaker()
        det = _trusted_detector(speaker, trusted)
        speaker.current, speaker.level = "playing", 0.03
        for _ in range(40):
            det.feed(block(0.002))              # the cancelled residual
        for _ in range(5):
            det.feed(block(0.018))              # the voice
        assert speaker.triggers == expected, trusted


def test_trusted_needs_no_gain_samples_and_keeps_loud_ratios_out_of_the_history():
    speaker = Speaker()
    det = _trusted_detector(speaker, True)
    speaker.current, speaker.level = "playing", 0.03
    for _ in range(4):
        det.feed(block(0.05))                   # loud from the first block, no history yet
    assert speaker.triggers == 1
    assert len(det.history) == 0
    assert det.trigger_ratios == []


def test_trusted_quiet_blocks_still_feed_the_history():
    speaker = Speaker()
    det = _trusted_detector(speaker, True)
    speaker.current, speaker.level = "playing", 0.03
    for _ in range(3):
        det.feed(block(0.002))
    assert len(det.history) == 3


def test_untrusted_detector_is_the_old_rule_with_the_loud_floor():
    speaker = Speaker()
    det = bargein.BargeDetector(RATE, speaker.phase, speaker.ref, speaker.on_trigger)
    speaker.current, speaker.level = "playing", 0.03
    for _ in range(40):
        det.feed(block(0.009))
    for _ in range(5):
        det.feed(block(0.012))
    assert speaker.triggers == 0


def test_trusted_capture_ends_after_a_second_of_quiet_and_reject_adds_nothing():
    speaker = Speaker()
    det = _trusted_detector(speaker, True)
    speaker.current, speaker.level = "playing", 0.03
    for _ in range(4):
        det.feed(block(0.05))
    assert det.capturing is True
    det.reject()
    assert len(det.history) == 0
    speaker.current = "quiet"
    speaker.level = 0.0
    audio = None
    for _ in range(bargein.END_QUIET_BLOCKS + 1):
        finished = det.feed(block(0.0))
        if finished is not None:
            audio = finished
    assert audio is not None and det.capturing is False


def test_trusted_floor_is_the_fixed_level_and_below_the_loud_floor():
    assert bargein.CANCELLED_LEVEL == 0.015
    assert bargein.CANCELLED_LEVEL < bargein.LOUD_FLOOR


def _late_echo(blocks_before_arrival=6, blocks=30):
    """A first sentence on a speaker heard 0.6 s late: silence at the microphone, then her own voice. The
    server says the echo could have arrived only from the 12th block (1.2 s) on."""
    speaker = Speaker(phase="playing", level=0.12)
    seen = [0]
    det = bargein.BargeDetector(RATE, speaker.phase, speaker.ref, speaker.on_trigger, arrived=lambda: seen[0] > 12)
    for i in range(blocks):
        seen[0] = i + 1
        det.feed(block(0.0005 if i < blocks_before_arrival else 0.12))
    return speaker, det


def test_a_late_echo_on_the_first_sentence_does_not_interrupt_her():
    speaker, det = _late_echo()
    assert speaker.triggers == 0
    assert max(det.history) > 0.9, "her echo's real level is learned, not the silence before it"


def test_a_voice_louder_than_her_echo_still_interrupts_after_a_late_start():
    speaker, det = _late_echo()
    for _ in range(5):
        det.feed(block(0.3))                    # well above 1.8 times the echo
    assert speaker.triggers == 1
