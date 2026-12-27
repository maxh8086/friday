"""
The Local engine: the conversation runs on a model in Ollama on this computer (no Claude call, no cloud call).
Also the names shown on each reply, and the list of chat models offered in the HUD.

Speech is still Whisper and Kokoro. If Ollama or the model fails, LocalError says so; nothing falls
back to a cloud model.
"""

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import settings
import websearch

OLLAMA = "http://127.0.0.1:11434"
HERE = Path(__file__).parent
HISTORY_FILE = HERE / "data" / "local_history.json"   # tests point this at a temporary folder
TURNS = 20                                            # the last 20 exchanges are kept
NUM_CTX = 16384
KEEP_ALIVE = "10m"
TIMEOUT_SECONDS = 180
WEB_ROUNDS = websearch.ROUNDS                         # searches per question
MAX_CALLS = WEB_ROUNDS + 3                            # model calls per question, so a loop always ends
WEB_TOOL = {"type": "function", "function": {
    "name": "web_search", "description": "Search the web and read the top pages.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "short keywords"}},
                   "required": ["query"]}}}


class LocalError(Exception):
    """The message is safe to say aloud."""


TOOL_MARKUP = re.compile(r"<\|tool_call>.*?<tool_call\|>|<\|?/?tool_call\|?>|<\|[^<>]*?\|>", re.DOTALL)


def strip_tool_markup(text):
    """Remove tool-call text a model writes into its reply instead of calling the tool."""
    return TOOL_MARKUP.sub("", text or "").strip()


def strip_wake_name(text, name):
    """Remove a leading 'Friday:' (the wake name and a colon) that a model sometimes puts at the start of a reply."""
    if not name:
        return text
    return re.sub(r"^\s*" + re.escape(name) + r"\s*:\s*", "", text or "", count=1, flags=re.IGNORECASE)


@dataclass
class Web:
    """What the chat may do for a question: mode 'ask' (wait for a yes) or 'auto'; search(query) returns
    (text for the model, URLs read) and may raise; announce() runs once, before the first search."""
    mode: str
    search: object
    announce: object = None


@dataclass
class Pending:
    """One question in progress. Kept while the permission question is open; nothing is saved until it ends."""
    text: str
    model: str
    messages: list
    name: str = ""                # the wake name, stripped from a leading "Name:" in the reply
    message: dict = None          # the model's search request, held until yes
    query: str = ""
    sources: list = field(default_factory=list)
    searches: int = 0
    rounds: int = 0
    failed: bool = False
    approved: bool = False
    declined: bool = False
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass
class Turn:
    """The result of one model turn: the reply, or (reply None) a pending permission question."""
    reply: str = None
    pending: Pending = None
    sources: list = field(default_factory=list)
    searches: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


def request(path, body=None, timeout=10):
    """GET when there is no body, otherwise POST JSON to Ollama. Errors become LocalError."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OLLAMA + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as error:
        model = (body or {}).get("model", "")
        if error.code == 404 and model:
            raise LocalError(f"The model {model} isn't installed. Run: ollama pull {model}") from None
        raise LocalError("Ollama returned an error.") from None
    except (urllib.error.URLError, OSError):
        raise LocalError("Ollama isn't running. Start Ollama and try again.") from None


def is_cloud(name):
    """Ollama cloud models ('gpt-oss:120b-cloud') run on Ollama's servers, not this computer."""
    return name.lower().rsplit(":", 1)[-1].endswith("cloud")


def usable_models(names, capabilities, remote=()):
    """Only local models that can chat: their capabilities include 'completion', embedding models are
    skipped, and cloud models (a '-cloud' tag, or Ollama reports a remote host) are left out."""
    return [name for name in names
            if "completion" in (capabilities.get(name) or [])
            and not is_cloud(name) and name not in remote]


def list_models():
    """The chat models Ollama has installed, on this computer only."""
    tags = request("/api/tags")
    names = [m.get("name", "") for m in tags.get("models", []) if m.get("name")]
    shows = {name: request("/api/show", {"model": name}) for name in names}
    capabilities = {name: show.get("capabilities") or [] for name, show in shows.items()}
    remote = {name for name, show in shows.items() if show.get("remote_host") or show.get("remote_model")}
    return usable_models(names, capabilities, remote=remote)


def status():
    """Ollama's state for the HUD: whether it runs, and its chat models. Never raises."""
    try:
        return {"running": True, "models": list_models(), "message": ""}
    except LocalError as error:
        return {"running": False, "models": [], "message": str(error)}


def friendly_name(model):
    """'hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M' -> 'Gemma 4 E4B (local)'."""
    base = model.split("/")[-1].split(":")[0]
    base = re.sub(r"-GGUF$", "", base)
    base = re.sub(r"-it\b", "", base)
    words = base.replace("-", " ").strip()
    return (words[:1].upper() + words[1:] + " (local)") if words else model


def route_label(route, model=""):
    """The name shown next to each reply: which engine and model actually answered."""
    if route == "instant":
        return "instant"
    if route == "claude":
        return "Claude " + model.capitalize()
    if route == "local":
        return friendly_name(model)
    if route == "research":
        return "research: " + " + ".join(friendly_name(m).replace(" (local)", "") for m in model.split("|"))
    return model


class LocalChat:
    def __init__(self):
        self.history = self._load()
        self.loaded_model = None

    def _load(self):
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save(self):
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(self.history, ensure_ascii=False), encoding="utf-8")

    def _unload(self, model):
        try:
            request("/api/generate", {"model": model, "keep_alive": 0}, timeout=30)
        except LocalError:
            pass

    def new_conversation(self):
        self.history = []
        self._save()

    def switch_to(self, model):
        """Unload the model in memory when the choice moves to another one."""
        if self.loaded_model and self.loaded_model != model:
            self._unload(self.loaded_model)
            self.loaded_model = None

    def ask(self, text, system_prompt, model, context=""):
        """Return (reply, tokens_in, tokens_out). Raises LocalError with a message to say aloud. No web search."""
        turn = self.turn(text, system_prompt, model, context)
        return turn.reply, turn.tokens_in, turn.tokens_out

    def turn(self, text, system_prompt, model, context="", web=None, name=""):
        """One question. With web (a Web), the model may call web_search. In "ask" mode the first call stops
        here as a Turn with a pending question; nothing is searched until resume(..., approved=True).
        name: the wake name, removed from a leading 'Name:' in the reply."""
        self.switch_to(model)
        system = system_prompt + (f"\n\nWhere things stand: {context}" if context else "")
        messages = [{"role": "system", "content": system}] + self.history + [{"role": "user", "content": text}]
        return self._advance(Pending(text=text, model=model, messages=messages, name=name), web)

    def resume(self, pending, approved, web):
        """The answer to the permission question: yes runs the waiting search, no answers without search."""
        if approved:
            pending.approved = True
            return self._search(pending, web, pending.message, pending.query)
        pending.declined = True
        pending.messages += [pending.message, {"role": "tool", "tool_name": "web_search",
                                               "content": "The user did not allow a web search. "
                                                          "Answer from your own knowledge, without searching."}]
        return self._advance(pending, web)

    def _advance(self, state, web):
        for _ in range(MAX_CALLS):
            tools = None if (web is None or state.declined or state.failed or state.rounds >= WEB_ROUNDS) else [WEB_TOOL]
            if tools is None and state.messages and state.messages[0].get("role") == "system":
                # no search for this answer: the model must not be told it can search
                state.messages[0] = {"role": "system", "content": state.messages[0]["content"].replace(
                    websearch.TOOL_RULES, websearch.NO_TOOLS_NOTE)}
            body = {"model": state.model, "messages": state.messages, "stream": False, "think": False,
                    "keep_alive": KEEP_ALIVE, "options": {"num_ctx": NUM_CTX, "num_predict": -1}}
            if tools:
                body["tools"] = tools
            reply = request("/api/chat", body, timeout=TIMEOUT_SECONDS)
            self.loaded_model = state.model
            state.tokens_in += int(reply.get("prompt_eval_count") or 0)
            state.tokens_out += int(reply.get("eval_count") or 0)
            message = reply.get("message") or {}
            calls = message.get("tool_calls") or []
            if not calls or tools is None:
                return self._finish(state, message.get("content") or "")
            function = calls[0].get("function") or {}
            if function.get("name") != "web_search":
                state.messages += [message, {"role": "tool", "tool_name": str(function.get("name", "")),
                                             "content": "Only web_search is available."}]
                continue
            query = str((function.get("arguments") or {}).get("query", ""))[:200]
            if web.mode == "ask" and not state.approved:
                state.message, state.query = message, query
                return Turn(reply=None, pending=state, sources=list(state.sources), searches=state.searches,
                            tokens_in=state.tokens_in, tokens_out=state.tokens_out)
            return self._search(state, web, message, query)
        raise LocalError("The local model gave no answer. Try again.")

    def _search(self, state, web, message, query):
        state.messages.append(message)
        if state.rounds == 0 and web.announce:
            web.announce()                        # "Checking the web." once per question
        state.rounds += 1
        try:
            text, urls = web.search(query)
        except Exception:                         # offline, blocked, ddgs missing: answer from own knowledge
            state.failed = True
            text = "The web search failed. Answer from your own knowledge."
        else:
            state.searches += 1
            state.sources += [url for url in urls if url not in state.sources]
        state.messages.append({"role": "tool", "tool_name": "web_search", "content": text})
        return self._advance(state, web)

    def _finish(self, state, content):
        raw = (content or "").strip()
        if not raw:
            raise LocalError("The local model gave no answer. Try again.")
        content = strip_wake_name(strip_tool_markup(raw), state.name).strip()
        if not content:                           # only tool-call text: nothing to say but this
            content = websearch.CANT_ANSWER
        if state.failed:
            content = websearch.FAILED + " " + content
        self.history += [{"role": "user", "content": state.text}, {"role": "assistant", "content": content}]
        self.history = self.history[-2 * TURNS:]
        self._save()
        return Turn(reply=content, pending=None, sources=list(state.sources), searches=state.searches,
                    tokens_in=state.tokens_in, tokens_out=state.tokens_out)


def supports_tools(model):
    """True when Ollama says the model can call tools. False when Ollama cannot be asked."""
    try:
        return "tools" in (request("/api/show", {"model": model}).get("capabilities") or [])
    except LocalError:
        return False
