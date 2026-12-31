"""Habit summaries (M5b): what you did with mail, meetings and your requests, for 7, 30, 90, 180 and 365 days.

Code writes every sentence from the daily_count table. No model is imported here, and the summary is private: it is
spoken only behind the same Windows Hello gate as private facts, stored as a private turn, and never sent to Claude or
ChatGPT. Nothing here writes to the search tables, so ask_memory never returns a summary."""

import re

PERIODS = (7, 30, 90, 180, 365)

# Requests that are about tasks or study are never summaries, even when they name a period.
TASK_WORDS = re.compile(r"\b(?:task|tasks|study|studies|project|projects|homework|exam|exams)\b|पढ़ाई|प्रोजेक्ट|टास्क",
                        re.IGNORECASE)
HABIT_WORDS = re.compile(r"\b(?:habits?|aadat|aadatein|aadaten|aadato|aadatien)\b|आदत", re.IGNORECASE)
HINDI = re.compile(r"[\u0900-\u097F]")


def should_count(text, secret, portfolio, medicine):
    """True when this request is counted (M5b, Task 4): a real request, and not a secret, portfolio or medicine turn."""
    return bool(str(text or "").strip()) and not (secret or portfolio or medicine)


def is_hindi(text):
    return bool(HINDI.search(str(text or "")))
