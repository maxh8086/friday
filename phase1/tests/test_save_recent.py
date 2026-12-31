"""Saving recent information: web facts are stored and labelled, and private can be set on a fact. Made-up data only."""

import json
import sqlite3
from datetime import datetime

import pytest

import kb_commands
import kb_ontology
import kb_search
import kb_store
import local_chat
from kb_commands import Memory, match
from save_items import Item

NOW = datetime(2026, 12, 29, 10, 0).timestamp()   # shows as "29 Dec"


def parsed(subject, link, obj, s_type="Person", o_type="Project", s_alt=(), o_alt=()):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": list(s_alt)},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": list(o_alt)},
    }


def test_a_web_fact_is_filed_by_type_and_keeps_its_addresses(tmp_path):
    fact = kb_store.remember(parsed("GQ-7", "note", "Example Labs", o_alt=("EL",)), "The GQ-7 is made by Example Labs.",
                             "web", "https://example.com/a", now=NOW)
    assert (fact.source_kind, fact.private, fact.subject) == ("web", False, "GQ-7")
    assert kb_store.source_ref(fact.id) == "https://example.com/a"
    assert kb_store.find_things("EL") == []


def test_a_web_fact_keeps_several_addresses_on_separate_lines(tmp_path):
    fact = kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                             "web", ["https://example.com/a", "https://news.example.org/b"], now=NOW)
    assert kb_store.source_ref(fact.id) == "https://example.com/a\nhttps://news.example.org/b"


def test_source_ref_of_an_unknown_fact_is_empty(tmp_path):
    assert kb_store.source_ref(999) == ""


def test_site_names_are_hosts_without_www_no_repeats_at_most_three(tmp_path):
    urls = ["https://www.example.com/a", "https://example.com/b", "https://news.example.org/x",
            "https://a.test/", "https://b.test/"]
    assert kb_store.site_names(urls) == "example.com, news.example.org, a.test"
    assert kb_store.site_names([]) == ""
    assert kb_store.site_names([""]) == ""


def test_a_private_fact_is_left_out_of_open_lookups(tmp_path):
    kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True)
    assert kb_search.known_facts("Ravi SVM", open_only=True) == ""


def test_a_web_fact_goes_under_its_own_heading_with_source_and_date(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "https://www.example.com/a", now=NOW)
    assert kb_search.known_facts("who makes the GQ-7", open_only=True) == \
        kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (from example.com, saved 29 Dec)"


def test_a_web_fact_with_no_address_says_its_source_is_unknown(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "", now=NOW)
    assert kb_search.known_facts("who makes the GQ-7", open_only=True) == \
        kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (source unknown, saved 29 Dec)"


def test_a_web_fact_never_adds_names_to_things(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs", s_alt=("Gee Cue",), o_alt=("EL",)),
                      "The GQ-7 is made by Example Labs.", "web", "https://example.com/a", now=NOW)
    assert kb_store.find_things("Gee Cue") == []
    assert kb_store.find_things("EL") == []


def test_a_new_private_fact_and_its_things_are_private(tmp_path):
    fact = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True, now=NOW)
    assert fact.private is True
    conn = sqlite3.connect(kb_store.PATH)
    try:
        things = conn.execute("SELECT private FROM thing").fetchall()
    finally:
        conn.close()
    assert things and all(row[0] == 1 for row in things)


def test_private_on_a_fact_already_saved_as_open_makes_it_private(tmp_path):
    first = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW)
    assert first.private is False
    kb_store.save_vectors([(first.id, [0.1, 0.2, 0.3], False)])
    again = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", private=True, now=NOW + 1)
    assert again.id == first.id
    assert again.private is True
    assert kb_store.search("bonus", open_only=True) == []
    assert [f.id for f in kb_store.search("bonus")] == [first.id]
    assert kb_search.known_facts("Ravi SVM", open_only=True) == ""
    conn = sqlite3.connect(kb_store.PATH)
    try:
        link_private = conn.execute("SELECT private FROM link WHERE id = ?", (first.id,)).fetchone()[0]
        text_private = conn.execute("SELECT private FROM search_text WHERE link_id = ?", (first.id,)).fetchall()
        vec_private = conn.execute("SELECT private FROM search_vec WHERE link_id = ?", (first.id,)).fetchall()
    finally:
        conn.close()
    assert link_private == 1
    assert text_private == [(1,)]
    assert vec_private == [(1,)]


def test_saving_an_open_fact_again_without_private_leaves_it_open(tmp_path):
    first = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW)
    again = kb_store.remember(parsed("Ravi", "note", "SVM"), "Ravi earns a bonus for SVM.", now=NOW + 1)
    assert again.id == first.id and again.private is False
    assert [f.id for f in kb_store.search("bonus", open_only=True)] == [first.id]


def test_told_facts_and_web_facts_are_under_their_own_headings(tmp_path):
    kb_store.remember(parsed("GQ-7", "note", "Example Labs"), "The GQ-7 is made by Example Labs.",
                      "web", "https://example.com/a", now=NOW)
    kb_store.remember(parsed("GQ-7", "note", "my order"), "My GQ-7 order arrives on Monday.", now=NOW + 1)
    text = kb_search.known_facts("GQ-7", open_only=True)
    assert text == (kb_search.HEADER + "\n- My GQ-7 order arrives on Monday. (saved 29 Dec)\n\n"
                    + kb_search.WEB_HEADER + "\n- The GQ-7 is made by Example Labs. (from example.com, saved 29 Dec)")


# ---- Task 2: the list of saveable items (save_items.py, pure) ----
import save_items
from save_items import Item


def user(text, **extra):
    return {"role": "user", "text": text, "engine": "", "model": "", **extra}


def reply(text, engine="claude", **extra):
    return {"role": "assistant", "text": text, "engine": engine, "model": "m", **extra}


def web_reply(text, sources=None, engine="claude"):
    return reply(text, engine=engine, searched=True, **({"sources": sources} if sources else {}))


def test_a_web_search_reply_is_offered_as_web_with_its_source():
    turns = [user("who makes the GQ-7 sensor"),
             web_reply("The GQ-7 is made by Example Labs. Sources:\n- https://example.com/a",
                       sources=["https://example.com/a"])]
    assert save_items.recent_items(turns) == [
        Item("web", "The GQ-7 is made by Example Labs.", ("https://example.com/a",))]


def test_a_research_result_is_offered_as_web_with_urls_taken_from_the_text():
    turns = [user("research the GQ-7 price"),
             reply("The GQ-7 costs 40 dollars. Details at https://news.example.org/x.", engine="research")]
    items = save_items.recent_items(turns)
    assert items[0] == Item("web", "The GQ-7 costs 40 dollars.", ("https://news.example.org/x",))


def test_a_thing_you_said_is_offered_as_said_in_your_words():
    turns = [user("My order for the GQ-7 arrives on Monday."), reply("Noted for this chat.", engine="local")]
    assert save_items.recent_items(turns) == [Item("said", "My order for the GQ-7 arrives on Monday.", ())]


def test_a_reply_the_model_wrote_by_itself_is_not_offered():
    turns = [user("tell me something nice"), reply("Here is a nice thought. Keep going.", engine="claude")]
    assert all(item.kind == "said" for item in save_items.recent_items(turns))
    assert save_items.recent_items([reply("Only my own words here.")]) == []


def test_a_private_turn_is_never_listed():
    turns = [user("my salary is 5 lakh", private=True), reply("Kept private.", engine="local", private=True),
             user("my order arrives on Monday"), reply("Noted.", engine="local")]
    assert save_items.recent_items(turns) == [Item("said", "my order arrives on Monday", ())]


def test_an_action_turn_is_never_listed():
    turns = [user("move the mail to the archive", action=True), reply("Done.", engine="local", action=True),
             user("the GQ-7 ships in May"), reply("Noted.", engine="local")]
    assert save_items.recent_items(turns) == [Item("said", "the GQ-7 ships in May", ())]


def test_a_question_yes_no_and_save_words_are_not_said_items():
    turns = [user("is the GQ-7 in stock?"), reply("Yes, it is.", engine="local"),
             user("yes"), reply("Saved.", engine="local"),
             user("no"), reply("Okay.", engine="local"),
             user("save what we found"), reply("Save this?", engine="local"),
             user("remember that"), reply("Save this?", engine="local")]
    assert save_items.recent_items(turns) == []


def test_a_command_answered_by_the_instant_engine_is_not_said():
    turns = [user("set a timer for five minutes"), reply("Timer set.", engine="instant")]
    assert save_items.recent_items(turns) == []


def test_items_are_newest_first():
    turns = [user("first fact one"), reply("ok", engine="local"),
             user("second fact two"), reply("ok", engine="local"),
             user("third fact three"), web_reply("Third is true.", sources=["https://a.test/x"])]
    texts = [item.text for item in save_items.recent_items(turns)]
    # the third exchange's reply used a web search, so its user turn is a request, not information: not listed
    assert texts == ["Third is true.", "second fact two", "first fact one"]


def test_only_the_last_six_exchanges_are_listed():
    turns = []
    for n in range(8):
        turns += [user(f"fact number {n}"), reply("ok", engine="local")]
    texts = [item.text for item in save_items.recent_items(turns)]
    assert len(texts) == 6
    assert texts[0] == "fact number 7" and texts[-1] == "fact number 2"


def test_a_long_web_reply_is_cut_to_whole_sentences_within_400():
    sentences = [f"Sentence number {n} is here." for n in range(40)]
    note = save_items.web_note(" ".join(sentences))
    assert len(note) <= 400
    assert note.endswith(".")
    assert note == " ".join(sentences)[:len(note)]
    assert note.split(" ")[-1].startswith("Sentence") or note.endswith(".")


def test_a_long_first_sentence_is_cut_at_a_word_and_ends_with_an_ellipsis():
    note = save_items.web_note(" ".join(["word"] * 200) + ".")
    assert len(note) <= 400
    assert note.endswith("…")
    assert note[:-1].split(" ")[-1] == "word"


def test_web_note_drops_the_sources_list_and_addresses():
    note = save_items.web_note("The GQ-7 is made by Example Labs.\n\nSources:\n- https://example.com/a\n- example.com")
    assert note == "The GQ-7 is made by Example Labs."
    assert "http" not in note and "example.com" not in note and "Sources" not in note


def test_web_note_removes_markdown_and_links():
    assert save_items.web_note("**The GQ-7** is made by [Example Labs](https://example.com).") == \
        "The GQ-7 is made by Example Labs."


def test_web_note_keeps_hindi_sentences_with_the_danda():
    assert save_items.web_note("यह एक उत्तर है। यह दूसरा है।") == "यह एक उत्तर है। यह दूसरा है।"


def test_web_note_keeps_decimals_inside_a_sentence():
    assert save_items.web_note("The GQ-7 weighs 3.5 kg. It is grey.") == "The GQ-7 weighs 3.5 kg. It is grey."


CONFIDENTIAL = [
    ("my PIN is 4321", ("refuse", "a PIN")),
    ("mera PIN 4321 hai", ("refuse", "a PIN")),
    ("password is x", ("refuse", "a password")),
    ("OTP 445566", ("refuse", "a one-time code")),
    ("my card number is 4111 1111 1111 1111", ("refuse", "a card number")),
    ("my CVV is 123", ("refuse", "a card number")),
    ("bank account number is 123456789012", ("refuse", "a bank account number")),
    ("Aadhaar 1234 5678 9012", ("refuse", "an Aadhaar number")),
    ("PAN ABCDE1234F", ("refuse", "a PAN")),
    ("passport number is X1234567", ("refuse", "a passport number")),
    ("my salary is 12 lakh", ("private", "money")),
    ("mujhe bukhar hai", ("private", "health")),
    ("my blood pressure report shows high", ("private", "health")),
    ("my phone number is 9876543210", ("private", "a phone number")),
    ("मेरा फोन नंबर 9876543210 है", ("private", "a phone number")),
    ("I live at 12 MG Road", ("private", "a home address")),
    ("my date of birth is 4 May 1990", ("private", "a date of birth")),
    ("मेरी तनख्वाह 50000 है", ("private", "money")),
    ("my salary is 5 lakh and my PIN is 4321", ("refuse", "a PIN")),
    ("The GQ-7 is made by Example Labs.", ("", "")),
    ("pin the note to the board", ("", "")),
    ("The company was founded in 1998.", ("", "")),
]


def test_confidential_levels_and_reasons():
    for text, expected in CONFIDENTIAL:
        assert save_items.confidential(text) == expected, text


def test_asks_to_save_uses_whole_words_only():
    for text in ["save what we found", "remember that", "make a note of this", "याद रखो", "yaad rakho", "सेव करो"]:
        assert save_items.asks_to_save(text), text
    assert not save_items.asks_to_save("my notebook is open")
    assert not save_items.asks_to_save("the savings plan")


def test_bare_phrases():
    for text in ["remember that", "remember this", "इसे याद रखो", "इसको याद रखो", "याद रखो इसे",
                 "yaad rakho ise", "ise yaad rakho", "isse yaad rakho"]:
        assert save_items.bare_phrase(text), text
    assert not save_items.bare_phrase("remember that the GQ-7 ships in May")


def test_a_bare_remember_that_saves_no_item():
    turns = [user("remember that"), reply("Which one?", engine="local")]
    assert save_items.recent_items(turns) == []


def test_last_is_private_looks_at_the_newest_exchange_only():
    assert save_items.last_is_private([user("my salary is 5 lakh", private=True), reply("ok", engine="local")])
    assert save_items.last_is_private([user("hi"), reply("ok", engine="local", action=True)])
    assert not save_items.last_is_private([user("a", private=True), reply("ok", engine="local"),
                                           user("b"), reply("ok", engine="local")])
    assert not save_items.last_is_private([user("hi"), reply("hello", engine="local")])


def test_web_note_keeps_a_sentence_with_a_bare_name_that_looks_like_a_domain():
    assert save_items.web_note("ASP.NET is a framework from Microsoft.") == "ASP.NET is a framework from Microsoft."


def test_web_note_drops_a_sentence_that_has_a_real_address():
    assert save_items.web_note("The GQ-7 is made by Example Labs. See www.example.com/a for more.") == \
        "The GQ-7 is made by Example Labs."


def test_pin_code_is_a_postal_code_not_a_pin():
    assert save_items.confidential("The PIN code 411001 is for Pune") == ("", "")
    assert save_items.confidential("my pin code is 411001") == ("private", "a home address")
    assert save_items.confidential("mera pincode 411001") == ("private", "a home address")
    assert save_items.confidential("PIN code is 4321") == ("refuse", "a PIN")
    assert save_items.confidential("ATM pin 123456") == ("refuse", "a PIN")
    assert save_items.confidential("my PIN is 4321") == ("refuse", "a PIN")


# ---------------------------------------------------------------------------
# Task 3: read back and save (kb_commands.Memory.propose and the save answers)
# ---------------------------------------------------------------------------
SAVE_NOW = datetime(2026, 12, 31, 10, 0).timestamp()
RAVI_FACT = {"subject": {"name": "Ravi", "type": "Person", "other_names": []}, "link": "helps_with",
             "object": {"name": "SVM project", "type": "Project", "other_names": []}}
GQ7 = {"subject": {"name": "GQ-7", "type": "Project", "other_names": []}, "link": "note",
       "object": {"name": "Example Labs", "type": "Organisation", "other_names": []}}


class Ask:
    """Stands in for local_chat.request: one JSON fact per call, or an error, or raw content. Records each call."""

    def __init__(self, fact=None, error=None, content=None):
        self.fact, self.error, self.content = fact or RAVI_FACT, error, content
        self.calls = []

    def __call__(self, path, body=None, timeout=10):
        self.calls.append(path)
        if self.error is not None:
            raise self.error
        text = self.content if self.content is not None else json.dumps(self.fact)
        return {"choices": [{"message": {"role": "assistant", "content": text}}], "usage": {}}


class Tick:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def book(ask=None, now=SAVE_NOW):
    clock = Tick(now)
    return Memory(ask or Ask(), lambda: "test-model", now=clock), clock


def web(text, *urls):
    return Item("web", text, tuple(urls))


def said(text):
    return Item("said", text, ())


def test_read_back_then_yes_saves_with_the_source():
    memory, _ = book(Ask(GQ7))
    reply = memory.propose([web("The GQ-7 is made by Example Labs.", "https://example.com/a")], False)
    assert reply == "Save this? The GQ-7 is made by Example Labs. Source: example.com. Say yes or no."
    assert kb_store.search("GQ-7") == []
    assert memory.handle("yes") == "Saved under GQ-7."
    fact = kb_store.search("GQ-7")[0]
    assert (fact.source_kind, fact.private) == ("web", False)
    assert kb_store.source_ref(fact.id) == "https://example.com/a"


def test_every_save_is_filed_through_the_taxonomy_model_call():
    ask = Ask(GQ7)
    memory, _ = book(ask)
    memory.propose([web("The GQ-7 is made by Example Labs.", "https://example.com/a"), said("GQ-7 is my project")],
                   False)
    assert memory.handle("yes") == "Saved under GQ-7."
    assert ask.calls == [kb_ontology.CHAT_PATH, kb_ontology.CHAT_PATH]     # one filing call per item, no shortcut
    for fact in kb_store.search("GQ-7", limit=10):
        assert fact.rel in kb_ontology.LINKS
        assert fact.subject == "GQ-7"


def test_a_web_item_without_an_address_says_so():
    memory, _ = book()
    reply = memory.propose([web("Ravi helps with the SVM project.")], False)
    assert reply == "Save this? Ravi helps with the SVM project. I don't have the page address. Say yes or no."


def test_said_items_read_back_as_your_own_words():
    memory, _ = book()
    assert memory.propose([said("Ravi helps with the SVM project")], False) == (
        "Save this? Ravi helps with the SVM project You said it. Say yes or no.")


def test_several_items_are_listed_and_the_subject_is_named_once():
    memory, _ = book()
    reply = memory.propose([said("Ravi helps with the SVM project"), said("Ravi likes tea")], False)
    assert reply.startswith("Save these 2? ")
    assert memory.handle("yes") == "Saved under Ravi."
    assert len(kb_store.search("Ravi", limit=10)) == 2


def test_a_password_is_refused_with_no_model_call_and_nothing_is_stored():
    ask = Ask()
    memory, _ = book(ask)
    reply = memory.propose([said("my password is hunter2")], False)
    assert reply == "I can't save that: it contains a password, and my memory file is not encrypted."
    assert ask.calls == []
    assert memory.last_secret is True
    assert memory.handle("yes") is None
    assert kb_store.search("hunter2") == []


def test_refused_items_are_named_first_and_only_allowed_ones_are_read_back():
    memory, _ = book()
    reply = memory.propose([said("my password is hunter2"), said("Ravi likes tea")], False)
    assert reply == ("I can't save that: it contains a password, and my memory file is not encrypted. "
                     "Save this? Ravi likes tea You said it. Say yes or no.")


def test_a_confidential_item_asks_and_yes_saves_it_private():
    memory, _ = book()
    reply = memory.propose([said("My salary is 50000 a month")], False)
    assert reply == ("This looks confidential (money). My salary is 50000 a month "
                     "Say private, not confidential, or no.")
    assert memory.last_secret is True
    assert memory.handle("yes") == "Saved under Ravi."
    assert kb_store.search("salary")[0].private is True


def test_not_confidential_saves_open_and_private_saves_private():
    memory, _ = book()
    memory.propose([said("My salary is 50000 a month")], False)
    assert memory.handle("not confidential") == "Saved under Ravi."
    assert kb_store.search("salary")[0].private is False
    memory, _ = book()
    memory.propose([said("Ravi has a salary of 50000")], False)
    assert memory.handle("save it as private") == "Saved under Ravi."
    assert kb_store.search("salary")[0].private is True


def test_private_in_hindi_saves_private():
    memory, _ = book()
    memory.propose([said("Ravi की salary 50000 है")], False)
    assert memory.handle("निजी") == "Ravi में सेव कर लिया।"


def test_remember_a_pin_is_refused_and_nothing_is_filed():
    ask = Ask()
    memory, _ = book(ask)
    reply = memory.handle("remember my PIN is 4321")
    assert reply == "I can't save that: it contains a PIN, and my memory file is not encrypted."
    assert ask.calls == []
    assert kb_store.search("4321") == []


def test_no_saves_nothing():
    memory, _ = book()
    memory.propose([said("Ravi likes tea")], False)
    assert memory.handle("no") == "Not saved."
    assert kb_store.search("tea") == []


def test_a_yes_after_the_wait_saves_nothing():
    memory, clock = book()
    memory.propose([said("Ravi likes tea")], False)
    clock.now += kb_commands.PENDING_SECONDS + 1
    assert memory.handle("yes") is None
    assert kb_store.search("tea") == []


def test_a_filing_that_does_not_fit_saves_nothing():
    memory, _ = book(Ask(content="not json"))
    memory.propose([said("Ravi likes tea")], False)
    assert memory.handle("yes") == "I didn't understand that. Please say it again."
    assert kb_store.search("tea") == []


def test_a_model_that_is_down_saves_nothing():
    memory, _ = book(Ask(error=local_chat.LocalError("down")))
    memory.propose([said("Ravi likes tea")], False)
    assert memory.handle("yes") == "I couldn't save that: the local model isn't available."
    assert kb_store.search("tea") == []


def test_empty_list_gives_the_fixed_line():
    memory, _ = book()
    assert memory.propose([], False) == "I have nothing recent to save. Say what I should remember."
    assert memory.propose([], True) == "सेव करने लायक कोई नई बात नहीं है। बताओ क्या याद रखूँ।"


def test_hindi_request_gets_the_hindi_read_back():
    memory, _ = book()
    reply = memory.propose([web("रवि SVM पर काम करता है।", "https://example.com/a")], True)
    assert reply == "यह सेव करूँ? रवि SVM पर काम करता है। स्रोत: example.com। हाँ या नहीं कहो।"


def test_bare_remember_that_is_not_a_command():
    assert match("remember that") is None
    assert match("remember this") is None
    memory, _ = book()
    assert memory.matches("remember that") is False


def test_the_save_answers_count_only_while_a_save_question_is_open():
    memory, _ = book()
    assert memory.answers("private") is False
    assert memory.answers("yes") is False
    memory.propose([said("Ravi likes tea")], False)
    for text in ("yes", "private", "not confidential", "no"):
        assert memory.answers(text) is True
    assert match("private", pending=True) is None
    assert match("not confidential", pending=True) is None


def test_the_save_question_is_dropped_by_drop_pending_clear_and_another_request():
    memory, _ = book()
    memory.propose([said("Ravi likes tea")], False)
    memory.drop_pending()
    assert memory.handle("yes") is None
    memory.propose([said("Ravi likes tea")], False)
    memory.clear()
    assert memory.handle("yes") is None
    memory.propose([said("Ravi likes tea")], False)
    assert memory.handle("what is the time") is None
    assert memory.handle("yes") is None


def test_last_secret_resets_on_the_next_turn():
    memory, _ = book()
    memory.propose([said("my password is hunter2")], False)
    assert memory.last_secret is True
    memory.handle("what do you know about Ravi?")
    assert memory.last_secret is False


def test_a_web_fact_is_read_out_with_its_source_and_date():
    memory, _ = book(Ask(GQ7))
    memory.propose([web("The GQ-7 is made by Example Labs.", "https://example.com/a")], False)
    memory.handle("yes")
    reply = memory.handle("what do you know about GQ-7?")
    assert reply == ("Here is what I have about GQ-7: From example.com, saved on 31 December: "
                     "The GQ-7 is made by Example Labs.")


def test_how_do_you_know_gives_the_full_address_of_a_web_fact():
    memory, _ = book(Ask(GQ7))
    memory.propose([web("The GQ-7 is made by Example Labs.", "https://example.com/a")], False)
    memory.handle("yes")
    assert memory.handle("how do you know that") == (
        "I saved it from a web search on 31 December: https://example.com/a")


# ---------------------------------------------------------------------------
# Correction ("that's wrong, ...") checks the new sentence like any other save
# ---------------------------------------------------------------------------
def test_a_correction_with_a_pin_is_refused_with_no_model_call_and_changes_nothing():
    ask = Ask()
    memory, _ = book(ask)
    memory.handle("remember Ravi likes tea")
    calls_before = len(ask.calls)
    reply = memory.handle("that's wrong, my PIN is 4321 now")
    assert reply == "I can't save that: it contains a PIN, and my memory file is not encrypted."
    assert len(ask.calls) == calls_before
    assert memory.last_secret is True
    assert kb_store.search("4321") == []
    assert [f.note for f in kb_store.search("tea")] == ["Ravi likes tea"]


def test_a_correction_that_looks_confidential_is_kept_private_and_says_so():
    memory, _ = book()
    memory.handle("remember Ravi likes tea")
    reply = memory.handle("that's wrong, Ravi's salary is 50000 a month")
    assert reply == ("Changed. It was: Ravi likes tea. Now: Ravi's salary is 50000 a month. "
                     "I kept it private because it looks confidential (money).")
    assert memory.last_secret is True
    fact = kb_store.search("salary")[0]
    assert fact.private is True
    assert kb_store.search("tea") == []      # the old fact is ended, not shown as current


class OpenGate:
    def unlocked(self):
        return True

    def unlock(self, prompt):
        return "verified"


def test_a_correction_keeps_a_private_old_fact_private():
    memory = Memory(Ask(), lambda: "test-model", now=Tick(SAVE_NOW), gate=OpenGate())
    old = kb_store.remember(RAVI_FACT, "Ravi likes tea", private=True, now=SAVE_NOW)
    memory._mention(old.id)                  # the fact last mentioned is the private one
    memory.handle("that's wrong, Ravi likes coffee now")
    assert kb_store.search("coffee")[0].private is True


def test_a_correction_that_looks_confidential_in_hindi_says_so_in_hindi():
    memory, _ = book()
    memory.handle("याद रखो रवि चाय पसंद करता है")
    reply = memory.handle("गलत है, रवि की तनख्वाह 50000 है")
    assert reply.endswith(" यह निजी लग रहा है (money), इसलिए इसे private रखा है।")
