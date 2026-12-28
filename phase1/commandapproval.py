"""
The owner's approval of shell commands that background tasks want to run.

A background task asks through brain.py's hook, which waits for the answer on Friday's Claude loop, so the
server's event loop is never blocked. One question is open at a time; others wait in a queue. The question
shows the task's name and the WHOLE command on the HUD, says COMMAND_LINE, and waits APPROVAL_SECONDS.

Only the HUD's Yes or No button, or a typed "yes" or "no" typed while that card is on screen (the HUD sends the
card's id with the text, and only when no search question is open), answers it (typed_answer). A spoken yes does
nothing. No answer in time, no HUD connected, the HUD disconnecting, a cancelled wait, or a full queue denies it.
A yes covers that one call only.

This object owns the deadline: the hook's wait is sized from MAX_WAIT_SECONDS, which covers the whole queue.
"""

import collections
import concurrent.futures
import threading

APPROVAL_SECONDS = 120.0
MAX_QUEUE = 8                                   # questions waiting behind the open one; more are denied at once
MAX_WAIT_SECONDS = APPROVAL_SECONDS * (MAX_QUEUE + 1)   # the longest a hook may wait: the queue ahead, then its own question
COMMAND_LINE = "A background task wants to run a command. Check the screen."


class CommandApprovals:
    def __init__(self, connected, send, speak=None, seconds=APPROVAL_SECONDS):
        self.connected = connected      # () -> bool: a HUD is connected now
        self.send = send                # (message dict) -> None: thread-safe, does not wait
        self.speak = speak              # (text) -> None: says COMMAND_LINE, may be None
        self.seconds = seconds
        self._lock = threading.Lock()
        self._queue = collections.deque()
        self._open = None               # the question on the screen: {"id", "task", "command", "future", "timer"}
        self._counter = 0

    def request(self, task, command):
        """Ask the owner about one command. Returns a concurrent.futures.Future that becomes True (run it) or
        False (deny it). Never blocks."""
        future = concurrent.futures.Future()
        if not self.connected():
            future.set_result(False)
            return future
        with self._lock:
            if len(self._queue) >= MAX_QUEUE:
                full = True
                shown = None
            else:
                full = False
                self._counter += 1
                item = {"id": f"cmd{self._counter}", "task": str(task), "command": str(command), "future": future}
                self._queue.append(item)
                shown = self._start_next_locked() if self._open is None else None
        if full:
            future.set_result(False)
            return future
        future.add_done_callback(lambda done, item_id=item["id"]: self._on_done(item_id, done))
        self._show(shown)
        return future

    def answer(self, item_id, yes):
        """The HUD's button. True when the open question was answered, False for an old or unknown id."""
        return self._finish(item_id, bool(yes))

    def typed_answer(self, text, command_id):
        """A typed "yes" or "no" that answers the open command question, when command_id is that question's id
        (the card the typing client was shown). True when it was used (so it is not sent on as a request);
        anything else gives False."""
        word = (text or "").strip().lower()
        if word not in ("yes", "no") or not command_id:
            return False
        with self._lock:
            current = self._open
        if current is None or current["id"] != command_id:
            return False
        return self._finish(command_id, word == "yes")

    def is_open(self):
        """True while a command question is on the screen."""
        with self._lock:
            return self._open is not None

    def current_message(self):
        """The command_question message for the open question, or None. Sent to each new HUD client."""
        with self._lock:
            item = self._open
        return None if item is None else self._message(item)

    def deny_all(self):
        """The HUD went away: every open and queued question is denied."""
        with self._lock:
            items = ([self._open] if self._open is not None else []) + list(self._queue)
            if self._open is not None:
                self._open["timer"].cancel()
            self._queue.clear()
            self._open = None
        for item in items:
            _resolve(item["future"], False)
            self.send({"type": "command_question_end", "id": item["id"]})

    # -- internals ------------------------------------------------------------
    def _start_next_locked(self):
        """Caller holds the lock. Opens the next queued question and returns it, or None."""
        while self._queue:
            item = self._queue.popleft()
            if item["future"].done():
                continue
            timer = threading.Timer(self.seconds, self._expire, args=(item["id"],))
            timer.daemon = True
            item["timer"] = timer
            self._open = item
            timer.start()
            return item
        self._open = None
        return None

    def _message(self, item):
        return {"type": "command_question", "id": item["id"], "task": item["task"],
                "command": item["command"], "seconds": int(self.seconds)}

    def _show(self, item):
        if item is None:
            return
        self.send(self._message(item))
        if self.speak is not None:
            self.speak(COMMAND_LINE)

    def _on_done(self, item_id, future):
        """Runs when a question's future ends. Only a cancelled wait (the hook timed out or was torn down) needs
        work: an open question is closed on the HUD and the next one is shown; a queued one is dropped."""
        if not future.cancelled():
            return
        if self._finish(item_id, False):
            return
        with self._lock:
            self._queue = collections.deque(item for item in self._queue if item["id"] != item_id)

    def _finish(self, item_id, yes):
        with self._lock:
            current = self._open
            if current is None or current["id"] != item_id:
                return False
            current["timer"].cancel()
            self._open = None
            following = self._start_next_locked()
        _resolve(current["future"], yes)
        self.send({"type": "command_question_end", "id": item_id})
        self._show(following)
        return True

    def _expire(self, item_id):
        self._finish(item_id, False)


def _resolve(future, yes):
    try:
        future.set_result(yes)
    except concurrent.futures.InvalidStateError:
        pass                            # already answered, or cancelled by the waiting hook
