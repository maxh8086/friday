"""
Hinglish hearing with Gemma (hearing.py, used by talk.transcribe) and the Ollama model it keeps loaded.

Gemma hears every spoken request while listening is English and Hindi. Silence is found first by the VAD,
Gemma gets only clips with speech, and any failure falls back to the English model (small.en).
Fake Ollama, fake VAD and fake Whisper: no network, no model, no audio device.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hinglish_gemma.py
"""

import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hearing      # noqa: E402
import local_chat   # noqa: E402
import research     # noqa: E402
import settings     # noqa: E402
import talk         # noqa: E402

GEMMA = settings.DEFAULT_LOCAL_MODEL
QWEN = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
REPLY = "मेरा Python code चल नहीं रहा है"


class Segment:
    def __init__(self, text):
        self.text = text


class FakeWhisper:
    """Stands in for small.en: records each call and returns the text it was given."""

    def __init__(self, text="english words"):
        self.text = text
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return iter([Segment(self.text)]), None


class FakeOllama:
    """Stands in for local_chat.request. Chats get `reply` (or raise `error`); every path is recorded."""

    def __init__(self, reply=REPLY, error=None):
        self.reply = reply
        self.error = error
        self.paths = []
        self.bodies = []
        self.timeouts = []

    def __call__(self, path, body=None, timeout=10):
        self.paths.append(path)
        self.timeouts.append(timeout)
        if path in ("/models/load", "/models/unload"):
            return {}
        self.bodies.append(body)
        if self.error is not None:
            raise self.error
        return {"choices": [{"message": {"role": "assistant", "content": self.reply}}]}


def clip(seconds):
    return np.zeros(int(talk.SAMPLE_RATE * seconds), dtype=np.float32)


@pytest.fixture
def ears(monkeypatch, tmp_path):
    """Speech is detected unless state.speech is False. Ollama is state.ollama. Hinglish is on."""
    state = SimpleNamespace(speech=True, ollama=FakeOllama(), whisper=FakeWhisper())
    monkeypatch.setattr(hearing, "has_speech", lambda audio: state.speech)
    monkeypatch.setattr(local_chat, "request", lambda path, body=None, timeout=10: state.ollama(path, body, timeout))
    monkeypatch.setattr(talk.usage_log, "record", lambda *args, **kwargs: None)
    monkeypatch.setattr(hearing, "_warned", set())
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "no_hearing_words.txt")   # the owner's file is never read
    settings.save_listen_language("en+hi")
    return state


# ----- Gemma hears speech ----------------------------------------------------

def test_speech_goes_to_gemma_and_its_text_is_returned(ears):
    text = talk.transcribe(ears.whisper, clip(2))

    assert text == REPLY
    assert ears.whisper.calls == []
    assert len(ears.ollama.bodies) == 1


def test_the_request_uses_gemma_the_hinglish_prompt_and_the_chat_settings(ears):
    talk.transcribe(ears.whisper, clip(2))

    body = ears.ollama.bodies[0]
    assert ears.ollama.paths == ["/v1/chat/completions"]
    assert body["model"] == GEMMA
    audio, text = body["messages"][0]["content"]
    assert audio["type"] == "input_audio" and audio["input_audio"]["format"] == "wav"
    assert audio["input_audio"]["data"]
    assert text == {"type": "text", "text": hearing.PROMPT}
    assert "images" not in body["messages"][0]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stream"] is False
    assert body["temperature"] == 0
    assert "keep_alive" not in body and "options" not in body and "think" not in body


def test_the_prompt_asks_for_devanagari_and_verbatim_text():
    assert "verbatim" in hearing.PROMPT
    assert "Devanagari" in hearing.PROMPT
    assert "Latin letters" in hearing.PROMPT
    assert "Do not translate" in hearing.PROMPT


def test_gemma_gets_eight_seconds_at_most(ears):
    talk.transcribe(ears.whisper, clip(2))

    assert ears.ollama.timeouts[-1] == hearing.TIMEOUT_SECONDS == 8


def test_the_speech_check_runs_on_the_clip(ears, monkeypatch):
    seen = []
    monkeypatch.setattr(hearing, "has_speech", lambda audio: seen.append(len(audio)) or True)

    talk.transcribe(ears.whisper, clip(2))

    assert seen == [int(talk.SAMPLE_RATE * 2)]


# ----- silence --------------------------------------------------------------

def test_silence_gives_empty_text_and_no_request(ears):
    ears.speech = False

    assert talk.transcribe(ears.whisper, clip(2)) == ""
    assert ears.ollama.bodies == []
    assert ears.whisper.calls == []


# ----- fallback to small.en ---------------------------------------------------

def assert_fell_back_to_small_en(ears, text):
    assert text == "english words"
    assert ears.whisper.calls[-1]["language"] == "en"


def test_ollama_down_falls_back_to_small_en(ears):
    ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_a_missing_model_falls_back_to_small_en(ears):
    ears.ollama = FakeOllama(error=local_chat.LocalError(f"The model {GEMMA} isn't installed."))

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_a_slow_gemma_falls_back_to_small_en(ears):
    # request() turns a socket timeout into a LocalError; the 8 s limit is what makes it happen.
    ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))
    assert ears.ollama.timeouts[ears.ollama.paths.index("/v1/chat/completions")] == 8


def test_an_unexpected_error_falls_back_to_small_en(ears):
    ears.ollama = FakeOllama(error=ValueError("bad audio"))

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_a_reply_that_repeats_the_prompt_falls_back(ears):
    ears.ollama = FakeOllama(reply="Transcribe this audio verbatim. The speaker is Indian and may mix Hindi and English.")

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_a_reply_longer_than_eight_words_a_second_falls_back(ears):
    ears.ollama = FakeOllama(reply=" ".join(["शब्द"] * 20))   # 20 words for a 1 s clip: far too long

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(1.0)))


def test_eight_words_a_second_is_still_accepted(ears):
    ears.ollama = FakeOllama(reply=" ".join(["शब्द"] * 8))

    assert talk.transcribe(ears.whisper, clip(1.0)) == " ".join(["शब्द"] * 8)


def test_quotes_and_tool_markup_are_stripped(ears):
    ears.ollama = FakeOllama(reply='"नमस्ते"')
    assert talk.transcribe(ears.whisper, clip(2)) == "नमस्ते"

    ears.ollama = FakeOllama(reply="<|tool_call>x<tool_call|>नमस्ते")
    assert talk.transcribe(ears.whisper, clip(2)) == "नमस्ते"


def test_an_empty_reply_falls_back_to_small_en(ears):
    ears.ollama = FakeOllama(reply="<|tool_call>x<tool_call|>")     # markup only: nothing left after cleaning

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_each_failure_type_is_warned_once(ears, caplog):
    ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))

    with caplog.at_level(logging.WARNING, logger="friday"):
        talk.transcribe(ears.whisper, clip(2))
        talk.transcribe(ears.whisper, clip(2))

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "Gemma" in r.getMessage()]
    assert len(warnings) == 1


def test_a_different_failure_is_warned_too(ears, caplog):
    with caplog.at_level(logging.WARNING, logger="friday"):
        ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))
        talk.transcribe(ears.whisper, clip(2))
        ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama took too long to answer."))
        talk.transcribe(ears.whisper, clip(2))
        talk.transcribe(ears.whisper, clip(2))

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "Gemma" in r.getMessage()]
    assert len(warnings) == 2
    assert "took too long" in warnings[1].getMessage()


def test_a_failed_request_asks_for_a_reload_of_gemma(ears, monkeypatch):
    reloads = []
    monkeypatch.setattr(hearing, "preload", lambda: reloads.append(1))
    ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))

    talk.transcribe(ears.whisper, clip(2))

    assert reloads == [1]


# ----- routing rules ----------------------------------------------------------

def test_english_only_setting_never_calls_gemma(ears):
    settings.save_listen_language("en")

    assert talk.transcribe(ears.whisper, clip(2)) == "english words"
    assert ears.ollama.bodies == []
    assert ears.ollama.paths == []
    assert ears.whisper.calls[-1]["language"] == "en"


def test_wake_check_never_calls_gemma(ears):
    assert talk.transcribe(ears.whisper, clip(2), "wake") == "english words"
    assert ears.ollama.bodies == []
    assert ears.whisper.calls[-1]["language"] == "en"


def test_short_clip_is_empty_without_any_check(ears, monkeypatch):
    monkeypatch.setattr(hearing, "has_speech", lambda audio: pytest.fail("no VAD for a short clip"))

    assert talk.transcribe(ears.whisper, clip(0.3)) == ""
    assert ears.ollama.bodies == []


def test_one_usage_record_per_hearing(ears, monkeypatch):
    records = []
    monkeypatch.setattr(talk.usage_log, "record", lambda *args, **kwargs: records.append(args))

    talk.transcribe(ears.whisper, clip(2))

    assert len(records) == 1
    assert records[0][:2] == ("whisper", "local")


# ----- keeping Gemma loaded -----------------------------------------------------

def test_preload_loads_gemma_with_the_chat_context(ears):
    hearing._preload()

    assert ears.ollama.paths == ["/models/load"]


def test_preload_request_matches_the_hearing_settings(monkeypatch):
    sent = []
    monkeypatch.setattr(local_chat, "request", lambda path, body=None, timeout=10: sent.append((path, body)) or {})
    settings.save_listen_language("en+hi")

    hearing._preload()

    path, body = sent[0]
    assert path == "/models/load"
    assert body == {"model": GEMMA}


def test_preload_does_nothing_for_english_only(monkeypatch):
    started = []
    monkeypatch.setattr(hearing.threading, "Thread", lambda **kwargs: started.append(kwargs) or SimpleNamespace(start=lambda: None))
    settings.save_listen_language("en")

    hearing.preload()

    assert started == []


def test_preload_runs_in_a_background_thread(monkeypatch):
    started = []
    monkeypatch.setattr(hearing, "_loading", False)
    monkeypatch.setattr(hearing.threading, "Thread", lambda **kwargs: started.append(kwargs) or SimpleNamespace(start=lambda: None))
    settings.save_listen_language("en+hi")

    hearing.preload()

    assert len(started) == 1
    assert started[0]["target"] == hearing._preload
    assert started[0]["daemon"] is True


def test_only_one_preload_runs_at_a_time(monkeypatch):
    started = []
    monkeypatch.setattr(hearing, "_loading", False)
    monkeypatch.setattr(hearing.threading, "Thread", lambda **kwargs: started.append(kwargs) or SimpleNamespace(start=lambda: None))
    settings.save_listen_language("en+hi")

    hearing.preload()
    hearing.preload()
    hearing.preload()

    assert len(started) == 1


def test_a_finished_preload_lets_the_next_one_start(ears, monkeypatch):
    monkeypatch.setattr(hearing, "_loading", True)

    hearing._preload()                     # the load ends (here: a fake Ollama answer)

    assert hearing._loading is False


def test_switching_models_does_not_unload_gemma_while_hinglish_is_on(ears, tmp_path):
    chat = local_chat.LocalChat()
    chat.loaded_model = GEMMA

    chat.switch_to(QWEN)

    assert ears.ollama.paths.count("/models/unload") == 0


def test_switching_models_still_unloads_other_models(ears):
    chat = local_chat.LocalChat()
    chat.loaded_model = QWEN

    chat.switch_to(GEMMA)

    assert ears.ollama.paths == ["/models/unload"]


def test_switching_away_from_gemma_unloads_it_when_listening_is_english_only(ears):
    settings.save_listen_language("en")
    chat = local_chat.LocalChat()
    chat.loaded_model = GEMMA

    chat.switch_to(QWEN)

    assert ears.ollama.paths == ["/models/unload"]


def test_research_does_not_unload_gemma_while_hinglish_is_on(monkeypatch):
    posts = []
    monkeypatch.setattr(research, "post", lambda path, body, timeout=300: posts.append(body["model"]) or {})
    settings.save_listen_language("en+hi")

    research.unload(GEMMA)
    research.unload(QWEN)

    assert posts == [QWEN]


# ----- the English model is the only one loaded -------------------------------

def test_load_whisper_loads_only_the_english_model(monkeypatch):
    names = []

    class Model(FakeWhisper):
        pass

    def factory(name, device="cpu", compute_type="default", **kwargs):
        names.append(name)
        return Model()

    monkeypatch.setattr(talk, "WhisperModel", factory)
    monkeypatch.setenv("FRIDAY_DEVICE", "cpu")

    model, device = talk.load_whisper()

    assert names == [talk.WHISPER_MODEL] == ["small.en"]
    assert device == "CPU"
    assert not hasattr(model, "multilingual")
    assert not hasattr(talk, "MULTILINGUAL_MODEL")


# ----- Gemma busy: hearing steps aside while a reply is generated ---------------

def test_gemma_generating_makes_the_clip_go_to_small_en_at_once(ears):
    with hearing.generating(GEMMA):
        assert hearing.busy() is True
        assert talk.transcribe(ears.whisper, clip(2)) == "english words"

    assert ears.ollama.paths == []
    assert ears.whisper.calls[-1]["language"] == "en"
    assert hearing.busy() is False


def test_busy_hearing_returns_none_without_a_warning(ears, caplog):
    with caplog.at_level(logging.WARNING, logger="friday"):
        with hearing.generating(GEMMA):
            assert hearing.transcribe(clip(2)) is None

    assert ears.ollama.paths == []
    assert not [r for r in caplog.records if "Gemma" in r.getMessage()]


def test_another_model_generating_does_not_make_hearing_step_aside(ears):
    with hearing.generating(QWEN):
        assert hearing.busy() is False
        assert talk.transcribe(ears.whisper, clip(2)) == REPLY


def test_local_chat_marks_gemma_busy_during_its_request(ears, monkeypatch):
    during = []

    def fake_request(path, body=None, timeout=10):
        if path == "/v1/chat/completions":
            during.append(hearing.busy())
            return {"choices": [{"message": {"role": "assistant", "content": "Hello"}}]}
        return {"done": True}

    monkeypatch.setattr(local_chat, "request", fake_request)

    local_chat.LocalChat().ask("hi", "You are helpful.", GEMMA)

    assert during == [True]
    assert hearing.busy() is False


def test_research_marks_gemma_busy_during_its_call(ears, monkeypatch):
    during = []

    def fake_post(path, body, timeout=300):
        if path == "/v1/chat/completions":
            during.append(hearing.busy())
            return {"choices": [{"message": {"role": "assistant", "content": "a draft"}}]}
        return {"done": True}

    monkeypatch.setattr(research, "post", fake_post)
    monkeypatch.setattr(settings, "research_search_model", lambda: GEMMA)
    monkeypatch.setattr(settings, "research_refine_model", lambda: QWEN)

    research.run("a topic")

    assert during == [True]
    assert hearing.busy() is False


def test_a_failed_gemma_call_brings_the_count_back_down(ears):
    with pytest.raises(ValueError):
        with hearing.generating(GEMMA):
            raise ValueError("ollama broke")

    assert hearing.busy() is False


def test_a_failed_local_chat_call_brings_the_count_back_down(ears):
    ears.ollama = FakeOllama(error=local_chat.LocalError("Ollama isn't running. Start Ollama and try again."))

    with pytest.raises(local_chat.LocalError):
        local_chat.LocalChat().ask("hi", "You are helpful.", GEMMA)

    assert hearing.busy() is False


def test_a_vad_failure_falls_back_to_small_en(ears, monkeypatch):
    def broken_vad(audio):
        raise RuntimeError("vad broke")

    monkeypatch.setattr(hearing, "has_speech", broken_vad)
    monkeypatch.setattr(hearing, "preload", lambda: None)

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))
    assert ears.ollama.bodies == []


# ----- prompt, NOSPEECH and the echo check --------------------------------------

def test_the_prompt_tells_gemma_to_answer_nospeech_when_there_is_no_speech():
    assert "output exactly NOSPEECH" in hearing.PROMPT
    assert "Never guess or make up words" in hearing.PROMPT


def test_nospeech_reply_means_no_speech_and_no_fallback(ears):
    ears.ollama = FakeOllama(reply="NOSPEECH")

    assert talk.transcribe(ears.whisper, clip(2)) == ""
    assert ears.whisper.calls == []


def test_nospeech_is_matched_without_case_or_punctuation(ears):
    ears.ollama = FakeOllama(reply=" nospeech. ")

    assert talk.transcribe(ears.whisper, clip(2)) == ""


def test_a_reply_that_copies_the_word_list_falls_back(ears):
    ears.ollama = FakeOllama(reply="train test split, model, API, GitHub, reminder")

    assert_fell_back_to_small_en(ears, talk.transcribe(ears.whisper, clip(2)))


def test_echo_check_needs_five_words_in_a_row_from_the_prompt(ears):
    assert hearing._echoes("Transcribe this audio verbatim, the speaker")
    assert not hearing._echoes("train test split model and more")
    assert not hearing._echoes("मेरा Python code चल नहीं रहा है")


# ----- the owner's words (data/hearing_words.txt, patched here) -----------------

def test_without_the_words_file_the_prompt_is_the_plain_one(ears):
    assert hearing.prompt() == hearing.PROMPT


def test_owner_words_are_added_before_the_last_sentence(ears, tmp_path, monkeypatch):
    words = tmp_path / "words.txt"
    words.write_text("# one per line\nSanskrit\n\nkhaana\n", encoding="utf-8")
    monkeypatch.setattr(hearing, "WORDS_FILE", words)

    assert hearing.prompt() == hearing.PROMPT.replace(
        "Output only the transcript.", "Also: Sanskrit, khaana. Output only the transcript.")


def test_a_words_file_with_only_comments_gives_the_plain_prompt(ears, tmp_path, monkeypatch):
    words = tmp_path / "words.txt"
    words.write_text("# nothing yet\n\n", encoding="utf-8")
    monkeypatch.setattr(hearing, "WORDS_FILE", words)

    assert hearing.prompt() == hearing.PROMPT


def test_at_most_sixty_owner_words_are_used(ears, tmp_path, monkeypatch):
    words = tmp_path / "words.txt"
    words.write_text("\n".join(f"word{i}" for i in range(70)), encoding="utf-8")
    monkeypatch.setattr(hearing, "WORDS_FILE", words)

    text = hearing.prompt()
    assert "word59" in text and "word60" not in text


@pytest.mark.parametrize("encoding", ["cp1252", "utf-16"])
def test_a_words_file_that_is_not_utf8_gives_the_plain_prompt(ears, tmp_path, monkeypatch, encoding):
    words = tmp_path / "words.txt"
    words.write_bytes("# café words\nSanskrit\nkhaana\n".encode(encoding))   # 'é' is not valid UTF-8 in cp1252
    monkeypatch.setattr(hearing, "WORDS_FILE", words)

    assert hearing.prompt() == hearing.PROMPT


def test_a_utf8_bom_is_dropped_so_a_first_line_comment_stays_out(ears, tmp_path, monkeypatch):
    words = tmp_path / "words.txt"
    words.write_bytes(b"\xef\xbb\xbf# one per line\nSanskrit\n")
    monkeypatch.setattr(hearing, "WORDS_FILE", words)

    assert hearing.prompt() == hearing.PROMPT.replace(
        "Output only the transcript.", "Also: Sanskrit. Output only the transcript.")
