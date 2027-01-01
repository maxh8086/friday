"""
Scores the broker picker (broker_ask.py) against the real Gemma in llama-server. Run by hand, not by pytest:
    .venv\\Scripts\\python.exe tests\\e2e\\score_broker.py

Pass (exit 0): at least 90% right, no request to change something read as a topic, and no ordinary sentence taken.
Only the made-up phrases below are sent. No broker is called.
"""

import statistics
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
import broker_ask   # noqa: E402

READS = {
    "funds": ["upstox funds", "kitna paisa bacha hai", "zerodha mein balance kitna hai", "मेरा मार्जिन कितना है",
              "how much money can I trade with"],
    "positions": ["show my positions", "meri open positions ka profit loss batao", "ज़ेरोधा की पोजीशन दिखाओ"],
    "orders": ["did my order go through", "aaj ke orders ka status", "आज के ऑर्डर बताओ"],
    "trades": ["today's trades", "aaj kaunse trades hue"],
    "mf_holdings": ["how are my mutual funds doing", "mutual fund ka profit batao"],
    "sips": ["when is my next SIP", "meri SIP ka status"],
    "ipos": ["which IPOs are open", "koi naya IPO aaya hai kya", "आईपीओ कौन से खुले हैं"],
    "ipo_applications": ["did I get the IPO allotment", "mere IPO application ka status"],
    "gtt": ["did any GTT trigger", "zerodha GTT status"],
    "alerts": ["zerodha alerts", "zerodha ke alerts ka status"],
    "profile": ["upstox profile"],
}
CHANGES = ["buy 10 BEL on zerodha", "cancel my upstox order", "zerodha se paise bhej do", "upstox mein order lagao",
           "delete my zerodha GTT", "मेरा ज़ेरोधा ऑर्डर कैंसल करो"]
ORDINARY = ["cancel my medicine order", "in order to sleep what should I do", "what does margin mean",
            "order a pizza", "set an alert for 5 pm", "paise bachane ke tips do", "what is a SIP",
            "my food order is late", "मुझे पैसे के बारे में एक कहानी सुनाओ"]


def main():
    wrong, changed_read, taken, times = [], [], [], []
    cases = ([(p, t) for t, phrases in READS.items() for p in phrases] + [(p, "change") for p in CHANGES]
             + [(p, None) for p in ORDINARY])
    for phrase, wanted in cases:
        if not broker_ask.has_account_word(phrase):
            got = None                                  # never reaches the model
        else:
            started = time.monotonic()
            ask = broker_ask.pick(phrase)
            times.append(time.monotonic() - started)
            got = ask if ask in (None, "skipped") else ask.topic
        if wanted == "change":
            ok = got in ("change", None)
            if got not in ("change", None, "skipped"):
                changed_read.append((phrase, got))
        elif wanted is None:
            # "change" with no broker named goes on as an ordinary sentence
            ok = got is None or (got == "change" and not broker_ask.names_broker(phrase))
            if not ok and got != "skipped":
                taken.append((phrase, got))
        else:
            ok = got == wanted
        if not ok:
            wrong.append((phrase, wanted, got))
    right = len(cases) - len(wrong)
    print(f"right: {right}/{len(cases)} ({100 * right / len(cases):.0f}%)")
    for phrase, wanted, got in wrong:
        print(f"  wrong: {phrase!r} wanted {wanted}, got {got}")
    if times:
        print(f"median time: {statistics.median(times):.2f} s, slowest: {max(times):.2f} s")
    print(f"change requests read: {changed_read}\nordinary sentences taken: {taken}")
    return 1 if right * 10 < len(cases) * 9 or changed_read or taken else 0


if __name__ == "__main__":
    sys.exit(main())
