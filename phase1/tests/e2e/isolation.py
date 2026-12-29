"""
Points every data folder of Friday at a temporary folder, so the e2e tools never write to phase1\\data
and never read the user's saved preferences. Used by the command-line tools and the e2e test.
"""

import os
from pathlib import Path

import brain
import calendar_state
import chatgpt
import conversations
import google_auth
import kb_embed
import kb_store
import local_chat
import memory
import settings
import talk
import usage_log


def isolate(tmp: Path) -> Path:
    tmp = Path(tmp)
    settings.PREFERENCES_FILE = tmp / "preferences.json"
    settings.PREFERENCES_FILE.write_text('{"profile": "personal"}', encoding="utf-8")   # the e2e tools run as a personal computer
    usage_log.DIR = tmp / "usage"
    conversations.DIR = tmp / "conversations"
    memory.use_vault(tmp / "vault")
    kb_store.PATH = tmp / "memory" / "memory.db"
    os.environ["FRIDAY_EMBED_MODEL"] = str(tmp / "no-model" / kb_embed.MODEL_NAME)   # no embedding model
    kb_embed.ensure_started = lambda: None          # never starts a llama-server
    kb_embed.ready = lambda: False                  # never calls port 11435
    local_chat.HISTORY_FILE = tmp / "local_history.json"
    talk.SESSION_DIR = tmp / "session"
    brain.DEFAULT_SESSION_FILE = tmp / "claude_session.json"
    chatgpt.HOME = tmp / "chatgpt_home"
    chatgpt.WORK = tmp / "chatgpt_work"
    google_auth.CLIENT_JSON = tmp / "google" / "google_client.json"
    google_auth.CLIENT_FILE = tmp / "google" / "google_client.bin"
    google_auth.TOKEN_FILE = tmp / "google" / "google_token.bin"
    calendar_state.STATE = tmp / "reminders" / "reminders_sync.json"
    import mail_actions     # the mail action list and the daily summary's state stay in the temporary folder
    import daily
    mail_actions.LOG_FILE = tmp / "google" / "google_actions.bin"
    daily.STATE_FILE = tmp / "daily.json"
    return tmp
