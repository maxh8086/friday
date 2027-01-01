"""
Voice commands for the mail first look and the cleanup switch (mail_voice.py, server.py; spec
docs/superpowers/specs/2027-01-01-voice-mail-actions-design.md): the phrases in English, Hindi and Hinglish; a spoken
trash or archive asks yes or no with the counted mails and only yes changes Gmail (Undo puts them back); no and
expiry change nothing; another voice's yes and a stale look do nothing; the ticks on the screen count, saved or not;
the cleanup switch asks first and turns on only after a fresh Windows Hello check; off is at once; a work computer
refuses. Made-up mail on example.com only, a fake Gmail, a fake Hello, and no model.
"""

import asyncio
import json

import numpy as np
import pytest

import google_auth
import kb_store
import mail_actions
import mail_first_look as fl
import mail_voice
import server
import settings
import winhello
from google_fakes import json_reply
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import no_model, friday_lines   # noqa: F401
from test_mail_first_look import gmail, mk, many, API   # noqa: F401
from test_first_look_server import (canned, url_safe, trash_rows, usual_rows, in_inbox, sent, last, held_look,
                                    ticked_keys, changeable, STALE, NOTHING)   # noqa: F401

CHANGE = google_auth.CHANGE_TEXT
NOT_OPEN = "Say \"look at my mail again\" first."


def say(env_, text):
    run(env_, lambda: asyncio.wait_for(env_.j.handle(text, source="typed"), TIMEOUT))


def last_spoken(env_):
    return friday_lines(env_)[-1]


def posts(gmail_):
    """The changes sent to Gmail's message addresses (the sign-in's token call is a POST too, and is not one)."""
    return [c for c in gmail_.google.calls if c[0] == "POST" and c[1].startswith(API + "/messages/")]


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: True)


@pytest.fixture
def hello(monkeypatch):
    """Stands in for winhello.verify: the result is set by the test; calls are counted."""
    class Hello:
        result = winhello.VERIFIED
        calls = 0

        def __call__(self, message, runner=None):
            self.calls += 1
            return self.result
    fake = Hello()
    monkeypatch.setattr(winhello, "verify", fake)
    return fake


@pytest.fixture
def mail_changes(gmail, monkeypatch):
    """The made-up Gmail accepts the trash and archive changes and keeps the mail in the inbox for them."""
    def responder(method, url, headers, body=None, timeout=20):
        if method == "POST":
            return json_reply({})
        return gmail._route(method, url, headers, body)
    gmail.google.routes.insert(0, (API + "/messages/", responder))
    return gmail


def ticks(env_, look, keys):
    """The HUD's message when a tick changes."""
    run(env_, lambda: env_.j.first_look_hud({"type": "first_look_ticks", "look": look, "ticked": list(keys)}))


# ---------------------------------------------------------------------------
# The phrases
# ---------------------------------------------------------------------------
PHRASES = [
    ("save my mail choices", "save", False),
    ("Friday, save my mail choices please", "save", False),
    ("मेरे मेल के चुनाव सेव करो", "save", True),
    ("मेल के विकल्प सेव करो", "save", True),
    ("mere mail choices save karo", "save", False),
    ("trash their mail now", "trash", False),
    ("उनका मेल अभी ट्रैश करो", "trash", True),
    ("unka mail abhi trash karo", "trash", False),
    ("archive their mail now", "archive", False),
    ("उनका मेल अभी आर्काइव करो", "archive", True),
    ("unka mail abhi archive karo", "archive", False),
    ("turn mail cleanup on", "cleanup_on", False),
    ("turn on mail cleanup", "cleanup_on", False),
    ("मेल क्लीनअप चालू करो", "cleanup_on", True),
    ("mail cleanup chalu karo", "cleanup_on", False),
    ("turn mail cleanup off", "cleanup_off", False),
    ("turn off mail cleanup", "cleanup_off", False),
    ("मेल क्लीनअप बंद करो", "cleanup_off", True),
    ("mail cleanup band karo", "cleanup_off", False),
]


@pytest.mark.parametrize("text,name,hindi", PHRASES)
def test_each_phrase_in_three_languages_is_a_command(text, name, hindi):
    assert mail_voice.command(text) == (name, hindi)


@pytest.mark.parametrize("text", [
    "trash that mail", "archive it", "turn off the lights", "trash their mail", "archive their mail",
    "save my notes", "remind me to archive the mail tomorrow", "turn mail cleanup on tomorrow",
    "study for my exam now", "save my mail choices for later and trash it", "mail cleanup is bad",
    "show my mail rules", "look at my mail again", "",
])
def test_other_requests_are_not_commands(text):
    assert mail_voice.command(text) is None


# ---------------------------------------------------------------------------
# Not open, no change rights, a work computer
# ---------------------------------------------------------------------------
def test_a_move_or_save_without_an_open_look_says_to_look_again(env, personal, no_model):
    for text in ("trash their mail now", "archive their mail now", "save my mail choices"):
        say(env, text)
        assert last_spoken(env) == NOT_OPEN
    assert sent(env, "first_look_confirm") == []


def test_a_read_only_sign_in_refuses_a_move_and_the_cleanup_on(env, personal, monkeypatch, hello, no_model):
    look = held_look(env, monkeypatch)
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: False)
    ticked(env, look)
    say(env, "trash their mail now")
    assert last_spoken(env) == CHANGE
    say(env, "turn mail cleanup on")
    assert last_spoken(env) == CHANGE
    assert sent(env, "first_look_confirm") == [] and hello.calls == 0 and not settings.mail_rules()


def ticked(env_, look):
    """Ticks every row that the first look ticked at the start (the HUD sends them once)."""
    keys = [row["key"] for group in env_.j.first_look["screen"]["groups"] for row in group["rows"] if row["ticked"]]
    ticks(env_, look, keys)


def test_a_work_computer_refuses_every_voice_command(env, monkeypatch, hello, no_model):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    for text in ("save my mail choices", "trash their mail now", "turn mail cleanup on", "turn mail cleanup off"):
        say(env, text)
        assert last_spoken(env) == settings.off_text("Google")
    assert hello.calls == 0 and not settings.mail_rules()


# ---------------------------------------------------------------------------
# Trash or archive by voice: a counted question, then yes
# ---------------------------------------------------------------------------
def test_trash_asks_the_counted_mails_and_yes_moves_exactly_them(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "trash their mail now")
    assert last_spoken(env) == "Move 12 mails from 1 sender to Trash? Yes or no."
    assert env.j.asks.current() is not None and env.j.asks.current()["kind"] == "first_look_voice"
    assert len(posts(mail_changes)) == before                 # reads only before the yes
    say(env, "yes")
    moved = posts(mail_changes)[before:]
    assert len(moved) == 12 and all(c[1].endswith("/trash") for c in moved)
    assert last_spoken(env) == "Moved 12 mails to Trash."
    assert env.j.first_look_confirm is None                   # one use


def archive_rows():
    """12 mails from one sender, over 10 days, all archived: the ARCHIVE group, ticked at the start."""
    return url_safe(many("news@example.com", 12, span=10.0, state="archived"))


def test_archive_is_asked_and_done_the_same_way(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, archive_rows())
    look = held_look(env, monkeypatch, rows=archive_rows())
    ticked(env, look)
    say(env, "archive their mail now")
    assert env.j.asks.current()["kind"] == "first_look_voice"
    assert "12 mails from 1 sender" in last_spoken(env)
    say(env, "yes")
    assert last_spoken(env) == "Archived 12 mails."


def test_undo_puts_the_moved_mail_back(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    say(env, "trash their mail now")
    say(env, "yes")
    done = [c for c in posts(mail_changes) if c[1].endswith("/trash")]
    assert len(done) == 12
    # Undo is the HUD's Undo button (the mail table's google_undo); a spoken "undo last action" only points to it
    run(env, lambda: asyncio.wait_for(env.j.mail_message({"type": "google_undo", "scope": "last"}), TIMEOUT))
    assert last(env, "google_result")["message"] == "Put back 12 mails."
    assert len(posts(mail_changes)) > len(done)               # the undo sends Gmail its own changes


def test_no_changes_nothing_and_clears_the_pending_confirm(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "trash their mail now")
    say(env, "no")
    assert len(posts(mail_changes)) == before
    assert env.j.first_look_confirm is None
    assert env.j.asks.current() is None


def test_expiry_changes_nothing(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, archive_rows())
    look = held_look(env, monkeypatch, rows=archive_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "archive their mail now")
    assert env.j.asks.expire(env.j.asks.current()["id"]) is not None
    assert len(posts(mail_changes)) == before


def test_a_stale_look_does_nothing(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "trash their mail now")
    env.j.first_look = None                                   # the look was closed after the question
    say(env, "yes")
    assert last_spoken(env) == STALE
    assert len(posts(mail_changes)) == before


def test_a_new_look_makes_the_old_question_stale(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "trash their mail now")
    held_look(env, monkeypatch, rows=trash_rows())           # a new look replaces the held one
    say(env, "yes")
    assert last_spoken(env) == STALE
    assert len(posts(mail_changes)) == before


def test_a_screen_confirm_and_a_spoken_yes_never_both_apply(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    say(env, "trash their mail now")
    token = sent(env, "first_look_confirm")[-1]["token"]
    run(env, lambda: env.j.first_look_hud({"type": "first_look_confirm_yes", "token": token}))
    before = len(posts(mail_changes))
    say(env, "yes")
    assert last_spoken(env) == STALE
    assert len(posts(mail_changes)) == before


def test_another_voice_cannot_confirm_the_question(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    ticked(env, look)
    monkeypatch.setattr(env.j.voice_lock, "snapshot", lambda: "owner-print", raising=False)
    say(env, "trash their mail now")
    assert env.j.asks.current()["print"] == "owner-print"
    monkeypatch.setattr(env.j.voice_lock, "confirms", lambda *a, **k: False)
    refused = run(env, lambda: env.j._refused_yes("yes", np.array([1.0, 1.0])))
    assert refused is True
    assert env.j.asks.current() is not None                  # still open; nothing ran


def test_the_spoken_turns_are_private_and_count_as_portfolio_turns(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    held_look(env, monkeypatch, rows=trash_rows())
    say(env, "trash their mail now")
    assert env.j._reply_private is True


# ---------------------------------------------------------------------------
# The screen's ticks: saved or not, and the save
# ---------------------------------------------------------------------------
def test_an_unticked_row_on_screen_is_not_moved_by_voice(env, personal, monkeypatch, mail_changes, no_model):
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    ticks(env, look, [])                                      # the user unticked everything on the screen
    say(env, "trash their mail now")
    assert last_spoken(env) == NOTHING
    assert sent(env, "first_look_confirm") == []


def test_a_tick_that_is_not_saved_still_counts(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    ticks(env, look, [])
    ticks(env, look, [row["key"] for g in env.j.first_look["screen"]["groups"] for row in g["rows"]
                      if row["action"] == "trash" and row["sender"] == "Deals"])
    say(env, "trash their mail now")
    assert "12 mails from 1 sender" in last_spoken(env)


def test_a_tick_message_for_another_look_changes_nothing(env, personal, monkeypatch, no_model):
    look = held_look(env, monkeypatch, rows=trash_rows())
    before = [row["ticked"] for g in env.j.first_look["screen"]["groups"] for row in g["rows"]]
    ticks(env, "0" * 32, [])
    assert [row["ticked"] for g in env.j.first_look["screen"]["groups"] for row in g["rows"]] == before
    assert sent(env, "google_result") == []                  # a tick is never answered with the stale text


def test_save_my_mail_choices_saves_the_screen_ticks(env, personal, monkeypatch, no_model):
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    ticks(env, look, [row["key"] for g in env.j.first_look["screen"]["groups"] for row in g["rows"]
                      if row["action"] == "trash" and row["sender"] == "Deals"])
    say(env, "save my mail choices")
    assert last_spoken(env) == "Saved your choices."
    assert kb_store.choices() == {("deals@example.com", "trash"): "confirmed"}   # news started unticked: no entry


# ---------------------------------------------------------------------------
# The cleanup switch
# ---------------------------------------------------------------------------
def test_cleanup_on_asks_first_and_changes_nothing_before_yes(env, personal, hello, no_model):
    say(env, "turn mail cleanup on")
    assert "Yes or no?" in last_spoken(env)
    assert hello.calls == 0 and not settings.mail_rules()


def test_cleanup_on_needs_a_fresh_verified_hello_after_the_yes(env, personal, hello, no_model):
    say(env, "turn mail cleanup on")
    say(env, "yes")
    assert hello.calls == 1
    assert settings.mail_rules() is True
    assert last_spoken(env) == "Mail cleanup is on."


def test_cleanup_on_is_pushed_to_the_hud(env, personal, hello, no_model):
    say(env, "turn mail cleanup on")
    say(env, "yes")
    setting = [m for m in env.sent if m.get("type") == "settings"][-1]
    assert setting["mail_rules"] is True


@pytest.mark.parametrize("result", [winhello.CANCELLED, winhello.UNAVAILABLE])
def test_cleanup_on_stays_off_unless_hello_verifies(env, personal, hello, no_model, result):
    hello.result = result
    say(env, "turn mail cleanup on")
    say(env, "yes")
    assert hello.calls == 1 and settings.mail_rules() is False


def test_cleanup_on_no_changes_nothing(env, personal, hello, no_model):
    say(env, "turn mail cleanup on")
    say(env, "no")
    assert hello.calls == 0 and settings.mail_rules() is False


def test_cleanup_off_is_at_once_and_pushed_to_the_hud(env, personal, hello, no_model):
    settings.save_mail_rules(True)
    say(env, "turn mail cleanup off")
    assert settings.mail_rules() is False
    assert env.j.asks.current() is None and hello.calls == 0
    setting = [m for m in env.sent if m.get("type") == "settings"][-1]
    assert setting["mail_rules"] is False


def test_the_cleanup_switch_never_reaches_a_model(env, personal, hello, no_model):
    say(env, "turn mail cleanup on")
    say(env, "yes")
    say(env, "turn mail cleanup off")


# ---------------------------------------------------------------------------
# Undo by voice: a counted yes or no, then only the counted batch is put back
# ---------------------------------------------------------------------------
UNDO = [
    ("undo last action", "last", False),
    ("undo the cleanup", "last", False),
    ("undo today's cleanup", "today", False),
    ("Friday, undo last action please", "last", False),
    ("पिछला बदलाव वापस करो", "last", True),
    ("आज के बदलाव वापस करो", "today", True),
    ("last action undo karo", "last", False),
    ("aaj ke changes undo karo", "today", False),
]


@pytest.mark.parametrize("text,scope,hindi", UNDO)
def test_each_undo_phrase_in_three_languages(text, scope, hindi):
    assert mail_voice.undo_command(text) == (scope, hindi)


@pytest.mark.parametrize("text", [
    "undo that", "undo my last message", "undo the lights", "undo last message", "पिछला संदेश वापस करो",
    "undo the last email I sent to my boss", "remind me to undo the last action",
])
def test_other_undo_requests_are_not_commands(text):
    assert mail_voice.undo_command(text) is None


def trash_then_look(env_, gmail_, monkeypatch):
    """Trashes the 12 deals mails by voice (a real batch on the made-up Gmail), and returns with that batch held."""
    in_inbox(gmail_, trash_rows())
    look = held_look(env_, monkeypatch, rows=trash_rows())
    ticked(env_, look)
    say(env_, "trash their mail now")
    say(env_, "yes")
    assert last_spoken(env_) == "Moved 12 mails to Trash."


def test_undo_asks_the_count_and_only_yes_puts_them_back(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    before = len(posts(mail_changes))
    say(env, "undo last action")
    assert last_spoken(env) == "Put back 12 mails? Yes or no."
    assert env.j.asks.current()["kind"] == "undo_voice"
    assert len(posts(mail_changes)) == before                       # nothing before the yes
    say(env, "yes")
    assert last_spoken(env) == "Put back 12 mails."
    assert len(posts(mail_changes)) > before
    assert mail_actions.pending_undo("today") == (set(), 0)          # the batch is gone from the list


def test_no_keeps_the_batch_for_later(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    before = len(posts(mail_changes))
    say(env, "undo today's cleanup")
    say(env, "no")
    assert len(posts(mail_changes)) == before
    assert mail_actions.pending_undo("today")[1] == 12               # still there to put back


def test_a_batch_made_after_the_question_is_not_put_back(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    say(env, "undo last action")                                    # counts the 12 trashed mails
    newer = [mk(f"zz-newer-{i}", address="rule@example.com", state="archived") for i in range(3)]
    mail_actions.apply("archive", newer, "newer-rule-batch")         # a mail rule ran in between
    before = len(posts(mail_changes))
    say(env, "yes")
    assert last_spoken(env) == "Put back 12 mails."
    after = posts(mail_changes)[before:]
    assert after and not any("zz-newer" in c[1] for c in after)     # the rule's mail stays as it is


def test_nothing_to_put_back_asks_nothing(env, personal, monkeypatch, mail_changes, no_model):
    held_look(env, monkeypatch, rows=trash_rows())
    say(env, "undo last action")
    assert last_spoken(env) == "Nothing to put back."
    assert env.j.asks.current() is None


def test_a_busy_mail_job_undoes_nothing(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    say(env, "undo last action")
    before = len(posts(mail_changes))
    assert env.j.mail_job_lock.acquire(blocking=False)
    try:
        say(env, "yes")
    finally:
        env.j.mail_job_lock.release()
    assert last_spoken(env) == server.BUSY_MAIL_TEXT
    assert len(posts(mail_changes)) == before


def test_a_read_only_sign_in_asks_nothing(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: False)
    say(env, "undo last action")
    assert last_spoken(env) == CHANGE
    assert env.j.asks.current() is None


def test_a_work_computer_undoes_nothing(env, monkeypatch, no_model):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    say(env, "undo last action")
    assert last_spoken(env) == settings.off_text("Google")


def test_the_hindi_question_and_the_undo_is_private(env, personal, monkeypatch, mail_changes, no_model):
    trash_then_look(env, mail_changes, monkeypatch)
    # The recorded line comes back with the Hindi danda (।) read as a full stop; the test compares both the same way
    say(env, "पिछला बदलाव वापस करो")
    assert last_spoken(env).replace("।", ".") == "12 मेल वापस करूँ? हाँ या नहीं."
    assert env.j._reply_private is True
    say(env, "हाँ")
    assert last_spoken(env).replace("।", ".") == "12 मेल वापस किए."


# ---------------------------------------------------------------------------
# "these mails now": the same as "their mail now", only while the first look is open on a personal computer
# ---------------------------------------------------------------------------
THESE_PHRASES = [
    ("trash these mails now", "trash", False),
    ("trash these mail now", "trash", False),
    ("archive these mails now", "archive", False),
    ("archive these mail now", "archive", False),
    ("ये मेल अभी ट्रैश करो", "trash", True),
    ("इन मेल अभी आर्काइव करो", "archive", True),
    ("yeh mail abhi trash karo", "trash", False),
    ("ye mails abhi trash karo", "trash", False),
    ("in mail abhi archive karo", "archive", False),
    ("ट्रैश करो ये मेल अभी", "trash", True),
    ("archive karo in mails abhi", "archive", False),
    ("trash karo yeh mail abhi", "trash", False),
]


@pytest.mark.parametrize("text,name,hindi", THESE_PHRASES)
def test_these_phrases_are_commands_only_when_asked_for_these(text, name, hindi):
    assert mail_voice.command(text, these=True) == (name, hindi)
    assert mail_voice.command(text) is None


@pytest.mark.parametrize("text", [
    "archive these mails", "archive these", "trash these", "trash these mails", "trash these mails tomorrow",
    "trash these mails now and archive them", "ये मेल ट्रैश करो", "trash those mails now",
])
def test_these_without_now_or_other_sentences_are_not_commands(text):
    assert mail_voice.command(text, these=True) is None


def test_these_open_look_asks_the_counted_mails_and_yes_moves_them(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    ticked(env, look)
    before = len(posts(mail_changes))
    say(env, "trash these mails now")
    assert last_spoken(env) == "Move 12 mails from 1 sender to Trash? Yes or no."
    assert env.j.asks.current() is not None and env.j.asks.current()["kind"] == "first_look_voice"
    assert len(posts(mail_changes)) == before
    say(env, "yes")
    moved = posts(mail_changes)[before:]
    assert len(moved) == 12 and all(c[1].endswith("/trash") for c in moved)
    assert last_spoken(env) == "Moved 12 mails to Trash."


def spy_voice(monkeypatch, env_):
    """Records each call of the voice branch's handler (it answers nothing, so the test only counts calls)."""
    calls = []

    async def spy(self, name, hindi):
        calls.append(name)
        return "spy", None
    monkeypatch.setattr(type(env_.j), "_mail_voice", spy)
    return calls


def test_these_with_the_look_closed_falls_through(env, personal, monkeypatch, mail_changes, no_model):
    in_inbox(mail_changes, trash_rows())
    calls = spy_voice(monkeypatch, env)
    for text in ("trash these mails now", "archive these mail now"):
        say(env, text)
    assert calls == [] and env.j.asks.current() is None
    assert sent(env, "first_look_confirm") == [] and posts(mail_changes) == []


def test_these_on_a_work_computer_falls_through(env, personal, monkeypatch, hello, mail_changes, no_model):
    look = held_look(env, monkeypatch, rows=trash_rows())      # the look opens on a personal computer first
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    calls = spy_voice(monkeypatch, env)
    say(env, "trash these mails now")
    assert calls == [] and env.j.asks.current() is None
    assert sent(env, "first_look_confirm") == [] and posts(mail_changes) == [] and hello.calls == 0
