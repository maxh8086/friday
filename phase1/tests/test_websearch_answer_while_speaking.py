"""
A yes or no to the open search question while Friday is still speaking (websearch.route_answer).
Pure decisions only: the server acts on them (stop the speech, wait, then answer).

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_websearch_answer_while_speaking.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import websearch   # noqa: E402


@pytest.mark.parametrize("busy, state, expected", [
    (False, "idle", "answer"),
    (True, "speaking", "stop_and_answer"),     # the question is still being spoken: stop it, then answer
    (True, "working", "wait_and_answer"),      # a turn is still running: wait for it to end, then answer
])
def test_yes_or_no_with_an_open_question(busy, state, expected):
    assert websearch.route_answer(True, "yes", busy, state) == expected
    assert websearch.route_answer(True, "no", busy, state) == expected


def test_no_open_question_means_normal_handling():
    assert websearch.route_answer(False, "yes", True, "speaking") == "normal"
    assert websearch.route_answer(False, "yes", False, "idle") == "normal"


def test_other_words_while_a_question_is_open_are_normal_handling():
    assert websearch.route_answer(True, "what time is it", True, "speaking") == "normal"
