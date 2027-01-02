"""
Watches media_context.current_context() and manages a silent prompt -> record / ignore lifecycle
with auto-pause, auto-resume, and auto-stop.
"""

import logging
import threading
import time

from media_context import current_context

log = logging.getLogger("friday")

POLL_SECONDS = 1.5
PAUSE_DEBOUNCE_SECONDS = 2.0        # ignore momentary blips when seeking/buffering
MEDIA_AUTO_STOP_SECONDS = 300.0     # 5 min paused -> finalize video notes
MEETING_AUTO_STOP_SECONDS = 45.0    # 45 s after meeting ends -> finalize meeting notes
IGNORE_RESET_SECONDS = 15.0         # silence required before prompting again after Ignore


class NoteTrigger:
    """
    States:
      - "idle": waiting for a meeting or video to start
      - "prompting": popup is visible, waiting for user choice
      - "ignored": user clicked Ignore; Friday stays silent until session ends
      - "recording": silently capturing and transcribing
      - "paused": playback paused; will resume into the same session or auto-stop on timeout
    """

    def __init__(
        self,
        on_prompt,       # on_prompt(kind: "meeting" | "media") -> None  (show popup with Take Notes / Ignore)
        on_start,        # on_start(kind: "meeting" | "media") -> None   (start silent recorder)
        on_pause,        # on_pause() -> None
        on_resume,       # on_resume() -> None
        on_stop,         # on_stop() -> None                             (finalize transcript)
        on_silent,       # on_silent(enabled: bool) -> None              (mute Friday voice/wake replies)
        context_fn=current_context,
        clock=time.monotonic,
    ):
        self._on_prompt = on_prompt
        self._on_start = on_start
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._on_stop = on_stop
        self._on_silent = on_silent
        self._context_fn = context_fn
        self._clock = clock

        self._lock = threading.Lock()
        self._state = "idle"
        self._kind = None              # "meeting" or "media"
        self._lost_at = None           # clock time when context last dropped to "none"
        self._running = False
        self._thread = None

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._running = False

    def state(self):
        with self._lock:
            return self._state

    def accept_take_notes(self):
        """Called by the UI when the user clicks 'Take Notes'."""
        with self._lock:
            if self._state != "prompting":
                return
            kind = self._kind or "meeting"
            self._state = "recording"
            self._lost_at = None
        self._safe(self._on_silent, True)
        self._safe(self._on_start, kind)
        log.info("note_trigger: take notes accepted (%s)", kind)

    def reject_ignore(self):
        """Called by the UI when the user clicks 'Ignore'."""
        with self._lock:
            if self._state != "prompting":
                return
            self._state = "ignored"
            self._lost_at = None
        self._safe(self._on_silent, True)
        log.info("note_trigger: ignored (%s); Friday stays silent", self._kind)

    def manual_stop(self):
        """Called if the user stops note-taking manually."""
        with self._lock:
            was_active = self._state in ("recording", "paused")
            self._state = "idle"
            self._kind = None
            self._lost_at = None
        if was_active:
            self._safe(self._on_stop)
        self._safe(self._on_silent, False)

    def _loop(self):
        while True:
            with self._lock:
                if not self._running:
                    return
            try:
                self._tick(self._context_fn(), self._clock())
            except Exception as error:
                log.debug("note_trigger: tick failed (%s)", type(error).__name__)
            time.sleep(POLL_SECONDS)

    def _tick(self, ctx, now):
        actions = []
        with self._lock:
            if self._state == "idle":
                if ctx in ("meeting", "media"):
                    self._state = "prompting"
                    self._kind = ctx
                    self._lost_at = None
                    actions.append((self._on_prompt, (ctx,)))

            elif self._state == "prompting":
                if ctx == "none":
                    if self._lost_at is None:
                        self._lost_at = now
                    elif now - self._lost_at >= IGNORE_RESET_SECONDS:
                        self._state = "idle"
                        self._kind = None
                        self._lost_at = None
                else:
                    self._lost_at = None
                    self._kind = ctx

            elif self._state == "ignored":
                if ctx == "none":
                    if self._lost_at is None:
                        self._lost_at = now
                    elif now - self._lost_at >= IGNORE_RESET_SECONDS:
                        self._state = "idle"
                        self._kind = None
                        self._lost_at = None
                        actions.append((self._on_silent, (False,)))
                else:
                    self._lost_at = None

            elif self._state == "recording":
                if ctx == "none":
                    if self._lost_at is None:
                        self._lost_at = now
                    elif now - self._lost_at >= PAUSE_DEBOUNCE_SECONDS:
                        self._state = "paused"
                        actions.append((self._on_pause, ()))
                else:
                    self._lost_at = None

            elif self._state == "paused":
                if ctx in ("meeting", "media"):
                    self._state = "recording"
                    self._lost_at = None
                    actions.append((self._on_resume, ()))
                else:
                    timeout = (
                        MEETING_AUTO_STOP_SECONDS
                        if self._kind == "meeting"
                        else MEDIA_AUTO_STOP_SECONDS
                    )
                    if self._lost_at is not None and now - self._lost_at >= timeout:
                        self._state = "idle"
                        self._kind = None
                        self._lost_at = None
                        actions.append((self._on_stop, ()))
                        actions.append((self._on_silent, (False,)))

        for fn, args in actions:
            self._safe(fn, *args)

    @staticmethod
    def _safe(fn, *args):
        if fn is None:
            return
        try:
            fn(*args)
        except Exception as error:
            log.debug("note_trigger: callback error (%s)", type(error).__name__)