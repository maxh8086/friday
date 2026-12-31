"""
The local model picks an action when no fixed phrase matches (server.py, handle).

pick(text) asks Gemma, the model llama-server already has loaded, which of four actions the user means, through one
short tool-calling request. It never loads or unloads a model, and it never sends history, memory or mail. The
reply only chooses a tool: the result is produced by the code that already runs that command, never by a model.

pick returns (tool, args): tool is one of the four names, "none" (the model answered without a usable call) or
"skipped" (too long, model not loaded or without tools, server error, timeout, or a malformed reply). It never raises.
"""

import json
from datetime import datetime

import llama
import settings

MAX_CHARS = 300                       # longer requests are not sent: they are sentences, not a short command
TIMEOUT = 3                           # seconds; the server is shared with research and hearing
MAX_TOKENS = 80
SHOW_MAIL_WHICH = ("today", "linkedin", "bank", "bills", "health", "social", "promotions")

TOOLS = [
    {"type": "function", "function": {
        "name": "show_mail",
        "description": "Show the user's own mail: today's inbox, only their LinkedIn mail, or one group of today's "
                       "mail: bank (banking, money), bills, health (medical), social (social media), promotions "
                       "(promotional mail).",
        "parameters": {"type": "object", "properties": {
            "which": {"type": "string", "enum": list(SHOW_MAIL_WHICH),
                      "description": "today, linkedin, bank, bills, health, social or promotions"}},
            "required": ["which"]}}},
    {"type": "function", "function": {
        "name": "show_calendar",
        "description": "Show the user's calendar for today.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "daily_summary",
        "description": "Give the user their daily summary: mail and calendar.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "explain_mail",
        "description": "Explain or tell what a mail the user received from one person or company says. Not for "
                       "writing, sending, replying to or deleting mail.",
        "parameters": {"type": "object", "properties": {
            "sender": {"type": "string", "description": "that name written in English letters"}},
            "required": ["sender"]}}},
    {"type": "function", "function": {
        "name": "list_reminders",
        "description": "List the user's saved reminders and timers.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_reminder",
        "description": "Set a reminder the user asked for, in other words than the fixed phrases. It is read back "
                       "and kept only after the user says yes.",
        "parameters": {"type": "object", "properties": {
            "what": {"type": "string", "description": "what to be reminded of, in the user's words"},
            "when": {"type": "string", "description": "in N minutes, in N hours, at H, today at H or tomorrow at H, "
                                                      "in simple English"}},
            "required": ["what", "when"]}}},
    {"type": "function", "function": {
        "name": "mute_microphone",
        "description": "Mute Friday's microphone. Call this only when the user clearly asks Friday herself to mute, "
                       "turn off her microphone or stop listening. Never for muting something else (a meeting, TV, "
                       "phone, speakers), never for a question about muting, and never for stop, wait or chup meaning "
                       "stop talking. After it, only the Mute button can unmute her.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "lock_private_items",
        "description": "Lock the user's private items (portfolio, holdings, private facts and private conversation) "
                       "when they ask to lock or hide them. Not for unlocking.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "new_conversation",
        "description": "Close this conversation and start a fresh one.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "learn_voice",
        "description": "Start learning the owner's voice, on a personal computer.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "test_my_voice",
        "description": "Score a few clips of the user's own voice against the saved voice print, when they ask to test their voice. Not for testing a microphone, speakers or anything else.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "test_other_voice",
        "description": "Score another person's voice against the owner's voice print, when the user asks to test this voice or someone else's.",
        "parameters": {"type": "object", "properties": {}}}},
]
TOOL_NAMES = tuple(tool["function"]["name"] for tool in TOOLS)
# offered only while a reply is paused by a pause word (pause_words.py): "carry on" then says the kept part
RESUME_TOOL = {"type": "function", "function": {
    "name": "resume_reply",
    "description": "Carry on the reply Friday was interrupted in, when the user asks her to continue, go on or say "
                   "the rest. Not for a new question.",
    "parameters": {"type": "object", "properties": {}}}}

SYSTEM = (
    "You route a voice assistant's requests. If the user asks to see their own mail or calendar, hear their "
    "daily summary, or list their reminders, call the matching tool. If the user asks what a mail from one person "
    "or company says, call explain_mail with that name in English letters. If the user asks to be reminded of "
    "something, call set_reminder. Copy \"what\" from the user's words in the same script. Write \"when\" in "
    "simple English as one of: in N minutes, in N hours, at H, today at H, tomorrow at H; add am or pm only when "
    "the user's words say which. Timers and alarms get no tool. The user may speak English, Hindi or "
    "Hinglish. For anything else, including general questions about email, calendars or reminders, requests "
    "to write, delete or change something, call no tool and reply with the word NONE. Call new_conversation only "
    "when the user asks Friday to close this conversation or start a new one. Call learn_voice only when the user "
    "asks Friday to learn their voice. Call test_my_voice only when the user asks Friday to test their own voice. "
    "Call test_other_voice only when the user asks Friday to test another person's voice.")


def pick(text, now=None, resume=False):
    """(tool, args) for a request no fixed phrase matched. resume: a reply is paused, so resume_reply is offered.
    Never raises: any failure is "skipped"."""
    try:
        return _pick(text, now, resume)
    except Exception:
        return ("skipped", {})


def _pick(text, now, resume=False):
    if not text or len(text) > MAX_CHARS:
        return ("skipped", {})
    if not model_ready():
        return ("skipped", {})
    now = now or datetime.now()
    system = f"{SYSTEM} Now it is {now:%A %d %B %Y, %H:%M}."
    body = {
        "model": settings.DEFAULT_LOCAL_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
        "tools": TOOLS + [RESUME_TOOL] if resume else TOOLS,
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    answer = llama.reply(llama.call("/v1/chat/completions", body, timeout=TIMEOUT))
    calls = answer.get("tool_calls") or []
    if not calls:
        return ("none", {})
    function = calls[0].get("function") or {}          # only the first call counts
    name = function.get("name")
    args = function.get("arguments") if isinstance(function.get("arguments"), dict) else {}
    if name == "show_mail":
        which = args.get("which")
        if which not in SHOW_MAIL_WHICH:
            return ("none", {})
        return ("show_mail", {"which": which})
    if name == "explain_mail":
        import mail_explain      # imported here: mail_explain imports mail_groups, which imports this module
        sender = mail_explain.clean_name(args.get("sender"))
        return ("explain_mail", {"sender": sender}) if sender else ("none", {})
    if name == "set_reminder":
        what, when = args.get("what"), args.get("when")     # a missing or non-string value is "", and reads as no time
        return ("set_reminder", {"what": what if isinstance(what, str) else "",
                                 "when": when if isinstance(when, str) else ""})
    if name == "resume_reply" and resume:
        return ("resume_reply", {})
    if name in TOOL_NAMES:
        return (name, {})
    return ("none", {})


def model_ready():
    """True when Gemma is loaded and can call tools. Only reads llama-server's model list. Also used by
    mail_groups.py for its one sorting call."""
    entries = llama.call("/v1/models", timeout=TIMEOUT).get("data") or []
    for entry in entries:
        if settings.DEFAULT_LOCAL_MODEL in [entry.get("id")] + list(entry.get("aliases") or []):
            loaded = (entry.get("status") or {}).get("value") == "loaded"
            return loaded and "tools" in llama.capabilities(entry)
    return False
