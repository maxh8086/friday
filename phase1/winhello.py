"""
Windows Hello for Friday's private items.

- verify(message): asks Windows Hello once (WinRT UserConsentVerifier, through Windows PowerShell). Returns
  "verified", "cancelled" (the person cancelled, or ran out of tries) or "unavailable" (no Hello, an error, a
  timeout, or not Windows). The message goes in an environment variable, never into the script text.
- locked_screen(): True when the Windows session is locked. Unknown counts as locked (fail closed).
- Gate: private items are open for 300 seconds after one success. The window does not slide. A Windows lock
  closes it: watch_once() runs every 2 seconds from start_watch() and calls on_change when the state changes.

Run `python -m winhello` to try the check by hand. Nothing else runs the real check by hand.
"""

import base64
import os
import subprocess
import sys
import threading
import time

VERIFIED = "verified"
CANCELLED = "cancelled"
UNAVAILABLE = "unavailable"
OPEN_SECONDS = 300          # private items stay open this long after one success
WATCH_SECONDS = 2           # how often the lock is checked
TIMEOUT_SECONDS = 60        # the Hello prompt is given this long
MESSAGE_ENV = "FRIDAY_HELLO_MESSAGE"

SCRIPT = ("Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
    "$null = [Windows.Security.Credentials.UI.UserConsentVerifier, Windows.Security.Credentials.UI, ContentType = WindowsRuntime]; "
    "$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1; "
    "$operation = [Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync($env:FRIDAY_HELLO_MESSAGE); "
    "$task = $asTask.MakeGenericMethod([Windows.Security.Credentials.UI.UserConsentVerificationResult]).Invoke($null, @($operation)); "
    "Write-Output $task.GetAwaiter().GetResult()")

_RESULTS = {"Verified": VERIFIED, "Canceled": CANCELLED, "RetriesExhausted": CANCELLED}


def is_windows():
    return sys.platform == "win32"


def powershell_path():
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    return os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def run_powershell(env, timeout):
    """Runs the script in Windows PowerShell with no window and returns its output. Raises on timeout or error.
    The script is a fixed string passed with -Command; the message is only in the environment."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    startup = None
    if hasattr(subprocess, "STARTUPINFO"):
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
    done = subprocess.run([powershell_path(), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                          env=env, timeout=timeout, capture_output=True, text=True,
                          creationflags=flags, startupinfo=startup)
    return done.stdout


_powershell = run_powershell     # verify() calls this; the test suite replaces it with a guard


def verify(message, runner=None):
    """One Windows Hello check. message: the text shown on the prompt. Returns verified, cancelled or unavailable."""
    if not is_windows():
        return UNAVAILABLE
    env = dict(os.environ)
    env[MESSAGE_ENV] = str(message)
    try:
        output = (runner or _powershell)(env, TIMEOUT_SECONDS)
    except Exception:           # a timeout, no PowerShell, a crash: Hello is not usable right now
        return UNAVAILABLE
    lines = [line.strip() for line in str(output or "").splitlines() if line.strip()]
    return _RESULTS.get(lines[-1], UNAVAILABLE) if lines else UNAVAILABLE


def _desktop_locked():
    """True when the input desktop is not the normal one (the lock screen or the secure desktop)."""
    import ctypes
    user32 = ctypes.windll.user32
    desktop_switch = 0x0100
    handle = user32.OpenInputDesktop(0, False, desktop_switch)
    if not handle:
        return True
    user32.CloseDesktop(handle)
    return False


def locked_screen(probe=None):
    """True when the Windows session is locked. Any failure, or an unknown answer, counts as locked."""
    try:
        value = (probe or _desktop_locked)()
    except Exception:
        return True
    return True if value is None else bool(value)


class Gate:
    """Private items are open for OPEN_SECONDS after one verified check. Only one prompt at a time; no prompt while
    open; a Windows lock closes it at once (noticed by watch_once)."""

    def __init__(self, clock=None, verifier=None, locked_screen=None):
        self._clock = clock or time.time
        self._verifier = verifier or (lambda message: verify(message))
        self._screen_locked = locked_screen or (lambda: globals()["locked_screen"]())
        self._until = 0.0
        self._last = False
        self._mutex = threading.RLock()
        self._prompt = threading.Lock()
        self._watching = False
        self.on_change = None

    def _is_open(self):
        if self._until and self._clock() < self._until and not self._screen_locked():
            return True
        self._until = 0.0                       # expired, or the Windows session is locked
        return False

    def _sync(self):
        """Compares the state with the last one seen; calls on_change when it changed. Returns True on a change."""
        with self._mutex:
            current = self._is_open()
            if current == self._last:
                return False
            self._last = current
            if self.on_change:
                self.on_change(current)
            return True

    def unlocked(self):
        with self._mutex:
            self._sync()
            return self._last

    def lock(self):
        with self._mutex:
            self._until = 0.0
            self._sync()

    def unlock(self, message):
        """verified, cancelled or unavailable. Never prompts while open or while the Windows session is locked."""
        with self._prompt:
            if self.unlocked():
                return VERIFIED
            if self._screen_locked():
                return UNAVAILABLE
            result = self._verifier(message)
            if result == VERIFIED:
                with self._mutex:
                    self._until = self._clock() + OPEN_SECONDS      # from this success; never extended
                    self._sync()
            return result

    def watch_once(self):
        """Checks the lock and the time now. True when the state changed (on_change has been called)."""
        return self._sync()

    def start_watch(self):
        """Starts the daemon thread that calls watch_once every WATCH_SECONDS. Starting twice does nothing."""
        with self._mutex:
            if self._watching:
                return
            self._watching = True

        def loop():
            while True:
                time.sleep(WATCH_SECONDS)
                try:
                    self.watch_once()
                except Exception:
                    pass

        threading.Thread(target=loop, name="winhello-watch", daemon=True).start()


if __name__ == "__main__":
    print(verify("Friday: check your identity to open private items."))
