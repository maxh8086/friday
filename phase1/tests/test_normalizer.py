"""
Tests for the speech normaliser (normalizer.py): the rules that turn written text into words Kokoro says
correctly, the sentence splitter used for speech, the pronunciations file, and the wiring into talk.py.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_normalizer.py
"""

import logging
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import normalizer   # noqa: E402
import settings     # noqa: E402
import talk         # noqa: E402


@pytest.fixture
def pronunciations(tmp_path, monkeypatch):
    """Points the normaliser at a pronunciations file in tmp_path and returns a function that writes it."""
    path = tmp_path / "pronunciations.json"
    monkeypatch.setattr(normalizer, "PRONUNCIATIONS_FILE", path)

    def write(text):
        path.write_text(text, encoding="utf-8")
        stamp = 1_700_000_000_000_000_000 + write.count * 1_000_000_000
        write.count += 1
        os.utime(path, ns=(stamp, stamp))

    write.count = 0
    return write


# ---------------------------------------------------------------------------
# 1. Markdown
# ---------------------------------------------------------------------------
def test_fenced_code_becomes_a_note_that_it_is_on_screen():
    spoken = normalizer.speakable("Use this:\n```python\nprint('hi')\n```\nThen run it.")

    assert "print" not in spoken
    assert "The code is on screen." in spoken
    assert "*" not in spoken and "`" not in spoken


def test_headings_bullets_and_backticks_are_removed():
    assert normalizer.speakable("# Title\n- first `thing`\n* second") == "Title first thing second"


def test_emphasis_stars_and_underscores_are_removed_keeping_the_words():
    assert normalizer.speakable("This is *important* and _key_ here.") == "This is important and key here."


def test_underscores_inside_identifiers_become_a_space():
    assert normalizer.speakable("linear_model") == "linear model"
    assert normalizer.speakable("my_file name") == "my file name"


# ---------------------------------------------------------------------------
# 2. Filenames, dotted names and flags
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("written, spoken", [
    ("Open config.py now", "Open config dot pie now"),
    ("README.md", "read me dot M D"),
    ("readme.md", "read me dot M D"),
    ("notes.txt", "notes dot text"),
    ("app.js", "app dot J S"),
    ("index.ts", "index dot T S"),
    ("run.sh", "run dot S H"),
    ("data.json", "data dot jason"),
    ("ci.yaml", "ci dot yamel"),
    ("ci.yml", "ci dot yamel"),
    ("table.csv", "table dot C S V"),
    ("setup.exe", "setup dot E X E"),
    ("Edit main.py.", "Edit main dot pie."),
])
def test_file_names_say_dot_and_the_extension(written, spoken):
    assert normalizer.speakable(written) == spoken


def test_a_command_flag_is_said_in_words():
    assert normalizer.speakable("use --no-cache") == "use dash dash no cache"


def test_version_numbers_without_v_and_ip_addresses_are_not_changed():
    assert normalizer.speakable("version 1.0.3 of 10.0.0.1") == "version 1.0.3 of 10.0.0.1"


# ---------------------------------------------------------------------------
# 3. Versions and Latin abbreviations
# ---------------------------------------------------------------------------
def test_v_versions_are_spoken_with_point():
    assert normalizer.speakable("v1.0") == "version 1 point 0"
    assert normalizer.speakable("Use v1.0.3 now") == "Use version 1 point 0 point 3 now"


def test_latin_abbreviations_are_spoken_in_english():
    assert normalizer.speakable("Use tools, e.g. grep.") == "Use tools, for example grep."
    assert normalizer.speakable("It is i.e. the same.") == "It is that is the same."
    assert normalizer.speakable("cats, dogs, etc.") == "cats, dogs, and so on."


def test_dr_is_spoken_as_doctor():
    assert normalizer.speakable("Dr. Smith") == "Doctor Smith"


# ---------------------------------------------------------------------------
# 4. Big O
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("written, spoken", [
    ("O(n log n)", "big O of n log n"),
    ("O(n)", "big O of n"),
    ("O(1)", "big O of 1"),
    ("O(n^2)", "big O of n squared"),
])
def test_big_o_notation_is_spoken(written, spoken):
    assert normalizer.speakable(written) == spoken


# ---------------------------------------------------------------------------
# 5. Money, units and dates
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("written, spoken", [
    ("$5.20", "five dollars and twenty cents"),
    ("$5", "five dollars"),
    ("$1", "one dollar"),
    ("$1.01", "one dollar and one cent"),
    ("$0.50", "fifty cents"),
    ("\u20b910.50", "ten rupees and fifty paise"),
    ("\u20ac3", "three euros"),
    ("\u00a32.50", "two pounds and fifty pence"),
])
def test_money_is_spoken_in_words(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("50km", "fifty kilometers"),
    ("1 km", "one kilometer"),
    ("8GB", "eight gigabytes"),
    ("5 MB", "five megabytes"),
    ("100ms", "one hundred milliseconds"),
    ("1 s", "one second"),
    ("12 m", "twelve meters"),
    ("3 kg", "three kilograms"),
    ("50%", "fifty percent"),
    ("20\u00b0C", "twenty degrees Celsius"),
])
def test_units_after_a_number_are_spoken_in_words(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("27/12/2026", "27 December 2026"),
    ("05/03/2026", "5 March 2026"),
])
def test_dates_are_day_first(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("text", [
    "31/02/2026",
    "at 5.30 pm",
    "5:30",
    "10.0.0.1",
])
def test_invalid_dates_times_and_plain_numbers_are_not_changed(text):
    assert normalizer.speakable(text) == text


# ---------------------------------------------------------------------------
# 6. Pronunciations: shipped defaults
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("written, spoken", [
    ("sklearn", "S K learn"),
    ("scikit-learn", "sigh kit learn"),
    ("Qwen", "Kwen"),
    ("qwen3.5", "Kwen 3.5"),
    ("Qwen3.5", "Kwen 3.5"),
    ("LaTeX", "lay tek"),
    ("pytest", "pie test"),
    ("Pytest", "pie test"),
    ("kubectl", "cube control"),
    ("nginx", "engine X"),
    ("PostgreSQL", "post gres Q L"),
])
def test_shipped_defaults_are_spoken_as_set(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("text", [
    "latex gloves",
    "sklearnex",
])
def test_similar_words_are_not_changed(text):
    assert normalizer.speakable(text) == text


def test_the_shipped_pronunciations_file_exists_and_is_used():
    assert (normalizer.HERE / "pronunciations.json").exists()
    assert normalizer.PRONUNCIATIONS_FILE == normalizer.HERE / "pronunciations.json"


# ---------------------------------------------------------------------------
# 6. Pronunciations: rules of the file
# ---------------------------------------------------------------------------
def test_a_lower_case_key_matches_any_case(pronunciations):
    pronunciations('{"foo": "bar"}')

    assert normalizer.speakable("FOO foo Foo") == "bar bar bar"


def test_a_key_with_capitals_matches_that_case_only(pronunciations):
    pronunciations('{"Foo": "bar"}')

    assert normalizer.speakable("Foo foo") == "bar foo"


def test_keys_match_whole_words_only(pronunciations):
    pronunciations('{"cat": "dog"}')

    assert normalizer.speakable("concatenate cat cats") == "concatenate dog cats"


def test_the_longest_key_wins(pronunciations):
    pronunciations('{"sk": "X", "sklearn": "Y"}')

    assert normalizer.speakable("sklearn") == "Y"


def test_the_file_is_reloaded_when_its_modification_time_changes(pronunciations):
    pronunciations('{"Foo": "bar"}')
    assert normalizer.speakable("Foo") == "bar"

    pronunciations('{"Foo": "baz"}')

    assert normalizer.speakable("Foo") == "baz"


def test_a_broken_file_means_no_replacements_and_one_warning(pronunciations, caplog):
    pronunciations("{not json")

    with caplog.at_level(logging.WARNING, logger="friday"):
        assert normalizer.speakable("Qwen sklearn") == "Qwen sklearn"
        assert normalizer.speakable("Qwen sklearn") == "Qwen sklearn"

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1


def test_a_missing_file_means_no_replacements_and_one_warning(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(normalizer, "PRONUNCIATIONS_FILE", tmp_path / "absent.json")

    with caplog.at_level(logging.WARNING, logger="friday"):
        assert normalizer.speakable("Qwen") == "Qwen"
        assert normalizer.speakable("Qwen") == "Qwen"

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1


def test_rules_run_in_order_filename_before_pronunciation(pronunciations):
    pronunciations('{"README": "read me"}')

    assert normalizer.speakable("README.md") == "read me dot M D"


# ---------------------------------------------------------------------------
# Sentence splitter
# ---------------------------------------------------------------------------
def test_the_splitter_does_not_split_after_abbreviations():
    assert normalizer.split_sentences("Use e.g. this. Then stop! Ok?") == [
        "Use e.g. this.", "Then stop!", "Ok?"]
    assert normalizer.split_sentences("Dr. Smith went home. Mr. Jones stayed.") == [
        "Dr. Smith went home.", "Mr. Jones stayed."]


def test_the_splitter_keeps_abbreviations_mid_sentence_together():
    assert normalizer.split_sentences("It is i.e. the same, vs. the other, etc. done.") == [
        "It is i.e. the same, vs. the other, etc. done."]


def test_the_splitter_does_not_split_inside_a_file_name():
    assert normalizer.split_sentences("README.md is here. Next.") == ["README.md is here.", "Next."]


def test_the_splitter_returns_nothing_for_empty_text():
    assert normalizer.split_sentences("   ") == []


# ---------------------------------------------------------------------------
# Wiring into talk.py
# ---------------------------------------------------------------------------
class RecordingKokoro:
    def __init__(self):
        self.texts = []

    def create(self, text, voice=None, speed=None, lang=None):
        self.texts.append(text)
        return [0.0] * 2400, 24000


@pytest.fixture
def no_saved_preferences(tmp_path, monkeypatch):
    """Keeps the synthesis tests away from the real preferences file: settings reads a temporary one."""
    monkeypatch.setattr(settings, "PREFERENCES_FILE", tmp_path / "preferences.json")
    monkeypatch.setattr(settings, "voice_effect", lambda: "off")


def test_synthesize_local_gives_kokoro_the_normalised_text(no_saved_preferences):
    kokoro = RecordingKokoro()

    talk.synthesize_local(kokoro, "Use Qwen on sklearn.")

    assert kokoro.texts == ["Use Kwen on S K learn."]


def test_synthesize_local_speaks_the_original_if_the_normaliser_raises(no_saved_preferences, monkeypatch):

    def broken(text):
        raise RuntimeError("boom")

    monkeypatch.setattr(normalizer, "speakable", broken)
    kokoro = RecordingKokoro()

    talk.synthesize_local(kokoro, "Use Qwen on sklearn.")

    assert kokoro.texts == ["Use Qwen on sklearn."]


def test_the_system_prompt_no_longer_has_the_speech_engine_spelling_rules():
    prompt = talk.system_prompt("Friday")

    assert "speech engine" not in prompt.lower()
    assert "S K learn" not in prompt
    assert "sigh kit" not in prompt
    assert "Kwen" not in prompt
    assert "lah tek" not in prompt
    assert "Keep the real spelling" not in prompt


# ---------------------------------------------------------------------------
# Review fixes: markdown before cleaning, multiplication, Indian grouping, magnitudes, units, etc., Qwen,
# multi-dot file names, ranges, signs and version prefixes
# ---------------------------------------------------------------------------
class RecordingSoundDevice:
    def play(self, samples, rate):
        pass

    def wait(self):
        pass


def test_speak_keeps_identifiers_and_bullets_for_the_normaliser(no_saved_preferences, monkeypatch):
    kokoro = RecordingKokoro()
    monkeypatch.setattr(talk, "sd", RecordingSoundDevice())
    monkeypatch.setattr(talk.usage_log, "record", lambda *args, **kwargs: None)
    monkeypatch.setattr(talk.time, "sleep", lambda seconds: None)

    talk.speak(kokoro, "Use sklearn.linear_model.\n- first item\n- second item")

    assert kokoro.texts == ["Use S K learn.linear model.", "first item second item"]


@pytest.mark.parametrize("written, spoken", [
    ("2 * 3", "2 times 3"),
    ("2*3*4", "2 times 3 times 4"),
    ("O(n*m)", "big O of n times m"),
    ("This is *bold* text", "This is bold text"),
])
def test_multiplication_is_not_read_as_emphasis(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("\u20b91,00,000", "one hundred thousand rupees"),
    ("1,00,000 km", "one hundred thousand kilometers"),
    ("$1,000", "one thousand dollars"),
])
def test_indian_and_western_digit_grouping(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("$1.5 million", "one point five million dollars"),
    ("$5 billion", "five billion dollars"),
    ("$5M", "five million dollars"),
    ("$5k", "five thousand dollars"),
])
def test_money_magnitudes_are_said_before_the_currency(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("5-10s", "5 to ten seconds"),
    ("-5\u00b0C", "minus five degrees Celsius"),
    ("100s of files", "100s of files"),
    ("the 1990s", "the 1990s"),
    ("the '80s", "the '80s"),
])
def test_ranges_signs_and_decades_are_spoken_correctly(written, spoken):
    assert normalizer.speakable(written) == spoken


def test_a_version_after_the_word_version_is_not_repeated():
    assert normalizer.speakable("version v1.0") == "version 1 point 0"


@pytest.mark.parametrize("written, spoken", [
    ("Edit vite.config.js", "Edit vite dot config dot J S"),
    ("package.test.js", "package dot test dot J S"),
])
def test_file_names_with_more_than_one_dot_are_spoken(written, spoken):
    assert normalizer.speakable(written) == spoken


@pytest.mark.parametrize("written, spoken", [
    ("Qwen2.5", "Kwen 2.5"),
    ("Qwen3", "Kwen 3"),
    ("qwen3", "Kwen 3"),
])
def test_other_qwen_versions_are_pronounced(written, spoken):
    assert normalizer.speakable(written) == spoken


def test_etc_mid_sentence_has_no_full_stop_and_at_the_end_it_does():
    assert normalizer.speakable("Keep cats, dogs, etc. as pets.") == "Keep cats, dogs, and so on as pets."
    assert normalizer.speakable("Cats, dogs, etc. Then we left.") == "Cats, dogs, and so on. Then we left."


def test_ms_unit_and_etc_before_a_capital_still_end_sentences():
    assert normalizer.split_sentences("It took 100 ms. Then it stopped.") == [
        "It took 100 ms.", "Then it stopped."]
    assert normalizer.split_sentences("Cats, dogs, etc. Then we left.") == [
        "Cats, dogs, etc.", "Then we left."]
