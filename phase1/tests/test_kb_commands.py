"""kb_commands: the memory phrases (match) and the Memory state machine (remember, forget, correct, why, ask).
A fake model answers every extraction, so no llama-server runs. Made-up data only."""

import json
import logging
from datetime import datetime

import pytest

import kb_commands
import kb_store
import local_chat
from kb_commands import Memory, match
from kb_store import KBError

START = datetime(2026, 12, 29, 10, 0).timestamp()   # shows as "29 December"
DEVANAGARI = "\u0900" <= "\u097f"


def has_devanagari(text):
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def parsed(subject, link, obj, s_type="Person", o_type="Project", s_alt=(), o_alt=()):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": list(s_alt)},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": list(o_alt)},
    }


RAVI = parsed("Ravi", "helps_with", "SVM project")
TEA = parsed("Ravi", "likes", "tea", o_type="Topic")


class FakeAsk:
    """Stands in for local_chat.request: answers with one JSON fact, or raises the given error."""

    def __init__(self, fact=None, error=None, content=None):
        self.fact, self.error, self.content = fact, error, content
        self.calls = []

    def __call__(self, path, body=None, timeout=10):
        self.calls.append((path, body, timeout))
        if self.error is not None:
            raise self.error
        if self.content is not None:
            text = self.content
        else:
            text = json.dumps(self.fact)
        return {"choices": [{"message": {"role": "assistant", "content": text}}], "usage": {}}


class Clock:
    def __init__(self, now=START):
        self.now = now

    def __call__(self):
        return self.now


def memory(ask=None, clock=None):
    clock = clock or Clock()
    return Memory(ask or FakeAsk(RAVI), lambda: "test-model", now=clock), clock


def facts_text(text=""):
    return [f.note for f in kb_store.search(text or "Ravi SVM priya tea bridge", limit=50)]


# ---------------------------------------------------------------------------
# match: the phrases
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("remember that Ravi helps with the SVM project", ("remember", "Ravi helps with the SVM project")),
    ("Remember Ravi likes tea", ("remember", "Ravi likes tea")),
    ("please remember that Ravi likes tea", ("remember", "Ravi likes tea")),
    ("Friday, remember that Ravi likes tea", ("remember", "Ravi likes tea")),
    ("याद रखो कि रवि SVM पर काम करता है", ("remember", "रवि SVM पर काम करता है")),
    ("याद रखो रवि चाय पसंद करता है", ("remember", "रवि चाय पसंद करता है")),
    ("याद रखना कि रवि चाय पसंद करता है", ("remember", "रवि चाय पसंद करता है")),
    ("yaad rakho ki Ravi chai pasand karta hai", ("remember", "Ravi chai pasand karta hai")),
    ("yaad rakho Ravi chai pasand karta hai", ("remember", "Ravi chai pasand karta hai")),
    ("yaad rakhna ki Ravi chai pasand karta hai", ("remember", "Ravi chai pasand karta hai")),
    ("Ravi chai pasand karta hai, yaad rakhna", ("remember", "Ravi chai pasand karta hai")),
    ("रवि चाय पसंद करता है, याद रखना", ("remember", "रवि चाय पसंद करता है")),
])
def test_remember_phrases(text, expected):
    assert match(text) == expected


@pytest.mark.parametrize("text", [
    "remember to buy milk",
    "remember me",
    "remember when we met in Pune",
    "do you remember Ravi?",
    "do you remember the SVM project",
    "remember that?",
    "remember",
    "remind me to buy milk",
])
def test_remember_not_matched(text):
    assert match(text) is None


@pytest.mark.parametrize("text", ["yes", "Yes please", "haan", "हाँ", "हां"])
def test_yes_only_when_a_question_is_pending(text):
    assert match(text, pending=True) == ("yes", None)
    assert match(text, pending=False) is None


@pytest.mark.parametrize("text", ["no", "nahi", "नहीं"])
def test_no_only_when_a_question_is_pending(text):
    assert match(text, pending=True) == ("no", None)
    assert match(text, pending=False) is None


@pytest.mark.parametrize("text, expected", [
    ("forget that about Ravi", ("forget", "Ravi")),
    ("forget about Ravi", ("forget", "Ravi")),
    ("forget what I said about Ravi", ("forget", "Ravi")),
    ("forget that Ravi likes tea", ("forget", "Ravi likes tea")),
    ("forget that about Ravi?", ("forget", "Ravi")),
    ("Ravi के बारे में भूल जाओ", ("forget", "Ravi")),
    ("भूल जाओ Ravi के बारे में", ("forget", "Ravi")),
    ("Ravi ke baare mein bhool jao", ("forget", "Ravi")),
])
def test_forget_phrases(text, expected):
    assert match(text) == expected


@pytest.mark.parametrize("text", ["forget it", "forget about it", "never mind", "भूल जाओ", "bhool jao"])
def test_forget_not_matched(text):
    assert match(text) is None


@pytest.mark.parametrize("text, expected", [
    ("what do you know about Ravi?", ("ask", "Ravi")),
    ("What do you know about me", ("ask", "me")),
    ("Ravi के बारे में क्या जानती हो?", ("ask", "Ravi")),
    ("Ravi के बारे में क्या पता है", ("ask", "Ravi")),
    ("मेरे बारे में क्या पता है", ("ask", "मेरे")),
    ("Ravi ke baare mein kya pata hai", ("ask", "Ravi")),
    ("Ravi ke baare mein kya jaanti ho", ("ask", "Ravi")),
])
def test_ask_phrases(text, expected):
    assert match(text) == expected


@pytest.mark.parametrize("text", ["what do you know", "what is Ravi", "what time is it"])
def test_ask_not_matched(text):
    assert match(text) is None


@pytest.mark.parametrize("text", [
    "how do you know that", "why do you think that", "यह तुम्हें कैसे पता", "tumhe kaise pata",
])
def test_why_only_when_recent(text):
    assert match(text, recent=True) == ("why", None)
    assert match(text, recent=False) is None


@pytest.mark.parametrize("text, expected", [
    ("that's wrong, it's Priya", ("correct", "it's Priya")),
    ("that is wrong it's Priya", ("correct", "it's Priya")),
    ("no, actually Priya works on it", ("correct", "Priya works on it")),
    ("गलत है, Priya है", ("correct", "Priya है")),
    ("galat hai, Priya hai", ("correct", "Priya hai")),
])
def test_correct_phrases_when_recent(text, expected):
    assert match(text, recent=True) == expected
    assert match(text, recent=False) is None


def test_correct_needs_the_new_words():
    assert match("that's wrong,", recent=True) is None


# ---------------------------------------------------------------------------
# remember
# ---------------------------------------------------------------------------
def test_remember_saves_after_the_commit_and_says_the_words():
    book, _ = memory(FakeAsk(RAVI))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert reply == "Saved: Ravi helps with the SVM project."
    assert kb_store.search("SVM") and kb_store.search("SVM")[0].note == "Ravi helps with the SVM project"


def test_remember_sends_the_words_to_the_model_with_the_schema():
    ask = FakeAsk(RAVI)
    book, _ = memory(ask)
    book.handle("remember that Ravi helps with the SVM project")
    path, body, timeout = ask.calls[0]
    assert path == kb_commands.kb_ontology.CHAT_PATH
    assert body["model"] == "test-model"
    assert body["messages"][1]["content"] == "Ravi helps with the SVM project"
    assert timeout == kb_commands.kb_ontology.TIMEOUT_SECONDS


def test_model_down_saves_nothing(caplog):
    caplog.set_level(logging.DEBUG)
    error = local_chat.LocalError("llama-server isn't running. Start llama-server and try again.")
    book, _ = memory(FakeAsk(error=error))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert reply == "I couldn't save that: the local model isn't available."
    assert kb_store.search("SVM") == []
    assert "Ravi" not in caplog.text and "SVM" not in caplog.text    # no user words in any log line


def test_answer_that_does_not_fit_saves_nothing_and_asks_again():
    book, _ = memory(FakeAsk(content="not json at all"))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert "again" in reply
    assert kb_store.search("SVM") == []


def test_answer_with_a_wrong_shape_saves_nothing():
    book, _ = memory(FakeAsk(fact={"subject": "Ravi"}))
    assert "again" in book.handle("remember that Ravi helps with the SVM project")
    assert kb_store.search("SVM") == []


def test_broken_database_gives_a_plain_sentence(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    book, _ = memory(FakeAsk(RAVI))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert reply == "I couldn't save that: the memory can't be opened."


def test_failed_commit_is_not_reported_as_saved(monkeypatch):
    def refuse(*args, **kwargs):
        raise KBError("the memory database failed")
    monkeypatch.setattr(kb_store, "remember", refuse)
    book, _ = memory(FakeAsk(RAVI))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert not reply.startswith("Saved")


def test_hindi_request_gets_a_hindi_reply():
    book, _ = memory(FakeAsk(RAVI))
    reply = book.handle("याद रखो कि रवि SVM पर काम करता है")
    assert has_devanagari(reply)
    assert "रवि SVM पर काम करता है" in reply


def test_english_request_gets_an_english_reply():
    book, _ = memory(FakeAsk(RAVI))
    reply = book.handle("remember that Ravi helps with the SVM project")
    assert not has_devanagari(reply)


# ---------------------------------------------------------------------------
# forget: confirm first, expiry
# ---------------------------------------------------------------------------
def test_forget_asks_first_and_yes_forgets():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    question = book.handle("forget that about Ravi")
    assert question.startswith("Forget this?") and "Say yes or no." in question
    assert kb_store.search("SVM"), "nothing is removed before the yes"
    assert book.handle("yes") == "Forgotten."
    assert kb_store.search("SVM") == []


def test_forget_no_keeps_the_fact():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("forget that about Ravi")
    assert book.handle("no") == "Kept."
    assert kb_store.search("SVM")


def test_forget_with_nothing_saved():
    book, _ = memory()
    assert book.handle("forget that about Ravi") == "I have nothing saved about Ravi."


def test_forget_hindi_question_and_answer_in_hindi():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    question = book.handle("Ravi के बारे में भूल जाओ")
    assert has_devanagari(question)
    assert has_devanagari(book.handle("हाँ"))
    assert kb_store.search("SVM") == []


def test_forget_several_lists_them_all_in_the_question():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("remember that Ravi likes tea")
    question = book.handle("forget about Ravi")
    assert question.startswith("Forget all 2?")


def test_forget_more_than_five_reads_three_and_asks_for_more_detail():
    book, _ = memory(FakeAsk(RAVI))
    for i in range(6):
        fact = parsed("Ravi", "note", f"detail {i}", o_type="Topic")
        kb_store.remember(fact, f"Ravi has detail number {i}.", now=START + i)
    reply = book.handle("forget about Ravi")
    assert "more specific" in reply
    assert "Ravi has detail number" in reply
    assert book.handle("yes") is None          # no question is open, so nothing is forgotten
    assert len(kb_store.search("detail", limit=20)) == 6


def test_forget_question_expires_after_120_seconds():
    book, clock = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("forget that about Ravi")
    clock.now = START + 121
    assert book.handle("yes") is None
    assert kb_store.search("SVM")


def test_matches_has_no_side_effects():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    assert book.matches("forget that about Ravi") is True
    assert book.handle("yes") is None          # matches did not open the question


def test_any_other_text_drops_the_pending_question():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("forget that about Ravi")
    assert book.handle("what time is it") is None
    assert book.handle("yes") is None
    assert kb_store.search("SVM")


def test_clear_drops_the_pending_question_and_the_last_fact():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("forget that about Ravi")
    book.clear()
    assert book.handle("yes") is None
    assert book.handle("how do you know that") is None


def test_broken_database_during_forget_gives_a_plain_sentence(tmp_path, monkeypatch):
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    reply = book.handle("forget that about Ravi")
    assert "can't be opened" in reply and "Traceback" not in reply


# ---------------------------------------------------------------------------
# correct and why
# ---------------------------------------------------------------------------
def test_correct_replaces_the_recent_fact_and_keeps_the_old_one():
    ask = FakeAsk(RAVI)
    book, _ = memory(ask)
    book.handle("remember that Ravi helps with the SVM project")
    ask.fact = parsed("Priya", "helps_with", "SVM project")
    reply = book.handle("that's wrong, Priya helps with the SVM project")
    assert reply == "Changed. It was: Ravi helps with the SVM project. Now: Priya helps with the SVM project."
    current = [f.note for f in kb_store.facts_about(kb_store.find_things("Priya")[0])]
    assert current == ["Priya helps with the SVM project"]
    assert kb_store.search("Ravi", limit=5) == []     # the old fact is ended, so word search does not show it


def test_correct_without_a_recent_fact_does_nothing():
    book, _ = memory(FakeAsk(RAVI))
    assert book.handle("that's wrong, it's Priya") is None


def test_why_names_the_day_and_the_words():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    assert book.handle("how do you know that") == (
        "You told me on 29 December: Ravi helps with the SVM project.")


def test_why_is_only_for_a_fact_mentioned_in_the_last_two_minutes():
    book, clock = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    clock.now = START + 121
    assert book.handle("how do you know that") is None


def test_why_is_not_answered_before_anything_was_mentioned():
    book, _ = memory()
    assert book.handle("how do you know that") is None


# ---------------------------------------------------------------------------
# ask
# ---------------------------------------------------------------------------
def test_ask_lists_the_facts_of_the_named_thing():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book.handle("remember that Ravi likes tea")
    reply = book.handle("what do you know about Ravi?")
    assert reply.startswith("Here is what I have about Ravi:")
    assert "Ravi helps with the SVM project" in reply and "Ravi likes tea" in reply


def test_ask_falls_back_to_word_search():
    book, _ = memory(FakeAsk(parsed("Anil", "note", "bridge", o_type="Topic")))
    book.handle("remember that Anil checked the bridge drawings")
    reply = book.handle("what do you know about bridge?")
    assert "Anil checked the bridge drawings" in reply


def test_ask_about_nothing_saved():
    book, _ = memory()
    assert book.handle("what do you know about Ravi?") == "I have nothing saved about Ravi."


def test_ask_me_gives_the_facts_of_the_user():
    book, _ = memory(FakeAsk(parsed("You", "likes", "tea", s_type="Person", o_type="Topic")))
    book.handle("remember that I like tea")
    reply = book.handle("what do you know about me?")
    assert "I like tea" in reply


def test_ask_at_most_five_facts():
    book, _ = memory()
    for i in range(7):
        kb_store.remember(parsed("Ravi", "note", f"topic {i}", o_type="Topic"), f"Ravi note {i}.", now=START + i)
    reply = book.handle("what do you know about Ravi?")
    assert reply.count("Ravi note") == 5


def test_ask_in_hindi_with_nothing_saved_answers_in_hindi():
    book, _ = memory()
    reply = book.handle("रवि के बारे में क्या पता है")
    assert has_devanagari(reply)


def test_ask_with_one_result_sets_the_last_fact_for_why():
    book, _ = memory()
    kb_store.remember(RAVI, "Ravi helps with the SVM project.", now=START)
    book.handle("what do you know about Ravi?")
    assert book.handle("how do you know that") == (
        "You told me on 29 December: Ravi helps with the SVM project.")


# ---------------------------------------------------------------------------
# Model down and a broken database while answering
# ---------------------------------------------------------------------------
def test_correct_with_model_down_changes_nothing():
    book, _ = memory(FakeAsk(RAVI))
    book.handle("remember that Ravi helps with the SVM project")
    book._ask = FakeAsk(error=local_chat.LocalError("llama-server isn't running."))
    reply = book.handle("that's wrong, Priya helps with the SVM project")
    assert reply == "I couldn't change that: the local model isn't available."
    assert kb_store.search("SVM")


def test_ask_with_broken_database_gives_a_plain_sentence(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    book, _ = memory()
    reply = book.handle("what do you know about Ravi?")
    assert "can't be opened" in reply and "Traceback" not in reply


def test_a_bare_remember_that_after_a_private_turn_says_so_even_with_older_items():
    from save_items import Item
    book, _ = memory()
    older = [Item(kind="said", text="the GQ-7 ships in May")]
    reply = book.save_request("remember that", older, (), private_last=True, hindi=False)
    assert reply == kb_commands.FROM_PRIVATE[0]


def test_a_bare_remember_that_with_older_items_and_no_private_turn_still_reads_back_the_newest():
    from save_items import Item
    book, _ = memory()
    older = [Item(kind="said", text="the GQ-7 ships in May")]
    reply = book.save_request("remember that", older, (), private_last=False, hindi=False)
    assert "GQ-7 ships in May" in reply


# ---------------------------------------------------------------------------
# why for a calendar fact
# ---------------------------------------------------------------------------
class OpenGate:
    """A private items gate: open (unlocked) or closed (a check that is cancelled)."""

    def __init__(self, open_=True):
        self.open_ = open_

    def unlocked(self):
        return self.open_

    def unlock(self, prompt):
        return "verified" if self.open_ else "cancelled"


def calendar_memory(open_=True):
    clock = Clock()
    book = Memory(FakeAsk(RAVI), lambda: "test-model", now=clock, gate=OpenGate(open_))
    kb_store.remember(parsed("Ravi", "attends", "Design review"), "Ravi attends the Design review.", now=START,
                      source_kind="calendar")
    book._mention(kb_store.search("Design review", limit=5)[0].id)
    return book


def test_why_for_a_calendar_fact_says_it_comes_from_the_calendar():
    book = calendar_memory()
    assert book.handle("how do you know that") == "It comes from your calendar: Ravi attends the Design review."


def test_why_for_a_calendar_fact_in_hindi():
    book = calendar_memory()
    assert book.handle("यह तुम्हें कैसे पता") == "यह आपके कैलेंडर से है: Ravi attends the Design review."


def test_why_for_a_calendar_fact_stays_locked_without_the_gate():
    book = calendar_memory(open_=False)
    assert book.handle("how do you know that").startswith("Private items are locked, so I can't say.")


# ---------------------------------------------------------------------------
# Gemma may suggest a new type or link (M7). Suggestions are stored only from open facts of your own words.
# ---------------------------------------------------------------------------
import kb_embed  # noqa: E402


def with_suggestion(fact, kind="type", name="Hobby", description="A regular activity done for fun."):
    return {**fact, "new_type_suggestion": {"kind": kind, "name": name, "description": description}}


def type_status(name):
    with kb_store._db() as conn:
        row = conn.execute("SELECT status FROM type_def WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def set_type_status(name, status):
    with kb_store._db() as conn:
        conn.execute("UPDATE type_def SET status = ? WHERE name = ?", (status, name))


CHESS = parsed("Ravi", "note", "plays chess on Sundays", s_type="Person", o_type="Event")


def test_suggestion_is_stored_as_suggested_and_not_offered_to_gemma():
    ask = FakeAsk(with_suggestion(CHESS))
    book, _ = memory(ask)
    assert book.handle("remember that Ravi plays chess on Sundays") == "Saved: Ravi plays chess on Sundays."
    assert type_status("Hobby") == "suggested"
    book.handle("remember that Ravi bowls on Mondays")
    schema = ask.calls[-1][1]["response_format"]["json_schema"]["schema"]
    assert "Hobby" not in schema["properties"]["subject"]["properties"]["type"]["enum"]


def test_accepted_type_is_offered_to_gemma():
    kb_store.suggest({"kind": "type", "name": "Hobby", "description": "A regular activity done for fun."})
    set_type_status("Hobby", "confirmed")
    ask = FakeAsk(parsed("Ravi", "note", "plays chess", s_type="Person", o_type="Hobby"))
    book, _ = memory(ask)
    assert book.handle("remember that Ravi plays chess") == "Saved: Ravi plays chess."
    schema = ask.calls[0][1]["response_format"]["json_schema"]["schema"]
    assert "Hobby" in schema["properties"]["object"]["properties"]["type"]["enum"]
    assert kb_store.search("chess")[0].note == "Ravi plays chess"


def test_close_meaning_reuses_the_existing_type(monkeypatch):
    kb_store.suggest({"kind": "type", "name": "Pastime", "description": "Something done for fun."})
    monkeypatch.setattr(kb_embed, "ready", lambda: True)
    monkeypatch.setattr(kb_embed, "embed", lambda texts, kind="query", timeout=0.4: [[1.0, 0.0] for _ in texts])
    book, _ = memory(FakeAsk(with_suggestion(CHESS, name="Hobby")))
    assert book.handle("remember that Ravi plays chess on Sundays").startswith("Saved:")
    assert kb_store.defined_names("type") == ["Pastime"]


def test_refused_suggestion_is_not_asked_again():
    kb_store.suggest({"kind": "type", "name": "Hobby", "description": "A regular activity done for fun."})
    set_type_status("Hobby", "refused")
    book, _ = memory(FakeAsk(with_suggestion(CHESS)))
    assert book.handle("remember that Ravi plays chess on Sundays").startswith("Saved:")
    assert type_status("Hobby") == "refused"
    assert kb_store.defined_names("type") == ["Hobby"]


@pytest.mark.parametrize("kind, name, description", [
    ("colour", "Hobby", "A regular activity done for fun."),
    ("type", "H0bby", "A regular activity done for fun."),
    ("type", "Hobby", "d" * 121),
])
def test_bad_suggestion_still_saves_the_fact(kind, name, description):
    book, _ = memory(FakeAsk(with_suggestion(CHESS, kind=kind, name=name, description=description)))
    assert book.handle("remember that Ravi plays chess on Sundays") == "Saved: Ravi plays chess on Sundays."
    assert kb_store.search("chess")
    assert kb_store.defined_names("type") == [] and kb_store.defined_names("link") == []


def test_secret_never_reaches_the_model():
    ask = FakeAsk(with_suggestion(CHESS))
    book, _ = memory(ask)
    reply = book.handle("remember that my password is hunter22 for the SVM portal")
    assert "hunter22" not in reply
    assert ask.calls == []
    assert kb_store.defined_names("type") == [] and kb_store.defined_names("link") == []


def test_confidential_fact_suggests_nothing():
    ask = FakeAsk(with_suggestion(parsed("Ravi", "note", "salary is 90000 a month", s_type="Person", o_type="Event")))
    book, _ = memory(ask)
    book.handle("remember that Ravi's salary is 90000 a month")
    assert book.handle("private").startswith("Saved")
    assert kb_store.defined_names("type") == []


def test_suggestion_waits_for_the_saved_fact(monkeypatch):
    def refuse(*args, **kwargs):
        raise KBError("the memory database failed")
    monkeypatch.setattr(kb_store, "remember", refuse)
    book, _ = memory(FakeAsk(with_suggestion(CHESS)))
    book.handle("remember that Ravi plays chess on Sundays")
    assert kb_store.defined_names("type") == []


def test_a_failing_suggestion_never_changes_the_reply(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)

    def broken(*args, **kwargs):
        raise RuntimeError("disk full: Ravi plays chess")
    monkeypatch.setattr(kb_store, "suggest", broken)
    book, _ = memory(FakeAsk(with_suggestion(CHESS)))
    assert book.handle("remember that Ravi plays chess on Sundays") == "Saved: Ravi plays chess on Sundays."
    assert "chess" not in caplog.text and "disk full" not in caplog.text
