"""
Unit tests for the end-to-end voice tools in tests/e2e: the word error rate scorer, the Hinglish
scoring command with no clips, and the first-audio benchmark with no llama-server.

Pure and offline: no models are loaded, no audio device is opened, no network is used.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_e2e_tools.py
"""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE / "e2e"))

import scoring            # noqa: E402
import score_hinglish     # noqa: E402
import bench_first_audio  # noqa: E402
import local_chat         # noqa: E402


# ---------------------------------------------------------------------------
# scoring.word_error_rate
# ---------------------------------------------------------------------------
def test_identical_text_has_no_errors():
    assert scoring.word_error_rate("what time is it", "what time is it") == 0.0


def test_one_substituted_word_in_three_is_a_third():
    assert scoring.word_error_rate("open the door", "open a door") == pytest.approx(1 / 3)


def test_a_missing_word_counts_as_a_deletion():
    assert scoring.word_error_rate("turn on the light", "turn on light") == pytest.approx(0.25)


def test_an_extra_word_counts_as_an_insertion_over_the_expected_count():
    assert scoring.word_error_rate("what time is it", "what time is it now") == pytest.approx(0.25)


def test_case_and_punctuation_are_ignored():
    assert scoring.word_error_rate("What time is it?", "what time, is it") == 0.0


def test_nothing_heard_is_a_full_error():
    assert scoring.word_error_rate("one two", "") == pytest.approx(1.0)


def test_devanagari_is_kept_and_compared_word_by_word():
    expected = "मेरा Python code चल नहीं रहा है"
    heard = "मेरा python code चल नहीं रहा"
    assert scoring.word_error_rate(expected, heard) == pytest.approx(1 / 7)


def test_a_different_devanagari_word_is_an_error_not_stripped():
    assert scoring.word_error_rate("नमस्ते", "नमस्कार") == pytest.approx(1.0)


def test_empty_expected_text_is_refused():
    with pytest.raises(ValueError):
        scoring.word_error_rate("   ", "anything")


# ---------------------------------------------------------------------------
# score_hinglish.py with no clips
# ---------------------------------------------------------------------------
def test_no_clips_prints_how_to_add_them_and_exits_zero(tmp_path, capsys):
    clips = tmp_path / "clips"
    clips.mkdir()
    code = score_hinglish.main(clips)
    out = capsys.readouterr().out
    assert code == 0
    assert "clips" in out
    assert ".txt" in out
    assert ".wav" in out


def test_missing_clips_folder_also_exits_zero(tmp_path, capsys):
    assert score_hinglish.main(tmp_path / "absent") == 0
    assert "clips" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# bench_first_audio.py with no llama-server
# ---------------------------------------------------------------------------
def test_five_fixed_prompts():
    assert len(bench_first_audio.PROMPTS) == 5
    assert all(isinstance(prompt, str) and prompt for prompt in bench_first_audio.PROMPTS)


def test_median_of_five_times():
    assert bench_first_audio.median_ms([300, 100, 500, 200, 400]) == 300


def test_no_llama_server_says_so_and_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(local_chat, "status", lambda: {"running": False, "models": [], "message": "down"})
    code = bench_first_audio.main()
    out = capsys.readouterr().out
    assert code == 0
    assert "llama-server" in out
