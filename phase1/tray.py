"""
The tray icon and the Talk hotkey, Ctrl+Space by default (Windows only, ctypes only: no new dependency).

Tray(actions) owns a hidden window on its own thread. Right click opens the menu, double click runs
"open", and the hotkey runs "talk". The actions are plain callables that Friday supplies (server.py); an exception in
one is logged to the "friday" logger and never reaches the tray thread.
"""

import ctypes
import logging
import struct
import sys
import threading

log = logging.getLogger("friday")

DEFAULT_HOTKEY = "ctrl+space"

# Win32 constants (winuser.h, shellapi.h)
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_HOTKEY = 0x0312
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_NULL = 0x0000
WM_APP = 0x8000
WM_TRAY = WM_APP + 1                 # the callback message the shell sends for the icon
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
VK_SPACE = 0x20
VK_F1 = 0x70
HOTKEY_ID = 1
NIM_ADD = 0x0
NIM_DELETE = 0x2
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4
IDI_APPLICATION = 32512
ICON_SIZE = 32
MENU_ID_BASE = 1001
MODIFIERS = {"ctrl": (MOD_CONTROL, "Ctrl"), "alt": (MOD_ALT, "Alt"), "shift": (MOD_SHIFT, "Shift"),
             "win": (MOD_WIN, "Win")}


def parse_hotkey(text):
    """"ctrl+space" -> (modifier flags, key code, "Ctrl+Space"), or None. At least one of ctrl, alt, shift and win,
    then one key: space, a letter, a digit or f1 to f24."""
    if not isinstance(text, str):
        return None
    *held, key = [part.strip().lower() for part in text.split("+")]
    if not held or any(part not in MODIFIERS for part in held):
        return None
    if key == "space":
        code, name = VK_SPACE, "Space"
    elif len(key) == 1 and key.isascii() and key.isalnum():
        code, name = ord(key.upper()), key.upper()
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        code, name = VK_F1 + int(key[1:]) - 1, key.upper()
    else:
        return None
    flags = 0
    for part in held:
        flags |= MODIFIERS[part][0]
    return flags, code, "+".join([MODIFIERS[part][1] for part in held] + [name])


def menu_items(label):
    """The tray menu; None is a separator. label: the hotkey shown beside Talk."""
    return (("talk", f"Talk\t{label}"), ("stop", "Stop"), ("open", "Open Friday"), None, ("quit", "Quit"))


MENU = menu_items(parse_hotkey(DEFAULT_HOTKEY)[2])


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("hWnd", ctypes.c_void_p),
        ("uID", ctypes.c_uint32),
        ("uFlags", ctypes.c_uint32),
        ("uCallbackMessage", ctypes.c_uint32),
        ("hIcon", ctypes.c_void_p),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", ctypes.c_uint32),
        ("dwStateMask", ctypes.c_uint32),
        ("szInfo", ctypes.c_wchar * 256),
        ("uTimeoutOrVersion", ctypes.c_uint32),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", ctypes.c_uint32),
        ("guidItem", ctypes.c_ubyte * 16),
        ("hBalloonIcon", ctypes.c_void_p),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt", _POINT),
    ]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("style", ctypes.c_uint32),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", ctypes.c_void_p),
        ("hIcon", ctypes.c_void_p),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", ctypes.c_wchar_p),
        ("lpszClassName", ctypes.c_wchar_p),
        ("hIconSm", ctypes.c_void_p),
    ]


_VOID = ctypes.c_void_p
_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t) \
    if sys.platform == "win32" else None


class _Api:
    """The user32 and shell32 functions this module uses, with their argument and return types set."""

    def __init__(self):
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32

        def bind(dll, name, restype, *argtypes):
            fn = getattr(dll, name)
            fn.restype = restype
            fn.argtypes = list(argtypes)
            return fn

        self.GetModuleHandleW = bind(kernel32, "GetModuleHandleW", _VOID, ctypes.c_wchar_p)
        self.RegisterClassExW = bind(user32, "RegisterClassExW", ctypes.c_uint16, ctypes.POINTER(_WNDCLASSEXW))
        self.UnregisterClassW = bind(user32, "UnregisterClassW", ctypes.c_int, ctypes.c_wchar_p, _VOID)
        self.CreateWindowExW = bind(user32, "CreateWindowExW", _VOID, ctypes.c_uint32, ctypes.c_wchar_p,
                                    ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, _VOID, _VOID, _VOID, _VOID)
        self.DefWindowProcW = bind(user32, "DefWindowProcW", ctypes.c_ssize_t, _VOID, ctypes.c_uint,
                                   ctypes.c_size_t, ctypes.c_ssize_t)
        self.DestroyWindow = bind(user32, "DestroyWindow", ctypes.c_int, _VOID)
        self.PostMessageW = bind(user32, "PostMessageW", ctypes.c_int, _VOID, ctypes.c_uint, ctypes.c_size_t,
                                 ctypes.c_ssize_t)
        self.PostQuitMessage = bind(user32, "PostQuitMessage", None, ctypes.c_int)
        self.GetMessageW = bind(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(_MSG), _VOID, ctypes.c_uint,
                                ctypes.c_uint)
        self.TranslateMessage = bind(user32, "TranslateMessage", ctypes.c_int, ctypes.POINTER(_MSG))
        self.DispatchMessageW = bind(user32, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(_MSG))
        self.RegisterWindowMessageW = bind(user32, "RegisterWindowMessageW", ctypes.c_uint, ctypes.c_wchar_p)
        self.RegisterHotKey = bind(user32, "RegisterHotKey", ctypes.c_int, _VOID, ctypes.c_int, ctypes.c_uint,
                                   ctypes.c_uint)
        self.UnregisterHotKey = bind(user32, "UnregisterHotKey", ctypes.c_int, _VOID, ctypes.c_int)
        self.LoadIconW = bind(user32, "LoadIconW", _VOID, _VOID, _VOID)
        self.CreateIconFromResourceEx = bind(user32, "CreateIconFromResourceEx", _VOID, ctypes.c_char_p,
                                             ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_uint32)
        self.DestroyIcon = bind(user32, "DestroyIcon", ctypes.c_int, _VOID)
        self.CreatePopupMenu = bind(user32, "CreatePopupMenu", _VOID)
        self.AppendMenuW = bind(user32, "AppendMenuW", ctypes.c_int, _VOID, ctypes.c_uint, ctypes.c_size_t,
                                ctypes.c_wchar_p)
        self.DestroyMenu = bind(user32, "DestroyMenu", ctypes.c_int, _VOID)
        self.GetCursorPos = bind(user32, "GetCursorPos", ctypes.c_int, ctypes.POINTER(_POINT))
        self.SetForegroundWindow = bind(user32, "SetForegroundWindow", ctypes.c_int, _VOID)
        self.TrackPopupMenu = bind(user32, "TrackPopupMenu", ctypes.c_int, _VOID, ctypes.c_uint, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, _VOID, _VOID)
        self.Shell_NotifyIconW = bind(shell32, "Shell_NotifyIconW", ctypes.c_int, ctypes.c_uint32,
                                      ctypes.POINTER(_NOTIFYICONDATAW))


def _api():
    """Binds the Win32 functions. Raises on a machine without them (tests fake this to check start() returns False)."""
    return _Api()


def _icon_bytes():
    """A 32x32 filled cyan circle on a transparent background, as a 32-bit icon resource (BGRA, bottom-up)."""
    size, radius, centre = ICON_SIZE, 13.5, (ICON_SIZE - 1) / 2
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = bytearray()
    for y in range(size - 1, -1, -1):
        for x in range(size):
            inside = (x - centre) ** 2 + (y - centre) ** 2 <= radius ** 2
            pixels += bytes((255, 200, 0, 255)) if inside else bytes(4)     # B, G, R, A: cyan
    mask = bytes(4 * size)                                                  # AND mask: unused with alpha
    return header + bytes(pixels) + mask


class Tray:
    """A tray icon with a right-click menu, a double-click action and the Talk hotkey."""

    def __init__(self, actions, title="Friday", hotkey=None):
        parsed = parse_hotkey(hotkey or DEFAULT_HOTKEY)
        if parsed is None:
            log.warning("The saved hotkey %r cannot be read; using %s", hotkey, DEFAULT_HOTKEY)
            parsed = parse_hotkey(DEFAULT_HOTKEY)
        self._modifiers, self._key, self.hotkey_label = parsed
        self.menu = menu_items(self.hotkey_label)
        self.actions = dict(actions)
        self.title = title
        self.hotkey_registered = False
        self._thread = None
        self._started = False
        self._ready = None
        self._api_fns = None
        self._hwnd = None
        self._icon = None
        self._class_name = f"FridayTray{id(self)}"
        self._taskbar_message = 0
        self._proc = None          # the WNDPROC callback; kept here so it is never garbage collected
        self._hinstance = None
        self._hotkey_warned = False

    # ----- public -----------------------------------------------------------
    def start(self):
        """Adds the icon on its own thread. True when the icon is there; False on failure or off Windows. Never raises."""
        if self._thread is not None:
            return self._started
        if sys.platform != "win32":
            return False
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="friday-tray", daemon=True)
        self._thread.start()
        self._ready.wait(10)
        return self._started

    def stop(self):
        """Removes the icon and ends the thread. Safe to call twice, or without start()."""
        thread, hwnd = self._thread, self._hwnd
        if thread is None:
            return
        if hwnd is not None and thread.is_alive() and self._api_fns is not None:
            try:
                self._api_fns.PostMessageW(hwnd, WM_CLOSE, 0, 0)       # the window thread destroys itself
            except Exception:
                log.exception("Tray icon could not be closed cleanly")
        thread.join(5)
        self._thread = None
        self._hwnd = None
        self._started = False

    def run_action(self, name):
        """Calls the named action. An error is logged and swallowed: the tray keeps working."""
        action = self.actions.get(name)
        if action is None:
            return
        try:
            action()
        except Exception:
            log.exception("Tray action %s failed", name)

    # ----- the tray thread --------------------------------------------------
    def _run(self):
        try:
            self._setup()
        except Exception:
            log.exception("Tray icon could not start; Friday runs without it")
            self._teardown()
            self._started = False
            self._ready.set()
            return
        self._started = True
        self._ready.set()
        try:
            self._pump()
        except Exception:
            log.exception("Tray message loop stopped")
        finally:
            self._teardown()

    def _setup(self):
        api = _api()
        self._api_fns = api
        self._hinstance = api.GetModuleHandleW(None)
        self._proc = _WNDPROC(self._on_message)
        window_class = _WNDCLASSEXW()
        window_class.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        window_class.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p).value
        window_class.hInstance = self._hinstance
        window_class.lpszClassName = self._class_name
        if not api.RegisterClassExW(ctypes.byref(window_class)):
            raise OSError("RegisterClassExW failed")
        # Top-level and never shown. Not a message-only window: that gets no broadcasts, so it would miss
        # TaskbarCreated (Explorer restarted) and the icon would be gone.
        self._hwnd = api.CreateWindowExW(0, self._class_name, self.title, 0, 0, 0, 0, 0,
                                         None, None, self._hinstance, None)
        if not self._hwnd:
            raise OSError("CreateWindowExW failed")
        self._taskbar_message = api.RegisterWindowMessageW("TaskbarCreated")
        self._add_icon()
        self._register_hotkey()

    def _pump(self):
        api = self._api_fns
        message = _MSG()
        while api.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            api.TranslateMessage(ctypes.byref(message))
            api.DispatchMessageW(ctypes.byref(message))

    def _teardown(self):
        api = self._api_fns
        if api is None:
            return
        try:
            if self._icon is not None:
                api.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._icon))
                self._icon = None
            if self.hotkey_registered and self._hwnd is not None:
                api.UnregisterHotKey(self._hwnd, HOTKEY_ID)
                self.hotkey_registered = False
            if self._hwnd is not None:
                api.DestroyWindow(self._hwnd)
                self._hwnd = None
            api.UnregisterClassW(self._class_name, self._hinstance)
        except Exception:
            log.exception("Tray icon cleanup failed")

    def _add_icon(self):
        api = self._api_fns
        icon = _NOTIFYICONDATAW()
        icon.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        icon.hWnd = self._hwnd
        icon.uID = 1
        icon.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        icon.uCallbackMessage = WM_TRAY
        icon.hIcon = self._make_icon()
        icon.szTip = self.title
        if not api.Shell_NotifyIconW(NIM_ADD, ctypes.byref(icon)):
            raise OSError("Shell_NotifyIconW failed")
        self._icon = icon

    def _make_icon(self):
        api = self._api_fns
        data = _icon_bytes()
        handle = api.CreateIconFromResourceEx(data, len(data), True, 0x00030000, ICON_SIZE, ICON_SIZE, 0)
        if handle:
            return handle
        return api.LoadIconW(None, IDI_APPLICATION)           # the stock application icon

    def _register_hotkey(self):
        api = self._api_fns
        ok = api.RegisterHotKey(self._hwnd, HOTKEY_ID, self._modifiers | MOD_NOREPEAT, self._key)
        self.hotkey_registered = bool(ok)
        if not ok and not self._hotkey_warned:
            self._hotkey_warned = True
            log.warning("%s is taken by another program; the tray icon still works", self.hotkey_label)

    def _on_message(self, hwnd, message, wparam, lparam):
        api = self._api_fns
        try:
            if message == self._taskbar_message and self._taskbar_message:
                if self._icon is not None:
                    api.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._icon))   # Explorer restarted: show it again
                return 0
            if message == WM_TRAY:
                event = lparam & 0xFFFF
                if event == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                elif event == WM_LBUTTONDBLCLK:
                    self.run_action("open")
                return 0
            if message == WM_HOTKEY and wparam == HOTKEY_ID:
                self.run_action("talk")
                return 0
            if message == WM_COMMAND:
                name = self._name_for_id(wparam & 0xFFFF)
                if name:
                    self.run_action(name)
                return 0
            if message == WM_CLOSE:
                api.PostQuitMessage(0)                # the loop ends; _teardown removes the icon and the hotkey
                return 0
            if message == WM_DESTROY:
                api.PostQuitMessage(0)
                return 0
            return api.DefWindowProcW(hwnd, message, wparam, lparam)
        except Exception:
            log.exception("Tray window message failed")
            return 0

    def _name_for_id(self, command_id):
        for index, item in enumerate(self.menu):
            if item is not None and MENU_ID_BASE + index == command_id:
                return item[0]
        return None

    def _show_menu(self, hwnd):
        api = self._api_fns
        menu = api.CreatePopupMenu()
        try:
            for index, item in enumerate(self.menu):
                if item is None:
                    api.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                else:
                    api.AppendMenuW(menu, MF_STRING, MENU_ID_BASE + index, item[1])
            point = _POINT()
            api.GetCursorPos(ctypes.byref(point))
            api.SetForegroundWindow(hwnd)             # without this the menu does not close when you click away
            command = api.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                                         point.x, point.y, 0, hwnd, None)
            api.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            api.DestroyMenu(menu)
        if command:
            name = self._name_for_id(command)
            if name:
                self.run_action(name)
