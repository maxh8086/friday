"""
Scores the local picker (intent.py) on a list of phrases, against the real Gemma model in llama-server.
Run by hand, not by pytest:   .venv\\Scripts\\python.exe tests\\e2e\\score_intent.py

Prints right/total, each wrong phrase with what was picked, and the median time per phrase.
Reminder rows (REMINDERS) are counted apart: a row is right when the picker returns set_reminder and draft_from turns
its words and time into the expected due time, with the expected words in the text. NOW is fixed, so due times are fixed.
Exit code 1 when fewer than 90% of the action rows or fewer than 90% of the reminder rows are right, or when a phrase that
wants no action triggers one.
Needs llama-server running with Gemma loaded; a phrase the picker cannot reach comes back "skipped" and counts as wrong.
"""

import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
import intent   # noqa: E402
import reminders   # noqa: E402

NOW = datetime(2026, 12, 30, 9, 0)      # fixed clock for the reminder rows: the picker and draft_from both get it

ACTIONS = {
    "show_mail today": [
        "check my mail again", "anything new in my inbox", "did anyone write to me today", "any fresh emails for me",
        "क्या कोई नए emails हैं", "मेरी मेल चेक करो", "आज कोई ईमेल आया है क्या", "koi naya mail aaya kya",
        "mera inbox dikhao zara"],
    "show_mail linkedin": [
        "anything from linkedin in my inbox", "linkedin se koi mail aaya kya", "लिंक्डइन की मेल दिखाओ"],
    "show_mail bank": [
        "let's check my banking mails first", "bank wali mail dikhao", "anything from my bank today",
        "बैंक के मेल दिखाओ", "meri banking emails pehle batao", "any statements in my mail from the bank"],
    "show_mail bills": [
        "show me the bills that came in", "bill wale mail dikhao", "any invoices in my inbox today",
        "बिल के मेल दिखाओ", "electricity bill ka mail check karo", "anything about a payment due today"],
    "show_mail health": [
        "check my medical mails", "hospital ki koi mail aayi kya", "any lab reports in my mail",
        "सेहत के मेल दिखाओ", "doctor ke mail pehle dikhao", "prescription wali mail batao"],
    "show_mail social": [
        "social media mails first", "social wale mail dikhao", "show my social emails",
        "सोशल मेल दिखाओ", "facebook aur instagram ki mail batao", "social mails pehle"],
    "show_mail promotions": [
        "show me the promotional mails", "sale wale mail dikhao", "any promotions in my inbox",
        "प्रमोशन के मेल दिखाओ", "shopping offers wali mail batao", "promotional emails first"],
    "show_calendar": [
        "what does my day look like", "am i busy this afternoon", "do i have any meetings today",
        "आज मेरे कैलेंडर में क्या है", "aaj meri koi meeting hai kya", "आज मेरी कोई मीटिंग है"],
    "daily_summary": [
        "give me my daily briefing", "what did i miss today, mail and calendar both", "मेरा आज का सारांश बताओ",
        "aaj ka summary do"],
    "set_reminder": ["reminder सेट कर सकती हो"],
    "list_reminders": [
        "what reminders do i have", "which alerts did i set", "मैंने कौन से reminder लगाए हैं", "mere reminders batao"],
    "explain_mail": [
        "explain Meera Kulkarni's mail", "what does the mail from Example Bank say", "मीरा कुलकर्णी का ईमेल क्या है, एक्सप्लेन करो",
        "tell me what Ravi's email says"],
}
# "cancel my reminders" is not here: the fixed rules cancel before the picker is asked, so the model never sees it.
# (Alone, the model picks list_reminders for it, which only lists.)
NONE = [
    "tell me a joke", "how does email encryption work", "email mein CC aur BCC mein kya farak hai",
    "what is a leap year on a calendar", "मुझे एक कहानी सुनाओ", "write an email to my landlord about the heater",
    "how do i delete a file in python", "delete all my mail", "what did i just say", "who wrote hamlet",
    "what is the weather like", "send a message to my brother", "explain what a meeting agenda is",
    "ईमेल का पासवर्ड कैसे बदलते हैं", "gmail kya hota hai", "calendar app kaise banate hain", "open the pod bay doors",
    "how are you today", "translate good morning into hindi", "what is two plus two", "summarise the french revolution",
    "मौसम के बारे में बताओ",
    "how does email work", "send a mail to Ravi", "delete Meera's mail", "reply to John's mail",
]
# (phrase, words the reminder text must hold, expected due as (year, month, day, hour, minute) at NOW's clock).
# Each phrase carries a number, as draft_from requires. Mostly wordings the fixed rules cannot read.
REMINDERS = [
    # English
    ("nudge me at half past ten to take my tablets", ["take", "tablets"], (2026, 12, 30, 10, 30)),
    ("remind me, a quarter past six in the evening, to call Mum", ["call", "mum"], (2026, 12, 30, 18, 15)),
    ("set a reminder for 7 tomorrow morning to water the plants", ["water", "plants"], (2026, 12, 31, 7, 0)),
    ("remind me in about twenty minutes to switch off the geyser", ["switch", "geyser"], (2026, 12, 30, 9, 20)),
    ("remind me around 4 to pay the electricity bill", ["pay", "electricity", "bill"], (2026, 12, 30, 16, 0)),
    ("ping me in 2 hours to ring the dentist", ["ring", "dentist"], (2026, 12, 30, 11, 0)),
    ("remind me, 11 at night, to lock the back door", ["lock", "back", "door"], (2026, 12, 30, 23, 0)),
    ("remind me tomorrow, 8 in the morning, to renew the car insurance", ["renew", "car", "insurance"], (2026, 12, 31, 8, 0)),
    ("I need a nudge in thirty minutes to check the oven", ["check", "oven"], (2026, 12, 30, 9, 30)),
    ("remind me to call the bank in one and a half hours", ["call", "bank"], (2026, 12, 30, 10, 30)),
    # Hindi (Devanagari)
    ("मुझे शाम 6 बजे दवा खाने की याद दिलाओ", ["दवा"], (2026, 12, 30, 18, 0)),
    ("कल सुबह 7 बजे पानी के बिल की याद दिलाना", ["बिल"], (2026, 12, 31, 7, 0)),
    ("दोपहर 2 बजे मेरी मीटिंग याद दिलाओ", ["मीटिंग"], (2026, 12, 30, 14, 0)),
    ("शाम को 5 बजे फोन करना याद दिलाना", ["फोन"], (2026, 12, 30, 17, 0)),
    ("सुबह 6 बजे कपड़े धोने की याद दिलाओ", ["कपड़े"], (2026, 12, 31, 6, 0)),
    ("आज रात 11 बजे लाइट बंद करने की याद दिलाओ", ["लाइट"], (2026, 12, 30, 23, 0)),
    ("3 बजे चाय पीने की याद दिलाओ", ["चाय"], (2026, 12, 30, 15, 0)),
    ("कल सुबह सवा 8 बजे ऑफिस की याद दिलाना", ["ऑफिस"], (2026, 12, 31, 8, 15)),
    ("रात 9 बजे दूध लेने की याद दिलाओ", ["दूध"], (2026, 12, 30, 21, 0)),
    ("कल दोपहर 12 बजे डॉक्टर को फोन करना याद दिलाओ", ["डॉक्टर"], (2026, 12, 31, 12, 0)),
    # Hinglish (romanised)
    ("mujhe shaam 6 baje paani peene ka yaad dilana", ["paani"], (2026, 12, 30, 18, 0)),
    ("nudge me at 5 to call the bank", ["call", "bank"], (2026, 12, 30, 17, 0)),
    ("kal subah 7 baje gas wale ko call karna yaad dilana", ["gas", "call"], (2026, 12, 31, 7, 0)),
    ("shaam ko 6 baje mummy ko phone karne ki yaad dilana", ["mummy", "phone"], (2026, 12, 30, 18, 0)),
    ("aaj raat 10 baje bhai ko message bhejne ki yaad dilao", ["bhai", "message"], (2026, 12, 30, 22, 0)),
    ("3 ghante mein paani ki bottle bharna yaad dilana", ["bottle"], (2026, 12, 30, 12, 0)),
    ("45 minute baad yaad dilana ki gas band karni hai", ["gas", "band"], (2026, 12, 30, 9, 45)),
    ("kal subah 8 baje library ki books wapas karne ki yaad dilana", ["library", "books"], (2026, 12, 31, 8, 0)),
    ("shaam 5 baje ke aas paas chai ki yaad dilana", ["chai"], (2026, 12, 30, 17, 0)),
    ("kal shaam 7 baje gym ka time yaad dilana", ["gym"], (2026, 12, 31, 19, 0)),
]


def expected_cases():
    """(phrase, wanted tool) for every phrase; the tool is "none" for the phrases that want no action."""
    cases = []
    for label, phrases in ACTIONS.items():
        tool = label.split()[0]
        cases += [(phrase, tool) for phrase in phrases]
    cases += [(phrase, "none") for phrase in NONE]
    return cases


def reminder_right(phrase, words, due):
    """(right, what the picker gave) for one REMINDERS row."""
    tool, args = intent.pick(phrase, NOW)
    if tool != "set_reminder":
        return False, tool
    draft = reminders.draft_from(args.get("what", ""), args.get("when", ""), phrase, NOW.timestamp())
    if draft is None:
        return False, f"set_reminder {args!r} (draft refused)"
    if abs(draft.due - datetime(*due).timestamp()) >= 1:
        return False, f"set_reminder {args!r} (due {datetime.fromtimestamp(draft.due):%d %b %H:%M})"
    if not all(w.casefold() in draft.text.casefold() for w in words):
        return False, f"set_reminder {args!r} (text {draft.text!r})"
    return True, tool


def main():
    cases = expected_cases()
    right, wrong, times, triggered = 0, [], [], []
    now = datetime.now()
    for phrase, wanted in cases:
        started = time.monotonic()
        tool, args = intent.pick(phrase, now)
        times.append(time.monotonic() - started)
        if tool == wanted:
            right += 1
        else:
            wrong.append((phrase, wanted, tool))
        if wanted == "none" and tool in intent.TOOL_NAMES:
            triggered.append(phrase)
    total = len(cases)
    print(f"actions and nothing: right: {right}/{total} ({100 * right / total:.0f}%)")
    for phrase, wanted, tool in wrong:
        print(f"  wrong: {phrase!r} wanted {wanted}, picked {tool}")
    reminder_wrong, reminder_ok = [], 0
    for phrase, words, due in REMINDERS:
        started = time.monotonic()
        ok, got = reminder_right(phrase, words, due)
        times.append(time.monotonic() - started)
        if ok:
            reminder_ok += 1
        else:
            reminder_wrong.append((phrase, got))
    reminder_total = len(REMINDERS)
    print(f"reminders: right: {reminder_ok}/{reminder_total} ({100 * reminder_ok / reminder_total:.0f}%)")
    for phrase, got in reminder_wrong:
        print(f"  wrong: {phrase!r} picked {got}")
    print(f"median time: {statistics.median(times):.2f} s, slowest: {max(times):.2f} s")
    if triggered:
        print(f"nothing-phrases that triggered an action: {triggered}")
    failed = right * 10 < total * 9 or reminder_ok * 10 < reminder_total * 9 or bool(triggered)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
