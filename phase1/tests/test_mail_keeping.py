"""
Mail that is about money due, a renewal, an account, a ticket, support, an order, a course or a job reply is kept by
the rules and the bulk buttons (mail.keeping_reason). Subjects only, English, Hindi and Hinglish, whole words, any case.
All subjects here are invented.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import mail   # noqa: E402


def row(subject):
    return {"subject": subject, "sender": "Sample Sender", "address": "sample@example.com"}


@pytest.mark.parametrize("subject, reason", [
    # payment
    ("Premium receipt for March", "payment"),
    ("Invoice 4471 is ready", "payment"),
    ("Your EMI was paid", "payment"),
    ("Refund processed to your card", "payment"),
    ("प्रीमियम की रसीद", "payment"),
    ("भुगतान हो गया", "payment"),
    ("Premium ka receipt", "payment"),
    # reminder
    ("Premium due on 15 March", "reminder"),
    ("Renewal reminder for your plan", "reminder"),
    ("Policy expiry in 10 days", "reminder"),
    ("Last date to submit the form", "reminder"),
    ("Your appointment is on Monday", "reminder"),
    ("नवीनीकरण की याद", "reminder"),
    ("बकाया राशि देय है", "reminder"),
    ("Renewal ki last date", "reminder"),
    # account
    ("Your policy document", "account"),
    ("Claim status update", "account"),
    ("Monthly statement is ready", "account"),
    ("Contract note for today", "account"),
    ("Security alert for your login", "account"),
    ("Your OTP is here", "account"),
    ("KYC update needed", "account"),
    ("आपकी पॉलिसी के दस्तावेज़", "account"),
    ("Statement ka copy", "account"),
    # ticket
    ("PNR 2456789 confirmed", "ticket"),
    ("Booking confirmed for Friday", "ticket"),
    ("Your e-ticket for the train", "ticket"),
    ("Itinerary for your trip", "ticket"),
    ("Boarding pass is ready", "ticket"),
    ("आपकी बुकिंग की पुष्टि", "ticket"),
    ("Boarding pass ka link", "ticket"),
    # support
    ("Ticket number 88213 received", "support"),
    ("Complaint registered", "support"),
    ("Your case number is 5521", "support"),
    ("We received your request", "support"),
    ("आपकी शिकायत दर्ज हुई", "support"),
    ("Shikayat ka jawab", "support"),
    # order
    ("Your order has shipped", "order"),
    ("Out for delivery today", "order"),
    ("Delivered: your parcel", "order"),
    ("Return request approved", "order"),
    ("आपका ऑर्डर शिप हुआ", "order"),
    ("Order delivered ho gaya", "order"),
    # learning
    ("Enrolment confirmed for the course", "learning"),
    ("Class schedule for next week", "learning"),
    ("Assignment 3 feedback", "learning"),
    ("Your certificate is ready", "learning"),
    ("आपका नामांकन हो गया", "learning"),
    ("Certificate ka link", "learning"),
    # job reply
    ("Interview on Tuesday at 11", "job reply"),
    ("Your application was received", "job reply"),
    ("You are shortlisted", "job reply"),
    ("Offer letter attached", "job reply"),
    ("इंटरव्यू का समय", "job reply"),
    ("Shortlisted ho gaye", "job reply"),
])
def test_a_keeping_subject_gives_its_kind(subject, reason):
    assert mail.keeping_reason(row(subject)) == reason


def test_an_offer_letter_is_a_job_reply_not_an_offer():
    assert mail.keeping_reason(row("Offer letter from Acme")) == "job reply"


def test_a_renewal_offer_with_a_premium_word_is_kept():
    assert mail.keeping_reason(row("Renew now, 10% off your premium")) == "payment"


@pytest.mark.parametrize("subject", [
    "Summer sale: 20% off everything",
    "A plain offer for you",
    "Weekend offer on shoes",
    "Hello from the team",
    "",
])
def test_a_plain_offer_or_other_mail_gives_no_reason(subject):
    assert mail.keeping_reason(row(subject)) == ""


@pytest.mark.parametrize("subject", [
    "Duet performance tonight",
    "A borderline call",
    "Recourse options for you",
    "Pay in a duet",
    "Notes on the course of events",
])
def test_words_inside_longer_words_do_not_match(subject):
    assert mail.keeping_reason(row(subject)) == ""


def test_a_missing_subject_gives_no_reason():
    assert mail.keeping_reason({}) == ""
    assert mail.keeping_reason({"subject": None}) == ""


@pytest.mark.parametrize("subject", ["आपका भुगतान।", "आपका भुगतान॥", "।प्रीमियम"])
def test_a_hindi_full_stop_ends_a_word(subject):
    assert mail.keeping_reason({"subject": subject}) == "payment"
