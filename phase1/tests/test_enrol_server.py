"""
Tests for learning and testing the owner's voice by talking (server.py voice session, speakers.py). Built on the
listening test fixture: no microphone, speaker model, Windows Hello or data folder is used. Hello, the speaker model
and the score log are fakes or temporary files.
"""

import asyncio
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server      # noqa: E402
import speakers    # noqa: E402
import voicelock   # noqa: E402
import winhello    # noqa: E402
import google_auth # noqa: E402
from test_listening import env, run, speech, silence, TIMEOUT   # noqa: E402,F401  (the listening fixture)

MODEL = voicelock.MODEL_PATH.name
SENTENCE_1 = speakers.SENTENCES[0][0]
HINDI_START = "मेरी आवाज़ याद रखो"


def fake_embed(audio, rate):
    """Every clip is the same voice here."""
    return np.array([1.0, 1.0], dtype=np.float64)


class Hello:
    """Stands in for winhello.verify: returns `result`, and records whether it ran on a worker thread."""

    def __init__(self, result=winhello.VERIFIED):
        self.result = result
        self.calls = 0
        self.off_main_thread = []

    def __call__(self, message, runner=None):
        self.calls += 1
        self.off_main_thread.append(threading.current_thread() is not threading.main_thread())
        return self.result


@pytest.fixture
def session(env, tmp_path, monkeypatch):
    """The listening fixture, with speaker files in tmp_path, the owner's device, a fake speaker model and Hello."""
    monkeypatch.setattr(speakers, "FILE", tmp_path / "voice_owner.bin")
    monkeypatch.setattr(speakers, "SCORES", tmp_path / "voice_scores.csv")
    monkeypatch.setattr(google_auth, "protect", lambda data: bytes(b ^ 0x5A for b in data))
    monkeypatch.setattr(google_auth, "unprotect", lambda blob: bytes(b ^ 0x5A for b in blob))
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)
    monkeypatch.setattr(voicelock, "load_embedder", lambda *a, **k: fake_embed)
    hello = Hello()
    monkeypatch.setattr(winhello, "verify", hello)
    spoken = []
    env.j.speak_reply = lambda text: spoken.append(text)
    env.hello, env.spoken = hello, spoken
    return env


def owner_blocks():
    """One good sentence: 2.5 s of speech, then silence that ends the listen."""
    return speech(2.5) + silence(2.0)


def sentence_blocks():
    """A sentence of 3 s of speech, then silence: enough for the 2 s minimum."""
    return speech(3.0) + silence(2.0)


async def until(predicate, limit=TIMEOUT):
    waited = 0.0
    while not predicate() and waited < limit:
        await asyncio.sleep(0.05)
        waited += 0.05


def enrolled_print():
    return speakers.load(MODEL)


def score_rows(kind=None):
    if not speakers.SCORES.exists():
        return []
    rows = [line.split(",") for line in speakers.SCORES.read_text(encoding="utf-8").splitlines()[1:]]
    return [row for row in rows if kind is None or row[1] == kind]


def repeat_each_sentence(state):
    """The owner repeats the sentence Friday last asked for: the Nth transcription returns the Nth sentence."""
    state.transcribe_impl = lambda n: speakers.SENTENCES[(n - 1) % speakers.SESSION_COUNT][0]


# ---------- the phrase and the start ----------

def test_the_phrase_starts_enrolment_only_after_hello(session, monkeypatch):
    j = session.j

    async def no_listen(seed=None):
        return None

    monkeypatch.setattr(j, "_start_listening_soon", no_listen)   # the session is checked before its first listen

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        assert session.hello.calls == 1 and session.hello.off_main_thread == [True]
        assert j.voice_session is not None and j.voice_session["kind"] == "enrol"
        j.voice_session = None
    run(session, body)


def test_a_cancelled_hello_saves_nothing(session):
    session.hello.result = winhello.CANCELLED
    session.blocks = owner_blocks()
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
    run(session, body)

    assert j.voice_session is None and not speakers.enrolled()
    assert session.transcribe_calls == []


def test_a_cancelled_second_enrolment_keeps_the_old_print(session):
    speakers.save([np.array([1.0, 0.0])], MODEL)
    session.hello.result = winhello.CANCELLED
    session.blocks = owner_blocks()
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("remember my voice", source="typed"), TIMEOUT)
    run(session, body)

    assert j.voice_session is None
    assert enrolled_print() == pytest.approx(np.array([1.0, 0.0]))


def test_no_model_says_so_without_asking_hello(session, monkeypatch):
    monkeypatch.setattr(voicelock, "load_embedder", lambda *a, **k: None)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
    run(session, body)

    assert session.hello.calls == 0 and j.voice_session is None
    assert any("cannot learn" in text for text in session.spoken)


def test_the_speaker_model_loads_even_when_the_voice_lock_is_off(session, monkeypatch):
    monkeypatch.setattr(server.settings, "voice_lock", lambda: False)
    loads = []
    monkeypatch.setattr(voicelock, "load_embedder", lambda *a, **k: loads.append(1) or fake_embed)
    j = session.j

    async def no_listen(seed=None):
        return None

    monkeypatch.setattr(j, "_start_listening_soon", no_listen)

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        j.voice_session = None
    run(session, body)

    assert loads, "the speaker model was never loaded for enrolment"


def test_commands_work_only_on_the_personal_computer(session, monkeypatch):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
    run(session, body)

    assert session.hello.calls == 0 and j.voice_session is None


def test_a_second_start_while_a_session_runs_is_refused(session):
    j = session.j

    async def body():
        j.voice_session = {"kind": "enrol", "vectors": [], "clips": 0, "silent": 0, "tries": 0, "prompt": "",
                           "sentence": "", "embed": fake_embed, "model": MODEL, "print": None}
        first = j.voice_session
        await asyncio.wait_for(j.start_voice_session("enrol"), TIMEOUT)
        assert j.voice_session is first
        j.voice_session = None
    run(session, body)

    assert session.hello.calls == 0


# ---------- language and timing of the prompts ----------

def test_a_hindi_start_prompts_in_hindi_and_says_each_sentence_in_its_language(session, monkeypatch):
    j = session.j

    async def no_listen(seed=None):
        return None

    monkeypatch.setattr(j, "_start_listening_soon", no_listen)
    async def body():
        await asyncio.wait_for(j.handle(HINDI_START, source="typed"), TIMEOUT)
        j.voice_session = None
    run(session, body)

    assert "मेरे बाद दोहराइए" in session.spoken[0]
    assert speakers.SENTENCES[0][0] in session.spoken       # sentence 1 is English, spoken in English


def test_an_english_start_prompts_in_english(session, monkeypatch):
    j = session.j

    async def no_listen(seed=None):
        return None

    monkeypatch.setattr(j, "_start_listening_soon", no_listen)

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        j.voice_session = None
    run(session, body)

    assert any("Repeat after me" in text for text in session.spoken)
    assert all(not any("\u0900" <= ch <= "\u097f" for ch in text) for text in session.spoken)


def test_the_listen_starts_only_after_her_speech_has_finished(session, monkeypatch):
    j = session.j
    events = []
    speaking = {"on": False}

    def say(text):
        speaking["on"] = True
        time.sleep(0.2)
        speaking["on"] = False
        events.append(("said", text))

    async def record_listen(seed=None):
        events.append(("listen", speaking["on"]))

    j.speak_reply = say
    monkeypatch.setattr(j, "_start_listening_soon", record_listen)

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        j.voice_session = None
    run(session, body)

    listens = [event for event in events if event[0] == "listen"]
    assert listens and all(event[1] is False for event in listens)
    assert events[0][0] == "said"


# ---------- the five sentences ----------

def test_five_good_sentences_save_one_print(session):
    session.blocks = owner_blocks()
    repeat_each_sentence(session)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert j.voice_session is None
    assert speakers.enrolled() and enrolled_print() is not None
    assert MODEL.encode() not in speakers.FILE.read_bytes()


def test_the_owner_repeating_the_sentence_counts(session):
    session.blocks = sentence_blocks()
    repeat_each_sentence(session)
    j = session.j
    kept = []

    real_heard = j._voice_session_heard

    async def watch(heard, audio):
        kept.append(heard)
        await real_heard(heard, audio)

    j._voice_session_heard = watch

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert kept[0] == SENTENCE_1
    assert speakers.enrolled()


def test_a_short_sentence_is_asked_again(session):
    session.blocks = speech(1.0) + silence(2.0)
    session.transcribe_result = SENTENCE_1
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        await until(lambda: len(session.transcribe_calls) >= 2)
        assert len(session.transcribe_calls) >= 2, "a short sentence was not asked again"
        assert j.voice_session is None or j.voice_session["vectors"] == []
        j.voice_session = None
    run(session, body)

    assert not speakers.enrolled()


def test_rounds_that_do_not_count_end_the_session_after_the_cap(session):
    session.blocks = speech(1.0) + silence(2.0)
    session.transcribe_result = SENTENCE_1
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert j.voice_session is None and not speakers.enrolled()
    assert len(session.transcribe_calls) == speakers.MAX_TRIES


def test_stop_ends_the_session_and_keeps_the_old_print(session):
    speakers.save([np.array([1.0, 0.0])], MODEL)
    session.blocks = owner_blocks()
    session.transcribe_result = "stop"
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("enrol my voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert j.voice_session is None
    assert enrolled_print() == pytest.approx(np.array([1.0, 0.0]))


def test_a_session_answer_never_reaches_a_model_or_the_log(session, monkeypatch):
    session.blocks = owner_blocks()
    repeat_each_sentence(session)
    j = session.j
    handled, logged = [], []

    async def no_request(text, source="typed", label=None):
        handled.append(text)

    monkeypatch.setattr(j, "handle", no_request)
    monkeypatch.setattr(speakers, "log", lambda kind, value: logged.append(kind))

    async def body():
        await asyncio.wait_for(j.start_voice_session("enrol"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert handled == [] and logged == []
    assert not [line for line in j.history if line.get("who") == "you"]


def test_a_talk_over_during_the_session_is_not_a_sentence(session):
    j = session.j
    handled = []

    async def no_request(text, source="typed", label=None):
        handled.append(text)

    async def body():
        j.voice_session = {"kind": "enrol", "vectors": [], "clips": 0, "silent": 0, "tries": 0, "prompt": "",
                           "sentence": "", "embed": fake_embed, "model": MODEL, "print": None}
        await j.handle("what time is it", source="voice")
        assert j.voice_session is not None and j.voice_session["vectors"] == []
        j.voice_session = None
    run(session, body)


def test_typed_message_and_cancel_end_the_session_with_nothing_saved(session, monkeypatch):
    j = session.j

    async def no_request(text, source="typed", label=None):
        return None

    monkeypatch.setattr(j, "handle", no_request)

    async def body():
        for action in (lambda: j.typed_request("hello"), lambda: j.cancel(), lambda: j.set_mute(True),
                       lambda: j.reset_voice_lock(), lambda: j.leave_questions()):
            j.voice_session = {"kind": "enrol", "vectors": [np.ones(2)], "clips": 0, "silent": 0, "tries": 0,
                               "prompt": "", "sentence": "", "embed": fake_embed, "model": MODEL, "print": None}
            j.muted = False
            await asyncio.wait_for(action(), TIMEOUT)
            assert j.voice_session is None
    run(session, body)

    assert not speakers.enrolled()


def test_a_refused_listen_ends_the_session(session):
    j = session.j

    async def body():
        j.voice_session = {"kind": "enrol", "vectors": [], "clips": 0, "silent": 0, "tries": 0, "prompt": "",
                           "sentence": "", "embed": fake_embed, "model": MODEL, "print": None}
        j.muted = True
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        j.muted = False
    run(session, body)

    assert j.voice_session is None and not speakers.enrolled()


# ---------- testing voices (Task 3) ----------

def test_testing_another_voice_logs_other_and_needs_no_hello(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(4.0) + silence(2.0)
    session.transcribe_result = ""              # any words: the clip counts because it has speech
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("test this voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert session.hello.calls == 0
    assert len(score_rows("other")) == speakers.SESSION_COUNT
    assert score_rows("owner") == []


def test_testing_my_voice_needs_hello(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.hello.result = winhello.CANCELLED
    session.blocks = speech(4.0) + silence(2.0)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("test my voice", source="typed"), TIMEOUT)
    run(session, body)

    assert session.hello.calls == 1 and j.voice_session is None
    assert score_rows("owner") == []


def test_testing_my_voice_logs_five_owner_scores(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(4.0) + silence(2.0)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("test my voice", source="typed"), TIMEOUT)
        await until(lambda: j.voice_session is None)
    run(session, body)

    assert len(score_rows("owner")) == speakers.SESSION_COUNT
    assert not [row for row in score_rows() if row[2] == ""]


def test_testing_needs_an_enrolled_print(session):
    session.blocks = speech(4.0) + silence(2.0)
    j = session.j

    async def body():
        await asyncio.wait_for(j.handle("test this voice", source="typed"), TIMEOUT)
    run(session, body)

    assert j.voice_session is None and session.hello.calls == 0 and score_rows() == []


def test_a_spoken_request_logs_its_score_and_still_runs(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    async def body():
        j._next_trigger = "wake"
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert len(score_rows("request")) == 1
    assert {"who": "you", "text": "what time is it"} in [
        {k: line[k] for k in ("who", "text")} for line in j.history if line.get("type") == "transcript"]


def test_a_talk_button_round_logs_nothing(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert score_rows("request") == []


def test_a_talk_over_round_logs_nothing(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "stop"
    j = session.j

    async def body():
        j._next_trigger = "barge"
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert score_rows("request") == []


def test_report_says_how_many_more_scores_are_needed(session):
    for value in (0.7, 0.6, 0.8):
        speakers.log("owner", value)
    speakers.log("request", 0.4)
    text = speakers.report()
    assert "owner: 3 rows" in text and "request: 1 rows" in text
    assert "Need 17 more owner and 20 more other" in text


# ---------- the offer, Delete, the HUD's last client (Task 4) ----------

def test_the_offer_is_made_once(session):
    j = session.j

    async def body():
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        first = j.asks.current()
        j.asks.expire(first["id"])                               # no answer: the question runs out
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None, "the offer was made twice"
        assert first is not None and first["kind"] == "enrol_offer"
    run(session, body)


def test_no_offer_when_enrolled(session):
    speakers.save([np.array([1.0, 0.0])], MODEL)
    j = session.j

    async def body():
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None
    run(session, body)


def test_no_offer_without_the_speaker_model(session, monkeypatch):
    monkeypatch.setattr(voicelock, "load_embedder", lambda *a, **k: None)
    j = session.j

    async def body():
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None
    run(session, body)


def test_the_first_spoken_request_brings_the_offer(session):
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert j.asks.current() is not None and j.asks.current()["kind"] == "enrol_offer"


def test_the_offer_is_in_hindi_for_a_hindi_request(session):
    j = session.j

    async def body():
        await asyncio.wait_for(j._offer_enrolment(True), TIMEOUT)
    run(session, body)

    assert any("\u0900" <= ch <= "\u097f" for ch in j.asks.current()["text"])


def test_yes_to_the_offer_starts_enrolment_after_hello(session, monkeypatch):
    j = session.j

    async def no_listen(seed=None):
        return None

    monkeypatch.setattr(j, "_start_listening_soon", no_listen)

    async def body():
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        asked = j.asks.current()
        await asyncio.wait_for(j._answer_ask(asked, "yes"), TIMEOUT)
        await until(lambda: j.voice_session is not None)
        assert session.hello.calls == 1
        assert j.voice_session is not None and j.voice_session["kind"] == "enrol"
        j.voice_session = None
    run(session, body)


def test_no_to_the_offer_is_not_asked_again_this_start(session):
    j = session.j

    async def body():
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        asked, answer = j.asks.take("no")                 # the reply closes the question, as in the listen path
        reply, _, _ = await asyncio.wait_for(j._answer_ask(asked, answer), TIMEOUT)
        assert reply and session.hello.calls == 0 and j.voice_session is None
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None
    run(session, body)


def test_delete_needs_hello(session):
    speakers.save([np.array([1.0, 0.0])], MODEL)
    j = session.j

    async def body():
        session.hello.result = winhello.CANCELLED
        await asyncio.wait_for(j.delete_voice(), TIMEOUT)
        assert speakers.enrolled() and session.hello.calls == 1
        session.hello.result = winhello.VERIFIED
        await asyncio.wait_for(j.delete_voice(), TIMEOUT)
        assert not speakers.enrolled()
    run(session, body)


def test_the_last_hud_client_leaving_ends_an_open_session(session):
    j = session.j
    ws = object()

    async def body():
        j.clients = {ws}
        j.voice_session = {"kind": "enrol", "vectors": [], "clips": 0, "silent": 0, "tries": 0, "prompt": "",
                           "sentence": "", "embed": fake_embed, "model": MODEL, "print": None}
        j.client_left(ws)
    run(session, body)

    assert j.voice_session is None and not j.clients
    assert not speakers.enrolled()


# ---------- review fixes: the offer waits, errors never lose a request, follow-ups are scored ----------

def test_the_offer_does_not_supersede_an_open_reminder_question(session):
    import reminders
    j = session.j
    draft = reminders.draft_from("drink water", "in 10 minutes", "remind me to drink water in 10 minutes")

    async def body():
        assert draft is not None, "the reminder draft did not parse"
        j._ask_reminder(draft, "remind me to drink water in 10 minutes", False)
        reminder = j.asks.current()
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current()["id"] == reminder["id"], "the offer replaced the reminder question"
        assert j.enrol_offer_done is False
        asked, answer = j.asks.take("yes")
        reply, _, _ = await asyncio.wait_for(j._answer_ask(asked, answer), TIMEOUT)
        assert answer == "yes" and reply and reply != "Not set."
    run(session, body)


def test_the_offer_waits_while_a_pick_or_a_listen_or_a_busy_turn_is_open(session):
    j = session.j

    async def body():
        j.pick = {"action": "x", "rows": [], "at": time.monotonic()}
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None and j.enrol_offer_done is False
        j.pick = None
        j.busy = True
        await asyncio.wait_for(j._offer_enrolment(False), TIMEOUT)
        assert j.asks.current() is None and j.enrol_offer_done is False
        j.busy = False
    run(session, body)


def test_a_failed_request_score_does_not_lose_the_request(session, monkeypatch, caplog):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    def refuse(kind, value):
        raise PermissionError("the score log is locked")

    monkeypatch.setattr(speakers, "log", refuse)

    async def body():
        j._next_trigger = "wake"
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert {"who": "you", "text": "what time is it"} in [
        {k: line[k] for k in ("who", "text")} for line in j.history if line.get("type") == "transcript"]
    assert any("request score not logged" in record.getMessage() for record in caplog.records)


def test_a_failed_offer_does_not_lose_the_request(session, monkeypatch):
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    async def broken(hindi=False):
        raise RuntimeError("the offer broke")

    monkeypatch.setattr(j, "_offer_enrolment", broken)

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert {"who": "you", "text": "what time is it"} in [
        {k: line[k] for k in ("who", "text")} for line in j.history if line.get("type") == "transcript"]


def test_a_follow_up_round_logs_its_request(session):
    speakers.save([np.array([1.0, 1.0])], MODEL)
    session.blocks = speech(2.0) + silence(2.0)
    session.transcribe_result = "what time is it"
    j = session.j

    async def body():
        j.follow_up_round = True
        j.window_started = time.monotonic()
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        await until(lambda: not j.busy)
    run(session, body)

    assert len(score_rows("request")) == 1


def test_no_prompt_or_sentence_names_friday():
    """Friday must not hear her own prompts or sentences as her name (that would wake her)."""
    texts = list(speakers.PROMPTS.values())
    spoken = [text for pair in texts for text in pair.values()]
    spoken += [text for text, _ in speakers.SENTENCES]
    for text in spoken:
        lowered = text.lower()
        assert "friday" not in lowered and "फ्राइडे" not in text and "फ्राइ" not in text, text
