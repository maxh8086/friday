"""
Personal or work computer (v0.2.42): the choice is saved once; on a work computer, or before a choice, Claude and
Google are off, and everything else stays on. Covers settings.py, brain.py, google_auth.py, server.py, talk.py, the
HUD page (hud\\index.html), setup.ps1 and the version. No network, no Claude, no Google: every Claude and Google call
is a fake that fails the test if it is reached.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_profile.py
"""

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain           # noqa: E402
import chatgpt        # noqa: E402
import chatgpt_lockcheck   # noqa: E402
import conversations   # noqa: E402
import kb_store        # noqa: E402
import google_auth     # noqa: E402
import mail_first_look   # noqa: E402
import server          # noqa: E402
import settings        # noqa: E402
import talk            # noqa: E402
import turnlog         # noqa: E402
import usage_log       # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402

PHASE1 = Path(__file__).parent.parent
HUD = PHASE1 / "hud" / "index.html"
REAL_MAKE_CLIENT = chatgpt.make_client   # captured before conftest replaces it
REAL_REQUEST = google_auth.request          # captured at import, before conftest replaces it per test
OFF_PROFILES = ["work", ""]                 # a work computer, and one that is not chosen yet


def off(profile, what):
    """The off sentence for a profile: work, or not chosen yet."""
    if profile == "work":
        return f"{what} is off on this work computer."
    return f"{what} is off until you choose Personal or Work in Friday's window."
GOOGLE_CLIENT = {"installed": {"client_id": "made-up-client.apps.example", "client_secret": "made-up-secret"}}


def use_profile(name, **extra):
    """Writes the saved profile ("" means not chosen) and any other preferences, into this test's preferences file."""
    data = dict(extra)
    if name:
        data["profile"] = name
    settings.PREFERENCES_FILE.write_text(json.dumps(data), encoding="utf-8")


def files_in(folder):
    return [p for p in Path(folder).rglob("*") if p.is_file()] if Path(folder).exists() else []


def friday_lines(state):
    return [m["text"] for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"]


def ask(state, text):
    run(state, lambda: asyncio.wait_for(state.j.handle(text, source="typed"), TIMEOUT))


def refuse(*args, **kwargs):
    raise AssertionError("a Claude or Google call was reached")


# ---------------------------------------------------------------------------
# settings.py
# ---------------------------------------------------------------------------
def test_profile_values_and_unknown_is_unset():
    use_profile("")
    assert settings.profile() == ""
    assert not settings.is_personal()
    use_profile("bogus")
    assert settings.profile() == ""
    use_profile("work")
    assert settings.profile() == "work"
    assert not settings.is_personal()
    use_profile("personal")
    assert settings.profile() == "personal"
    assert settings.is_personal()


def test_save_profile_only_once(tmp_path):
    use_profile("")
    assert settings.save_profile("work") == "work"
    with pytest.raises(ValueError):
        settings.save_profile("personal")
    assert settings.profile() == "work"


def test_save_profile_refuses_unknown_name():
    use_profile("")
    with pytest.raises(ValueError):
        settings.save_profile("office")
    assert settings.profile() == ""


def test_off_text_says_work_or_not_chosen():
    use_profile("work")
    assert settings.off_text("Claude") == "Claude is off on this work computer."
    use_profile("")
    assert settings.off_text("Google") == ("Google is off until you choose Personal or Work in Friday's window.")


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_engines_are_local_only_when_not_personal(profile):
    use_profile(profile, engine="claude")
    assert settings.allowed_engines() == ("local",)
    assert settings.engine() == "local"
    with pytest.raises(ValueError) as refused:
        settings.save_engine("claude")
    assert str(refused.value) == off(profile, "Claude")


def test_personal_keeps_both_engines():
    use_profile("personal", engine="claude")
    assert settings.allowed_engines() == settings.ENGINES
    assert settings.engine() == "claude"
    assert settings.save_engine("claude") == "claude"


# ---------------------------------------------------------------------------
# brain.py: no client, no query, nothing stored
# ---------------------------------------------------------------------------
@pytest.fixture
def claude_brain(tmp_path):
    calls = []

    def factory(options):
        calls.append("client")
        raise AssertionError("a Claude client was made")

    async def query_fn(prompt, options=None):
        calls.append("query")
        raise AssertionError("a Claude query was run")
        yield  # pragma: no cover

    made = brain.Brain(model="haiku", system_prompt="", cwd=tmp_path, session_file=tmp_path / "session.json",
                       client_factory=factory, query_fn=query_fn)
    yield made, calls
    made.loop.call_soon_threadsafe(made.loop.stop)


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_brain_ask_is_off_and_stores_nothing(profile, claude_brain):
    use_profile(profile)
    made, calls = claude_brain
    assert made.ask("what is on my list", "") == off(profile, "Claude")
    assert calls == []
    assert files_in(conversations.DIR) == []
    assert files_in(usage_log.DIR) == []


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_brain_ask_once_is_off(profile, claude_brain):
    use_profile(profile)
    made, calls = claude_brain
    assert made.ask_once("a question") == off(profile, "Claude")
    assert calls == []
    assert files_in(usage_log.DIR) == []


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_brain_start_task_refuses(profile, claude_brain):
    use_profile(profile)
    made, calls = claude_brain
    assert made.start_task("task 1", "do it", lambda *a: calls.append("done")) is False
    assert made.running_tasks() == []
    assert calls == []


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_brain_connect_and_run_task_are_gated(profile, claude_brain):
    use_profile(profile)
    made, calls = claude_brain
    with pytest.raises(RuntimeError):
        asyncio.run_coroutine_threadsafe(made._connect(None), made.loop).result(5)
    assert made.client is None
    assert calls == []


def test_brain_works_once_personal_is_chosen(claude_brain):
    """Choosing Personal on a computer that was not chosen turns Claude on without a restart."""
    use_profile("")
    made, calls = claude_brain
    assert made.ask("hello", "") == off("", "Claude")
    use_profile("")
    settings.save_profile("personal")
    made.ask("hello", "")          # reaches the client factory now, which records it and fails
    assert calls == ["client"]


# ---------------------------------------------------------------------------
# google_auth.py: no load, no status, no request
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_client_is_not_loaded_and_file_is_kept(profile, monkeypatch):
    use_profile(profile)
    google_auth.CLIENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    google_auth.CLIENT_JSON.write_text(json.dumps(GOOGLE_CLIENT), encoding="utf-8")
    assert google_auth.load_client() is None
    assert google_auth.CLIENT_JSON.exists()
    assert not google_auth.CLIENT_FILE.exists()


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_status_is_off(profile):
    use_profile(profile)
    assert google_auth.status() == "off"


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_sign_in_refuses(profile, monkeypatch):
    use_profile(profile)
    opened, results = [], []
    google_auth.start_sign_in(lambda url: opened.append(url), lambda ok, message: results.append((ok, message)))
    assert opened == []
    assert results == [(False, off(profile, "Google"))]


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_request_refuses_before_any_connection(profile, monkeypatch):
    use_profile(profile)

    class Opener:
        def open(self, *args, **kwargs):
            raise AssertionError("a connection was opened to Google")

    monkeypatch.setattr(google_auth, "request", REAL_REQUEST)
    monkeypatch.setattr(google_auth, "_OPENER", Opener())
    with pytest.raises(google_auth.GoogleError) as refused:
        google_auth.request("GET", "https://www.googleapis.com/calendar/v3/x", {})
    assert str(refused.value) == off(profile, "Google")


# ---------------------------------------------------------------------------
# server.py: the four request kinds, sockets, start-up and status
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_ask_claude_is_refused_without_a_question(profile, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    ask(env, "ask Claude what is the capital of France")
    assert off(profile, "Claude") in friday_lines(env)
    assert env.j.asks.current() is None


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_background_task_is_refused_and_not_started(profile, env, monkeypatch):
    use_profile(profile)
    started = []
    monkeypatch.setattr(env.j.brain, "start_task", lambda *a: started.append(a) or True)
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    ask(env, "run a background task to summarise my notes")
    assert off(profile, "Claude") in friday_lines(env)
    assert started == []


@pytest.mark.parametrize("profile", OFF_PROFILES)
@pytest.mark.parametrize("words", ["what is on my calendar today", "check my mail", "daily summary"])
def test_google_request_is_answered_by_the_app(profile, words, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    monkeypatch.setattr(server.Friday, "_ask_local", refuse)
    monkeypatch.setattr(google_auth, "api", refuse)
    ask(env, words)
    assert off(profile, "Google") in friday_lines(env)
    assert not any(m.get("type") == "google_view" for m in env.sent)


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_socket_actions_are_refused(profile, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(google_auth, "api", refuse)
    monkeypatch.setattr(google_auth, "post", refuse)
    run(env, lambda: asyncio.wait_for(env.j.mail_message({"type": "google_list", "filter": "inbox"}), TIMEOUT))
    results = [m for m in env.sent if m.get("type") == "google_result"]
    assert results and results[-1]["message"] == off(profile, "Google")


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_google_connect_does_not_open_sign_in(profile, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(google_auth, "start_sign_in", refuse)
    sent = []
    monkeypatch.setattr(env.j, "send_from_thread", lambda message: sent.append(message))
    env.j.google_connect()
    assert sent and sent[-1]["state"] == "off" and sent[-1]["message"] == off(profile, "Google")


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_status_shows_claude_off_and_hello_carries_profile(profile, env):
    use_profile(profile)
    claude = next(i for i in env.j.status_items() if i["id"] == "claude")
    assert claude["state"] == "off"
    assert env.j.engine_message()["profile"] == profile
    assert env.j.engine_fields()["engine"] == "local"


def test_status_shows_claude_on_when_personal(env):
    use_profile("personal")
    claude = next(i for i in env.j.status_items() if i["id"] == "claude")
    assert claude["state"] != "off"
    assert env.j.engine_message()["profile"] == "personal"


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_start_up_without_claude_code(profile, env, monkeypatch):
    use_profile(profile)

    def no_claude():
        raise SystemExit("Can't find Claude Code.")

    monkeypatch.setattr(server.talk, "find_claude", no_claude)
    friday = server.Friday()          # must not exit
    assert friday.claude is None


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_claude_self_test_reports_off(profile, env):
    use_profile(profile)
    result = asyncio.run(env.j._test_claude())
    assert result["state"] == "off"


def test_set_profile_over_the_socket_saves_once_and_broadcasts(env):
    use_profile("")
    run(env, lambda: asyncio.wait_for(env.j.choose_profile("work"), TIMEOUT))
    assert settings.profile() == "work"
    engines = [m for m in env.sent if m.get("type") == "engine"]
    assert engines and engines[-1]["profile"] == "work"
    with pytest.raises(ValueError):
        run(env, lambda: asyncio.wait_for(env.j.choose_profile("personal"), TIMEOUT))
    assert settings.profile() == "work"


def test_choosing_personal_keeps_a_saved_claude_engine(env):
    use_profile("", engine="claude")
    assert settings.engine() == "local"
    run(env, lambda: asyncio.wait_for(env.j.choose_profile("personal"), TIMEOUT))
    assert settings.engine() == "claude"


# ---------------------------------------------------------------------------
# the HUD page and setup
# ---------------------------------------------------------------------------
def head_of(html):
    return html.split("</head>", 1)[0]


def test_hud_head_has_no_google_fonts_link():
    html = HUD.read_text(encoding="utf-8")
    head = head_of(html)
    assert "fonts.googleapis.com" not in head
    assert "fonts.gstatic.com" not in head


def test_hud_loads_google_fonts_only_when_personal():
    html = HUD.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
    script = "\n".join(scripts)
    assert "fonts.googleapis.com/css2" in script
    body = re.search(r"function loadFonts\(kind\) \{(.*?)\n\}", script, flags=re.S)
    assert body, "the Google Fonts loader must be a function"
    assert "kind !== 'personal'" in body.group(1), "the stylesheet must be added only when the profile is personal"


def test_hud_fonts_have_system_fallbacks():
    html = HUD.read_text(encoding="utf-8")
    mono = re.search(r"--mono:\s*([^;]+);", html)
    sans = re.search(r"--sans:\s*([^;]+);", html)
    assert mono and ("monospace" in mono.group(1))
    assert sans and ("sans-serif" in sans.group(1))


def test_hud_profile_panel_text_and_choices():
    html = HUD.read_text(encoding="utf-8")
    for text in ("What kind of computer is this?", "My personal computer", "A work computer",
                 "Work: Claude, ChatGPT and Google are off. The local model answers and web search stays on. "
                 "Outlook is not connected yet.",
                 "You choose this once.", "set_profile"):
        assert text in html, text


def test_setup_ps1_missing_claude_code_is_a_warning():
    text = (PHASE1 / "setup.ps1").read_text(encoding="ascii")
    assert "needed only on a personal computer" in text
    assert "Stop-Setup 'Can''t find Claude Code" not in text


def test_version_is_0_2_62():
    assert turnlog.VERSION == "0.2.69"


# ---------------------------------------------------------------------------
# ChatGPT (v0.2.42): off on a work computer or before a choice, whatever calls it
# ---------------------------------------------------------------------------
def chatgpt_refuse(*args, **kwargs):
    raise AssertionError("a ChatGPT or Codex call was reached")


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_save_engine_names_the_right_service_when_off(profile):
    use_profile(profile)
    with pytest.raises(ValueError) as refused:
        settings.save_engine("chatgpt")
    assert str(refused.value) == off(profile, "ChatGPT")
    with pytest.raises(ValueError) as refused:
        settings.save_engine("claude")
    assert str(refused.value) == off(profile, "Claude")
    assert settings.engine() == "local"


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_choose_default_chatgpt_is_refused_when_off(profile, env):
    use_profile(profile)
    with pytest.raises(ValueError) as refused:
        run(env, lambda: asyncio.wait_for(env.j.choose_default("chatgpt:"), TIMEOUT))
    assert str(refused.value) == off(profile, "ChatGPT")
    assert settings.engine() == "local"


def test_chatgpt_is_allowed_when_personal():
    use_profile("personal", engine="chatgpt")
    assert settings.engine() == "chatgpt"
    assert settings.save_engine("chatgpt") == "chatgpt"


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_make_client_raises_when_off(profile):
    use_profile(profile)
    with pytest.raises(RuntimeError) as refused:
        REAL_MAKE_CLIENT()
    assert str(refused.value) == off(profile, "ChatGPT")


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_chatgpt_module_does_nothing_when_off(profile):
    use_profile(profile)
    chat = chatgpt.ChatGPT(system_prompt="test", client_factory=chatgpt_refuse)
    assert chat.account() == ("signed_out", "")
    opened, done = [], []
    chat.sign_in(lambda url: opened.append(url), lambda ok, message: done.append((ok, message)))
    assert opened == []
    assert done == [(False, off(profile, "ChatGPT"))]
    assert chat.signing_in() is False
    assert chat.ask("hello", "") == off(profile, "ChatGPT")
    assert chat.last_reply == ""
    assert chat.probe("hello") == (off(profile, "ChatGPT"), [])
    chat.sign_out()
    assert chat._client is None


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_server_chatgpt_answers_off_without_the_engine(profile, env, monkeypatch):
    use_profile(profile)
    expected = {"type": "chatgpt", "state": "signed_out", "plan": "", "message": off(profile, "ChatGPT")}
    for name in ("account", "sign_in", "sign_out", "ask", "probe"):
        monkeypatch.setattr(env.j.chatgpt, name, chatgpt_refuse)
    assert env.j.chatgpt_status_message() == expected
    assert env.j.chatgpt_sign_in() == expected
    assert env.j.chatgpt_sign_out() == expected


def test_lockcheck_needs_a_personal_computer(capsys, monkeypatch):
    use_profile("work")
    monkeypatch.setattr(chatgpt_lockcheck.chatgpt, "make_client", chatgpt_refuse)
    assert chatgpt_lockcheck.main() == 1
    out = capsys.readouterr().out
    assert "personal computer" in out


def test_hud_chatgpt_controls_are_personal_only():
    html = HUD.read_text(encoding="utf-8")
    assert re.search(r'data-choice="chatgpt"[^>]*data-chatgpt-only[^>]*hidden', html)
    assert "[data-claude-only], [data-chatgpt-only]" in html
    assert "$('chatgpt-sign-in').disabled = !personal;" in html
    assert "Work: Claude, ChatGPT and Google are off." in html
    option = html.index('<option value="chatgpt:">')
    assert html.rfind("if (profileKind !== 'personal'", 0, option) != -1 or "const chatgpt = profileKind !== 'personal'" in html


# ---------------------------------------------------------------------------
# The mail first look (v0.2.42): off on a work computer or before a choice
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_look_at_my_mail_again_is_off_and_reads_nothing(profile, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(env.j, "start_first_look", refuse)
    monkeypatch.setattr(mail_first_look, "read", refuse)
    monkeypatch.setattr(mail_first_look, "pending", refuse)
    ask(env, "look at my mail again")
    assert any(off(profile, "Google") in str(m) for m in env.sent)
    assert not [a for a in getattr(env.j, "announcements", []) if a[0] == server.FIRST_LOOK_NAME]
    assert env.j.first_look is None


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_first_look_start_and_at_start_do_nothing(profile, env, monkeypatch):
    use_profile(profile)
    monkeypatch.setattr(mail_first_look, "read", refuse)
    monkeypatch.setattr(mail_first_look, "pending", refuse)
    assert env.j.start_first_look() is None
    assert not env.j.first_look_lock.locked()
    assert run(env, lambda: asyncio.wait_for(env.j.first_look_at_start(), TIMEOUT)) is None


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_first_look_after_connect_does_nothing(profile, env, monkeypatch):
    use_profile(profile)
    calls = []
    monkeypatch.setattr(mail_first_look, "on_connected", lambda: calls.append("on_connected") or True)
    monkeypatch.setattr(env.j, "start_first_look", lambda: calls.append("start") or None)
    env.j._after_connect()
    assert calls == []


@pytest.mark.parametrize("profile", OFF_PROFILES)
def test_first_look_hud_messages_are_refused_and_change_nothing(profile, env, monkeypatch):
    use_profile(profile)
    for name in ("read", "analyse", "picked", "fresh_mails", "choice_items", "answered", "pending", "on_connected"):
        monkeypatch.setattr(mail_first_look, name, refuse)
    monkeypatch.setattr(kb_store, "save_choices", refuse)
    monkeypatch.setattr(env.j, "start_first_look", refuse)
    held = {"id": "look1", "screen": {}, "replied": set(), "tags": {}}
    env.j.first_look = held
    for kind in server.FIRST_LOOK_MESSAGES:
        run(env, lambda: asyncio.wait_for(env.j.first_look_hud({"type": kind, "look": "look1", "ticked": []}), TIMEOUT))
    refusals = [m for m in env.sent if m.get("first_look") is True and m.get("message") == off(profile, "Google")]
    assert len(refusals) == len(server.FIRST_LOOK_MESSAGES)
    assert env.j.first_look is held and env.j.first_look_confirm is None
