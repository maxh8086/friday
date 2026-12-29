"""
Scores the local model's sorting of mail the fixed rules cannot place (mail_groups.py), with the real model in
llama-server: 24 made-up sender and subject pairs, 6 each for bank, bills, health and other. The rules must place none
of them (checked first; the run stops if they do). Prints the score, the wrong ones and the time.

Run by hand, not by pytest:   .venv\\Scripts\\python.exe tests\\e2e\\score_groups.py
Exit code 1 when fewer than 90% are right. Needs llama-server running with Gemma loaded; when the model is not
loaded the scorer says so and prints no score.
"""

import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
import intent        # noqa: E402
import mail_groups   # noqa: E402

# (sender, subject, wanted group): invented names and subjects that the fixed rules do not place
CASES = [
    ("Savings Desk", "Deposit of 5000 received", "bank"),
    ("Ledger Team", "Monthly summary of deposits", "bank"),
    ("Wallet Support", "Your transfer went through", "bank"),
    ("Loan Desk", "Your EMI schedule for April", "bank"),
    ("Cash Desk", "Cheque cleared on Monday", "bank"),
    ("Fund Desk", "Your holdings this quarter", "bank"),
    ("Utility Desk", "Your monthly usage is ready", "bills"),
    ("Water Supply", "Meter reading for March", "bills"),
    ("Internet Desk", "Your plan renews on 10 April", "bills"),
    ("City Council", "Property tax amount due", "bills"),
    ("Streaming Service", "Your subscription renews next week", "bills"),
    ("Phone Desk", "Your plan usage this month", "bills"),
    ("Wellness Desk", "Your check-up is booked for Monday", "health"),
    ("Dr Sen", "Follow-up on your blood test", "health"),
    ("Nutrition Plan", "Your diet chart is updated", "health"),
    ("Fitness Coach", "Week three of your exercise plan", "health"),
    ("Eye Care Team", "Time for your annual eye exam", "health"),
    ("Vaccine Desk", "Your second dose is due", "health"),
    ("Friend", "Lunch on Sunday?", "other"),
    ("Priya", "Photos from the trip", "other"),
    ("Team Lead", "Sprint review moved to Thursday", "other"),
    ("Neighbour", "Can you water the plants", "other"),
    ("Book Club", "This month's pick", "other"),
    ("Travel Buddy", "Packing list draft", "other"),
]


def row(sender, subject):
    return {"id": f"e2e-{abs(hash((sender, subject))) % 10**8}", "sender": sender,
            "address": sender.lower().replace(" ", "") + "@example.com", "subject": subject,
            "category": "main", "linkedin": False, "unread": True, "inbox": True, "labels": []}


def main():
    rows = [row(sender, subject) for sender, subject, _ in CASES]
    placed = [(r["sender"], mail_groups.classify(r)) for r in rows if mail_groups.classify(r) is not None]
    if placed:
        print(f"the fixed rules place these, so they do not test the model: {placed}")
        return 2
    if not intent.model_ready():
        print("the local model is not loaded in llama-server: no score (every mail would be 'other')")
        return 2
    started = time.monotonic()
    grouped = mail_groups.sort(rows)
    seconds = time.monotonic() - started
    found = {id(r): group for group, items in grouped.items() for r in items}
    right, wrong = 0, []
    for (sender, subject, wanted), r in zip(CASES, rows):
        got = found.get(id(r), "other")
        if got == wanted:
            right += 1
        else:
            wrong.append((sender, subject, wanted, got))
    total = len(CASES)
    print(f"right: {right}/{total} ({100 * right / total:.0f}%)")
    for sender, subject, wanted, got in wrong:
        print(f"  wrong: {sender!r} / {subject!r} wanted {wanted}, got {got}")
    print(f"time for the one sorting call: {seconds:.2f} s")
    return 1 if right * 10 < total * 9 else 0


if __name__ == "__main__":
    sys.exit(main())
