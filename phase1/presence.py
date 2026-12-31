"""Whether someone is at this computer: the time since the last keyboard or mouse input (GetLastInputInfo through
ctypes). Only the time is read; nothing typed or on screen. On any failure the idle time is 0, so Friday counts the
computer as in use rather than failing.
"""

import ctypes
from ctypes import wintypes

PRESENT_SECONDS = 300          # someone counts as here if there was input in the last five minutes


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _read_idle_ms():
    """Milliseconds since the last input. Raises if the Windows call fails."""
    info = _LastInputInfo()
    info.cbSize = ctypes.sizeof(_LastInputInfo)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise OSError("GetLastInputInfo failed")
    ticks = ctypes.windll.kernel32.GetTickCount()
    return (ticks - info.dwTime) & 0xFFFFFFFF


def idle_seconds():
    """Seconds since the last keyboard or mouse input; 0.0 when it cannot be read."""
    try:
        return max(0.0, _read_idle_ms() / 1000.0)
    except Exception:
        return 0.0
