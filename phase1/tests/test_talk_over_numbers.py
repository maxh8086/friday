"""
Talk-over numbers (bargein.BargeDetector.take_stats, server.talk_over_line).

While a reply plays, the detector counts its blocks, the highest block level and the threshold that block met, the
most loud blocks in one window and whether a capture was triggered. The numbers are logged once when the reply's
speech ends. Only numbers: never words or audio. No threshold or trigger changes.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_talk_over_numbers.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein  # noqa: E402
import server   # noqa: E402
from test_bargein import Speaker, block, detector, warm_up  # noqa: E402

KEYS = {"blocks", "peak", "threshold", "loud", "triggered"}


def test_no_stats_before_a_playing_block():
    speaker = Speaker()
    det = detector(speaker)
    speaker.current = "quiet"
    det.feed(block(0.0))
    assert det.take_stats() is None


def test_stats_count_the_playing_blocks_and_then_reset():
    speaker = Speaker()
    det = warm_up(detector(speaker), speaker, level=0.1, blocks=6)
    stats = det.take_stats()

    assert set(stats) == KEYS
    assert stats["blocks"] == 6
    assert stats["triggered"] is False
    assert det.take_stats() is None          # taken: reset until the next playing block


def test_peak_block_carries_the_threshold_it_met():
    speaker = Speaker()
    det = warm_up(detector(speaker), speaker, level=0.1, blocks=6)
    det.take_stats()
    speaker.current, speaker.level = "playing", 0.1
    det.feed(block(0.15))                    # the highest block, below the loud threshold (about 0.18)
    stats = det.take_stats()

    assert stats["peak"] == pytest.approx(0.15, abs=1e-6)
    assert stats["threshold"] == pytest.approx(0.18, abs=1e-3)
    assert stats["loud"] == 0


def test_threshold_is_none_without_a_gain_estimate():
    speaker = Speaker()
    det = detector(speaker)
    speaker.current, speaker.level = "playing", 0.1
    det.feed(block(0.3))
    stats = det.take_stats()

    assert stats["threshold"] is None
    assert stats["triggered"] is False


def test_a_loud_talk_over_is_counted_as_triggered():
    speaker = Speaker()
    det = warm_up(detector(speaker), speaker, level=0.1)
    for _ in range(4):
        det.feed(block(0.5))
    stats = det.take_stats()

    assert speaker.triggers == 1
    assert stats["triggered"] is True
    assert stats["loud"] >= 4


def test_talk_over_line_has_numbers_only():
    line = server.talk_over_line({"blocks": 3, "peak": 0.1234, "threshold": None, "loud": 0, "triggered": False})
    assert line == "talk-over: blocks 3, peak 0.123, threshold None, loud 0, triggered False"

    line = server.talk_over_line({"blocks": 12, "peak": 0.5, "threshold": 0.18, "loud": 4, "triggered": True})
    assert line == "talk-over: blocks 12, peak 0.500, threshold 0.180, loud 4, triggered True"
