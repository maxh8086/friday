"""
Where a typed yes or no goes (server.Friday.typed_command_answer): with a command card and a search question both
open, a typed yes answers the search question and never runs the command. A command is answered by a typed yes
only with the id of the card that is on screen, and only while no search question is open.
Fakes only: no HUD socket, no sound, no model.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from test_listening import env, run, TIMEOUT, RATE  # noqa: E402,F401  (the shared fixture)


def _friday_with_a_command(env):
    j = env.j
    j.clients.add(object())                      # a HUD is connected
    j.commands.send = lambda message: None       # no socket here
    j.commands.speak = None
    return j


def test_typed_yes_with_a_search_question_open_does_not_run_the_command(env):
    j = _friday_with_a_command(env)
    j.asks.open({"query": "news"})                # "Should I search the web?"
    future = j.commands.request("task 1", "rm -rf notes")
    card = j.commands.current_message()["id"]    # the command card on screen

    assert j.typed_command_answer("yes", card) is False   # the search question gets the "yes", not the command
    assert not future.done()
    assert j.asks.current() is not None


def test_typed_yes_with_the_card_id_answers_the_command_when_no_question_is_open(env):
    j = _friday_with_a_command(env)
    future = j.commands.request("task 1", "ls")
    card = j.commands.current_message()["id"]

    assert j.typed_command_answer("yes", card) is True
    assert future.result(timeout=1) is True


def test_the_talk_button_ends_a_follow_up_window_so_noise_does_not_reopen_it(env):
    import time
    j = env.j
    j.listen_follow = True
    j.window_started = time.monotonic()
    j.end_window_by_user()
    assert j._window_left() == 0.0                # an empty clip now closes the window instead of re-listening


def test_typed_yes_without_the_card_id_does_not_answer_the_command(env):
    j = _friday_with_a_command(env)
    future = j.commands.request("task 1", "ls")

    assert j.typed_command_answer("yes", None) is False
    assert j.typed_command_answer("yes", "cmd999") is False
    assert not future.done()
    j.commands.deny_all()
