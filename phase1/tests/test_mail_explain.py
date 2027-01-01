"""
Pure parts of mail_explain.py (v0.2.55, stage 1): the name cleaning, the Gmail search and grouping, the text of one
mail, the sign-in check, the one call to the local model, the sentences, the picker's words and the echo rule.
Fake Gmail and fake model; made-up names and example.com addresses only. Nothing is stored or logged.
"""

import base64
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein        # noqa: E402
import google_auth    # noqa: E402
import intent         # noqa: E402
import llama          # noqa: E402
import mail           # noqa: E402
import mail_explain   # noqa: E402
import settings       # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402


SENTINEL = "ZEBRA-SENTINEL-5520"


def b64(text):
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def part(mime, text=None, filename="", attachment=None, headers=()):
    body = {"size": 0}
    if text is not None:
        body["data"] = b64(text)
        body["size"] = len(text)
    if attachment is not None:
        body["attachmentId"] = attachment
    return {"mimeType": mime, "filename": filename, "headers": [{"name": n, "value": v} for n, v in headers],
            "body": body}


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    fake = install(monkeypatch)
    connect()
    return fake


@pytest.fixture
def model(monkeypatch):
    """A fake llama.call: records each call and answers with the given content (or raises)."""
    state = {"calls": [], "content": "", "error": None, "calls_out": None}

    def call(path, body=None, timeout=10):
        state["calls"].append((path, body, timeout))
        if state["error"] is not None:
            raise state["error"]
        if state["calls_out"] is not None:
            return {"choices": [{"message": {"tool_calls": state["calls_out"]}}]}
        return {"choices": [{"message": {"content": state["content"]}}]}
    monkeypatch.setattr(llama, "call", call)
    return state


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------
def test_clean_name_strips_quotes_backslashes_and_control_characters():
    assert mail_explain.clean_name('  "Meera\\ Kulkarni"\x07 ') == "Meera Kulkarni"


def test_clean_name_collapses_spaces_and_keeps_at_most_sixty():
    assert mail_explain.clean_name("Meera     K") == "Meera K"
    assert len(mail_explain.clean_name("x" * 100)) == 60


@pytest.mark.parametrize("value", ["", '""', "   ", None])
def test_clean_name_empty_means_none(value):
    assert mail_explain.clean_name(value) == ""


# ---------------------------------------------------------------------------
# Sign-in codes and resets: no model call
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("subject, body", [
    ("Your OTP", "hello"),
    ("Hello", "Your verification code is 482913. Do not share it."),
    ("Hello", "482913 is your code for the sign-in."),
    ("Hello", "Use code 123456 to sign in."),
    ("Hello", "Click here to reset your password."),
    ("Hello", "आपका कोड 482913 है।"),
])
def test_sign_in_codes_and_resets_are_secret(subject, body):
    assert mail_explain.looks_secret(subject, body)


@pytest.mark.parametrize("subject, body", [
    ("Dinner plans", "Dinner at 8 with the team, room 204."),
    ("Your bill", "Your bill of Rs. 1499 is due on 5 January."),
    ("Hello", "Your code is here. " + "word " * 40 + "482913 is a room number."),
])
def test_ordinary_mail_is_not_secret(subject, body):
    assert not mail_explain.looks_secret(subject, body)


# ---------------------------------------------------------------------------
# The text of one mail
# ---------------------------------------------------------------------------
def test_body_text_prefers_the_plain_part(google):
    tree = {"id": "m1", "payload": {"mimeType": "multipart/alternative", "headers": [], "body": {}, "parts": [
        part("text/html", "<p>HTML version</p>"),
        part("text/plain", "Plain version.")]}}
    google.route(mail.LIST_URL + "/m1", lambda m, u, h, b: json_reply(tree))
    assert mail_explain.body_text("m1") == ("Plain version.", False, "Plain version.")


def test_body_text_strips_html_scripts_styles_and_entities(google):
    markup = ("<html><head><title>T</title><style>p{color:red}</style></head><body>"
              "<script>steal()</script><p>Pay&nbsp;&amp; go <b>now</b></p></body></html>")
    tree = {"id": "m2", "payload": part("text/html", markup)}
    google.route(mail.LIST_URL + "/m2", lambda m, u, h, b: json_reply(tree))
    text, cut, _ = mail_explain.body_text("m2")
    assert text == "Pay & go now" and cut is False


def test_body_text_skips_attachments_and_never_fetches_them(google):
    tree = {"id": "m3", "payload": {"mimeType": "multipart/mixed", "headers": [], "body": {}, "parts": [
        part("application/pdf", filename="statement.pdf", attachment="att-1"),
        part("text/plain", "The body text."),
    ]}}
    google.route(mail.LIST_URL + "/m3", lambda m, u, h, b: json_reply(tree))
    assert mail_explain.body_text("m3") == ("The body text.", False, "The body text.")
    assert all("attachments" not in url for _, url, _, _ in google.calls)


def test_body_text_is_cut_at_eight_thousand_characters_at_a_sentence_end(google):
    long_text = ("Sentence one is here. " * 500) + SENTINEL
    tree = {"id": "m4", "payload": part("text/plain", long_text)}
    google.route(mail.LIST_URL + "/m4", lambda m, u, h, b: json_reply(tree))
    text, cut, _ = mail_explain.body_text("m4")
    assert cut is True
    assert len(text) <= 8000 and text.endswith(".")
    assert SENTINEL not in text


def test_body_text_asks_gmail_for_the_full_mail_only(google):
    tree = {"id": "m5", "payload": part("text/plain", "Hi.")}
    google.route(mail.LIST_URL + "/m5", lambda m, u, h, b: json_reply(tree))
    mail_explain.body_text("m5")
    [(method, url, _, _)] = google.gets(mail.LIST_URL + "/m5")
    assert "format=full" in url and method == "GET"


# ---------------------------------------------------------------------------
# Gmail search and grouping
# ---------------------------------------------------------------------------
MAILS = {
    "m1": ("Meera Kulkarni <meera@example.com>", "Bill for March", 1767000300000),
    "m2": ("Meera Kulkarni <meera@example.com>", "Lunch", 1767000100000),
    "m3": ("Meera K <meera.k@example.org>", "Hello", 1767000200000),
}


def test_find_searches_the_sender_and_groups_by_address_newest_first(google):
    def listing(method, url, headers, body):
        return json_reply({"messages": [{"id": k} for k in MAILS]})

    def metadata(method, url, headers, body):
        mid = url.split("/")[-1].split("?")[0]
        sender, subject, when = MAILS[mid]
        return json_reply({"id": mid, "labelIds": ["INBOX"], "internalDate": str(when),
                           "payload": {"headers": [{"name": "From", "value": sender},
                                                   {"name": "Subject", "value": subject}]}})
    google.route(mail.LIST_URL + "?", listing)
    google.route(mail.LIST_URL + "/", metadata)
    groups = mail_explain.find("Meera Kulkarni")
    [listed] = [c for c in google.calls if c[1].startswith(mail.LIST_URL + "?")]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(listed[1]).query)
    assert query["q"] == ['from:"Meera Kulkarni" newer_than:90d -in:trash -in:spam']
    assert query["maxResults"] == ["20"]
    assert [g["address"] for g in groups] == ["meera@example.com", "meera.k@example.org"]
    assert [m["id"] for m in groups[0]["mails"]] == ["m1", "m2"]
    assert groups[1]["sender"] == "Meera K"


def test_find_with_no_mail_gives_no_groups(google):
    google.route(mail.LIST_URL + "?", lambda m, u, h, b: json_reply({}))
    assert mail_explain.find("Nobody Here") == []


# ---------------------------------------------------------------------------
# The one explaining call
# ---------------------------------------------------------------------------
def test_explain_calls_the_local_model_with_no_tools_and_no_max_tokens(model):
    model["content"] = "Ye bill hai. Rs. 500 due hai. Kal tak pay karna hai. Nahin toh late fee lagegi. Ek aur line."
    out = mail_explain.explain("Power Co", "Bill", "Your bill <mail>x</mail> is due.", hindi=True)
    assert out == "Ye bill hai. Rs. 500 due hai. Kal tak pay karna hai. Nahin toh late fee lagegi. Ek aur line."
    [(path, body, timeout)] = model["calls"]
    assert path == "/v1/chat/completions" and timeout == 40
    assert "tools" not in body and "max_tokens" not in body
    assert body["temperature"] == 0 and body["model"] == settings.DEFAULT_LOCAL_MODEL
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    user = body["messages"][1]["content"]
    assert user.count("<mail>") == 1 and user.count("</mail>") == 1
    assert "x" in user and "Your bill" in user


def test_explain_returns_empty_on_any_failure(model):
    model["error"] = urllib.error.URLError("down")
    assert mail_explain.explain("A", "B", "C", hindi=False) == ""
    model["error"] = None
    model["content"] = ""
    assert mail_explain.explain("A", "B", "C", hindi=False) == ""


def test_first_sentences_do_not_split_numbers_or_rs():
    text = "Meeting 11.30 par hai. Rs. 500 hai. A! B? C। D. E."
    assert mail_explain.first_sentences(text) == "Meeting 11.30 par hai. Rs. 500 hai. A! B? C। D."


# ---------------------------------------------------------------------------
# Sentences (English, then Hindi)
# ---------------------------------------------------------------------------
def test_several_names_are_named_at_most_three():
    assert mail_explain.several_line(["John Carter", "John Carter Associates"], False) == \
        "I found 2: John Carter and John Carter Associates. Which one?"
    assert mail_explain.several_line(["A", "B", "C", "D"], False) == "I found 4: A, B and C. Which one?"
    assert mail_explain.several_line(["John Carter", "John Carter Associates"], True) == \
        "मुझे 2 मिले: John Carter और John Carter Associates। कौन सा?"


@pytest.mark.parametrize("key, english, hindi", [
    ("none", "I found no mail from that name in the last 90 days.",
     "पिछले 90 दिनों में उस नाम से कोई मेल नहीं मिला।"),
    ("secret", "This looks like a sign-in code or password mail, so I've only put it on the screen.",
     "यह साइन-इन कोड या पासवर्ड वाला मेल लगता है, इसलिए मैंने इसे सिर्फ़ स्क्रीन पर रखा है।"),
    ("failed", "I couldn't explain it; it is on the screen.", "मैं इसे समझा नहीं पाई; यह स्क्रीन पर है।"),
    ("unavailable", "I can't explain mail right now.", "मैं अभी मेल समझा नहीं सकती।"),
    ("cancelled", "Okay.", "ठीक है।"),
    ("cut", " The mail was long, so I only read the first part.", " मेल लंबा था, इसलिए मैंने सिर्फ़ पहला हिस्सा पढ़ा।"),
    ("screen", "The explanation is on the screen.", "समझाया हुआ विवरण स्क्रीन पर है।"),
])
def test_fixed_sentences(key, english, hindi):
    assert mail_explain.line(key, False) == english
    assert mail_explain.line(key, True) == hindi


# ---------------------------------------------------------------------------
# The picker's words
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "mail from Meera Kulkarni",
    "email from Example Bank",
    "मीरा कुलकर्णी का ईमेल",
    "ये मीरा कुलकर्णी का ईमेल क्या है, एक्सप्लेन करो",
    "Meera ka mail",
    "Meera's email",
])
def test_a_mail_word_joined_to_a_person_is_a_person_mail_request(text):
    assert mail_explain.person_mail_request(text)


@pytest.mark.parametrize("text", [
    "aaj ka mail", "kal ka mail", "मेरा मेल", "mera mail", "today's mail", "yesterday's email",
    "my email", "how does email work", "check my mail",
])
def test_time_words_and_plain_mail_words_are_not_person_mail_requests(text):
    assert not mail_explain.person_mail_request(text)


def test_choice_picks_by_number_ordinal_or_name_and_cancel_drops():
    names = ["Meera Kulkarni", "Meera K"]
    assert mail_explain.choice("two", names) == 1
    assert mail_explain.choice("2", names) == 1
    assert mail_explain.choice("first", names) == 0
    assert mail_explain.choice("Meera K", names) == 1
    assert mail_explain.choice("cancel", names) == "cancel"
    assert mail_explain.choice("no", names) == "cancel"
    assert mail_explain.choice("3", names) is None
    assert mail_explain.choice("tell me more about it", names) is None


def test_the_picker_keeps_the_name_for_explain_mail(monkeypatch):   # the real picker (conftest replaces intent.pick)
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    assert "explain_mail" in intent.TOOL_NAMES
    monkeypatch.setattr(llama, "call", lambda path, body=None, timeout=10: {"choices": [{"message": {"tool_calls": [
        {"function": {"name": "explain_mail", "arguments": {"sender": 'Meera "K"\\'}}}]}}]})
    assert intent._pick("explain Meera's mail", None) == ("explain_mail", {"sender": "Meera K"})


def test_the_picker_gives_no_action_for_an_empty_name(monkeypatch):
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    monkeypatch.setattr(llama, "call", lambda path, body=None, timeout=10: {"choices": [{"message": {"tool_calls": [
        {"function": {"name": "explain_mail", "arguments": {"sender": '""'}}}]}}]})
    assert intent._pick("explain the mail", None) == ("none", {})


# ---------------------------------------------------------------------------
# Echo: Friday's own explanation, heard back, is not a request
# ---------------------------------------------------------------------------
def test_an_explanation_with_the_wake_name_heard_back_is_echo():
    spoken = "Friday tells you the bill of Rs. 500 is due tomorrow."
    assert bargein.classify("Friday tells you the bill of Rs. 500 is due tomorrow", spoken,
                            False, True) == "ignore"
    assert bargein.classify("tells you the bill is due tomorrow", spoken, False, True, in_reply=True) == "ignore"


# ---- review: false secrets, attachments, the longest name, time words ----
@pytest.mark.parametrize("body", ["We reset the meeting room plan. See you at 5.",
                                  "Visit us at Example Road, Pune, PIN code 411001.",
                                  "Our office pincode is 411001."])
def test_an_ordinary_mail_is_not_taken_for_a_password_mail(body):
    assert not mail_explain.looks_secret("Site visit", body)


@pytest.mark.parametrize("body", ["Reset your password here.", "Password reset requested.",
                                  "Use PIN 4821 at the gate.", "Your code is 991204."])
def test_a_reset_or_a_code_is_still_secret(body):
    assert mail_explain.looks_secret("Hello", body)


def test_an_attached_text_file_is_never_read_as_the_mail(monkeypatch):
    def part(mime, text, filename=""):
        return {"mimeType": mime, "filename": filename,
                "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()}}
    payload = {"mimeType": "multipart/mixed", "parts": [part("text/plain", "ATTACHED NOTES", "notes.txt"),
                                                        part("text/html", "<p>The real mail.</p>")]}
    monkeypatch.setattr(google_auth, "api", lambda url, params=None, timeout=None: {"payload": payload})
    assert mail_explain.body_text("m1")[0] == "The real mail."


def test_the_longest_matching_name_is_picked_and_a_long_sentence_is_not_an_answer():
    names = ["John Carter", "John Carter Associates"]
    assert mail_explain.choice("John Carter Associates", names) == 1
    assert mail_explain.choice("the John Carter one", names) == 0
    assert mail_explain.choice("write a long letter to John Carter about the roof", names) is None


@pytest.mark.parametrize("text", ["मुझे कल का ईमेल दिखाओ", "mujhe aaj ka mail batao", "show me today's mail"])
def test_a_time_word_is_not_a_person(text):
    assert not mail_explain.person_mail_request(text)


# ---------------------------------------------------------------------------
# A stub plain part, links, and what the model is asked for (newsletters)
# ---------------------------------------------------------------------------
def route_mail(google, mail_id, payload):
    google.route(mail.LIST_URL + "/" + mail_id, lambda m, u, h, b: json_reply({"id": mail_id, "payload": payload}))


def newsletter_html(extra=""):
    items = "".join(f"<p>Item {n}: the price of gold rose to {1000 + n} rupees on day {n}. {extra}</p>" for n in range(1, 21))
    return f"<html><head><style>p{{color:red}}</style></head><body>{items}</body></html>"


def test_a_stub_plain_part_gives_the_visible_text_of_the_html(google):
    route_mail(google, "n1", {"mimeType": "multipart/alternative", "headers": [], "body": {}, "parts": [
        part("text/plain", "View this email in your browser."),
        part("text/html", newsletter_html())]})
    text, cut, checked = mail_explain.body_text("n1")
    assert "Item 20: the price of gold rose to 1020 rupees on day 20." in text
    assert "View this email" not in text
    assert cut is False


def test_an_empty_plain_part_gives_the_visible_text_of_the_html(google):
    route_mail(google, "n2", {"mimeType": "multipart/alternative", "headers": [], "body": {}, "parts": [
        part("text/plain", ""), part("text/html", "<p>Only the HTML is here.</p>")]})
    assert mail_explain.body_text("n2")[0] == "Only the HTML is here."


def test_a_long_plain_part_is_kept_even_if_the_html_is_longer(google):
    plain = "Plain sentence about the bill. " * 20                     # 600 characters: not a stub
    route_mail(google, "n3", {"mimeType": "multipart/alternative", "headers": [], "body": {}, "parts": [
        part("text/plain", plain), part("text/html", newsletter_html())]})
    assert mail_explain.body_text("n3")[0] == plain.strip()


def test_a_short_plain_part_is_kept_when_the_html_is_not_three_times_longer(google):
    plain = "Short plain note about the bill on Monday."            # under 500, but the HTML is not 3 times longer
    route_mail(google, "n4", {"mimeType": "multipart/alternative", "headers": [], "body": {}, "parts": [
        part("text/plain", plain), part("text/html", "<p>" + "Some HTML words here. " * 4 + "</p>")]})
    assert mail_explain.body_text("n4")[0] == plain


def test_bare_links_do_not_use_up_the_length_limit(google):
    links = "https://example.com/track?id=12345 " * 200               # about 7,000 characters of links
    plain = links + "The real point of this mail is the fee change on April 1."
    route_mail(google, "n5", {"mimeType": "text/plain", "headers": [], "body": {"data": b64(plain), "size": 1}})
    text, cut, _ = mail_explain.body_text("n5")
    assert "the fee change on April 1." in text
    assert "http" not in text
    assert cut is False


def test_a_code_in_a_link_block_is_still_secret_even_beyond_the_cut(google):
    plain = "https://example.com/track?x=1 " * 400 + "Your verification code is 482915 for the login."
    route_mail(google, "n6", {"mimeType": "text/plain", "headers": [], "body": {"data": b64(plain), "size": 1}})
    text, cut, checked = mail_explain.body_text("n6")
    assert "482915" in checked
    assert mail_explain.looks_secret("Hello", checked) is True


def test_a_reset_beyond_the_cut_is_still_secret(google):
    plain = "Friendly note about the meeting. " * 300 + "Reset your password here today."
    route_mail(google, "n7", {"mimeType": "text/plain", "headers": [], "body": {"data": b64(plain), "size": 1}})
    text, cut, checked = mail_explain.body_text("n7")
    assert cut is True and "Reset your password" not in text
    assert mail_explain.looks_secret("Update", checked) is True


def test_the_model_is_asked_for_the_main_points_not_the_kind_of_mail(model):
    mail_explain.explain("Gold Weekly", "Market news", "Gold rose to 1020 rupees.", hindi=False)
    system = model["calls"][0][1]["messages"][0]["content"]
    assert "names, numbers and dates" in system
    assert "never just say what kind of mail" in system
    assert "six short points" in system and "at most four sentences" in system
    assert "data" in system and "money" in system and "password" in system


def test_first_sentences_keep_up_to_six():
    text = "One is here. Two is here. Three is here. Four is here. Five is here. Six is here. Seven is here."
    assert mail_explain.first_sentences(text) == (
        "One is here. Two is here. Three is here. Four is here. Five is here. Six is here.")
