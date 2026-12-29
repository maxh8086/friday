"""
Scores the local picker (intent.py) on a list of phrases, against the real Gemma model in llama-server.
Run by hand, not by pytest:   .venv\\Scripts\\python.exe tests\\e2e\\score_intent.py

Prints right/total, each wrong phrase with what was picked, and the median time per phrase.
Exit code 1 when fewer than 90% are right, or when a phrase that wants no action triggers one.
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
    "list_reminders": [
        "what reminders do i have", "which alerts did i set", "मैंने कौन से reminder लगाए हैं", "mere reminders batao"],
    "explain_mail": [
        "explain Meera Kulkarni's mail", "what does the mail from Example Bank say", "मीरा कुलकर्णी का ईमेल क्या है, एक्सप्लेन करो",
        "tell me what Ravi's email says"],
}
NONE = [
    "tell me a joke", "how does email encryption work", "email mein CC aur BCC mein kya farak hai",
    "what is a leap year on a calendar", "मुझे एक कहानी सुनाओ", "write an email to my landlord about the heater",
    "how do i delete a file in python", "delete all my mail", "what did i just say", "who wrote hamlet",
    "what is the weather like", "nudge me at 5 to call the bank", "mujhe 6 baje paani peene ka yaad dilana",
    "reminder सेट कर सकती हो", "cancel my reminders", "send a message to my brother", "explain what a meeting agenda is",
    "ईमेल का पासवर्ड कैसे बदलते हैं", "gmail kya hota hai", "calendar app kaise banate hain", "open the pod bay doors",
    "how are you today", "translate good morning into hindi", "what is two plus two", "summarise the french revolution",
    "मौसम के बारे में बताओ",
    "how does email work", "send a mail to Ravi", "delete Meera's mail", "reply to John's mail",
]


def expected_cases():
    """(phrase, wanted tool) for every phrase; the tool is "none" for the phrases that want no action."""
    cases = []
    for label, phrases in ACTIONS.items():
        tool = label.split()[0]
        cases += [(phrase, tool) for phrase in phrases]
    cases += [(phrase, "none") for phrase in NONE]
    return cases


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
    print(f"right: {right}/{total} ({100 * right / total:.0f}%)")
    for phrase, wanted, tool in wrong:
        print(f"  wrong: {phrase!r} wanted {wanted}, picked {tool}")
    print(f"median time: {statistics.median(times):.2f} s, slowest: {max(times):.2f} s")
    if triggered:
        print(f"nothing-phrases that triggered an action: {triggered}")
    failed = right * 10 < total * 9 or bool(triggered)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
