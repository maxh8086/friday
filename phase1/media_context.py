"""
Detects whether the user is currently watching media (YouTube/video) or in a meeting (Teams/Zoom/Meet)
on Windows, using local APIs only.

Returns one of: "meeting", "media", or "none".
Both `winsdk` and `pycaw` are optional; if neither is installed or an API call fails, this safely returns "none".
Nothing here logs window titles or media titles unless debug logging is enabled.
"""

import asyncio
import logging
import threading
import time

log = logging.getLogger("friday")

MEETING_PROCESSES = (
    "teams.exe",
    "ms-teams.exe",
    "zoom.exe",
    "webex.exe",
    "ciscomee",
    "skype.exe",
    "slack.exe",
)

MEETING_TITLE_MARKS = (
    "google meet",
    "meet -",
    "microsoft teams",
    "zoom meeting",
    "zoom workplace",
    "webex",
    "huddle",
)

MEDIA_PROCESSES = (
    "vlc.exe",
    "mpv.exe",
    "wmplayer.exe",
    "netflix",
    "spotify.exe",
)

# Cache results briefly so wake-word / listener loops can poll cheaply without spawning COM/WinRT calls every block.
DEFAULT_CACHE_SECONDS = 2.0


def _check_media_session_sync():
    """Returns (is_playing, app_id, title) from Windows GlobalSystemMediaTransportControlsSessionManager."""
    try:
        from winsdk.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
        )
    except Exception:
        return False, "", ""

    async def _query():
        manager = await MediaManager.request_async()
        session = manager.get_current_session()
        if session is None:
            return False, "", ""
        playback = session.get_playback_info()
        if playback is None or playback.playback_status != PlaybackStatus.PLAYING:
            return False, "", ""
        app_id = (session.source_app_user_model_id or "").lower()
        title = ""
        try:
            props = await session.try_get_media_properties_async()
            if props and props.title:
                title = props.title.lower()
        except Exception:
            pass
        return True, app_id, title

    try:
        return asyncio.run(_query())
    except RuntimeError:
        # Already inside an event loop: run in a one-off thread.
        result = [False, "", ""]

        def _runner():
            try:
                result[0], result[1], result[2] = asyncio.run(_query())
            except Exception:
                pass

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join(timeout=1.5)
        return tuple(result)
    except Exception:
        return False, "", ""


def _check_audio_sessions():
    """Returns a set of lowercase process names that currently have an active Windows audio session."""
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception:
        return set()

    active = set()
    try:
        sessions = AudioUtilities.GetAllSessions()
        for session in sessions:
            try:
                # State == 1 corresponds to AudioSessionStateActive.
                if session.State != 1:
                    continue
                proc = session.Process
                if proc is not None:
                    name = (proc.name() or "").lower()
                    if name:
                        active.add(name)
            except Exception:
                continue
    except Exception:
        return set()
    return active


class MediaContext:
    def __init__(self, cache_seconds=DEFAULT_CACHE_SECONDS, clock=time.monotonic):
        self._cache_seconds = cache_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._last_check = 0.0
        self._last_state = "none"

    def current(self):
        """Returns 'meeting', 'media', or 'none' (cached for cache_seconds)."""
        with self._lock:
            now = self._clock()
            if self._last_check > 0.0 and now - self._last_check < self._cache_seconds:
                return self._last_state
        state = self._detect()
        with self._lock:
            self._last_state = state
            self._last_check = self._clock()
        return state

    def _detect(self):
        active_procs = _check_audio_sessions()
        if any(proc.startswith(MEETING_PROCESSES) for proc in active_procs):
            log.debug("media_context: meeting (active audio process)")
            return "meeting"

        is_playing, app_id, title = _check_media_session_sync()
        if is_playing:
            if any(mark in title for mark in MEETING_TITLE_MARKS) or any(
                proc in app_id for proc in MEETING_PROCESSES
            ):
                log.debug("media_context: meeting (media session)")
                return "meeting"
            log.debug("media_context: media (media session playing)")
            return "media"

        if any(proc.startswith(MEDIA_PROCESSES) for proc in active_procs):
            log.debug("media_context: media (active audio process)")
            return "media"

        return "none"


# Module-level default instance for simple imports: `from media_context import current_context`
_default = MediaContext()


def current_context():
    """Returns 'meeting', 'media', or 'none'."""
    return _default.current()


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    print("Detected context:", current_context())