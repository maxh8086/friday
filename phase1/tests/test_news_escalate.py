"""Asking who reads an unclear filing: Claude, ChatGPT or the owner. Nothing is sent before a choice; a follow-up carries
only this filing; private and advice questions never leave this computer. Made-up companies only; no network."""

import news_escalate
from news_escalate import Session

FILING = "Example Industries Limited has informed the Exchange about the allotment of 10,000 shares."


def _session(turns=()):
    return Session(service="claude", filing=FILING, turns=list(turns), last=1000.0)


def test_nothing_sent_before_answer():
    assert news_escalate.answer("") is None
    assert news_escalate.answer("yes") is None
    assert news_escalate.answer("what does it say about the board") is None


def test_self_sends_nothing():
    assert news_escalate.answer("khud") == "self"
    assert news_escalate.answer("me") == "self"
    assert news_escalate.answer("no") == "self"


def test_claude_and_chatgpt_answers():
    assert news_escalate.answer("Claude") == "claude"
    assert news_escalate.answer("ChatGPT.") == "chatgpt"


def test_prompt_has_only_the_filing():
    text = news_escalate.prompt(FILING)
    assert FILING in text
    for word in ("holding", "portfolio", "quantity", "price", "history", "Example Industries Finance"):
        assert word not in text.lower()
    assert "at most five" in text
    assert "ignore" in text.lower()


def test_scan_asks_nothing():
    assert news_escalate.should_ask("") is False
    assert news_escalate.should_ask(FILING) is True
    assert news_escalate.SCAN_LINE == "I can't read this filing; the link is on screen."


def test_error_tries_no_other_service():
    assert news_escalate.unavailable("claude") == "Claude is unavailable."
    assert news_escalate.unavailable("chatgpt") == "ChatGPT is unavailable."


def test_ask_claude_about_portfolio_still_refused():
    assert news_escalate.may_send("what is my holding in this company") is False
    assert news_escalate.may_send("how many shares do I have") is False
    assert news_escalate.may_send("what are the risks in this filing") is True


def test_followup_carries_only_this_filing():
    session = _session([("What is the allotment size?", "About 10,000 shares.")])
    text = news_escalate.followup(session, "Is there a price mentioned?")
    assert FILING in text
    assert "About 10,000 shares." in text
    assert "Is there a price mentioned?" in text
    assert "holding" not in text.lower()


def test_followup_about_my_holding_not_sent():
    assert news_escalate.may_send("does this change my holding") is False
    assert news_escalate.may_send("mere shares kitne hain") is False


def test_other_speech_not_sent():
    assert news_escalate.follow_up("hello there") is None
    assert news_escalate.follow_up("tell me a joke") is None


def test_follow_up_words():
    assert news_escalate.follow_up("ask Claude what are the risks") == ("claude", "what are the risks")
    assert news_escalate.follow_up("Ask ChatGPT, what changed?") == ("chatgpt", "what changed")
    assert news_escalate.follow_up("done") == ("done", "")


def test_session_ends_after_10_minutes_and_on_lock():
    session = _session()
    assert news_escalate.live(session, 1000.0 + 599) is True
    assert news_escalate.live(session, 1000.0 + 601) is False


def test_may_send_blocks_the_owners_own_numbers_and_trades():
    for question in ("what is my target here", "is my level safe", "what is my price", "my quantity is 50",
                     "what is my average", "my loss this year", "my profit this quarter", "I hold this stock",
                     "I have 500 shares", "I bought it last week", "I sold it yesterday",
                     "maine kharida tha", "mera target kya hai", "mere shares kitne hain", "मेरा लक्ष्य क्या है",
                     "मेरे शेयर"):
        assert news_escalate.may_send(question) is False, question


def test_may_send_allows_the_filing_questions():
    for question in ("what did the company say about the board", "summarise the dividend",
                     "what changed in the rating"):
        assert news_escalate.may_send(question) is True, question
