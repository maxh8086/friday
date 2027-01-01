"""
Friday preferences, saved in data\\preferences.json on this computer. Nothing here holds a key or a password.

The chat engine is Claude, Local (Ollama on this computer) or ChatGPT (the user's ChatGPT plan through Codex, chat
only). Whisper and Kokoro handle the voice.
Every function reads the file at call time, so a change applies at once.
"""

import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import browsing_history
import wake   # the wake name (always Friday)

HERE = Path(__file__).parent
PREFERENCES_FILE = HERE / "data" / "preferences.json"   # read at call time; never a key


def _read_preferences():
    try:
        data = json.loads(Path(PREFERENCES_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_preference(key, value):
    data = _read_preferences()                 # keeps every other preference
    data[key] = value
    Path(PREFERENCES_FILE).parent.mkdir(parents=True, exist_ok=True)
    Path(PREFERENCES_FILE).write_text(json.dumps(data, indent=2), encoding="utf-8")


def wake_name():
    """The wake name. It is always Friday; a saved wake_name preference is ignored."""
    return wake.name()


RESEARCH_SEARCH_KEY = "research_search_model"     # Ollama model that calls web_search
RESEARCH_REFINE_KEY = "research_refine_model"     # Ollama model that checks and tightens the draft
DEFAULT_RESEARCH_SEARCH_MODEL = "hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M"
DEFAULT_RESEARCH_REFINE_MODEL = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"


def _research_model(key, default):
    value = _read_preferences().get(key)
    return value.strip() if isinstance(value, str) and value.strip() else default


def research_search_model():
    return _research_model(RESEARCH_SEARCH_KEY, DEFAULT_RESEARCH_SEARCH_MODEL)


def research_refine_model():
    return _research_model(RESEARCH_REFINE_KEY, DEFAULT_RESEARCH_REFINE_MODEL)


ENGINE_KEY = "engine"                        # "claude" | "local" | "chatgpt": who answers the conversation
ENGINES = ("claude", "local", "chatgpt")
DEFAULT_ENGINE = "local"
LOCAL_MODEL_KEY = "local_model"              # the Ollama chat model used by the Local engine
DEFAULT_LOCAL_MODEL = "hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M"
CLAUDE_MODEL_KEY = "claude_model"            # the Claude model for Claude answers: haiku or sonnet
CLAUDE_MODELS = ("haiku", "sonnet")
DEFAULT_CLAUDE_MODEL = "haiku"


PROFILE_KEY = "profile"                      # "personal" | "work": chosen once per computer; unset is treated as work
PROFILES = ("personal", "work")


def profile():
    """'personal' or 'work'. '' when not chosen yet, or when the saved value is unknown."""
    value = _read_preferences().get(PROFILE_KEY)
    return value if value in PROFILES else ""


def is_personal():
    """True only on a computer chosen as personal. A work computer, or one not chosen yet, is treated as work."""
    return profile() == "personal"


def save_profile(name):
    """Saves the choice, once. Raises ValueError (a plain sentence) when a choice is already saved or the name is unknown."""
    if profile():
        raise ValueError("This computer's kind is already chosen. To change it, close Friday and remove the "
                         "\"profile\" line from data\\preferences.json.")
    if name not in PROFILES:
        raise ValueError("Pick one of: " + ", ".join(PROFILES) + ".")
    _save_preference(PROFILE_KEY, name)
    return name


def allowed_engines():
    """Every engine on a personal computer. On a work computer, or before a choice, only the local one: an engine
    added later stays off here until it is added to this list."""
    return ENGINES if is_personal() else ("local",)


def off_text(what):
    """The sentence that says a service is off here, for the reason it is off."""
    if profile() == "work":
        return f"{what} is off on this work computer."
    return f"{what} is off until you choose Personal or Work in Friday's window."


def engine():
    """'claude', 'local' or 'chatgpt'. Local when unset, unknown, not allowed on this computer, or from the removed Gemini engine."""
    value = _read_preferences().get(ENGINE_KEY)
    return value if value in allowed_engines() else DEFAULT_ENGINE


def save_engine(name):
    if name not in ENGINES:
        raise ValueError("Pick one of: " + ", ".join(ENGINES) + ".")
    if name not in allowed_engines():
        raise ValueError(off_text("ChatGPT" if name == "chatgpt" else "Claude"))
    _save_preference(ENGINE_KEY, name)
    return name


def claude_model():
    """The saved Claude model (Haiku | Sonnet). Haiku when unset or unknown."""
    value = _read_preferences().get(CLAUDE_MODEL_KEY)
    return value if value in CLAUDE_MODELS else DEFAULT_CLAUDE_MODEL


def save_claude_model(name):
    if name not in CLAUDE_MODELS:
        raise ValueError("Pick one of: " + ", ".join(CLAUDE_MODELS) + ".")
    _save_preference(CLAUDE_MODEL_KEY, name)
    return name


def local_model():
    return _research_model(LOCAL_MODEL_KEY, DEFAULT_LOCAL_MODEL)


def save_local_model(name):
    chosen = (name or "").strip()
    if not chosen:
        raise ValueError("Pick a model.")
    _save_preference(LOCAL_MODEL_KEY, chosen)
    return chosen


LOCAL_VOICES = ("hf_alpha", "hf_beta", "bm_george")   # Indian female 1, Indian female 2, British male
DEFAULT_LOCAL_VOICE = "hf_alpha"
VOICE_KEY = "local_voice"
EFFECTS = ("autotune", "off")
DEFAULT_EFFECT = "off"
EFFECT_KEY = "voice_effect"


def local_voice():
    """The Kokoro voice that speaks locally. hf_alpha when unset or unknown."""
    value = _read_preferences().get(VOICE_KEY)
    return value if value in LOCAL_VOICES else DEFAULT_LOCAL_VOICE


def save_local_voice(voice):
    if voice not in LOCAL_VOICES:
        raise ValueError("Pick one of: " + ", ".join(LOCAL_VOICES) + ".")
    _save_preference(VOICE_KEY, voice)
    return voice


def voice_effect():
    """'autotune' or 'off'. off when unset or unknown."""
    value = _read_preferences().get(EFFECT_KEY)
    return value if value in EFFECTS else DEFAULT_EFFECT


def save_voice_effect(effect):
    if effect not in EFFECTS:
        raise ValueError("Pick one of: " + ", ".join(EFFECTS) + ".")
    _save_preference(EFFECT_KEY, effect)
    return effect


WEB_SEARCH_KEY = "web_search"
WEB_SEARCH_MODES = ("ask", "auto", "off")   # ask first (default), search automatically, or never
DEFAULT_WEB_SEARCH = "ask"


def web_search():
    """'ask' (default), 'auto' or 'off'. 'ask' when unset or unknown."""
    value = _read_preferences().get(WEB_SEARCH_KEY)
    return value if value in WEB_SEARCH_MODES else DEFAULT_WEB_SEARCH


def save_web_search(mode):
    if mode not in WEB_SEARCH_MODES:
        raise ValueError("Pick one of: " + ", ".join(WEB_SEARCH_MODES) + ".")
    _save_preference(WEB_SEARCH_KEY, mode)
    return mode


FOLLOW_UP_KEY = "follow_up"
SPEED_KEY = "speech_speed"
SPEECH_SPEEDS = (1.0, 1.25, 1.5)
DEFAULT_SPEECH_SPEED = 1.25


def follow_up():
    """True (default) when Friday listens for a follow-up for a few seconds after a voice reply."""
    return _read_preferences().get(FOLLOW_UP_KEY) is not False


def save_follow_up(flag):
    _save_preference(FOLLOW_UP_KEY, bool(flag))
    return bool(flag)


DAILY_SUMMARY_KEY = "daily_summary"


def daily_summary():
    """Whether the first greeting of the day also says the daily summary (on unless turned off)."""
    return _read_preferences().get(DAILY_SUMMARY_KEY) is not False


def save_daily_summary(flag):
    _save_preference(DAILY_SUMMARY_KEY, bool(flag))
    return bool(flag)


MAIL_RULES_KEY = "mail_rules"


def mail_rules():
    """True when the mail cleanup rules may move mail by themselves (off unless turned on; see mail_rules.py)."""
    return _read_preferences().get(MAIL_RULES_KEY) is True


def save_mail_rules(flag):
    _save_preference(MAIL_RULES_KEY, bool(flag))
    return bool(flag)


UNDERSTAND_WORDINGS_KEY = "understand_wordings"


def understand_wordings():
    """Whether the local model picks an action for a request no fixed phrase matches (on unless turned off)."""
    return _read_preferences().get(UNDERSTAND_WORDINGS_KEY) is not False


def save_understand_wordings(flag):
    _save_preference(UNDERSTAND_WORDINGS_KEY, bool(flag))
    return bool(flag)


BROKER_REPLY_KEY = "broker_reply"
BROKER_REPLIES = ("full", "short", "silent")
OFFICE_HOURS_KEY = "office_hours"
DEFAULT_OFFICE_HOURS = ("09:00", "18:00")
SILENT_WITH_OTHERS_KEY = "silent_with_others"
TRIGGER_NEWS_KEY = "trigger_news"


def broker_reply():
    """How a broker answer is given: "full" (default), "short" or "silent" (broker_style.py)."""
    value = _read_preferences().get(BROKER_REPLY_KEY)
    return value if value in BROKER_REPLIES else "full"


def save_broker_reply(value):
    if value not in BROKER_REPLIES:
        raise ValueError("Pick one of: " + ", ".join(BROKER_REPLIES) + ".")
    _save_preference(BROKER_REPLY_KEY, value)
    return value


def _clock(value):
    return isinstance(value, str) and len(value) == 5 and value[2] == ":" and value[:2].isdigit() \
        and value[3:].isdigit() and int(value[:2]) < 24 and int(value[3:]) < 60


def office_hours():
    """(on, start, end): silent broker answers on weekdays between the two "HH:MM" times. Off unless turned on."""
    value = _read_preferences().get(OFFICE_HOURS_KEY)
    value = value if isinstance(value, dict) else {}
    start, end = value.get("start"), value.get("end")
    return (value.get("on") is True, start if _clock(start) else DEFAULT_OFFICE_HOURS[0],
            end if _clock(end) else DEFAULT_OFFICE_HOURS[1])


def save_office_hours(on, start, end):
    if not (_clock(start) and _clock(end)):
        raise ValueError("Give the times as HH:MM.")
    _save_preference(OFFICE_HOURS_KEY, {"on": bool(on), "start": start, "end": end})
    return (bool(on), start, end)


def silent_with_others():
    """True when broker answers go silent after another voice is heard (off unless turned on)."""
    return _read_preferences().get(SILENT_WITH_OTHERS_KEY) is True


def save_silent_with_others(flag):
    _save_preference(SILENT_WITH_OTHERS_KEY, bool(flag))
    return bool(flag)


def trigger_news():
    """True unless turned off: Friday tells when a Zerodha trigger executes (broker_watch.py)."""
    return _read_preferences().get(TRIGGER_NEWS_KEY) is not False


def save_trigger_news(flag):
    _save_preference(TRIGGER_NEWS_KEY, bool(flag))
    return bool(flag)


SENTENCE_PAUSE_KEY = "sentence_pause"
SENTENCE_PAUSES = (0.5, 0.7, 1.0)          # seconds between sentences of a reply
DEFAULT_SENTENCE_PAUSE = 0.7
END_WAIT_KEY = "end_wait"
END_WAITS = (1.5, 2, 3, 5)                 # seconds of quiet, once you have spoken, that end your turn
TALK_INTERRUPT_KEY = "talk_interrupt"


def end_wait():
    """1.5, 2, 3 or 5 seconds of quiet that end your turn, or None when unset or unknown (server uses its default)."""
    value = _read_preferences().get(END_WAIT_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value in END_WAITS else None


def save_end_wait(seconds):
    """Saves a value from END_WAITS and returns it as a float. Any other value is ignored: nothing is written, None."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds not in END_WAITS:
        return None
    _save_preference(END_WAIT_KEY, float(seconds))
    return float(seconds)


def sentence_pause():
    """0.5, 0.7 or 1.0 seconds between sentences. 0.7 when unset or unknown."""
    value = _read_preferences().get(SENTENCE_PAUSE_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT_SENTENCE_PAUSE
    return float(value) if float(value) in SENTENCE_PAUSES else DEFAULT_SENTENCE_PAUSE


def save_sentence_pause(seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds not in SENTENCE_PAUSES:
        raise ValueError("Pick one of: " + ", ".join(str(s) for s in SENTENCE_PAUSES) + ".")
    _save_preference(SENTENCE_PAUSE_KEY, float(seconds))
    return float(seconds)


def talk_interrupt():
    """True (default) when Friday listens while speaking, so you can talk over it to stop or ask."""
    return _read_preferences().get(TALK_INTERRUPT_KEY) is not False


def save_talk_interrupt(flag):
    _save_preference(TALK_INTERRUPT_KEY, bool(flag))


TRAY_KEY = "tray"


def tray():
    """True (default) when Friday shows its tray icon and the Talk hotkey. "tray": false turns both off."""
    return _read_preferences().get(TRAY_KEY) is not False


def hotkey():
    """The Talk hotkey as written in preferences ("hotkey": "ctrl+alt+f"), or None for the default (tray.py)."""
    value = _read_preferences().get("hotkey")
    return value if isinstance(value, str) else None


def save_tray(flag):
    _save_preference(TRAY_KEY, bool(flag))


SOUNDS_KEY = "sounds"


def sounds():
    """True (default) when Friday plays the short listening sounds: ready to listen, and done."""
    return _read_preferences().get(SOUNDS_KEY) is not False


def save_sounds(flag):
    _save_preference(SOUNDS_KEY, bool(flag))


STREAM_REPLIES_KEY = "stream_replies"


def stream_replies():
    """True (default) when the Local engine's reply is spoken while it is written. False: spoken once it is complete."""
    return _read_preferences().get(STREAM_REPLIES_KEY) is not False


def save_stream_replies(flag):
    _save_preference(STREAM_REPLIES_KEY, bool(flag))


ONE_BREATH_KEY = "one_breath"


def one_breath():
    """True (default) when the name and the request can come in one breath: "Friday, what time is it"."""
    return _read_preferences().get(ONE_BREATH_KEY) is not False


def save_one_breath(flag):
    _save_preference(ONE_BREATH_KEY, bool(flag))


VOICE_LOCK_KEY = "voice_lock"


def voice_lock():
    """True (default) when Friday ignores follow-ups, talk-over and wake words from a voice other than the caller's."""
    return _read_preferences().get(VOICE_LOCK_KEY) is not False


def save_voice_lock(flag):
    _save_preference(VOICE_LOCK_KEY, bool(flag))
    return bool(flag)
    return bool(flag)


def speech_speed():
    """1.0, 1.25 or 1.5: multiplies the speaking speed. 1.25 when unset or unknown."""
    value = _read_preferences().get(SPEED_KEY)
    return value if value in SPEECH_SPEEDS and not isinstance(value, bool) else DEFAULT_SPEECH_SPEED


def save_speech_speed(speed):
    if isinstance(speed, bool) or speed not in SPEECH_SPEEDS:
        raise ValueError("Pick one of: " + ", ".join(str(s) for s in SPEECH_SPEEDS) + ".")
    _save_preference(SPEED_KEY, float(speed))
    return float(speed)


LISTEN_LANGUAGE_KEY = "listen_language"
LISTEN_LANGUAGES = ("en+hi", "en")          # English and Hindi (Urdu counts as Hindi), or English only
DEFAULT_LISTEN_LANGUAGE = "en+hi"


def listen_language():
    """'en+hi' (default) or 'en'. 'en+hi' when unset or unknown."""
    value = _read_preferences().get(LISTEN_LANGUAGE_KEY)
    return value if value in LISTEN_LANGUAGES else DEFAULT_LISTEN_LANGUAGE


def save_listen_language(language):
    if language not in LISTEN_LANGUAGES:
        raise ValueError("Pick one of: " + ", ".join(LISTEN_LANGUAGES) + ".")
    _save_preference(LISTEN_LANGUAGE_KEY, language)
    return language


PRICE_BROKER_KEY = "price_broker"            # "zerodha" or "google": where price alerts and price questions get prices
PRICE_BROKERS = ("zerodha", "google")       # Upstox has no price tool, so it is never a price choice
PRICE_ASKED_KEY = "price_broker_asked"      # the choice question was asked (once ever)
PRICE_SIGNIN_DAY_KEY = "price_signin_day"   # the day the Zerodha sign-in question was asked (once a day)


def price_broker():
    """'zerodha' or 'google' as the user chose; '' when never chosen (Friday then asks once)."""
    value = _read_preferences().get(PRICE_BROKER_KEY)
    return value if value in PRICE_BROKERS else ""


def save_price_broker(name):
    if name not in PRICE_BROKERS:
        raise ValueError("Pick one of: " + ", ".join(PRICE_BROKERS) + ".")
    _save_preference(PRICE_BROKER_KEY, name)
    return name


def price_broker_asked():
    return _read_preferences().get(PRICE_ASKED_KEY) is True


def mark_price_broker_asked():
    _save_preference(PRICE_ASKED_KEY, True)


def price_signin_day():
    """The IST date the Zerodha sign-in question was last asked, or ''."""
    value = _read_preferences().get(PRICE_SIGNIN_DAY_KEY)
    return value if isinstance(value, str) else ""


def save_price_signin_day(day):
    _save_preference(PRICE_SIGNIN_DAY_KEY, day)


def keeps_for_hearing(model):
    """True when model is the Gemma that hears Hinglish: it stays in Ollama's memory while listening is English
    and Hindi, so no unload (engine switch, model change, research) may drop it."""
    return listen_language() == "en+hi" and model == DEFAULT_LOCAL_MODEL


USER_NAME_KEY = "user_name"
USER_NAME_MAX = 40
NAME_REFUSAL = ("A name can use letters, spaces, apostrophes, hyphens and full stops only, "
                "and at most 40 characters.")


def _clean_name(name):
    """Trims and collapses the spaces. Raises ValueError (a plain sentence) for anything but letters and combining
    marks (any script, so Hindi works), spaces, apostrophes, hyphens and full stops, up to 40 characters. "" is fine."""
    if not isinstance(name, str):
        raise ValueError("Type your name.")
    cleaned = " ".join(name.split())
    if len(cleaned) > USER_NAME_MAX or any(
            not (unicodedata.category(ch)[0] in "LM" or ch in " '-.") for ch in cleaned):
        raise ValueError(NAME_REFUSAL)
    return cleaned


def user_name():
    """The name Friday calls you, saved with save_user_name. "" when unset or when the saved value is not a valid name."""
    value = _read_preferences().get(USER_NAME_KEY)
    if not isinstance(value, str):
        return ""
    try:
        return _clean_name(value)
    except ValueError:
        return ""


def save_user_name(name):
    """Saves the name ("" clears it, so the Windows first name is used). Raises ValueError and saves nothing for a
    refused name. Returns the saved value."""
    cleaned = _clean_name(name)
    _save_preference(USER_NAME_KEY, cleaned)
    return cleaned


def _windows_full_name_raw():
    """The Windows account's full (display) name, or "". Looked up with secur32 (GetUserNameEx, NameDisplay), then
    netapi32 (NetUserGetInfo level 10) for the same account. Never the login name. Tests fake this function."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    secur32 = ctypes.WinDLL("secur32")
    secur32.GetUserNameExW.argtypes = [ctypes.c_int, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    secur32.GetUserNameExW.restype = wintypes.BOOLEAN
    size = wintypes.DWORD(0)
    secur32.GetUserNameExW(3, None, ctypes.byref(size))      # NameDisplay: first call only sizes the buffer
    if size.value:
        buffer = ctypes.create_unicode_buffer(size.value)
        if secur32.GetUserNameExW(3, buffer, ctypes.byref(size)) and buffer.value:
            return buffer.value

    class _UserInfo10(ctypes.Structure):
        _fields_ = [("usri10_name", wintypes.LPWSTR), ("usri10_comment", wintypes.LPWSTR),
                    ("usri10_usr_comment", wintypes.LPWSTR), ("usri10_full_name", wintypes.LPWSTR)]

    netapi32 = ctypes.WinDLL("netapi32")
    netapi32.NetUserGetInfo.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.POINTER(ctypes.c_void_p)]
    netapi32.NetUserGetInfo.restype = wintypes.DWORD
    netapi32.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    netapi32.NetApiBufferFree.restype = wintypes.DWORD
    login = os.environ.get("USERNAME", "")
    pointer = ctypes.c_void_p()
    if login and netapi32.NetUserGetInfo(None, login, 10, ctypes.byref(pointer)) == 0 and pointer.value:
        try:
            info = ctypes.cast(pointer, ctypes.POINTER(_UserInfo10)).contents
            return info.usri10_full_name or ""
        finally:
            netapi32.NetApiBufferFree(pointer)
    return ""


def windows_first_name():
    """The first name on the Windows account: the first word of the full name ("Last, First" gives First). "" when
    there is none, on a non-Windows system, or on any error. Never the login name."""
    try:
        full = _windows_full_name_raw() or ""
        if "," in full:
            full = full.split(",", 1)[1]
        words = full.split()
        return _clean_name(words[0]) if words else ""
    except Exception:
        return ""


def call_name():
    """What Friday calls you: the saved name, else the Windows first name, else ""."""
    return user_name() or windows_first_name()


# Browsing learning (private): what Friday learns from Chrome's history, read by the local model only. Off until
# turned on. since is the time it was turned on: older visits are never read.
BROWSING_KEY = "browsing"
BROWSING_MODES = ("ask", "auto")             # ask: ask before saying it; auto: say it as a guess
BROWSING_CHANGES = ("on", "chrome_profile", "chrome_profiles", "mode", "paused", "skip_sites")
DEFAULT_BROWSING = {"on": False, "chrome_profile": "", "chrome_profiles": [], "mode": "ask", "paused": False,
                    "skip_sites": [], "since": 0.0}


def _host(text):
    """The host name of a site as typed: no scheme, path, query or "www.", lower case. "" when nothing is left."""
    host = str(text).strip().lower()
    if "://" in host:
        host = host.split("://", 1)[1]
    host = re.split(r"[/?#]", host, maxsplit=1)[0].strip()
    return host[4:] if host.startswith("www.") else host


def _clean_sites(values):
    sites = []
    for value in values:
        host = _host(value)
        if host and host not in sites:
            sites.append(host)
    return sites


def browsing():
    """The saved browsing settings. A value of the wrong type falls back to its default."""
    saved = _read_preferences().get(BROWSING_KEY)
    if not isinstance(saved, dict):
        saved = {}
    raw_profile = saved.get("chrome_profile")
    profile = raw_profile if isinstance(raw_profile, str) and (
        raw_profile == "" or browsing_history.valid_profile_id(raw_profile)) else ""
    raw_profiles = saved.get("chrome_profiles")
    if isinstance(raw_profiles, list):
        profiles_list = []
        for item in raw_profiles:
            if isinstance(item, str) and browsing_history.valid_profile_id(item) and item not in profiles_list:
                profiles_list.append(item)
    else:
        profiles_list = [profile] if profile else []
    if not profile and profiles_list:
        profile = profiles_list[0]
    skip = saved.get("skip_sites")
    since = saved.get("since")
    return {
        "on": saved.get("on") is True,
        "chrome_profile": profile,
        "chrome_profiles": profiles_list,
        "mode": saved.get("mode") if saved.get("mode") in BROWSING_MODES else DEFAULT_BROWSING["mode"],
        "paused": saved.get("paused") is True,
        "skip_sites": list(skip) if isinstance(skip, list) and all(isinstance(s, str) for s in skip) else [],
        "since": float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else 0.0,
    }


def save_browsing(now=None, **changes):
    """Change some browsing settings and save them. Unknown keys and bad values raise ValueError. Turning it on sets
    since to now. Returns the saved settings."""
    unknown = set(changes) - set(BROWSING_CHANGES)
    if unknown:
        raise ValueError("Unknown browsing setting: " + ", ".join(sorted(unknown)) + ".")
    current = browsing()
    new = dict(current)
    for key, value in changes.items():
        if key in ("on", "paused"):
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be True or False.")
            new[key] = value
        elif key == "chrome_profile":
            if not (value == "" or (isinstance(value, str) and browsing_history.valid_profile_id(value))):
                raise ValueError("Pick a browser profile: Default or Profile <number>.")
            new[key] = value
            if "chrome_profiles" not in changes:
                new["chrome_profiles"] = [value] if value else []
        elif key == "chrome_profiles":
            if not (isinstance(value, list) and all(
                    isinstance(item, str) and browsing_history.valid_profile_id(item) for item in value)):
                raise ValueError("chrome_profiles must be a list of valid browser profiles.")
            cleaned = list(dict.fromkeys(value))
            new["chrome_profiles"] = cleaned
            new["chrome_profile"] = cleaned[0] if cleaned else ""
        elif key == "mode":
            if value not in BROWSING_MODES:
                raise ValueError("Pick one of: " + ", ".join(BROWSING_MODES) + ".")
            new[key] = value
        else:
            if not (isinstance(value, list) and all(isinstance(s, str) for s in value)):
                raise ValueError("skip_sites must be a list of site names.")
            new[key] = _clean_sites(value)
    if new["on"] and not current["on"]:
        new["since"] = time.time() if now is None else float(now)
    _save_preference(BROWSING_KEY, new)
    return new
