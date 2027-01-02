"""
Friday HUD server.

Serves the HUD in your browser and connects it to the voice loop:
    browser button -> microphone -> Whisper -> Claude (or llama-server on this computer) -> Kokoro -> speakers
and streams Friday's state (idle / listening / working / speaking) back to the orb.

Start it with run_hud.ps1. It opens http://localhost:8765 for you.
"""

import argparse
import asyncio
import contextlib
import collections
import dataclasses
import json
import logging
import logging.handlers
import os
import queue
import re
import secrets
import socket
import subprocess
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import sounddevice as sd
import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

import memory   # Phase 2: your vault of markdown files
import hindi        # Hindi and Hinglish: prompts, reply clean-up, pronunciation (hindi.py)
import normalizer   # the speech normaliser and the sentence splitter for speech (normalizer.py)
import router   # Phase 2: instant answers without AI
import talk     # the ears, brain and voice from Phase 1
import brain    # one long-lived Claude conversation
import chatgpt  # ChatGPT as an engine: the user's plan through Codex, chat only (chatgpt.py)
import wake     # the wake word: hears 'Friday' while idle
import settings # preferences: engine, models, voice (no keys)
import sounds   # the listening sounds: ready to listen, and done (sounds.py)
import wake     # the wake word: hears 'Friday' while idle
import media_context  # detects YouTube/video vs. Teams/Zoom/Meet on Windows
import note_trigger   # popup -> Take Notes / Ignore lifecycle with auto-pause/resume/stop
import usage_log     # 90-day log of model calls (tokens, audio seconds, errors)
import turnlog       # one record per turn: codes and timings only (turnlog.py)
import sessions      # live list of conversations, tasks and the local voice (Sessions tab)
import research      # "research <topic>": local models search the web in the background (research.py)
import conversations  # the shared conversation store: router, research and task replies are stored here
import local_chat    # the Local engine: conversation on a llama-server model on this computer (local_chat.py)
import save_items      # the items the user can save from the recent talk, and the checks before saving (save_items.py)
import private_items  # "unlock private items" and "lock private items": the gate for private turns (private_items.py)
import hearing       # Hinglish hearing with Gemma, and its background preload (hearing.py)
import websearch     # automatic web search: the ask-first question, yes/no words, search limits (websearch.py)
import bargein       # talking over Friday while it speaks: the voice detector and the sorting of what was said
import echo          # removes Friday's own voice from the microphone while she speaks (echo.py)
import speaker       # Friday's speech through one output stream kept open, so the speaker delay holds (speaker.py)
import voicelock     # caller voice lock: follow-ups, talk-over and wake words must match the caller's voice
import speakers     # the owner's voice print and score log; learning the voice by talking (speakers.py)
import stopword     # a stop word recognised by its sound during a reply (stopword.py)
import winhello     # Windows Hello: confirms it is the owner before the voice is learned or deleted (winhello.py)
import news_escalate  # company news: the question about an unclear filing and its follow-ups (news_escalate.py)
import news_feeds    # company announcement feeds (news_feeds.py)
import news_rules    # which of the owner's companies an announcement is about (news_rules.py)
import news_store    # the announcements already seen, kept encrypted (news_store.py)
import news_watch    # one poll, the summaries and the Economic Times lines (news_watch.py)
import askclaude     # "ask Claude ..." from the Local engine: shown first, sent only after a yes (askclaude.py)
import commandapproval  # a background task's shell command: the owner's Yes or No on the HUD (commandapproval.py)
import hindi_replies  # Hindi replies for the fixed mail, calendar, summary and reminder answers (hindi_replies.py)
import reminders       # reminders and timers: "remind me ...", "set a timer ..." (reminders.py)
import medicines       # medicines: each person's doses, asked and recorded; private, no model (medicines.py)
import presence        # whether someone is at the computer: keyboard or mouse input (presence.py)
import intent          # the local model picks an action when no fixed phrase matches (intent.py)
import mute_command    # "mute yourself" and its Hindi forms mute Friday with one line, no model (mute_command.py)
import pause_words     # "wait", "ruko", "sorry" pause Friday over a reply or in the window (pause_words.py)
import mail_groups     # mail by group: the sorting, "next" and the spoken actions on a group (v0.2.53)
import portfolio_chat  # portfolio questions on the local model, checked before they are said (portfolio_chat.py)
import portfolio_store  # the companies the user confirmed, and the quote sheet's id (portfolio_store.py)
import cdsl_import      # CDSL companies to follow from demat mail (cdsl_import.py)
import browsing_history  # Chrome history copies and profiles (browsing_history.py)
import browsing_learn   # topics learned from Chrome searches, asked privately (browsing_learn.py)
import portfolio_change  # proposed holding, level and watch changes: read back, saved only on yes (portfolio_change.py)
import portfolio_alerts  # price alert rules and the waiting alerts: checked every 300 s, asked first (portfolio_alerts.py)
import price_source      # where prices come from for alerts and price questions (price_source.py)
from instruments import Instrument  # a company as the price check needs it (instruments.py)
import portfolio_backup  # the portfolio's backup in Drive, and restore from it (portfolio_backup.py)
import quotes            # the quote sheet: one read gives the company names a broker sync lacks (quotes.py)
import brokers           # Upstox and Zerodha: sign-in and one holdings read, in the background (brokers.py)
import broker_sync       # broker rows as proposed changes, and the sentence read back (broker_sync.py)
import broker_answers    # a broker read written as a short answer (broker_answers.py)
import broker_ask        # which broker read a sentence asks for, picked by the local model (broker_ask.py)
import broker_style      # full, short or silent broker answers (broker_style.py)
import broker_watch      # when a Zerodha trigger executes: when to read and what is new (broker_watch.py)
import mail_followup   # what "read the second one", "tell me more", "archive it" mean for the mail on the screen (v0.2.63)
import mail_explain    # explain one person's mail with the local model: the search, the text, the call (v0.2.55)
import calendar_sync  # copies reminders to the Friday calendar in Google Calendar (calendar_sync.py)
import tray            # the tray icon, its menu and the Talk hotkey (tray.py)
import greeting         # the logon greeting: good morning, afternoon or evening, then the Hindi question (greeting.py)
import google_auth     # Google sign-in for the calendar and mail reads (google_auth.py)
import google_offer    # the check-first offer: an unclear mail or calendar question asks first (google_offer.py)
import calendar_read   # today's calendar from Google, spoken as counts and times (calendar_read.py)
import mail            # mail from Google: the HUD table, LinkedIn, reviews, counts (mail.py)
import mail_actions    # what Friday changed in the mail, encrypted, and the undo (mail_actions.py)
import mail_habits     # counts what you do with mail: read, trash, archive, replied (mail_habits.py)
import daily           # the daily summary: today's events and mail as counts (daily.py)
import kb_commands     # "remember ...", "forget ...", "what do you know about ..." (kb_commands.py)
import image_notes     # lecture notes from a picture, local model only (image_notes.py)
import kb_search       # the Known facts text put into the Local and Claude prompts (kb_search.py)
import kb_calendar     # the calendar's events kept as local memory facts, linked to people and projects (kb_calendar.py)
import kb_embed        # the embedding server for meaning search, stopped when Friday quits (kb_embed.py)
import kb_store        # the saved choices of the mail first look, and the habit counts (kb_store.py)
import kb_sync         # memory on a second PC: a copy in the OneDrive folder, one primary PC (kb_sync.py)
import kb_summaries    # habit summaries for 7 to 365 days, written by code from the counts; private (kb_summaries.py)
import mail_first_look  # the mail first look: the last 30 days read once, the screen, the choices (mail_first_look.py)
import mail_tags        # sender tags: "To do" and "Not to do" per sender (mail_tags.py, no model)
import mail_tag_suggest  # sender tag suggestions from the local model, held until accepted (mail_tag_suggest.py)
import mail_voice       # the spoken commands for the first look and the cleanup switch (mail_voice.py)
import mail_rules       # the mail cleanup rules (M5): the run, the panel's questions and stops (mail_rules.py)
import notes_export     # one-way transfer of personal notes from a work PC to a personal PC (notes_export.py)

HERE = Path(__file__).parent
HUD_PAGE = HERE / "hud" / "index.html"
HUD_NEXT = HERE / "hud" / "next.html"
DATA = HERE / "data"
LOG_FILE = DATA / "log.jsonl"      # one line per request: the HUD's vitals come from here
LOG_RETENTION_DAYS = 90            # request-log rows older than this are removed at startup and by the hourly sweep
LOG_LOCK = threading.Lock()        # held by Friday.log() while appending and by prune_log() while rewriting
OLD_PANELS = DATA / "hud.json"     # Phase 1's panel file; its to-do list moves into the vault once
PORT = 8765
WS_TOKEN = secrets.token_urlsafe(32)   # new each run; never logged, never written to a file, never served. The HUD gets it from the link's #fragment


WAKE_GREET_GAP_SECONDS = 600     # an unlock or wake greets again only this long after the last greeting
HUD_WAIT_SECONDS = 30.0      # the logon greeting waits this long for a HUD to connect, then greets anyway
CHROME_RELATIVE = os.path.join("Google", "Chrome", "Application", "chrome.exe")

FOLLOWUP_MIN_WORDS = 2       # in a follow-up, a shorter transcript that is not a command is noise
FOLLOWUP_MAX_EMPTY = 2       # close the follow-up window after this many consecutive empty/noise captures

def _registry_chrome():
    """chrome.exe from the App Paths registry key: the current user first, then the machine. None when neither has it."""
    try:
        import winreg
    except ImportError:                      # not Windows
        return None
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe")
        except OSError:
            continue
        path = (path or "").strip().strip('"')
        if path and os.path.isfile(path):
            return path
    return None


def find_chrome(env=None, registry=None, exists=None):
    """Path to chrome.exe, or None: the App Paths registry key, then the Google Chrome install folders."""
    env = os.environ if env is None else env
    registry = _registry_chrome if registry is None else registry
    exists = os.path.isfile if exists is None else exists
    found = registry()
    if found:
        return found
    for root in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"), env.get("LOCALAPPDATA")):
        if root:
            path = os.path.join(root, CHROME_RELATIVE)
            if exists(path):
                return path
    return None


def open_hud(url, find=None, launch=None, fallback=None):
    """Open the HUD in Google Chrome (an argument list, no shell). The default browser is used when Chrome is
    not found or does not start. Returns True when Chrome started."""
    find = find or find_chrome
    launch = launch or subprocess.Popen
    fallback = fallback or webbrowser.open
    path = find()
    if path:
        try:
            launch([path, url])
            return True
        except OSError as error:
            log.warning("Chrome did not start, using the default browser: %s", error)
    else:
        log.info("Chrome not found, using the default browser")
    fallback(url)
    return False


def origin_allowed(origin):
    """True for the HUD's own pages. Built from PORT at each call, so a changed PORT (tests) is honoured."""
    return origin in {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}


def hud_url():
    """The private link Friday opens: the key sits in the #fragment, so it is never sent to the server."""
    return f"http://localhost:{PORT}/#key={WS_TOKEN}"
BUSY_NOTICE = "Still working on the last request."
MUTED_NOTICE = "Friday is muted. Press Muted to listen again."
# the picker's set_reminder had no usable time or words: said in English, whatever the request's language
REMINDER_MISSING = ("What should I remind you, and when? Say it in one sentence, with a time today or tomorrow, "
                    "or in minutes or hours.")
SILENCE_SECONDS = 2.0        # your turn ends after this much quiet, once you have spoken (setting end_wait)


def end_wait_seconds():
    """The quiet that ends your turn (Talk, a wake round or a follow-up): the saved setting, else SILENCE_SECONDS."""
    saved = settings.end_wait()
    return SILENCE_SECONDS if saved is None else saved
NO_SPEECH_SECONDS = 8.0      # listening gives up if nothing is heard for this long
MAX_LISTEN_SECONDS = 120.0   # listening never runs longer than this
NO_AUDIO_SECONDS = 5.0       # no audio blocks from the microphone for this long: it is dead
FOLLOWUP_SECONDS = 20.0      # after a voice reply, the follow-up window lasts this long in all (noise re-opens it, not extends it)
FOLLOWUP_DELAY_SECONDS = 0.9 # the window opens this long after the reply ends, so Friday does not hear the tail of its own voice (the speaker is heard up to 0.46 s after a sentence)
FOLLOWUP_CHIME_DELAY_SECONDS = 0.3 # with sounds on, the first window chimes this long after the reply ends (the chime is then heard before the wait)
SPEAKER_LAG_SECONDS = 0.5    # the speaker plays this long after a sound is sent, so the chime is not recorded as the user
MEDICINE_EVERY = 15           # seconds between medicine passes: the file is decrypted at each, so not every 0.5 s
FOLLOWUP_MIN_WORDS = 2       # in a follow-up, a shorter transcript that is not a command is noise
BARGE_ECHO_SECONDS = 0.8     # a talk-over capture that began while Friday played starts with about this much of its own echo
STOP_SOUND_TEXT = "रुको"      # what a talk-over that sounds like the saved stop word is heard as (stopword.py)
STOP_SCAN_MODES = ("off", "log", "on")


def stop_scan_mode():
    """FRIDAY_STOP_SCAN: "off"; "log" (the default, and for any unknown value): the reply's stop-sound scan only logs
    its numbers; "on": a match also cuts the reply."""
    value = os.environ.get("FRIDAY_STOP_SCAN", "log").strip().lower()
    return value if value in STOP_SCAN_MODES else "log"
CLOSING_PHRASES = ("stop", "thanks", "thank you", "that's all", "thats all", "never mind", "nevermind",
                   "no", "bye", "ruko", "रुको", "bas", "बस", "chup", "चुप",
                   "रुक", "रुक जाओ", "रुक जा", "ruk", "ruk jao", "ruk ja",
                   "बस करो", "bas karo", "चुप हो जाओ", "chup ho jao", "चुप रहो", "chup raho")
HOLD_PHRASES = ("wait", "hold on", "ruko", "रुको", "रुक", "रुक जाओ", "रुक जा", "ruk", "ruk jao", "ruk ja")   # a spoken hold cuts the reply and still opens the follow-up window
ASK_AGAIN_LINE = "माफ़ कीजिए, साफ़ सुनाई नहीं दिया। दोबारा बोलिए।"   # small.en heard the clip after Gemma's reply was rejected
ASK_AGAIN_LIMIT = 2          # this many ask-again lines in a row; the next rejected clip gives up (GIVE_UP_LINE)
ASK_AGAIN_RESET_SECONDS = 60 # the run of asks starts again after this long since the last ask-again
GIVE_UP_LINE = "मैं अब भी ठीक से सुन नहीं पा रही। मैंने जो सुना वह ऊपर लिखा है, कृपया type करके भेज दीजिए।"
PICK_SECONDS = 30.0          # a numbered "which one?" question (conversations) waits this long for the number
PICK_ROWS = 5                # at most this many conversations are read out in a numbered question
EXPLAIN_PICK_SECONDS = 30.0  # "which one?" about one person's mail (mail_explain.py) waits this long for the answer
OLLAMA_SECONDS = 60.0        # how often llama-server (its running state and chat models) is checked
TEST_PHRASE = "Testing one two three"   # the Test button speaks this with Kokoro and hears it back with Whisper
HOLD_SECONDS = 25.0          # a barge-in hold releases itself after this long, if nothing else releases it
TAIL_SECONDS = 0.9           # the phase is "tail" this long after the sound stops: the speaker is still heard up to 0.46 s after it (measured), so 0.2 s let Friday hear her own end as the user
LEVEL_WINDOW_SECONDS = 0.6   # the echo level is the loudest 0.1 s played in this window
ECHO_ARRIVAL_SECONDS = 1.2   # a Bluetooth speaker is heard up to 0.8 s late: quiet before this is not her echo's level
SPEAKER_GIVE_UP_SECONDS = 2.0  # a sentence on the kept-open stream ends this long after its length at the latest
log = logging.getLogger("friday")   # the console and friday.log; never logs what was said


def instructions(cloud=False):
    """The instructions every engine gets, with the owner's name (settings.call_name: the saved name, else the
    Windows first name, else no name). cloud: Claude and ChatGPT get the first word only; Local gets it whole."""
    name = settings.call_name()
    owner = (name.split()[0] if name else "") if cloud else name
    return talk.system_prompt(wake.name(), owner)


def is_closing(text):
    """True when the words are just a closing phrase ("stop", "thanks", "that's all"), with or without the name."""
    core = wake.strip_name(text or "").lower().replace("\u2019", "'")
    core = " ".join(re.sub(r"[^a-z' \u0900-\u0963\u0966-\u097F]", " ", core).split())   # Devanagari kept, the danda dropped
    return core in CLOSING_PHRASES


def is_hold(text):
    """True when the words are just a hold ("wait", "hold on", "ruko", "रुको"), with or without the name."""
    core = wake.strip_name(text or "").lower().replace("\u2019", "'")
    core = " ".join(re.sub(r"[^a-z' \u0900-\u0963\u0966-\u097F]", " ", core).split())
    return core in HOLD_PHRASES


def talk_over_line(stats):
    """The one INFO line for a reply's talk-over numbers (bargein.BargeDetector.take_stats): numbers only."""
    threshold = "None" if stats["threshold"] is None else "%.3f" % stats["threshold"]
    return ("talk-over: blocks %d, peak %.3f, threshold %s, loud %d, triggered %s"
            % (stats["blocks"], stats["peak"], threshold, stats["loud"], stats["triggered"]))


def resample_to_16k(samples, rate):
    """Linear resample to Whisper's 16 kHz."""
    samples = np.asarray(samples, dtype=np.float32)
    if rate == talk.SAMPLE_RATE:
        return samples
    n_out = int(len(samples) * talk.SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, n_out), np.arange(len(samples)), samples).astype(np.float32)


# ---------------------------------------------------------------------------
# Friday: holds the models and the current state
# ---------------------------------------------------------------------------
def _drop_seed(seed):
    """A seeded round that does not start: its microphone stream is closed."""
    if seed is not None:
        seed.mic.close()


def _blocks_of(audio):
    """The clip as blocks of the wake listener's size, shaped like the microphone's (n, 1)."""
    size = max(1, int(talk.SAMPLE_RATE * wake.CHUNK_SECONDS))
    return [audio[i:i + size].reshape(-1, 1) for i in range(0, len(audio), size)]


NOT_YET = object()                 # take(False): no sentence is written yet (the reply is still being streamed)


def _is_text(item):
    """True when take() gave a sentence (not None: the end, and not NOT_YET)."""
    return item is not None and item is not NOT_YET


def _taker(sentences):
    """The speak loop's source for a whole reply: its sentences in order, then None."""
    items = iter(sentences)

    def take(block):
        return next(items, None)
    return take


GOOGLE_SETUP_TEXT = "Save your Google client file as data\\google_client.json, then press Connect Google."


REVIEW_LINE = ("Here is your mail. Tick the mails and pick an action, or act on the whole filter. "
               "Nothing changes until you press a button, and you can skip.")
MAIL_TITLES = {"today": "Mail today", "all": "Mail", "unread": "Unread mail", "linkedin": "LinkedIn mail",
               "social": "Promotions and social", "social_only": "Social mail", "promotions": "Promotions mail",
               "other": "Other mail", "search": "Mail search"}
UNDO_LINES = {"undo_last": "Press Undo to put the last action back.",
              "undo_today": "Press Undo today, below the table, to put them back."}
MAIL_MESSAGES = ("google_list", "google_action", "google_confirm_yes", "google_stop", "google_undo", "google_summary")
CHANGE_LIMIT = 10                                  # mails a reminder can be made for at once
CONFIRM_CHUNK = 50                                 # "all in this filter" is changed this many mails at a time
CONFIRM_CAP = 1000                                 # "all in this filter" covers at most this many mails


def _bulk_may_move(mail_row, action, replied, tags):
    """True when "all in this filter" or a spoken group action may move this trash or archive mail. A sender with
    "Not to do" for the action is left out whole; your override lets protected mail go; otherwise the protection (for
    trash) and the kinds of mail that are kept stay. tags is kb_store.sender_tags(), read once per request."""
    mine = tags.get(mail_row.get("address") or "", [])
    if mail_tags.blocked(mine, action):
        return False
    if mail_tags.overridden(mine):
        return True
    if action == "trash" and mail.protected(mail_row, replied):
        return False
    return not mail.keeping_reason(mail_row)
STALE_TEXT = "That list is out of date. Open your mail again."
BUSY_MAIL_TEXT = "I'm still working on the last mail action."
FIRST_LOOK_LINE = "I'm reading your last 30 days of mail. Nothing will be changed."
FIRST_LOOK_FAILED = "I couldn't read your mail."
FIRST_LOOK_NOTHING = "Nothing to change."
FIRST_LOOK_REQUEST = re.compile(r"look at my (?:mail|emails) again|learn from my (?:mail|emails)")
MAIL_RULES_MESSAGES = ("mail_rules_open", "mail_rules_answer", "mail_rules_stop")   # the rules panel (mail_rules.py)
SYNC_MESSAGES = ("sync_status", "sync_on", "sync_primary", "sync_passphrase", "sync_off")   # Settings: memory sync (kb_sync.py)
SYNC_MISMATCH = "The two passphrases don't match."
NOTES_EXPORT_MESSAGES = ("export_preview", "export_build", "import_preview", "import_apply")
NOTES_EXPORT_FAILED = "Notes export or import failed."
MAIL_RULES_LINE = ("Your mail rules are on the screen.", "आपके मेल के नियम स्क्रीन पर हैं।")
MAIL_RULES_NOT_CONNECTED = "Google isn't connected. Open Settings and press Connect Google."
MAIL_RULES_FAILED = "I couldn't read your mail rules from Google. Nothing has changed."
MAIL_RULES_REQUEST = re.compile(
    r"(?:show|open|see|what are)(?: me)?(?: my| the)? (?:mails?|emails?) (?:cleanup )?rules"
    r"|(?:मेरे? )?(?:मेल|ईमेल) के नियम दिखाओ"
    r"|(?:mere )?(?:mail|email)s? ke niyam dikhao"
    r"|(?:mail|email)s? rules dikhao")
FIRST_LOOK_MESSAGES = ("first_look_run", "first_look_save", "first_look_dismiss", "first_look_act",
                       "first_look_confirm_yes", "first_look_ticks", "first_look_tags")
# The spoken commands for the first look and the cleanup switch (mail_voice.py; spec 2027-01-01): the look must be open
VOICE_LOOK_FIRST = ("Say \"look at my mail again\" first.", "पहले \"look at my mail again\" कहिए।")
VOICE_MAIL_ASKS = ("first_look_voice", "mail_rules_on", "undo_voice")     # the yes or no questions of these commands (private turns)
VOICE_UNDO_NONE = ("Nothing to put back.", "वापस करने के लिए कुछ नहीं है।")
VOICE_HELLO = "Friday: check your identity to turn on mail cleanup."
RULES_PASS_SECONDS = 300.0         # a spoken request from the owner's voice lets the mail rules panel's buttons work this long
VOICE_SAVED = ("Saved your choices.", "आपके चुनाव सेव कर दिए।")
VOICE_MAIL_ON = ("Mail cleanup is on.", "मेल क्लीनअप चालू है।")
VOICE_MAIL_STAYS_OFF = ("Mail cleanup stays off.", "मेल क्लीनअप बंद ही रहेगा।")
VOICE_HELLO_NO = ("Windows Hello isn't available, so mail cleanup stays off.",
                  "Windows Hello उपलब्ध नहीं है, इसलिए मेल क्लीनअप बंद ही रहेगा।")
VOICE_MAIL_OFF = ("Mail cleanup is off.", "मेल क्लीनअप बंद है।")
VOICE_MAIL_ALREADY_ON = ("Mail cleanup is already on.", "मेल क्लीनअप पहले से चालू है।")
VOICE_NOT_CHANGED = ("Not changed.", "कुछ नहीं बदला।")
FIRST_LOOK_BUTTONS = ("trash", "archive", "tag")
FIRST_LOOK_NAME = "first look"     # the announcement name of the spoken line (not stored, no toast)
GROUP_SECONDS = 600                # a mail group session ("next" and the spoken actions on its group) lasts this long
VOICE_PICKS = {"learn_voice": "enrol", "test_my_voice": "test_owner", "test_other_voice": "test_other"}   # the picker's voice tools
MAIL_FOCUS_SECONDS = 180.0         # the mail on the screen can be referred to ("the second one", "archive it") this long


def mail_rules_request(text):
    """True for "show my mail rules" (and a few natural forms, and Hindi): the whole sentence, with an optional
    "Friday" in front and final punctuation or "please" fine. Only a sentence naming mail rules is taken."""
    t = re.sub(r"^friday[ ,]+", "", google_auth.tidy_request(text))
    return MAIL_RULES_REQUEST.fullmatch(t) is not None


def first_look_request(text):
    """True for "look at my mail again" (also "emails", "learn from my mail"): the whole sentence, with an optional
    "Friday" in front and final punctuation or "please" fine."""
    t = re.sub(r"^friday[ ,]+", "", google_auth.tidy_request(text))
    return FIRST_LOOK_REQUEST.fullmatch(t) is not None


MAIL_WORDS = re.compile(r"(?<![a-z])(?:mails?|emails?)(?![a-z])|मेल")   # a mail request is never a portfolio question
PORTFOLIO_ASKS = ("news_escalate", "portfolio_confirm", "unlock_confirm", "sensex_confirm", "portfolio_change", "portfolio_restore",
                  "broker_duplicate", "broker_save", "symbol_confirm", "price_alert", "price_broker", "price_signin",
                  "cdsl_allow", "cdsl_company", "browsing")
CDSL_ASKS = ("cdsl_allow", "cdsl_company")
CDSL_SLOT_SECONDS = 60           # after "portfolio" for a demat company: the next sentence is its share count
CDSL_NOTICE_TICK_SECONDS = 60    # the mail loop looks again this soon while a new-companies notice waits
BROWSING_TICK_SECONDS = 60       # browsing learning: one tick a minute (browsing_learn.py)
BROWSING_ASK = "You have been looking into {name}. Do you know it now, or still learning?"
BROWSING_OFF = "Learning from browsing is off. Turn it on in Settings."
NEWS_TICK_SECONDS = 600          # company news: the feeds are read every 600 s (news_watch.py)
NEWS_SELF = ("Okay. The link is on the screen.", "ठीक है। लिंक स्क्रीन पर है।")
ALERT_TICK_SECONDS = 15          # how often the watcher looks at the clock; a price check runs every 300 s (portfolio_alerts)
ALERT_NO = ("Okay. I'll keep them until you ask.", "ठीक है। आप पूछेंगे तब बताऊँगी।")
PORTFOLIO_RECENT_SECONDS = 120   # after a portfolio turn, a follow-up is read as one (portfolio_chat.match)
PENDING_ACCOUNT_SECONDS = 60     # "Which demat account?" waits this long for its answer; then the words are a new request
PORTFOLIO_SAVE_WORDS = {"save", "save karo", "सेव करो"}   # a yes to a proposed change, in addition to the yes words
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Fixed replies in English and Devanagari, as (English, Hindi) pairs.
SAVED_ON_PC = ("Saved on this PC.", "इस PC पर सेव हो गया।")
NOT_SAVED = ("Not saved.", "सेव नहीं हुआ।")
SAVE_FAILED = ("Nothing was saved. Say the change again.", "कुछ सेव नहीं हुआ। बदलाव फिर से बोलें।")
BACKUP_DONE = ("Friday backed up the portfolio to Drive.", "Drive पर पोर्टफोलियो का बैकअप हो गया।")
BACKUP_FAILED = ("Friday couldn't back up to Drive: {why}", "Drive पर बैकअप नहीं हुआ: {why}")
BACKUP_NEWER = (portfolio_backup.NEWER_TEXT, "Drive पर इस PC से नया पोर्टफोलियो बैकअप है, इसलिए Friday ने उसे नहीं बदला। "
                "उसे रिस्टोर करें, या Drive में फ़ाइल का नाम बदलें या हटाएँ।")
RESTORE_ASK = ("Drive has a portfolio backup and this PC doesn't. Restore it?",
               "Drive पर पोर्टफोलियो का बैकअप है और इस PC पर नहीं है। उसे रिस्टोर करें?")
RESTORED = ("Restored the portfolio from Drive: {count} holdings.", "Drive से पोर्टफोलियो रिस्टोर हुआ: {count} होल्डिंग।")
BACKUP_LOCKED = ("Private items are locked. Unlock them, then say backup again.",
                 "निजी चीज़ें बंद हैं। पहले खोलें, फिर फिर से बैकअप कहें।")
OKAY = ("Okay.", "ठीक है।")
REPLACE_ASK = ("Replace the portfolio on this PC with the Drive backup?",
               "Drive के बैकअप से इस PC का पोर्टफोलियो बदलें?")
LOCKED_NOT_SAVED = ("Private items are locked, so nothing was saved. Unlock them and say the change again.",
                    "निजी चीज़ें बंद हैं, इसलिए कुछ सेव नहीं हुआ। उन्हें खोलें और बदलाव फिर से बोलें।")
# a time or a duration in the words makes it a reminder ("at 5 pm", "5 baje", "in 10 minutes", "kal subah"), not a level
TIME_WORDS = re.compile(
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)(?![a-z])"
    r"|\b\d{1,2}:\d{2}\b"
    r"|\b\d+\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)\b"
    r"|\b(?:tomorrow|today|tonight|morning|evening|afternoon|baje)\b"
    r"|\d{1,2}\s*बजे|कल|आज|सुबह|शाम|रात|दोपहर|मिनट|घंटे|घंटा",
    re.IGNORECASE)


def _last_answer():
    """The text of the last reply in the current conversation ("" when there is none)."""
    turns = conversations.current().get("turns") or []
    return next((turn.get("text", "") for turn in reversed(turns) if turn.get("role") == "assistant"), "")


def _pick(pair, hindi_text):
    """The English or Devanagari form of a fixed (English, Hindi) pair."""
    return pair[1] if hindi_text else pair[0]


def _save_yes(text):
    """True when the words are a save to a proposed change: "save", "save karo" or "सेव करो" (the yes words are
    checked by websearch.answer_kind)."""
    cleaned = " ".join(re.sub(r"[^\w\u0900-\u097f\s]", "", str(text or "").lower()).split())
    return cleaned in PORTFOLIO_SAVE_WORDS


def _states_time(text):
    """True when the words state a time or a duration: a reminder, not a price level."""
    return TIME_WORDS.search(text or "") is not None


def _short_account_answer(text):
    """True when the words are only an account answer: at most six words, the four digits and no other number, and
    not a change request that names a quantity. A longer sentence is a new request."""
    cleaned = (text or "").translate(DEVANAGARI_DIGITS).strip()
    if len(cleaned.split()) > 6:
        return False
    numbers = re.findall(r"\d+(?:\.\d+)?", cleaned)
    if any(not re.fullmatch(r"\d{4}", number) for number in numbers) or len(numbers) > 1:
        return False
    return True                    # a quantity is a number, so a change request that names one already failed above


def _backup_line(status, message, hindi_text):
    """The one line that says how the Drive backup went; "saved" gives the saved line."""
    if status == "newer":
        return _pick(BACKUP_NEWER, hindi_text)
    if status == "failed":
        return _pick(BACKUP_FAILED, hindi_text).format(why=message)
    return _pick(BACKUP_DONE, hindi_text)


def _portfolio_shown(result):
    """The transcript text of a portfolio answer: the reply and its table, or None when there is no table."""
    return f"{result.reply}\n\n{result.table}" if result.table else None


def google_request(text):
    """("daily", "summary"), ("calendar" or "mail", kind) for a Google request, else None."""
    if daily.is_request(text):
        return "daily", "summary"
    kind = calendar_read.request_kind(text)
    if kind is not None:
        return "calendar", kind
    kind = mail.request_kind(text)
    if kind is not None:
        return "mail", kind
    return None


def mark_checked(service):
    """The time of the last read of this service, for the check-first offer (google_offer.py). Set only after a read
    that worked. Only the time is kept: no mail, sender or subject. A store that cannot be written is logged by type.
    A copy (read-only memory) keeps no time: the other PC does."""
    if kb_store.read_only():
        return
    try:
        kb_store.meta_set("checked_" + service, str(time.time()))
    except Exception as error:   # the type only: a store error can hold a path
        log.warning("Could not keep the last check time: %s", type(error).__name__)


def last_checked(service):
    """The time of the last read of this service, or None (never read, or the store cannot be read)."""
    try:
        value = kb_store.meta_get("checked_" + service)
        return float(value) if value else None
    except Exception as error:
        log.warning("Could not read the last check time: %s", type(error).__name__)
        return None


def forget_checked():
    """A new Google account is connected: the times for the old one are cleared. Not on a copy (read-only memory)."""
    if kb_store.read_only():
        return
    for service in ("mail", "calendar"):
        try:
            kb_store.meta_delete("checked_" + service)
        except Exception as error:
            log.warning("Could not clear the last check time: %s", type(error).__name__)


def reminder_due(when, now=None):
    """The time a mail reminder is due: "1h" in one hour, "evening" 18:00 (tomorrow if past), "tomorrow" 09:00."""
    now = now or datetime.now()
    if when == "1h":
        return (now + timedelta(hours=1)).timestamp()
    if when == "evening":
        moment = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if moment <= now:
            moment += timedelta(days=1)
        return moment.timestamp()
    if when == "tomorrow":
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).timestamp()
    return None


def counted(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


class ReplyStream:
    """A Local reply spoken while it is written (setting stream_replies). The model's thread hands each complete
    sentence to push(); a worker thread speaks them through Friday's speak loop. end() queues the part of the
    reply not spoken yet and waits for the worker; abandon() stops it. The worker is always joined."""

    def __init__(self, friday):
        self.friday = friday
        self.items = queue.Queue()     # sentences, then None: the end
        self.cancel = threading.Event()   # set by Stop or a talk-over: the model request is closed
        self.first_at = None           # time.monotonic() when the first sentence began to sound; None: nothing spoken
        self.error = None              # what the speech raised: end() raises it again, so the turn handles it as an error
        self.thread = threading.Thread(target=self._run, name="reply-speech", daemon=True)

    def start(self):
        self.friday.stop_speaking = False
        self.friday.window_wanted = False
        self.friday.false_alarms = 0
        self.friday.speaking_text = ""
        self.friday.reply_stream = self
        self.thread.start()

    def push(self, sentence):
        """From the model's thread: a complete sentence of the reply, as it is written."""
        self._queue(sentence)

    def end(self, reply, streamed):
        """The model has returned. Queues reply[streamed:] (nothing when Stop was pressed; when streamed is None,
        the sentences of reply not queued yet), then waits until the worker has spoken it. From a worker thread."""
        if self.friday.stop_speaking:
            rest = ""
        elif streamed is None:          # the finished reply was tidied at its start: speak the sentences not said yet
            log.warning("Streamed reply does not start with the text already spoken: speaking the sentences not said yet.")
            said = self.friday.speaking_text
            rest = " ".join(part for part in normalizer.split_sentences(talk.clean_for_speech(reply)) if part not in said)
        else:
            rest = reply[streamed:]
        self._queue(rest)
        self._finish()
        if self.error is not None:
            raise self.error

    def abandon(self):
        """Stop, or an error after speech began: nothing more is spoken, the model request is closed, the worker is joined."""
        self.friday.stop_speaking = True
        self.cancel.set()
        sd.stop()
        self._finish()

    def _queue(self, text):
        for part in (normalizer.split_sentences(talk.clean_for_speech(text)) if text.strip() else []):
            if self.friday.pause_hold:
                self.friday._late.append(part)       # a pause holds: a late sentence is kept, never spoken
                continue
            self.friday.speaking_text = (self.friday.speaking_text + " " + part).strip()   # what is queued is Friday's own voice
            self.items.put(part)

    def _finish(self):
        self.items.put(None)
        self.thread.join()
        if self.friday.reply_stream is self:
            self.friday.reply_stream = None

    def _run(self):
        try:
            self.friday._speak_run(self._take, on_first=self._speaking, rest=self._untaken)
        except Exception as error:               # kept for end(): a thread must not die with it unseen
            self.error = error

    def _untaken(self):
        """The sentences queued but not taken by the speech run (a pause leaves them unspoken)."""
        left = []
        while True:
            try:
                item = self.items.get_nowait()
            except queue.Empty:
                return left
            if item is not None:
                left.append(item)

    def _take(self, block):
        """The next sentence: at once when it is written (block False: NOT_YET when none is). Blocks otherwise,
        and returns None when the reply has ended or Friday was stopped."""
        if not block:
            try:
                return self.items.get_nowait()
            except queue.Empty:
                return NOT_YET
        while True:
            try:
                return self.items.get(timeout=0.05)
            except queue.Empty:
                if self.friday.stop_speaking:
                    return None

    def _speaking(self):
        """The first sentence is about to sound: the state becomes speaking (from the worker thread)."""
        self.first_at = time.monotonic()
        asyncio.run_coroutine_threadsafe(self.friday.set_state("speaking"), self.friday.loop)


class Friday:
    tray_wanted = False            # main() sets it (False with --no-tray); lifespan starts the tray only when True
    tray = None                    # the running tray icon (tray.py), stopped when the server stops
    turn = None                    # the open turn record (turnlog.py)
    reminder_due = False            # a reminder is due and waiting for Friday to be idle
    _next_trigger = None           # the trigger for the next turn, when it is not typed or a Talk press
    hear_info = ("", "whisper")   # (fallback, engine) of the last clip
    synth_ms = {}                  # sentence -> how long Kokoro took to make it (usage row)
    block_levels = []
    longest_gap = 0

    def __init__(self):
        self.clients = set()
        self.loop = None
        private_items.GATE.on_change = self._private_changed     # the transcript is resent when private items open or close
        self.calendar_wake = None      # an asyncio.Event: calendar_sync_loop syncs at once when it is set
        self.rules_pass_until = 0.0    # time.monotonic() until which the mail rules panel's buttons work after a voice pass
        memory.on_change = self.wake_calendar    # a change to the to-do list syncs the Friday calendar at once
        self.state = "idle"
        self.model = settings.claude_model()     # Claude Haiku or Sonnet, as saved
        self.busy = False
        self.stream = None
        self.wake_recording = False   # True while the wake listener holds the microphone
        self.wake_mic = None          # the wake listener's microphone stream (wake.MicStream), open while it listens
        self.clip_samples = 0         # samples at the start of self.chunks that are the wake clip (not this round's speech)
        self.one_breath_round = False # True for a round that took the wake clip and its words (one-breath)
        self.round_spoken = None      # the reply's words for a talk-over round (its echo is removed from what is heard)
        self._wake_spoke_last = False # True when the last wake pass ended while Friday was speaking
        self.talk_requested = False   # True while a Talk press (or Test) waits for the microphone; the wake listener steps aside
        self.opening = False          # True while the ready tone plays for a Talk press; a second press does nothing
        self.wake_task = None
        self.muted = False            # the HUD's Mute button: the microphone is not opened at all while True
        self.quitting = threading.Event()   # set on quit: the wake listener thread's stop() then ends its loop
        self.chunks = []
        self.mic_level = 0.0
        self.stop_speaking = False
        self.speaking_text = ""    # what is being spoken now: the wake listener ignores the name when it is in it
        self.reply_stream = None   # the Local reply being spoken while it is written (ReplyStream), or None
        self.reply_open = False    # a reply is being answered or spoken (handle to its end): a pause can cut it
        self.pause_epoch = 0       # bumped by each pause cut: a late engine result from before it is discarded
        self.pause_hold = False    # a pause is open: nothing is spoken until it resumes (pause_words.py)
        self.kept = None           # pause_words.Kept: the unspoken part of the cut reply
        self._reply_mark = None    # conversations.mark() at the start of the request whose reply may be paused
        self._reply_stored = None  # the reply's stored turn (conversations.reply_since), when a continuation made one
        self._reply_heard = ""     # what was spoken of the reply before this speech run (a resumed part)
        self._unspoken = []        # the sentences of the speech run that were not spoken (see _keep_unspoken)
        self._late = []            # sentences the model wrote after a pause cut (ReplyStream._queue)
        self._reply_taken, self._reply_done, self._reply_rest = [], 0, None   # this speech run's sentences (_took)
        self._words_at = 0.0       # time.monotonic() of the user's last words during a pause (silence counts from here)
        self.last_speech_at = 0.0  # time.monotonic() of the last block of speech heard at the microphone
        self._generation_cut = False   # this turn's engine did not finish before the pause
        self._reply_question = ""     # the request the turn being answered came from
        self._reply_private = False   # the turn is private or kept private: a pause keeps no text of it for the log
        self.history = []          # transcript lines this session, kept for the tests; browsers load the store instead
        self.pick = None           # an open "which one?" question: {"action", "rows", "at"} (see _take_pick)
        self.claude_down = False   # True when the last Claude request failed
        self.ollama_info = {"running": False, "models": [], "message": "llama-server is not checked yet"}
        self.listen_samples = 0    # frames received in this listen
        self.quiet_samples = 0     # frames received since the last speech
        self.peak = 0.0            # loudest block so far in this listen
        self.heard_speech = False
        self.end_reason = None     # why listening ends: silence, nothing, limit, or None while going on
        self.last_audio = 0.0      # time.monotonic() of the last audio block
        self.follow_up_round = False   # set just before a follow-up window opens; start_listening takes it
        self.listen_follow = False     # True while the current listen is a follow-up window
        self.hold = threading.Event()  # set by a barge-in: the speak thread stops the sound and waits
        self.speech_pool = ThreadPoolExecutor(max_workers=1)   # makes the next sentence while this one plays
        self.echo = echo.Canceller(talk.SAMPLE_RATE)
        self.speaker = speaker.Speaker(on_played=self.echo.wrote, on_open=self.echo.restarted) if self.echo.available else None
        self.barge = bargein.BargeDetector(talk.SAMPLE_RATE, self.phase, self.ref, self.hold.set,
                                           trusted=self.echo.trusted, arrived=self.echo_arrived)
        self.voice_lock = voicelock.VoiceLock(voicelock.load_embedder() if settings.voice_lock() else None)
        self.false_alarms = 0          # barge-in captures ignored during this reply
        self._stop_templates = None    # the saved stop-word sounds, loaded once (stopword.py); None until then
        self._scan = None              # the stop-sound scan of the reply playing now (stopword.Scanner), or None
        self._scan_lock = threading.Lock()   # guards _scan: the microphone thread and the speech thread both use it
        self._scan_task = None         # the one check in progress, if any
        self._loop = None              # the event loop the wake loop runs on (set in wake_loop)
        self.keep_lock = False         # an interrupt (talk-over request or name) will be followed by a request or a listen
        self._listen_task = None       # the listening round in progress (start_listening), if any
        self.follow_pending = False    # a follow-up window is due (the 0.4 s before it opens)
        self._medicine_at = 0.0        # when the medicine pass last ran (at most every MEDICINE_EVERY seconds)
        self._medicine_error_said = False   # the medicines file could not be read: said once, until it reads again
        self._medicine_asked_at = -1e9      # when Friday last began a medicine question (a talk-over of it is dropped)
        self._medicine_speaking = False     # the medicine question is being spoken now
        self._medicine_wait = None          # (Intake, when): a registration question waits for the next sentence (60 s)
        self._medicine_spoken = ""          # the last medicine question said (a talk-over of it is dropped)
        self.last_request_at = 0.0     # the last time someone asked Friday something (typed or spoken)
        self.interrupt_pending = False # a yes, no or request that talked over the reply is being answered
        self.window_started = None     # time.monotonic() when the current follow-up window opened (its 20 s budget)
        self.window_wanted = False     # Stop, Esc or a spoken hold cut the reply: the window opens after it anyway
        self.follow_budget = FOLLOWUP_SECONDS   # seconds the listen that is starting may use in the window
        self.silent_mode = False       # True while a meeting/video is Ignored or silently recording notes
        self._empty_followups = 0      # consecutive empty/noise captures in the current follow-up window
        self.note_trigger = note_trigger.NoteTrigger(
            on_prompt=self._on_note_prompt,
            on_start=self._on_note_start,
            on_pause=self._on_note_pause,
            on_resume=self._on_note_resume,
            on_stop=self._on_note_stop,
            on_silent=self._set_silent_mode,
        )
        self.window_wanted = False     # Stop, Esc or a spoken hold cut the reply: the window opens after it anyway
        self.follow_budget = FOLLOWUP_SECONDS   # seconds the listen that is starting may use in the window
        self.voice_session = None      # learning or testing the owner's voice by talking (see start_voice_session)
        self._enrol_embed = None       # the speaker model's embed function, loaded for enrolment (None: not there)
        self._enrol_embed_tried = False
        self.enrol_offer_done = False  # the offer to learn the voice is made once per start
        self.current_sentence = ""     # the sentence being spoken, and the one before it (barge-in echo check)
        self.previous_sentence = ""
        self._playing = False          # True while a sentence is sounding
        self._tail_started = float("-inf")
        self._sound_started = float("-inf")   # when the sentence now playing was handed to the speaker
        self._last_request_words = frozenset()   # the previous request's words, for the turn record's repeat_prev (never stored)
        self._levels = collections.deque()   # (time, level) of the sound played, for ref()

        self.claude = talk.find_claude() if settings.is_personal() else None   # Claude Code is needed only on a personal computer
        talk.download_voice_model()
        talk.SESSION_DIR.mkdir(exist_ok=True)
        brain.import_first_start(local_history_file=local_chat.HISTORY_FILE)   # first start only: old Claude session and Local history
        self.sweep_store()                         # archive and delete old conversations (also hourly, see sweep_loop)
        self.prune_log()                           # drop request-log rows older than 90 days (also hourly, see sweep_loop)
        # Shell commands of background tasks wait for the owner's Yes or No on the HUD. The line that says so is
        # queued here and spoken by announce_loop, only when Friday is idle and the question is still open.
        self.command_line_due = False
        self.commands = commandapproval.CommandApprovals(
            connected=lambda: bool(self.clients), send=self.send_from_thread,
            speak=lambda text: self.loop.call_soon_threadsafe(self._queue_command_line))
        self.brain = brain.Brain(model=self.model, system_prompt=instructions(cloud=True), cwd=talk.SESSION_DIR,
                                 web_mode=settings.web_search(), command_approver=self.commands.request)
        self.chatgpt = chatgpt.ChatGPT(system_prompt=instructions(cloud=True))   # no Codex process until first use
        self.asks = websearch.Asks()                # the open "Should I search the web?" question, if any
        self._memory_print = None                   # the caller's print kept with an open "Forget this?" (v0.2.68)
        self._round_trigger = None                  # the trigger of the listen round in progress ("talk", "wake", ...)
        self._spoken_refused = set()                # questions whose "Say 'Friday, yes'" line was already said
        usage_log.maybe_prune()                    # keep 90 days of usage records
        turnlog.maybe_prune()                      # keep 90 days of turn records
        self.sessions = sessions.Registry()        # Sessions tab: fed by usage records and task start/finish
        usage_log.add_listener(self.sessions.on_usage)
        self.announcements = []      # (name, text, ok, speak, model, conv_id) waiting to be spoken; speak is None for tasks
        self.task_convs = {}         # task name -> the conversation id that started it
        self.last_question = ""      # the most recent request, for "research this"
        self.last_search_text = ""   # the web search text of the last Local reply, for "ask Claude" summaries (memory only)
        self.last_portfolio_at = None   # when the last portfolio turn was answered (monotonic), for follow-ups
        self._ask_again_count = 0       # ask-again lines in a row (ASK_AGAIN_LIMIT); reset by any other request
        self._ask_again_at = None       # time.monotonic() of the last ask-again line, None: none yet
        # the proposed changes waiting for "Which demat account?": (changes, hindi, monotonic), or None (PENDING_ACCOUNT_SECONDS)
        self.portfolio_pending = None
        # CDSL follows (cdsl_import.py): the company awaiting its share count, the company whose save goes on,
        # the ISINs with no symbol this run, the day of the last scan, and a notice that waits
        self.cdsl_slot = None
        self.cdsl_after = ""
        self.cdsl_skipped = set()
        self.cdsl_scanned_on = ""
        self.cdsl_notice = False
        self._broker_task = None      # the background sign-in and read of one broker (one at a time)
        self._signing_in = set()      # broker keys currently waiting on a browser sign-in
        self.broker_style = broker_style.Style()    # the spoken reply type and when another voice was heard
        self._trigger_at = None                     # when the Zerodha triggers were last read (monotonic)
        self._trigger_told = set()                  # what was already told, in memory only
        self._trigger_waiting = []                  # lines held while private items are locked
        self._trigger_task = None
        self.declined_words = set()   # lone symbols the user said are not the company: not asked again until restart
        self.local_chat = None       # the Local engine's conversation, made on first use
        self.memory_book = kb_commands.Memory(local_chat.request, settings.local_model)   # the memory's spoken commands
        self.task_counter = 0
        self.announce_task = None
        self.alert_task = None
        self.news_task = None
        self.news_session = None     # the highlights of one unclear filing, for its follow-ups (news_escalate.py)
        self._news_unclear = None    # the told item whose question is due after this answer
        self.logon_start = False     # True when started by the sign-in task (server.py --logon): Chrome and the greeting
        self.greet_task = None       # the logon greeting, once (logon_greeting)
        self.mail_view = None        # the mail table on screen: id, filter, query, next page, key -> mail (in memory)
        self.mail_confirm = None     # the pending "all in this filter" confirm: token, view, action, ids
        self.mail_group = None       # the mail group on screen (v0.2.53): group, view, language, handled ids, time
        self.explain_pick = None     # "which one?" about one person's mail (v0.2.55): the groups, the time
        self.mail_focus = None       # the mail on the screen for follow-ups (v0.2.63): mails, current, time
        self.mail_stop = threading.Event()   # the HUD's Stop: checked between chunks of an "all" change
        self.mail_job_lock = threading.Lock()   # one mail job at a time
        self.first_look = None       # the held first look: id, screen (with the Gmail ids), replied, tags, capped, missed
        self.first_look_confirm = None   # the pending "confirm" of a first-look button: token, look, kind, batches
        self.first_look_lock = threading.Lock()   # one first look reads at a time
        self.user_spoke = False      # the user talked or typed: a logon greeting not yet said is skipped
        self.greet_due = False       # the logon greeting is waiting for the turn: the wake listener steps aside
        self.wake_checking = False   # the wake listener holds a captured utterance: the greeting waits for it
        self.sent_by_hand = False    # the open listen was ended with Tap to send
        self.last_greet = None       # when the last greeting was said (time.time(): it counts sleep too)
        DATA.mkdir(exist_ok=True)
        old = json.loads(OLD_PANELS.read_text(encoding="utf-8")).get("directives") if OLD_PANELS.exists() else None
        memory.setup(old)
        print("Loading voice and ears...")
        self.kokoro = talk.Kokoro(str(talk.MODELS / "kokoro-v1.0.onnx"), str(talk.MODELS / "voices-v1.0.bin"))
        self.whisper, self.whisper_device = talk.load_whisper()     # "GPU" when it works, else "CPU"
        hearing.preload()                                          # Gemma for Hinglish, in the background

    # ----- talking to the browser -------------------------------------------
    async def send(self, message):
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                self.clients.discard(ws)

    def send_from_thread(self, message):
        """Worker threads (speech) use this to reach the browser."""
        asyncio.run_coroutine_threadsafe(self.send(message), self.loop)

    async def set_state(self, state):
        if state != self.state:
            log.info("state: %s -> %s", self.state, state)
        self.state = state
        await self.send({"type": "state", "state": state})
        await self.send(self.voice_lock_message())   # the HUD shows "Locked to caller"

    def voice_lock_message(self):
        """The caller's voice lock state for the HUD. Sent on every state change and to each new HUD."""
        return {"type": "voice_lock", "locked": self.voice_lock.locked}

    async def reset_voice_lock(self):
        """The HUD's reset button: releases the voice print. The next name said while idle locks to that voice.
        The voice lock setting itself is not changed."""
        self.voice_lock.end()
        self._end_voice_session("voice reset")
        log.info("voice lock: reset from the HUD")
        await self.send(self.voice_lock_message())

    def _safe(self, error):
        """The error text for logs and toasts. Nothing secret is kept in this app."""
        return str(error)

    async def say_line(self, who, text, secs=None, tier=None, model=None, ask_id=None):
        if who == "friday":
            text = hindi.plain_stops(text)
        line = {"type": "transcript", "who": who, "text": text, "ts": time.time()}   # when it was said, shown in the Transcript
        if secs is not None:
            line["secs"] = secs
        if tier is not None:
            line["tier"] = tier
        if model:
            line["model"] = model                  # which engine and model answered, e.g. "Claude Haiku"
        if ask_id is not None:
            line["ask_id"] = ask_id                # the Yes and No buttons on this line answer that question
        self.history = (self.history + [line])[-30:]
        await self.send(line)

    # ----- ears ---------------------------------------------------------------
    def _on_audio(self, indata, frames, time_info, status):
        """Runs for each block from the microphone. Works out when you have stopped talking, by audio length."""
        if self.end_reason:
            return
        self.chunks.append(indata.copy())
        self.last_audio = time.monotonic()
        level = float(np.sqrt(np.mean(indata ** 2)))
        self.mic_level = level
        self.peak = max(self.peak, level)
        self.listen_samples += frames
        threshold = max(wake.SPEECH_RMS, 0.15 * self.peak)   # quiet rooms and noisy rooms both work
        self.block_levels.append(level)
        if level >= threshold:
            if self.heard_speech:
                self.longest_gap = max(self.longest_gap, self.quiet_samples)   # the quiet gap just ended
            self.heard_speech = True
            self.quiet_samples = 0
            self.last_speech_at = self.last_audio
        else:
            self.quiet_samples += frames
        total = self.listen_samples / talk.SAMPLE_RATE
        quiet = self.quiet_samples / talk.SAMPLE_RATE
        pause = end_wait_seconds()
        if self.heard_speech and quiet >= pause:
            self.end_reason = "silence"
        elif not self.heard_speech and total >= (self.follow_budget if self.listen_follow else NO_SPEECH_SECONDS):
            self.end_reason = "nothing"
        elif total >= MAX_LISTEN_SECONDS:
            self.end_reason = "limit"

    async def _open_microphone(self, ready_tone=False, seed=None):
        """Open the microphone for a Talk press or a wake round. Returns False when listening cannot start.
        talk_requested tells the wake listener to step aside, so the wait below is short.
        ready_tone plays the ready sound once the open is sure to go ahead, before the microphone opens.
        seed (wake.Seed): a wake match that already holds the microphone stream. The round adopts it, so only
        one stream is ever open: the clip and the queued blocks go in order. A name alone plays the ready tone
        first and drops the blocks captured while it plays; the clip stays in the recording but is not speech."""
        if self.muted:
            _drop_seed(seed)
            await self.send({"type": "toast", "text": MUTED_NOTICE})
            return False
        if self.opening:
            _drop_seed(seed)
            return False                          # a press is already playing its ready tone: this one does nothing
        self.talk_requested = True
        try:
            while self.wake_recording:
                await asyncio.sleep(0.05)
            if self.busy:
                await self.send({"type": "toast", "text": BUSY_NOTICE})
                _drop_seed(seed)
                return False
            if self.stream:
                _drop_seed(seed)
                return False
            if seed is None:
                self._close_wake_mic()            # one stream at a time: the wake listener's stream closes first
            if (seed is None and ready_tone) or (seed is not None and seed.name_only):
                self.opening = True
                try:
                    await asyncio.to_thread(sounds.ready)    # not recorded: the microphone is still closed
                finally:
                    self.opening = False
                if seed is not None:
                    seed.mic.discard()                       # blocks captured while the tone played are dropped
                if self.stream or self.busy or self.muted:     # muted while the tone played
                    _drop_seed(seed)
                    return False
            self.chunks = []
            self.listen_samples = 0
            self.quiet_samples = 0
            self.peak = 0.0
            self.heard_speech = False
            self.end_reason = None
            self.block_levels = []
            self.longest_gap = 0
            self.last_audio = time.monotonic()
            self.clip_samples = 0
            self.one_breath_round = seed is not None
            self.round_spoken = seed.spoken if seed is not None else None
            if seed is not None:
                self.stream = seed.mic
                if seed.name_only:
                    self.chunks = [seed.clip.reshape(-1, 1)]     # kept in the recording; not counted as speech
                    self.clip_samples = len(seed.clip)
                    seed.mic.attach(self._on_audio_block)
                else:
                    seed.mic.attach(self._on_audio_block, prefix=_blocks_of(seed.clip))
                hearing.preload()
                return True
            try:
                self.stream = sd.InputStream(samplerate=talk.SAMPLE_RATE, channels=1,
                                             dtype="float32", callback=self._on_audio)
                self.stream.start()
                hearing.preload()        # Talk, a wake match and a follow-up all start here: Gemma reloads while you speak
                return True
            except Exception as error:
                self.stream = None
                await self.send({"type": "toast", "text": f"Microphone problem: {error}"})
                self._end_turn_lock(keep=False)       # no listen opened: back to idle, the caller's lock ends
                await self.set_state("error")
                await asyncio.sleep(2)
                await self.set_state("idle")
                return False
        finally:
            self.talk_requested = False           # the stream is open (or failed): the wake listener may run again

    def _on_audio_block(self, block):
        """A block from the shared microphone stream (wake.MicStream): the same path as any other block."""
        self._on_audio(block, len(block), None, None)

    def _wake_mic_ready(self):
        """The wake listener's microphone stream, opened once and kept open while it listens."""
        if self.wake_mic is None:
            self.wake_mic = wake.MicStream(talk.SAMPLE_RATE, process=self.echo.process)
        if not self.wake_mic.is_open:
            self.wake_mic.open()
        return self.wake_mic

    def _drop_wake_backlog(self):
        """Talk-over: while a reply is spoken, or the last pass ended so, the microphone backlog is old audio
        (the reply's own echo, and what was captured during a transcription). It is dropped, as it was before
        the shared stream; the barge-in Ear hears only what arrives in real time. Idle keeps the backlog."""
        if (self.state == "speaking" or self._wake_spoke_last) and self.wake_mic is not None:
            self.wake_mic.discard()

    def _close_wake_mic(self):
        """Give up the wake listener's microphone stream (Talk, a round, yield or quit)."""
        mic, self.wake_mic = self.wake_mic, None
        if mic is not None:
            mic.close()

    def _one_breath_seed(self, utterance, text):
        """The round that a wake match starts with the request already in it, or None (today's flow)."""
        if self.wake_mic is None or not settings.one_breath():
            return None
        rest = wake.addressed_rest(text)
        if rest is None:                          # the name is in the middle of a sentence: the clip is dropped
            return None
        return wake.Seed(clip=utterance, mic=self.wake_mic, rest=rest, words=len(rest.split()), name_only=(rest == ""))

    async def _check_talking(self, talked):
        """Whether you are still talking, judged by the voice detector and not by loudness, so room noise cannot
        hold the microphone open. Returns (talked so far, why listening should end, or None). Talking moves the
        follow-up window on; the window closes on nothing only while you have not said anything."""
        follow = self.listen_follow
        pause = end_wait_seconds()
        if not self.chunks:
            return talked, None
        audio = np.concatenate(list(self.chunks)).ravel()[self.clip_samples:]   # the wake clip is not this round's speech
        if audio.size == 0:
            return talked, None
        audio = audio[-int(pause * talk.SAMPLE_RATE):]
        try:
            speaking = await asyncio.to_thread(hearing.has_speech, audio)
        except Exception as error:                   # no detector: the loudness rules alone decide
            log.warning("speech check failed: %s", self._safe(error))
            return talked, None
        if speaking:
            if follow and self.window_started is not None:
                self.window_started = time.monotonic()
            return True, None
        if talked:
            return True, "silence"
        budget = self.follow_budget if follow else NO_SPEECH_SECONDS
        return False, "nothing" if self.listen_samples / talk.SAMPLE_RATE >= budget else None

    async def set_mute(self, muted):
        """Mute or unmute the microphone. Muted: a listen in progress is dropped unsent, the wake listener lets go of
        the microphone (_wake_must_yield), and nothing opens it until unmute. Typing and speech still work.
        Not saved: Friday starts unmuted."""
        self.muted = bool(muted)
        log.info("microphone %s", "muted" if self.muted else "unmuted")
        if self.muted:
            self._end_voice_session("microphone muted")
        if self.muted:
            self.follow_up_round = False
            self.hold.clear()
            self.barge.abort()
            if self.stream:
                await self.stop_listening(cancel=True)
            self.voice_lock.end()
            await self.send(self.voice_lock_message())
        await self.send({"type": "mute", "muted": self.muted})

# ----- meeting / video detection & silent note trigger -------------------

    def _set_silent_mode(self, enabled):
        self.silent_mode = bool(enabled)
        self.send_from_thread({"type": "note_silent", "silent": self.silent_mode})

    def _on_note_prompt(self, kind):
        current_ask = self.asks.current()
        if current_ask is not None:
            log.info("note_trigger: prompt skipped, ask already open (%s)", current_ask.get("kind"))
            return
        if self.loop is None:
            log.warning("note_trigger: prompt skipped, event loop not ready")
            return
        log.info("note_trigger: sending chat prompt (%s)", kind)
        text = ("Meeting detected — take notes silently?"
                if kind == "meeting"
                else "Video detected — take notes silently?")
        ask_id = self.asks.open(self._with_print({
            "text": text,
            "kind": "note_trigger",
            "note_kind": kind,
            "query": "",
            "context": "",
            "pending": None,
        }))
        if settings.sounds() and not self.muted:
            threading.Thread(target=sounds.ready, daemon=True).start()
        asyncio.run_coroutine_threadsafe(
            self.say_line("friday", text, ask_id=ask_id), self.loop
        )
        asyncio.run_coroutine_threadsafe(self._expire_ask(ask_id), self.loop)
        

    def _on_note_start(self, kind):
        log.info("note_trigger: silent recording started (%s)", kind)
        self.send_from_thread({"type": "note_state", "state": "recording", "kind": kind})

    def _on_note_pause(self):
        log.info("note_trigger: silent recording paused")
        self.send_from_thread({"type": "note_state", "state": "paused"})

    def _on_note_resume(self):
        log.info("note_trigger: silent recording resumed")
        self.send_from_thread({"type": "note_state", "state": "recording"})

    def _on_note_stop(self):
        log.info("note_trigger: silent recording stopped and saved")
        self.send_from_thread({"type": "note_state", "state": "stopped"})
        
    async def start_listening(self, seed=None):
        if self.muted:                        # before anything else: no turn is logged and no window is kept
            _drop_seed(seed)
            self._end_voice_session("listen refused: muted")
            self.follow_up_round = False
            await self.send({"type": "toast", "text": MUTED_NOTICE})
            return
        self.user_spoke = True                 # Talk or the wake name: the logon greeting is skipped
        follow = self.follow_up_round          # read before any await: this round is the follow-up window
        self.follow_up_round = False
        if seed is not None:
            follow = False                     # a one-breath round is never a follow-up window
        self.listen_follow = follow
        self.follow_budget = self._window_left() if follow else FOLLOWUP_SECONDS   # what is left of the 20 s window
        trigger = self._next_trigger or ("wake_one_breath" if seed is not None else ("follow_up" if follow else "talk"))
        self._next_trigger = None
        self._round_trigger = trigger
        if not await self._open_microphone(ready_tone=not follow, seed=seed):
            self._end_voice_session("listen could not start")
            refused_busy = self.busy or self.stream is not None or self.opening   # a round is open or opening
            turnlog.Turn(trigger).finish("busy" if refused_busy else "error")   # refused: no open turn is touched
            return
        turn = self._new_turn(trigger)
        turn.set(since_speech_ms=self._since_speech_ms())   # the gap from Friday's last audio to this listen
        if seed is not None:
            turn.set(words_after_name=seed.words)
        await self.send({"type": "listen_kind", "follow_up": follow})
        await self.set_state("listening")
        stream = self.stream
        reason = None
        talked, checked = (seed is not None and seed.spoken is not None), 0   # a talk-over round's captured words are speech
        while self.stream is stream and self.end_reason is None:   # feed the orb your voice level
            if time.monotonic() - self.last_audio > NO_AUDIO_SECONDS:
                reason = "dead microphone"
                break
            if self.listen_samples - checked >= talk.SAMPLE_RATE // 2:     # every half second of sound
                checked = self.listen_samples
                talked, reason = await self._check_talking(talked)
                if reason:
                    break
            await self.send({"type": "level", "value": min(1.0, self.mic_level * 14)})
            await asyncio.sleep(0.06)
        if self.stream is not stream:
            return                                # the Talk button ended it; stop_listening already ran
        reason = reason or self.end_reason
        log.info("listening ended: %s", reason)
        self._listen_stats(turn, {"silence": "silence", "nothing": "nothing", "limit": "limit",
                                  "dead microphone": "dead_mic"}.get(reason, ""))
        turn.stage_start("first_audio")       # the reply's first sound is timed from here
        if reason == "dead microphone":
            self._finish_turn("error", error="dead_mic", turn=turn)
            await self.send({"type": "toast", "text": "The microphone is not sending any audio"})
            await self.stop_listening(cancel=True)
        elif reason == "nothing" and self.voice_session is not None:
            self._finish_turn("nothing_heard", turn=turn)
            await self.stop_listening(cancel=True, session_silent=True)
            await self._voice_session_heard("", None)            # a silent round: asked again, or the session ends
        elif reason == "nothing" and follow:
            self._finish_turn("nothing_heard", turn=turn)
            await self.stop_listening(cancel=True)            # the window just closes: no toast, no model
        elif reason == "nothing":
            self._finish_turn("nothing_heard", turn=turn)
            await self.send({"type": "toast", "text": "Didn't hear anything"})
            await self.stop_listening(cancel=True)
        else:                                     # "silence" or "limit": send what was heard
            await self.stop_listening()

    # ----- learning and testing the owner's voice (speakers.py, stage 3a) ------------------------
    def _speaker_embedder(self):
        """The speaker model's embed function, loaded once for enrolment whatever the voice lock setting is.
        None when sherpa-onnx or the model is missing."""
        if not self._enrol_embed_tried:
            self._enrol_embed_tried = True
            self._enrol_embed = voicelock.load_embedder()
        return self._enrol_embed

    def _end_voice_session(self, reason):
        """Ends the session with nothing partial saved. Words and vectors are never logged; only the reason."""
        if self.voice_session is not None:
            log.info("voice session ended: %s", reason)
            self.voice_session = None

    async def _voice_say(self, text):
        """Friday speaks a session prompt and waits until she has finished. Not written to the conversation."""
        await asyncio.to_thread(self.speak_reply, text)

    async def start_voice_session(self, kind, hindi=False):
        """kind: 'enrol' (learn the voice), 'test_owner' or 'test_other'. hindi: the command that started it was Hindi
        (its prompts and sentences in Hindi); a Settings or offer start is English. Checks the speaker model, then
        (for enrol and test_owner) Windows Hello, then has her say each sentence for the owner to repeat. Nothing is
        saved until the fifth good sentence. Commands work only on the personal computer; one session at a time."""
        if self.voice_session is not None or not settings.is_personal():
            return
        lang = "hi" if hindi else "en"
        embed = self._speaker_embedder()
        if embed is None:
            await self._voice_say(speakers.prompt("no_model", lang))
            return
        model = voicelock.MODEL_PATH.name
        print_ = None
        if kind in ("test_owner", "test_other"):
            print_ = speakers.load(model)
            if print_ is None:
                await self._voice_say(speakers.prompt("learn_first", lang))
                return
        if kind in ("enrol", "test_owner"):
            wording = "learn your voice" if kind == "enrol" else "test your voice"
            result = await asyncio.to_thread(winhello.verify, f"Friday: confirm it is you, to {wording}")
            if result != winhello.VERIFIED:
                await self._voice_say(speakers.prompt("hello_failed", lang))
                return
        self.voice_session = {"kind": kind, "lang": lang, "vectors": [], "clips": 0, "silent": 0, "tries": 0,
                              "sentence": "", "embed": embed, "model": model, "print": print_}
        log.info("voice session started: %s", kind)
        await self._voice_prompt(self.voice_session)

    async def _voice_prompt(self, session, note=None):
        """Friday says the next prompt, then listens. Enrolment: the command's language for the prompt, then the
        sentence in its own language for the owner to repeat. Stops if the session ended while she was speaking.
        The listen starts only after she has finished (_voice_say waits for the speech)."""
        lang = session["lang"]
        if session["kind"] == "enrol":
            number = len(session["vectors"]) + 1
            text, sentence_lang = speakers.SENTENCES[number - 1]
            session["sentence"] = text
            intro = " ".join(part for part in (
                speakers.prompt("noted", lang) if note == "noted" else "",
                speakers.prompt("got_it", lang) if note == "got_it" else "",
                speakers.prompt("sentence", lang, n=number, total=speakers.SESSION_COUNT),
                speakers.prompt("repeat", lang)) if part)
            if note and note not in ("noted", "got_it"):
                intro = speakers.prompt(note, lang) + " " + intro
            await self._voice_say(intro)
            await self._voice_say(text)           # her sentence, in its own language
        else:
            number = session["clips"] + 1
            session["sentence"] = ""
            intro = speakers.prompt("clip", lang, n=number, total=speakers.SESSION_COUNT)
            if note:
                intro = speakers.prompt(note, lang) + " " + intro
            await self._voice_say(intro)
        if self.voice_session is session:
            await self._start_listening_soon()

    async def _voice_retry(self, session, note):
        """A round that does not count (silent, too short): asked again, up to MAX_TRIES such rounds in all. After
        that the session ends with nothing saved, so it cannot listen forever."""
        session["tries"] += 1
        if session["tries"] >= speakers.MAX_TRIES:
            self._end_voice_session("too many rounds that did not count")
            await self._voice_say(speakers.prompt("too_many", session["lang"]))
            return
        await self._voice_prompt(session, note)

    async def _voice_session_heard(self, heard, audio):
        """One listen round of the session. heard: the transcript (may be ''); audio: the clip, or None when nothing
        was heard. A stop word ends the session. Otherwise the clip counts when it has speech: for a sentence, at
        least 2 s; for a test, any words, at least 1 s. The transcript is never needed for a clip to count."""
        session = self.voice_session
        if session is None:
            return
        lang = session["lang"]
        if heard and speakers.is_stop(wake.strip_name(heard)):
            self._end_voice_session("stopped by voice")
            await self._voice_say(speakers.prompt("stopped", lang))
            return
        part = voicelock.speech_part(audio, talk.SAMPLE_RATE) if audio is not None else np.zeros(0)
        seconds = len(part) / talk.SAMPLE_RATE
        if seconds == 0:
            session["silent"] += 1
            if session["silent"] >= 2:
                self._end_voice_session("two silent rounds")
                await self._voice_say(speakers.prompt("silence_end", lang))
                return
            await self._voice_retry(session, "not_heard")
            return
        session["silent"] = 0
        if session["kind"] == "enrol":
            if seconds < 2.0:
                await self._voice_retry(session, "too_short")
                return
            vector = await asyncio.to_thread(session["embed"], part, talk.SAMPLE_RATE)
            if self.voice_session is not session:
                return
            session["vectors"].append(vector)
            if len(session["vectors"]) < speakers.SESSION_COUNT:
                await self._voice_prompt(session, "got_it")
                return
            await asyncio.to_thread(speakers.save, session["vectors"], session["model"])
            self._end_voice_session("saved")
            await self._voice_say(speakers.prompt("saved", lang))
            return
        if seconds < voicelock.MIN_SECONDS:
            await self._voice_retry(session, "too_short_score")
            return
        vector = await asyncio.to_thread(session["embed"], part, talk.SAMPLE_RATE)
        if self.voice_session is not session:
            return
        value = speakers.score(session["print"], vector)
        speakers.log("owner" if session["kind"] == "test_owner" else "other", value)
        session["clips"] += 1
        if session["clips"] < speakers.SESSION_COUNT:
            await self._voice_prompt(session, "noted")
            return
        self._end_voice_session("tests done")
        await self._voice_say(speakers.prompt("tests_done", lang))

    async def _log_request(self, audio):
        try:
            await self._log_request_score(audio)
        except Exception as error:               # a failed score log never loses the request; no words or vectors logged
            log.warning("request score not logged: %s", type(error).__name__)

    def _rules_pass_live(self):
        """True while a voice pass of the owner lets the mail rules panel's buttons work. It ends at once when the
        Windows screen is locked (or cannot be read)."""
        if time.monotonic() >= self.rules_pass_until:
            return False
        if winhello.locked_screen():
            self.rules_pass_until = 0.0
            return False
        return True

    async def _owner_voice(self, clip):
        """True when this one spoken clip scores as the owner's voice. Any error, no enrolled print, no embedder or no
        clip means not the owner. Nothing is written to the score log; the verdict is not kept."""
        if clip is None:
            return False
        try:
            print_ = await asyncio.to_thread(speakers.load, voicelock.MODEL_PATH.name)
            embed = await asyncio.to_thread(self._speaker_embedder)
            if print_ is None or embed is None:
                return False
            value = await asyncio.to_thread(speakers.clip_score, embed, clip, talk.SAMPLE_RATE, print_)
            return speakers.verdict(value) == "owner"
        except Exception as error:               # the type only: no words, vectors or scores are logged
            log.warning("owner voice not checked (%s)", type(error).__name__)
            return False

    async def _rules_access(self, clip=None, hindi=False):
        """(True, None) when the mail rules panel may show or change: the gate is open, a voice pass is live, this
        clip is the owner's voice (which starts the pass; the gate stays closed), or Windows Hello verifies. Otherwise
        (False, the locked reply). Hello is never asked while the voice passes."""
        if private_items.GATE.unlocked() or self._rules_pass_live():
            return True, None
        if await self._owner_voice(clip):
            self.rules_pass_until = time.monotonic() + RULES_PASS_SECONDS
            return True, None
        result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
        if result == winhello.VERIFIED:
            return True, None
        return False, private_items.reply("unlock", result, hindi)

    async def _log_request_score(self, audio):
        """A spoken request from a wake, one-breath or follow-up round, once a print is enrolled: its score is logged
        as request (speakers.log). The clip itself is not kept. Talk-button and talk-over rounds are not logged."""
        model = voicelock.MODEL_PATH.name
        print_ = await asyncio.to_thread(speakers.load, model)
        embed = self._speaker_embedder()
        if print_ is None or embed is None:
            return
        value = await asyncio.to_thread(speakers.clip_score, embed, audio, talk.SAMPLE_RATE, print_)
        await asyncio.to_thread(speakers.log, "request", value)

    async def stop_listening(self, cancel=False, session_silent=False):
        if not self.stream:
            return
        self.stream.stop()
        self.stream.close()
        self.stream = None
        by_hand, self.sent_by_hand = self.sent_by_hand, False
        stopped = self.turn or turnlog.Turn("talk")
        self._listen_stats(stopped, "hand" if by_hand else ("cancel" if cancel else ""))
        if cancel:
            if not session_silent:
                self._end_voice_session("listen cancelled")
            self.voice_lock.end()                 # back to idle: the caller's lock ends
            await self.set_state("idle")
            return
        audio = np.concatenate(self.chunks)[:, 0] if self.chunks else np.zeros(0, np.float32)
        turn = self.turn or turnlog.Turn("talk")
        self.busy = True
        try:
            # cancel returned above, so the round is being sent: the done tone plays while the state is still
            # listening (the wake listener stays off), before "working" and before the hear timing starts
            await asyncio.to_thread(sounds.done)
            await self.set_state("working")
            turn.stage_start("hear")
            text = await self.hear(audio)
            turn.stage_end("hear")
            turn.set(hear_engine=self.hear_info[1], hear_fallback=self.hear_info[0])
            turn.set(reply_echo=bargein.reply_share(text, self.recent_spoken()))   # before strip_echo: the raw transcript
        except Exception as error:
            log.error("Hearing failed: %s", self._safe(error))
            self._finish_turn("error", error=error, turn=turn)
            await self.send({"type": "toast", "text": f"Error: {self._safe(error)}"})
            self._end_turn_lock(keep=False)
            await self.set_state("error")
            await asyncio.sleep(1)
            await self.set_state("idle")
            return
        finally:
            self.busy = False
        if self.voice_session is not None:       # learning or testing the owner's voice: a sentence, never a request
            self._finish_turn("ok" if text else "nothing_heard", turn=turn)
            await self._voice_session_heard(text, audio)     # the raw transcript: an echo strip must not touch it
            if self.voice_session is None and self.stream is None:
                await self.set_state("idle")
            return
        if self.round_spoken is not None and text:
            text = bargein.strip_echo(text, self.round_spoken)     # the reply's own words, heard again, are not the request
        heard = text                                              # as heard, before the name is taken off (the guard needs it)
        if self.one_breath_round and text:
            rest = wake.addressed_rest(text)      # "Friday what time is it" -> "what time is it" (no name left: "Yes?")
            if rest:
                text = rest
                turn.set(script=wake.script_of(rest))
        if text and self._round_trigger in ("wake", "wake_one_breath", "follow_up") and speakers.enrolled():
            await self._log_request(audio)          # spoken request (follow-up rounds too): scored, the round runs on
        if self.listen_follow and not by_hand:
            await self._followup_heard(text, audio)
            return
        if not text:
            await self.send({"type": "toast", "text": "Didn't catch that"})
            self._finish_turn("nothing_heard", turn=turn)
            self.voice_lock.end()                # nothing heard: back to idle, the caller's lock ends
            await self.set_state("idle")
            return
        if self.voice_lock.locked:
            self.voice_lock.add_command(audio, talk.SAMPLE_RATE)   # only once it is known to be speech
        if await self._refused_yes(heard, audio, listen_round=True):
            self._finish_turn("other_voice", turn=turn)          # a yes from another voice: nothing runs, the question stays open
            await self.set_state("idle")
            return
        await self.handle(self._yes_text(text), source="voice", ask_again=self._ask_again_due(text), clip=audio)
        try:
            await self._offer_enrolment(hindi=hindi_replies.wants(text))   # the first spoken request brings the offer once
        except Exception as error:               # the request has already run: an offer failure loses nothing
            log.warning("voice offer not made: %s", type(error).__name__)

    async def _followup_heard(self, text, audio=None):
        """A follow-up window heard something. Silence or a closing phrase ends the window with no model call;
        a one-word transcript that is not a command is noise; anything else is a normal request.
        In a locked conversation a clip from another voice closes the window silently (it does not extend it)."""
        if not text or not text.strip():
            self._finish_turn("nothing_heard")
            await self._listen_again_in_window("nothing transcribed")   # noise: the window stays open
            return
        if await self._refused_yes(text, audio):
            self._finish_turn("other_voice")
            await self._listen_again_in_window("a yes from another voice")   # refused: the question stays open, the window too
            return
        if (audio is not None and self.voice_lock.locked and not is_closing(text)
                and bargein.classify(text, "", False, False) != "stop"
                and not self.voice_lock.accepts(audio, talk.SAMPLE_RATE, names_friday=wake.heard_wake_word(text))):
            self._finish_turn("other_voice")
            await self._listen_again_in_window("another voice")  # ignored, nothing shown; the window stays open
            return
        text = self._yes_text(text)                              # "Friday yes" -> "yes" when it answers the open question
        if self.asks.current() is not None and websearch.answer_kind(wake.strip_name(text)):
            await self.handle(text, source="voice", clip=audio)  # "yes" / "no" to the open search question
            return
        if self.memory_book.answers(wake.strip_name(text)):
            await self.handle(text, source="voice", clip=audio)  # "yes" / "no" to "Forget this?": not an echo of it
            return
        if self.pause_hold:
            self._words_at = time.monotonic()            # the user is still talking: silence counts from these words
        if pause_words.is_pause(text, self._question_open()):
            self._finish_turn("pause")                    # "wait", "ruko", "sorry": nothing is said; the window stays open
            await self._listen_again_in_window("pause")
            return
        if is_closing(text):
            if self.pause_hold and self.kept is not None:
                self._drop_held(self.kept)               # "bas", "chup", "bye" end the conversation: the paused reply is shortened
            self.pause_hold, self.kept = False, None
            await self.say_line("you", text)
            self.voice_lock.end()
            self._finish_turn("ok")
            await self.set_state("idle")
            return
        request = wake.strip_name(text)
        command = (brain.is_close_command(request) or brain.parse_background_command(request)
                   or conversations.parse_command(request) or mute_command.phrase(request) is not None
                   or (self.pick_open() and conversations.parse_choice(request) is not None)
                   or (self.pause_hold and pause_words.is_resume(request)))   # a number answers "which one?"; "continue" while paused
        if not command and bargein.is_reply_echo(text, self.recent_spoken()):
            self._finish_turn("noise")
            await self._listen_again_in_window("echo of the reply")   # the reply's own last words, heard again: not a request
            return
        if len(request.split()) < FOLLOWUP_MIN_WORDS and not command:
            self._finish_turn("noise")
            await self._listen_again_in_window("one-word noise")   # ignored, nothing shown; the window stays open
            return
        await self.handle(text, source="voice", ask_again=self._ask_again_due(text), clip=audio)

    async def typed_request(self, text, label=None):
        """A typed message is always taken: an open listen is dropped (what the microphone heard is not sent) and a
        reply being spoken is stopped. Only a reply still being worked out makes it wait."""
        self.user_spoke = True
        self.follow_up_round = False
        self._end_voice_session("typed message")
        if self.stream is not None:
            log.info("typed message: listening dropped")
            await self.stop_listening(cancel=True)
        elif self.state == "speaking" and self.asks.current() is None:   # an open question is handled by handle()
            await self.cancel()
            await self._wait_until_idle(timeout=10.0)
        await self.handle(text, label=label)

    def end_window_by_user(self):
        """The Talk button pressed during a follow-up listen: the window's budget is spent, so an empty or noisy
        clip closes it instead of re-opening the microphone. Speech captured before the press is still handled."""
        if self.listen_follow:
            log.info("follow-up: stopped by the Talk button")
            self.window_started = None
            self.sent_by_hand = True             # sent by a press: nothing said is dropped as noise

    def _window_left(self):
        """Seconds left of the follow-up window's 20 s budget (0 when it is not open)."""
        if self.window_started is None:
            return 0.0
        return max(0.0, FOLLOWUP_SECONDS - (time.monotonic() - self.window_started))

    async def _listen_again_in_window(self, why):
        """Noise inside a follow-up window: listen again while the window's budget lasts. Nothing is answered.
        The budget is counted from when the window opened, so rejected audio can never hold it open for long."""
        if why in ("nothing transcribed", "pause", "one-word noise"):
            self._empty_followups += 1
            if self._empty_followups >= FOLLOWUP_MAX_EMPTY:
                log.info("follow-up window closed: %d consecutive %s", self._empty_followups, why)
                self._empty_followups = 0
                self.window_started = None
                self.voice_lock.end()
                await self.set_state("idle")
                return
        else:
            self._empty_followups = 0
        left = self._window_left()
        if left >= 0.5 and not self.announcements and not self.interrupt_pending and not self.talk_requested:
            log.info("follow-up: %s, listening again (%.1f s of the window left)", why, left)
            self.follow_up_round = True
            await self._start_listening_soon()
            return
        log.info("follow-up window closed: %s, %.1f s left", why, left)
        self.window_started = None
        self.voice_lock.end()
        await self.set_state("idle")

    async def _open_follow_up(self):
        """After a voice reply has been spoken: wait a moment, then listen for a follow-up without the wake word.
        Not when the reply was stopped (barge-in by name, or cancel), and not when something else has the microphone.
        Stop, Esc and a spoken hold ("wait") still open it: they cut the reply, they do not end the conversation."""
        chime = settings.sounds()                 # with sounds on, the first opening chimes: Friday can hear you now
        try:
            await asyncio.sleep(FOLLOWUP_CHIME_DELAY_SECONDS if chime else FOLLOWUP_DELAY_SECONDS)
            if self.silent_mode or media_context.current_context() in ("media", "meeting"):
                log.info("follow-up not opened: media or meeting active")
                return
            if self.interrupt_pending:
                log.info("follow-up not opened: interrupt (its request is answered first)")
                return                            # the interrupt's request is answered next and keeps the lock
            if self._follow_up_taken():
                log.info("follow-up not opened: busy (state %s)", self.state)
                return                            # something else has the microphone or the turn
            if self.hold.is_set():
                log.info("follow-up not opened: hold")
                self.voice_lock.end()
                await self.send(self.voice_lock_message())   # the HUD stops showing the lock
                return
            if self.stop_speaking and not self.window_wanted:
                log.info("follow-up not opened: stopped")
                self.voice_lock.end()             # no follow-up window opens: back to idle, the lock ends
                await self.send(self.voice_lock_message())   # the HUD stops showing the lock
                return
            if chime:
                await asyncio.to_thread(sounds.ready)    # not recorded: the microphone is still closed
                await asyncio.sleep(SPEAKER_LAG_SECONDS)
                if self.interrupt_pending or self._follow_up_taken():
                    log.info("follow-up not opened: busy after the chime (state %s)", self.state)
                    return                        # Talk or another turn took the microphone during the chime
            self._empty_followups = 0
            self.window_started = time.monotonic()   # a fresh 20 s window after this reply, from the moment the microphone opens
            self.follow_up_round = True
            await self._start_listening_soon()
        finally:
            self.follow_pending = False
            self.window_wanted = False

    def _question_open(self):
        """A yes/no question or a numbered "which one?" is open: "no" then answers it and does not pause (pause_words.py)."""
        return self.asks.current() is not None or self.pick_open()

    def _ask_again_due(self, text):
        """True when small.en heard the clip because Gemma's reply was rejected (hear_info) and the words are a plain
        request: then one fixed line is said and the microphone listens again, with no model call. Commands, closing
        and hold words, pauses, mute phrases and any answer to an open question keep their own replies."""
        if self.hear_info[0] != "rejected" or not text or not text.strip():
            return False
        if is_closing(text) or is_hold(text) or pause_words.is_pause(text, self._question_open()):
            return False
        if self._question_open():
            return False                                     # yes, no or a number answers the open question
        request = wake.strip_name(text)
        if (brain.is_close_command(request) or brain.parse_background_command(request)
                or conversations.parse_command(request) or mute_command.phrase(request) is not None
                or (self.pause_hold and pause_words.is_resume(request))):
            return False
        return not self.memory_book.answers(request)

    def _ask_again_step(self):
        """Count one ask-again line. True on the request after ASK_AGAIN_LIMIT asks in a row (within
        ASK_AGAIN_RESET_SECONDS of the last one): that request gives up instead, and the count starts again."""
        now = time.monotonic()
        if self._ask_again_at is None or now - self._ask_again_at > ASK_AGAIN_RESET_SECONDS:
            self._ask_again_count = 0
        self._ask_again_count += 1
        self._ask_again_at = now
        if self._ask_again_count > ASK_AGAIN_LIMIT:
            self._ask_again_count, self._ask_again_at = 0, None
            return True
        return False

    def _follow_up_taken(self):
        """True when the microphone or the turn is in use, so a follow-up window must not open."""
        return self.muted or self.stream is not None or self.busy or self.state != "idle" or self.talk_requested

    def _new_turn(self, trigger):
        """A new turn. The previous open turn is finished first (outcome cancelled)."""
        turn = turnlog.Turn(trigger)
        if trigger == "barge":
            turn.set(barge_phase=self.barge.trigger_phase)   # the phase the talk-over was heard in (a code)
        turnlog.begin(turn)
        self.turn = turn
        return turn

    def _since_speech_ms(self):
        """Milliseconds since Friday's own audio last stopped playing; 0 while it still plays; None before it has
        spoken since start (the turn record then omits the field)."""
        if self._playing:
            return 0
        if self._tail_started == float("-inf"):
            return None
        return int(max(0.0, time.time() - self._tail_started) * 1000)

    def _trigger_for(self, source):
        trigger = self._next_trigger or ("typed" if source == "typed" else "talk")
        self._next_trigger = None
        return trigger

    def _turn_for(self, source):
        """The turn a request belongs to: the open listen or follow-up turn for a voice request, else a new turn."""
        turn = self.turn
        if source == "voice" and turn is not None and not turn.done:
            return turn
        trigger = self._trigger_for(source)
        turn = self._new_turn(trigger)
        if trigger == "typed":
            turn.stage_start("first_audio")   # a typed request: timed from the start of the request
        return turn

    def _listen_stats(self, turn, listen_end=""):
        """The listening numbers for a turn record. listen_end is set only when the record does not have one yet."""
        if listen_end and not turn.has("listen_end"):
            turn.set(listen_end=listen_end)
        turn.set(audio_s=self.listen_samples / talk.SAMPLE_RATE, end_wait_s=self.quiet_samples / talk.SAMPLE_RATE,
                 max_pause_s=self.longest_gap / talk.SAMPLE_RATE, peak_rms=self.peak,
                 noise_rms=float(np.percentile(self.block_levels, 10)) if self.block_levels else 0.0)

    def _finish_turn(self, outcome, error="", turn=None):
        """Write the turn's record once. Never raises."""
        turn = turn or self.turn
        if turn is None:
            return
        if self.turn is turn:
            self.turn = None
        turn.finish(outcome, error=error)

    async def _google_turn(self, google, hindi=False):
        """Runs a calendar, mail or daily-summary request the same way whether a fixed phrase or the picker asked:
        the reply, the HUD view, mail counting and the Undo result. No model is called. Returns the reply."""
        await self.set_state("working")
        reply, view = await asyncio.to_thread(self._google_reply, *google, hindi=hindi)
        if google[0] == "mail":
            mail_habits.start_background()   # counts what you do with mail, in the background
        if google[0] == "calendar":
            kb_calendar.start_background()   # keeps the calendar's events as local memory, in the background
        if view is not None:
            await self.send(view)
        if google[1] in UNDO_LINES and view is not None:   # the Undo button on the table does the undo
            await self.send(self._mail_result(reply, undo=google[1] == "undo_last"))
        return reply

    def _check_offer(self, text, hindi):
        """The check-first offer (google_offer.py): (line, question) for an unclear mail or calendar question, else None.
        The question is None when nothing is asked: the "today only" line, or Google is not connected or expired.
        Reads and calls nothing; a work computer gets no offer."""
        if not settings.is_personal():
            return None
        found = google_offer.match(text)
        if found is None:
            return None
        if found.other_day:                  # calendar on another day (match() never offers mail on another day)
            return (google_offer.CALENDAR_DAY_HI if hindi else google_offer.CALENDAR_DAY), None
        status = google_auth.status()
        if status != "connected":
            line = ("Your Google sign-in has expired. Open Settings and connect Google again." if status == "expired"
                    else "Google isn't connected. Open Settings and press Connect Google.")
            return line, None
        line = google_offer.question(found.service, last_checked(found.service), time.time(), hindi)
        return line, {"kind": "check_google", "service": found.service, "word": found.word, "hindi": hindi,
                      "text": "", "query": "", "context": "", "pending": None}

    async def _check_google_now(self, asked):
        """The yes to the offer: the inbox searched for one sender or word, or the same as "check my mail" or
        "what's on my calendar". Returns the reply; the table goes to the screen."""
        hindi = bool(asked.get("hindi"))
        if asked["service"] == "calendar":
            return await self._google_turn(("calendar", "today"), hindi=hindi)
        if not asked["word"]:
            return await self._google_turn(("mail", "today"), hindi=hindi)
        mail_habits.start_background()
        try:
            view, mails, more = await asyncio.to_thread(self._mail_open, "search", asked["word"])
        except Exception as error:
            return self._google_failure(error)
        await self.send(view)
        return google_offer.found_line(asked["word"], len(mails), more, hindi)

    def _google_reply(self, module_name, kind, hindi=False):
        """The reply and the HUD view for a calendar or mail request. Runs in a worker thread; no model is called.
        hindi=True gives the spoken reply in Hindi; the view is the same."""
        if not settings.is_personal():
            return settings.off_text("Google"), None
        if kind == "other_day":
            what = "calendar" if module_name == "calendar" else "mail"
            return f"I can only read today's {what} for now.", None
        try:
            if module_name == "group":           # mail by group (v0.2.53): "next", or the group's name
                result = self._group_next(hindi) if kind == "next" else self._group_open(kind, hindi)
                if kind != "next":           # "next" shows mail already held: nothing is read
                    mark_checked("mail")
                return result
            if module_name == "daily":
                shown = []                          # the mail rows on the screen, for "read the first one" (v0.2.63)
                spoken, view = daily.build(datetime.now(), hindi=hindi, shown=shown)
                self._focus_show(shown)
                daily.mark_shown()                  # asked for: no need to say it again at the greeting
                mark_checked("mail")
                mark_checked("calendar")
                return spoken, view
            if module_name == "calendar":
                result = calendar_read.today()
                reply = calendar_read.spoken(result, hindi=hindi)
                rows = [{"left": e["when"], "main": e["title"], "sub": e["location"],
                         "unread": False, "linkedin": False} for e in result["events"]]
                view = {"type": "google_view", "kind": "calendar", "title": "Calendar today", "rows": rows,
                        "more": bool(result["more"])}
                mark_checked("calendar")
                return reply, view
            if kind in UNDO_LINES:
                view, _, _ = self._mail_open("all")    # the Undo button is on the table
                return UNDO_LINES[kind], view
            if kind == "review":
                view, _, _ = self._mail_open("all")
                return REVIEW_LINE, view
            if kind == "review_social":
                view, _, _ = self._mail_open("social")
                return REVIEW_LINE, view
            if kind == "linkedin":
                view, mails, more = self._mail_open("linkedin")
                return mail.linkedin_spoken({"mails": mails, "more": more}, hindi=hindi), view
            view, mails, more = self._mail_open("today")
            return mail.spoken({"mails": mails, "more": more}, hindi=hindi), view
        except Exception as error:
            return self._google_failure(error), None

    @staticmethod
    def _google_failure(error):
        """The sentence for a Google request that failed. The type only is logged: an error text can hold a sender."""
        if isinstance(error, google_auth.NotConnected):
            if google_auth.status() == "expired":
                return "Your Google sign-in has expired. Open Settings and connect Google again."
            return "Google isn't connected. Open Settings and press Connect Google."
        if isinstance(error, google_auth.GoogleError):
            return str(error)
        log.error("Google request failed: %s", type(error).__name__)
        return "I couldn't read that from Google."

    # ----- ChatGPT: the Settings block (status, sign in, sign out) ------------------------------
    def _chatgpt_answer(self, state, plan="", message=""):
        return {"type": "chatgpt", "state": state, "plan": plan, "message": message}

    def chatgpt_status_message(self):
        """Blocking (a worker thread): the ChatGPT state and plan. signing_in while a browser sign-in waits."""
        if not settings.is_personal():
            return self._chatgpt_answer("signed_out", "", settings.off_text("ChatGPT"))
        state, plan = self.chatgpt.account()
        if state == "signed_out" and self.chatgpt.signing_in():
            state = "signing_in"
        return self._chatgpt_answer(state, plan)

    def chatgpt_sign_in(self):
        """Settings: the browser sign-in. Returns at once; the answer comes later on the socket."""
        if not settings.is_personal():
            return self._chatgpt_answer("signed_out", "", settings.off_text("ChatGPT"))
        state, plan = self.chatgpt.account()
        if state == "connected":
            return self._chatgpt_answer(state, plan)

        def done(ok, message):
            now, now_plan = self.chatgpt.account()
            self.send_from_thread(self._chatgpt_answer(now, now_plan, message))

        self.chatgpt.sign_in(webbrowser.open, done)
        return self._chatgpt_answer("signing_in")

    def chatgpt_sign_out(self):
        """Blocking (a worker thread): log out of ChatGPT and forget the threads."""
        if not settings.is_personal():
            return self._chatgpt_answer("signed_out", "", settings.off_text("ChatGPT"))
        self.chatgpt.sign_out()
        return self._chatgpt_answer("signed_out", "", "Signed out of ChatGPT.")

    def google_connect(self):
        """The Settings button (worker thread): the browser sign-in. Its answer comes back on the HUD socket."""
        if not settings.is_personal():
            self.send_from_thread({"type": "google", "state": "off", "message": settings.off_text("Google")})
            return

        def done(ok, message):
            if ok:      # a new account: the times kept for the old one are cleared (google_offer.py)
                forget_checked()
            self.send_from_thread({"type": "google", "state": google_auth.status(), "message": message})
            if ok:      # a first look waiting for this account starts in its own thread
                threading.Thread(target=self._after_connect, name="first-look-connect", daemon=True).start()
        try:
            google_auth.start_sign_in(webbrowser.open, done)
        except google_auth.NotConnected:
            self.send_from_thread({"type": "google", "state": "not_set_up", "message": GOOGLE_SETUP_TEXT})
            return
        except google_auth.GoogleError as error:
            self.send_from_thread({"type": "google", "state": google_auth.status(), "message": str(error)})
            return
        self.send_from_thread({"type": "google", "state": "signing_in"})

    # ----- the mail first look: the last 30 days read once, a screen to correct, three buttons ---------
    def start_first_look(self):
        """Starts a first look in a worker thread unless one is already reading. Returns the thread, or None."""
        if not settings.is_personal():           # Google is off here: no first look, nothing is read
            return None
        if not self.first_look_lock.acquire(blocking=False):
            return None
        thread = threading.Thread(target=self._first_look_thread, name="first-look", daemon=True)
        thread.start()
        return thread

    def _first_look_thread(self):
        held_lock = [True]

        def release():               # once: after the read, so a new look can start while the model suggests
            if held_lock:
                held_lock.pop()
                self.first_look_lock.release()
        try:
            self._first_look_run(release)
        finally:
            release()

    def _after_connect(self):
        """Google just connected (a worker thread): a first look that waits for this account starts."""
        if not settings.is_personal():
            return
        try:
            if mail_first_look.on_connected():
                self.start_first_look()
        except Exception as error:   # the type only: an error text can hold an address
            log.error("First look after connect failed: %s", type(error).__name__)

    async def first_look_at_start(self):
        """The first tick of the mail loop: a first look still waiting (not answered) starts."""
        if not settings.is_personal():           # nothing is read from the saved look here
            return
        if await asyncio.to_thread(mail_first_look.pending):
            self.start_first_look()

    def _first_look_run(self, read_done=None):
        """The read and the screen (worker thread): reading, then ready or failed. Changes nothing in Gmail."""
        if not settings.is_personal():
            return
        self.send_from_thread({"type": "first_look", "state": "reading"})
        try:
            data = mail_first_look.read(lambda: self.quitting.is_set())   # only a server quit stops the read
            screen = mail_first_look.analyse(data["rows"], data["replied"], data["tags"], kb_store.choices(),
                                             sender_tags=kb_store.sender_tags())
            mark_checked("mail")
        except mail_first_look.Stopped:
            self.send_from_thread({"type": "first_look", "state": "failed", "message": "Stopped reading your mail."})
            return
        except google_auth.GoogleError as error:
            self.send_from_thread({"type": "first_look", "state": "failed", "message": str(error)})
            return
        except Exception as error:   # the type only: an error text can hold a sender or a subject
            log.error("First look failed: %s", type(error).__name__)
            self.send_from_thread({"type": "first_look", "state": "failed", "message": FIRST_LOOK_FAILED})
            return
        self.first_look = {"id": secrets.token_hex(16), "screen": screen, "replied": data["replied"],
                           "tags": data["tags"], "capped": data["capped"], "missed": data["missed"], "tag_drafts": {},
                           "suggestions": {}, "protections": {}, "protected_ids": set()}
        held = self.first_look
        self.send_from_thread(self.first_look_message())
        if self.clients:      # a window is open: said once, through the same path as the background announcements
            text = (f"I looked at your last 30 days of mail: {screen['total']} mails from {screen['senders']} senders. "
                    "Nothing has been changed. My suggestions are on the screen.")
            asyncio.run_coroutine_threadsafe(self._say_first_look(text), self.loop).result(timeout=10)
        if read_done:
            read_done()
        self._first_look_suggest(held, data["rows"])     # the same worker thread, after the screen is sent
        self._first_look_protect(held, data["rows"])     # protective-only fallback after suggestions

    def _first_look_protect(self, held, rows):
        """Asks the local model for protective kind fallbacks on unprotected rows (filtered by mail_groups.is_secret),
        then sends an async first_look_protections update to the HUD. Protective-only: never marks as offer, never
        changes user ticks, never moves mail. A failure or newer look leaves everything safely Kept/protected."""
        if self.first_look is not held or self.quitting.is_set():
            return
        screen_addresses = {row["address"] for group in held["screen"]["groups"] for row in group["rows"]}
        replied = held.get("replied") or set()
        candidates = [
            row for row in (rows or ())
            if isinstance(row, dict)
            and row.get("address") in screen_addresses
            and not mail_groups.is_secret(row.get("subject"))
            and not mail.keeping_reason(row)
            and not mail.protected(row, replied)
            and not row.get("protected")
            and not row.get("reason")
        ]
        try:
            examples = list(kb_store.recent_kind_examples(limit=6))
            semantic = []
            if candidates:
                parts = [
                    f"{c.get('sender') or c.get('address') or ''} {c.get('subject') or ''}".strip()
                    for c in candidates[:6]
                    if not mail_groups.is_secret(c.get("address") or "")
                ]
                query_text = " | ".join(p for p in parts if p)
                if query_text:
                    try:
                        vecs = kb_embed.embed([query_text], kind="query")
                        if vecs:
                            semantic = kb_store.semantic_kind_examples(vecs[0], limit=6)
                    except Exception:
                        semantic = []
            if semantic:
                seen_ex = {(ex.get("address", "").lower(), ex.get("kind", "")) for ex in examples}
                for ex in semantic:
                    key = (ex.get("address", "").lower(), ex.get("kind", ""))
                    if key not in seen_ex:
                        examples.append(ex)
                        seen_ex.add(key)
            kwargs = {"feedback_examples": examples} if examples else {}
            raw = mail_tag_suggest.suggest_protections(
                candidates,
                replied=replied,
                should_stop=lambda: self.quitting.is_set() or self.first_look is not held,
                **kwargs,
            )
        except Exception as error:   # the type only: an error text can hold a sender or a subject
            log.error("Protection fallback failed: %s", type(error).__name__)
            raw = {}
        if self.first_look is not held:
            return
        promoted = {k: v for k, v in (raw or {}).items() if v in mail.KEEPING_KINDS}
        updates = {}
        if promoted:
            mails_by_address = collections.defaultdict(list)
            for row in (rows or ()):
                if isinstance(row, dict) and row.get("address") in screen_addresses:
                    mails_by_address[row["address"]].append(row)
            rows_by_address = collections.defaultdict(list)
            for group in held["screen"]["groups"]:
                for row in group["rows"]:
                    rows_by_address[row["address"]].append(row)
            protected_ids = held.setdefault("protected_ids", set())
            for address, addr_rows in rows_by_address.items():
                addr_mails = mails_by_address.get(address, [])
                kind_counts = collections.Counter()
                promoted_reasons = []
                for m in addr_mails:
                    base_kind = mail.classify_kind(m)
                    m_key = m.get("id") or m.get("msg_id") or m.get("address") or ""
                    suggested = promoted.get(m_key)
                    if base_kind not in mail.KEEPING_KINDS and suggested in mail.KEEPING_KINDS:
                        kind_counts[suggested] += 1
                        promoted_reasons.append(suggested)
                        if m.get("id"):
                            protected_ids.add(m["id"])
                    else:
                        kind_counts[base_kind] += 1
                if not promoted_reasons:
                    continue
                moves_count = sum(c for k, c in kind_counts.items() if mail.is_movable_kind(k))
                kept_count = sum(kind_counts.values()) - moves_count
                content_summary = mail_first_look._content_summary(kind_counts, moves_count, kept_count)
                existing_reasons = [r["reason"] for r in addr_rows if r.get("reason")]
                known_reasons = [r for r in (existing_reasons + promoted_reasons)
                                 if r in mail_first_look.REASON_ORDER]
                best_reason = (min(known_reasons, key=mail_first_look.REASON_ORDER.index) if known_reasons
                               else (existing_reasons[0] if existing_reasons else promoted_reasons[0]))
                for row in addr_rows:
                    row["kinds"] = dict(kind_counts)
                    row["moves_count"] = moves_count
                    row["kept_count"] = kept_count
                    row["content_summary"] = content_summary
                    row["protected"] = True
                    if not (row.get("action") or "").startswith("tag:"):
                        row["reason"] = best_reason
                    defaults = [dict(d) for d in (row.get("defaults") or ())]
                    existing_not_trash = next((d for d in defaults
                                               if d.get("col") == "not" and d.get("tag") == "trash"), None)
                    if existing_not_trash is not None:
                        existing_not_trash["why"] = best_reason
                    else:
                        defaults.insert(0, {"col": "not", "tag": "trash", "why": best_reason})
                    row["defaults"] = defaults
                updates[address] = {
                    "reason": best_reason,
                    "kinds": dict(kind_counts),
                    "moves_count": moves_count,
                    "kept_count": kept_count,
                    "content_summary": content_summary,
                    "protected": True,
                    "consent_required": True,
                    "suggested_tags": [["not", "trash"]],
                }
        self._apply_rl_findings(held, updates, screen_addresses)
        held["protections"] = updates
        payload = {"type": "first_look_protections", "look": held["id"], "protections": updates}
        if any(v.get("consent_required") for v in updates.values()):
            payload["consent_required"] = True
        self.send_from_thread(payload)

    @staticmethod
    def _activate_graduated_tag(held, address, col, tag, rows_by_addr, existing_tags):
        """Applies a graduated (>= 3 accepts) learned tag directly without re-prompting for consent."""
        tags = list(existing_tags.get(address, []))
        if (col, tag, "on") not in tags:
            tags = [t for t in tags if not (t[0] == col and t[1] == tag)]
            tags.append((col, tag, "on"))
        existing_tags[address] = tags
        held.setdefault("tag_drafts", {})[address] = tags
        name = ""
        for row in rows_by_addr.get(address, ()):
            name = row.get("sender") or name
            row["tags"] = [list(t) for t in tags]
            if row.get("action"):
                act = Friday._tag_action(row["action"])
                if mail_tags.blocked(tags, act):
                    row["ticked"] = False
                elif mail_tags.wanted(tags, act):
                    row["ticked"] = True
        if not kb_store.read_only():
            kb_store.set_sender_tags(address, name, tags)

    def _apply_rl_findings(self, held, updates, screen_addresses):
        """Applies consent graduation (>=3 accepts), suppression (>=3 rejects), or pending consent prompts."""
        if not screen_addresses:
            return
        feedback_by_addr = kb_store.kind_feedback_by_address(screen_addresses)
        existing_tags = self._sender_tags_now(held)
        friday_keys = [t["key"] for t in kb_store.list_friday_tags()]
        defaults_by_addr = {}
        actions_by_addr = {}
        rows_by_addr = {}
        for group in held["screen"]["groups"]:
            for row in group["rows"]:
                addr = row.get("address") or ""
                rows_by_addr.setdefault(addr, []).append(row)
                if row.get("action") in ("trash", "archive"):
                    actions_by_addr.setdefault(addr, row["action"])
                for d in row.get("defaults") or ():
                    defaults_by_addr.setdefault(addr, set()).add((d["col"], d["tag"]))
        suggestions = held.setdefault("suggestions", {})

        # Handle promoted protections from Gemma respecting graduated/suppressed consent states on 'other'
        for addr, entry in list(updates.items()):
            other_state = feedback_by_addr.get((addr, "other"), {}).get("state", "ask")
            if other_state == "suppressed":
                entry["suggested_tags"] = []
                entry["consent_required"] = False
            elif other_state == "graduated":
                entry["suggested_tags"] = []
                entry["consent_required"] = False
                have = {t for _c, t, _s in existing_tags.get(addr, [])}
                if "trash" not in have:
                    self._activate_graduated_tag(held, addr, "not", "trash", rows_by_addr, existing_tags)
                    entry.setdefault("applied_tags", []).append(["not", "trash", "on"])

        for (addr, kind), info in sorted(feedback_by_addr.items()):
            if addr not in screen_addresses:
                continue
            score, state = info["score"], info["state"]
            if state == "suppressed":
                continue
            pair = None
            if kind.startswith("ftag:"):
                if state == "graduated":
                    pair = ("do", kind)
                elif score != 0:
                    pair = ("do", kind) if score > 0 else ("not", kind)
            elif state == "graduated" and kind == "other":
                pair = ("not", "trash")
            elif state == "graduated" and kind == "offer" and actions_by_addr.get(addr) in ("trash", "archive"):
                pair = ("do", actions_by_addr[addr])
            elif score < 0:
                pair = ("not", "trash")
            elif score > 0 and actions_by_addr.get(addr) in ("trash", "archive"):
                pair = ("do", actions_by_addr[addr])
            if pair is None:
                continue
            col, tag = pair
            have = {t for _c, t, _s in existing_tags.get(addr, [])}
            if tag in have:
                continue
            if not mail_tags.clean([(col, tag, "on")], held["tags"], friday_tags=friday_keys):
                continue
            if state == "graduated":
                self._activate_graduated_tag(held, addr, col, tag, rows_by_addr, existing_tags)
                entry = updates.setdefault(addr, {"consent_required": False, "suggested_tags": []})
                entry.setdefault("applied_tags", []).append([col, tag, "on"])
                continue
            if (col, tag) in defaults_by_addr.get(addr, set()):
                continue
            current = suggestions.setdefault(addr, [])
            if [col, tag] not in current and not (col == "do" and ["not", tag] in current):
                current.append([col, tag])
            entry = updates.setdefault(addr, {"consent_required": True, "suggested_tags": []})
            entry["consent_required"] = True
            stags = entry.setdefault("suggested_tags", [])
            if [col, tag] not in stags:
                stags.append([col, tag])

        for addr, entry in updates.items():
            for col, tag in entry.get("suggested_tags") or ():
                have = {t for _c, t, _s in existing_tags.get(addr, [])}
                if tag in have:
                    continue
                current = suggestions.setdefault(addr, [])
                if [col, tag] not in current and not (col == "do" and ["not", tag] in current):
                    current.append([col, tag])

    def _first_look_suggest(self, held, rows):
        """Asks the local model for tag suggestions on the held look (worker thread), then sends them. Nothing is saved
        or ticked. A newer look discards these results."""
        try:
            raw = mail_tag_suggest.suggest(self._suggest_senders(held, rows),
                                           should_stop=lambda: self.quitting.is_set() or self.first_look is not held)
            kept = self._kept_suggestions(held, raw)
        except Exception as error:   # the type only: an error text can hold a sender or a subject
            log.error("Tag suggestions failed: %s", type(error).__name__)
            kept = {}
        if self.first_look is not held:
            return
        held["suggestions"] = kept
        self.send_from_thread({"type": "first_look_suggestions", "look": held["id"],
                               "suggestions": {a: [list(p) for p in ps] for a, ps in kept.items()}})

    @staticmethod
    def _suggest_senders(held, rows):
        """The senders on the held screen, for the model: address, name, mail count, what you did, and the subjects."""
        did = {}
        for group in held["screen"]["groups"]:
            for row in group["rows"]:
                action = row.get("action") or ""
                did.setdefault(row["address"], "label" if action.startswith("tag:") else (action or "none"))
        senders = {}
        for row in rows:
            address = row.get("address") or ""
            if not address or address not in did:
                continue
            s = senders.setdefault(address, {"address": address, "name": row.get("sender") or "", "count": 0,
                                             "did": did[address], "subjects": []})
            s["count"] += 1
            if row.get("subject"):
                s["subjects"].append(row["subject"])
        return list(senders.values())

    def _kept_suggestions(self, held, raw):
        """The suggestions that are offered: not a tag the sender already has in any state (refused ones included),
        not a default that is already shown, and never a "do" next to a "not" for the same action (not wins)."""
        tags = self._sender_tags_now(held)
        defaults = {}
        for group in held["screen"]["groups"]:
            for row in group["rows"]:
                for d in row.get("defaults") or []:
                    defaults.setdefault(row["address"], set()).add((d["col"], d["tag"]))
        out = {}
        for address, pairs in raw.items():
            have = {tag for _col, tag, _state in tags.get(address, [])}
            known = defaults.get(address, set())
            keep = []
            for col, tag in pairs:
                if tag in have or (col, tag) in known or (col, tag) in keep:
                    continue
                if not mail_tags.clean([(col, tag, "on")], held["tags"]):
                    continue
                keep.append((col, tag))
            nots = {tag for col, tag in keep if col == "not"}
            keep = [(col, tag) for col, tag in keep if not (col == "do" and tag in nots)]
            if keep:
                out[address] = [[col, tag] for col, tag in keep]
        return out

    async def _say_first_look(self, text):
        """Queues the spoken line. Not a background task: no toast, and announce_loop does not store it."""
        self.announcements.append((FIRST_LOOK_NAME, text, True, text, None, None))

    def first_look_message(self):
        """The held look for the HUD: the screen without any Gmail id."""
        held = self.first_look
        groups = []
        for group in held["screen"]["groups"]:
            rows_out = []
            for row in group["rows"]:
                row_out = {k: v for k, v in row.items() if k != "ids"}
                row_out.setdefault("kinds", {})
                row_out.setdefault("moves_count", 0)
                row_out.setdefault("kept_count", 0)
                row_out.setdefault("content_summary", "")
                rows_out.append(row_out)
            groups.append({"key": group["key"], "rows": rows_out})
        screen = {k: v for k, v in held["screen"].items() if k != "groups"}
        screen["groups"] = groups
        labels = [{"id": label_id, "name": name} for label_id, name in held["tags"].items()]
        kb_store.ensure_default_friday_tags()
        friday_tags = kb_store.list_friday_tags()
        suggestions = {a: [list(p) for p in ps] for a, ps in (held.get("suggestions") or {}).items()}
        protections = {a: dict(p) for a, p in (held.get("protections") or {}).items()}
        return {"type": "first_look", "state": "ready", "look": held["id"], "screen": screen, "labels": labels,
                "friday_tags": friday_tags, "suggestions": suggestions, "protections": protections,
                "can_change": google_auth.can_change_mail(), "capped": held["capped"], "missed": held["missed"]}

    @staticmethod
    def _first_look_result(message, undo=False):
        result = Friday._mail_result(message, undo=undo)
        result["first_look"] = True          # the HUD shows it in the first-look panel
        return result

    @staticmethod
    def _ticked(msg):
        raw = msg.get("ticked")
        return {key for key in raw if isinstance(key, str)} if isinstance(raw, list) else set()

    @staticmethod
    def _set_ticks(held, ticked):
        """The held screen's ticks for the rows that have an action. Nothing else is changed."""
        for group in held["screen"]["groups"]:
            for row in group["rows"]:
                if row["action"]:
                    row["ticked"] = row["key"] in ticked

    def _take_ticks(self, msg):
        """The HUD's tick state for the held look (a tick changed). Another look's id is ignored; nothing is saved."""
        held = self.first_look
        if held is not None and msg.get("look") == held["id"]:
            self._set_ticks(held, self._ticked(msg))

    @staticmethod
    def _ticked_now(held):
        """The keys ticked on the held screen now, saved or not (the voice commands use these)."""
        return {row["key"] for group in held["screen"]["groups"] for row in group["rows"]
                if row["action"] and row.get("ticked")}

    @staticmethod
    def _tag_action(action):
        """The row's action as a sender tag: tag:<id> is label:<id>; trash and archive stay."""
        return "label:" + action[len("tag:"):] if action.startswith("tag:") else action

    @staticmethod
    def _tag_kind_reward(col, tag, state):
        """Returns (kind, delta, accepted) for a move-related or ftag:<key> sender tag, or None."""
        if tag in ("trash", "archive"):
            if col == "do" and state == "on":
                return ("offer", 2.0, True)
            if col == "do" and state == "refused":
                return ("other", -2.0, False)
            if col == "not" and state == "on":
                return ("other", -2.0, True)
            if col == "not" and state in ("refused", "off"):
                return ("other", 0.0, False)
            return None
        parsed = mail_tags.parse_tag(tag)
        if parsed and parsed[0] == "ftag":
            ftag_kind = f"ftag:{parsed[1]}"
            if col == "do" and state == "on":
                return (ftag_kind, 2.0, True)
            if (col == "not" and state == "on") or state == "refused":
                return (ftag_kind, -2.0, False)
        return None

    @staticmethod
    def _record_tag_feedback(held, address, tags, prev_tags=()):
        """Records RL kind feedback + consent outcome without double-counting identical rewards on one look."""
        recorded = held.setdefault("kind_feedback_done", set())
        for col, tag, state in tags:
            if (col, tag, state) in prev_tags:
                continue
            reward = Friday._tag_kind_reward(col, tag, state)
            if reward is not None:
                fb_kind, delta, accepted = reward
                key = (address, fb_kind, delta, accepted)
                if key not in recorded:
                    if kb_store.record_kind_feedback_by_address(address, fb_kind, delta, accepted=accepted) is not False:
                        recorded.add(key)

    @staticmethod
    def _hold_tags(held, msg):
        """A first_look_tags message: cleans the tags of one address on the held screen and holds them as a draft.
        Nothing is saved. Returns the reply, or None when the address is not on the screen."""
        address = msg.get("address")
        rows = [row for group in held["screen"]["groups"] for row in group["rows"] if row["address"] == address]
        raw = msg.get("tags")
        if not isinstance(address, str) or not rows or not isinstance(raw, list):
            return None
        prev_tags = {tuple(t) for t in (rows[0].get("tags") or ())}
        given = [tuple(t) for t in raw if isinstance(t, (list, tuple)) and len(t) == 3
                 and all(isinstance(x, str) for x in t)]
        friday_keys = [t["key"] for t in kb_store.list_friday_tags()]
        tags = mail_tags.clean(given, held["tags"], friday_tags=friday_keys)
        held.setdefault("tag_drafts", {})[address] = tags
        now = {tag for _col, tag, _state in tags}      # a suggestion is dropped once its tag is accepted or refused
        if held.get("suggestions", {}).get(address):
            held["suggestions"][address] = [p for p in held["suggestions"][address] if p[1] not in now]
            if not held["suggestions"][address]:
                del held["suggestions"][address]
        ticked = {}
        for row in rows:
            row["tags"] = [list(t) for t in tags]
            if not row["action"]:
                continue
            action = Friday._tag_action(row["action"])
            if mail_tags.blocked(tags, action):
                row["ticked"] = False
            elif mail_tags.wanted(tags, action):
                row["ticked"] = True
            ticked[row["key"]] = bool(row["ticked"])
        if not kb_store.read_only():
            Friday._record_tag_feedback(held, address, tags, prev_tags=prev_tags)
        return {"type": "first_look_tags", "address": address, "tags": [list(t) for t in tags], "ticked": ticked}

    @staticmethod
    def _blocked_keys(held):
        """The keys of the held rows whose action "Not to do" holds (drafts included): never saved as confirmed."""
        return {row["key"] for group in held["screen"]["groups"] for row in group["rows"] if row["action"]
                and mail_tags.blocked(row.get("tags") or [], Friday._tag_action(row["action"]))}

    @staticmethod
    def _sender_tags_now(held):
        """kb_store.sender_tags() with this look's drafts over it (the pick reads these)."""
        tags = kb_store.sender_tags()
        for address, draft in held.get("tag_drafts", {}).items():
            tags[address] = list(draft)
        return tags

    def _first_look_save(self, held, ticked):
        """The Save button and "save my mail choices": the drafts of the tags are saved first, then the ticks are kept
        as the choices (a blocked row is never saved as confirmed). Worker thread."""
        names = {row["address"]: row["sender"] for group in held["screen"]["groups"] for row in group["rows"]}
        drafts = dict(held.get("tag_drafts", {}))
        for address, draft in drafts.items():
            kb_store.set_sender_tags(address, names.get(address, ""), list(draft))
        held["tag_drafts"] = {}
        ticked = set(ticked) - self._blocked_keys(held)
        items = mail_first_look.choice_items(held["screen"], ticked)
        kb_store.save_choices(items)
        for address, draft in drafts.items():
            self._record_tag_feedback(held, address, draft)
        recorded = held.setdefault("kind_feedback_done", set())
        for item in items:
            if item.get("action") not in ("trash", "archive"):
                continue
            addr = item["address"]
            if item.get("status") == "confirmed":
                fb_kind, delta, accepted = "offer", 2.0, True
            elif item.get("status") == "refused":
                fb_kind, delta, accepted = "other", -2.0, None
                if kb_store.kind_scores_by_address([addr]).get((addr.lower(), "offer")) is not None:
                    rkey = (addr, "offer", 0.0, False)
                    if rkey not in recorded:
                        kb_store.record_kind_feedback_by_address(addr, "offer", 0.0, accepted=False)
                        recorded.add(rkey)
            else:
                continue
            key = (addr, fb_kind, delta, accepted)
            if key not in recorded:
                if kb_store.record_kind_feedback_by_address(addr, fb_kind, delta, accepted=accepted) is not False:
                    recorded.add(key)
        mail_first_look.answered()
        self._set_ticks(held, ticked)

    async def _first_look_collect(self, job, *args):
        """One first-look job for a voice turn: in a worker thread, under the mail job lock. Returns its messages for
        the caller to send, or None when another mail job is running."""
        if not self.mail_job_lock.acquire(blocking=False):
            return None
        out = []

        def work():
            try:
                job(out.append, *args)
            except mail_first_look.Stopped:
                out.append(self._first_look_result("Stopped."))
            except Exception as error:
                log.error("First look action failed: %s", type(error).__name__)   # the type only
                text = str(error) if isinstance(error, google_auth.GoogleError) else "I couldn't do that on Google."
                out.append(self._first_look_result(text))
        try:
            await asyncio.to_thread(work)
        finally:
            self.mail_job_lock.release()
        return out

    async def _mail_voice(self, name, hindi):
        """(spoken reply, question or None) for a voice command (mail_voice.py). Personal computer only. A move and the
        cleanup switch open a yes or no and change nothing before it; save and off act at once."""
        if not settings.is_personal():
            return settings.off_text("Google"), None
        if name == "cleanup_off":
            await asyncio.to_thread(settings.save_mail_rules, False)
            await self.send(self.settings_message())
            return VOICE_MAIL_OFF[hindi], None
        if name == "cleanup_on":
            if not google_auth.can_change_mail():
                return google_auth.CHANGE_TEXT, None
            if settings.mail_rules():
                return VOICE_MAIL_ALREADY_ON[hindi], None
            text = ("मेल क्लीनअप चालू करूँ? तब Friday आपके नियमों से मेल खुद हटा या आर्काइव कर सकती है। हाँ या नहीं?" if hindi
                    else "Turn on mail cleanup? Friday may then move mail by your rules, on its own. Yes or no?")
            return text, {"text": text, "kind": "mail_rules_on", "query": "", "context": "", "pending": None,
                          "hindi": hindi}
        held = self.first_look
        if held is None:
            return VOICE_LOOK_FIRST[hindi], None
        if name == "save":
            if kb_store.read_only():                 # a copy: the choices are the primary PC's to save
                return kb_commands.READ_ONLY[1 if hindi else 0], None
            await asyncio.to_thread(self._first_look_save, held, self._ticked_now(held))
            await self.send({"type": "first_look", "state": "saved", "message": VOICE_SAVED[0]})
            return VOICE_SAVED[hindi], None
        if not google_auth.can_change_mail():
            return google_auth.CHANGE_TEXT, None
        messages = await self._first_look_collect(self._first_look_pick, held, name, self._ticked_now(held))
        if messages is None:
            return BUSY_MAIL_TEXT, None
        spoken, question = None, None
        for message in messages:
            await self.send(message)
            if message.get("type") == "first_look_confirm":
                question = self._first_look_question(message, held, hindi)
            elif message.get("type") == "google_result":
                spoken = message.get("message")
        if question is None:
            return spoken or FIRST_LOOK_NOTHING, None
        return question["text"], question

    async def _undo_voice(self, scope, hindi):
        """(spoken reply, question or None) for "undo last action" / "undo today's cleanup" (mail_voice.py). The table
        opens as before (its Undo button stays). The question counts the batches that a yes would put back. Nothing
        is changed here; no question when nothing is there to put back."""
        if not settings.is_personal():
            return settings.off_text("Google"), None
        status = google_auth.status()
        if status != "connected":
            return ("Your Google sign-in has expired. Open Settings and connect Google again." if status == "expired"
                    else "Google isn't connected. Open Settings and press Connect Google."), None
        if not google_auth.can_change_mail():
            return google_auth.CHANGE_TEXT, None
        view, _, _ = await asyncio.to_thread(self._mail_open, "all")
        await self.send(view)
        batches, count = await asyncio.to_thread(mail_actions.pending_undo, scope)
        if count == 0:
            return VOICE_UNDO_NONE[hindi], None
        text = (f"{count} मेल वापस करूँ? हाँ या नहीं।" if hindi
                else f"Put back {counted(count, 'mail')}? Yes or no.")
        return text, {"text": text, "kind": "undo_voice", "query": "", "context": "", "pending": None,
                      "scope": scope, "batches": sorted(batches), "count": count, "hindi": hindi}

    async def _undo_voice_answer(self, asked, yes):
        """The yes to a spoken undo: puts back exactly the counted batches, under the mail job lock. Only yes acts."""
        hindi = bool(asked.get("hindi"))
        if not yes:
            return VOICE_NOT_CHANGED[hindi], None, None
        if not settings.is_personal():
            return settings.off_text("Google"), None, None
        if not google_auth.can_change_mail():
            return google_auth.CHANGE_TEXT, None, None
        if not self.mail_job_lock.acquire(blocking=False):
            return BUSY_MAIL_TEXT, None, None
        try:
            self.mail_stop.clear()
            text = await asyncio.to_thread(self._undo_voice_apply, asked)
        finally:
            self.mail_job_lock.release()
        await self.send(self._mail_result(text))
        return text, None, None

    def _undo_voice_apply(self, asked):
        """The undo of the counted batches (worker thread). The same wording as the Undo button."""
        hindi = bool(asked.get("hindi"))
        count, failed = mail_actions.undo(asked["scope"], should_stop=self.mail_stop.is_set,
                                          batches=set(asked["batches"]))
        self._store_private_action(private_items.undo_text(count))
        if count == 0 and failed == 0:
            text = VOICE_UNDO_NONE[hindi]
        else:
            text = f"{count} मेल वापस किए।" if hindi else f"Put back {counted(count, 'mail')}."
            if failed:
                text += f" {failed} could not be put back."
        if self.mail_stop.is_set():
            text += " Stopped."
        return text

    @staticmethod
    def _first_look_question(message, held, hindi):
        """The yes or no for a spoken move: the counts as the Confirm line gives them, and the pending Confirm's token."""
        total, senders = message["total"], len(message["senders"])
        trash = message["kind"] == "trash"
        if hindi:
            who = f"{senders} {'भेजने वाले' if senders == 1 else 'भेजने वालों'}"
            text = f"{total} मेल {who} से {'ट्रैश में डालूँ' if trash else 'आर्काइव करूँ'}? हाँ या नहीं।"
        else:
            text = (f"Move {counted(total, 'mail')} from {counted(senders, 'sender')} to Trash? Yes or no." if trash
                    else f"Archive {counted(total, 'mail')} from {counted(senders, 'sender')}? Yes or no.")
        return {"text": text, "kind": "first_look_voice", "query": "", "context": "", "pending": None,
                "look": held["id"], "token": message["token"], "hindi": hindi}

    async def _first_look_voice_answer(self, asked, yes):
        """The yes or no to a spoken move. Only yes acts, and only when the look and the pending Confirm still are the
        ones the question named. The Confirm is used once: a screen Confirm that ran first leaves nothing for a yes."""
        hindi = bool(asked.get("hindi"))
        pending, held = self.first_look_confirm, self.first_look
        ours = pending is not None and pending["token"] == asked["token"]
        if not yes:
            if ours:
                self.first_look_confirm = None           # a no clears the pending Confirm
            return VOICE_NOT_CHANGED[hindi], None, None
        if not settings.is_personal():
            return settings.off_text("Google"), None, None
        if not google_auth.can_change_mail():
            return google_auth.CHANGE_TEXT, None, None
        if not (ours and held is not None and held["id"] == asked["look"] and pending["look"] == asked["look"]):
            return STALE_TEXT, None, None
        self.first_look_confirm = None                    # one use
        messages = await self._first_look_collect(self._first_look_apply, pending)
        if messages is None:
            self.first_look_confirm = pending             # busy: the Confirm waits, as it did
            return BUSY_MAIL_TEXT, None, None
        spoken = None
        for message in messages:
            await self.send(message)
            if message.get("type") == "google_result":
                spoken = message.get("message")
        return spoken or "No mail was changed.", None, None

    async def _mail_rules_voice_answer(self, asked, yes):
        """The yes to "turn on mail cleanup?": a fresh Windows Hello check now (an earlier unlock does not count). Only
        a verified check turns the switch on; any other answer leaves it off."""
        hindi = bool(asked.get("hindi"))
        if not yes:
            return VOICE_MAIL_STAYS_OFF[hindi], None, None
        if not settings.is_personal():
            return settings.off_text("Google"), None, None
        if not google_auth.can_change_mail():
            return google_auth.CHANGE_TEXT, None, None
        verdict = await asyncio.to_thread(winhello.verify, VOICE_HELLO)
        if verdict == winhello.VERIFIED:
            await asyncio.to_thread(settings.save_mail_rules, True)
            await self.send(self.settings_message())
            return VOICE_MAIL_ON[hindi], None, None
        if verdict == winhello.UNAVAILABLE:
            return VOICE_HELLO_NO[hindi], None, None
        return VOICE_MAIL_STAYS_OFF[hindi], None, None

    async def first_look_hud(self, msg):
        """The first look's messages from the HUD. Each one must name the held look's id, else it is stale."""
        kind = msg.get("type")
        if not settings.is_personal():           # refused with the Google sentence; nothing is read or changed
            await self.send(self._first_look_result(settings.off_text("Google")))
            return
        if kind == "first_look_ticks":           # a tick changed on the panel: kept for the voice commands, nothing else
            self._take_ticks(msg)
            return
        if kind == "first_look_run":
            if self.first_look is not None:
                await self.send(self.first_look_message())
            thread = self.start_first_look()          # while reading, a second request does nothing new
            if thread is None and self.first_look is None and self.first_look_lock.locked():
                await self.send({"type": "first_look", "state": "reading"})
            return
        held = self.first_look
        if held is None or (kind != "first_look_confirm_yes" and msg.get("look") != held["id"]):
            await self.send(self._first_look_result(STALE_TEXT))
            return
        if kind == "first_look_tags":           # a tag changed on the screen: held as a draft, nothing saved
            reply = self._hold_tags(held, msg)
            if reply is not None:
                await self.send(reply)
            return
        if kind == "first_look_save":
            if kb_store.read_only():                 # a copy: nothing is saved here
                await self.send(self._first_look_result(kb_commands.READ_ONLY_TEXT))
                return
            await asyncio.to_thread(self._first_look_save, held, self._ticked(msg))
            await self.send({"type": "first_look", "state": "saved", "message": "Saved your choices."})
        elif kind == "first_look_dismiss":
            await asyncio.to_thread(mail_first_look.answered)
            self.first_look = None
            self.first_look_confirm = None
            await self.send({"type": "first_look", "state": "closed"})
        elif kind == "first_look_act":
            button = msg.get("kind")
            if button not in FIRST_LOOK_BUTTONS:
                return
            if not google_auth.can_change_mail():
                await self.send(self._first_look_result(google_auth.CHANGE_TEXT))
                return
            await self._first_look_job(self._first_look_pick, held, button, self._ticked(msg))
        elif kind == "first_look_confirm_yes":
            pending = self.first_look_confirm
            if not google_auth.can_change_mail():
                await self.send(self._first_look_result(google_auth.CHANGE_TEXT))
                return
            if pending is None or msg.get("token") != pending["token"] or pending["look"] != held["id"]:
                await self.send(self._first_look_result(STALE_TEXT))
                return
            self.first_look_confirm = None           # one use
            await self._first_look_job(self._first_look_apply, pending)

    async def _first_look_job(self, job, *args):
        """Runs one first-look job in a worker thread, under the mail job lock. Its messages go out as they happen."""
        if not self.mail_job_lock.acquire(blocking=False):
            await self.send(self._first_look_result(BUSY_MAIL_TEXT))
            return
        loop = asyncio.get_running_loop()

        def emit(message):
            asyncio.run_coroutine_threadsafe(self.send(message), loop).result(timeout=60)

        def work():
            try:
                job(emit, *args)
            except mail_first_look.Stopped:
                emit(self._first_look_result("Stopped."))
            except Exception as error:
                log.error("First look action failed: %s", type(error).__name__)   # the type only
                text = str(error) if isinstance(error, google_auth.GoogleError) else "I couldn't do that on Google."
                emit(self._first_look_result(text))
        try:
            await asyncio.to_thread(work)     # mail_stop is not cleared here: a mail job owns it
        finally:
            self.mail_job_lock.release()

    def _first_look_pick(self, emit, held, button, ticked):
        """Re-reads the ticked mails of one button and holds them for the Confirm. Reads only."""
        rows = mail_first_look.picked(held["screen"], button, ticked)
        tags_now = self._sender_tags_now(held)
        groups = mail_first_look.fresh_mails(rows, button, held["replied"], lambda: self.quitting.is_set(),
                                             tags=tags_now) if rows else []
        protected_ids = held.get("protected_ids") or set()
        if groups and button == "trash" and protected_ids:
            filtered_groups = []
            for action, label, mails in groups:
                kept_mails = [
                    m for m in mails
                    if m.get("id") not in protected_ids
                    or mail_tags.overridden(tags_now.get(m.get("address") or "", []))
                ]
                if kept_mails:
                    filtered_groups.append((action, label, kept_mails))
            groups = filtered_groups
        if not groups:
            emit(self._first_look_result(FIRST_LOOK_NOTHING))
            return
        token = secrets.token_hex(8)
        self.first_look_confirm = {"token": token, "look": held["id"], "kind": button, "batches": groups}
        emit({"type": "first_look_confirm", "token": token, "kind": button,
              "total": sum(len(mails) for _, _, mails in groups),
              "ticked_rows": len(rows),
              "scope": "all ticked rows",
              "senders": self._first_look_senders(groups, held["tags"])})

    @staticmethod
    def _first_look_senders(groups, tags):
        """[{"sender", "count"}, ...] per sender (and per tag for the tag button), biggest first. Names only."""
        counts = {}
        for _action, label, mails in groups:
            for mail_row in mails:
                key = (mail_row["address"], mail_row["sender"], label)
                counts[key] = counts.get(key, 0) + 1
        out = []
        for (address, sender, label), count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0])):
            entry = {"sender": sender, "count": count}
            if label is not None:
                entry["tag"] = tags.get(label, "")
            out.append(entry)
        return out

    def _first_look_apply(self, emit, pending):
        """The Confirm: one batch for all the groups, the same path as the mail table's actions. Honours mail_stop."""
        batch = mail_actions.new_batch()
        kinds = {}                                  # (action, label) -> how many were changed, for one line each
        total = sum(len(mails) for _, _, mails in pending["batches"])
        done_total = failed_total = processed = 0
        stopped = False
        for action, label, mails in pending["batches"]:
            if self.mail_stop.is_set():
                stopped = True
                break
            done, failed = mail_actions.apply(action, mails, batch, label=label)
            kinds[(action, label)] = kinds.get((action, label), 0) + len(done)
            done_total += len(done)
            failed_total += len(failed)
            processed += len(mails)
            emit({"type": "google_progress", "done": processed, "total": total, "first_look": True})
        for (action, label), count in kinds.items():
            self._store_private_action(private_items.action_text(private_items.what_for(action, label), count))
        if done_total == 0:
            text = "No mail was changed."
        else:
            text = {"trash": f"Moved {counted(done_total, 'mail')} to Trash.",
                    "archive": f"Archived {counted(done_total, 'mail')}.",
                    "tag": f"Tagged {counted(done_total, 'mail')}."}[pending["kind"]]
        if failed_total:
            text += f" {failed_total} could not be changed."
        if stopped:
            text += " Stopped."
        emit(self._first_look_result(text, undo=done_total > 0))

    # ----- the mail table: list, act on ticked rows, "all in this filter", undo ---------------------
    def google_status_message(self):
        """The Settings state of Google, and whether Friday may change mail (a sign-in from before that is read-only)."""
        state = google_auth.status()
        can_change = google_auth.can_change_mail()
        message = {"type": "google", "state": state, "can_change": can_change,
                   "can_calendar": google_auth.can_write_calendar()}
        if not settings.is_personal():
            message["message"] = settings.off_text("Google")
        if state == "connected" and not can_change:
            message["message"] = "Read only. Press Connect Google to allow changing mail."
        return message

    async def mail_counts_message(self):
        """Inbox counts per category for the new HUD's mail tile. Only numbers leave this method."""
        if not settings.is_personal() or google_auth.status() != "connected":
            return {"type": "mail_counts", "state": "off", "counts": []}
        try:
            rows = await asyncio.to_thread(mail.counts)
        except Exception as error:
            log.warning("Mail counts failed: %s", type(error).__name__)   # the type only
            return {"type": "mail_counts", "state": "error", "counts": []}
        return {"type": "mail_counts", "state": "ok", "counts": rows}

    async def _send_mail_counts(self, ws):
        await ws.send_json(await self.mail_counts_message())

    @staticmethod
    def _memory_read():
        """The panel's rows, read in a worker thread. While the gate is closed no private row is returned, only the
        count. If the gate closes during the read, the private rows read while it was open are dropped here."""
        include = private_items.GATE.unlocked()
        facts, hidden = kb_store.panel_facts(include_private=include)
        if include and not private_items.GATE.unlocked():
            kept = [f for f in facts if not f.private]
            facts, hidden = kept, len(facts) - len(kept)
        items = []
        for fact in facts:
            if fact.source_kind == "said":
                source = "You said"
            elif fact.source_kind == "web":
                names = kb_store.site_names(kb_store.source_ref(fact.id).split("\n"))
                source = f"Web: {names}" if names else "Web"
            else:
                source = str(fact.source_kind or "Unknown").capitalize()
            items.append({"text": fact.note, "source": source,
                          "date": datetime.fromtimestamp(fact.created_at).strftime("%Y-%m-%d")})
        return items, hidden

    async def memory_message(self):
        """The memory panel's list: current facts, newest first. Only the text, the source and the date leave this
        method, and nothing is logged. A database that cannot be read gives state "error", not an exception."""
        try:
            items, hidden = await asyncio.to_thread(self._memory_read)
        except Exception as error:
            log.warning("Memory list failed: %s", type(error).__name__)     # the type only
            return {"type": "memory", "state": "error", "items": [], "locked": 0}
        return {"type": "memory", "state": "ok", "items": items, "locked": hidden}

    async def _send_memory(self, ws):
        """Answers one page's memory_list. Only that page gets the list."""
        await ws.send_json(await self.memory_message())

    async def image_notes_message(self, ws, msg):
        """A picture from the new HUD: notes by the local model, sent back to that page only. Not logged, not kept."""
        if not settings.is_personal():
            await ws.send_json({"type": "note_result", "error": settings.off_text("Notes")})
            return
        try:
            note = await asyncio.to_thread(image_notes.make, msg.get("image"), str(msg.get("ask") or ""),
                                           settings.local_model())
        except image_notes.NotesError as error:
            await ws.send_json({"type": "note_result", "error": str(error)})
            return
        except Exception as error:
            log.error("Image notes failed: %s", type(error).__name__)   # the type only: a text can hold the notes
            await ws.send_json({"type": "note_result", "error": "I couldn't make notes from that picture."})
            return
        await ws.send_json({"type": "note_result", "title": note["title"], "text": note["text"]})

    async def notes_search_message(self, ws, msg):
        found = []
        if settings.is_personal():
            found = await asyncio.to_thread(image_notes.search, str(msg.get("query") or ""))
        await ws.send_json({"type": "notes_found", "query": str(msg.get("query") or ""), "notes": found})

    def _focus_show(self, mails, current=None, gone=None):
        """The mails on the screen, for a follow-up about them (mail_followup.py). Kept MAIL_FOCUS_SECONDS from now.
        gone holds the ids removed from the screen since (kept when the same list is shown again)."""
        self.mail_focus = {"mails": list(mails), "current": current, "at": time.monotonic(), "gone": set(gone or ())}

    def _focus_gone(self, ids):
        """The mails just removed by a change (trash, archive, skip): they leave the list the follow-ups use."""
        if self.mail_focus is not None:
            self.mail_focus["gone"].update(ids)

    @staticmethod
    def _live(focus):
        """The mails on the screen that are still there (not removed by a change)."""
        return [row for row in focus["mails"] if row.get("id") not in focus["gone"]]

    def _fresh_focus(self):
        """The mail on the screen when it is still fresh, else None."""
        focus = self.mail_focus
        if focus is None or time.monotonic() - focus["at"] >= MAIL_FOCUS_SECONDS:
            return None
        return focus

    def _mail_open(self, filter, query="", token=None):
        """One page for the table, kept as the current view (in memory; keys are never Gmail ids).
        Returns (view, mails, more). Runs in a worker thread."""
        result = mail.page(filter, query, token)
        mails = result["mails"]
        if filter == "linkedin":
            mails = [m for m in mails if m["linkedin"]]
        names = {"promotions": "Promotions", "social": "Social"}
        keyed, rows = {}, []
        for item in mails:
            key = secrets.token_hex(4)
            keyed[key] = item
            rows.append({"key": key, "left": item["sender"], "main": item["subject"],
                         "sub": names.get(item["category"], ""), "unread": item["unread"],
                         "linkedin": item["linkedin"], "keep": bool(item["starred"] or item["important"]),
                         "at": item["received"]})
        view_id = secrets.token_hex(6)
        self.mail_view = {"id": view_id, "filter": filter, "query": query, "next": result["next"], "rows": keyed}
        self._focus_show(mails)                  # the mails on the screen, for "read the second one" (v0.2.63)
        more = bool(result["next"])
        view = {"type": "google_view", "kind": "mail", "view": view_id, "title": MAIL_TITLES.get(filter, "Mail"),
                "filter": filter, "query": query, "rows": rows, "more": more,
                "can_change": google_auth.can_change_mail(), "can_calendar": google_auth.can_write_calendar()}
        mark_checked("mail")
        return view, mails, more

    @staticmethod
    def _mail_result(message, undo=False, removed=None, changed=None):
        return {"type": "google_result", "message": message, "undo": undo, "removed": removed or [],
                "changed": changed or {}, "finished": True}

    @staticmethod
    def _change_message(action, done, failed):
        if done == 0:
            text = "No mail was changed."
        else:
            text = {"trash": f"Moved {counted(done, 'mail')} to Trash.",
                    "archive": f"Archived {counted(done, 'mail')}.",
                    "read": f"Marked {counted(done, 'mail')} read.",
                    "unread": f"Marked {counted(done, 'mail')} unread.",
                    "skip": f"Skipped {counted(done, 'mail')}."}[action]
        if failed:
            text += f" {failed} could not be changed."
        return text

    async def mail_message(self, msg):
        """A mail message from the HUD. The work runs in a thread, one job at a time, never holds up the socket,
        and does not wait for a model or for Friday's turn. Progress goes out as it happens."""
        if not settings.is_personal():           # Google is off here: refused with the sentence, nothing is read or changed
            await self.send(self._mail_result(settings.off_text("Google")))
            return
        if msg.get("type") == "google_stop":
            self.mail_stop.set()
            return
        if not self.mail_job_lock.acquire(blocking=False):
            await self.send(self._mail_result(BUSY_MAIL_TEXT))
            return
        loop = asyncio.get_running_loop()

        def emit(message):
            asyncio.run_coroutine_threadsafe(self.send(message), loop).result(timeout=60)
        try:
            self.mail_stop.clear()
            await asyncio.to_thread(self._mail_job, msg, emit)
        except Exception as error:
            log.error("Mail job failed: %s", type(error).__name__)   # the type only: a text can hold a sender
            text = str(error) if isinstance(error, google_auth.GoogleError) else "I couldn't do that on Google."
            await self.send(self._mail_result(text))
        finally:
            self.mail_job_lock.release()

    def _mail_job(self, msg, emit):
        kind = msg.get("type")
        if kind == "google_list":
            self._job_list(msg, emit)
        elif kind == "google_action":
            self._job_action(msg, emit)
        elif kind == "google_confirm_yes":
            self._job_confirm(msg, emit)
        elif kind == "google_undo":
            if not google_auth.can_change_mail():
                emit(self._mail_result(google_auth.CHANGE_TEXT))
                return

            def progress(done, total):
                emit({"type": "google_progress", "done": done, "total": total})
            scope = "today" if msg.get("scope") == "today" else "last"
            count, failed = mail_actions.undo(scope, on_progress=progress, should_stop=self.mail_stop.is_set)
            self._store_private_action(private_items.undo_text(count))
            if count == 0 and failed == 0:
                text = "Nothing to put back."
            else:
                text = f"Put back {counted(count, 'mail')}." + (f" {failed} could not be put back." if failed else "")
            if self.mail_stop.is_set():
                text += " Stopped."
            emit(self._mail_result(text))
        elif kind == "google_summary":
            _, view = daily.build(datetime.now())
            daily.mark_shown()
            mark_checked("mail")
            mark_checked("calendar")
            emit(view)

    def _job_list(self, msg, emit):
        filter_, query, token = msg.get("filter"), msg.get("query") or "", None
        if msg.get("next"):
            current = self.mail_view
            if current is None or not current.get("next"):
                emit(self._mail_result("There are no more mails."))
                return
            filter_, query, token = current["filter"], current["query"], current["next"]
        if filter_ not in mail.FILTERS or not isinstance(query, str):
            return
        if filter_ == "search" and not query.strip():
            emit(self._mail_result("Type words to search for."))
            return
        mail_habits.start_background()     # counts in the background; the table is not held up
        view, _, _ = self._mail_open(filter_, query, token)
        emit(view)

    def _job_action(self, msg, emit):
        state = self.mail_view
        if state is None or msg.get("view") != state["id"]:
            emit(self._mail_result(STALE_TEXT))
            return
        action = msg.get("action")
        if action not in ("trash", "archive", "read", "unread", "remind", "skip"):
            return
        if action not in ("remind", "skip") and not google_auth.can_change_mail():
            emit(self._mail_result(google_auth.CHANGE_TEXT))   # a read-only sign-in: nothing is attempted
            return
        keys = msg.get("keys") if isinstance(msg.get("keys"), list) else []
        if action == "remind" and len(keys) > CHANGE_LIMIT:
            emit(self._mail_result(f"Pick at most {CHANGE_LIMIT} mails for a reminder."))
            return
        if msg.get("all"):
            if action != "remind":
                self._make_confirm(state, action, emit)
            return
        mails = []
        for key in dict.fromkeys(keys):
            item = state["rows"].get(key) if isinstance(key, str) else None
            if item is None:
                emit(self._mail_result(STALE_TEXT))
                return
            mails.append(item)
        if not mails:
            emit(self._mail_result("Tick a mail first."))
            return
        if action == "remind":
            due = reminder_due(msg.get("when"))
            if due is None:
                emit(self._mail_result("Pick a time for the reminder."))
                return
            for item in mails:   # the words are the same for every mail; the sender and subject stay on screen only
                reminders.add("check a mail", due, private=f"{item['sender']}: {item['subject']}")
            self.wake_calendar()
            self._record_mail_change(f"reminder set for {datetime.fromtimestamp(due).strftime('%a %H:%M')}", mails, len(mails))
            emit(self._mail_result(f"Set {counted(len(mails), 'reminder')}."))
            return
        done, failed = mail_actions.apply(action, mails, mail_actions.new_batch())
        self._record_mail_change(private_items.what_for(action), mails, len(done))
        emit(self._change_result(action, state, mails, done, failed))

    def _change_result(self, action, state, mails, done, failed):
        done_ids = set(done)
        if action in ("trash", "archive", "skip"):
            self._focus_gone(done_ids)            # gone from the mails the follow-ups use (v0.2.63)
        keys_by_id = {item["id"]: key for key, item in state["rows"].items()}
        removed, changed = [], {}
        for item in mails:
            if item["id"] not in done_ids:
                continue
            key = keys_by_id.get(item["id"])
            if action in ("trash", "archive", "skip"):
                item["inbox"] = False
                if key:
                    removed.append(key)
                    state["rows"].pop(key, None)
            else:
                item["unread"] = action == "unread"
                if key:
                    changed[key] = {"unread": item["unread"]}
        return self._mail_result(self._change_message(action, len(done), len(failed)), undo=bool(done),
                                 removed=removed, changed=changed)

    def _make_confirm(self, state, action, emit):
        """"All in this filter": counts the mails and keeps a one-time token. Nothing is changed here."""
        if state.get("group") or state.get("explain"):   # a mail group or one explained mail: the mails on screen only
            found, capped = [item["id"] for item in state["rows"].values()], False
        else:
            found, capped = mail.ids(state["filter"], state["query"], CONFIRM_CAP)
        token = secrets.token_urlsafe(16)
        self.mail_confirm = {"token": token, "view": state["id"], "action": action, "ids": found, "capped": capped}
        emit({"type": "google_confirm", "view": state["id"], "token": token, "action": action,
              "count": len(found), "capped": capped})

    @staticmethod
    def _fetch_many(mail_ids):
        def one(mail_id):
            try:
                return mail.fetch(mail_id)
            except google_auth.NotConnected:
                raise
            except google_auth.GoogleError:
                return None
        with ThreadPoolExecutor(max_workers=mail.WORKERS) as pool:
            return list(pool.map(one, mail_ids))

    def _job_confirm(self, msg, emit):
        if not google_auth.can_change_mail() and not (self.mail_confirm and self.mail_confirm["action"] == "skip"):
            emit(self._mail_result(google_auth.CHANGE_TEXT))
            return
        pending, state = self.mail_confirm, self.mail_view
        if (pending is None or msg.get("token") != pending["token"] or state is None
                or state["id"] != pending["view"]):
            emit(self._mail_result(STALE_TEXT))
            return
        self.mail_confirm = None                       # one use
        action, found_ids, total = pending["action"], pending["ids"], len(pending["ids"])
        replied = mail.replied_threads() if action == "trash" else set()
        tags = kb_store.sender_tags()                 # read once for this request
        batch = mail_actions.new_batch()
        done_all, failed_total, left, stopped, processed = [], 0, 0, False, 0
        for start in range(0, total, CONFIRM_CHUNK):
            if self.mail_stop.is_set():
                stopped = True
                break
            fetched = self._fetch_many(found_ids[start:start + CONFIRM_CHUNK])
            found = [m for m in fetched if m is not None]
            failed_total += len(fetched) - len(found)
            if action in ("trash", "archive"):      # the kept mail stays: "Not to do", protection, the kinds
                keep = [m for m in found if _bulk_may_move(m, action, replied, tags)]
                left += len(found) - len(keep)
            else:
                keep = found
            done, failed = mail_actions.apply(action, keep, batch)
            done_all.extend(done)
            failed_total += len(failed)
            processed = start + min(CONFIRM_CHUNK, total - start)
            emit({"type": "google_progress", "done": processed, "total": total})
        if action in ("trash", "archive", "skip"):
            self._focus_gone(done_all)            # gone from the mails the follow-ups use (v0.2.63)
        self._record_mail_change(private_items.what_for(action), [], len(done_all))
        keys_by_id = {item["id"]: key for key, item in state["rows"].items()}
        removed, changed = [], {}
        for mail_id in done_all:
            key = keys_by_id.get(mail_id)
            if action in ("trash", "archive", "skip"):
                if key:
                    removed.append(key)
                    state["rows"].pop(key, None)
            elif key:
                state["rows"][key]["unread"] = action == "unread"
                changed[key] = {"unread": action == "unread"}
        text = self._change_message(action, len(done_all), failed_total)
        if left:
            text += f" {left} left alone (starred, important, replied, bills or LinkedIn comments and requests)."
        if stopped:
            text += " Stopped."
        if pending["capped"]:
            text += " There are more. Press it again to carry on."
        emit(self._mail_result(text, undo=bool(done_all), removed=removed, changed=changed))

    async def _daily_after_greeting(self):
        """The first greeting of the day also says the daily summary: counts on the HUD and spoken. Only when Settings
        allows it, Google is connected, and today's has not been said yet. A failure is logged by type and skipped."""
        if not settings.daily_summary() or google_auth.status() != "connected" or not daily.due_today():
            return
        try:
            spoken, view = await asyncio.to_thread(daily.build, datetime.now())
            await self.send(view)
            await self.say_line("friday", spoken)
            await asyncio.to_thread(self.speak_reply, spoken)
            daily.mark_shown()
            mark_checked("mail")
            mark_checked("calendar")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.error("Daily summary failed, carrying on: %s", type(error).__name__)

    # ----- mail by group (v0.2.53): the table of one group, "next", and the spoken actions on it ----
    def _group_sorted(self, handled):
        """Today's inbox without the skipped and the handled mail, sorted into groups. Runs in a worker thread."""
        skipped = mail_actions.skipped_ids()
        mails = [item for item in mail.today()["mails"] if item["id"] not in skipped and item["id"] not in handled]
        return mail_groups.sort(mails)

    def _group_show(self, group, mails):
        """The group as the mail table (kind "mail", the same row keys). The keys are kept as the current view."""
        names = {"promotions": "Promotions", "social": "Social"}
        keyed, rows = {}, []
        for item in mails:
            key = secrets.token_hex(4)
            keyed[key] = item
            rows.append({"key": key, "left": item["sender"], "main": item["subject"],
                         "sub": names.get(item["category"], ""), "unread": item["unread"],
                         "linkedin": item["linkedin"], "keep": bool(item["starred"] or item["important"]),
                         "at": item["received"]})
        view_id = secrets.token_hex(6)
        self.mail_view = {"id": view_id, "filter": "group", "query": "", "next": None, "rows": keyed, "group": group}
        self._focus_show(mails)                  # the group's mails are on the screen (v0.2.63)
        return {"type": "google_view", "kind": "mail", "view": view_id, "title": mail_groups.TITLES[group],
                "filter": "group", "query": "", "rows": rows, "more": False,
                "can_change": google_auth.can_change_mail(), "can_calendar": google_auth.can_write_calendar()}

    def _group_open(self, group, hindi=False):
        """A group request: its table and the count spoken. Starts a new group session. Returns (reply, view)."""
        mails = self._group_sorted(set())[group]
        view = self._group_show(group, mails)
        self.mail_group = {"group": group, "view": view["view"], "hindi": hindi, "handled": set(),
                           "at": time.monotonic()}
        reply = mail_groups.shown_line(group, len(mails), hindi) if mails else mail_groups.empty_line(group, hindi)
        return reply, view

    def _group_next(self, hindi=False):
        """"next": the next group with mail left, in GROUPS order, wrapping. Returns (reply, view)."""
        session = self.mail_group
        grouped = self._group_sorted(session["handled"])
        start = mail_groups.GROUPS.index(session["group"])
        for step in range(1, len(mail_groups.GROUPS) + 1):
            group = mail_groups.GROUPS[(start + step) % len(mail_groups.GROUPS)]
            if grouped[group]:
                break
        else:
            return mail_groups.NOTHING_LEFT.strip() if not hindi else mail_groups.NOTHING_LEFT_HI.strip(), None
        mails = grouped[group]
        view = self._group_show(group, mails)
        session.update(group=group, view=view["view"], hindi=hindi)   # the session's time is kept
        reply = mail_groups.shown_line(group, len(mails), hindi) if mails else mail_groups.empty_line(group, hindi)
        return reply, view

    def _group_pick(self, text):
        """("group", name), ("group", "next") or ("action", name) when the words are a group request, else None.
        Sync and cheap: it reads no mail. "next" and the actions need a session under GROUP_SECONDS old; an action
        also needs the group's table to be the one on screen. Otherwise the words are an ordinary request."""
        session = self.mail_group
        fresh = session is not None and time.monotonic() - session["at"] < GROUP_SECONDS
        word = mail_groups.request(text)
        if word == "next":
            return ("group", "next") if fresh else None
        if word is not None:
            return ("group", word)
        name = mail_groups.action(text)
        if name is not None and fresh and self.mail_view is not None and self.mail_view.get("id") == session["view"]:
            return ("action", name)
        return None

    def _group_question(self, name, hindi=False):
        """The yes or no before a spoken action on the shown group. Returns (sentence, question or None). Nothing
        is changed here. Runs in a worker thread; the same sign-in sentences as other Google requests."""
        try:
            if not settings.is_personal():
                return settings.off_text("Google"), None
            view, session = self.mail_view, self.mail_group
            if view is None or session is None or view["id"] != session["view"]:
                return STALE_TEXT, None
            if name != "skip" and not google_auth.can_change_mail():
                return google_auth.CHANGE_TEXT, None      # skip needs no permission to change mail
            rows = list(view["rows"].values())
            if name == "archive":
                wanted = [item for item in rows if item["inbox"]]
            elif name == "read":
                wanted = [item for item in rows if item["unread"]]
            else:
                wanted = rows
            protected = 0
            if name in ("trash", "archive"):       # the same checks as "all in this filter": the kept mail stays
                replied = mail.replied_threads() if name == "trash" else set()
                tags = kb_store.sender_tags()      # read once for this request
                kept = [item for item in wanted if _bulk_may_move(item, name, replied, tags)]
                protected, wanted = len(wanted) - len(kept), kept
            if not wanted:
                return (mail_groups.NOTHING_TO_CHANGE_HI if hindi else mail_groups.NOTHING_TO_CHANGE), None
            text = mail_groups.ask_line(name, session["group"], len(wanted), protected, hindi)
            return text, {"text": text, "kind": "mail_group", "query": "", "context": "", "pending": None,
                          "action": name, "view": view["id"], "mails": wanted, "hindi": hindi}
        except Exception as error:
            return self._google_failure(error), None

    async def _group_answer(self, asked, yes):
        """The yes or no to a spoken group action. Only yes changes mail; the table is refreshed through the result.
        Returns (sentence, None, None) like the other answers. Busy when another mail job runs."""
        hindi = asked.get("hindi", False)
        if not yes:
            return mail_groups.no_line(hindi), None, None
        if not settings.is_personal():             # switched to a work computer since the question: nothing changes
            return settings.off_text("Google"), None, None
        if not self.mail_job_lock.acquire(blocking=False):
            return BUSY_MAIL_TEXT, None, None
        try:
            text, removed, changed, done = await asyncio.to_thread(self._group_apply, asked)
        finally:
            self.mail_job_lock.release()
        await self.send(self._mail_result(text, undo=bool(done), removed=removed, changed=changed))
        return text, None, None

    def _group_apply(self, asked):
        """The change for one yes. Returns (sentence, removed keys, changed rows, done ids). Worker thread."""
        try:
            name, hindi = asked["action"], asked.get("hindi", False)
            view, session = self.mail_view, self.mail_group
            if view is None or view["id"] != asked["view"]:
                return STALE_TEXT, [], {}, []
            if name != "skip" and not google_auth.can_change_mail():
                return google_auth.CHANGE_TEXT, [], {}, []
            on_screen = {item["id"] for item in view["rows"].values()}
            mails = [item for item in asked["mails"] if item["id"] in on_screen]
            done, failed = mail_actions.apply(name, mails, mail_actions.new_batch())
            done_set = set(done)
            if name in ("trash", "archive", "skip"):
                self._focus_gone(done_set)        # gone from the mails the follow-ups use (v0.2.63)
            self._record_mail_change(private_items.what_for(name), [item for item in mails if item["id"] in done_set], len(done))
            keys_by_id = {item["id"]: key for key, item in view["rows"].items()}
            removed, changed = [], {}
            for mail_id in done:
                key = keys_by_id.get(mail_id)
                if name in ("trash", "archive", "skip"):
                    if key:
                        removed.append(key)
                        view["rows"].pop(key, None)
                elif key:
                    view["rows"][key]["unread"] = False
                    changed[key] = {"unread": False}
            same_group = session is not None and session["view"] == view["id"]   # only the group on the screen counts
            if same_group:
                session["handled"].update(done)
                grouped = self._group_sorted(session["handled"])
                left = {group: len(items) for group, items in grouped.items()}
            else:
                left = {}
            if done:
                text = mail_groups.done_line(name, len(done), len(failed), hindi)
            else:
                text = mail_groups.no_line(hindi)
                if failed:
                    text += (f" {len(failed)} नहीं बदले जा सके।" if hindi else f" {len(failed)} could not be changed.")
            if same_group:
                text += mail_groups.left_line(left, hindi)
            return text, removed, changed, done
        except Exception as error:
            return self._google_failure(error), [], {}, []

    # ----- the mail on the screen: follow-ups (v0.2.63, mail_followup.py) -------------
    def _mail_followup_pick(self, text):
        """What a request about the mail on the screen means: ("explain", item), ("say", "only" | "which" | "no_more",
        count), ("ask", action, item), or None when the request is not one this can act on (the ordinary routing then).
        Sync and cheap: it reads no mail and changes nothing."""
        focus = self._fresh_focus()
        if focus is None:
            # no mail on the screen: an action that names a mail gets one fixed sentence (no model, nothing changed)
            if mail_followup.names_mail_action(text) and google_auth.status() == "connected":
                return ("say", "check_first", 0)
            return None
        asked = mail_followup.request(text)
        if asked is None:
            return None
        full, current = focus["mails"], focus["current"]
        mails = self._live(focus)                 # the mails still on the screen (removed ones are left out)
        if asked[0] == "next":
            # the mail after the current one in the full list, skipping the removed ones; the first one when none is current
            after = full if current is None else full[next((i + 1 for i, row in enumerate(full)
                                                           if row.get("id") == current.get("id")), 0):]
            candidates = [row for row in after if row.get("id") not in focus["gone"]]
            if not candidates:
                return ("say", "no_more", 0)
            return ("explain", candidates[0])
        if asked[0] == "it":                      # "it" is the current mail, removed or not
            if current is not None:
                return ("explain", current)
            if len(mails) == 1:
                return ("explain", mails[0])
            return ("say", "which", 0) if mails else None
        if not mails:
            return None
        if asked[0] == "nth":
            index = len(mails) - 1 if asked[1] < 0 else asked[1]
            if index >= len(mails):
                return ("say", "only", len(mails))
            return ("explain", mails[index])
        if asked[0] == "about":
            found = mail_followup.find(asked[1], mails)
            if len(found) == 1:
                return ("explain", mails[found[0]])
            return ("say", "which", 0) if found else None
        # an action: on the current mail (if still there), or on the only mail on the screen
        if current is not None and current.get("id") not in focus["gone"]:
            return ("ask", asked[1], current)
        return ("ask", asked[1], mails[0]) if len(mails) == 1 else None

    def _focus_question(self, item, name, hindi=False):
        """(sentence, question or None, view or None) for a spoken action on one mail on the screen: the same yes or no
        as for a group, and the same checks. When the mail is not in the table on the screen, its one-mail view is
        returned to be sent first. Nothing is changed here. Worker thread."""
        try:
            if not settings.is_personal():
                return settings.off_text("Google"), None, None
            if name != "skip" and not google_auth.can_change_mail():
                return google_auth.CHANGE_TEXT, None, None      # skip needs no permission to change mail
            view, shown = self.mail_view, None
            if view is None or item["id"] not in {row["id"] for row in view["rows"].values()}:
                shown = self._explain_show(item, "", "")         # the mail alone, as the screen for it
                view = self.mail_view
            if (name == "archive" and not item["inbox"]) or (name == "read" and not item["unread"]):
                return (mail_groups.NOTHING_TO_CHANGE_HI if hindi else mail_groups.NOTHING_TO_CHANGE), None, shown
            if name == "trash" and mail.protection(item, mail.replied_threads()):
                return mail_followup.protected(hindi), None, shown
            text = mail_followup.ask(name, item["sender"], hindi)
            return text, {"text": text, "kind": "mail_group", "query": "", "context": "", "pending": None,
                          "action": name, "view": view["id"], "mails": [item], "hindi": hindi}, shown
        except Exception as error:
            return self._google_failure(error), None, None

    # ----- one person's mail, explained (v0.2.55, mail_explain.py) -------------------
    def _explain_start(self, sender, hindi=False):
        """The picker's explain_mail. Returns (spoken, screen, view, asks). Worker thread. One sender is explained now;
        several are asked about first (no body is read until one is chosen); none gets its sentence. asks is True for
        "which one?". Google's sign-in sentences as for the other requests. A fresh mail on the screen with exactly one
        match for the name is explained first (v0.2.63), with no search."""
        try:
            if not settings.is_personal():
                line = settings.off_text("Google")
                return line, line, None, False
            focus = self._fresh_focus()
            if focus is not None:
                live = self._live(focus)
                found = mail_followup.find(sender, live)
                if len(found) == 1:
                    item = live[found[0]]
                    spoken, screen, view = self._explain_group(
                        {"mails": [item], "sender": item["sender"], "address": item.get("address")}, hindi)
                    return spoken, screen, view, False
            groups = mail_explain.find(sender)
            mark_checked("mail")
        except Exception as error:
            line = self._google_failure(error)
            return line, line, None, False
        if not groups:
            line = mail_explain.line("none", hindi)
            return line, line, None, False
        if len(groups) > 1:
            self.explain_pick = {"groups": groups, "at": time.monotonic()}
            line = mail_explain.several_line([group["sender"] for group in groups], hindi)
            return line, line, None, True
        spoken, screen, view = self._explain_group(groups[0], hindi)
        return spoken, screen, view, False

    def _explain_take(self, text):
        """The answer to an open "which one?" about mail: ("pick", group), ("cancel", None) or None. Any reply closes
        the question. Only the first three senders read out can be picked."""
        pick, self.explain_pick = self.explain_pick, None
        if pick is None or (getattr(self, "state", "") != "speaking"
                            and time.monotonic() - pick["at"] > EXPLAIN_PICK_SECONDS):
            return None
        names = [group["sender"] for group in pick["groups"][:3]]
        found = mail_explain.choice(text, names)
        if found is None:
            return None
        if found == "cancel":
            return ("cancel", None)
        return ("pick", pick["groups"][found])

    def _explain_group(self, group, hindi=False):
        """(spoken, screen, view) for one sender's newest mail: its text is read, checked for a code or a reset, and
        explained by one call to the local model. The view shows the mail; its explanation is "" for a code, a reset or
        a failure. Worker thread. Nothing is stored or logged."""
        item = group["mails"][0]
        focus = self.mail_focus
        if focus is not None and any(row.get("id") == item.get("id") for row in focus["mails"]):
            self._focus_show(focus["mails"], current=item, gone=focus["gone"])   # the list on the screen is kept
        else:
            self._focus_show([item], current=item)                                # the mail alone (v0.2.63)
        try:
            try:
                ready = intent.model_ready()
            except Exception:
                ready = False
            if not ready:
                line = mail_explain.line("unavailable", hindi)
                return line, line, None
            text, cut, checked = mail_explain.body_text(item["id"])
            if mail_explain.looks_secret(item["subject"], checked):      # the whole text, before links and the cut
                line = mail_explain.line("secret", hindi)
                return line, line, self._explain_show(item, "", text)
            answer = mail_explain.explain(item["sender"], item["subject"], text, hindi)
            if not answer:
                line = mail_explain.line("failed", hindi)
                return line, line, self._explain_show(item, "", text)
            explanation = answer + (mail_explain.line("cut", hindi) if cut else "")
            return explanation, mail_explain.line("screen", hindi), self._explain_show(item, explanation, text)
        except Exception as error:
            line = self._google_failure(error)
            return line, line, None

    def _explain_show(self, item, explanation, text):
        """The mail table with the one explained mail (the same row keys and marks), kept as the current view, and
        the explanation and the mail's text for the panel. The view is not a filter: "all in this filter" acts on it
        alone (_make_confirm)."""
        key = secrets.token_hex(4)
        view_id = secrets.token_hex(6)
        self.mail_view = {"id": view_id, "filter": "explain", "query": "", "next": None, "rows": {key: item},
                          "explain": True}
        row = {"key": key, "left": item["sender"], "main": item["subject"], "sub": "", "unread": item["unread"],
               "linkedin": item["linkedin"], "keep": bool(item["starred"] or item["important"])}
        return {"type": "google_view", "kind": "mail", "view": view_id, "title": "Mail explained",
                "filter": "explain", "query": "", "rows": [row], "more": False,
                "can_change": google_auth.can_change_mail(), "can_calendar": google_auth.can_write_calendar(),
                "explain": {"sender": item["sender"], "date": mail_explain.date_text(item["received"]),
                            "subject": item["subject"], "explanation": explanation, "text": text}}

    def _route_code(self, store_engine, ask_id, tier):
        if ask_id is not None:
            return "search_question"
        if store_engine in ("instant", "research", "task"):
            return store_engine
        if tier == 1:
            return "command"
        return {"local": "local", "chatgpt": "chatgpt"}.get(settings.engine(), "claude")

    def _engine_model(self):
        """The model that answered this turn: the Local model, the ChatGPT model or the Claude model."""
        engine = settings.engine()
        if engine == "local":
            return settings.local_model()
        return self.chatgpt.model if engine == "chatgpt" else self.model

    def _end_turn_lock(self, keep):
        """A turn is over. The caller's lock ends unless a follow-up or a listen is coming (keep), or an interrupt's
        request or listen will follow (keep_lock, which this consumes)."""
        interrupted = self.keep_lock
        self.keep_lock = False
        if not (keep or interrupted):
            self.voice_lock.end()

    def _end_stale_lock(self):
        """Safety net: a lock with Friday idle, nothing busy and no listen or follow-up pending is released.
        Returns True when it released the lock (the caller tells the HUD)."""
        listen_pending = self._listen_task is not None and not self._listen_task.done()
        if (self.voice_lock.locked and self.state == "idle" and not self.busy and self.stream is None
                and not listen_pending and not self.follow_pending and not self.interrupt_pending):
            log.info("voice lock: released (Friday is idle)")
            self.voice_lock.end()
            return True
        return False

    def _wake_must_yield(self):
        """True when the wake listener must let go of the microphone: Talk, a live listen, a request
        being handled (not while speaking, which is when barge-in is wanted), or the listener is off."""
        # if self.quitting.is_set() or not wake.ENABLED or self.muted or self.talk_requested or self.stream is not None:
        if self.quitting.is_set() or not wake.ENABLED or self.muted or self.silent_mode or self.talk_requested or self.stream is not None:
            return True
        if self.state not in ("idle", "speaking"):
            return True
        if (self.announcements or self.reminder_due) and self.state == "idle" and not self.busy:
            return True                       # a finished task or a due reminder: announce_loop gets its turn
        if self.greet_due and self.state == "idle" and not self.busy and not self.wake_checking:
            return True                       # the logon greeting is waiting for the turn: _greet gets it
        return self.busy and self.state != "speaking"

    async def _wait_until_idle(self, timeout=5.0):
        """Wait until the reply that was speaking has finished (busy False, state idle), or the timeout."""
        waited = 0.0
        while (self.busy or self.state != "idle") and waited < timeout:
            await asyncio.sleep(0.05)
            waited += 0.05

    async def _start_listening_soon(self, seed=None):
        """Start a listening round without waiting for it: the round (listen, handle, speak) runs on
        as its own task, so the wake listener keeps going. Returns once the microphone is taken,
        or the start was refused, so the wake listener never reopens the microphone meanwhile."""
        task = asyncio.create_task(self.start_listening(seed) if seed is not None else self.start_listening())
        self._listen_task = task                  # keeps a reference until the round ends

        def report_failure(done):
            if not done.cancelled() and done.exception():
                log.error("Listening failed: %s", self._safe(done.exception()))
        task.add_done_callback(report_failure)
        while not task.done() and self.stream is None:
            await asyncio.sleep(0.02)

    async def wake_loop(self):
        """Always listening for the wake name, while idle and while speaking. Continuous: utterances are
        found by the detector, so a name is never cut at a boundary. Hearing the name starts listening;
        hearing it while speaking stops the speech first (barge-in). While it runs it owns the microphone
        stream (wake.MicStream) and closes it when it must yield. A name with its request in the same breath
        hands the open stream and its queue to the round (one-breath)."""
        detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
        self._loop = asyncio.get_running_loop()
        while True:
            try:
                if self._wake_must_yield():
                    self._close_wake_mic()                 # yields: the microphone is let go
                    detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
                    await asyncio.sleep(0.3)
                    continue
                self._drop_wake_backlog()
                switch = settings.talk_interrupt()        # read once per pass
                ear = bargein.Ear(detector, self.barge,
                                  lambda: switch and self.state == "speaking" and self.false_alarms < 2,
                                  scan=self._scan_block if stop_scan_mode() != "off" else None)
                self.wake_recording = True
                try:
                    mic = self._wake_mic_ready()
                    utterance = await asyncio.to_thread(
                        # wake.listen_for_utterance, talk.SAMPLE_RATE, self._wake_must_yield, ear, mic)
                        wake.listen_for_utterance, talk.SAMPLE_RATE, self._wake_must_yield, ear, mic, lambda: self.silent_mode)
                except Exception as error:               # no microphone: keep the HUD working
                    self._close_wake_mic()
                    self.hold.clear()
                    self.barge.abort()
                    log.warning("Wake word off for now: %s", self._safe(error))
                    await asyncio.sleep(5)
                    continue
                finally:
                    self.wake_recording = False
                self.wake_checking = True                 # the logon greeting waits until this utterance is handled
                heard_idle = False
                try:
                    if self._end_stale_lock():                # Friday went idle with a lock nothing will end
                        await self.send(self.voice_lock_message())
                    if utterance is None or self._wake_must_yield():
                        self.hold.clear()                     # stopped or yielded: any barge-in is dropped
                        self.barge.abort()
                        continue                              # stopped: the next pass checks again
                    if ear.barged:
                        await self._handle_barge(utterance, self.barge.capture_gen)   # the aborts count when it was triggered
                        continue
                    # the utterance began before the reply's tail ended: it may hold the reply's own last words
                    overlapped = time.time() - len(utterance) / talk.SAMPLE_RATE < self._tail_started
                    text = await asyncio.to_thread(talk.transcribe, self.whisper, utterance, "wake")   # local Whisper, logged as a wake check
                    matched = wake.heard_wake_word(text)
                    if text and text.strip() and self.state != "speaking" and not overlapped:
                        try:
                            await asyncio.to_thread(self._note_voice, utterance)
                        except Exception as error:            # never stops the wake word
                            log.error("Voice check stopped: %s", type(error).__name__)
                    await self.send({"type": "wake_heard", "text": (text or "")[:60], "matched": matched})
                    if self.state == "speaking":
                        text = await self._heard_as_stop(text, utterance, self._spoken_now(), True, 0.0)
                        if not await self._heard_during_reply(text, utterance):
                            continue                      # ignored, or cut without a listen: the reply goes on or stops
                    else:
                        heard_idle = True
                        if not matched:
                            level = float(np.sqrt(np.mean(np.square(utterance))))
                            log.info("wake check: speech, no match (level %.3f)", level)
                            continue
                        if overlapped and wake.heard_wake_word(self.recent_spoken()):
                            log.info("wake check: the reply's own name, heard as the reply ended: ignored")
                            continue                      # Friday does not wake itself on the words it just spoke
                        if self.voice_lock.locked and not self.voice_lock.accepts(utterance, talk.SAMPLE_RATE, names_friday=True):
                            continue                      # the name from another voice, during a locked conversation
                        if not self.voice_lock.locked and self.state == "idle" and settings.voice_lock() and not overlapped:
                            self.voice_lock.start(utterance, talk.SAMPLE_RATE)   # a wake word locks to whoever said it
                        log.info("wake word heard")
                    if self.state == "idle" and not self.busy:
                        detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
                        seed = self._one_breath_seed(utterance, text) if heard_idle else None
                        if seed is not None:
                            self.wake_mic = None          # the round takes the open stream and its queue over
                            await self._start_listening_soon(seed)
                        else:
                            self._next_trigger = "wake"
                            await self._start_listening_soon()    # the round runs on; this loop keeps listening
                finally:
                    self.wake_checking = False                # a matched name has set user_spoke by now
            except asyncio.CancelledError:
                self.hold.clear()                        # a barge-in in progress must not leave the speech silent
                self.barge.abort()
                raise
            except Exception as error:                   # one bad pass must not stop the wake word
                self.hold.clear()
                self.barge.abort()
                self.wake_recording = False
                log.error("Wake loop error, carrying on: %s", self._safe(error))
                await asyncio.sleep(1)
            finally:
                self._wake_spoke_last = self.state == "speaking"   # how this pass ended, for the next pass

    async def _handle_barge(self, utterance, gen):
        """Someone talked over the reply. What they said is sorted by bargein.classify: ignored (the reply goes on),
        a stop, the name alone, a yes or no to an open question, or a request (the reply stops, then it is answered).
        Nothing heard is logged."""
        # The name or a stop phrase must be heard by small.en, the wake word's model: Gemma writes "Friday" for a
        # sound in a pause between sentences, and that cut the reply with nobody speaking.
        text = await asyncio.to_thread(talk.transcribe, self.whisper, utterance, "wake")
        if self.barge.aborts != gen:
            self.hold.clear()                             # cancelled while it was heard: dropped
            return
        if await asyncio.to_thread(self._medicine_barge, text):
            self.barge.reject()                           # a medicine answer heard over Friday (her own question too): nothing recorded, no model
            self.hold.clear()
            return
        spoken, echo = self._spoken_now(), self.barge.trigger_phase == "playing"
        text = await self._heard_as_stop(text, utterance, spoken, echo, BARGE_ECHO_SECONDS if echo else 0.0)
        # Every barge-in capture was begun while the reply was in progress (pauses included), so only a stop
        # phrase or the name acts; an unnamed request, a yes or no and a list number are ignored.
        kind = bargein.classify(text, spoken, self.asks.current() is not None, echo, self.pick_open(), in_reply=True)
        core = bargein.request_text(text, spoken, echo)   # the request alone: no reply echo, no greeting, no name
        if kind == "request":                             # the words to answer: heard again, Hindi included
            full = await asyncio.to_thread(talk.transcribe, self.whisper, utterance)
            if self.barge.aborts != gen:
                self.hold.clear()
                return
            if full:
                core = bargein.request_text(full, spoken, echo)
        echo_skip = BARGE_ECHO_SECONDS if echo else 0.0   # a capture that began while Friday played starts with its echo
        log.info("barge-in: phase %s, kind %s, %d words, %d false alarms",
                 self.barge.trigger_phase, kind, len(text.split()), self.false_alarms)   # never the words
        if kind != "stop" and self.voice_lock.locked and not self.voice_lock.accepts(
                utterance, talk.SAMPLE_RATE, names_friday=(kind == "name"), skip_head=echo_skip):
            if kind == "name":
                self._cut_reply(window=True)              # a name from another voice stops the reply; nothing is answered or locked
                return
            self.barge.reject()                           # another voice talked over the reply: ignored, reply goes on
            if self.barge.trigger_phase == "playing":
                self.false_alarms += 1                    # counted, so a TV or other people cannot replay the reply forever
            self.hold.clear()
            return
        if kind == "ignore":
            if " ".join(bargein.normalize(text)) not in bargein.NOISE:
                # heard again with the full hearing (Hindi included): a request said over the reply stops it and listens
                full = await asyncio.to_thread(talk.transcribe, self.whisper, utterance)
                if self.barge.aborts != gen:
                    self.hold.clear()
                    return
                if hearing.take_fallback() == "timeout":
                    log.info("barge-in: Gemma timed out, ignoring fallback to avoid cutting the reply")
                    self.barge.reject()
                    self.hold.clear()
                    return
                core = bargein.interruption(full or "", spoken)
                if core:
                    log.info("barge-in: a request over the reply, %d words; the reply stops and listening starts",
                             len(core.split()))   # never the words
                    await self._listen_after_barge(utterance, spoken, core)
                    return
            self.barge.reject()
            if self.barge.trigger_phase == "playing":     # two noises in a pause do not disable talk-over
                self.false_alarms += 1
            self.hold.clear()
            return
        if kind == "stop":
            pause = pause_words.is_pause(text, self._question_open())
            self._cut_reply(window=is_hold(text) or pause, pause=pause)   # a pause keeps the window (pause_words.py)
            await self.say_line("you", core)
            ask = self.asks.current()
            if ask is not None and self.asks.expire(ask["id"]) is not None:
                await self.send({"type": "web_question_end", "id": ask["id"]})
            return
        if kind == "name":
            self.keep_lock = True                         # the listen after the name keeps the caller's lock
            self._cut_reply(window=False)
            await self._wait_until_idle()
            self.keep_lock = False
            if self.state == "idle" and not self.busy:    # no voice lock starts from this capture: it was heard during the reply
                await self._start_listening_soon()
            return
        if await self._refused_yes(text, utterance):      # a yes from another voice: the reply goes on, nothing is answered
            self.hold.clear()
            return
        self._interrupt_with(self._yes_text(core))        # yes_no or request: answered once the reply has ended

    async def _heard_as_stop(self, text, utterance, spoken, echo, skip_head):
        """A talk-over during a reply whose transcript is not already a stop, but whose sound matches the saved stop
        word (stopword.py): it is heard as STOP_SOUND_TEXT, so the stop handling runs unchanged. Otherwise the text
        stays as heard."""
        if bargein.classify(text, spoken, self.asks.current() is not None, echo, self.pick_open(), in_reply=True) == "stop":
            return text
        if await asyncio.to_thread(self._stop_by_sound, utterance, skip_head):
            return STOP_SOUND_TEXT
        return text

    def _scan_block(self, block):
        """One microphone block, given by the wake loop's Ear in the microphone thread, while a reply plays (phase
        "playing"): fed to the stop-sound scan (stopword.Scanner). A due check with sound in it is handed to the loop.
        Never blocks the microphone and never raises."""
        try:
            if stop_scan_mode() == "off" or self.phase() != "playing":
                return
            if self._stop_templates is None:
                self._stop_templates = stopword.load()
            if not self._stop_templates:
                return
            with self._scan_lock:
                if self._scan is None:
                    self._scan = stopword.Scanner(self._stop_templates)
                scanner = self._scan
            if scanner.feed(block) and self._loop is not None:
                windows = scanner.windows()
                if windows:
                    self._loop.call_soon_threadsafe(self._start_stop_scan, scanner, windows)
        except Exception as error:
            log.warning("stop scan failed: %s", type(error).__name__)

    def _start_stop_scan(self, scanner, windows):
        """On the loop: starts the check of these windows, unless one is still running (this due check is skipped)."""
        if self._scan_task is not None and not self._scan_task.done():
            return
        self._scan_task = asyncio.create_task(self._run_stop_scan(scanner, windows))

    async def _run_stop_scan(self, scanner, windows):
        """The check in a worker thread, then its counts. A result that comes after its reply ended is dropped. Mode
        "on": the first match in the reply cuts it, exactly as a heard stop word does (_heard_during_reply)."""
        try:
            distance = await asyncio.to_thread(scanner.check, windows)
            if self._scan is not scanner:
                return
            scanner.note(distance, len(windows))
            if distance < stopword.MATCH_DISTANCE and stop_scan_mode() == "on" and not scanner.cut:
                scanner.cut = True
                text = STOP_SOUND_TEXT
                pause = pause_words.is_pause(text, self._question_open())
                self._cut_reply(window=is_hold(text) or pause, pause=pause)
                log.info("stop scan: stopped the reply (distance %.2f)", distance)
        except Exception as error:
            log.warning("stop scan check failed: %s", type(error).__name__)

    def _end_stop_scan(self):
        """The reply's speech has ended: its scan is detached and its counts logged (numbers only)."""
        with self._scan_lock:
            scanner, self._scan = self._scan, None
        stats = scanner.take() if scanner is not None else None
        if stats is not None:
            log.info("stop scan: windows %d, best %.2f, matches %d", stats["windows"], stats["best"], stats["matches"])

    def _stop_by_sound(self, utterance, skip_head):
        """True when the utterance sounds like the saved stop word. Runs in a worker thread. The whole utterance is
        matched; with skip_head (a barge in the playing phase, which starts with Friday's own echo) the utterance
        without that first part is matched too, and the smaller distance counts. No saved sounds: no work. Any error
        counts as no match; only its type is logged."""
        try:
            if self._stop_templates is None:
                self._stop_templates = stopword.load()
            templates = self._stop_templates
            if not templates:
                return False
            distance = stopword.nearest(utterance, templates)
            if skip_head > 0:
                audio = np.asarray(utterance)
                distance = min(distance, stopword.nearest(audio[int(skip_head * talk.SAMPLE_RATE):], templates))
            matched = distance < stopword.MATCH_DISTANCE
            log.info("stop sound: distance %.2f, match %s", distance, matched)
            return matched
        except Exception as error:
            log.warning("stop sound check failed: %s", type(error).__name__)
            return False

    async def _listen_after_barge(self, utterance, spoken, core):
        """A request talked over the reply: the reply stops and Friday listens, keeping the words already said. The round
        takes the wake listener's open microphone (and its clip) when it holds one. The caller's lock is kept, and
        interrupt_pending holds the follow-up window back until the round has started."""
        self.interrupt_pending = True
        self.keep_lock = True
        try:
            self._cut_reply(window=False)
            await self._wait_until_idle(timeout=10.0)
            self.keep_lock = False
            if self.state == "idle" and not self.busy:
                self._next_trigger = "barge"
                seed = None
                if self.wake_mic is not None:
                    mic, self.wake_mic = self.wake_mic, None
                    seed = wake.Seed(clip=utterance, mic=mic, rest="", words=len(core.split()), name_only=False,
                                     spoken=spoken)
                await self._start_listening_soon(seed)
        finally:
            self.interrupt_pending = False

    def _cut_reply(self, window=False, pause=False):
        """The reply stops now. window: the follow-up window still opens after it (a hold, or a caller's lock that goes on).
        pause: a pause word over a reply being answered or spoken: the unspoken part is kept and nothing is spoken until
        the pause resumes (pause_words.py). A reply that already ended is only stopped."""
        self.stop_speaking = True
        self.window_wanted = window
        self.hold.clear()
        if pause and self.reply_open:
            self.pause_hold = True
            self._words_at = time.monotonic()        # the silence that resumes the reply counts from these words
            self.pause_epoch += 1                    # a late result from an engine call begun before now is dropped
        if self.reply_stream is not None:
            self.reply_stream.cancel.set()           # the model request is closed: nothing more is written or spoken
        if self.state == "speaking" and self.turn is not None:   # a talk-over: the reply's record keeps its speech
            self.turn.set(cut="talk_over")
        sd.stop()

    def _interrupt_with(self, core):
        """A request over the reply: the reply stops, and the words are answered once it has ended. The caller's lock is kept."""
        self.interrupt_pending = True
        self.keep_lock = True
        self._cut_reply(window=False)
        asyncio.create_task(self._answer_interrupt(core))

    def _spoken_now(self):
        """The reply's words for the talk-over checks: the sentence being spoken and the one before it. The whole reply
        is used only before the first sentence has begun. A word early in a long reply must not make a later stop or
        name count as the reply's own."""
        return self.recent_spoken() or self.speaking_text

    async def _heard_during_reply(self, text, utterance):
        """A voice heard by the wake loop while the reply plays (talk-over is off, or after false alarms). Only a
        stop phrase or the name acts: a stop cuts the reply from any voice, a name from another voice cuts it
        without answering or locking, and a named request interrupts and is answered. Returns True when the
        listen should start (the name, from an accepted voice)."""
        spoken = self._spoken_now()
        kind = bargein.classify(text, spoken, self.asks.current() is not None, True, self.pick_open(), in_reply=True)
        if kind == "stop":
            pause = pause_words.is_pause(text, self._question_open())
            self._cut_reply(window=is_hold(text) or pause, pause=pause)
            return False
        if kind not in ("name", "request", "yes_no"):
            return False                                  # ignored: the reply goes on
        if self.voice_lock.locked and not self.voice_lock.accepts(utterance, talk.SAMPLE_RATE, names_friday=(kind == "name")):
            if kind == "name":
                self._cut_reply(window=True)              # another voice's name: the reply stops, nothing is answered
            return False
        if kind == "name":
            self.keep_lock = True                         # the listen after the name keeps the caller's lock
            self._cut_reply(window=False)
            await self._wait_until_idle()
            self.keep_lock = False
            return True
        if await self._refused_yes(text, utterance):      # a yes from another voice: the reply goes on, nothing is answered
            return False
        self._interrupt_with(self._yes_text(bargein.request_text(text, spoken, True)))
        return False

    async def _answer_interrupt(self, core):
        try:
            await self._wait_until_idle(timeout=10.0)
            self.keep_lock = False                    # the interrupted reply has ended; this request ends the lock itself
            self.interrupt_pending = False            # cleared before the answer, so its reply can open the window
            self.turn = None                          # the reply's record is its own; this request gets a new one
            self._next_trigger = "barge"
            await self.handle(core, source="voice")
        finally:
            self.interrupt_pending = False

    # ----- engine and models ---------------------------------------------------
    async def refresh_ollama(self):
        """Ask llama-server (on this computer) which chat models it has. Runs in a worker thread."""
        self.ollama_info = await asyncio.to_thread(local_chat.status)

    def engine_fields(self):
        """The engine, the Claude and Local models, and llama-server's state. Sent in hello and engine messages."""
        return {"engine": settings.engine(), "claude_model": self.model, "local_model": settings.local_model(),
                "ollama": self.ollama_info, "profile": settings.profile()}

    def engine_message(self):
        return {"type": "engine", **self.engine_fields()}

    async def broadcast_engine(self, refresh=False):
        """Tell every HUD the engine and models now in use. refresh asks llama-server first (may take a moment)."""
        if refresh:
            await self.refresh_ollama()
        await self.send(self.status_message())
        await self.send(self.engine_message())

    async def choose_engine(self, name):
        """The Claude | Local control. Raises ValueError for an unknown engine."""
        settings.save_engine(name)
        await self.broadcast_engine(refresh=name == "local")

    async def choose_profile(self, name):
        """The first-run choice, Personal or Work. Saved once: a second choice, or an unknown name, raises ValueError.
        Choosing Personal turns Claude and Google on at once, without a restart."""
        settings.save_profile(name)
        await self.broadcast_engine()
        await self.send(self.google_status_message())

    async def choose_default(self, choice):
        """The Default model dropdown: 'claude:haiku', 'claude:sonnet', 'local:<llama-server model>' or 'chatgpt:'. Saved at once."""
        kind, _, value = str(choice or "").partition(":")
        if kind == "claude" and value in settings.CLAUDE_MODELS:
            settings.save_claude_model(value)
            self.model = value
            settings.save_engine("claude")
        elif kind == "local" and value.strip():
            await self._use_local_model(value.strip())
            settings.save_engine("local")
        elif kind == "chatgpt" and not value:
            settings.save_engine("chatgpt")
        else:
            raise ValueError("Pick a model from the list.")
        await self.broadcast_engine(refresh=kind == "local")

    async def _use_local_model(self, name):
        """Save the Local model; the one in memory is unloaded when the choice moves away from it."""
        chosen = settings.save_local_model(name)
        if self.local_chat is not None:
            await asyncio.to_thread(self.local_chat.switch_to, chosen)
        return chosen

    async def set_local_model(self, name):
        await self._use_local_model(name)
        await self.broadcast_engine(refresh=True)

    async def ollama_loop(self):
        """Every OLLAMA_SECONDS: check llama-server, tell the HUD when it changed, and prune old usage files."""
        while True:
            try:
                before = self.ollama_info
                await self.refresh_ollama()
                usage_log.maybe_prune()           # once a day: drop usage files older than 90 days
                turnlog.maybe_prune()
                if self.ollama_info != before:
                    await self.broadcast_engine()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("llama-server check error, carrying on: %s", self._safe(error))
            await asyncio.sleep(OLLAMA_SECONDS)

    def _save_broker_settings(self, msg):
        """The Broker box of Settings. A value that is not one of the choices is ignored."""
        if msg.get("broker_reply") in settings.BROKER_REPLIES:
            self.broker_style.choose(msg["broker_reply"], datetime.now(), time.monotonic())
        hours = msg.get("office_hours")
        if isinstance(hours, dict):
            try:
                settings.save_office_hours(hours.get("on"), hours.get("start"), hours.get("end"))
            except ValueError:
                pass
        if msg.get("silent_with_others") is not None:
            settings.save_silent_with_others(msg["silent_with_others"])
        if msg.get("trigger_news") is not None:
            settings.save_trigger_news(msg["trigger_news"])

    def settings_message(self, error=None):
        message = {"type": "settings", "local_voice": settings.local_voice(), "voice_effect": settings.voice_effect(),
                   "speech_speed": settings.speech_speed(), "listen_language": settings.listen_language(),
                   "follow_up": settings.follow_up(),
                   "sentence_pause": settings.sentence_pause(), "talk_interrupt": settings.talk_interrupt(),
                   "sounds": settings.sounds(), "one_breath": settings.one_breath(), "web_search": settings.web_search(),
                   "stream_replies": settings.stream_replies(),
                   "end_wait": settings.end_wait(), "daily_summary": settings.daily_summary(),
                   "understand_wordings": settings.understand_wordings(), "mail_rules": settings.mail_rules(),
                   "user_name": settings.user_name(), "windows_name": settings.windows_first_name()}
        on, start, end = settings.office_hours()
        message.update(broker_reply=settings.broker_reply(), silent_with_others=settings.silent_with_others(),
                       trigger_news=settings.trigger_news(), office_hours={"on": on, "start": start, "end": end})
        if error:
            message["error"] = error
        return message

    def status_message(self):
        return {"type": "status", "items": self.status_items(), "engine": settings.engine(),
                "claude_model": self.model, "local_model": settings.local_model()}

    def status_items(self):
        """One status per service, for the HUD's status row. state: ok, warn, down or off."""
        ollama = self.ollama_info
        if ollama.get("running"):
            ollama_item = ("ok", "Local conversation: " + (settings.local_model() or "no model"))
        else:
            ollama_item = ("off", "llama-server is not running")
        return [
            {"id": "whisper", "label": "Whisper", "state": "ok" if getattr(self, "whisper", None) is not None else "off",
             "detail": f"Local hearing on {getattr(self, 'whisper_device', 'CPU')}"},
            {"id": "kokoro", "label": "Kokoro", "state": "ok" if getattr(self, "kokoro", None) is not None else "off",
             "detail": "Local voice"},
            {"id": "claude", "label": "Claude", "state": self._claude_state(),
             "detail": (settings.off_text("Claude") if not settings.is_personal()
                        else "Conversation and background system and code tasks")},
            {"id": "ollama", "label": "llama-server", "state": ollama_item[0], "detail": ollama_item[1]},
        ]

    # ----- self test (the HUD's Test button) -----------------------------------
    async def self_test(self):
        """Check each service once. Each check is isolated: one failure is reported and the rest still run."""
        phrase = {}     # the synthesized test phrase, made once and shared by the Kokoro and Whisper checks
        checks = [
            ("Microphone", self._test_microphone),
            ("Kokoro", lambda: self._test_kokoro(phrase)),
            ("Whisper", lambda: self._test_whisper(phrase)),
            ("Claude", self._test_claude),
            ("llama-server", self._test_ollama),
        ]
        results = []
        for label, check in checks:
            try:
                results.append(await check())
            except Exception as error:
                results.append({"label": label, "state": "down", "detail": self._safe(error)})
        return results

    async def _test_microphone(self):
        """One second from the microphone, level only. The audio is not kept or transcribed."""
        if self.muted:
            return {"label": "Microphone", "state": "off", "detail": "Muted: unmute to test the microphone"}
        if self.stream:
            return {"label": "Microphone", "state": "off", "detail": "Talk is listening now; test again after it stops"}
        self.talk_requested = True          # the wake listener steps aside, as it does for Talk
        try:
            while self.wake_recording:
                await asyncio.sleep(0.05)
            self._close_wake_mic()

            def read_one_second():
                with sd.InputStream(samplerate=talk.SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    audio, _overflowed = stream.read(talk.SAMPLE_RATE)
                return audio[:, 0]

            audio = await asyncio.to_thread(read_one_second)
        finally:
            self.talk_requested = False
        rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        if rms < 0.005:
            return {"label": "Microphone", "state": "warn", "detail": f"Quiet: level {rms:.4f}. Check the input or speak closer"}
        return {"label": "Microphone", "state": "ok", "detail": f"Hearing a level of {rms:.3f}. Audio not kept"}

    async def _test_kokoro(self, phrase):
        started = time.time()
        await self._synthesize_test_phrase(phrase)
        secs = round(time.time() - started, 1)
        return {"label": "Kokoro", "state": "ok", "detail": f"Spoke the test phrase in {secs} s on CPU (no playback)"}

    async def _test_whisper(self, phrase):
        if "audio" not in phrase:
            await self._synthesize_test_phrase(phrase)
        started = time.time()
        text = (await asyncio.to_thread(talk.transcribe, self.whisper, phrase["audio"], "hear", True)).strip()
        secs = round(time.time() - started, 1)
        heard = text or "nothing"
        state = "ok" if text else "warn"
        return {"label": "Whisper", "state": state,
                "detail": f"Heard \"{heard}\" in {secs} s on {self.whisper_device}"}

    async def _synthesize_test_phrase(self, phrase):
        """Synthesize TEST_PHRASE with Kokoro (not played) and resample it to 16 kHz for Whisper."""
        samples, rate = await asyncio.to_thread(talk.synthesize_local, self.kokoro, TEST_PHRASE)
        phrase["audio"] = resample_to_16k(samples, rate)
        phrase["seconds"] = len(phrase["audio"]) / talk.SAMPLE_RATE

    def _claude_state(self):
        """off on a work computer or before a choice; otherwise down after a failed request, else ok."""
        if not settings.is_personal():
            return "off"
        return "down" if self.claude_down else "ok"

    async def _test_claude(self):
        if not settings.is_personal():
            return {"label": "Claude", "state": "off", "detail": settings.off_text("Claude")}
        try:
            path = talk.find_claude()
        except SystemExit:                  # find_claude exits when the command is missing
            return {"label": "Claude", "state": "down", "detail": "Claude Code not found. Run 'claude --version' in a terminal"}
        return {"label": "Claude", "state": "ok", "detail": f"Claude Code found at {path}. No request sent"}

    async def _test_ollama(self):
        """Ask llama-server which chat models it has: no chat request is sent."""
        await self.refresh_ollama()
        if not self.ollama_info.get("running"):
            return {"label": "llama-server", "state": "off", "detail": "llama-server is not running"}
        count = len(self.ollama_info.get("models") or [])
        return {"label": "llama-server", "state": "ok", "detail": f"Running with {count} chat model{'s' if count != 1 else ''}. No chat request sent"}

    # ----- voice ---------------------------------------------------------------
    def _heard(self, audio):
        """In the worker thread: the text, and (fallback, engine) for the turn record."""
        hearing.take_fallback()
        hearing.take_engine()
        text = talk.transcribe(self.whisper, audio)
        fallback = hearing.take_fallback()
        return text, (fallback, hearing.take_engine())

    async def hear(self, audio):
        """Turn your speech into text. Hearing is always local: Whisper."""
        self.hear_info = ("", "whisper")
        if len(audio) < talk.SAMPLE_RATE * 0.5:
            return ""
        self.sessions.set_state(sessions.LOCAL_ID, "working")
        try:
            text, self.hear_info = await asyncio.to_thread(self._heard, audio)
            return text
        finally:
            self.sessions.set_state(sessions.LOCAL_ID, "idle")

    def speak_reply(self, text):
        """Blocking, runs in a worker thread: Kokoro speaks the reply."""
        self.stop_speaking = False
        self.false_alarms = 0
        self.speaking_text = text
        self.speak(text)

    # ----- background tasks ----------------------------------------------------
    def on_task_done(self, name, text, ok):
        """Called from the brain's thread when a background task finishes. Hand over to the HUD loop, with the
        conversation that asked for the task (the result is stored there, not in whichever one is current then)."""
        self.sessions.finish_task(name, ok)
        conv_id = self.task_convs.pop(name, None)
        self.loop.call_soon_threadsafe(self._queue_announcement, name, text, ok, None, None, conv_id)

    def sweep_store(self):
        """Archive idle conversations and delete old archived ones. Never raises: a failure is logged."""
        try:
            brain.sweep_store()
        except Exception as error:
            log.error("Conversation sweep failed, carrying on: %s", self._safe(error))

    def prune_log(self):
        """Remove request-log rows older than LOG_RETENTION_DAYS. Never raises: a failure is logged and Friday carries on."""
        try:
            removed = prune_log()
            if removed:
                log.info("Request log: removed %d rows older than %d days", removed, LOG_RETENTION_DAYS)
        except Exception as error:
            log.error("Request log expiry failed, carrying on: %s", self._safe(error))

    async def sweep_loop(self):
        """Run the conversation sweep every hour, in a worker thread."""
        while True:
            await asyncio.sleep(3600)
            await asyncio.to_thread(self.sweep_store)
            await asyncio.to_thread(self.prune_log)

    async def mail_loop(self):
        """Count what changed in the mail once a day at most (mail_habits does nothing unless Google is connected).
        The first look is a minute after the start, so a short session is not missed."""
        await asyncio.sleep(60)
        if settings.is_personal() and await asyncio.to_thread(mail_first_look.pending):   # the first tick only: a first look still waiting starts
            friday.start_first_look()
        while True:
            if await asyncio.to_thread(mail_habits.due):
                await asyncio.to_thread(mail_habits.sync)
            if await asyncio.to_thread(kb_calendar.due):
                await asyncio.to_thread(kb_calendar.sync)
            if self is not None:              # None only when a test runs the loop alone (test_mail_habits)
                await self.mail_rules_tick_safely()
                await self.summaries_tick_safely()
                await self._cdsl_tick()
            notice = self is not None and self.cdsl_notice
            await asyncio.sleep(CDSL_NOTICE_TICK_SECONDS if notice else 3600)

    async def _cdsl_tick(self):
        """Once a day, and only when allowed on this PC: the CDSL mails are scanned and new companies are counted. One
        private notice, with no names, is said when new ones wait and Friday is idle, not muted or paused.
        A store or scan error is logged by its type only and never stops the loop."""
        try:
            allowed = settings.is_personal() and portfolio_store.cdsl_allowed()
            today = datetime.now().date().isoformat()
            if allowed and today != self.cdsl_scanned_on:
                self.cdsl_scanned_on = today
                found = await asyncio.to_thread(cdsl_import.scan)
                new = await asyncio.to_thread(portfolio_store.add_cdsl, found.mail_ids, found.companies)
                self.cdsl_notice = self.cdsl_notice or new > 0
        except Exception as error:
            log.warning("Demat mail scan stopped: %s", type(error).__name__)
            return
        if allowed and self.cdsl_notice and self.is_idle() and not self.muted and not self.pause_hold:
            self.cdsl_notice = False
            await self._say_private(_pick(cdsl_import.NOTICE, False), False)

    async def summaries_tick_safely(self):
        """Habit summaries are recomputed once a day, whether or not Google is connected: its own step, so an error
        never ends the loop (M5b)."""
        try:
            if await asyncio.to_thread(kb_summaries.due, time.time()):
                await asyncio.to_thread(kb_summaries.recompute, time.time())
        except Exception as error:
            log.warning("Habit summaries failed (%s)", type(error).__name__)

    def _summary_reply(self, days, hindi):
        """The habit summary, behind the private items gate: open, or the Windows Hello check verifies now."""
        gate = private_items.GATE
        is_open = gate.unlocked() or gate.unlock(private_items.PROMPT) == "verified"
        return kb_summaries.spoken(days, time.time(), hindi, is_open)

    async def mail_rules_tick_safely(self):
        """The rule run is one more step of the loop: its own error never ends the loop."""
        try:
            await self.mail_rules_tick()
        except Exception as error:
            log.warning("Mail rules step failed (%s)", type(error).__name__)

    async def mail_rules_tick(self):
        """Once a day at most, on a personal computer that may change mail: the mail cleanup rules run. The setting
        decides whether they move mail (off: the run only reads and shows the preview). A busy mail job skips this
        tick. An error is logged by its type only."""
        if not settings.is_personal() or not google_auth.can_change_mail():
            return
        if not await asyncio.to_thread(mail_rules.due, time.time()):
            return
        if not self.mail_job_lock.acquire(blocking=False):
            return
        try:
            result = await asyncio.to_thread(mail_rules.run, time.time(), settings.mail_rules())
        except Exception as error:
            log.warning("Mail rules run failed (%s)", type(error).__name__)
            return
        finally:
            self.mail_job_lock.release()
        for action, count in sorted(result["moved_by"].items()):
            self._record_mail_change(private_items.what_for(action), [], count)

    async def sync_message(self, ws, kind, msg):
        """Settings: the memory sync buttons (kb_sync.py). The answer goes to the asking page only: {"type": "sync"} with
        the status, and "error" when refused. The passphrase is used once, here, and is never logged, kept or sent back:
        a failure is logged by its type only."""
        try:
            status = await asyncio.to_thread(self._sync_action, kind, msg or {})
            reply = {"type": "sync", **status}
        except kb_sync.SyncError as error:
            reply = {"type": "sync", **(await asyncio.to_thread(kb_sync.status)), "error": str(error)}
        except Exception as error:
            log.warning("Memory sync action failed (%s)", type(error).__name__)
            reply = {"type": "sync", **(await asyncio.to_thread(kb_sync.status)), "error": kb_sync.MEMORY}
        await ws.send_json(reply)

    @staticmethod
    def _sync_action(kind, msg):
        """Runs one sync button in a worker thread. Returns kb_sync.status(); raises SyncError with a sentence."""
        passphrase = msg.get("passphrase") if isinstance(msg.get("passphrase"), str) else ""
        repeat = msg.get("repeat") if isinstance(msg.get("repeat"), str) else ""
        name = msg.get("name") if isinstance(msg.get("name"), str) else ""
        if kind == "sync_on":
            if passphrase != repeat:
                raise kb_sync.SyncError(SYNC_MISMATCH)
            return kb_sync.turn_on(passphrase, name)
        if kind == "sync_primary":
            return kb_sync.make_primary(passphrase)
        if kind == "sync_passphrase":
            if passphrase != repeat:
                raise kb_sync.SyncError(SYNC_MISMATCH)
            return kb_sync.new_passphrase(passphrase, name)       # a PC with sync off needs its name here
        if kind == "sync_off":
            kb_sync.turn_off()
        return kb_sync.status()

    async def notes_export_message(self, ws, kind, msg):
        """Settings: work notes export and personal notes import (notes_export.py). Answers the asking page only,
        runs file/DB work in a worker thread, and logs unexpected errors by type only (never note content)."""
        payload = msg if isinstance(msg, dict) else {}
        try:
            if kind == "export_preview":
                items = await asyncio.to_thread(notes_export.preview)
                reply = {"type": "export_items", "items": items}
            elif kind == "export_build":
                raw_ids = payload.get("ids")
                ids = [item_id for item_id in raw_ids if isinstance(item_id, str)] if isinstance(raw_ids, list) else []
                today = date.today()
                text = await asyncio.to_thread(notes_export.build, ids, today)
                reply = {"type": "export_file", "name": f"friday-notes-{today.isoformat()}.json", "text": text}
            elif kind == "import_preview":
                items = await asyncio.to_thread(notes_export.import_preview, payload.get("text"))
                reply = {"type": "import_items", "items": items}
            elif kind == "import_apply":
                raw_ids = payload.get("ids")
                ids = [item_id for item_id in raw_ids if isinstance(item_id, str)] if isinstance(raw_ids, list) else []
                result = await asyncio.to_thread(notes_export.apply, payload.get("text"), ids)
                reply = {"type": "import_done", "counts": result["counts"], "message": result["message"]}
            else:
                return
        except notes_export.NotesError as error:
            reply = {"type": "error", "message": str(error)}
        except Exception as error:
            log.warning("Notes export/import failed (%s)", type(error).__name__)
            reply = {"type": "error", "message": NOTES_EXPORT_FAILED}
        await ws.send_json(reply)

    async def sync_loop(self):
        """Memory sync: checks the OneDrive folder at start and every kb_sync.CHECK_SECONDS, in a worker thread. A notice
        from the check is shown as a toast. A failure is logged by its type only, and the loop goes on."""
        while True:
            try:
                notice = await asyncio.to_thread(kb_sync.tick)
                if notice:
                    await self.send({"type": "toast", "text": notice})
            except Exception as error:
                log.warning("Memory sync check failed (%s)", type(error).__name__)
            await asyncio.sleep(kb_sync.CHECK_SECONDS)

    async def mail_rules_send(self, kind="mail_rules_open", msg=None, granted=False, hindi=False):
        """The rules panel: open it (also after an answer or a stop). Only a personal computer with Google connected
        reads the rules; the rules shown are marked shown after the panel is sent. Nothing goes into the conversation.
        The owner must be confirmed (an open gate, a live voice pass, or Windows Hello) unless granted already; when it
        is not, the panel is sent with no rules and no questions, and nothing is applied."""
        msg = msg or {}
        if not settings.is_personal():
            await self.send(self._mail_rules_panel(text=settings.off_text("Google")))
            return
        if kind in ("mail_rules_answer", "mail_rules_stop") and kb_store.read_only():
            await self.send(self._mail_rules_panel(text=kb_commands.READ_ONLY_TEXT))     # a copy changes no rule
            return
        if not granted:
            ok, locked = await self._rules_access(None, hindi=hindi)
            if not ok:
                await self.send(self._mail_rules_panel(text=locked))
                return
        if kind in ("mail_rules_answer", "mail_rules_stop"):
            # a local change only: applied without Google and while a mail job is busy; it moves no mail
            await asyncio.to_thread(self._mail_rules_apply, kind, msg)
        if google_auth.status() != "connected":
            await self.send(self._mail_rules_panel(text=MAIL_RULES_NOT_CONNECTED))
            return
        if not self.mail_job_lock.acquire(blocking=False):
            await self.send(self._mail_rules_panel(text=BUSY_MAIL_TEXT))
            return
        try:
            panel, shown = await asyncio.to_thread(self._mail_rules_work)
        finally:
            self.mail_job_lock.release()
        await self.send(panel)
        if shown and not kb_store.read_only():      # a copy marks nothing: the preview is the primary PC's
            await asyncio.to_thread(kb_store.mark_rules_shown, shown, time.time())

    def _mail_rules_apply(self, kind, msg):
        """A yes or no, or a Stop, written to the database. Errors are logged by type only."""
        try:
            if kind == "mail_rules_answer":
                self._mail_rules_answer(msg)
            else:
                self._mail_rules_stop(msg)
        except Exception as error:
            log.warning("Mail rules change failed (%s)", type(error).__name__)

    def _mail_rules_work(self):
        """Runs in a worker thread under mail_job_lock: reads the rules to show them (no mail changes, no stamp).
        Returns (panel message, [(sender_id, action)] to mark shown). A Google error or any other failure gives the
        plain message and marks nothing."""
        try:
            result = mail_rules.run(time.time(), move=False, stamp=False)
            asks = mail_rules.asks()
        except Exception as error:
            log.warning("Mail rules panel failed (%s)", type(error).__name__)     # the type only
            return self._mail_rules_panel(text=MAIL_RULES_FAILED), []
        panel = self._mail_rules_panel(result=result, asks=asks)
        return panel, [(rule["sender_id"], rule["category"], rule["action"]) for rule in result["preview"]]

    def _mail_rules_answer(self, msg):
        """A yes or no to one question on the panel: only a key of a question the panel is asking now counts."""
        key = msg.get("key")
        for ask in mail_rules.asks():
            if ask["key"] == key:
                kb_store.answer_suggestion(ask["item"], msg.get("yes") is True)
                return

    def _mail_rules_stop(self, msg):
        """Stop on a rule: its habit row for that category is refused and the rule goes. Only a rule key
        (sender_id:action:category) that is on now counts; a key without a category is ignored."""
        parsed = mail_rules.parse_key(msg.get("key"))
        if parsed is None or parsed[2] is None:
            return
        sid, action, category = parsed
        if (sid, action, category) in {(r["sender_id"], r["action"], r["category"]) for r in kb_store.rules(time.time())}:
            kb_store.refuse_rule(sid, action, category)

    def _mail_rules_panel(self, result=None, asks=(), text=None):
        """The panel's message. It has display names only: no Gmail ids, and an address only where there is no name."""
        message = {"type": "mail_rules", "enabled": settings.mail_rules(), "rules": [], "asks": []}
        for entry in (result or {}).get("preview", []):
            message["rules"].append({
                "key": f"{entry['sender_id']}:{entry['action']}:{entry['category']}",
                "sender": entry["name"] or entry["address"], "category": entry["category"],
                "action": entry["action"], "state": "preview" if entry["days_left"] > 0 else "ready",
                "days_left": entry["days_left"],
                "mails": [{"sender": m.get("sender") or m.get("address") or "", "subject": m.get("subject") or ""}
                          for m in entry["mails"]]})
        message["asks"] = [{"key": ask["key"], "text": kb_commands.question_for(ask["item"])} for ask in asks]
        if text:
            message["message"] = text
        return message

    def _queue_announcement(self, name, text, ok, speak=None, model=None, conv_id=None):
        self.announcements.append((name, text, ok, speak, model, conv_id))
        asyncio.create_task(self.send({"type": "toast", "text": f"Background task {name} finished"}))

    def typed_command_answer(self, text, command_id):
        """A typed yes or no answers the command card (command_id: the card the typing HUD holds) only while no
        search question is open; with one open, the text is an ordinary request that may answer that question."""
        if self.asks.current() is not None:
            return False
        return self.commands.typed_answer(text, command_id)

    def _queue_command_line(self):
        """On the loop: the command card is on screen, so its spoken line is due once Friday is idle."""
        self.command_line_due = True

    def _web_object(self, mode):
        """What the Local chat needs to search: the search, and the one-time 'Checking the web.'."""
        return local_chat.Web(mode=mode, search=self._search_web, announce=self._announce_search)

    def _search_web(self, query):
        return research.search_web(query, pages=websearch.PAGES, chars=websearch.PAGE_CHARS)

    def _announce_search(self):
        """Runs in the worker thread, before the first search of a question: shown and spoken."""
        asyncio.run_coroutine_threadsafe(self.say_line("friday", websearch.CHECKING), self.loop)
        self.speak_reply(websearch.CHECKING)

    def _context_for(self, text, open_only=False):
        """The prompt's memory context for this request: memory.context(), then the Known facts about it (kb_search).
        open_only leaves out the private facts (mail and calendar), for Claude. Nothing is added when no fact is
        relevant. A memory problem never stops the reply: then only memory.context() is used."""
        context = memory.context()
        try:
            facts = kb_search.known_facts(text, open_only=open_only)
        except Exception as error:               # the reply goes on without the facts
            log.warning("Known facts skipped (%s)", type(error).__name__)
            facts = ""
        return context + "\n\n" + facts if facts else context

    def _ask_local(self, text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False,
                   save_items=()):
        """The Local engine's turn, from this computer. Returns (turn, error): error is the short message to
        say when llama-server or the model fails (turn None); nothing falls back to a cloud model. A turn with
        turn.pending is a question for the user, not a reply yet. Resumes a pending turn when given one.
        on_sentence and cancel: see LocalChat.turn (a reply spoken while it is written)."""
        started = time.monotonic()
        if self.local_chat is None:
            self.local_chat = local_chat.LocalChat()
        model = settings.local_model()
        self.sessions.set_model(sessions.LOCAL_CONV_ID, model)
        self.sessions.set_state(sessions.LOCAL_CONV_ID, "working")
        try:
            if pending is None:
                mode = settings.web_search()
                web = self._web_object(mode) if mode != "off" and local_chat.supports_tools(model) else None
                if web is not None:
                    note = websearch.local_note_for(mode)
                elif mode != "off":                  # search is on, but this model cannot call tools
                    note = "\n\n" + websearch.NO_TOOLS_NOTE
                else:
                    note = ""
                # the unlock tool: only while locked, on a personal computer, with a model that can call tools
                extra = ({"can_unlock": True} if settings.is_personal() and not private_items.GATE.unlocked()
                         and local_chat.supports_tools(model) else {})
                if local_first and local_chat.supports_tools(model):
                    extra["can_ask_claude"] = True      # a cloud engine is selected: the local model may ask for Claude
                turn = self.local_chat.turn(text, instructions() + note, model,
                                            self._context_for(text, open_only=not private_items.GATE.unlocked()), web=web, name=wake.name(),
                                            on_sentence=on_sentence, cancel=cancel,
                                            **({"save_items": save_items} if save_items else {}), **extra)   # only a save request passes items
                before = (0, 0)
            else:
                before = (pending.tokens_in, pending.tokens_out)     # already counted when the question opened
                turn = self.local_chat.resume(pending, approved, self._web_object("ask"))
        except local_chat.LocalError as error:
            return None, str(error)
        finally:
            self.sessions.set_state(sessions.LOCAL_CONV_ID, "idle")
        if turn.pending is None:
            self.last_search_text = turn.search_text      # "" when this reply searched nothing
        for _ in range(turn.searches):
            usage_log.record("ollama", model, "search", session="local")       # the count only, never the query
        usage_log.record("ollama", model, "chat", session="local",
                         tokens_in=turn.tokens_in - before[0], tokens_out=turn.tokens_out - before[1],
                         duration_ms=int((time.monotonic() - started) * 1000))
        return turn, None

    async def refresh_owner_name(self):
        """The saved name changed: Claude and ChatGPT get the new instructions now (Local reads them per request)."""
        prompt = instructions(cloud=True)
        await asyncio.to_thread(self.brain.set_system_prompt, prompt)
        self.chatgpt.system_prompt = prompt

    def _ask_claude(self, text, context, search="ask", on_sentence=None, cancel=None):
        """Claude's turn (in a worker thread). Returns (reply, query Claude wanted to search for or None,
        searches made). on_sentence and cancel: see brain.Brain.ask (a reply spoken while it is written)."""
        self.sessions.set_state(sessions.CLAUDE_ID, "working")
        self.brain.set_model(self.model)
        if on_sentence is None:
            reply = self.brain.ask(text, context, search=search)
        else:
            reply = self.brain.ask(text, context, search=search, on_sentence=on_sentence, cancel=cancel)
        wanted = self.brain.wanted_search if search == "ask" else None
        return reply, wanted, self.brain.searches

    def _with_print(self, payload):
        """Every open question keeps a copy of the caller's voice print (memory only, v0.2.68): a spoken yes to it
        is checked against that print. None when no lock holds a print, and then nothing is checked."""
        snapshot = getattr(self.voice_lock, "snapshot", None)
        payload["print"] = snapshot() if snapshot is not None else None
        return payload

    def _print_for(self):
        """The caller's print now (None when no lock holds one): kept with the "Forget this?" question."""
        snapshot = getattr(self.voice_lock, "snapshot", None)
        return snapshot() if snapshot is not None else None

    def _open_ask(self, text, kind, query, context="", pending=None):
        """Open the yes/no question for a search. Its buttons and the 30 seconds start once it is spoken."""
        return self.asks.open(self._with_print({"text": text, "kind": kind, "query": query, "context": context,
                                                "pending": pending}))

    def _save_request(self, text):
        """True for a bare "remember that" or a request with a save word ("save", "note", "remember ..."). Whether it
        is a save request is decided by _save_reply: any other question with those words keeps its normal answer."""
        return save_items.bare_phrase(wake.strip_name(text or "")) or save_items.asks_to_save(text or "")

    def _save_reply(self, text, hindi):
        """(reply, used_model) for a save request, in a worker thread, or None when the request is not a save (the
        caller then carries on as if there were no save branch). The items are numbered by code; the local model may
        only pick numbers (save_to_memory: no web search, no Claude). A bare "remember that" always answers: the
        model's pick, else the newest item, else the fixed line (or the private line after a private turn). Any other
        request answers only with a valid pick, or the private line when it is an order to save right after a private
        turn. Nothing is filed here (a yes does that)."""
        request = wake.strip_name(text or "")
        bare = save_items.bare_phrase(request)
        turns = conversations.current().get("turns") or []
        items = save_items.recent_items(turns)
        private_last = save_items.last_is_private(turns)
        if not items and not bare and not (private_last and save_items.order_to_save(request)):
            return None
        chosen, failure, used = (), "", False
        if items and local_chat.supports_tools(settings.local_model()):
            turn, error = self._ask_local(text, save_items=items)
            used = True
            if error is not None:
                failure = error
            else:
                chosen = turn.save            # only valid numbers; text or an invalid number is no call (()).
        if items and not chosen and not bare:
            return None                       # an ordinary question: the normal chain answers it
        reply = self.memory_book.save_request(request, items, chosen, private_last, hindi, failure=failure)
        return reply, used

    def _answers_yes(self, words):
        """True when these words are a yes to the open question: the search / send question, "Forget this?", or
        the unlock question (v0.2.74: unlock_yes)."""
        open_ask = self.asks.current()
        if open_ask is not None and open_ask["kind"] == "unlock_confirm" and portfolio_chat.unlock_yes(words):
            return True
        if open_ask is not None and open_ask["kind"] == "portfolio_change" and _save_yes(words):
            return True
        if (open_ask is not None and open_ask["kind"] == "cdsl_company"
                and cdsl_import.answer_word(words) in ("watchlist", "portfolio", "neither")):
            return True
        if open_ask is not None and websearch.answer_kind(words) == "yes":
            return True
        found = kb_commands.match(words, pending=True, save=True)     # "private" and "open" answer a save question too
        return found is not None and found[0] in ("yes", "private", "open") and self.memory_book.answers(words)

    def _yes_text(self, text):
        """"Friday yes" -> "yes" when it is a yes to the open question. Anything else is returned unchanged
        (wake.strip_name would leave "Friday yes" alone: no comma)."""
        if not text:
            return text
        unnamed = wake.addressed_rest(text)
        if unnamed is None:
            unnamed = text
        return unnamed if self._answers_yes(unnamed) else text

    async def _refused_yes(self, text, audio, named=False, listen_round=False):
        """True when a spoken yes must not answer the open question: the clip does not confirm against the print
        kept with that question. Nothing runs, the question stays open, and Friday says its line once per question.
        Not refused: no kept print, typed text (audio None), a reply that is not a yes, a no, and a listen round
        that a Talk press started. listen_round is set only by the listen round itself: the Talk exemption and the
        one-breath name apply to that round alone, never to a later talk-over or follow-up window."""
        if audio is None or (listen_round and self._round_trigger == "talk"):
            return False
        if self.asks.current() is not None:
            key, kept = self.asks.current()["id"], self.asks.current().get("print")
            text_of_question = self.asks.current()["text"]
        elif self._memory_print is not None and self.memory_book.answers("yes"):
            key, kept, text_of_question = "memory", self._memory_print, ""
        else:
            return False
        if kept is None:
            return False
        unnamed = wake.addressed_rest(text or "")
        if unnamed is None:
            unnamed = text or ""
        if not self._answers_yes(unnamed):
            return False
        named = named or wake.heard_wake_word(text or "") or (listen_round and self.one_breath_round)
        if self.voice_lock.confirms(kept, audio, talk.SAMPLE_RATE, names_friday=named):
            return False
        log.info("a spoken yes from another voice does not confirm the question (kept print)")
        if key not in self._spoken_refused:
            self._spoken_refused.add(key)
            if key == "memory":
                line = "Say 'Friday, yes'."
            elif self.asks.current() is not None and self.asks.current()["kind"] == "cdsl_company":
                line = ("'Friday, वॉचलिस्ट' कहिए, या टाइप करें।" if self.asks.current().get("hindi")
                        else "Say 'Friday, watchlist', or type it.")
            elif hindi_replies.wants(text_of_question):
                line = "'Friday, हाँ' कहिए, या Yes दबाइए।"
            else:
                line = "Say 'Friday, yes', or tap Yes."
            await self.say_line("friday", line)
            if self.state != "speaking":
                await asyncio.to_thread(self.speak_reply, line)
        return True

    def voice_status(self):
        """What the Settings buttons need: the personal computer, and whether a voice is enrolled."""
        return {"personal": settings.is_personal(), "enrolled": speakers.enrolled()}

    async def _offer_enrolment(self, hindi=False):
        """After the first spoken request since Friday started: when nobody is enrolled and the speaker model loads,
        Friday asks once whether to learn the voice. Not asked again until the next start."""
        if self.enrol_offer_done or self.voice_session is not None or speakers.enrolled() or not settings.is_personal():
            return
        if (self.asks.current() is not None or self.pick is not None or self.explain_pick is not None
                or self.mail_group is not None or self.busy or self.opening or self.stream is not None):
            return                                    # another question, a pick, a turn or a listen is open: not now
        if self._speaker_embedder() is None:
            return
        self.enrol_offer_done = True
        lang = "hi" if hindi else "en"
        line = speakers.prompt("offer", lang)
        ask_id = self.asks.open(self._with_print({"text": line, "kind": "enrol_offer", "query": "", "context": "",
                                                  "pending": None, "hindi": hindi}))
        await self.say_line("friday", line, ask_id=ask_id)
        await asyncio.to_thread(self.speak_reply, line)
        asyncio.create_task(self._expire_ask(ask_id))

    async def _start_voice_after_reply(self, kind, hindi=False):
        """A voice session (enrol, test_owner, test_other) started after the turn that asked for it is over: her reply
        is spoken first, then the session's own prompts."""
        await self._wait_until_idle(timeout=15.0)
        await self.start_voice_session(kind, hindi=hindi)

    def _new_conversation(self):
        """One new conversation, for the exact phrase and the picker: both engines start fresh, an open forget question
        and the last fact end, and the caller's voice lock ends. Returns the reply line."""
        # One new conversation: the brain's end_conversation creates it, and both engines share the store.
        self.brain.end_conversation()
        self.chatgpt.end_conversation()
        self.memory_book.clear()         # an open forget question and the last fact belong to the old one
        self.voice_lock.end()            # "close the conversation" ends the caller's lock
        return "Conversation closed. Next time we talk, it starts fresh."

    async def delete_voice(self):
        """Settings: Delete my voice. Windows Hello first; nothing is deleted without it."""
        if not settings.is_personal() or not speakers.enrolled():
            return
        result = await asyncio.to_thread(winhello.verify, "Friday: confirm it is you, to delete your voice")
        if result != winhello.VERIFIED:
            await self.send({"type": "toast", "text": speakers.prompt("not_deleted", "en")})
            return
        await asyncio.to_thread(speakers.delete)
        log.info("voice print deleted")
        await self.send({"type": "toast", "text": speakers.prompt("deleted", "en")})
        await self.send({"type": "voice_status", **self.voice_status()})

    def client_left(self, ws):
        """A HUD client has gone. When none is left: questions are denied and an open voice session ends, saving nothing."""
        self.clients.discard(ws)
        if not self.clients:
            self.commands.deny_all()
            self._end_voice_session("HUD closed")

    async def _expire_ask(self, ask_id):
        await asyncio.sleep(websearch.ANSWER_SECONDS)
        if self.asks.expire(ask_id) is not None:
            await self.send({"type": "web_question_end", "id": ask_id})

    async def leave_questions(self):
        """The conversation is switched or started from the HUD: the open search question and the numbered pick
        belong to the one left, so both end here. A later yes or no must not answer them inside the new one."""
        self._end_voice_session("conversation switch")
        self.pick = None
        self.news_session = None                 # the filing's highlights belong to the conversation left
        self.mail_group = None                   # a mail group session belongs to the conversation left too
        self.explain_pick = None                 # so does a "which one?" about mail
        self.mail_focus = None                   # and the mail on the screen, for follow-ups
        self.last_question = ""                  # "ask Claude" with no words must not offer the request of the conversation left
        self.last_search_text = ""
        self.memory_book.clear()                 # an open forget question and the last fact belong to the one left
        ask = self.asks.current()
        if ask is not None and self.asks.expire(ask["id"]) is not None:
            await self.send({"type": "web_question_end", "id": ask["id"]})

    def _prepare_claude_send(self, question):
        """"ask Claude ...": open the yes or no question that shows exactly what would be sent. Nothing is sent
        here. An empty question uses the previous request. Returns (spoken, ask_id, shown)."""
        if not settings.is_personal():           # Claude is off here: no yes or no question is opened
            return settings.off_text("Claude"), None, None
        if not question:
            question = self.last_question or ""
        if not question:
            return "What should I ask Claude?", None, None
        if self._stays_here(question):
            return "That stays on this computer, so I won't send it to Claude.", None, None
        search_text = self.last_search_text if askclaude.wants_search_text(question) else ""
        sent = askclaude.message(question, search_text)
        # "context" holds the question alone (it is what gets stored when the answer comes back)
        ask_id = self.asks.open(self._with_print({"text": sent, "kind": "send_claude", "query": "", "context": question,
                                                  "pending": None}))
        return "Send this to Claude?", ask_id, f"Send this to Claude?\n\n{sent}"

    def _private_question(self, question):
        """The private checks of _stays_here, without the company-name match: a filing's follow-up may name a company."""
        if medicines.is_request(question) or medicines.names_medicine(question):
            return True                                       # a medicine sentence is never sent to Claude
        return private_items.phrase(question) is not None or local_chat._private_facts_present(question)

    def _stays_here(self, question):
        """True when the question is about private items or the portfolio: it is never sent to Claude, approved or not."""
        if self._private_question(question):
            return True
        try:
            return portfolio_chat.match(question, self._portfolio_known(), [], False) is not None
        except Exception:
            return True                                       # when unsure, it stays here

    async def _answer_ask(self, asked, answer):
        """The yes or no to the open search question. Returns (reply, answered_by, shown) where shown is the
        transcript text (with sources) when it differs from what is spoken."""
        yes = answer == "yes"
        if asked["kind"] == "note_trigger":
            if yes:
                self.note_trigger.accept_take_notes()
                return "Taking notes silently.", local_chat.route_label("instant"), None
            self.note_trigger.reject_ignore()
            return "Ignored. Staying silent until it stops.", local_chat.route_label("instant"), None
        if asked["kind"] == "enrol_offer":         # "Shall I learn your voice?": yes starts it (Hello first), no ends the offer
            hindi = bool(asked.get("hindi"))
            if not yes:
                return speakers.prompt("offer_no", "hi" if hindi else "en"), local_chat.route_label("instant"), None
            asyncio.create_task(self._start_voice_after_reply("enrol", hindi))    # after her reply has been spoken
            return speakers.prompt("offer_yes", "hi" if hindi else "en"), local_chat.route_label("instant"), None
        if asked["kind"] == "medicine":            # a medicine change read back: stored only on yes (medicines.py)
            change = asked["pending"]
            if not yes:
                return ("Not changed." if change.kind == "stop" else "Not added."), local_chat.route_label("instant"), None
            try:
                reply = await asyncio.to_thread(medicines.confirm, change, time.time())
            except medicines.StoreError as error:
                reply = str(error)
            return reply, local_chat.route_label("instant"), None
        if asked["kind"] == "reminder":            # a new reminder: stored only on yes
            if not yes:
                return (hindi_replies.reminder_not_set() if asked["hindi"] else "Not set."), local_chat.route_label("instant"), None
            reply = reminders.confirm(asked["draft"], hindi=asked["hindi"])
            self.wake_calendar()                   # the Friday calendar copy is made now, not at the next minute
            return reply, local_chat.route_label("instant"), None
        if asked["kind"] == "check_google":        # "Shall I check now?": only yes reads (google_offer.py)
            if not yes:
                return google_offer.declined(bool(asked.get("hindi"))), local_chat.route_label("instant"), None
            return await self._check_google_now(asked), local_chat.route_label("instant"), None
        if asked["kind"] == "mail_group":          # a spoken action on a mail group: only yes changes mail
            return await self._group_answer(asked, yes)
        if asked["kind"] == "first_look_voice":    # a spoken move of the first look: only yes acts (mail_voice.py)
            return await self._first_look_voice_answer(asked, yes)
        if asked["kind"] == "mail_rules_on":       # the cleanup switch by voice: a fresh Windows Hello check after yes
            return await self._mail_rules_voice_answer(asked, yes)
        if asked["kind"] == "undo_voice":          # a spoken undo: only yes puts back the counted batches
            return await self._undo_voice_answer(asked, yes)
        if asked["kind"] in ("send_claude", "claude") and not settings.is_personal():
            return settings.off_text("Claude"), None, None     # Claude is off here: nothing is sent or stored
        if asked["kind"] == "send_claude":
            if not yes:
                return "Not sent to Claude.", None, None
            reply = await asyncio.to_thread(self.brain.ask_once, asked["text"])   # the shown text, nothing else
            if brain.failed(reply):
                return reply, None, None
            conversations.exchange(asked["context"], reply, "claude", brain.DEFAULT_MODEL)
            return reply, local_chat.route_label("claude", brain.DEFAULT_MODEL), None
        if asked["kind"] == "local":
            turn, error = await asyncio.to_thread(self._ask_local, None, asked["pending"], yes)
            if error is not None:
                return error, None, None
            label = local_chat.route_label("local", settings.local_model()) + (websearch.SEARCHED_LABEL if turn.searches else "")
            reply = turn.reply
            shown = research.transcript_text(reply, turn.sources) if turn.sources else None
        else:
            reply, _, searches = await asyncio.to_thread(self._ask_claude, asked["text"], asked["context"],
                                                         "allow" if yes else "deny")
            label = local_chat.route_label("claude", self.model) + (websearch.SEARCHED_LABEL if searches else "")
            shown = None
        if not yes:
            reply = websearch.WITHOUT + reply
            shown = None if shown is None else websearch.WITHOUT + shown
        return reply, label, shown

    def _ask_reminder(self, draft, said, hindi):
        """Opens the yes or no question for a new reminder (only the latest one can be answered). Returns (question,
        ask id). The request's words are kept as the question's context; nothing is stored until a yes."""
        question = reminders.question(draft, hindi=hindi)
        ask_id = self.asks.open(self._with_print({"text": question, "kind": "reminder", "query": "", "context": said,
                                                  "pending": None, "draft": draft, "hindi": hindi}))
        return question, ask_id

    # ----- portfolio questions (v0.2.64, portfolio_chat.py) ---------------
    def _portfolio_known(self):
        try:
            return portfolio_store.known()
        except portfolio_store.StoreError:
            return []                            # routing: an unreadable store is no confirmed companies

    def _portfolio_turn(self, text):
        """Routing for one turn, in a worker thread: a Result, or None when this is not a portfolio question (or a
        weak match the model did not answer with a tool). Nothing is downloaded here: only confirmed companies are read.
        A near miss of "Sensex" is asked first, before any price is read (v0.2.74)."""
        if not settings.is_personal() or MAIL_WORDS.search(text.lower()):
            return None
        if portfolio_chat.near_sensex(text, self._portfolio_known()):
            return portfolio_chat.Result(reply=portfolio_chat.SENSEX_ASK[1 if portfolio_chat.hindi_question(text) else 0],
                                         table="", confirm=None, ask="sensex")
        recent = self.last_portfolio_at is not None and time.monotonic() - self.last_portfolio_at < PORTFOLIO_RECENT_SECONDS
        lone = portfolio_chat.lone_symbol(text, self._portfolio_known(), False)   # a recent turn is checked below, not here
        if lone is not None and lone[0].casefold() in self.declined_words:
            return None                          # a "no" before: ordinary talk, whatever came before
        if lone is not None and not recent:      # a lone symbol is asked first, never answered as a portfolio question
            word, _item = lone
            hindi = portfolio_chat.hindi_question(text)
            return portfolio_chat.Result(reply=portfolio_chat.symbol_ask(word, hindi), table="", confirm=None,
                                         ask="symbol", word=word)
        level = portfolio_chat.match(text, self._portfolio_known(), [], recent)
        if level is None:
            return None
        if level == "strong" and not portfolio_store.FILE.exists() and self._portfolio_backup_found():
            return portfolio_chat.Result(reply=_pick(RESTORE_ASK, portfolio_chat.hindi_question(text)), table="",
                                         confirm=None, ask="restore")      # offered before the answer; a Drive error is no offer
        return self._portfolio_run(text, level, _last_answer())

    def _portfolio_backup_found(self):
        """True when Drive holds a portfolio backup. A Drive error is not an offer: the question is just answered."""
        try:
            return portfolio_backup.remote() is not None
        except google_auth.GoogleError:
            return False

    def _portfolio_account_take(self, text, open_question):
        """The pending "Which demat account?" answer, read before any other branch. The slot is cleared whatever the
        words are. An answer is the four digits (ASCII or Devanagari), a stored account, or a stored broker name, and
        only while the slot is 60 seconds old at most. Returns the readback Result with the account set, or None (the
        words are a new request)."""
        pending, self.portfolio_pending = self.portfolio_pending, None
        if pending is None or not open_question:
            return None
        changes, hindi_flag, started = pending
        if time.monotonic() - started > PENDING_ACCOUNT_SECONDS or not _short_account_answer(text):
            return None                              # too old, or a sentence rather than an answer: a new request
        try:
            accounts = portfolio_store.accounts()
        except portfolio_store.StoreError:
            return None
        key = portfolio_change.account_from(text or "", accounts)
        if not key and re.fullmatch(r"\d{4}", (text or "").translate(DEVANAGARI_DIGITS).strip()):
            key = (text or "").translate(DEVANAGARI_DIGITS).strip()
        if not key:
            return None
        changes = [dataclasses.replace(change, account=key, account_name=accounts.get(key, ""))
                   if change.kind == "holding" and change.quantity is not None and not change.account else change
                   for change in changes]
        return portfolio_chat.Result(reply=portfolio_change.readback(changes, hindi_flag), table="", confirm=None,
                                     choices=[], changes=changes)

    def _cdsl_take(self, text, open_question):
        """The share count after "portfolio" for a demat company: (name, hindi) while the slot is open, else None.
        The slot is cleared whatever the words are; it counts for CDSL_SLOT_SECONDS. Another command ends it."""
        slot, self.cdsl_slot = self.cdsl_slot, None
        if slot is None or not open_question:
            return None
        name, hindi_flag, started = slot
        if time.monotonic() - started > CDSL_SLOT_SECONDS:
            return None
        if (cdsl_import.command(text or "") or private_items.phrase(wake.strip_name(text or "")) is not None
                or mute_command.phrase(text) is not None or portfolio_change.command(text or "") is not None
                or conversations.parse_command(text) is not None):
            return None
        return name, hindi_flag

    def _cdsl_label(self, name, item):
        """The company as it is said: "Bharat Electronics Limited (NSE:BEL)" once its symbol is known, else the name."""
        return f"{name} ({item.symbol})" if item is not None else name

    async def _cdsl_start(self, hindi):
        """"import demat mails": the Hello check when the private items are locked, then the one-time permission,
        then the scan. Nothing is read before the yes. Returns (reply, ask_id)."""
        self.cdsl_skipped.clear()
        self.cdsl_slot, self.cdsl_after = None, ""
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi), None
        if not portfolio_store.cdsl_allowed():
            ask_id = self.asks.open(self._with_print({"text": _pick(cdsl_import.ALLOW, hindi), "kind": "cdsl_allow",
                                                      "query": "", "context": "", "pending": None, "hindi": hindi}))
            return _pick(cdsl_import.ALLOW, hindi), ask_id
        return await self._cdsl_scan_and_ask(hindi)

    async def _cdsl_scan_and_ask(self, hindi):
        """Reads the CDSL mails (worker thread) and stores what they name; then the count and the first question.
        A mail the reader cannot parse is only counted by its date; a Google or store error is said as it is. Returns
        (reply, ask_id)."""
        try:
            found = await asyncio.to_thread(cdsl_import.scan)
            new = await asyncio.to_thread(portfolio_store.add_cdsl, found.mail_ids, found.companies)
        except (google_auth.GoogleError, portfolio_store.StoreError) as error:
            return str(error), None
        except Exception as error:      # only the type is logged: never a mail text or a company
            log.warning("Demat mail read stopped: %s", type(error).__name__)
            return _pick(cdsl_import.UNAVAILABLE, hindi), None
        lines = [_pick(cdsl_import.SUMMARY, hindi).format(mails=len(found.mail_ids), new=new)]
        if found.unreadable_dates:
            lines.append(_pick(cdsl_import.UNREAD, hindi).format(dates=", ".join(found.unreadable_dates)))
        next_line, ask_id = await self._cdsl_next(hindi)
        lines.append(next_line)
        return "\n".join(line for line in lines if line), ask_id

    async def _cdsl_next(self, hindi):
        """The question for the first waiting company not skipped this run: "{name}: watchlist or portfolio?", with no
        Yes or No. Its symbol comes from the local model and is checked against the quote sheet. Returns (line, ask_id);
        ("", None) when nothing may be asked (locked, or not a personal computer)."""
        if not private_items.GATE.unlocked() or not settings.is_personal():
            return "", None
        waiting = [(isin, name) for isin, name in portfolio_store.waiting_companies() if isin not in self.cdsl_skipped]
        if not waiting:
            return _pick(cdsl_import.NO_MORE, hindi), None
        isin, name = waiting[0]
        item = await asyncio.to_thread(cdsl_import.symbol_for, name)
        if not private_items.GATE.unlocked():      # locked during the lookup: no question is opened and no name is said
            return "", None
        if item is not None:
            item = dataclasses.replace(item, isin=isin)
        line = _pick(cdsl_import.QUESTION, hindi).format(name=self._cdsl_label(name, item))
        ask_id = self.asks.open(self._with_print({"text": line, "kind": "cdsl_company", "query": "", "context": "",
                                                  "pending": None, "hindi": hindi, "isin": isin, "name": name,
                                                  "instrument": item}))
        return line, ask_id

    def _line_ask_id(self, ask_id):
        """The id a line carries for its Yes and No buttons. A company question has none: its answer is a word."""
        open_ask = self.asks.current()
        if (ask_id is not None and open_ask is not None and open_ask["id"] == ask_id
                and open_ask["kind"] == "cdsl_company"):
            return None
        return ask_id

    async def _cdsl_answer(self, asked, word, hindi):
        """The word to "watchlist or portfolio?". stop keeps it waiting; anything locked or not personal saves nothing.
        neither and watchlist record the choice (watchlist sets the drop watch when a price is read); portfolio confirms
        the company and opens the 60-second slot for its share count. Then the next company is asked, except after
        portfolio. A store error is said as it is. Returns (reply, answered_by, shown, ask_id)."""
        instant = local_chat.route_label("instant")
        if word == "stop":
            return _pick(cdsl_import.STOPPED, hindi), instant, None, None
        if not private_items.GATE.unlocked() or not settings.is_personal():
            return _pick(cdsl_import.LOCKED, hindi), instant, None, None
        isin, name, item = asked["isin"], asked["name"], asked.get("instrument")
        label = self._cdsl_label(name, item)
        try:
            if word == "portfolio":
                if item is None:
                    self.cdsl_skipped.add(isin)
                    line = _pick(cdsl_import.NO_SYMBOL, hindi).format(name=name)
                else:
                    await asyncio.to_thread(portfolio_store.confirm, item)
                    await asyncio.to_thread(portfolio_store.choose, isin, "portfolio", item.symbol)
                    self.cdsl_slot = (item.name, hindi, time.monotonic())
                    asyncio.create_task(self._cdsl_slot_end(self.cdsl_slot))
                    return _pick(cdsl_import.HOW_MANY, hindi).format(name=label), instant, None, None
            elif word == "neither":
                await asyncio.to_thread(portfolio_store.choose, isin, "neither")
                line = _pick(cdsl_import.DROPPED, hindi).format(name=label)
            else:
                line = await self._cdsl_watch(isin, label, item, hindi)
        except portfolio_store.StoreError as error:
            return str(error), instant, None, None
        next_line, ask_id = await self._cdsl_next(hindi)
        return "\n".join(part for part in (line, next_line) if part), instant, None, ask_id

    async def _cdsl_watch(self, isin, label, item, hindi):
        """"watchlist": the company is followed. With a symbol and a usable price it gets the usual drop alert from that
        price; without either it is still followed and the alert is said to be unavailable. Then one backup."""
        await asyncio.to_thread(portfolio_store.choose, isin, "watchlist", item.symbol if item is not None else "")
        line = await self._cdsl_price_line(item, label, hindi)
        status, message = await asyncio.to_thread(portfolio_backup.backup)
        if status != "saved":
            line += "\n" + _backup_line(status, message, hindi)
        return line

    async def _cdsl_price_line(self, item, label, hindi):
        """Sets the drop watch from today's price when a usable one is read; returns the line that says so."""
        if item is None:
            return _pick(cdsl_import.NO_ALERT, hindi).format(name=label)
        try:
            found = await asyncio.to_thread(price_source.get, [item], portfolio_store.sheet_id())
        except google_auth.GoogleError:
            found = {}
        quote = found.get(item.symbol)
        if (quote is None or quote.status not in portfolio_change.USABLE_QUOTE or not quote.price or quote.price <= 0
                or quote.time is None):
            return _pick(cdsl_import.NO_ALERT, hindi).format(name=label)
        change = portfolio_change.Change("watch", item, drop=float(portfolio_change.DEFAULT_DROP),
                                         reference=float(quote.price), time=portfolio_change._clock(quote.time))
        await asyncio.to_thread(portfolio_change.apply, [change])
        return _pick(cdsl_import.WATCHING, hindi).format(name=label, price=f"{quote.price:,.2f}")

    async def _cdsl_slot_end(self, slot):
        """The 60 seconds after "portfolio" ran out with no share count: the next company is asked, if Friday can."""
        await asyncio.sleep(CDSL_SLOT_SECONDS)
        if self.cdsl_slot is not slot:
            return
        self.cdsl_slot = None
        if self.asks.current() is None and self._can_ask():
            line, ask_id = await self._cdsl_next(slot[1])
            if ask_id:
                asyncio.create_task(self._expire_ask(ask_id))
                await self._say_private(line, slot[1])

    def _portfolio_command(self, command, text, hindi_flag):
        """"backup portfolio" or "restore portfolio" (whole sentences). Returns (reply, ask_id). Backup needs the private
        items unlocked; restore asks a yes first (its yes checks the unlock)."""
        if command == "restore":
            # a local file exists: the question says it replaces this PC's portfolio, not that there is no backup here
            question = REPLACE_ASK if portfolio_store.FILE.exists() else RESTORE_ASK
            return _pick(question, hindi_flag), self._open_portfolio_restore("", hindi_flag)
        if not private_items.GATE.unlocked():
            return _pick(BACKUP_LOCKED, hindi_flag), None
        status, message = portfolio_backup.backup()
        return _backup_line(status, message, hindi_flag), None

    def _open_portfolio_restore(self, text, hindi_flag):
        """The yes or no question "restore from Drive?". Its text is the question it came with ("" for the command)."""
        return self.asks.open(self._with_print({"text": text, "query": "", "context": "", "pending": None,
                                                "hindi": hindi_flag, "kind": "portfolio_restore"}))

    def _portfolio_run(self, text, level, last_reply, hinglish=None):
        """One portfolio turn on the local model, whatever engine is selected. A Local failure is the reply: no other
        engine answers it. Returns a Result, or None for a weak match the model did not answer with a tool."""
        unlocked = private_items.GATE.unlocked()
        if hinglish is None:
            hinglish = portfolio_chat.hindi_question(text) or hindi.wants_hinglish(text, last_reply)
        try:
            return portfolio_chat.run(text, level, settings.local_model(), hinglish, unlocked)
        except local_chat.LocalError as error:
            return portfolio_chat.Result(reply=str(error), table="", confirm=None, choices=[])

    def _portfolio_confirmed(self, asked):
        """Saves the company the user confirmed, then answers the question it came with (worker thread). A store error
        is said plainly and nothing is answered. Returns (reply, answered_by, shown, the Result for any next ask)."""
        try:
            portfolio_store.confirm(asked["instrument"])
        except portfolio_store.StoreError as error:
            return str(error), None, None, None
        result = self._portfolio_run(asked["text"], "strong", _last_answer(), asked.get("hindi"))
        return result.reply, local_chat.route_label("local", settings.local_model()), _portfolio_shown(result), result

    def _portfolio_ask(self, text, result, hindi_flag):
        """Opens the yes or no question a portfolio Result asks, if any, and returns its id (None when it asks nothing).
        The question keeps the caller's print like the others. Nothing is read before its yes (v0.2.74)."""
        payload = {"text": text, "query": "", "context": "", "pending": None, "hindi": hindi_flag}
        if result is None:
            return None
        if result.ask == "account" and result.changes:     # "Which demat account?": the pending slot, 60 seconds
            self.portfolio_pending = (list(result.changes), hindi_flag, time.monotonic())
            return None
        if result.confirm is not None:             # "Do you mean X?": only yes saves the company
            payload.update(kind="portfolio_confirm", instrument=result.confirm)
        elif result.ask == "unlock":               # the private items: only a yes runs the Hello check
            payload.update(kind="unlock_confirm", origin="portfolio")
        elif result.ask == "sensex":               # "Did you mean Sensex?": only yes reads the SENSEX line
            payload.update(kind="sensex_confirm")
        elif result.ask == "symbol":               # "By 'BEL', do you mean the company?": only yes answers it as a portfolio turn
            payload.update(kind="symbol_confirm", word=result.word)
        elif result.ask == "restore":              # Drive has a backup and this PC none: only yes restores
            return self._open_portfolio_restore(text, hindi_flag)
        elif result.changes:                       # the read-back: only a yes saves all of it
            payload.update(kind="portfolio_change", changes=list(result.changes))
        else:
            return None
        return self.asks.open(self._with_print(payload))

    def _store_private_answer(self, reply, answered_by):
        """The assistant's line of a private answer, stored private (the question was stored when it was asked)."""
        conversations.append({"role": "assistant", "text": reply, "engine": "local", "model": answered_by or "",
                              "private": True})

    async def _portfolio_save(self, asked, yes, hindi_flag):
        """The yes to a proposed change: written only while the private items are unlocked, then backed up once. A
        backup that did not save is one more line. Returns (reply, answered_by, shown, ask_id)."""
        if not yes or not settings.is_personal():
            return _pick(NOT_SAVED, hindi_flag), None, None, None
        if not private_items.GATE.unlocked():           # locked since the question: nothing is written
            return _pick(LOCKED_NOT_SAVED, hindi_flag), None, None, None
        try:
            await asyncio.to_thread(portfolio_change.apply, asked["changes"])
        except portfolio_store.StoreError as error:
            return str(error), None, None, None
        except ValueError:
            return _pick(SAVE_FAILED, hindi_flag), None, None, None
        status, message = await asyncio.to_thread(portfolio_backup.backup)
        reply = _pick(SAVED_ON_PC, hindi_flag)
        if status != "saved":
            reply += "\n" + _backup_line(status, message, hindi_flag)
        return reply, local_chat.route_label("instant"), None, None

    async def _portfolio_restore_answer(self, asked, yes, hindi_flag):
        """The yes or no to "restore from Drive?". A yes checks the unlock, restores, then answers the question it came
        with (if any). A no answers that question as it stands. Returns (reply, answered_by, shown, ask_id)."""
        label = local_chat.route_label("local", settings.local_model())
        if not yes or not settings.is_personal():
            if not asked.get("text"):                   # the restore command: nothing else was asked
                return _pick(OKAY, hindi_flag), None, None, None
            outcome = await asyncio.to_thread(self._portfolio_run, asked["text"], "strong", _last_answer(), hindi_flag)
            return (outcome.reply, label, _portfolio_shown(outcome),
                    self._portfolio_ask(asked["text"], outcome, hindi_flag))
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi_flag), None, None, None
        try:
            count = await asyncio.to_thread(portfolio_backup.restore)
        except (portfolio_store.StoreError, google_auth.GoogleError) as error:
            return str(error), None, None, None
        restored = _pick(RESTORED, hindi_flag).format(count=count)
        if not asked.get("text"):
            return restored, local_chat.route_label("instant"), None, None
        outcome = await asyncio.to_thread(self._portfolio_run, asked["text"], "strong", _last_answer(), hindi_flag)
        return (restored + "\n" + outcome.reply, label, _portfolio_shown(outcome),
                self._portfolio_ask(asked["text"], outcome, hindi_flag))

    # ----- broker sync (brokers.py, broker_sync.py): a reply at once; the sign-in runs in the background -----
    async def _broker_request(self, key, hindi):
        """"sync upstox": the Hello check first, then the sign-in and read in the background. Returns the reply at once,
        so a turn never waits for a browser sign-in. One sign-in at a time. Nothing is saved here."""
        name = brokers.BROKERS[key].name
        if self._broker_task is not None and not self._broker_task.done():
            return f"{name} साइन-इन अभी चल रहा है।" if hindi else f"{name} sign-in is still waiting for the browser."
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi)
        if brokers.has_token(key):
            reply = f"{name} से होल्डिंग पढ़ रहा हूँ।" if hindi else f"Reading {name} holdings now."
        else:
            reply = f"{name} के पेज पर साइन इन करें, जो मैंने खोल दिया है।" if hindi \
                else f"Sign in on the {name} page I opened."
        self._broker_task = asyncio.create_task(self._broker_run(key, hindi))
        return reply

    async def _broker_run(self, key, hindi):
        """The background read: the sign-in, the holdings, then the read-back and a yes or no question. Nothing is
        saved here. Each failure is said with a private line; the message holds the step only."""
        cfg = brokers.BROKERS[key]
        try:
            rows = await asyncio.to_thread(brokers.fetch_holdings, key, webbrowser.open)
        except brokers.BrokerError as error:
            if error.step == "callback timeout":
                line = (f"{cfg.name} साइन-इन पाँच मिनट में पूरा नहीं हुआ। कुछ नहीं बदला।" if hindi
                        else f"{cfg.name} sign-in wasn't finished in five minutes. Nothing changed.")
            else:
                line = (f"{cfg.name} सिंक चरण {error.step} पर रुका। कुछ नहीं बदला।" if hindi
                        else f"{cfg.name} sync stopped at step {error.step}. Nothing changed.")
            await self._say_private(line, hindi)
            return
        except Exception as error:                  # only the type is logged, never a message
            log.error("Broker sync stopped: %s", type(error).__name__)
            await self._say_private(f"{cfg.name} sync stopped. Nothing changed.", hindi)
            return
        if not private_items.GATE.unlocked():     # locked again while the sign-in was open: no names, no numbers, no save
            line = (f"प्राइवेट आइटम अनलॉक करें, फिर कहें sync {key}।" if hindi
                    else f"Unlock private items, then say sync {key} again.")
            await self._say_private(line, hindi)
            return
        try:
            try:
                names = await asyncio.to_thread(self._quote_names, rows)
            except Exception:                       # no quote sheet: the symbol is the name
                names = {}
            sync = broker_sync.propose(rows, portfolio_store.holdings(), portfolio_store.levels(), cfg.name, names)
        except Exception as error:                  # a store or proposal error ends in the plain line, never silently
            log.error("Broker sync could not be read: %s", type(error).__name__)
            await self._say_private(f"{cfg.name} sync stopped. Nothing changed.", hindi)
            return
        if sync.same_as_typed:                      # a typed holding of the same share: first, is it this account?
            digits = sorted({held.account for held, _ in sync.same_as_typed})[0]
            question = (f"क्या खाता {digits} आपका {cfg.name} खाता है?" if hindi
                        else f"Is account {digits} your {cfg.name} account?")
            ask_id = self.asks.open(self._with_print({"text": question, "query": "", "context": "", "pending": None,
                                                      "hindi": hindi, "kind": "broker_duplicate", "sync": sync,
                                                      "key": key, "digits": digits}))
            await self._say_private(question, hindi, ask_id)
            return
        text = broker_sync.readback(sync, hindi)
        ask_id = self.asks.open(self._with_print({"text": text, "query": "", "context": "", "pending": None,
                                                  "hindi": hindi, "kind": "broker_save", "sync": sync, "key": key,
                                                  "drop_accounts": []}))
        await self._say_private(text, hindi, ask_id)

    # ----- broker reads by voice (broker_ask.py, broker_answers.py, broker_style.py) ---------------
    def _broker_style_now(self, one_off=None):
        return self.broker_style.current(datetime.now(), time.monotonic(), one_off=one_off, muted=self.muted)

    def _broker_style_command(self, command, hindi):
        hint = (" इसे Settings में Broker answers से भी बदल सकते हैं।" if hindi
                else " You can also change this in Settings, under Broker answers.")
        return self._broker_style_change(command, hindi) + hint

    def _broker_style_change(self, command, hindi):
        kind, value = command
        if kind == "style":
            self.broker_style.choose(value, datetime.now(), time.monotonic())
            return (f"ब्रोकर के जवाब अब {value}।" if hindi else f"Broker replies are {value} now.")
        if kind == "triggers":
            settings.save_trigger_news(value)
            if value:
                return "ट्रिगर होने पर बताऊँगी।" if hindi else "I'll tell you when a Zerodha trigger executes."
            return "ट्रिगर की खबर बंद।" if hindi else "I won't tell you about triggers."
        if kind in ("office", "hours"):
            _on, start, end = settings.office_hours()
            if kind == "hours":
                (start, end), value = value, True
            settings.save_office_hours(value, start, end)
            if not value:
                return "ऑफिस के समय भी बोलूँगी।" if hindi else "Office hours no longer silence broker replies."
            return (f"सोमवार से शुक्रवार, {start} से {end} तक ब्रोकर के जवाब चुप रहेंगे।" if hindi
                    else f"Broker replies are silent on weekdays from {start} to {end}.")
        settings.save_silent_with_others(value)
        if not value:
            return "और लोगों के होने पर भी बोलूँगी।" if hindi else "Others in the room no longer silence broker replies."
        if speakers.load(voicelock.MODEL_PATH.name) is None:
            return ("पहले मुझे आपकी आवाज़ सीखनी होगी: कहें meri awaaz yaad rakho।" if hindi
                    else "Saved, but I need to learn your voice first: say remember my voice.")
        return ("कोई और सुनाई दे तो ब्रोकर के जवाब चुप रहेंगे।" if hindi
                else "Broker replies are silent after I hear another voice.")

    async def _broker_read_turn(self, text, hindi):
        """(reply, silent) when the sentence is a broker read, else None and the turn goes on. The local model sees
        the sentence only."""
        stripped, one_off = broker_style.strip_one_off(wake.strip_name(text or ""))
        if not broker_ask.has_account_word(stripped):
            return None
        named = broker_ask.names_broker(stripped)

        def say(english, hindi_line):
            return (hindi_line if hindi else english), self._broker_style_now(one_off) == "silent"

        if not settings.understand_wordings():
            return say('Broker reads need "Understand other wordings" turned on in Settings.',
                       'ब्रोकर पढ़ने के लिए Settings में "Understand other wordings" चालू करें।') if named else None
        ask = await asyncio.to_thread(broker_ask.pick, stripped)
        if ask is None:
            return None
        if ask == "skipped":
            return say("I can't work out which broker read you mean right now.",
                       "अभी समझ नहीं पा रही कि ब्रोकर से क्या पढ़ना है।") if named else None
        if ask.topic == "change":
            return say("I can only read your broker account.",
                       "मैं आपका ब्रोकर खाता सिर्फ़ पढ़ सकती हूँ।") if named else None
        keys = broker_ask.brokers_for(ask, [key for key in brokers.BROKERS if brokers.has_token(key)])
        if keys == "say which":
            return say("Say which: Upstox or Zerodha.", "बताइए: Upstox या Zerodha।")
        if keys == "lacks":
            have = brokers.BROKERS[broker_ask.HAS[ask.topic][0]].name
            lacking = brokers.BROKERS[ask.broker].name
            what = "IPOs" if ask.topic.startswith("ipo") else "that"
            return say(f"{lacking} has no {what} here. Ask about {have}.",
                       f"{lacking} में यह नहीं है। {have} के बारे में पूछें।")
        if self._broker_task is not None and not self._broker_task.done():
            return say("A broker request is still running.", "एक ब्रोकर अनुरोध अभी चल रहा है।")
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi), self._broker_style_now(one_off) == "silent"
        lowered = stripped.lower()
        status = "upcoming" if any(word in lowered for word in ("upcoming", "aane wale", "आने वाले")) else "open"
        signed_out = [brokers.BROKERS[key].name for key in keys if not brokers.has_token(key)]
        if signed_out and self._price_signin_task is not None and not self._price_signin_task.done():
            return _pick(broker_sync.SIGNIN_PENDING, hindi), self._broker_style_now(one_off) == "silent"
        names = " and ".join(brokers.BROKERS[key].name for key in keys)
        reply = (say(f"Sign in on the {signed_out[0]} page I opened.",
                     f"{signed_out[0]} के पेज पर साइन इन करें, जो मैंने खोल दिया है।") if signed_out
                 else say(f"Reading {names} now.", f"{names} से पढ़ रही हूँ।"))
        self._broker_task = asyncio.create_task(self._broker_read_run(ask, keys, status, hindi, one_off))
        return reply

    async def _broker_read_run(self, ask, keys, status, hindi, one_off):
        """The background reads: sign-in if needed, then the answer. Nothing is stored; errors name the step only."""
        for key in keys:
            name = brokers.BROKERS[key].name
            try:
                if not brokers.has_token(key):
                    self._signing_in.add(key)
                read = await asyncio.to_thread(brokers.fetch_read, key, ask.topic, webbrowser.open, status=status,
                                               name=ask.name)
            except brokers.BrokerError as error:
                if error.step == "callback timeout":
                    line = (f"{name} साइन-इन पाँच मिनट में पूरा नहीं हुआ।" if hindi
                            else f"{name} sign-in wasn't finished in five minutes.")
                elif error.step == "ipo name":
                    line = ("कौन सा IPO? खुले या आने वाले IPO का पूरा नाम बताइए।" if hindi
                            else "Which IPO? Say the name of one that is open or upcoming.")
                else:
                    line = f"{name} चरण {error.step} पर रुका।" if hindi else f"{name} stopped at step {error.step}."
                await self._say_broker(line, [], [], one_off)
                continue
            except Exception as error:                  # only the type is logged, never a message
                log.error("Broker read stopped: %s", type(error).__name__)
                await self._say_broker(f"{name} stopped.", [], [], one_off)
                continue
            finally:
                self._signing_in.discard(key)
            if not private_items.GATE.unlocked():       # locked while the sign-in was open: no names, no numbers
                await self._say_broker("प्राइवेट आइटम अनलॉक करें, फिर दोबारा पूछें।" if hindi
                                       else "Unlock private items, then ask again.", [], [], one_off)
                return
            try:
                got = broker_answers.answer(name, ask.topic, read, hindi, status=status)
            except Exception as error:
                if not isinstance(error, broker_answers.Unreadable):
                    log.error("Broker answer stopped: %s", type(error).__name__)
                await self._say_broker(f"{name} का जवाब मैं पढ़ नहीं पाई।" if hindi
                                       else f"{name} sent something I couldn't read.", [], [], one_off)
                continue
            await self._say_broker(got.total, got.rows, got.shown, one_off)

    async def _say_broker(self, total, rows, shown, one_off=None):
        """A private line with every row; spoken by the reply type, once Friday is free. Never stored."""
        await self.say_line("friday", "\n".join([total, *shown]))
        style = self._broker_style_now(one_off)
        if style == "silent" or self.pause_hold:
            return
        for _ in range(150):                            # up to 30 seconds for the turn or the speech before it
            if self.is_idle():
                break
            await asyncio.sleep(0.2)
        style = self._broker_style_now(one_off)
        if (not private_items.GATE.unlocked() or style == "silent"
                or not self.is_idle() or self.muted or self.pause_hold):
            return
        self.busy = True
        try:
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, " ".join([total, *rows]) if style == "full" else total)
        finally:
            self.busy = False
        await self.set_state("idle")

    def _note_voice(self, audio):
        """"Silent when others are here": a clip the wake listening heard that is not the owner's voice. Only the
        time is kept."""
        if not settings.silent_with_others():
            return
        embed, print_ = self._speaker_embedder(), speakers.load(voicelock.MODEL_PATH.name)
        if embed is None or print_ is None:
            return
        score = speakers.clip_score(embed, audio, talk.SAMPLE_RATE, print_)
        if score is not None and score < voicelock.WAKE_THRESHOLD:
            self.broker_style.note_other_voice(time.monotonic())

    async def _trigger_step(self, now=None, mono=None):
        """The trigger pass: held lines first once unlocked, then (weekdays, market hours, every five minutes) one read
        of GTTs and alerts with the live sign-in. No sign-in page opens here; with none, the sign-in may be asked for
        once a day when Zerodha holdings are synced."""
        now = datetime.now() if now is None else now
        mono = time.monotonic() if mono is None else mono
        if not settings.is_personal() or not settings.trigger_news():
            return
        if self._trigger_waiting and private_items.GATE.unlocked() and self.is_idle() and not self.pause_hold:
            waiting, self._trigger_waiting = self._trigger_waiting, []
            await self._say_broker(" ".join(waiting), [], [])
        if not broker_watch.due(now, self._trigger_at, mono):
            return
        self._trigger_at = mono
        if not brokers.has_token("zerodha"):
            await self._ask_trigger_signin(now)
            return

        def no_browser(_url):
            raise brokers.BrokerError("sign-in needed")

        try:
            gtts = await asyncio.to_thread(brokers.fetch_read, "zerodha", "gtt", no_browser)
            alerts = await asyncio.to_thread(brokers.fetch_read, "zerodha", "alerts", no_browser)
            lines = broker_watch.news(gtts, alerts, self._trigger_told, now.date().isoformat(), False)
        except Exception as error:                    # only the type is logged; the next pass tries again
            log.error("Trigger check stopped: %s", type(error).__name__)
            return
        if not lines:
            return
        if not private_items.GATE.unlocked():
            self._trigger_waiting.extend(lines)
            await self._say_broker("Zerodha has an update on your triggers.", [], [])
            return
        await self._say_broker(" ".join(lines), [], [])

    async def _ask_trigger_signin(self, now):
        today = now.date().isoformat()
        if settings.price_signin_day() == today or self.asks.current() is not None or not self._can_ask():
            return
        try:
            synced = any(held.account == "Zerodha" for held in portfolio_store.holdings())
        except portfolio_store.StoreError:
            return
        if not synced:
            return
        settings.save_price_signin_day(today)
        text = "Shall I open the Zerodha sign-in to watch your triggers today?"
        ask_id = self.asks.open(self._with_print({"text": text, "kind": "price_signin", "query": "", "context": "",
                                                  "pending": None, "hindi": False}))
        asyncio.create_task(self._expire_ask(ask_id))
        await self._say_private(text, False, ask_id)

    def _quote_names(self, rows):
        """One quote-sheet read for every row with no company name: symbol to the sheet's name."""
        symbols = sorted({row.symbol for row in rows if row.symbol and not row.company})
        if not symbols:
            return {}
        found = quotes.get(symbols, portfolio_store.sheet_id())
        return {symbol: quote.name for symbol, quote in found.items() if quote is not None and quote.name}

    # ----- learning from Chrome searches (browsing_learn.py): the loop, the word answer, the private phrases, Settings
    async def browsing_loop(self):
        """One tick a minute. A tick never ends the loop: its errors are logged by type name only."""
        while True:
            await self._browsing_tick()
            await asyncio.sleep(BROWSING_TICK_SECONDS)

    async def _browsing_tick(self):
        """Reads Chrome visits when due (in a thread). Then asks one topic only when private items are open, Friday is
        idle, not muted or paused, no other question is open and browsing is on and not paused."""
        try:
            now = time.time()
            if await asyncio.to_thread(browsing_learn.due, now):
                await asyncio.to_thread(browsing_learn.run, now)
            if not self._browsing_may_ask():
                return
            name = await asyncio.to_thread(browsing_learn.next_question, datetime.now().date().isoformat())
            if not name:
                return
            if not self._browsing_may_ask():         # something came up while the thread ran: ask no one, undo the mark
                await asyncio.to_thread(kb_store.browse_set, name, "waiting", asked_day="")
                return
            line = BROWSING_ASK.format(name=name)
            ask_id = self.asks.open(self._with_print({"text": line, "kind": "browsing", "query": "", "context": "",
                                                      "pending": None, "name": name}))
            try:
                await self._say_private(line, False)     # private: never stored, never logged; no Yes/No, a word answers
            finally:
                asyncio.create_task(self._expire_ask(ask_id))     # even when speaking fails, the question expires
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("Browsing not checked this time: %s", type(error).__name__)

    def _browsing_may_ask(self):
        """True when browsing is on and not paused, no other question is open, private items are open, Friday is idle,
        not muted and not on hold."""
        cfg = settings.browsing()
        return (cfg["on"] and not cfg["paused"] and self.asks.current() is None
                and private_items.GATE.unlocked() and self.is_idle() and not self.muted and not self.pause_hold)

    def _browsing_answer(self, asked, word):
        """The word to "Do you know it now, or still learning?": know, learning or forget. Nothing is saved while locked."""
        if not private_items.GATE.unlocked():
            return "Private items are locked, so I didn't save that."
        name = asked.get("name", "")
        if not browsing_learn.answer(name, word):
            return "I don't have that topic any more."
        if word == "know":
            return f"Saved: you know {name}."
        if word == "learning":
            return f"Saved: you're still learning {name}."
        return f"Okay, I've dropped {name}."

    def _browsing_command(self, command):
        """"pause" or "resume" (a short line), "forget" (all learned from browsing) or "list" (needs private items open)."""
        cfg = settings.browsing()
        if command in ("pause", "resume"):
            if not cfg["on"]:
                return BROWSING_OFF
            settings.save_browsing(paused=command == "pause")
            return "Okay. I've paused learning from browsing." if command == "pause" else "Okay. I'm learning from browsing again."
        if command == "forget":
            browsing_learn.forget_all()
            return "I've forgotten what I learned from browsing."
        gate = private_items.GATE
        if not (gate.unlocked() or gate.unlock(self.PRIVATE_PROMPT) == "verified"):
            return "Private items are locked, so I can't say."
        return browsing_learn.summary()

    def browsing_message(self, error=None):
        cfg = settings.browsing()
        message = {"type": "browsing", "on": cfg["on"], "chrome_profile": cfg["chrome_profile"],
                   "chrome_profiles": cfg["chrome_profiles"], "profiles": browsing_history.profiles(),
                   "profile_choices": browsing_history.all_profiles(), "mode": cfg["mode"], "paused": cfg["paused"],
                   "skip_sites": cfg["skip_sites"], "work": settings.profile() == "work"}
        if error:
            message["error"] = error
        return message

    def browsing_save(self, changes):
        """Saves the browsing keys in changes. Turning it on needs a profile; a ValueError is the error text."""
        given = {key: value for key, value in changes.items() if key in settings.BROWSING_CHANGES}
        current = settings.browsing()
        if "chrome_profiles" in given:
            selected = given["chrome_profiles"]
        elif "chrome_profile" in given:
            selected = [given["chrome_profile"]] if given["chrome_profile"] else []
        else:
            selected = current["chrome_profiles"]
        if given.get("on") is True and not selected:
            return self.browsing_message(error="Choose a Chrome profile first.")
        try:
            settings.save_browsing(**given)
        except ValueError as error:
            return self.browsing_message(error=str(error))
        return self.browsing_message()

    def browsing_forget(self):
        browsing_learn.forget_all()
        return self.browsing_message()

    async def _say_private(self, text, hindi, ask_id=None):
        """A sync result: a private line on the screen, with Yes and No on it when it asks. Never stored, never an
        announcement. Spoken only when Friday is idle, not muted and not paused; otherwise it is shown only."""
        await self.say_line("friday", text, ask_id=ask_id)
        if self.muted or self.pause_hold or not self.is_idle() or self._broker_style_now() == "silent":
            return
        self.busy = True
        try:
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, text)
        finally:
            self.busy = False
        await self.set_state("idle")

    async def _broker_answer(self, asked, yes, hindi):
        """The yes or no to "Is account 1234 your Upstox account?" (yes drops the typed duplicates), then the read-back
        and its save question. Or the yes to the save: the Hello check, the one write, then one backup."""
        if asked["kind"] == "broker_duplicate":
            drop = [asked["digits"]] if yes else []      # only the account the question named may lose its rows
            text = broker_sync.readback(asked["sync"], hindi, drop_accounts=drop)
            ask_id = self.asks.open(self._with_print({"text": text, "query": "", "context": "", "pending": None,
                                                      "hindi": hindi, "kind": "broker_save", "sync": asked["sync"],
                                                      "key": asked["key"], "drop_accounts": drop}))
            return text, local_chat.route_label("instant"), None, ask_id
        if not yes or not settings.is_personal():
            return _pick(NOT_SAVED, hindi), None, None, None
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi), None, None, None
        cfg = brokers.BROKERS[asked["key"]]
        when = time.strftime("%Y-%m-%d %H:%M")
        try:
            await asyncio.to_thread(portfolio_store.apply_sync, cfg.name, asked["sync"],
                                    list(asked.get("drop_accounts") or []), when)
        except portfolio_store.StoreError as error:
            return str(error), None, None, None
        status, message = await asyncio.to_thread(portfolio_backup.backup)
        reply = (f"{cfg.name} के होल्डिंग इस PC पर सेव हो गए, {when} तक।" if hindi
                 else f"{cfg.name} holdings saved on this PC, as of {when}.")
        if status != "saved":
            reply += "\n" + _backup_line(status, message, hindi)
        return reply, local_chat.route_label("instant"), None, None

    async def _portfolio_answer(self, asked, answer):
        """The yes or no to a portfolio question: "Do you mean X?", "Unlock private items?", "Did you mean Sensex?",
        "Save this change?" or "Restore from Drive?". Returns (reply, answered_by, shown, ask_id). Only a yes runs
        anything; a verified Hello check is the only way private items are read (v0.2.74)."""
        yes = answer == "yes"
        hindi_flag = bool(asked.get("hindi"))
        kind = asked["kind"]
        if kind == "price_alert":                      # "Shall I tell you?": yes, short, silent or no (portfolio_alerts)
            return await self._alert_answer(answer, hindi_flag)
        if kind == "news_escalate":                    # "Claude, ChatGPT or self?" about an unclear filing
            return await self._news_escalate_answer(asked, answer)
        if kind == "price_broker":                     # the choice: only a use command chooses; yes or no changes nothing
            reply = broker_sync.CHOICE_SAY if yes else broker_sync.CHOICE_NO
            return _pick(reply, hindi_flag), local_chat.route_label("instant"), None, None
        if kind == "price_signin":                     # "Shall I open the Zerodha sign-in for today's prices?"
            if not yes:
                return _pick(broker_sync.SIGNIN_NO, hindi_flag), local_chat.route_label("instant"), None, None
            return await self._price_signin_now(hindi_flag), local_chat.route_label("instant"), None, None
        if kind == "browsing":                         # the word to "Do you know it now, or still learning?"
            reply = await asyncio.to_thread(self._browsing_answer, asked, answer)
            return reply, local_chat.route_label("instant"), None, None
        if kind == "cdsl_allow":                       # "Friday will read only CDSL mails ... Allow?": only a yes reads
            if not yes or not settings.is_personal():
                return _pick(cdsl_import.NOT_ALLOWED, hindi_flag), local_chat.route_label("instant"), None, None
            if not private_items.GATE.unlocked():
                result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
                if result != "verified":
                    return private_items.reply("unlock", result, hindi_flag), None, None, None
            await asyncio.to_thread(portfolio_store.allow_cdsl)
            reply, ask_id = await self._cdsl_scan_and_ask(hindi_flag)
            return reply, local_chat.route_label("instant"), None, ask_id
        if kind == "cdsl_company":                     # watchlist, portfolio, neither or stop: a word, not a yes
            return await self._cdsl_answer(asked, answer, hindi_flag)
        if kind == "portfolio_change":
            reply, answered_by, shown, ask_id = await self._portfolio_save(asked, yes, hindi_flag)
            names = [change.item.name for change in asked["changes"]]
            if self.cdsl_after and ask_id is None and self.cdsl_after in names:
                self.cdsl_after = ""                   # a demat company's save is answered: the next is asked
                line, ask_id = await self._cdsl_next(hindi_flag)
                reply = "\n".join(part for part in (reply, line) if part)
            return reply, answered_by, shown, ask_id
        if kind == "portfolio_restore":
            return await self._portfolio_restore_answer(asked, yes, hindi_flag)
        if kind in ("broker_duplicate", "broker_save"):
            return await self._broker_answer(asked, yes, hindi_flag)
        if kind == "symbol_confirm":
            if not yes or not settings.is_personal():      # no: the sentence is ordinary talk, and the word is not asked again
                self.declined_words.add(asked["word"].casefold())
                return await self._chat_answer(asked)
            outcome = await asyncio.to_thread(self._portfolio_run, asked["text"], "strong", _last_answer(), hindi_flag)
            return (outcome.reply, local_chat.route_label("local", settings.local_model()), _portfolio_shown(outcome),
                    self._portfolio_ask(asked["text"], outcome, hindi_flag))
        if kind == "portfolio_confirm":
            if not yes or not settings.is_personal():
                return "Not added.", None, None, None
            reply, answered_by, shown, result = await asyncio.to_thread(self._portfolio_confirmed, asked)
            return reply, answered_by, shown, self._portfolio_ask(asked["text"], result, hindi_flag)
        if kind == "sensex_confirm":
            if not yes:
                return ("ठीक है।" if hindi_flag else "Okay."), None, None, None
            result = await asyncio.to_thread(portfolio_chat.sensex)
            return result.reply, local_chat.route_label("instant"), _portfolio_shown(result), None
        # unlock_confirm
        if not yes or not settings.is_personal():
            return private_items.reply("unlock", "cancelled", hindi_flag), None, None, None
        await self.set_state("working")
        result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
        if result != "verified":
            return private_items.reply("unlock", result, hindi_flag), None, None, None
        if asked.get("origin") == "chat":          # the general question: answered now, with the gate open
            return await self._chat_answer(asked)
        outcome = await asyncio.to_thread(self._portfolio_run, asked["text"], "strong", _last_answer(), hindi_flag)
        return (outcome.reply, local_chat.route_label("local", settings.local_model()), _portfolio_shown(outcome),
                self._portfolio_ask(asked["text"], outcome, hindi_flag))

    async def _chat_answer(self, asked):
        """The general question that needed private items, answered once the Hello check passed (the gate is open, so
        the unlock tool is not offered again). Returns (reply, answered_by, shown, ask_id)."""
        turn, error = await asyncio.to_thread(self._ask_local, asked["text"])
        if error is not None:
            return error, None, None, None
        if turn.pending is not None:               # ask mode: a web search needs a yes first
            ask_id = self._open_ask(asked["text"], "local", turn.pending.query, pending=turn.pending)
            return websearch.question(turn.pending.query), local_chat.route_label("local", settings.local_model()), None, ask_id
        if turn.reply is None:
            return "The local model gave no answer. Try again.", None, None, None
        label = local_chat.route_label("local", settings.local_model()) + (websearch.SEARCHED_LABEL if turn.searches else "")
        shown = research.transcript_text(turn.reply, turn.sources) if turn.sources else None
        return turn.reply, label, shown, None

    def _store_portfolio(self, question, reply, answered_by, started, browsed=False):
        """A portfolio turn is stored private on both sides. It is never logged, put in the daily note or sent on.
        browsed marks the turns so that no later request offers a web search while they are in the history."""
        extra = {"browsed": True} if browsed else {}
        conversations.append({"role": "user", "text": question, "engine": "local", "model": "", "private": True, **extra},
                             now=started)
        conversations.append({"role": "assistant", "text": reply, "engine": "local", "model": answered_by or "",
                              "private": True, **extra})

    def start_research(self, topic):
        """Run one research in a thread. The answer is announced when it finishes; the user is not kept waiting."""
        search, refine = settings.research_search_model(), settings.research_refine_model()
        label = local_chat.route_label("research", f"{search}|{refine}")   # both models, shown on the result line
        self.sessions.start_research(search)
        conv_id = conversations.current()["id"]      # the conversation that asked: the result is stored there

        def record(model, tokens_in, tokens_out):
            usage_log.record("ollama", model, "research", session="research",
                             tokens_in=tokens_in, tokens_out=tokens_out)

        def work():
            try:
                text, sources = research.run(topic, record=record)
                self.sessions.finish_research(True)
                self.loop.call_soon_threadsafe(self._queue_announcement, "Research",
                                               research.transcript_text(text, sources), True,
                                               research.speech_text(text), label, conv_id)
            except research.ResearchError as error:
                self._research_failed(str(error), conv_id)
            except Exception as error:
                log.warning("Research failed: %s", type(error).__name__)   # never the topic or results
                self._research_failed("Research failed.", conv_id)

        threading.Thread(target=work, daemon=True).start()

    def _research_failed(self, message, conv_id=None):
        self.sessions.finish_research(False)
        self.loop.call_soon_threadsafe(self._queue_announcement, "Research", message, False, message, None, conv_id)

    def wake_calendar(self):
        """Asks calendar_sync_loop to sync now. Never blocks, and is safe from any thread."""
        loop = self.loop
        if loop is None or self.calendar_wake is None:
            return
        try:
            loop.call_soon_threadsafe(self.calendar_wake.set)
        except RuntimeError:                  # the loop has already closed: the next start syncs
            pass

    async def calendar_sync_loop(self):
        """Copies reminders to the Friday calendar every 60 seconds, and at once when wake_calendar() is called. The sync
        runs in a thread; an error is logged and the loop carries on."""
        while True:
            try:
                await asyncio.wait_for(self.calendar_wake.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                raise
            self.calendar_wake.clear()
            try:
                before = memory.directives()
                await asyncio.to_thread(calendar_sync.sync)
                if memory.directives() != before:      # the sync added, renamed or ticked a task: the HUD follows
                    await self.send({"type": "panels", "data": memory.panels()})
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("Calendar sync error, carrying on: %s", self._safe(error))

    async def sessions_loop(self):
        """Push the Sessions list when it changes. take_update() keeps it to at most 4 a second."""
        while True:
            try:
                items = self.sessions.take_update()
                if items is not None:
                    await self.send({"type": "sessions", "items": items})
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("Sessions update error, carrying on: %s", self._safe(error))
            await asyncio.sleep(0.1)

    def is_idle(self):
        """True when Friday is free to speak: no turn, no listening, no speech, no hold."""
        return (self.state == "idle" and not self.busy and not self.stream and not self.wake_recording
                and not self.interrupt_pending and not self.hold.is_set())

    async def _announce_due_reminders(self):
        """Show, chime and say the reminders that are due. Each one is taken off the list once it is on screen,
        so a failed speech is not repeated on the next pass. A failure is logged and never stops the loop."""
        due = reminders.due()
        if not due:
            return
        lines, spoken = reminders.announcement(due, time.time())
        ids = [item["id"] for item in due]
        self.busy = True
        try:
            try:
                for line in lines:
                    await self.say_line("friday", line)
                await self.send({"type": "toast", "text": "; ".join(lines)})
                if settings.sounds():
                    await asyncio.to_thread(sounds.ready)
            finally:
                reminders.remove(ids)
                self.reminder_due = False
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, spoken)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.error("Reminder announcement error, carrying on: %s", self._safe(error))
        finally:
            self.busy = False
        await self.set_state("idle")

    def _medicine_asked(self, reply):
        """Keeps the registration question a reply asks, so the next sentence (within 60 s) is its answer."""
        if reply is not None and reply.wait is not None:
            self._medicine_wait = (reply.wait, time.time())
            self._medicine_spoken = reply.text
            self._medicine_asked_at = time.time()
        return reply

    async def _medicine_turn(self, text, in_hindi):
        """The medicine Reply for a turn, or None when the text is not a medicine sentence. An open registration question
        takes the next sentence unless that sentence is a command or a question (medicines.ends_wait). Everyone's
        records need Windows Hello, as private items do; a damaged medicines file gives its message as the reply."""
        wait, self._medicine_wait = self._medicine_wait, None
        if wait is not None and time.time() - wait[1] <= 60 and not await asyncio.to_thread(medicines.ends_wait, text, wait[0].step):
            return self._medicine_asked(await asyncio.to_thread(medicines.answer, wait[0], text, time.time()))
        try:
            reply = self._medicine_asked(await asyncio.to_thread(medicines.handle, text, time.time()))
            if reply is not None and reply.needs_unlock:
                if not private_items.GATE.unlocked():
                    result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
                    if result != "verified":
                        return medicines.Reply(private_items.reply("unlock", result, in_hindi))
                return medicines.Reply(await asyncio.to_thread(medicines.records, reply.scope, time.time(),
                                                               medicines.lang_of(text)))
            return reply
        except medicines.StoreError:
            return medicines.Reply(medicines.unreadable(medicines.lang_of(text)))

    def _medicine_barge(self, text):
        """A voice turn heard while Friday speaks that is a medicine answer ("haan", "Papa, dawai le li?", her own
        question heard back): medicines.handle with spoken_over=True records nothing and no model is called. True
        when the turn was one of these (it is dropped)."""
        if not (self._medicine_speaking or time.time() - self._medicine_asked_at <= 10):
            return False                              # not over Friday's own medicine question: an old barge-in path
        if medicines.is_answer(text):
            try:
                medicines.handle(text, time.time(), spoken_over=True)
            except medicines.StoreError:
                pass
            return True
        return medicines.is_echo(text, self._medicine_spoken)   # her own question heard back: nothing recorded

    def _someone_here(self, now):
        """Someone is at the computer: keyboard or mouse input in the last PRESENT_SECONDS, or a request to Friday."""
        return presence.idle_seconds() < presence.PRESENT_SECONDS or now - self.last_request_at < presence.PRESENT_SECONDS

    async def _medicine_step(self, now=None):
        """The medicine pass, at most every MEDICINE_EVERY seconds. The doses are brought up to date even when nobody is
        here. When someone is here and Friday is idle and not paused: the missed news is said first (each once), else the
        next question, which marks it asked and opens the follow-up window. Lines are shown and not stored, and spoken
        unless muted. A StoreError is said once and does not stop anything else."""
        now = time.time() if now is None else now
        if now - self._medicine_at < MEDICINE_EVERY:
            return
        self._medicine_at = now
        try:
            await asyncio.to_thread(medicines.tick, now)
            self._medicine_error_said = False
            if not (self.is_idle() and not self.pause_hold and self._someone_here(now)):
                return
            if self._question_open() or self.follow_pending:
                return                                # another question is open, or a follow-up is due: "haan" is theirs
            news = await asyncio.to_thread(medicines.owner_news, now)
            if news:
                for message, dose_ids in news:
                    await self._say_private(message, False)
                    await asyncio.to_thread(medicines.news_told, dose_ids)
                return
            ask = await asyncio.to_thread(medicines.next_ask, now)
            if ask is not None:
                self._medicine_asked_at, self._medicine_speaking = now, True
                self._medicine_spoken = ask.text
                try:
                    await self._say_private(ask.text, False)
                finally:
                    self._medicine_speaking = False
                if ask.kind == "remind":                  # a line only: no answer is waited for
                    await asyncio.to_thread(medicines.reminded, ask.dose_ids, now)
                    return
                if ask.kind == "when":                    # "dawai kitne baje li?": a time for two minutes
                    await asyncio.to_thread(medicines.when_asked, ask.dose_ids, now)
                else:
                    await asyncio.to_thread(medicines.asked, ask.dose_ids, now)
                if settings.follow_up() and not self.muted:
                    self.follow_pending = True            # as after a spoken reply: "haan" needs no wake name
                    asyncio.create_task(self._open_follow_up())
        except medicines.StoreError as error:
            if not self._medicine_error_said:
                self._medicine_error_said = True
                await self._say_private(str(error), False)

    async def announce_loop(self):
        """Say out loud when a background task finishes, or a reminder is due. Waits until Friday is idle, so it
        never talks over you."""
        while True:
            try:
                self.reminder_due = bool(reminders.due())    # the wake listener reads this and lets the microphone go
                idle = self.is_idle()
                if self.command_line_due and idle:
                    self.command_line_due = False            # the command card's line: said only if still open
                    if self.commands.is_open():
                        self.busy = True
                        try:
                            await self.set_state("speaking")
                            await asyncio.to_thread(self.speak_reply, commandapproval.COMMAND_LINE)
                        finally:
                            self.busy = False
                        await self.set_state("idle")
                    continue
                if idle and reminders.due() and not self.pause_hold:
                    await self._announce_due_reminders()
                    continue
                await self._medicine_step()                      # medicines: the news, then the next question (every 15 s)
                if self._trigger_task is None or self._trigger_task.done():      # a slow broker never holds the loop
                    self._trigger_task = asyncio.create_task(self._trigger_step())
                await self._pause_check()                        # the user is finished: the kept part is said
                if not self.announcements or not idle or self.pause_hold:
                    await asyncio.sleep(0.5)
                    continue
                name, text, ok, speak, model, conv_id = self.announcements.pop(0)
                self.busy = True                                       # a yes/no or a request waits until this is said
                try:
                    # the result is stored as the reply to the request that started it (research or task), in the
                    # conversation that asked, even when another one is current now
                    if name != FIRST_LOOK_NAME:      # the first look's line is never stored (it counts mail)
                        conversations.append({"role": "assistant", "text": text if speak is not None else f"[{name}] {text}",
                                              "engine": "research" if speak is not None else "task", "model": model or ""},
                                             conv_id=conv_id)
                    if speak is not None:                              # research: full text shown, the answer alone spoken
                        spoken = speak
                        await self.say_line("friday", text, model=model)
                    else:
                        if ok:
                            spoken = f"Background task {name} has finished. {talk.clean_for_speech(text)}"
                        else:
                            spoken = f"Background task {name} has finished with an error."
                        await self.say_line("friday", f"[{name}] {text}")  # full text in the transcript, before speech
                    await self.set_state("speaking")
                    await asyncio.to_thread(self.speak_reply, spoken)
                finally:
                    self.busy = False
                await self.set_state("idle")
            except asyncio.CancelledError:
                raise
            except Exception as error:                   # one failed announcement must not stop the rest
                log.error("Announcement error, carrying on: %s", self._safe(error))
                await self.set_state("idle")
                await asyncio.sleep(1)

    # ----- price alerts (portfolio_alerts.py): checked here, asked first, no model -----
    _alert_last = None           # when the last price check ran; None after a start, so the first check is at once
    _alert_closing_day = ""      # the day the closing check was tried: one try a day
    _price_signin_task = None    # the background Zerodha sign-in opened by "login zerodha" or a yes (one at a time)

    async def alert_loop(self):
        """Watches the portfolio's levels (portfolio_alerts.py): a check every 300 s in market hours, one at start-up,
        and the closing line once after 15:30. Prices come only from price_source. Nothing here calls a model."""
        while True:
            try:
                await self._alert_tick()
            except asyncio.CancelledError:
                raise
            except Exception as error:               # the type only: the text can name a company
                log.error("Price alert check stopped: %s", type(error).__name__)
            await asyncio.sleep(ALERT_TICK_SECONDS)

    async def _alert_tick(self):
        """One look at the clock: a price check when one is due, the closing check after 15:30, then the question if
        anything new is waiting. A guest profile watches nothing."""
        if not settings.is_personal():
            return
        moment = portfolio_alerts.now()
        local = quotes._ist(moment)
        today = local.date().isoformat()
        watches, levels = portfolio_store.watches(), portfolio_store.levels()
        state = portfolio_store.alert_state()
        first = self._alert_last is None          # the first check after start: outside market hours too, closed quotes too
        checking = first or portfolio_alerts.due(moment, self._alert_last)
        window = bool(watches) and self._alert_closing_day != today and portfolio_alerts.closing_due(
            moment, state.get("closed_on", ""), True)
        if checking:
            self._alert_last = moment
        if window:
            self._alert_closing_day = today
        targets = portfolio_alerts.targets(watches, levels)
        symbols = list(dict.fromkeys([t.symbol for t in targets] + list(watches)))
        if symbols and (checking or window):
            table = await self._alert_prices(symbols)
            if checking:
                if table is None or not any(q.price is not None for q in table.values()):
                    if state.get("unavailable_on") != today:          # one line a day, shown only
                        state["unavailable_on"] = today
                        await self.say_line("friday", portfolio_alerts.UNAVAILABLE[0])
                else:
                    items, fired = portfolio_alerts.evaluate(targets, table, set(state.get("fired", [])), first)
                    state["fired"] = sorted(fired)
                    if items:
                        state["waiting"] = portfolio_alerts.add_waiting(state.get("waiting", []), items)
                        log.info("%d price alert(s) waiting", len(items))      # the count only: never a company
            if window and table is not None:
                nifty = table.get(quotes.NIFTY)
                traded = (nifty is not None and nifty.time is not None
                          and quotes._ist(nifty.time).date().isoformat() == today)
                if portfolio_alerts.closing_due(moment, state.get("closed_on", ""), traded):
                    found = portfolio_alerts.closing_items(table, list(watches))
                    if found:
                        state["waiting"] = portfolio_alerts.add_waiting(state.get("waiting", []), found)
                    state["closed_on"] = today
            portfolio_store.save_alert_state(state)
        await self._price_questions(moment, checking, targets)
        if self.asks.current() is None and self._can_ask() and portfolio_alerts.question_due(
                state.get("waiting", []), moment):
            line = portfolio_alerts.question_line(settings.listen_language())
            state["waiting"] = portfolio_alerts.mark_asked(state.get("waiting", []), moment)
            portfolio_store.save_alert_state(state)
            ask_id = self.asks.open(self._with_print({"text": line, "kind": "price_alert",
                                                      "query": "", "context": "", "pending": None, "hindi": False}))
            asyncio.create_task(self._expire_ask(ask_id))
            await self._say_private(line, False, ask_id)

    def _can_ask(self):
        """A question is opened only when Friday can be heard or is muted, and no pause is open. Otherwise it waits for
        a later tick, and nothing is marked as asked."""
        return (self.is_idle() or self.muted) and not self.pause_hold

    async def _alert_prices(self, symbols):
        """The prices for the watched symbols, from price_source; None when the sheet cannot be read. A symbol that is not
        a confirmed company gets no name, so its row is never trusted (price_source.checked_quote)."""
        known = {item.symbol: item for item in portfolio_store.known()}
        items = [known.get(symbol, Instrument("", symbol, "")) for symbol in symbols]
        try:
            return await asyncio.to_thread(price_source.get, items, portfolio_store.sheet_id())
        except google_auth.GoogleError:
            return None

    def _alerts_tell(self, mode, hindi):
        """The waiting alerts for a yes ("full") or short answer, removed or kept as deliver says. Returns (spoken, shown):
        the links of company news are shown, never spoken. The first told unclear filing is kept for its question."""
        moment = portfolio_alerts.now()
        state = portfolio_store.alert_state()
        told, waiting = portfolio_alerts.deliver(state.get("waiting", []), moment, mode)
        state["waiting"] = waiting
        portfolio_store.save_alert_state(state)
        self._news_unclear = next((item for item in told if item["kind"] == "news" and item.get("unclear")
                                   and news_escalate.should_ask(item.get("filing", ""))), None) if mode == "full" else None
        if not told:
            text = _pick(portfolio_alerts.NOTHING_WAITING, hindi)
            return text, text
        spoken = portfolio_alerts.short_text(told, hindi) if mode == "short" else portfolio_alerts.full_text(told, hindi)
        links = portfolio_alerts.links(told)
        return spoken, "\n".join([spoken] + links) if links else spoken

    async def _alert_answer(self, word, hindi):
        """The answer to "Shall I tell you?": yes, short or silent tell the waiting alerts after the Hello check; no keeps
        them waiting. Returns (reply, answered_by, shown, ask_id). No model is called."""
        if word not in ("yes", "short", "silent"):
            return _pick(ALERT_NO, hindi), local_chat.route_label("instant"), None, None
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi), local_chat.route_label("instant"), None, None
        spoken, shown = self._alerts_tell("short" if word == "short" else "full", hindi)
        line, ask_id = self._open_escalation(hindi)
        if line:
            spoken, shown = f"{spoken} {line}", f"{shown} {line}"
        return spoken, local_chat.route_label("instant"), (shown if shown != spoken else None), ask_id

    async def _alerts_now(self, hindi):
        """"price alerts": what waits, told after the Hello check (it names companies). Nothing waiting says so at once.
        Returns (reply, shown, ask_id); shown is None when it is the reply."""
        if not portfolio_store.alert_state().get("waiting"):
            return _pick(portfolio_alerts.NOTHING_WAITING, hindi), None, None
        if not private_items.GATE.unlocked():
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
            if result != "verified":
                return private_items.reply("unlock", result, hindi), None, None
        spoken, shown = self._alerts_tell("full", hindi)
        line, ask_id = self._open_escalation(hindi)
        if line:
            spoken, shown = f"{spoken} {line}", f"{shown} {line}"
        return spoken, (shown if shown != spoken else None), ask_id

    def _open_escalation(self, hindi):
        """The question after a told unclear filing: ("", None) when there is none or another question is open. One at a
        time; the filing's text is kept with the question, in memory only."""
        item, self._news_unclear = self._news_unclear, None
        if item is None or self.asks.current() is not None:
            return "", None
        line = news_escalate.ASK[1] if hindi else news_escalate.ASK[0]
        ask_id = self.asks.open(self._with_print({"text": line, "kind": "news_escalate", "query": "", "context": "",
                                                  "pending": None, "hindi": hindi, "filing": item["filing"]}))
        asyncio.create_task(self._expire_ask(ask_id))
        return line, ask_id

    async def _news_escalate_answer(self, asked, answer):
        """The answer to "Will you read it, or shall I ask Claude or ChatGPT?": only the chosen service gets the filing's
        text, and only after this answer. Returns (reply, answered_by, shown, ask_id)."""
        hindi = bool(asked.get("hindi"))
        label = local_chat.route_label("instant")
        if answer == "self":
            return _pick(NEWS_SELF, hindi), label, None, None
        if not settings.is_personal():
            return settings.off_text("Claude" if answer == "claude" else "ChatGPT"), None, None, None
        name = "Claude" if answer == "claude" else "ChatGPT"
        reply = await asyncio.to_thread(self._ask_news_service, answer, news_escalate.prompt(asked.get("filing", "")))
        if reply is None:
            return news_escalate.unavailable(answer), label, None, None
        self.news_session = news_escalate.Session(service=answer, filing=asked.get("filing", ""), turns=[],
                                                  last=time.monotonic())
        used = local_chat.route_label("claude", brain.DEFAULT_MODEL) if answer == "claude" else label
        return (f"{name}'s highlights: {reply}\nAsk {name} if you have more questions, or say done.", used, None, None)

    def _ask_news_service(self, service, text):
        """The text from Claude or ChatGPT, with no tools and no history; None when the service fails. ChatGPT gets its
        own thread, ended after the answer."""
        if service == "claude":
            reply = self.brain.ask_once(text)
            return None if brain.failed(reply) or not reply.strip() else reply
        engine = chatgpt.ChatGPT(system_prompt="")
        try:
            reply = engine.ask(text)
        finally:
            engine.end_conversation()
            engine.stop()
        return None if reply in (chatgpt.SORRY, chatgpt.NOT_SIGNED_IN) or not reply.strip() else reply

    def _news_session_live(self):
        """True while a filing's session is open: ten minutes since its last question, and private items still open.
        Otherwise the session ends here."""
        session = self.news_session
        if session is None:
            return False
        if not private_items.GATE.unlocked() or not news_escalate.live(session, time.monotonic()):
            self.news_session = None
            return False
        return True

    async def _news_followup(self, follow):
        """"ask Claude ..." or "ask ChatGPT ..." while the session is live, or "done". The question goes with this filing
        and this session's own turns only, with no yes. Returns (reply, answered_by, shown)."""
        label = local_chat.route_label("instant")
        service, question = follow
        session = self.news_session
        if service == "done":
            self.news_session = None
            return "Okay.", label, None
        if not question:
            return "What should I ask?", label, None
        if not news_escalate.may_send(question) or self._private_question(question):
            return news_escalate.STAYS_HERE, label, None
        sent = news_escalate.followup(session, question)
        reply = await asyncio.to_thread(self._ask_news_service, service, sent)
        if reply is None:
            return news_escalate.unavailable(service), label, None
        if portfolio_chat.ADVICE.search(reply.lower()):
            reply = news_escalate.ADVICE_LINE
        session.turns.append((question, reply))
        session.last = time.monotonic()
        name = "Claude" if service == "claude" else "ChatGPT"
        return reply, label, f"Sent to {name}:\n\n{sent}\n\n{reply}"

    async def news_loop(self):
        """Company news (news_watch.py): every 600 s the feeds are read for the owner's companies, the summaries due are
        made, and the Economic Times lines are shown after 18:30 while private items are open. Personal computer only."""
        while True:
            try:
                await self._news_tick()
            except asyncio.CancelledError:
                raise
            except Exception as error:               # the type only: the text can name a company
                log.error("Company news check stopped: %s", type(error).__name__)
            await asyncio.sleep(NEWS_TICK_SECONDS)

    def _news_companies(self):
        return news_rules.companies(portfolio_store.holdings(), list(portfolio_store.watches()),
                                    portfolio_store.followed(), portfolio_store.known())

    async def _news_tick(self):
        """One poll, then the summaries due, then the Economic Times lines (after 18:30, once a day, only with private
        items open; otherwise they wait). The news state is saved here; the waiting items join the price alerts' list."""
        if not settings.is_personal():
            return
        moment = portfolio_alerts.now()
        local = quotes._ist(moment)
        today = local.date().isoformat()
        try:
            state = news_store.load()
        except news_store.StoreError:
            log.error("Company news file couldn't be read; it was left as it is.")
            return
        waiting = await asyncio.to_thread(news_watch.poll, self._news_companies(), moment, settings.local_model(),
                                          state, read=news_feeds.read)
        told = list(waiting)
        for which in news_watch.due(moment, state):
            found = news_watch.summary(which, moment, state, False)
            if found is not None:
                told.append(found)
        if local.hour * 60 + local.minute >= 18 * 60 + 30 and state["done"].get("et", "") != today \
                and private_items.GATE.unlocked():
            state["done"]["et"] = today
            lines = news_watch.et_message(moment, state)
            if lines:
                await self.say_line("friday", lines)
        try:
            news_store.save(state)
        except news_store.StoreError:
            log.error("Company news file couldn't be saved.")
        if told:
            alert = portfolio_store.alert_state()    # no await between this load and its save: no update is lost
            alert["waiting"] = portfolio_alerts.add_waiting(alert.get("waiting", []), told)
            portfolio_store.save_alert_state(alert)
        log.info("company news: %d new, %d summaries", len(waiting), len(told) - len(waiting))

    async def _price_questions(self, moment, checking, targets):
        """The two price-source questions, each only when no other question is open: the choice once ever (when a level
        is watched and no choice is made), and the Zerodha sign-in once a day on a market day (a level watched, the
        choice Zerodha, no live sign-in). Both name no company. Nothing opens a browser here."""
        if not checking or not targets or self.asks.current() is not None or not self._can_ask():
            return
        today = quotes._ist(moment).date().isoformat()
        if settings.price_broker() == "" and not settings.price_broker_asked():
            settings.mark_price_broker_asked()
            kind, text = "price_broker", broker_sync.PRICE_CHOICE_ASK
        elif (settings.price_broker() == "zerodha" and not brokers.has_token("zerodha")
              and settings.price_signin_day() != today):
            settings.save_price_signin_day(today)
            kind, text = "price_signin", broker_sync.SIGNIN_ASK
        else:
            return
        ask_id = self.asks.open(self._with_print({"text": text[0], "kind": kind, "query": "", "context": "",
                                                  "pending": None, "hindi": False}))
        asyncio.create_task(self._expire_ask(ask_id))
        await self._say_private(text[0], False, ask_id)

    async def _price_command(self, command, hindi):
        """"use zerodha", "switch to google" (a choice, kept until the user changes it), "login zerodha" (the user's own
        command: the sign-in page opens). Upstox gives no live prices, so it changes nothing. Returns the reply."""
        kind, key = command
        if kind == "login":
            if key != "zerodha":
                return _pick(broker_sync.UPSTOX_NO_LOGIN, hindi)
            return await self._price_signin_now(hindi)
        if key == "upstox":
            return _pick(broker_sync.UPSTOX_NO, hindi)
        settings.save_price_broker(key)
        return _pick(broker_sync.PRICE_CHOSEN[key], hindi)

    async def _price_signin_now(self, hindi):
        """Starts the Zerodha sign-in in the background (one at a time) and returns its line at once."""
        if brokers.has_token("zerodha"):
            return _pick(broker_sync.SIGNIN_ALREADY, hindi)
        if ((self._price_signin_task is not None and not self._price_signin_task.done())
                or (self._broker_task is not None and not self._broker_task.done()
                    and "zerodha" in self._signing_in)):
            return _pick(broker_sync.SIGNIN_PENDING, hindi)
        self._price_signin_task = asyncio.create_task(self._price_signin_run(hindi))
        return _pick(broker_sync.SIGNIN_OPENED, hindi)

    async def _price_signin_run(self, hindi):
        """The sign-in itself: the browser opens, the token is kept in memory, nothing is read. The result is one line
        with no company; only the error type is logged."""
        try:
            await asyncio.to_thread(brokers.sign_in, "zerodha", webbrowser.open)
            line = broker_sync.SIGNIN_DONE
        except brokers.BrokerError:
            line = broker_sync.SIGNIN_STOPPED
        except Exception as error:
            log.error("Zerodha sign-in stopped: %s", type(error).__name__)
            line = broker_sync.SIGNIN_STOPPED
        await self._say_private(_pick(line, hindi), hindi)

    # ----- brain + voice -------------------------------------------------------
    async def answer_question(self, text, source, label, route):
        """A yes or no to the open search question while a turn is still running (usually still speaking):
        stop the speech if needed, wait for the turn to end, then answer. If it still cannot be answered,
        the question stays open and its buttons come back."""
        if route == "stop_and_answer":
            await self.cancel()                              # stops the speech; the spoken turn ends
        await self._wait_until_idle(timeout=10.0)
        if self.busy or self.state != "idle":
            ask = self.asks.current()
            if ask is not None:
                await self.send({"type": "web_question_reopen", "id": ask["id"]})
            await self.send({"type": "toast", "text": BUSY_NOTICE})
            return
        await self.handle(text, source=source, label=label)

    PRIVATE_PROMPT = "Friday: check your identity to open private items."

    _private_pending = False          # a gate change came during a turn: resent before the turn's reply line

    def _private_changed(self, state):
        """The gate opened or closed (from any thread): the transcript is resent so private lines appear or hide.
        During a turn the resend waits (_resend_for_private), so the turn's own lines are not wiped.
        The pages are told at once (private_state), even during a turn, so an open Memory view drops its private rows.
        A closed gate also ends a voice pass for the mail rules panel."""
        if not state:
            self.rules_pass_until = 0.0
        if self.loop is not None:
            self.send_from_thread({"type": "private_state", "open": bool(state)})
        if getattr(self, "busy", False):
            self._private_pending = True
            if self.loop is not None:                  # a flush after the turn, if its reply line did not do it
                asyncio.run_coroutine_threadsafe(self._flush_private_later(), self.loop)
            return
        if self.loop is not None:
            try:
                self.send_from_thread(conversation_message())
            except RuntimeError:                       # a closed loop (a stopped test or shutdown): the gate still works
                pass

    async def _flush_private_later(self):
        """Waits for the turn to end, then resends the transcript once if a gate change is still pending."""
        while getattr(self, "busy", False):
            await asyncio.sleep(0.5)
        if self._private_pending:
            self._private_pending = False
            await self.send(conversation_message())

    async def _resend_for_private(self, you_text):
        """Before a turn's reply line: if the gate changed during the turn, resend the transcript and say the
        person's line again (the transcript replaced it)."""
        if not self._private_pending:
            return
        self._private_pending = False
        await self.send(conversation_message())
        if you_text:
            await self.say_line("you", you_text)

    async def private_reply(self, kind, in_hindi=False):
        """The reply to 'unlock/lock private items': the Hello check runs in a worker thread."""
        if kind == "unlock":
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
        else:
            private_items.GATE.lock()
            self.rules_pass_until = 0.0
            result = "locked"
        return private_items.reply(kind, result, in_hindi)

    def _store_private_action(self, text):
        """An action line: a private turn in the current conversation, only on a personal computer. Never logged."""
        if text and settings.is_personal():
            conversations.append({"role": "assistant", "engine": "instant", "private": True, "action": True,
                                  "text": text})

    def _record_mail_change(self, what, mails, count):
        """The action line for a mail change: one mail names its sender, several name no one."""
        sender = mails[0].get("sender") if len(mails) == 1 else None
        self._store_private_action(private_items.action_text(what, count, sender))

    async def private_turn(self, kind, text=None, in_hindi=False):
        """'unlock private items' or 'lock private items' (or the HUD's Unlock button). Not stored in the conversation:
        the words and the reply are shown only."""
        if text:
            await self.say_line("you", text)
        if kind == "unlock":
            result = await asyncio.to_thread(private_items.GATE.unlock, self.PRIVATE_PROMPT)
        else:
            private_items.GATE.lock()
            self.rules_pass_until = 0.0
            result = "locked"
        await self.say_line("friday", private_items.reply(kind, result, in_hindi))

    async def handle(self, text, source="typed", label=None, ask_again=False, clip=None):
        self.user_spoke = True                   # the user is talking or typing: the logon greeting is skipped
        self.last_request_at = time.time()       # someone is here: medicine questions may be asked for 5 minutes
        if self.voice_session is not None:
            if source == "voice":               # a talk-over or wake round while the voice is learned: not a sentence, not a request
                return
            self._end_voice_session("typed message")
        kind = speakers.phrase(wake.strip_name(text or "")) if text else None
        if kind is not None and not self.busy:
            await self.start_voice_session(kind, hindi=speakers.phrase_language(wake.strip_name(text)) == "hi")
            return
        in_hindi = hindi_replies.wants(text)     # a Hindi request gets the fixed mail, calendar, summary and list replies in Hindi
        route = websearch.route_answer(self.asks.current() is not None, wake.strip_name(text or ""),
                                       self.busy, self.state)
        if route in ("stop_and_answer", "wait_and_answer"):
            asyncio.create_task(self.answer_question(text, source, label, route))
            return
        if self.busy:
            turnlog.Turn(self._trigger_for(source)).finish("busy")   # refused: the open turn is untouched
            await self.send({"type": "toast", "text": BUSY_NOTICE})
            return
        rec = self._turn_for(source)
        request_words = frozenset(bargein.normalize(wake.strip_name(text or "")))
        if request_words:
            if self._last_request_words:
                rec.set(repeat_prev=bargein.word_overlap(request_words, self._last_request_words))
            self._last_request_words = request_words
        held = self.kept if self.pause_hold else None      # a pause is open: its kept reply (pause_words.Kept)
        self.pause_hold, self.kept = False, None           # a new request drops the paused reply (see _drop_held)
        if held is not None and not self.busy and pause_words.is_resume(text or ""):
            await self._resume_after_pause(held)                    # "continue": at once; an unfinished reply continues
            return
        self.busy = True
        if not ask_again:
            self._ask_again_count = 0            # any other request ends a run of ask-again lines
        self.reply_open = True                   # a pause word from now until the reply ends cuts it (_cut_reply)
        self._reply_mark = conversations.mark()  # the turns before this request: the reply it stores is found after it
        self._reply_stored, self._reply_heard = None, ""
        dropped = False                          # the paused reply is dropped (shortened) once: see _drop_held
        self._unspoken, self._late = [], []
        self._generation_cut, self._reply_question = False, text or ""
        self._reply_private = False
        listen_again = False
        reopen = False                           # a voice reply that was spoken to the end opens a follow-up window
        muting = False                           # "mute yourself" (or the picker's mute): the microphone is muted after the line
        give_up = False                          # the third rejected clip in a row: GIVE_UP_LINE, no follow-up window or listen
        discarded = False                        # a late answer dropped after a pause cut (see the engine block)
        cut_epoch = self.pause_epoch
        unrecorded_turn = contextlib.ExitStack() # the note for a dropped reply is not stored (see conversations.unrecorded)
        stream = None                           # the Local reply spoken while it is written (ReplyStream), if any
        streamed, errored = 0, False             # characters of the reply already spoken; the Local answer failed
        private = keep_private = False           # set in the branches below; read by the finally (_reply_private)
        portfolio_turn = medicine_turn = False   # set in those branches: such a request is never counted as asked (M5b)
        secret = False                           # a refused or confidential item: stored private on both sides, never logged
        browsed = False                          # a memory answer used a topic learned from Chrome searches: private and browsed
        save_turn = False                        # a save request: its words and read-back are never logged (no user words in a log)
        try:
            if self.stream is not None:          # a follow-up window is open: close it, so the reply is not heard
                await self.stop_listening(cancel=True)
            original = text
            if source == "voice":
                text = wake.strip_name(text)     # "Friday, what time is it" -> "what time is it"
            await self.say_line("you", label or original)
            if not yes_only and text and text.strip().lower() in ("stop notes", "stop recording", "note stop"):
                self.note_trigger.manual_stop()
                reply, tier, store_engine, private, silent = "Stopped taking notes.", 1, "instant", True, True
                answered_by = local_chat.route_label("instant")
                await self.say_line("friday", reply, model=answered_by)
                self._finish_turn("ok", turn=rec)
                return
            started = time.time()
            yes_only = source == "voice" and not text and bool(original.strip())
            bg = None if yes_only else brain.parse_background_command(text)
            rcmd = None if yes_only else research.parse_command(text)
            answered_by = None                   # the label of whichever engine answers this turn
            searches_made = 0                    # searches this turn made, for the turn record
            store_engine = None                  # "instant", "research" or "task": replies the engines do not store themselves
            private = False                      # a Google calendar or mail request: its text is not logged or stored
            keep_private = False                 # a private answer (memory or Local): stored private, never logged
            pick_outcome = None                  # what the local picker chose, when it ran (the turn record's tool code)
            shown = None                         # transcript text when it differs from the spoken reply (sources)
            ask_id = None                        # the search question this turn opens, if any
            reminder_question = False            # this turn asks yes or no to a new reminder: logged as said
            asked, answer = None, None
            silent = False                       # price alerts "silent" (or muted): the reply is shown, never spoken
            if not yes_only and self.asks.current() is not None:
                asked, answer = self.asks.take(text)     # any reply closes the question; only yes or no answers it
                if asked is not None:
                    await self.send({"type": "web_question_end", "id": asked["id"]})
                    if answer is None and asked["kind"] == "unlock_confirm" and portfolio_chat.unlock_yes(wake.strip_name(text)):
                        answer = "yes"                   # "हाँ खोलो", "unlock": a yes to the unlock question (v0.2.74)
                    if answer is None and asked["kind"] in ("portfolio_change", "broker_save") and _save_yes(wake.strip_name(text)):
                        answer = "yes"                   # "save", "save karo", "सेव करो": a yes to the proposed change
                    if asked["kind"] == "price_alert":   # yes, no, short or silent; any other request is None
                        answer = portfolio_alerts.answer_word(wake.strip_name(text))
                        silent = answer is not None and (answer == "silent" or self.muted)
                    if asked["kind"] == "news_escalate":     # "claude", "chatgpt" or self; anything else is None
                        answer = news_escalate.answer(wake.strip_name(text))
                    if asked["kind"] == "browsing":      # a word answers it; any other sentence is handled as if it were not asked
                        answer = browsing_learn.answer_word(wake.strip_name(text))
                        if answer is None:
                            asked = None
                    if asked is not None and asked["kind"] == "cdsl_company":  # a word; anything else is None and the company waits
                        answer = cdsl_import.answer_word(wake.strip_name(text))
            # a change request ("I have 50 BEL shares", "sell target 450") is a portfolio change, never a memory or reminder
            change_here = not yes_only and asked is None and portfolio_chat.change_request(text or "")
            # a memory request ("remember ...", "forget ...", yes or no to a forget question): kb_commands answers it
            memory_here = not yes_only and asked is None and not change_here and self.memory_book.matches(text)
            if not memory_here:
                self.memory_book.drop_pending()  # any other request ends an open forget question
            portfolio_account = None if yes_only else self._portfolio_account_take(text, asked is None)  # the pending account, first
            cdsl_slot = None if yes_only else self._cdsl_take(text, asked is None)   # the share count after "portfolio"
            cdsl_command = not yes_only and settings.is_personal() and cdsl_import.command(text or "")  # the command
            browsing_cmd = None if yes_only else browsing_learn.command(text or "")   # pause, resume, forget, list: private
            portfolio_command = None if yes_only else portfolio_change.command(text or "")   # "backup portfolio", "restore portfolio"
            broker_key = None if yes_only or not settings.is_personal() else broker_sync.sync_command(text or "")   # "sync upstox"
            alerts_command = not yes_only and asked is None and settings.is_personal() and portfolio_alerts.command(text or "")
            news_follow = None if yes_only or not self._news_session_live() else news_escalate.follow_up(text or "")   # "ask Claude ..." about a filing shown
            price_cmd = None if yes_only or not settings.is_personal() else broker_sync.price_command(text or "")   # "use zerodha"
            style_cmd = None if yes_only or not settings.is_personal() else broker_style.command(text or "")   # "broker replies short"
            chosen = None if yes_only else self._take_pick(text)   # a number that answers an open "which one?"
            explain_chosen = None if yes_only else self._explain_take(text)   # the same, for "which one?" about mail
            conv_cmd = None if yes_only or chosen is not None else conversations.parse_command(text)
            private_kind = None if yes_only else private_items.phrase(wake.strip_name(text or ""))
            mute_hindi = None if yes_only else mute_command.phrase(text)   # None, or True when the line is Hindi
            reload_view = False                  # the Transcript is replaced by the conversation now current
            explain_window = None                # an explain_mail turn: True when it asks "which one?", False when it explains
            keep_focus = False                   # a turn about the mail on the screen keeps mail_focus; any other drops it
            # "ask Claude ..." only from the Local engine; with Claude as the engine the words are just a request
            ask_question = None if yes_only else askclaude.parse(text)     # any engine: shown first, sent only after a yes
            if ask_question is None and asked is None:
                self.last_search_text = ""       # "ask Claude" only takes the search of the reply just before it
            # these two read the conversation before the router does, so the dropped reply is shortened first
            if held is not None and (ask_question is not None or (asked is not None and answer is not None)):
                self._drop_held(held)
                dropped = True
            if asked is not None and answer is not None:          # the answer to "Should I search the web?"
                await self.set_state("working")                   # the search and the answer can take minutes
                if asked["kind"] in PORTFOLIO_ASKS:              # "Do you mean X?", the unlock and Sensex questions
                    reply, answered_by, shown, ask_id = await self._portfolio_answer(asked, answer)
                else:
                    reply, answered_by, shown = await self._answer_ask(asked, answer)
                private = private or asked["kind"] in ("mail_group", "medicine", "check_google") + PORTFOLIO_ASKS + VOICE_MAIL_ASKS   # group, medicine, offer, portfolio and voice mail turns are private
                keep_focus = asked["kind"] in ("mail_group", "local", "send_claude") or (
                    asked["kind"] == "check_google" and asked["service"] == "mail")   # a mail action, a chat's yes or no, the mail offer
                keep_private = asked["kind"] == "local" and bool(getattr(asked.get("pending"), "private", False))
                tier = 2
                if asked["kind"] in PORTFOLIO_ASKS:
                    tier, store_engine = 1, "instant"
                    portfolio_turn = True            # M5b: nor is the yes or no to a portfolio question
                    if asked["kind"] == "portfolio_confirm":     # the question itself was stored with its reply
                        self._store_portfolio(asked["text"], reply, answered_by, started)
                    elif asked["kind"] in CDSL_ASKS or asked["kind"] == "browsing":   # the words and the private reply are stored, private
                        self._store_portfolio(text, reply, answered_by, started, browsed=asked["kind"] == "browsing")
                    elif reply and asked.get("origin") != "chat":   # a general answer is stored by the local turn
                        self._store_private_answer(reply, answered_by)
                if asked["kind"] == "reminder":
                    tier, store_engine = 1, "instant"
                if asked["kind"] in ("medicine", "check_google"):
                    tier, store_engine = 1, "instant"
                if asked["kind"] == "note_trigger":
                    tier, store_engine, silent, private = 1, "instant", True, True
                if asked["kind"] in VOICE_MAIL_ASKS:     # the yes or no of a voice mail command: private, not counted
                    tier, store_engine, portfolio_turn = 1, "instant", True
            elif ask_again:                      # Gemma's reply was rejected: the fixed line asks again, no model (_ask_again_due)
                give_up = self._ask_again_step()
                reply, tier, store_engine = (GIVE_UP_LINE if give_up else ASK_AGAIN_LINE), 1, "instant"
                answered_by = local_chat.route_label("instant")
            elif portfolio_account is not None:  # the answer to "Which demat account?": the readback, before any other branch
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                self.last_portfolio_at = time.monotonic()
                reply, shown = portfolio_account.reply, _portfolio_shown(portfolio_account)
                answered_by = local_chat.route_label("local", settings.local_model())
                ask_id = self._portfolio_ask(text, portfolio_account, portfolio_chat.hindi_question(text))
                self._store_portfolio(text, reply, answered_by, started)
            elif cdsl_slot is not None:          # the share count after "portfolio": the change flow, private
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                self.last_portfolio_at = time.monotonic()
                slot_name, slot_hindi = cdsl_slot
                if cdsl_import.answer_word(text) == "stop":
                    answered_by = local_chat.route_label("instant")
                    reply = _pick(cdsl_import.STOPPED, slot_hindi)
                else:
                    result = await asyncio.to_thread(self._portfolio_run, f"{slot_name}: {text}", "strong",
                                                     _last_answer(), slot_hindi)
                    answered_by = local_chat.route_label("local", settings.local_model())
                    self.cdsl_after = slot_name
                    ask_id = self._portfolio_ask(text, result, slot_hindi)
                    reply, shown = result.reply, _portfolio_shown(result)
                    if ask_id is None and self.portfolio_pending is None:   # no save question: the next company now
                        self.cdsl_after = ""
                        line, ask_id = await self._cdsl_next(slot_hindi)
                        reply = "\n".join(part for part in (reply, line) if part)
                self._store_portfolio(text, reply, answered_by, started)
            elif alerts_command:                 # "price alerts": what waits, after the Hello check; private, no model
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("instant")
                reply, shown, ask_id = await self._alerts_now(in_hindi)
                self._store_portfolio(text, reply, answered_by, started)
            elif price_cmd is not None:          # "use zerodha", "login zerodha": the price source; no company named, no model
                portfolio_turn = True                # M5b: a portfolio request is never counted
                tier, store_engine = 1, "instant"
                answered_by = local_chat.route_label("instant")
                reply = await self._price_command(price_cmd, in_hindi)
            elif broker_key is not None:         # "sync upstox": private; the reply is at once, the sign-in runs in the background
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("instant")
                reply = await self._broker_request(broker_key, in_hindi)
                self._store_portfolio(text, reply, answered_by, started)
            elif style_cmd is not None:          # "broker replies short", "silent in office hours": a setting, no model
                portfolio_turn = True
                tier, store_engine = 1, "instant"
                answered_by = local_chat.route_label("instant")
                reply = self._broker_style_command(style_cmd, in_hindi)
            elif portfolio_command is not None:  # "backup portfolio" / "restore portfolio": whole sentences, private
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("instant")
                reply, ask_id = await asyncio.to_thread(self._portfolio_command, portfolio_command, text,
                                                        portfolio_chat.hindi_question(text))
                self._store_portfolio(text, reply, answered_by, started)
            elif browsing_cmd is not None:       # learning from browsing: pause, resume, forget, list; private, never logged
                portfolio_turn = True                # M5b: a portfolio-style private command is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("instant")
                reply = await asyncio.to_thread(self._browsing_command, browsing_cmd)
                self._store_portfolio(text, reply, answered_by, started, browsed=True)
            elif cdsl_command:                   # "import demat mails": permission, scan, one company at a time
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("instant")
                reply, ask_id = await self._cdsl_start(in_hindi)
                self._store_portfolio(text, reply, answered_by, started)
            elif private_kind is not None:       # "unlock/lock private items": the gate's words; no engine, not stored or logged
                reply = await self.private_reply(private_kind, in_hindi)
                tier, private, store_engine = 1, True, "instant"
            elif mute_hindi is not None:         # "mute yourself": one fixed line, no model; the mute follows it (mute_command.py)
                reply, tier, store_engine = mute_command.reply(mute_hindi), 1, "instant"
                answered_by, muting = local_chat.route_label("instant"), True
            elif yes_only:                       # only the name: answer, then listen once; no model
                reply, tier = "Yes?", 1
                listen_again = True
                keep_focus = True                    # the name alone: the mail on the screen is still the one meant
            elif not yes_only and (voice_undo := mail_voice.undo_command(text)) is not None:
                # "undo last action" / "undo today's cleanup": the table opens, and a yes or no with the count is asked
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                portfolio_turn = True                # M5b: an undo is never counted
                reply, question = await self._undo_voice(*voice_undo)
                if question is not None:
                    ask_id = self.asks.open(self._with_print(question))     # Yes and No on the line; 30 seconds
            elif not yes_only and (voice_mail := mail_voice.command(
                    text, these=self.first_look is not None and settings.is_personal())) is not None:
                # The spoken first-look and cleanup commands (mail_voice.py): private like the other mail requests, no
                # model. A move or the cleanup switch asks yes or no first; only that yes changes anything.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                portfolio_turn = True                # M5b: a mail command is never counted
                reply, question = await self._mail_voice(*voice_mail)
                if question is not None:
                    ask_id = self.asks.open(self._with_print(question))     # Yes and No on the line; 30 seconds
            elif not yes_only and mail_rules_request(text):
                # "show my mail rules": the panel opens on the screen; nothing from the rules goes into the reply or a model.
                # The owner must be the one asking (this clip's voice, else Windows Hello) before the reply is decided.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                if not settings.is_personal():
                    reply = settings.off_text("Google")
                else:
                    granted, locked = await self._rules_access(clip, hindi=in_hindi)
                    if granted:
                        reply = MAIL_RULES_LINE[1 if in_hindi else 0]
                        asyncio.create_task(self.mail_rules_send(granted=True))
                    else:
                        reply = locked
            elif not yes_only and first_look_request(text):
                # "look at my mail again": the first look reads in a thread; no model, and nothing is changed
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                if not settings.is_personal():   # Google is off here: the sentence, private, no model, no thread
                    reply = settings.off_text("Google")
                elif google_auth.status() != "connected":
                    reply = ("Your Google sign-in has expired. Open Settings and connect Google again."
                             if google_auth.status() == "expired"
                             else "Google isn't connected. Open Settings and press Connect Google.")
                else:
                    self.start_first_look()      # a second request while reading starts nothing new
                    reply = FIRST_LOOK_LINE
            elif explain_chosen is not None:     # the answer to "which one?" about one person's mail: private, as the request
                private = True
                keep_focus = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                if explain_chosen[0] == "cancel":
                    reply, shown = mail_explain.line("cancelled", in_hindi), None
                else:
                    reply, shown, view = await asyncio.to_thread(self._explain_group, explain_chosen[1], in_hindi)
                    if view is not None:
                        await self.send(view)
                explain_window = False
            elif not yes_only and (google := google_request(text)) is not None:
                # Calendar and mail from Google: read here and shown on the HUD only. Nothing from them, and not the
                # request either, goes to a model, the request log, the daily note, the conversation store or the turn log.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                keep_focus = google[0] != "calendar"     # a mail or daily-summary request keeps its mails for follow-ups
                reply = await self._google_turn(google, hindi=in_hindi)
            elif not yes_only and (group := self._group_pick(text)) is not None:
                # Mail by group (v0.2.53): a group, "next", or a spoken action that opens a yes or no. Private like
                # the Google requests above: nothing is stored, logged or sent to a model.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                keep_focus = True
                if group[0] == "action":
                    reply, question = await asyncio.to_thread(self._group_question, group[1], in_hindi)
                    if question is not None:
                        ask_id = self.asks.open(self._with_print(question))    # Yes and No on the line; 30 seconds, as for a search
                else:
                    reply = await self._google_turn(group, hindi=in_hindi)
            elif not yes_only and (follow := self._mail_followup_pick(text)) is not None:
                # "read the second one", "tell me more", "archive it": about the mail on the screen (mail_followup.py).
                # Private like the explanations above: the mail's text is never stored, logged or sent to a model.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                keep_focus = True
                if follow[0] == "say":
                    if follow[1] == "only":
                        reply = mail_followup.only(follow[2], in_hindi)
                    elif follow[1] == "check_first":
                        reply = mail_followup.check_first(in_hindi)
                    elif follow[1] == "which":
                        reply = mail_followup.which(in_hindi)
                    else:
                        reply = mail_followup.no_more(in_hindi)
                    explain_window = follow[1] == "which"        # "which one?" opens the window, as the mail picker's does
                elif follow[0] == "explain":
                    reply, shown, view = await asyncio.to_thread(
                        self._explain_group, {"mails": [follow[1]], "sender": follow[1]["sender"],
                                              "address": follow[1].get("address")}, in_hindi)
                    if view is not None:
                        await self.send(view)
                    explain_window = False
                else:
                    reply, question, view = await asyncio.to_thread(self._focus_question, follow[2], follow[1], in_hindi)
                    if view is not None:
                        await self.send(view)
                    if question is not None:
                        ask_id = self.asks.open(self._with_print(question))    # Yes and No on the line; 30 seconds, as for a search
            elif not yes_only and (medicine := await self._medicine_turn(text, in_hindi)) is not None:
                medicine_turn = True                 # M5b: a medicine request is never counted
                # Medicines (medicines.py): a dose answer, a change to read back (Yes or No), the records or one fixed
                # line. Private like the Google requests: nothing is stored, logged or sent to a model. It comes before
                # the reminders, so "haan" for a medicine is not a reminder; an open yes or no question came first.
                private = True
                store_engine = "instant"
                answered_by = local_chat.route_label("instant")
                tier = 1
                reply = medicine.text
                if medicine.confirm is not None:
                    ask_id = self.asks.open(self._with_print({"text": reply, "kind": "medicine", "query": "",
                                                              "context": "", "pending": medicine.confirm}))
            elif not yes_only and (not change_here or (reminders.is_request(text) and _states_time(text))) and \
                    (reminder := reminders.handle(text, hindi=in_hindi)) is not None:   # a change request skips this, unless it is a reminder
                if isinstance(reminder, reminders.Draft):     # a new reminder: read back, stored only on yes
                    reply, ask_id = self._ask_reminder(reminder, text, in_hindi)
                    reminder_question = True
                elif isinstance(reminder, reminders.Unread) and settings.understand_wordings():
                    # a new reminder the fixed rules cannot read: the picker may read it (intent.py)
                    tool, args = await asyncio.to_thread(intent.pick, text)
                    pick_outcome = tool
                    draft = reminders.draft_from(args["what"], args["when"], text) if tool == "set_reminder" else None
                    if draft is not None:
                        reply, ask_id = self._ask_reminder(draft, text, in_hindi)
                        reminder_question = True
                    else:
                        reply = REMINDER_MISSING if tool == "set_reminder" else reminder
                else:
                    self.wake_calendar()         # the Friday calendar copy is made now, not at the next minute
                    reply = reminder             # "set a timer ...", list and cancel: no model
                answered_by = local_chat.route_label("instant")
                store_engine = "instant"
                tier = 1
            elif not yes_only and asked is None and (summary_days := kb_summaries.request_days(text or "")) is not None:
                # "what did I do this week?", "my habits for the last 30 days" (M5b): code writes it from the counts. Private:
                # behind the same Windows Hello gate as private facts, stored private, never sent to a model.
                secret = True                        # both sides stored private, as a confidential turn is (never logged)
                reply = await asyncio.to_thread(self._summary_reply, summary_days, in_hindi or kb_summaries.is_hindi(text))
                answered_by = local_chat.route_label("instant")
                store_engine = "instant"
                tier = 1
            elif memory_here:                    # "remember ...", "forget ...", "what do you know about ...": no model
                await self.set_state("working")  # the fact is written by a short model call, the word search is quick
                reply = await asyncio.to_thread(self.memory_book.handle, text)
                # "Forget this?" left waiting for yes: keep the caller's print with it, so a spoken yes is checked (v0.2.68)
                self._memory_print = self._print_for() if self.memory_book.answers("yes") else None
                browsed = self.memory_book.last_browsed          # a topic learned from Chrome searches was in the answer
                keep_private = self.memory_book.last_private or browsed   # a private fact was in the answer: stored private
                secret = self.memory_book.last_secret            # a refused or confidential item: private on both sides
                answered_by = local_chat.route_label("instant")
                store_engine = "instant"
                tier = 1
            elif not yes_only and asked is None and not change_here and self._save_request(text) and (
                    saved := await asyncio.to_thread(self._save_reply, text, in_hindi)) is not None:
                # "save what we found", a bare "remember that": before the router and the intent picker. The local model
                # may pick item numbers; code reads the items back. The reply text of the model is never spoken. An
                # ordinary question with a save word is not taken here (saved is None): it goes on to its normal answer.
                await self.set_state("working")
                reply, used = saved
                secret, save_turn = self.memory_book.last_secret, True
                answered_by = local_chat.route_label("local", settings.local_model()) if used else local_chat.route_label("instant")
                store_engine = "instant"
                tier = 1
            elif not yes_only and asked is None and not change_here and settings.is_personal() and (
                    broker := await self._broker_read_turn(text, in_hindi)) is not None:
                # "upstox funds": the local model picks the read. Private, not stored, not logged (like the sync).
                portfolio_turn = True                # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                answered_by = local_chat.route_label("local", settings.local_model())
                reply, silent = broker
            elif not yes_only and news_follow is None and (portfolio := await asyncio.to_thread(self._portfolio_turn, text)) is not None:
                portfolio_turn = True                # M5b: a portfolio request is never counted
                # Portfolio questions (v0.2.64): the local model only, whatever engine is selected. Private like the mail
                # turns above: stored private on both sides, never logged, never the "ask Claude" text.
                private = True
                store_engine = "instant"
                tier = 1
                self.last_portfolio_at = time.monotonic()
                reply, shown = portfolio.reply, _portfolio_shown(portfolio)
                answered_by = local_chat.route_label("local", settings.local_model())
                # "Do you mean X?", "Unlock private items?", "Did you mean Sensex?": yes or no, 30 seconds
                ask_id = self._portfolio_ask(text, portfolio, portfolio_chat.hindi_question(text))
                self._store_portfolio(text, reply, answered_by, started)
            elif rcmd:
                kind, topic = rcmd
                if kind == "previous":
                    topic = self.last_question
                if settings.web_search() == "off":
                    reply = "Web search is off, so I can't research that. Turn it on in Settings."
                elif not topic:
                    reply = "What should I research?"
                elif research.busy():
                    reply = "I'm already researching something. Ask again when it's done."
                else:
                    self.start_research(topic)
                    reply = "Researching that in the background."
                store_engine = "research"
                tier = 1
            elif chosen is not None:             # "two": the number of the conversation read out before
                conv = await asyncio.to_thread(conversations.open_conversation, chosen[1])
                reply = (f"Resumed {conv.get('title') or 'that conversation'}." if conv
                         else "That conversation is no longer there.")
                reload_view = conv is not None
                tier = 1
            elif conv_cmd is not None:           # "list conversations", "resume ...", "archive this conversation"
                reply, reload_view = await asyncio.to_thread(self._conversation_command, *conv_cmd)
                tier = 1
            elif news_follow is not None:        # "ask Claude/ChatGPT ..." or "done" about a filing: sent with no new yes
                portfolio_turn = True            # M5b: a portfolio request is never counted
                private, store_engine, tier = True, "instant", 1
                reply, answered_by, shown = await self._news_followup(news_follow)
            elif ask_question is not None:       # "ask Claude ...": shown first, sent only after a yes
                reply, ask_id, shown = await asyncio.to_thread(self._prepare_claude_send, ask_question)
                tier = 1
                keep_focus = True                    # "ask Claude" is chat too
            elif bg and not settings.is_personal():   # Claude is off here: no task is started
                reply, tier = settings.off_text("Claude"), 1
            elif bg:
                name, prompt = bg
                if not name:
                    self.task_counter += 1
                    name = f"task {self.task_counter}"
                self.sessions.start_task(name, model=brain.DEFAULT_MODEL)   # before the task can finish
                self.task_convs[name] = conversations.current()["id"]        # the conversation that asked for it
                started_ok = self.brain.start_task(name, prompt, self.on_task_done)
                if not started_ok:
                    self.sessions.discard_task(name)
                    self.task_convs.pop(name, None)
                reply = (f"Started background task {name}." if started_ok else
                         "I can't start that. Three tasks may already be running, or that name is taken.")
                store_engine = "task"
                tier = 1
            elif brain.is_close_command(text):               # "close the conversation": next question starts fresh
                reply, tier = self._new_conversation(), 1
                reload_view = True                   # the Transcript now shows the new, empty conversation
            else:
                previous_question = self.last_question
                self.last_question = text            # only a request the router or a model answers can be "ask Claude"ed
                reply, tier = router.route(text), 1      # Tier 1: answer from the vault, instantly
                offer = self._check_offer(text, in_hindi) if reply is None and not yes_only else None
                if offer is not None:
                    # an unclear mail or calendar question: asked first, before the picker or any model (google_offer.py)
                    self.last_question = previous_question
                    private, store_engine, tier = True, "instant", 1
                    reply, question = offer
                    if question is not None:
                        ask_id = self.asks.open(self._with_print(question))    # Yes and No on the line; 30 seconds
                elif reply is None and not yes_only:
                    # no fixed phrase and no vault answer: the local model may pick one of the actions (intent.py)
                    tool, args = "skipped", {}
                    if settings.understand_wordings():
                        picked = (text,) if held is None else (text, None, True)   # resume_reply offered while paused
                        tool, args = await asyncio.to_thread(intent.pick, *picked)
                        pick_outcome = tool
                        if tool == "resume_reply" and held is not None:      # "carry on": the kept part, no model call
                            dropped = True                                  # resumed, not dropped
                            await self._resume_after_pause(held)
                            return
                    if tool == "explain_mail" or (tool == "skipped" and mail_explain.person_mail_request(text)):
                        # one person's mail (mail_explain.py): private, no engine. When the picker cannot run, a mail
                        # word joined to a person gets the one sentence and goes to no engine.
                        self.last_question = previous_question
                        private = True
                        store_engine = "instant"
                        tier = 1
                        if tool == "explain_mail":
                            keep_focus = True
                            reply, shown, view, explain_window = await asyncio.to_thread(
                                self._explain_start, args["sender"], in_hindi)
                            if view is not None:
                                await self.send(view)
                        else:
                            reply, explain_window = mail_explain.line("unavailable", in_hindi), False
                    elif tool == "set_reminder":
                        # a reminder the fixed rules could not read: asked, and stored only on yes (intent.py)
                        self.last_question = previous_question   # a picked request is not "ask Claude"-able either
                        store_engine = "instant"
                        tier = 1
                        draft = reminders.draft_from(args["what"], args["when"], text)
                        if draft is not None:
                            reply, ask_id = self._ask_reminder(draft, text, in_hindi)
                            reminder_question = True
                        else:
                            reply = REMINDER_MISSING
                    elif tool == "mute_microphone":
                        # "switch off your microphone" the fixed rules missed: the same line as "mute yourself" (mute_command.py)
                        self.last_question = previous_question
                        reply, tier, store_engine = mute_command.reply(in_hindi), 1, "instant"
                        answered_by, muting = local_chat.route_label("instant"), True
                    elif tool == "lock_private_items":
                        # "lock my private things": the existing lock path, the same as "lock private items"
                        self.last_question = previous_question
                        private, store_engine, tier = True, "instant", 1
                        reply = await self.private_reply("lock", in_hindi)
                    elif tool == "new_conversation":
                        # "start a fresh conversation" the fixed rules missed. A paused reply is kept in the old
                        # conversation first, so nothing lands in the new one.
                        self.last_question = previous_question
                        if held is not None and not dropped:
                            self._drop_held(held, append=True)     # into the old conversation, before it is closed
                            dropped = True
                        reply, tier = self._new_conversation(), 1
                        reload_view = True
                    elif tool in VOICE_PICKS and settings.is_personal():
                        # a voice session the picker chose: started after this turn, as the exact phrase starts it.
                        # On a work computer the voice tools fall through to the chat, as "none".
                        self.last_question = previous_question
                        if VOICE_PICKS[tool] == "enrol":
                            self.enrol_offer_done = True          # "Shall I learn your voice?" is not asked on top of it
                        rec.set(tool=tool)
                        self._finish_turn("ok", turn=rec)
                        self._end_turn_lock(keep=False)
                        await self.set_state("idle")
                        asyncio.create_task(self._start_voice_after_reply(VOICE_PICKS[tool], in_hindi))
                        return
                    else:
                        google = None
                        if tool == "show_mail" and args["which"] in mail_groups.PICKED:
                            google = ("group", args["which"])
                        elif tool == "show_mail":
                            google = ("mail", args["which"])
                        elif tool == "show_calendar":
                            google = ("calendar", "today")
                        elif tool == "daily_summary":
                            google = ("daily", "summary")
                        if google is not None or tool == "list_reminders":
                            self.last_question = previous_question   # a picked request is not "ask Claude"-able either
                            private = google is not None             # the same rules as the fixed command
                            store_engine = "instant"
                            tier = 1
                            if google is not None:
                                keep_focus = google[0] != "calendar"
                                reply = await self._google_turn(google, hindi=in_hindi)
                            else:
                                reply = reminders.listing(hindi=in_hindi)
                if held is not None and not dropped:
                    self._drop_held(held, append=True)   # the new request drops the paused reply, before any engine reads it
                    dropped = True
                if reply is not None:
                    answered_by = local_chat.route_label("instant")
                    store_engine = None if reload_view else "instant"     # a new conversation stores nothing
                else:                                      # Tier 2: the saved engine answers
                    await self.set_state("working")
                    if held is not None:
                        text = pause_words.interrupted_text(text)   # the engine is told the reply was dropped
                        unrecorded_turn.enter_context(conversations.unrecorded())
                    cut_epoch = self.pause_epoch           # a pause cut while the engine writes: see the check below
                    # the local model answers first, whatever engine is selected (local first). A cloud engine is only
                    # reached through a yes to the question Friday shows (ask_claude, "ask Claude", a failed local model)
                    local_first = settings.engine() != "local"
                    label_local = local_chat.route_label("local", settings.local_model())
                    if settings.stream_replies():      # the first sentence is spoken while the model is still writing
                        stream = ReplyStream(self)
                        stream.start()
                    turn, error = await asyncio.to_thread(
                        self._ask_local, text, on_sentence=stream.push if stream else None,
                        cancel=stream.cancel if stream else None, local_first=local_first)
                    if error is not None:
                        stopped = stream is not None and stream.cancel.is_set()   # Stop, before anything was written
                        reply, answered_by = "Stopped." if stopped else error, None
                        errored = True
                        if local_first and not stopped:    # the local model failed: say so, and ask before any cloud send
                            spoken, ask_id, asked_shown = self._prepare_claude_send(text)
                            reply = f"{error} {spoken}"
                            shown = f"{error}\n\n{asked_shown}" if asked_shown else None
                    elif getattr(turn, "claude_question", "") and local_first:   # the model asks for Claude: a yes first
                        spoken, ask_id, shown = self._prepare_claude_send(turn.claude_question)
                        reply, answered_by = spoken, label_local
                    elif getattr(turn, "unlock", ""):   # the model called unlock_private_items (v0.2.74)
                        private, store_engine, tier = True, "instant", 1
                        if turn.unlock == "user_asked":          # the words asked for it: the Hello check now
                            reply = await self.private_reply("unlock", in_hindi)
                            answered_by = local_chat.route_label("instant")
                        else:                                    # needed to answer: yes or no first, the check after
                            asked_in_hindi = portfolio_chat.hindi_question(text)
                            reply = portfolio_chat.UNLOCK_ASK[1 if asked_in_hindi else 0]
                            answered_by = label_local
                            ask_id = self.asks.open(self._with_print({
                                "text": text, "kind": "unlock_confirm", "origin": "chat", "query": "",
                                "context": "", "pending": None, "hindi": asked_in_hindi}))
                            self._store_portfolio(text, reply, answered_by, started)
                    elif turn.pending is not None:     # ask mode: nothing searched yet, the user is asked first
                        reply = websearch.question(turn.pending.query)
                        answered_by = label_local
                        ask_id = self._open_ask(text, "local", turn.pending.query, pending=turn.pending)
                    else:
                        reply = turn.reply
                        keep_private = bool(getattr(turn, "private", False))   # the Local engine stored it private
                        streamed = turn.streamed_chars   # None: the spoken text is not the reply's start (logged once)
                        searches_made = turn.searches
                        answered_by = label_local + (websearch.SEARCHED_LABEL if turn.searches else "")
                        shown = research.transcript_text(reply, turn.sources) if turn.sources else None
                    tier = 2
                    keep_focus = True                  # a chat answer keeps the mail on the screen (3 minutes, not extended)
                    if self.pause_epoch != cut_epoch:      # a pause cut the answer while the engine wrote it
                        self._generation_cut = True
                        if stream is None:                 # no stream: the late result cannot be stopped, so it is dropped
                            discarded = True
                    unrecorded_turn.close()
            if held is not None and tier == 2:      # the turn the note was for: the user's words and Friday's reply only
                conversations.append({"role": "user", "text": original, "engine": settings.engine(), "model": ""})
                if not discarded and reply:
                    conversations.append({"role": "assistant", "text": reply, "engine": settings.engine(),
                                          "model": answered_by or ""})
            if discarded:
                self._finish_turn("cut", turn=rec)        # never spoken or shown; the pause keeps what was not spoken
                self.follow_pending = settings.follow_up()
                self._end_turn_lock(keep=self.follow_pending)
                await self.set_state("idle")
                if self.follow_pending:
                    asyncio.create_task(self._open_follow_up())
                return
            if browsed and store_engine is not None:   # a learned topic was in the answer: both sides private, browsed, never logged
                conversations.append({"role": "user", "text": text, "engine": store_engine, "model": "", "private": True, "browsed": True}, now=started)
                conversations.append({"role": "assistant", "text": reply, "engine": store_engine,
                                      "model": answered_by or "", "private": True, "browsed": True})
            elif secret and store_engine is not None:    # confidential: both sides private, nothing logged (kb_commands.last_secret)
                conversations.append({"role": "user", "text": text, "engine": store_engine, "model": "", "private": True}, now=started)
                conversations.append({"role": "assistant", "text": reply, "engine": store_engine,
                                      "model": answered_by or "", "private": True})
            elif store_engine is not None and keep_private and not private:   # a private answer: the question public, the answer private
                conversations.append({"role": "user", "text": text, "engine": store_engine, "model": ""}, now=started)
                conversations.append({"role": "assistant", "text": reply, "engine": store_engine,
                                      "model": answered_by or "", "private": True})
            elif store_engine is not None and not private:   # the engines stored their own turns; these replies are stored here
                conversations.exchange(text, reply, store_engine, answered_by or "", asked_at=started)
            secs = round(time.time() - started, 1)
            if reload_view:                      # the Transcript now shows the conversation just opened or started
                self.last_question = ""          # a switch or a new conversation: nothing from the one left is offered
                self.last_search_text = ""
                await self.send(conversation_message())
            await self._resend_for_private(label or original)     # a gate change during this turn: resend, then the line
            await self.say_line("friday", shown or reply, secs, tier, model=answered_by,
                                ask_id=self._line_ask_id(ask_id))   # full text; a company question has no buttons
            if rcmd is None and not private and not keep_private and not secret and not save_turn:     # research topics, results, Google mail and private answers are never logged
                # the proposed search words are never written to disk: only the count is logged, in the Claude/local usage
                logged = "Asked before searching the web." if ask_id is not None and ask_question is None and not reminder_question else reply
                self.log(label or original, logged, secs, source, tier, answered_by)
            await self.send({"type": "stats", "data": stats()})
            await self.send({"type": "panels", "data": memory.panels()})
            speak_started = time.monotonic()
            if silent:                               # price alerts "silent" or muted: the text is shown, never spoken
                if stream is not None:
                    await asyncio.to_thread(stream.abandon)
            elif stream is not None:                 # a Local reply: the rest is queued after what was spoken, then awaited
                if errored and stream.first_at is not None:
                    await asyncio.to_thread(stream.abandon)     # an error after speech began: nothing more is spoken
                else:
                    await asyncio.to_thread(stream.end, reply, streamed)
                speak_started = stream.first_at or speak_started
            else:
                await self.set_state("speaking")
                await asyncio.to_thread(self.speak_reply, reply)
            rec.set(route=self._route_code(store_engine, ask_id, tier), answer_ms=int(secs * 1000),
                    speak_ms=int((time.monotonic() - speak_started) * 1000),
                    engine=settings.engine() if tier == 2 else "",
                    model=self._engine_model() if tier == 2 else "",
                    searches=searches_made,
                    tool=pick_outcome or "",
                    cut="stop" if self.stop_speaking and not rec.has("cut") else "")
            self._finish_turn("ok", turn=rec)
            if not keep_focus:                       # any other request ends the context of the mail on the screen
                self.mail_focus = None
            if self.explain_pick is not None:        # a "which one?" about mail: its 30 s start after it is read
                self.explain_pick["at"] = time.monotonic()
            if self.pick is not None:                # a numbered question this turn opened: its 30 s start after it is read
                self.pick["at"] = time.monotonic()
            reopen = (source == "voice" or self.window_wanted) and not yes_only and (
                not self.stop_speaking or self.window_wanted) and (
                settings.follow_up() or ask_id is not None)   # a search question always gets a listen for yes or no; Stop and a hold still open it
            if explain_window is not None:           # an explanation never opens the window; "which one?" does
                reopen = explain_window and (source == "voice" or self.window_wanted) and not yes_only and (
                    not self.stop_speaking or self.window_wanted)
            if muting or give_up:
                reopen = False                       # a mute opens no follow-up window and no listen (mute_command.py); nor does the give-up
            self.follow_pending = reopen and not listen_again     # the follow-up window is due (see the safety net)
            self._end_turn_lock(keep=reopen or listen_again)     # no window or listen: the lock ends before idle
            await self.set_state("idle")
            if muting:
                await self.set_mute(True)            # the line is spoken; now the HUD's Mute button shows muted
            if ask_id is not None:
                asyncio.create_task(self._expire_ask(ask_id))  # 30 seconds from when the question was spoken
        except Exception as error:
            if self.reply_stream is not None:        # the speaking worker is stopped and joined before the error is handled
                await asyncio.to_thread(self.reply_stream.abandon)
            safe = self._safe(error)
            log.error("Request failed: %s", safe)
            self._finish_turn("error", error=error, turn=rec)
            await self.send({"type": "toast", "text": f"Error: {safe}"})
            self._end_turn_lock(keep=False)
            await self.set_state("error")
            await asyncio.sleep(2)
            await self.set_state("idle")
        finally:
            unrecorded_turn.close()
            if self.reply_stream is not None:        # never left running: the worker is joined on every path
                await asyncio.to_thread(self.reply_stream.abandon)
            self.reply_open = False
            self._reply_private = bool(private or keep_private or secret)   # a private turn: its pause keeps nothing for the log
            if held is not None and not dropped:     # no branch above used the paused reply: shortened, nothing appended
                self._drop_held(held)
            self._keep_pause()                       # a pause cut this reply: what was not spoken is kept for resume
            self.busy = False
            self.sessions.set_state(sessions.CLAUDE_ID, "idle")
            self.sessions.set_state(sessions.LOCAL_CONV_ID, "idle")
            await self.send(self.status_message())
            await self.send(conversations_message())   # the Conversations list: last used times move with each request
            if kb_summaries.should_count(text, secret, portfolio_turn, medicine_turn):
                await asyncio.to_thread(kb_store.count_asked, text, time.time())   # M5b: last, once per request; never raises
        if listen_again:
            await self._start_listening_soon()   # "Yes?" was answered: listen once for the request
        elif reopen:
            await self._open_follow_up()         # the reply was spoken: listen for a follow-up without the name

    # ----- the logon greeting ---------------------------------------------------
    async def logon_greeting(self, now=None):
        """Once, after a sign-in start (server.py --logon). When a HUD is connected and nothing else holds the
        microphone or the turn, Friday stores, shows and speaks the time-of-day greeting, then opens the
        follow-up window the way a voice reply does. Skipped if the user talks or types first. A failure is
        logged and never stops the server."""
        try:
            await self._greet(now or datetime.now())
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.error("Logon greeting failed, carrying on: %s", self._safe(error))
            self.busy = False
            self.follow_pending = False
            if self.state != "idle":
                await self.set_state("idle")

    def request_wake_greeting(self):
        """The laptop was unlocked or woken: greet as at sign-in, at most once in WAKE_GREET_GAP_SECONDS.
        True when a greeting was started."""
        if self.greet_task is not None and not self.greet_task.done():
            return False
        if self.last_greet is not None and time.time() - self.last_greet < WAKE_GREET_GAP_SECONDS:
            return False
        self.user_spoke = False              # talking earlier in the day must not silence this greeting
        self.greet_task = asyncio.create_task(self.logon_greeting())
        return True

    async def _greet(self, now):
        waited = 0.0
        while not self.clients and waited < HUD_WAIT_SECONDS:
            await asyncio.sleep(0.2)
            waited += 0.2
        if not self.clients:
            log.info("logon greeting: no HUD connected after %.0f s, greeting anyway", HUD_WAIT_SECONDS)
        self.greet_due = True                        # the wake listener steps aside while the greeting waits
        try:
            while not self.user_spoke and (self.busy or self.state != "idle" or self.stream is not None
                                           or self.wake_recording or self.wake_checking or self.talk_requested):
                await asyncio.sleep(0.2)
        finally:
            self.greet_due = False                   # no await between here and self.busy = True below
        if self.user_spoke:
            log.info("logon greeting skipped: the user spoke first")
            return
        text = greeting.greeting(now, settings.call_name())
        self.last_greet = time.time()
        self.busy = True
        try:
            conversations.append({"role": "assistant", "text": text, "engine": "greeting", "model": ""})
            await self.say_line("friday", text)
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, text)
            await self._daily_after_greeting()          # once a day, after the greeting: counts only
        finally:
            self.busy = False
        reopen = settings.follow_up()
        self.follow_pending = reopen
        self._end_turn_lock(keep=reopen)
        await self.set_state("idle")
        if reopen:
            await self._open_follow_up()         # the greeting was spoken: listen for an answer without the name

    def speak(self, text):
        """Speak sentence by sentence, sending the voice level to the orb as it goes. The next sentence is
        made on the speech worker while this one plays. A pause (settings) comes between sentences. A barge-in
        sets hold: the sound stops here and this waits until it is released or Friday is stopped.
        Each Kokoro sentence is written to the usage log with its audio length."""
        self.stop_speaking = False
        self.window_wanted = False
        sentences = normalizer.split_sentences(talk.clean_for_speech(text))
        self._speak_run(_taker(sentences), rest=lambda: sentences[len(self._reply_taken):])

    def _speak_run(self, take, on_first=None, rest=None):
        """The speech of one reply, from a worker thread: the shared shell of speak (a whole reply) and of
        ReplyStream (a reply spoken while it is written). take: see _speak_sentences. on_first: called when the
        first sentence is taken, before it sounds. rest: the sentences not taken yet, when the run ends early.
        While a pause holds, nothing is spoken: the sentences are kept (_keep_unspoken)."""
        self.sessions.set_state(sessions.LOCAL_ID, "working")
        self._reply_taken, self._reply_done, self._reply_rest = [], 0, rest
        try:
            if self.pause_hold:
                self._keep_unspoken()
            else:
                self._speak_sentences(take, on_first)
            if self.pause_hold:
                self._keep_unspoken()                 # a pause that cut this run: what was not spoken is kept
        finally:
            self.hold.clear()
            self._playing = False
            self._tail_started = time.time()
            stats = self.barge.take_stats()
            if stats is not None:
                log.info(talk_over_line(stats))           # the talk-over numbers when the speech ends: never words or audio
            self._end_stop_scan()                         # the stop-sound numbers of this reply: never words or audio
            self.sessions.set_state(sessions.LOCAL_ID, "idle")
        self.send_from_thread({"type": "level", "value": 0})

    def _keep_pause(self):
        """At the end of a reply a pause cut: the unspoken part is kept (pause_words.Kept) for the resume."""
        if self.pause_hold:
            private = self._reply_private     # a private turn's question and spoken text are never kept as ordinary turns
            # the reply's stored turn: the continuation's, or the one this request stored (conversations.reply_since)
            stored = self._reply_stored
            if stored is None and self._reply_mark is not None:
                stored = conversations.reply_since(self._reply_mark)
            heard = " ".join(part for part in (self._reply_heard, self._spoken_text()) if part)
            # a private turn's model is not asked to continue: its continuation would be appended with no private flag
            self.kept = pause_words.Kept(self._unspoken + self._late, self._generation_cut and not private,
                                         "" if private else self._reply_question,
                                         spoken="" if private else self._spoken_text(),
                                         stored=stored, heard=heard)

    def _spoken_text(self):
        """The sentences of this speech run that were spoken in full, as one text."""
        return " ".join(self._reply_taken[:self._reply_done])

    def _drop_held(self, held, append=False):
        """A new request drops a paused reply. Its stored turn is shortened to what was spoken, nothing is appended. With
        no stored turn, the router and the picker (append) keep the spoken part as the earlier exchange, as before."""
        if held.stored is not None:
            conversations.trim_reply(held.stored, held.heard)
        elif append:
            self._keep_interrupted(held)

    def _keep_interrupted(self, held):
        """A new request drops a paused reply: the interrupted turn is saved to the conversation, the request and what
        was spoken of its reply, so the engine sees it in the earlier exchange."""
        if held.question:
            conversations.append({"role": "user", "text": held.question, "engine": "", "model": ""})
        if held.spoken:
            conversations.append({"role": "assistant", "text": held.spoken, "engine": "", "model": ""})

    async def _pause_check(self):
        """Each pass of announce_loop: a pause that has been silent for PAUSE_SILENCE_SECONDS resumes (pause_words.py).
        Silence counts from the user's last words or the last speech heard, whichever is later."""
        if self.pause_hold and not self.busy and pause_words.silence_passed(
                max(self._words_at, self.last_speech_at), time.monotonic()):
            await self._resume_after_pause()

    async def _resume_after_pause(self, kept=None):
        """The user is finished (silence after PAUSE_SILENCE_SECONDS, or "continue" at once): the kept part is spoken from
        where it stopped. If the model had not finished, it is then asked to continue. Nothing kept: the window closes as usual."""
        if kept is None:
            kept, self.kept = self.kept, None
        self.pause_hold = False
        self._reply_mark, self._reply_stored, self._reply_heard = None, kept.stored if kept else None, kept.heard if kept else ""
        if kept is None or not (kept.sentences or kept.generation_cut):
            log.info("pause: silence, nothing kept to say")
            return
        log.info("pause: silence, the kept part is said (%d sentences%s)", len(kept.sentences),
                 ", the model continues" if kept.generation_cut else "")
        if self.stream is not None:
            await self.stop_listening(cancel=True)   # the window's listen gives way to the speech
        self.busy, self.reply_open = True, True
        self._unspoken, self._late, self._reply_taken, self._reply_done = [], [], [], 0
        self._generation_cut, self._reply_question = kept.generation_cut, kept.question
        try:
            if kept.sentences:
                await self.set_state("speaking")
                await asyncio.to_thread(self.speak_reply, " ".join(kept.sentences))
                if not self.pause_hold:                  # the kept part was spoken: it joins what was heard of the reply
                    self._reply_heard = " ".join(part for part in (self._reply_heard, self._spoken_text()) if part)
                    self._reply_taken, self._reply_done = [], 0
            if kept.generation_cut and not self.pause_hold:
                await self._continue_cut_reply(kept)
        finally:
            self.reply_open = False
            self._keep_pause()
            self.busy = False
        reopen = settings.follow_up() and not self.pause_hold
        self.follow_pending = reopen
        self._end_turn_lock(keep=reopen)
        await self.set_state("idle")
        if reopen:
            asyncio.create_task(self._open_follow_up())

    async def _continue_cut_reply(self, kept):
        """The model had not finished the cut reply: the engine is asked for the rest, which is spoken."""
        prompt = pause_words.continue_prompt(kept.question, kept.spoken)
        context = await asyncio.to_thread(self._context_for, prompt, True)
        with conversations.unrecorded():                  # the instruction is not stored; only Friday's words are
            text, error = await asyncio.to_thread(self._ask_continuation, prompt, context)
        if error and not self.pause_hold:                 # the local model failed: said, never silently dropped
            await self.say_line("friday", error)
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, error)
            return
        if text and not self.pause_hold:
            before = conversations.mark()
            conversations.append({"role": "assistant", "text": text, "engine": settings.engine(), "model": ""})
            self._reply_stored, self._reply_heard = conversations.reply_since(before), ""   # the continuation is the reply now
            await self.say_line("friday", text)
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, text)

    def _ask_continuation(self, prompt, context):
        """From a worker thread: the local model's answer to the continue request (local first: nothing goes to the
        cloud from here). Returns (text, error): text "" when nothing is to be said."""
        turn, error = self._ask_local(prompt, local_first=True)
        if error is not None:
            return "", error
        if getattr(turn, "claude_question", ""):          # the model wants Claude: not sent here, nothing is said
            return "", None
        return (getattr(turn, "reply", "") or ""), None

    def _keep_unspoken(self):
        """The sentences of this speech run that were not completed, in order: those taken but not spoken, then the
        ones not taken yet. Kept for the pause (pause_words.Kept), and read when the reply is finished."""
        left = self._reply_taken[self._reply_done:]
        if self._reply_rest is not None:
            left = left + list(self._reply_rest())
        self._unspoken = left

    def _speak_sentences(self, take, on_first=None):
        """Speaks the sentences that take() gives, in order. take(block) returns the next sentence text, None when
        the reply has ended (or was stopped), or NOT_YET when block is False and none is written yet. The next
        sentence is made on the speech worker while this one plays, when it is already known. A pause comes
        between two sentences. Each Kokoro sentence is written to the usage log with its audio length."""
        pause = settings.sentence_pause()
        current = self._took(take(True))                  # the first sentence (a streamed reply waits for it)
        if current is not None and on_first is not None:
            on_first()
        speak_started = time.monotonic()
        pending = self.speech_pool.submit(self._make_sentence, current) if current is not None else None
        first = True
        while pending is not None:
            if self.stop_speaking:
                break
            ahead = self._took(take(False))               # the next sentence, if it is already written
            ahead_pending = self.speech_pool.submit(self._make_sentence, ahead) if _is_text(ahead) else None
            samples, rate = self._wait_for(pending)
            if first and self.turn is not None:
                self.turn.set(tts_first_ms=int((time.monotonic() - speak_started) * 1000))
            first = False
            if samples is None:
                break
            usage_log.record("kokoro", "local", "speak", audio_seconds=len(samples) / rate,
                             duration_ms=self.synth_ms.pop(current, 0),
                             turn=self.turn.id if self.turn is not None else "")
            self.previous_sentence, self.current_sentence = self.current_sentence, current
            if not self._play_sentence(samples, rate):
                break
            self._reply_done += 1                         # this sentence was spoken in full
            if ahead is NOT_YET:
                ahead = self._took(take(True))            # wait for the next sentence, or the end of the reply
                if _is_text(ahead):
                    ahead_pending = self.speech_pool.submit(self._make_sentence, ahead)
            if not _is_text(ahead):
                break
            if not self._pause(pause):
                break
            current, pending = ahead, ahead_pending
        self._check_hold()                                # never return while held

    def _took(self, sentence):
        """Records a sentence handed over by take(), so a pause knows what was left unspoken."""
        if _is_text(sentence):
            self._reply_taken.append(sentence)
        return sentence

    def _make_sentence(self, sentence):
        started = time.monotonic()
        samples, rate = talk.synthesize_local(self.kokoro, sentence)
        self.synth_ms[sentence] = int((time.monotonic() - started) * 1000)
        return samples, rate

    def _wait_for(self, future):
        """Waits for a sentence to be made, checking stop. Returns (None, None) when stopped."""
        while not future.done():
            if self.stop_speaking:
                return None, None
            time.sleep(0.05)
        return future.result()

    def _play_sentence(self, samples, rate):
        """Plays one sentence. False when stopped. A sentence cut by a barge-in is played again from its start
        once the hold is released without a stop."""
        window = max(1, int(0.1 * rate))
        while True:
            first = samples[:window]                      # the first window is known before the sound starts
            self._levels.append((time.time(), float(np.sqrt(np.mean(np.square(first)))) if len(first) else 0.0))
            self._playing = True                          # set before the sound starts, so the stream's start is "playing"
            self._sound_started = time.time()
            own = self.speaker is not None and self.speaker.play(samples, rate)   # the kept-open stream (speaker.py)
            if not own:
                sd.play(samples, rate)
            current = self.turn
            if current is not None:
                current.stage_end("first_audio")
            started, length = time.time(), len(samples) / rate
            cut = False
            while not self.stop_speaking:
                elapsed = time.time() - started
                if elapsed >= length and (not own or not self.speaker.playing()):
                    break                                 # handed over to the device: the sentence is over
                if elapsed >= length + SPEAKER_GIVE_UP_SECONDS:
                    break
                if self.hold.is_set():
                    cut = True
                    break
                i = int(elapsed * rate)
                block = samples[i:i + window]
                level = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
                self._levels.append((time.time(), level))
                self.send_from_thread({"type": "level", "value": min(1.0, level * 6)})
                time.sleep(0.05)
            sd.stop()
            if own:
                if cut or self.stop_speaking:
                    self.speaker.stop()                   # what was not handed to the device is dropped; the stream stays
                self.echo.sentence_done()                 # the delay is measured from what she just said
            self._playing = False
            self._tail_started = time.time()
            if self.stop_speaking:
                return False
            if not cut:
                return True
            if self._check_hold():
                return False

    def _check_hold(self):
        """In the speak thread: while hold is set, the sound is stopped and this waits, up to HOLD_SECONDS.
        Returns True when Friday was stopped."""
        if not self.hold.is_set():
            return self.stop_speaking
        sd.stop()
        started = time.time()
        while self.hold.is_set() and not self.stop_speaking:
            if time.time() - started > HOLD_SECONDS:
                self.hold.clear()                         # self-release: nothing released it in time
                break
            time.sleep(0.05)
        return self.stop_speaking

    def _pause(self, seconds):
        """The silence between two sentences. False when stopped; a hold during it is waited out here."""
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_speaking:
                return False
            if self.hold.is_set() and self._check_hold():
                return False
            time.sleep(0.05)
        return not self.stop_speaking

    def echo_arrived(self):
        """True once the sentence that is playing can be heard at the microphone (the speaker plays late)."""
        return time.time() - self._sound_started >= ECHO_ARRIVAL_SECONDS

    def phase(self):
        """"playing" while a sentence sounds, "tail" for TAIL_SECONDS after, else "quiet"."""
        if self._playing:
            return "playing"
        if time.time() - self._tail_started < TAIL_SECONDS:
            return "tail"
        return "quiet"

    def ref(self):
        """The loudest 0.1 s played in the last LEVEL_WINDOW_SECONDS: the echo the microphone will hear."""
        cutoff = time.time() - LEVEL_WINDOW_SECONDS
        while self._levels and self._levels[0][0] < cutoff:
            self._levels.popleft()
        return max((level for _, level in list(self._levels)), default=0.0)

    def recent_spoken(self):
        """The last two sentences spoken, for the barge-in echo check."""
        return " ".join(s for s in (self.previous_sentence, self.current_sentence) if s)

    async def cancel(self, window=False):
        """Stop (the button, or Esc) and the Esc key. window=True: the reply stops and the follow-up window opens after it."""
        log.info("stop pressed")
        self._end_voice_session("stop pressed")
        self.barge.abort()
        self.hold.clear()
        if self.stream:
            await self.stop_listening(cancel=True)
            self._finish_turn("cancelled")
        elif self.state == "speaking" or self.reply_stream is not None:   # also while a Local reply is still being written
            self.stop_speaking = True
            self.window_wanted = window
            if self.reply_stream is not None:
                self.reply_stream.cancel.set()       # the model request is closed: nothing more is written or spoken
            if self.turn is not None:
                self.turn.set(cut="stop")
            sd.stop()

    # ----- memory --------------------------------------------------------------
    # ----- the tray icon and the Talk hotkey (tray.py): the same as the HUD's Talk and Stop buttons -----
    async def tray_talk(self):
        """The hotkey and the tray's Talk item: exactly what the HUD's Talk button does."""
        if self.state == "listening":
            self.end_window_by_user()
            await self.stop_listening()
        elif self.state == "working":
            await self.send({"type": "toast", "text": BUSY_NOTICE})
        elif self.state == "speaking":
            await self.cancel(window=True)
        else:                                                   # idle or error
            await self.start_listening()

    def tray_actions(self):
        """The tray's four actions. The tray thread calls them; Talk and Stop run on Friday's loop."""
        def on_loop(coro):
            future = asyncio.run_coroutine_threadsafe(coro, self.loop)
            future.add_done_callback(_log_tray_failure)
            return future

        def quit_friday():
            DATA.mkdir(exist_ok=True)
            (DATA / "stopped").write_text("stopped by the tray's Quit\n", encoding="utf-8")   # an unlock must not restart it
            if web_server is not None:
                web_server.should_exit = True                   # serve() returns; main() ends with code 0

        return {
            "talk": lambda: on_loop(self.tray_talk()),
            "stop": lambda: on_loop(self.cancel(window=True)),
            "open": lambda: open_hud(hud_url()),
            "quit": quit_friday,
        }

    # ----- conversations (voice and typed commands, Transcript, Sessions tab) --------
    def _take_pick(self, text):
        """The answer to an open 'which one?' question: (action, conversation id), or None. Any reply closes
        the question, so a longer request is handled as a request."""
        pick, self.pick = self.pick, None
        if pick is None or (getattr(self, "state", "") != "speaking" and time.monotonic() - pick["at"] > PICK_SECONDS):
            return None
        index = conversations.parse_choice(text)
        if index is None or index >= len(pick["rows"]):
            return None
        return pick["action"], pick["rows"][index]["id"]

    def pick_open(self):
        """True while a numbered question is open: for PICK_SECONDS after it was read, and all the time it is spoken."""
        if self.explain_pick is not None and (getattr(self, "state", "") == "speaking"
                                              or time.monotonic() - self.explain_pick["at"] <= EXPLAIN_PICK_SECONDS):
            return True                              # "which one?" about mail is open too: a number answers it
        if self.pick is None:
            return False
        return getattr(self, "state", "") == "speaking" or time.monotonic() - self.pick["at"] <= PICK_SECONDS

    def _numbered(self, action, rows, prompt):
        """Open a numbered question about rows and return the reply that reads them out."""
        self.pick = {"action": action, "rows": rows[:PICK_ROWS], "at": time.monotonic()}
        titles = [f"{n}, {row.get('title') or 'New conversation'}" for n, row in enumerate(self.pick["rows"], 1)]
        return f"{prompt} " + ". ".join(titles) + ". Say the number."

    def _other_conversations(self, archived):
        """Conversations other than the current one that have at least one turn (a title). The current one and
        empty ones are left out, so 'resume last' and 'list' never offer the conversation already open."""
        current_id = conversations.current()["id"]
        return [row for row in conversations.list_conversations(archived=archived)
                if row["id"] != current_id and row.get("title")]

    def _conversation_command(self, kind, words):
        """Run a voice or typed conversation command. Returns (reply, reload): reload is True when the
        Transcript must be replaced by the conversation now current. Nothing here is stored as a turn."""
        if kind == "list":
            rows = self._other_conversations(archived=False)[:PICK_ROWS]
            if not rows:
                return "There are no other conversations yet.", False
            return self._numbered("open", rows, "Your conversations."), False
        if kind == "resume_last":
            rows = self._other_conversations(archived=False) or self._other_conversations(archived=True)
            if not rows:
                return "There is no earlier conversation to resume.", False
            conv = conversations.open_conversation(rows[0]["id"])
            return (f"Resumed {rows[0].get('title') or 'the last conversation'}.", True) if conv else (
                "That conversation is no longer there.", False)
        if kind == "resume":
            rows = conversations.find(words)
            if not rows:
                return "I couldn't find a conversation with those words.", False
            if len(rows) == 1:
                conv = conversations.open_conversation(rows[0]["id"])
                return (f"Resumed {rows[0].get('title') or 'that conversation'}.", True) if conv else (
                    "That conversation is no longer there.", False)
            return self._numbered("open", rows, "More than one conversation matches. Which one?"), False
        if kind == "archive":
            current = conversations.current()
            conversations.archive(current["id"])
            return "Archived this conversation. The next thing you say starts a new one.", True
        return "", False

    async def open_by_id(self, conv_id):
        """Open a conversation chosen in the HUD or by number: make it current, then send its Transcript."""
        conv = await asyncio.to_thread(conversations.open_conversation, conv_id)
        if conv is None:
            await self.send({"type": "toast", "text": "That conversation is no longer there."})
        await self.send_conversation()

    async def send_conversation(self):
        """The Transcript and the Conversations list, from the store (the current conversation)."""
        await self.send(conversation_message())
        await self.send(conversations_message())

    def log(self, text, reply, secs, source, tier, answered_by=None):
        row = {"ts": datetime.now().isoformat(timespec="seconds"), "tier": tier,
               "model": answered_by,
               "source": source, "secs": secs, "you": text, "friday": reply}
        with LOG_LOCK:   # so a row written during prune_log() is never lost
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        memory.log_request(text, reply, tier, secs, model=answered_by)   # and a readable copy in today's daily note


# ---------------------------------------------------------------------------
# Live vitals from the request log
# ---------------------------------------------------------------------------
def _when(value):
    """A time as epoch seconds, or None when it is not a time (a made-up time is never shown)."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _model_label(turn):
    """The model label shown under a reply, as the live replies show it ('Claude Haiku', 'instant')."""
    engine, model = str(turn.get("engine") or ""), str(turn.get("model") or "")
    if not model:
        return ""
    if engine == "claude" and model in brain.ALLOWED_MODELS:
        label = local_chat.route_label("claude", model)
    elif engine == "local":
        label = local_chat.route_label("local", model)
    elif engine == "chatgpt":
        label = local_chat.route_label("chatgpt")
    else:
        label = model
    return label + (websearch.SEARCHED_LABEL if turn.get("searched") else "")


def _log_rows():
    """The request log as (time, you, friday) rows, in file order. Unreadable lines are skipped."""
    try:
        text = LOG_FILE.read_text(encoding="utf-8")
    except OSError:
        text = ""
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
            when = datetime.fromisoformat(str(row["ts"])).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
        you, friday = row.get("you"), row.get("friday")
        rows.append((when, you if isinstance(you, str) else "", friday if isinstance(friday, str) else ""))
    return rows


def _log_times(turns):
    """The time of each stored turn. A turn without one (imported) takes the time of a request-log row with the
    same words. The walk runs from the newest turn back, so each match is the latest row not later than the turn
    after it, and times stay in order. A turn with a neighbour is matched on the pair (its question and reply);
    a turn alone is matched only when exactly one row fits. None where nothing fits, so no time is made up."""
    times = [_when(turn.get("ts")) for turn in turns]
    if all(when is not None for when in times):
        return times
    rows = _log_rows()
    by_you, by_friday = {}, {}
    for index, (_when_, you, friday) in enumerate(rows):
        if you:
            by_you.setdefault(you, []).append(index)
        if friday:
            by_friday.setdefault(friday, []).append(index)
    upper = float("inf")                         # no untimed turn may get a time later than the next timed turn
    for index in reversed(range(len(turns))):
        if times[index] is not None:
            upper = times[index]
            continue
        turn = turns[index]
        role, text = turn.get("role"), str(turn.get("text", ""))
        if role not in ("user", "assistant") or not text:
            continue
        neighbour = index + 1 if role == "user" else index - 1
        partner = None
        if 0 <= neighbour < len(turns) and turns[neighbour].get("role") not in (None, role) \
                and turns[neighbour].get("role") in ("user", "assistant"):
            partner = str(turns[neighbour].get("text", "")) or None
        if role == "user":
            candidates, partner_field = by_you.get(text, []), 2
        else:
            candidates, partner_field = by_friday.get(text, []), 1
        fits = [c for c in candidates if rows[c][0] <= upper]
        if partner is not None:
            pair = [c for c in fits if rows[c][partner_field] == partner]
            if not pair:
                continue                         # a pair that does not match is not a time: none is shown
            chosen = max(pair, key=lambda c: (rows[c][0], c))
        else:
            if len(fits) != 1:
                continue                         # none or ambiguous: no time
            chosen = fits[0]
        times[index] = rows[chosen][0]
        upper = times[index]
    return times


def turn_lines(turns, unlocked=False):
    """The Transcript lines for stored turns: who said it, the text, the model label of a reply, and the time.
    A private turn shows as a locked line (its time only) while the gate is closed."""
    lines = []
    for turn, when in zip(turns, _log_times(turns)):
        if turn.get("private") and not unlocked:
            lines.append({"who": "friday", "text": "Private item (locked)", "ts": when, "locked": True})
            continue
        who = "you" if turn.get("role") == "user" else "friday"
        text = str(turn.get("text", ""))
        if who == "friday":
            text = hindi.plain_stops(text)        # replies stored before the change too
        if turn.get("sources"):                  # shown as the live reply is: the pages read under Sources
            text = research.transcript_text(text, turn["sources"])
        line = {"who": who, "text": text, "ts": when}
        label = _model_label(turn) if who == "friday" else ""
        if label:
            line["model"] = label
        lines.append(line)
    return lines


def conversation_message():
    """The current conversation's Transcript, from the store. The HUD replaces its lines with these."""
    conv = conversations.current()
    return {"type": "conversation", "id": conv["id"], "title": conv.get("title") or "",
            "lines": turn_lines(conv.get("turns") or [], unlocked=private_items.GATE.unlocked())}


def conversations_message():
    """The Conversations list: the current id, the active conversations, and the archived ones with the date
    each is deleted (7 days after archiving)."""
    conv = conversations.current()
    archived = conversations.list_conversations(archived=True)
    for row in archived:
        at = _when(row.get("archived_at"))
        row["delete_at"] = at + conversations.DELETE_AFTER if at is not None else None
    return {"type": "conversations", "current": conv["id"], "title": conv.get("title") or "",
            "active": conversations.list_conversations(archived=False), "archived": archived}


def _log_row_is_old(line, cutoff):
    """True only for a row with a readable time older than the cut-off; anything else is kept."""
    try:
        row = json.loads(line)
        return datetime.fromisoformat(str(row["ts"])) < cutoff
    except (ValueError, KeyError, TypeError):
        return False


def prune_log(now=None):
    """Remove request-log rows older than LOG_RETENTION_DAYS and return how many were removed.

    Unreadable lines and rows without a readable time are kept. Rewrites through a temporary file in the
    same folder, under LOG_LOCK, and only when a row is removed. Raises on failure (Friday.prune_log catches it).
    """
    path = LOG_FILE
    cutoff = (now or datetime.now()) - timedelta(days=LOG_RETENTION_DAYS)
    with LOG_LOCK:
        if not path.exists():
            return 0
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if not _log_row_is_old(line, cutoff)]
        removed = len(lines) - len(kept)
        if not removed:
            return 0
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text("".join(kept), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()
    return removed


def stats():
    """Work out the live vitals from the request log."""
    rows = []
    if LOG_FILE.exists():
        for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    today = datetime.now().date().isoformat()
    todays = [r for r in rows if r["ts"].startswith(today)]
    hourly = [0] * 24
    for r in todays:
        hourly[int(r["ts"][11:13])] += 1
    claude_rows = [r for r in todays if r.get("tier", 2) == 2]
    avg = round(sum(r["secs"] for r in claude_rows) / len(claude_rows), 1) if claude_rows else None
    return {"today": len(todays), "instant": len(todays) - len(claude_rows), "avg": avg, "hourly": hourly,
            "recent": [r["secs"] for r in rows[-20:] if r.get("tier", 2) == 2], "total": len(rows)}


# ---------------------------------------------------------------------------
# Web server
# ---------------------------------------------------------------------------
friday: Friday = None


web_server = None      # the uvicorn server, kept so the tray's Quit can ask it to exit


def _log_tray_failure(future):
    """A tray action that raised on Friday's loop is logged; nothing else waits for it."""
    if not future.cancelled() and future.exception() is not None:
        log.error("Tray action failed: %s", future.exception())


def maybe_start_tray(friday_obj):
    """Starts the tray icon when main() wants it and the preference allows it. Returns the Tray, or None."""
    if not friday_obj.tray_wanted or not settings.tray():
        return None
    icon = tray.Tray(friday_obj.tray_actions(), hotkey=settings.hotkey())
    icon.start()                     # never raises; a machine without the icon just runs without it
    return icon


def serve(app):
    """Runs the HUD server until it is asked to exit (the tray's Quit). Returns, so the process ends with code 0."""
    global web_server
    web_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning",
                                               timeout_graceful_shutdown=5))
    try:
        web_server.run()
    except KeyboardInterrupt:             # Ctrl+C, as uvicorn.run does
        pass
    if not web_server.started:            # startup failed: not code 0, so restart.ps1 tries again
        raise SystemExit(3)


@asynccontextmanager
async def lifespan(app):
    friday.loop = asyncio.get_running_loop()
    kb_sync.apply_at_start()                # a copy on a second PC is read-only before any loop below can write to memory
    private_items.GATE.start_watch()        # a Windows lock closes private items within 2 seconds (winhello.py)
    friday.wake_task = asyncio.create_task(friday.wake_loop())
    friday.announce_task = asyncio.create_task(friday.announce_loop())
    friday.news_task = asyncio.create_task(friday.news_loop())     # company news: every 600 s (news_watch.py)
    friday.alert_task = asyncio.create_task(friday.alert_loop())      # price alerts: every 300 s in market hours (portfolio_alerts.py)
    browsing_history.clear_copies()              # once at start: no stale copy of a Chrome History file is left behind
    friday.browsing_task = asyncio.create_task(friday.browsing_loop())
    friday.ollama_task = asyncio.create_task(friday.ollama_loop())
    friday.sessions_task = asyncio.create_task(friday.sessions_loop())
    friday.sweep_task = asyncio.create_task(friday.sweep_loop())
    friday.mail_task = asyncio.create_task(friday.mail_loop())
    friday.sync_task = asyncio.create_task(friday.sync_loop())     # memory sync: checks at start, then every 900 s
    friday.calendar_wake = asyncio.Event()
    friday.calendar_task = asyncio.create_task(friday.calendar_sync_loop())
    friday.note_trigger.start()
    friday.tray = maybe_start_tray(friday)
    url = hud_url()
    if friday.logon_start:
        threading.Timer(1.0, lambda: open_hud(url)).start()          # Chrome, as the sign-in start asks
        friday.greet_task = asyncio.create_task(friday.logon_greeting())
    else:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"\nFriday HUD running at {url}  (close this window to stop)\n")
    try:
        yield
    finally:
        kb_embed.stop()                                # ends the embedding server this Friday started, if any
        if friday.tray is not None:
            friday.tray.stop()                         # removes the icon and the hotkey, ends the tray thread
        if friday.greet_task is not None:
            friday.greet_task.cancel()
        friday.sessions_task.cancel()
        friday.sweep_task.cancel()
        friday.mail_task.cancel()
        friday.sync_task.cancel()
        friday.calendar_task.cancel()
        friday.note_trigger.stop()
        friday.browsing_task.cancel()
        friday.ollama_task.cancel()
        friday.quitting.set()                          # the wake listener thread sees this in stop() and ends
        friday._close_wake_mic()                       # and its microphone stream is closed
        if getattr(friday, "speaker", None) is not None:
            friday.speaker.close()                     # her speech stream is closed
        if friday.wake_task is not None:
            friday.wake_task.cancel()
        friday.brain.stop()                            # keeps the saved conversation for next time
        friday.chatgpt.stop()                          # closes the Codex connection; the ChatGPT conversations are kept


app = FastAPI(lifespan=lifespan)


@app.api_route("/", methods=["GET", "HEAD"])
async def page():
    return FileResponse(HUD_NEXT)


@app.get("/next")
async def next_page():
    return FileResponse(HUD_NEXT)


@app.get("/classic")
async def classic_page():
    return FileResponse(HUD_PAGE)


async def run_self_test(ws):
    """The HUD's Test button: checks run as a task, so the socket keeps answering meanwhile."""
    results = await friday.self_test()
    await ws.send_json({"type": "self_test", "results": results})


@app.post("/wake-greeting")
async def wake_greeting_request(request: Request):
    """Called by wake_friday.ps1 on unlock or wake. The header keeps web pages out (they cannot set it on a
    cross-site request) and the Host check stops another name that points at this computer."""
    host = request.headers.get("host", "")
    if request.headers.get("x-friday") != "wake" or host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        return JSONResponse({"greeting": False}, status_code=403)
    return {"greeting": friday.request_wake_greeting()}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    origin = ws.headers.get("origin")          # browsers send Origin on websockets; a missing or other origin is refused
    if origin is None or not origin_allowed(origin):
        await ws.close(code=1008)
        return
    await ws.accept()
    key = ws.query_params.get("key", "")       # the per-run key from the HUD's link; a program without it gets no answers
    if not secrets.compare_digest(key.encode("utf-8"), WS_TOKEN.encode("utf-8")):
        await ws.close(code=4401)
        return
    friday.clients.add(ws)
    await friday.refresh_ollama()             # llama-server's state and chat models, for the engine controls
    await ws.send_json({"type": "hello", "state": friday.state, "model": friday.model,
                        "panels": memory.panels(), "stats": stats(),
                        "transcript": turn_lines(conversations.current().get("turns") or [], unlocked=private_items.GATE.unlocked()),   # the current conversation, from the store
                        "status": friday.status_items(), "wake_name": wake.name(),
                        "sessions": friday.sessions.items(), "muted": friday.muted, "voice": friday.voice_status(),
                        **friday.engine_fields()})
    await ws.send_json(conversations_message())
    pending_command = friday.commands.current_message()     # a command question still open is shown to this client too
    if pending_command is not None:
        await ws.send_json(pending_command)
    await ws.send_json(friday.voice_lock_message())         # a new HUD shows the lock state at once
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "talk_start":
                asyncio.create_task(friday.start_listening())
            elif kind == "talk_stop":
                friday.end_window_by_user()                   # the Talk button closes a follow-up window, not re-opens it
                asyncio.create_task(friday.stop_listening())
            elif kind == "cancel":
                await friday.cancel(window=True)              # the HUD's Stop button and Esc open the follow-up window
            elif kind == "private_unlock":                # the HUD's Unlock button on a locked private line
                asyncio.create_task(friday.private_turn("unlock"))
            elif kind == "mute":                          # the Mute button: stop or resume listening
                await friday.set_mute(bool(msg.get("muted")))
            elif kind == "note_accept":
                friday.note_trigger.accept_take_notes()
            elif kind == "note_ignore":
                friday.note_trigger.reject_ignore()
            elif kind == "note_stop":
                friday.note_trigger.manual_stop()
            elif kind == "voice_enrol":
                asyncio.create_task(friday.start_voice_session("enrol"))   # Hello first, then the sentences
            elif kind == "voice_delete":
                asyncio.create_task(friday.delete_voice())                 # Hello first
            elif kind == "voice_reset":
                await friday.reset_voice_lock()               # releases the caller's voice print; the setting stays on
            elif kind == "self_test":
                asyncio.create_task(run_self_test(ws))
            elif kind == "text" and msg.get("text"):
                # A typed yes or no answers a command card only when this client was shown that card (command_id,
                # sent by the HUD only for a card it holds) and no search question is open. Otherwise it is an
                # ordinary request, so "yes" to a search question still answers that question.
                if not friday.typed_command_answer(msg["text"], msg.get("command_id")):
                    asyncio.create_task(friday.typed_request(msg["text"], label=msg.get("label")))
            elif kind == "google_status":                              # Settings: is Google connected, may Friday change mail?
                await ws.send_json(friday.google_status_message())
            elif kind == "google_connect":                             # Settings: the browser sign-in, in a thread
                asyncio.create_task(asyncio.to_thread(friday.google_connect))
            elif kind in FIRST_LOOK_MESSAGES:                          # the first look's screen and buttons
                asyncio.create_task(friday.first_look_hud(msg))
            elif kind in MAIL_RULES_MESSAGES:                          # the mail rules panel: open, answer, stop
                asyncio.create_task(friday.mail_rules_send(kind, msg))
            elif kind == "chatgpt_status":                             # Settings: is ChatGPT connected, on which plan?
                await ws.send_json(await asyncio.to_thread(friday.chatgpt_status_message))
            elif kind == "chatgpt_sign_in":                            # Settings: the browser sign-in (answered at once, then later)
                await ws.send_json(await asyncio.to_thread(friday.chatgpt_sign_in))
            elif kind == "chatgpt_sign_out":                           # Settings: sign out of ChatGPT
                await ws.send_json(await asyncio.to_thread(friday.chatgpt_sign_out))
            elif kind == "mail_counts":                                # the new page's mail tile: numbers only
                asyncio.create_task(friday._send_mail_counts(ws))
            elif kind in SYNC_MESSAGES:                                # Settings: memory sync; the answer goes to this page only
                asyncio.create_task(friday.sync_message(ws, kind, msg))
            elif kind in NOTES_EXPORT_MESSAGES:                        # Settings: notes export/import; the answer goes to this page only
                asyncio.create_task(friday.notes_export_message(ws, kind, msg))
            elif kind == "memory_list":                                # the Memory panel: current facts, to this page only
                asyncio.create_task(friday._send_memory(ws))
            elif kind == "image_notes":                                # a picture for lecture notes: local model only
                asyncio.create_task(friday.image_notes_message(ws, msg))
            elif kind == "notes_search":
                asyncio.create_task(friday.notes_search_message(ws, msg))
            elif kind in MAIL_MESSAGES:                                # the mail table: its own task, never the socket
                asyncio.create_task(friday.mail_message(msg))
            elif kind == "command_answer":                             # the Yes / No buttons on a command question
                friday.commands.answer(msg.get("id"), msg.get("answer") == "yes")
            elif kind == "model" and msg.get("model") in settings.CLAUDE_MODELS:
                friday.model = settings.save_claude_model(msg["model"])     # saved; the dropdown follows
                await friday.send({"type": "model", "model": friday.model})
                await friday.send(friday.status_message())
                await friday.send(friday.engine_message())
            elif kind == "directive":
                memory.toggle_directive(int(msg["index"]))
                await friday.send({"type": "panels", "data": memory.panels()})
            elif kind == "set_profile":                                # the first-run choice: Personal or Work, saved once
                try:
                    await friday.choose_profile(msg.get("profile"))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "set_engine":
                try:
                    await friday.choose_engine(msg.get("engine"))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "set_default_model":
                try:
                    await friday.choose_default(msg.get("choice"))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "set_local_model":
                try:
                    await friday.set_local_model(msg.get("model", ""))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "list_models":
                await friday.broadcast_engine(refresh=True)
            elif kind == "web_answer":                       # the Yes / No buttons on a search question
                open_ask = friday.asks.current()
                if open_ask and open_ask["id"] == msg.get("id") and msg.get("answer") in ("yes", "no"):
                    yes = msg["answer"] == "yes"
                    asyncio.create_task(friday.handle("yes" if yes else "no", label="Yes" if yes else "No"))
            elif kind in ("conversation_open", "conversation_new", "conversation_archive"):
                # the Conversations control and the Sessions tab. While a request is answered, nothing that
                # changes the conversation it belongs to is allowed (archiving another one still is).
                target = msg.get("id") if isinstance(msg.get("id"), str) else None
                current_id = (await asyncio.to_thread(conversations.current))["id"]
                if friday.busy and (kind != "conversation_archive" or target == current_id):
                    await ws.send_json({"type": "toast", "text": BUSY_NOTICE})
                elif kind == "conversation_new":
                    await friday.leave_questions()
                    await asyncio.to_thread(conversations.create)
                    await friday.send_conversation()
                elif target is not None:
                    if kind == "conversation_open":
                        if target != current_id:
                            await friday.leave_questions()
                        await friday.open_by_id(target)
                    else:
                        if target == current_id:
                            await friday.leave_questions()
                        await asyncio.to_thread(conversations.archive, target)
                        await friday.send_conversation()
            elif kind == "usage":
                await ws.send_json(usage_log.usage_message(msg.get("days")))
            elif kind == "settings_get":
                await ws.send_json(friday.settings_message())
            elif kind == "browsing_get":
                await ws.send_json(friday.browsing_message())
            elif kind == "browsing_save":
                await ws.send_json(friday.browsing_save(msg))
            elif kind == "browsing_forget":
                await ws.send_json(friday.browsing_forget())
            elif kind == "voice_save":
                try:
                    if msg.get("local_voice") is not None:
                        settings.save_local_voice(msg["local_voice"])
                    if msg.get("voice_effect") is not None:
                        settings.save_voice_effect(msg["voice_effect"])
                    if msg.get("speech_speed") is not None:
                        settings.save_speech_speed(msg["speech_speed"])
                    if msg.get("listen_language") is not None:
                        settings.save_listen_language(msg["listen_language"])
                        hearing.preload()          # Hinglish just turned on: load Gemma now, not on the first clip
                    if msg.get("follow_up") is not None:
                        settings.save_follow_up(msg["follow_up"])
                    if msg.get("daily_summary") is not None:
                        settings.save_daily_summary(msg["daily_summary"])
                    friday._save_broker_settings(msg)
                    if msg.get("understand_wordings") is not None:
                        settings.save_understand_wordings(msg["understand_wordings"])
                    if msg.get("mail_rules") is not None:
                        settings.save_mail_rules(msg["mail_rules"])      # on: the rules may move mail after a preview
                    if msg.get("sentence_pause") is not None:
                        settings.save_sentence_pause(msg["sentence_pause"])
                    if msg.get("end_wait") is not None:
                        settings.save_end_wait(msg["end_wait"])      # an unknown value is ignored
                    if msg.get("talk_interrupt") is not None:
                        settings.save_talk_interrupt(msg["talk_interrupt"])
                    if msg.get("sounds") is not None:
                        settings.save_sounds(msg["sounds"])
                    if msg.get("one_breath") is not None:
                        settings.save_one_breath(msg["one_breath"])
                    if msg.get("stream_replies") is not None:
                        settings.save_stream_replies(msg["stream_replies"])
                    if msg.get("user_name") is not None:
                        settings.save_user_name(msg["user_name"])     # "" clears it: the Windows first name is used
                        await friday.refresh_owner_name()             # Claude and ChatGPT now call you by it
                    if msg.get("web_search") is not None:
                        mode = settings.save_web_search(msg["web_search"])
                        await asyncio.to_thread(friday.brain.set_web_mode, mode)   # reconnects Claude next ask
                    await ws.send_json(friday.settings_message())      # applies at once: read at each call
                except ValueError as error:
                    await ws.send_json(friday.settings_message(error=str(error)))
    except WebSocketDisconnect:
        friday.client_left(ws)


def port_in_use(port):
    """True when something already listens on 127.0.0.1:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def setup_logging():
    """Console and DATA/friday.log. Only in the real server, so the tests keep their own logging."""
    DATA.mkdir(exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(DATA / "friday.log", maxBytes=5 * 1024 * 1024,
                                                        backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    log.setLevel(logging.INFO)
    log.addHandler(file_handler)
    log.addHandler(console)


def main(argv=None):
    """The real startup: logs, port check, models, then the HUD server. tests\\hud_harness.py starts it this way too.
    --logon (the sign-in task) opens the HUD in Chrome and has Friday greet once. Off by default."""
    global friday
    parser = argparse.ArgumentParser(description="Friday HUD server")
    parser.add_argument("--logon", action="store_true", help="started at sign-in: open Chrome and greet once")
    parser.add_argument("--no-tray", action="store_true", help="no tray icon and no hotkey")
    args, _unknown = parser.parse_known_args(argv)
    setup_logging()
    if port_in_use(PORT):
        print(f"Friday is already running at http://localhost:{PORT}. Close it first.")
        raise SystemExit(1)
    print("Starting Friday...")
    friday = Friday()
    friday.logon_start = args.logon
    friday.tray_wanted = not args.no_tray
    serve(app)


if __name__ == "__main__":
    main()
