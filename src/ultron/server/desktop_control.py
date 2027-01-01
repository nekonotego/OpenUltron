"""Ultron desktop control: real mouse clicks and key presses in any Windows app.

Ultron finds *where* to click with Windows UI Automation (the accessibility
tree screen readers use: every button's name and on-screen rectangle), then
moves the real mouse there and clicks, like a person would. That also works on
the browser's own prompts (e.g. Edge's "Open DevTools?") and native apps.

Safety (OWASP LLM06): clicking anything that sounds destructive or outbound
(delete, send, buy, install, ...) and risky key combos (Alt+F4, Shift+Delete,
...) are only *prepared* ({"confirm": ...}) and run after the user's "yes".
Password fields (flagged by Windows itself) are never typed into.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as w
import functools
import importlib.util
import logging
import math
import re
import time
from typing import Any, NamedTuple

import psutil

from ultron import lang

_FRONT = {
    "type": "boolean",
    "description": "Bring the window to the front and use the real mouse/keyboard. Only when "
    "the user asked to see it or agreed; otherwise windows behind are operated where they are.",
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "desktop_elements",
            "description": "List the buttons, links, menus, fields and section headings visible in a desktop app window "
            "(any app, incl. the browser's own prompts), numbered in page order. Use before desktop_click. The numbers are only ids: "
            "'the first result/video' is the first one under the matching heading, not #1.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "description": "App name, e.g. Edge, File Explorer, Settings, Notepad; empty = the active window",
                    },
                    "look": {
                        "type": "boolean",
                        "description": "Also read words that are only drawn (cells, pictures, a game). "
                        "Listed as Drawn; clickable by number too.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_click",
            "description": "Really click an item in a desktop app window (in the background if the window "
            "is behind others, with the mouse if it is in front): its number "
            "from desktop_elements (id, preferred: exact) or its visible name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {
                        "type": "boolean",
                        "description": "Right-click: lists the menu, or chooses `menu` in it",
                    },
                    "menu": {
                        "type": "string",
                        "description": "With right: the menu item to choose, e.g. Rename",
                    },
                    "front": _FRONT,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_drag",
            "description": "Drag one item onto another in the same window (reorder a card, drop into a list), "
            "by their numbers from desktop_elements or their names.",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                    "to_id": {"type": "integer"},
                    "to_name": {"type": "string"},
                    "app": {"type": "string"},
                    "front": _FRONT,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_point",
            "description": "Last resort: an icon or picture without any words, that desktop_elements doesn't "
            "list even with look. Describe it; a picture of the window goes to the AI, which "
            "finds it, and Ultron clicks it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "description": "What it looks like and where, e.g. 'the heart icon under the video'",
                    },
                    "app": {"type": "string"},
                    "double": {"type": "boolean"},
                    "right": {"type": "boolean"},
                    "front": _FRONT,
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_type",
            "description": "Type text into a field (its number from desktop_elements as id, or its name) or, "
            "for the window in front, the focused field. A window behind others needs id or field.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "id": {"type": "integer"},
                    "field": {"type": "string"},
                    "app": {"type": "string"},
                    "front": _FRONT,
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_keys",
            "description": "Press a real key or shortcut in a desktop app, e.g. 'f12', 'ctrl+s', 'ctrl+shift+i', 'enter', 'alt+tab'. "
            "In a window behind others, prefer clicking its Send/OK button over enter.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {"type": "string"},
                    "app": {"type": "string"},
                    "front": _FRONT,
                },
                "required": ["keys"],
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

_RISKY = re.compile(
    r"\b(delete|remove|erase|format|uninstall|install|send|post|publish|submit|buy|pay|purchase|order|"
    r"transfer|empty recycle|reset|sign out|log ?out|shut ?down|restart|turn off|allow|grant|accept|agree)\b"
    r"|^close( tab| window)?$",  # the browser's own Close shuts every tab
    re.I,
)
_TEXT_BOXES = {"Edit", "Document", "ComboBox"}
_RISKY_KEYS = {
    "alt+f4",
    "ctrl+w",
    "ctrl+shift+w",
    "shift+delete",
    "delete",
    "ctrl+shift+delete",
    "ctrl+alt+delete",
    "win+l",
}
# Enter in a message or post box sends it (Ctrl+Enter on X, Enter in chats and comment
# boxes), so the "say yes before Send/Post" rule must cover the keys too, not only
# clicks on a button named Send. Enter elsewhere (Calculator, a search box) stays free.
_SUBMIT_KEYS = {"enter", "ctrl+enter", "shift+enter", "ctrl+shift+enter", "alt+enter"}
# Where Enter runs a command, opens a program or presses a dialog's default button
# ("Delete"). Text in a window goes to the model, so without a yes here a web page
# could talk it into running something.
_RUN_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "CabinetWClass"}
_RUN_CLASSES |= {"#32770"}  # the Run box and every classic dialog
_RUN_EXES = {"searchhost", "searchapp", "startmenuexperiencehost", "cmd", "powershell"}
_RUN_EXES |= {"pwsh", "windowsterminal", "conhost", "openconsole", "mintty", "wsl"}
_TERMINAL = re.compile(r"terminal|console|shell|终端|終端|控制台|ターミナル", re.I)
_PROGRAM = re.compile(
    r"\.(exe|msi|bat|cmd|ps1|vbs|js|jse|wsf|hta|scr|lnk|jar|pyw?|reg|com|cpl|msc|url)$",
    re.I,
)
_OUTBOUND = re.compile(
    r"\b(send|post|publish|submit|reply|tweet|comment|share|buy|pay|purchase|"
    r"place order|checkout|check out|transfer)\b",
    re.I,
)
_SEARCH_BOX = re.compile(r"search|address|find|filter|url|go to", re.I)
# The same checks for apps and pages in Chinese, Japanese or Spanish (ultron.lang).
_RISKY = re.compile(_RISKY.pattern + "|" + lang.RISKY_INTL, re.I)
_OUTBOUND = re.compile(_OUTBOUND.pattern + "|" + lang.OUTBOUND_INTL, re.I)


# Spellings press() treats as the same key, so the approval check sees them too.
_KEY_ALIASES = {"control": "ctrl", "del": "delete", "return": "enter"}
_MODIFIERS = ("ctrl", "shift", "alt", "win")


def _canon(combo: str) -> str:
    """'control+Return' -> 'ctrl+enter': press() accepts every spelling, so the checks
    must see one."""
    keys = [
        _KEY_ALIASES.get(k.strip(), k.strip())
        for k in combo.lower().split("+")
        if k.strip()
    ]
    mods = sorted((k for k in keys if k in _MODIFIERS), key=_MODIFIERS.index)
    return "+".join(mods + [k for k in keys if k not in _MODIFIERS])


def _risky_combo(combo: str) -> bool:
    """Is this a key combo that needs the user's yes? The combo is normalized
    first (aliases like 'control'/'del', modifier order, empty parts), because
    press() accepts 'f4+alt', 'control+w' or 'shift+del' just like the canonical
    spelling, and an exact string match let those skip the confirmation."""
    return _canon(combo) in _RISKY_KEYS


_VK = {
    "ctrl": 0x11,
    "control": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "win": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "pageup": 0x21,
    "pagedown": 0x22,
    "home": 0x24,
    "end": 0x23,
    "insert": 0x2D,
    "printscreen": 0x2C,
}
_VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})

logger = logging.getLogger(__name__)
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32


# -- real input --------------------------------------------------------------------


def focus(hwnd: int) -> bool:
    """Bring a window to the foreground reliably.

    Windows only lets the app that owns the foreground take focus. Attaching
    our thread's input to the foreground thread for a moment makes us part of
    that owner, so SetForegroundWindow is honoured (no Alt-key trick needed).
    """
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = _user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    me = _kernel32.GetCurrentThreadId()
    fg_thread = _user32.GetWindowThreadProcessId(fg, None)
    target_thread = _user32.GetWindowThreadProcessId(hwnd, None)
    for t in {fg_thread, target_thread} - {me}:
        _user32.AttachThreadInput(me, t, True)
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
        _user32.SetFocus(hwnd)
    finally:
        for t in {fg_thread, target_thread} - {me}:
            _user32.AttachThreadInput(me, t, False)
    time.sleep(0.15)
    if _user32.GetForegroundWindow() != hwnd:  # last resort: the Alt-tap unlock
        _user32.keybd_event(0x12, 0, 0, 0)
        _user32.keybd_event(0x12, 0, 2, 0)
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    return _user32.GetForegroundWindow() == hwnd


def press(combo: str) -> None:
    """Press e.g. 'f12', 'ctrl+shift+i' with real key events."""
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    vks = []
    for k in keys:
        if k in _VK:
            vks.append(_VK[k])
        elif len(k) == 1 and k.isalnum():
            vks.append(ord(k.upper()))
        else:
            raise ValueError(f"Unknown key: {k}")
    for vk in vks:
        _user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        _user32.keybd_event(vk, 0, 2, 0)


GLIDE = (
    False  # Pilot mode: the pointer flies to its target so the user sees where it acts
)


# Pilot's floating cursor (drawn by pilot_cursor): where it is and what it shows.
CURSOR: dict[str, Any] = {
    "x": 0.0,
    "y": 0.0,
    "state": "idle",
    "verb": "",
    "label": "",
    "step": 0,
    "typed": "",
    "target": None,
    "target_t": 0.0,
    "click_t": 0.0,
    "hidden": False,
    "linger": 0.0,
}


def aim(el: Any) -> None:
    """Pilot: lock the cursor's brackets onto a control before acting on it."""
    if GLIDE and el.w and el.h:
        CURSOR.update(
            target=(el.x - el.w / 2, el.y - el.h / 2, el.x + el.w / 2, el.y + el.h / 2),
            target_t=time.time(),
        )


def _glide(x: int, y: int) -> None:
    """Fly the pointer and Pilot's cursor to (x, y) on a short arc: 250-450 ms."""
    from ultron.cursor_render import flight

    pt = (ctypes.c_long * 2)()
    _user32.GetCursorPos(pt)
    p0 = (pt[0], pt[1])
    ms = 250 + min(200, math.dist(p0, (x, y)) / 5)
    CURSOR["state"] = "flying"
    steps = 30
    for i in range(1, steps + 1):
        px, py = flight(p0, (x, y), i / steps)
        CURSOR.update(x=px, y=py)
        _user32.SetCursorPos(int(px), int(py))
        time.sleep(ms / 1000 / steps)


def _on_top(hwnd: int, x: int, y: int) -> bool:
    """Would a click at this point reach the window? (Its own menus and pop-ups count.)"""
    find, root = _user32.WindowFromPoint, _user32.GetAncestor
    find.argtypes, find.restype = [w.POINT], w.HWND
    root.argtypes, root.restype = [w.HWND, w.UINT], w.HWND
    there = root(find(w.POINT(int(x), int(y))), 2)
    if there == hwnd:
        return True
    a, b = w.DWORD(), w.DWORD()
    _user32.GetWindowThreadProcessId(there, ctypes.byref(a))
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(b))
    return a.value == b.value and not _ours(there)


def _reach(hwnd: int, x: int, y: int) -> bool:
    """Bring the window up and wait until it really is there. Found live: Ultron's own
    window filled the screen and the click meant for Chrome landed on it."""
    for _ in range(4):
        focus(hwnd)
        if _on_top(hwnd, x, y):
            return True
        time.sleep(0.2)
    return False


def click_at(x: int, y: int, *, double: bool = False, right: bool = False) -> None:
    """Move the real mouse to screen point (x, y) and click."""
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
    if GLIDE:
        _glide(int(x), int(y))
        CURSOR.update(x=x, y=y, state="click", click_t=time.time())
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    for _ in range(2 if double else 1):
        _user32.mouse_event(down, 0, 0, 0, 0)
        _user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)


def type_text(text: str, newline: str = "enter") -> None:
    """Type any Unicode text with real key events (no clipboard involved).
    *newline* is the key a line break becomes: shift+enter where Enter would send."""

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", w.WORD),
            ("wScan", w.WORD),
            ("dwFlags", w.DWORD),
            ("time", w.DWORD),
            ("dwExtraInfo", ctypes.POINTER(w.ULONG)),
        ]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", w.DWORD), ("u", _U)]

    for ch in text:
        if GLIDE:  # Pilot's chip shows the text as it goes in
            CURSOR.update(state="typing", typed=CURSOR["typed"] + ch)
        if ch == "\n":
            press(newline)
            continue
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE (+ KEYUP)
            inp = INPUT(type=1, u=_U(ki=KEYBDINPUT(0, ord(ch), flags, 0, None)))
            _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.005)


# -- UI Automation -----------------------------------------------------------------


def _window(app: str) -> Any:
    """Top-level window for *app* (process or title match), or the active one."""
    import uiautomation as auto

    want = (app or "").lower().strip().removesuffix(".exe")
    if not want or want in {"active", "current", "this"}:
        return auto.ControlFromHandle(_front())
    hwnd = _find_hwnd(want, _APPS.get(want, want))
    return auto.ControlFromHandle(hwnd) if hwnd else None


def _ours(hwnd: int) -> bool:
    """Ultron's own window: the HUD (titled "Ultron"), or the orb, pill and cursor
    (this process)."""
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    buf = ctypes.create_unicode_buffer(64)
    _user32.GetWindowTextW(hwnd, buf, 64)
    return buf.value == "Ultron" or pid.value == _kernel32.GetCurrentProcessId()


def _front() -> int:
    """The window in front, skipping Ultron's own: the user just typed into the HUD,
    but means the page behind it."""
    fg = _user32.GetForegroundWindow()
    if not _ours(fg):
        return fg
    found: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:  # top to bottom, in z-order
        if (
            _user32.IsWindowVisible(hwnd)
            and not _user32.IsIconic(hwnd)
            and _user32.GetWindowTextLengthW(hwnd)
            and not _user32.GetWindowLongW(hwnd, -20) & 0x80  # WS_EX_TOOLWINDOW
            and not _ours(hwnd)
        ):
            found.append(hwnd)
            return False
        return True

    _user32.EnumWindows(each, 0)
    return found[0] if found else fg


def app_window(app: str) -> int | None:
    """The app's own window if it is already open (never a browser tab that only
    mentions it), so "open Calculator" can reuse it instead of starting another."""
    want = app.lower().strip().removesuffix(".exe")
    return _find_hwnd(want, _APPS.get(want, want), min_rank=2) if want else None


_BROWSERS = {"msedge", "chrome", "firefox", "brave", "opera", "vivaldi"}


def browser_in_use() -> str:
    """The user's browser used last ("Edge", "Chrome"...), or "" without one open."""
    for hwnd in _windows(_BROWSERS):  # top to bottom
        if not _ours(hwnd):
            pid = w.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            name = psutil.Process(pid.value).name().lower().removesuffix(".exe")
            return "Edge" if name == "msedge" else name.capitalize()
    return ""


def switch_to_tab(site: str) -> bool:
    """Bring forward a browser tab already showing *site* ("github.com" -> a tab named
    "... GitHub"); False if none. ponytail: matches the tab title, not its URL."""
    name = site.lower().removeprefix("www.").split(".")[0]
    if len(name) < 3:
        return False
    import uiautomation as auto

    for hwnd in _windows(_BROWSERS):
        win = auto.ControlFromHandle(hwnd)
        for e in _snapshot(win, fresh=True):
            if e.type == "TabItem" and name in e.name.lower():
                focus(hwnd)
                click_at(e.x, e.y)
                return True
    return False


_APPS = {
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "file explorer": "explorer",
    "explorer": "explorer",
    "settings": "systemsettings",
    "vs code": "code",
    "vscode": "code",
    "calculator": "calculatorapp",
    "notepad": "notepad",
    "terminal": "windowsterminal",
}


# Enumerating windows through UI Automation took ~4 s per call here; the plain
# Win32 window list is milliseconds. Matches remembered per app name.
_HWNDS: dict[str, int] = {}


@functools.lru_cache(maxsize=64)
def _automated(pid: int) -> bool:
    """A browser Ultron drives itself (Playwright starts it with a debugging pipe)."""
    try:
        return "--remote-debugging-pipe" in " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return False


def _windows(exes: set[str]) -> list[int]:
    """The user's visible, not minimised windows of these programs (not Ultron's own)."""
    out: list[int] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if (
            _user32.IsWindowVisible(hwnd)
            and not _user32.IsIconic(hwnd)
            and _user32.GetWindowTextLengthW(hwnd)
        ):
            pid = w.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                exe = psutil.Process(pid.value).name().lower().removesuffix(".exe")
            except psutil.Error:
                return True
            if exe in exes and not _automated(pid.value):
                out.append(hwnd)
        return True

    _user32.EnumWindows(each, 0)
    return out


def _find_hwnd(want: str, alias: str, min_rank: int = 1) -> int | None:
    cached = _HWNDS.get(want) if min_rank == 1 else None
    if cached and _user32.IsWindow(cached) and _user32.IsWindowVisible(cached):
        return cached
    fg = _user32.GetForegroundWindow()
    exes: dict[int, str] = {}
    best: list[tuple[int, int]] = []  # (rank, hwnd)

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        n = _user32.GetWindowTextLengthW(hwnd)
        if not n or not _user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = w.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in exes:
            try:
                exes[pid.value] = (
                    psutil.Process(pid.value).name().lower().removesuffix(".exe")
                )
            except psutil.Error:
                exes[pid.value] = ""
        exe = exes[pid.value]
        if buf.value == "Ultron" or _automated(pid.value):
            return True  # Ultron's own HUD window or its own browser, never "the user's Edge"
        # UWP apps (Calculator, Settings) live in an ApplicationFrameHost window
        # titled with the app's name, so the title match covers them.
        # The app itself beats a window that only mentions it in its title (a browser
        # tab "calculator - Search" is not Calculator), and its main window beats its
        # helpers (Calculator's process also owns a "PopupHost" window). The one in
        # front breaks ties. 4: the process and the title, 3: the exact title,
        # 2: the process only, 1: only the title mentions it.
        title = buf.value.lower()
        exe_hit = exe == alias or bool(alias and alias in exe)
        rank = (
            4
            if exe_hit and want in title
            else 3
            if title == want
            else 2
            if exe_hit
            else 1
            if want in title
            else 0
        )
        if rank >= min_rank and (
            not best or rank > best[0][0] or (rank == best[0][0] and hwnd == fg)
        ):
            best[:] = [(rank, hwnd)]
        return True

    _user32.EnumWindows(each, 0)
    if best:
        if min_rank == 1:
            _HWNDS[want] = best[0][1]
        return best[0][1]
    return None


_CLICKABLE = {
    "ButtonControl",
    "HyperlinkControl",
    "MenuItemControl",
    "TabItemControl",
    "ListItemControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "TreeItemControl",
    "SplitButtonControl",
    "EditControl",
    "ComboBoxControl",
    "DocumentControl",
}


class _El(NamedTuple):
    name: str
    type: str
    x: int  # screen point to click (centre of the control)
    y: int
    password: bool
    w: int = 0  # size, for the numbered tag drawn in its corner
    h: int = 0


# A window is read in ONE cached UI Automation call (only the controls a screen
# reader can reach, only what's on screen) instead of one COM call per node:
# 3.3 s -> 0.1 s on a Facebook page. Reused for 15 s.
# ponytail: positions can go stale if the window moves within those 15 s; a name
# that isn't found, or a numbered item that moved, triggers a fresh read.
_CACHE: dict[int, tuple[float, list[_El]]] = {}
_TTL_S = 15
# Name, ControlType, BoundingRectangle, IsOffscreen, IsPassword, LocalizedControlType
_PROPS = (30005, 30003, 30001, 30022, 30019, 30004, 30101)


def _snapshot(win: Any, fresh: bool = False, unnamed: bool = False) -> list[_El]:
    """The window's items, page first. *unnamed* also keeps clickable controls with no
    name (icon buttons) for the marks drawn on a screenshot; that read isn't cached."""
    from uiautomation import uiautomation as U

    hwnd, now = win.NativeWindowHandle, time.monotonic()
    hit = _CACHE.get(hwnd)
    if hit and not fresh and not unnamed and now - hit[0] < _TTL_S:
        return hit[1]
    iu = U._AutomationClient.instance().IUIAutomation
    req = iu.CreateCacheRequest()
    for prop in _PROPS:
        req.AddProperty(prop)
    req.TreeScope = 7  # the element and everything under it
    # Raw view: the control view hides Edge's own address bar and Back/Forward.
    req.TreeFilter = iu.CreateAndCondition(
        iu.RawViewCondition, iu.CreatePropertyCondition(30022, False)
    )
    # Edge calls a long page's far-down links "not offscreen": keep what's in the window.
    box = win.BoundingRectangle
    # A browser's page itself isn't a target: clicking its middle hits whatever is
    # there, and as item #1 a small model took it for "the first result".
    browser = win.ClassName == "Chrome_WidgetWin_1"
    els: list[_El] = []
    web: list[_El] = []  # a browser's web page: its links come before tabs and toolbars
    try:  # a window closing mid-read raises a COM error: keep what was read
        stack = [(win.Element.BuildUpdatedCache(req), False)]
        while stack and len(els) + len(web) < 400:
            e, in_page = stack.pop()
            kind = U.ControlTypeNames.get(e.CachedControlType, "")
            r = e.CachedBoundingRectangle
            on_screen = (
                r.right > r.left
                and r.bottom > r.top
                and box.left <= (r.left + r.right) // 2 <= box.right
                and box.top <= (r.top + r.bottom) // 2 <= box.bottom
            )
            in_page = in_page or (kind == "DocumentControl" and on_screen)
            name, local = e.CachedName or "", e.CachedLocalizedControlType or ""
            if (
                not name
                and kind == "GroupControl"
                and re.search(
                    r"video|audio|動画|ビデオ|音声|オーディオ|视频|音频", local, re.I
                )
            ):
                # A video has no name; clicking it plays or pauses (Facebook, YouTube).
                name = local[:1].upper() + local[1:]
            # Headings mark the page's sections ("Results", "Comments"), so "the first
            # result" means the first link after the Results heading, not above it.
            # By its role on the page: the other name is in the browser's language.
            heading = kind == "TextControl" and "heading" in (local, e.CachedAriaRole)
            into = web if in_page else els
            if (
                (name or (unnamed and kind in _CLICKABLE))
                and on_screen
                and (kind in _CLICKABLE or heading or name != e.CachedName)
                and not (browser and kind == "DocumentControl")
            ):
                el = _El(
                    name,
                    "Heading" if heading else kind.removesuffix("Control"),
                    (r.left + r.right) // 2,
                    (r.top + r.bottom) // 2,
                    kind == "EditControl" and bool(e.CachedIsPassword),
                    r.right - r.left,
                    r.bottom - r.top,
                )
                if not name or not (into and into[-1].name == name):
                    into.append(el)
                elif (
                    not heading
                ):  # a list item or heading, then its own link: keep the link
                    into[-1] = el
            kids = e.GetCachedChildren()
            if kids:  # reversed onto the stack, so children come out in page order
                stack += [
                    (kids.GetElement(i), in_page)
                    for i in range(kids.Length - 1, -1, -1)
                ]
    except Exception:  # noqa: BLE001, S110 - partial is better than nothing
        pass
    els = web + els
    if not unnamed:
        _CACHE[hwnd] = (now, els)
    return els


def _texts(win: Any, limit: int = 15) -> list[str]:
    """Short text the window shows (Calculator's "Display is 42", a dialog's message):
    the controls list only has things to click, so results would be invisible."""
    import uiautomation as auto

    if (
        win.ClassName == "Chrome_WidgetWin_1"
    ):  # a browser page: the browser tools read it
        return []
    out: list[str] = []
    # ponytail: an uncached walk, capped at 400 controls; cache it if big windows lag
    for n, (c, _depth) in enumerate(auto.WalkControl(win, maxDepth=15)):
        if n > 400 or len(out) >= limit:
            break
        name = (c.Name or "").strip()
        if (
            c.ControlTypeName == "TextControl"
            and len(name) <= 120
            and any(ch.isalnum() for ch in name)  # not an icon glyph
            and name not in out
        ):
            out.append(name)
    return out


def _elements(win: Any, limit: int = 120) -> list[_El]:
    return _snapshot(win, fresh=True)[:limit]


# What desktop_elements last showed the model per window: "#12" means this list.
_SHOWN: dict[int, list[_El]] = {}


def _numbered(win: Any, n: Any) -> tuple[_El | None, str]:
    """Item #n as last shown, re-read now: refused (stale) if it moved or went away."""
    shown = _SHOWN.get(win.NativeWindowHandle) or []
    if not isinstance(n, int) or not 1 <= n <= len(shown):
        return (
            None,
            f"There is no item #{n}. Call desktop_elements to see the numbered list.",
        )
    was = shown[n - 1]
    now = next(
        (
            e
            for e in (_drawn(win) if was.type == _DRAWN else _snapshot(win, fresh=True))
            if (e.name, e.type) == (was.name, was.type)
            and abs(e.x - was.x) <= 12
            and abs(e.y - was.y) <= 12
        ),
        None,
    )
    if now is None:
        return None, (
            f"#{n} “{was.name}” is no longer there: the page changed. "
            "Call desktop_elements again and use the new numbers."
        )
    return now, ""


# -- in the background -------------------------------------------------------------
# A window behind others is operated through the patterns Windows gives screen readers
# (press, choose, fill in, scroll): no mouse, no focus, whatever is in front stays there.
# What has no pattern (keys, drags, some buttons) borrows the front for about half a
# second and gives it back.


def _behind(win: Any, args: dict[str, Any]) -> bool:
    """Operate it where it is? Not when it's in front, the user agreed to bring it
    there, or Pilot drives (there you watch the pointer)."""
    return not GLIDE and not args.get("front") and win.NativeWindowHandle != _front()


def _hold(win: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Which window an action is for. "The active window" is pinned: you may switch
    windows between Ultron's question and your yes."""
    app = str(args.get("app", "") or "")
    held: dict[str, Any] = {"app": app, "front": bool(args.get("front"))}
    if win is not None:
        held["hwnd"] = win.NativeWindowHandle
    return held


def _place(win: Any, el: _El) -> dict[str, Any]:
    """What tells this item from its namesakes: its kind, where it is in the window, and
    what else is in its row (a list has a "Delete" in every row)."""
    r = win.BoundingRectangle
    return {
        "type": el.type,
        "from": [el.x - r.left, el.y - r.top],
        "row": _row_of(win, el),
        "alone": [(e.name, e.type) for e in _snapshot(win)].count((el.name, el.type))
        < 2,
    }


def _row_of(win: Any, el: _El) -> list[str]:
    high = max(el.h // 2, 8)
    return sorted(
        e.name[:80]
        for e in _snapshot(win)
        if abs(e.y - el.y) <= high and (e.name, e.x) != (el.name, el.x)
    )[:20]


def _twins(win: Any, el: _El) -> int:
    """How many like it: "press Delete" with one in every row took the first."""
    return sum((e.name, e.type) == (el.name, el.type) for e in _snapshot(win))


def _same_again(win: Any, name: str, place: dict[str, Any]) -> _El | None:
    """The very item you said yes to, or None. Found in review: it was looked for again
    by its name alone, and yes to the second "Delete" pressed the first, or "Delete all"."""
    kind = place["type"]
    now = [
        e
        for e in (_drawn(win) if kind == _DRAWN else _snapshot(win, fresh=True))
        if (e.name, e.type) == (name, kind)
    ]
    if not place["alone"] or len(now) > 1:
        # It had namesakes: the one in the same row, and in the same place if rows don't
        # tell. A "Delete" that is left alone now may be another row's.
        r, (x, y) = win.BoundingRectangle, place["from"]
        now = [e for e in now if _row_of(win, e) == place["row"]]
        if len(now) > 1 or not place["row"]:
            now = [
                e
                for e in now
                if abs(e.x - r.left - x) <= 12 and abs(e.y - r.top - y) <= 12
            ]
    return now[0] if len(now) == 1 else None


def _held_window(args: dict[str, Any]) -> Any:
    if hwnd := args.get("hwnd"):
        import uiautomation as auto

        return auto.ControlFromHandle(hwnd) if _user32.IsWindow(hwnd) else None
    return _window(args.get("app", ""))


def _needs_front(what: str, win: Any) -> str:
    return (
        f"Not done: {what} can't be done while {win.Name} is behind other windows. Ask the "
        "user if you may bring it to the front; on a yes, call this again with front true."
    )


TURN = {"n": 0}  # moves when you say "stop" or something new (ultron_brain)


class _Busy(Exception):
    """You are using the PC: the front can't be borrowed now."""


# left, right and middle mouse button, Shift, Ctrl, Alt, Space, Windows
_HELD = (0x01, 0x02, 0x04, 0x10, 0x11, 0x12, 0x20, 0x5B)


@contextlib.contextmanager
def _borrow(win: Any, what: str):
    """Real keys and mouse in *win* for a moment, then your window and pointer back.
    Waits until your hands are still, and never cuts into a full-screen game or show."""

    class Last(ctypes.Structure):
        _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]

    info, state = Last(cbSize=ctypes.sizeof(Last)), ctypes.c_int(0)
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    turn = TURN["n"]
    # 1: locked, 2-4: a full-screen film, game or slide show
    for _ in range(50 if state.value not in (1, 2, 3, 4) else 0):
        if TURN["n"] != turn:
            raise _Busy("Stopped before doing it.")
        _user32.GetLastInputInfo(ctypes.byref(info))
        idle = (_kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
        # a button or key held still (dragging, push-to-talk) sends no input either
        if idle >= 700 and not any(
            _user32.GetAsyncKeyState(vk) & 0x8000 for vk in _HELD
        ):
            break
        time.sleep(0.1)
    else:
        raise _Busy(_needs_front(what, win))
    was, pt = _user32.GetForegroundWindow(), (ctypes.c_long * 2)()
    _user32.GetCursorPos(pt)
    if not focus(win.NativeWindowHandle):
        raise _Busy(_needs_front(what, win))
    try:
        yield
        time.sleep(0.15)  # let the window take the last key or drop
    finally:
        _user32.SetCursorPos(pt[0], pt[1])
        focus(was)


def _covered(hwnd: int) -> bool:
    """No part of the window can be seen (checked on a 9 x 9 grid of points)."""
    r = w.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    find, root = _user32.WindowFromPoint, _user32.GetAncestor
    find.argtypes, find.restype = [w.POINT], w.HWND
    root.argtypes, root.restype = [w.HWND, w.UINT], w.HWND
    return not any(
        root(
            find(
                w.POINT(
                    r.left + (r.right - r.left) * i // 10,
                    r.top + (r.bottom - r.top) * j // 10,
                )
            ),
            2,
        )
        == hwnd
        for i in range(1, 10)
        for j in range(1, 10)
    )


def _page_empty(win: Any) -> bool:
    """A browser-made window (Edge, Chrome, Claude, ChatGPT...) that lists no page yet."""
    from uiautomation import uiautomation as U

    iu = U._AutomationClient.instance().IUIAutomation
    page = win.Element.FindFirst(4, iu.CreatePropertyCondition(30003, 50030))
    return not page or not page.FindFirst(2, iu.CreateTrueCondition())


def _unhide(win: Any) -> None:
    """Make a minimized or covered window list what it shows now, behind all the others.

    Found on a real Windows: a browser-made window that is minimized or fully covered
    goes to sleep. Its page lists nothing, or what it showed before it slept (text just
    typed read as missing). Minimizing it and showing it again without activating wakes
    it; raising it doesn't, as Windows won't let us pass the window you work in."""
    hwnd = win.NativeWindowHandle
    web = win.ClassName == "Chrome_WidgetWin_1"
    if not _user32.IsIconic(hwnd) and not (web and _covered(hwnd)):
        return
    for _ in range(4):  # the very first time, a page needs waking twice
        if not _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 7)  # SW_SHOWMINNOACTIVE
            time.sleep(0.2)
        _user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        time.sleep(0.6)  # draw, and bring its list up to date
        if not _page_empty(win):
            break
    _CACHE.pop(hwnd, None)
    _user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x13)  # HWND_BOTTOM, keep place and focus


def _give_back(was: int, win: Any) -> None:
    """Some apps jump forward when operated, or open a menu or dialog in front: return
    to the window you were in. A window you switched to yourself stays."""
    fg = _user32.GetForegroundWindow()
    if fg in (was, 0):
        return
    owner = w.DWORD()
    _user32.GetWindowThreadProcessId(fg, ctypes.byref(owner))
    if fg == win.NativeWindowHandle or owner.value == getattr(win, "ProcessId", None):
        focus(was)


def _bring_into_view(win: Any, name: str) -> bool:
    """Scroll to an item that exists but isn't on screen: an older chat in a sidebar."""
    from uiautomation import uiautomation as U

    want = name.lower().strip()
    iu = U._AutomationClient.instance().IUIAutomation
    req = iu.CreateCacheRequest()
    for prop in (30005, 30003):  # Name, ControlType
        req.AddProperty(prop)
    req.TreeFilter = iu.RawViewCondition
    hits = win.Element.FindAllBuildCache(  # everything that can be scrolled to
        4, iu.CreatePropertyCondition(30035, True), req
    )
    best = None
    for i in range(hits.Length):
        e = hits.GetElement(i)
        label = (e.CachedName or "").lower().strip()
        kind = U.ControlTypeNames.get(e.CachedControlType, "")
        if want in label and kind in _CLICKABLE:
            if best is None or len(label) < len(best[0]):  # the tightest match
                best = (label, e)
    p = best and U.Control.CreateControlFromElement(best[1]).GetPattern(10017)
    if not p:
        return False
    p.ScrollIntoView(waitTime=0.3)
    return True


def _handles(win: Any, el: _El) -> list[Any]:
    """The live controls with this item's name and place (a link and its own text share
    both, so there can be a few)."""
    from uiautomation import uiautomation as U

    iu = U._AutomationClient.instance().IUIAutomation
    req = iu.CreateCacheRequest()
    req.AddProperty(30001)  # BoundingRectangle
    req.TreeFilter = iu.RawViewCondition
    hits = win.Element.FindAllBuildCache(  # 4: everything under the window
        4, iu.CreatePropertyCondition(30005, el.name), req
    )
    out = []
    for i in range(hits.Length):
        e = hits.GetElement(i)
        r = e.CachedBoundingRectangle
        if (
            abs((r.left + r.right) // 2 - el.x) <= 12
            and abs((r.top + r.bottom) // 2 - el.y) <= 12
        ):
            out.append(U.Control.CreateControlFromElement(e))
    return out


_INVOKE, _VALUE, _SCROLL, _EXPAND = 10000, 10002, 10004, 10005
_SELECT, _TOGGLE, _LEGACY = 10010, 10015, 10018
_ACTS = {
    _INVOKE: lambda p: p.Invoke(waitTime=0),
    _SELECT: lambda p: p.Select(waitTime=0),
    _TOGGLE: lambda p: p.Toggle(waitTime=0),
    _EXPAND: lambda p: (
        p.Collapse(waitTime=0) if p.ExpandCollapseState == 1 else p.Expand(waitTime=0)
    ),
    _LEGACY: lambda p: p.DoDefaultAction(waitTime=0),
}


def _act(pattern: int, p: Any) -> None:
    """Use a pattern. A menu item or button that closes itself when pressed can't report
    back (EVENT_E_ALL_SUBSCRIBERS_FAILED): it was pressed all the same."""
    try:
        _ACTS[pattern](p)
    except Exception as exc:
        if getattr(exc, "hresult", None) != -2147220991:
            raise


def _press_behind(win: Any, x: int, y: int, double: bool, name: str = "") -> bool:
    """Press the item at this point without the mouse. False: it offers no way to, and
    nothing was done. One attempt only: a second could press it twice."""
    near = [
        e
        for e in _snapshot(win, fresh=True, unnamed=True)
        if abs(e.x - x) <= 12 and abs(e.y - y) <= 12 and e.type != "Heading"
    ]
    # Two items can share a place (a row and the button on it): the one asked for
    # first, and never one that would have needed a yes.
    el = next((e for e in near if e.name == name), None) or next(
        (e for e in near if _RISKY.search(name) or not _RISKY.search(e.name)), None
    )
    if el is None or el.type in _TEXT_BOXES - {"ComboBox"}:
        return False
    if double:
        order = (_INVOKE,)  # opens it
    elif el.type in {"ListItem", "TreeItem", "TabItem", "RadioButton"}:
        order = (_SELECT, _INVOKE)  # a single click chooses; pressing would open a file
    elif el.type == "CheckBox":
        order = (_TOGGLE, _INVOKE)
    elif el.type == "ComboBox":
        order = (_EXPAND,)
    else:
        order = (_INVOKE, _TOGGLE, _EXPAND, _LEGACY)
    controls = _handles(win, el)
    for pattern in order:
        for c in controls:
            if p := c.GetPattern(pattern):
                if pattern == _LEGACY and not p.DefaultAction:
                    continue
                _act(pattern, p)
                return True
    return False


def _fill_behind(win: Any, el: _El, text: str) -> str:
    """Add text to a field without the keyboard, and check that it arrived."""
    p = next((p for c in _handles(win, el) if (p := c.GetPattern(_VALUE))), None)
    if p is None or p.IsReadOnly:
        return _needs_front(f"typing into {el.name}", win)
    before = p.Value or ""
    if before.strip() and (win.ClassName == "Chrome_WidgetWin_1" or el.type != "Edit"):
        # Setting the whole value would flatten a draft: bold, lists, mentions, files.
        # Type after it instead, with real keys.
        try:
            with _borrow(win, f"typing into {el.name}"):
                controls = _handles(win, el)
                if not controls:
                    return f"{el.name} is no longer there."
                controls[0].SetFocus()
                press("ctrl+end")
                type_text(text, newline="shift+enter")
        except _Busy as busy:
            return str(busy)
        return f"Typed after the text in {el.name}, then gave your window back."
    was = _user32.GetForegroundWindow()
    # an empty rich editor reads as a line break: don't keep that as a first line
    p.SetValue(before + text if before.strip() else text, waitTime=0.2)
    after = p.Value or ""
    _give_back(was, win)
    if after == before:  # a covered page reads as it was before it slept
        _unhide(win)
        p = next((p for c in _handles(win, el) if (p := c.GetPattern(_VALUE))), p)
        after = p.Value or ""
    if re.sub(r"\s+", "", text) in re.sub(r"\s+", "", after):
        return f"Typed into {el.name} in {win.Name}, in the background."
    if after == before:
        return _needs_front(f"typing into {el.name}", win)
    return (
        f"{el.name} changed, but not to what I typed. Check it with desktop_elements."
    )


def _menu_items(win: Any) -> list[tuple[str, Any]]:
    """The open menu's items: in the page itself, or in a menu window of its program."""
    from uiautomation import uiautomation as U

    iu = U._AutomationClient.instance().IUIAutomation
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(win.NativeWindowHandle, ctypes.byref(pid))
    out = []
    for top in U.GetRootControl().GetChildren():
        if top.ProcessId != pid.value:
            continue
        hits = top.Element.FindAll(4, iu.CreatePropertyCondition(30003, 50011))
        for i in range(hits.Length):
            c = U.Control.CreateControlFromElement(hits.GetElement(i))
            if c.Name and c.Name != "System" and not c.IsOffscreen:
                out.append((c.Name, c))
    return out


def _right_click(win: Any, el: _El, item: str, behind: bool) -> str:
    """Open an item's menu and choose *item* in it, or say what the menu offers."""
    from uiautomation import uiautomation as U

    was = _user32.GetForegroundWindow()
    pt = (ctypes.c_long * 2)()
    old = {name for name, _c in _menu_items(win)}
    opened = False
    for c in _handles(win, el) if behind else []:
        try:  # the menu key, for screen readers (Windows 8.1+)
            core = U._AutomationClient.instance().UIAutomationCore
            c.Element.QueryInterface(core.IUIAutomationElement3).ShowContextMenu()
            opened = True
            break
        except Exception:  # noqa: BLE001, S112 - this one has no menu: try the next
            continue
    if not opened:
        focus(win.NativeWindowHandle)
        click_at(el.x, el.y, right=True)
    time.sleep(0.5)
    if behind and _covered(win.NativeWindowHandle):
        _unhide(win)
    items = _menu_items(win)
    if opened and not {n for n, _c in items} - old:
        # Older programs (Notepad) accept the menu key and show nothing.
        _user32.GetCursorPos(pt)
        focus(win.NativeWindowHandle)
        click_at(el.x, el.y, right=True)
        time.sleep(0.5)
        _user32.SetCursorPos(pt[0], pt[1])
        items = _menu_items(win)
    try:
        if not item:
            new = [n for n, _c in items if n not in old] or [n for n, _c in items]
            return f"The menu of “{el.name}” offers: {', '.join(new[:30]) or 'nothing I can read'}."
        want = item.lower().strip()
        label, hit = next(
            (i for i in items if i[0].lower().strip() == want),
            next((i for i in items if want in i[0].lower()), ("", None)),
        )
        if hit is not None and _RISKY.search(label) and not _RISKY.search(item):
            # "Move" also matches "Remove": what was asked for wasn't that
            return (
                f"Not chosen: that menu item is “{label}”. If the user means it, use "
                "its full name."
            )
        if hit is None:
            return (
                f"“{item}” isn't in that menu: {', '.join(n for n, _c in items[:30])}."
            )
        for pattern in (_INVOKE, _TOGGLE, _LEGACY):
            if p := hit.GetPattern(pattern):
                _act(pattern, p)
                time.sleep(0.2)
                return f"Chose “{label}” in the menu of “{el.name}”."
        return f"“{item}” can't be pressed."
    finally:
        if behind:
            time.sleep(0.2)
            _give_back(was, win)


def drag(a: _El, b: _El) -> None:
    """Hold the real mouse on a, move to b, let go."""
    _user32.SetCursorPos(a.x, a.y)
    time.sleep(0.05)
    _user32.mouse_event(0x0002, 0, 0, 0, 0)
    try:
        time.sleep(0.1)
        for i in range(1, 16):  # small steps: a drag starts only on real movement
            _user32.SetCursorPos(
                a.x + (b.x - a.x) * i // 15, a.y + (b.y - a.y) * i // 15
            )
            _user32.mouse_event(0x0001, 0, 0, 0, 0)
            time.sleep(0.02)
        # A web page takes the drop only once it has noticed the item over the target,
        # and on a slow PC the drag itself starts late: stay, stirring a little.
        for i in range(6):
            time.sleep(0.08)
            _user32.SetCursorPos(b.x + i % 2, b.y)
            _user32.mouse_event(0x0001, 0, 0, 0, 0)
        time.sleep(0.08)
    finally:
        _user32.mouse_event(0x0004, 0, 0, 0, 0)


def _scroll_behind(win: Any, up: bool) -> bool:
    """One page up or down in the largest area that can still move that way. False:
    nothing moved."""
    from uiautomation import uiautomation as U

    iu = U._AutomationClient.instance().IUIAutomation
    hits = win.Element.FindAll(4, iu.CreatePropertyCondition(30058, True))
    areas = []
    for i in range(hits.Length):
        c = U.Control.CreateControlFromElement(hits.GetElement(i))
        r, p = c.BoundingRectangle, c.GetPattern(_SCROLL)
        if p:
            areas.append(((r.right - r.left) * (r.bottom - r.top), i, p))
    for _size, _i, p in sorted(areas, reverse=True):
        at = p.VerticalScrollPercent
        if at <= 0 if up else at >= 100:
            continue  # already at that end
        p.Scroll(2, 0 if up else 3, waitTime=0.2)  # no sideways, one page
        _unhide(win)  # a covered page would still report the old place
        if p.VerticalScrollPercent != at:
            return True
    return False


_POINT = (
    "Small numbered red tags mark the clickable things in this screenshot of a window. "
    'Which tag number is on: "{t}"? Reply with only the number, or NONE if it isn\'t there.'
)


_POINT_SHARP = (
    "This is a {w} x {h} pixel screenshot of one window. Small numbered red tags mark the "
    'things Windows knows can be clicked. Find: "{t}". Reply with one line only. If it has a '
    "tag: the tag's number. If it has none (a cell, a drawing, a picture): the pixel at its "
    "centre and the words written on it, as x,y words. If it isn't there: NONE."
)


def _picture(win: Any, behind: bool) -> tuple[Any, tuple[int, int, int, int]] | None:
    """The window as it looks now (never written to disk), and its place on screen."""
    from ultron.server.assistant_tools import _print_window

    # The window draws itself: whatever covers it, Ultron's own caption too, isn't in it.
    r = win.BoundingRectangle
    img, _why = _print_window(win.NativeWindowHandle, win.Name)
    if img or behind:
        return img and (img, (r.left, r.top, r.right, r.bottom))
    from PIL import ImageGrab

    sw, sh = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    box = (max(r.left, 0), max(r.top, 0), min(r.right, sw), min(r.bottom, sh))
    focus(win.NativeWindowHandle)  # another app may cover it on the screen
    CURSOR["hidden"] = True  # Pilot's cursor must not be in the picture
    time.sleep(0.3)
    try:
        return ImageGrab.grab(bbox=box).convert("RGB"), box
    finally:
        CURSOR["hidden"] = False


_DRAWN = "Drawn"  # words Ultron read itself: a cell, a picture, a game's menu


class _Blind(Exception):
    """Ultron's own eyes don't work here; the text is for the AI to pass on."""


def _drawn(win: Any) -> list[_El]:
    """What is written in the window but unknown to Windows, read on this PC."""
    from ultron.server import eyes

    if importlib.util.find_spec("rapidocr") is None:  # updated without Setup
        raise _Blind(
            "The part that reads words in pictures isn't installed on this PC. Tell the "
            "user: double-click Setup Ultron.cmd once, then start Ultron again."
        )
    got = _picture(win, win.NativeWindowHandle != _front())
    if not got:
        return []
    from PIL import ImageDraw

    img, (x, y, _, _) = got
    # What Windows has a name for needs no reading: painted over, so it costs no time.
    known, draw = [], ImageDraw.Draw(img)
    for e in _snapshot(win, fresh=True):
        known.append((e.name.lower(), e))
        if e.name and e.h <= 60 and e.type not in _TEXT_BOXES:
            left, top = e.x - e.w // 2 - x, e.y - e.h // 2 - y
            draw.rectangle((left, top, left + e.w, top + e.h), fill="gray")
    out = []
    try:
        words = eyes.look(win.NativeWindowHandle, img)
    except Exception as exc:  # noqa: BLE001 - names from Windows must go on working
        logger.warning("Ultron's eyes failed", exc_info=True)
        raise _Blind("Reading the words in this window's picture failed.") from exc
    for k in words:
        cx, cy = x + k.x + k.w // 2, y + k.y + k.h // 2
        if not any(
            k.text.lower() in name
            and abs(e.x - cx) <= e.w // 2 + 4
            and abs(e.y - cy) <= e.h // 2 + 4
            for name, e in known
        ):
            out.append(_El(k.text[:80], _DRAWN, cx, cy, False, k.w, k.h))
    return out


def _find_drawn(win: Any, name: str) -> _El | None:
    """The drawn words closest to *name*: the same, else the shortest that hold it."""

    def bare(text: str) -> str:
        return re.sub(r"\W+", "", text).lower()

    want = bare(name)
    hits = [e for e in _drawn(win) if want and want in bare(e.name)]
    return min(hits, key=lambda e: len(bare(e.name)), default=None)


def _locate(win: Any, target: str, behind: bool = False) -> tuple | None:
    """Screen point of a described target, by sight, with the words on it when the AI you
    chose found it outside Windows' own list. Free vision models can't place
    pixels (1-3 of 12 hits) but can read a number: so every clickable control Windows
    knows, named or not, gets a numbered tag on the screenshot ("set of marks") and the
    model names the tag. Only this window's picture is sent, never logged."""
    import base64
    import io

    from PIL import ImageDraw, ImageFont

    from ultron.server import vision_mode

    marks = [
        e for e in _snapshot(win, fresh=True, unnamed=True) if e.type != "Heading"
    ][:150]
    got = _picture(win, behind)
    if not got:
        return None
    img, box = got
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=15)
    for n, e in enumerate(marks, 1):
        # in the control's top-left corner: a tag on its centre hid small icons (the
        # bell became "Account menu" 3/3)
        x, y = e.x - e.w // 2 - box[0], e.y - e.h // 2 - box[1]
        tw = draw.textlength(str(n), font=font)
        draw.rectangle((x, y, x + tw + 4, y + 16), fill=(220, 0, 0))
        draw.text((x + 2, y), str(n), fill="white", font=font)
    k = min(1.0, 1600 / img.width)  # ponytail: 1600 px keeps the tags readable
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    picture = base64.b64encode(buf.getvalue()).decode()
    ask = _POINT_SHARP.format(w=img.width, h=img.height, t=target)
    said = vision_mode.chosen(picture, ask)
    spot = re.match(r"\s*\(?(\d+)\s*,\s*(\d+)\)?[\s,:]*(.*)", said)
    if spot:
        x, y = int(spot[1]), int(spot[2])
        if not (0 <= x < img.width and 0 <= y < img.height):
            return None
        return round(x / k) + box[0], round(y / k) + box[1], spot[3].strip()[:80]
    said = said or vision_mode.look(
        picture,
        target,
        prompt=_POINT.format(t=target),
        local=False,
        prefer="nano-omni",  # read the right tag 9/12 on real pages; Super VL 3/12
    )
    m = re.search(r"\d+", said or "")
    if not m or not 1 <= int(m[0]) <= len(marks):
        return None
    hit = marks[int(m[0]) - 1]
    return hit.x, hit.y


_BIN = re.compile(
    _RISKY.pattern + r"|recycle|trash|\bbin\b|回收站|垃圾|ゴミ箱|papelera", re.I
)


def _point(win: Any, app: str, args: dict[str, Any]) -> Any:
    """Find a described target by sight and click it, like Open Skydive's point command."""
    target = str(args.get("target", "")).strip()[:200]
    if not target:
        return "Say what to click."
    if any(e.password for e in _snapshot(win, fresh=True)):
        return "A password field is on screen, so I won't send a picture of it. Click it yourself."
    behind = _behind(win, args)
    at = _locate(win, target, True) if behind else _locate(win, target)
    if at is None:
        return f"I looked but couldn't see “{target}” in {win.Name}."
    x, y, *words = at
    at = (x, y)
    payload = {
        "name": target,
        **_hold(win, args),
        "at": list(at),
        "double": bool(args.get("double")),
        "right": bool(args.get("right")),
    }
    # "The red icon" says nothing about what it does; Windows may know its name.
    real = next(
        (
            e.name
            for e in _snapshot(win, fresh=True, unnamed=True)
            if abs(e.x - at[0]) <= 12
            and abs(e.y - at[1]) <= 12
            and _RISKY.search(e.name)
        ),
        "",
    )
    # Outside Windows' list only the picture tells: "the blue button" that says "Buy".
    if not real and words and _RISKY.search(words[0]):
        real = words[0]
    if real:
        payload["name"] = target = real
    payload["seen"] = bool(words)
    if _RISKY.search(target):
        return {
            "confirm": f"I'm about to click “{target}” in {win.Name}. That may delete, send, buy, "
            "install or change something. Say yes to click it, or cancel.",
            "action": "click",
            "args": payload,
        }
    return execute("click", payload)


def _dialogs(win: Any) -> set[str]:
    """Names of the windows open over *win* (a file picker, a prompt)."""
    try:
        return {
            c.Name for c in win.GetChildren() if c.ControlTypeName == "WindowControl"
        }
    except Exception:  # noqa: BLE001 - the window is closing
        return set()


def shown_name(app: str, n: Any) -> str:
    """The name of item #n as last listed for *app* (for logs and tests)."""
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _window(app)
        shown = _SHOWN.get(win.NativeWindowHandle, []) if win else []
    return shown[n - 1].name if isinstance(n, int) and 1 <= n <= len(shown) else ""


def _find(win: Any, name: str) -> _El | None:
    want = name.lower().strip()
    for fresh in (False, True):
        exact = partial = None
        for el in _snapshot(win, fresh=fresh):
            label = el.name.lower().strip()
            if label == want:
                exact = el
                break
            if want in label and (partial is None or len(label) < len(partial.name)):
                partial = el  # the tightest match: a link, not the list holding it
        # A partial match only from a fresh read: a saved list from before the last
        # click still says "Unmute" when the user now wants "Mute".
        if exact or (partial and fresh):
            return exact or partial
    return None


# -- tools -------------------------------------------------------------------------


def _exe(win: Any) -> str:
    try:
        return psutil.Process(win.ProcessId).name().lower().removesuffix(".exe")
    except (psutil.Error, AttributeError):
        return ""


def _enter_runs(win: Any) -> bool:
    """Enter runs something in this window: a terminal, the Run box, Start, Explorer."""
    return win.ClassName in _RUN_CLASSES or _exe(win) in _RUN_EXES


def _enter_sends(win: Any) -> str:
    """What pressing Enter here could send or submit: the reason, else "".

    Enter in a text box (not a search or address box) sends, posts or submits on a
    web page, and in an app that shows a Send/Post-style button (chat apps, mail).
    It doesn't in Calculator, a list, a search box or Notepad.
    ponytail: name-based, so a send box named "Search…" or an app with no visible
    Send button slips through; a page's focused body can ask once needlessly."""
    import uiautomation as auto

    if _enter_runs(win):
        return "what is typed or selected"
    f = auto.GetFocusedControl()
    if f is None or f.ControlTypeName not in ("EditControl", "DocumentControl"):
        return ""
    name = (f.Name or "").strip()
    if _SEARCH_BOX.search(name):
        return ""
    if win.ClassName == "Chrome_WidgetWin_1":  # a browser
        # The page itself has focus (its document is named after the page title):
        # Enter there does nothing to send.
        if f.ControlTypeName == "DocumentControl" and name and name in (win.Name or ""):
            return ""
        return f"the text box “{name[:40]}”" if name else "this text box"
    send = next(
        (
            e.name
            for e in _snapshot(win)
            if e.type not in _TEXT_BOXES and _OUTBOUND.search(e.name)
        ),
        "",
    )
    return f"the “{send[:40]}” button" if send else ""


def run(name: str, args: dict[str, Any], said: str) -> Any:
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        app = str(args.get("app", "") or "")
        if name == "desktop_keys":
            combo = _canon(str(args.get("keys", "")).replace(" ", ""))
            win = _window(app)
            held = {"keys": combo, **_hold(win, args)}
            if _risky_combo(combo):
                return {
                    "confirm": f"I'm about to press {combo} in {app or 'the active window'}. That can close or delete "
                    "things. Say yes to press it, or cancel.",
                    "action": "keys",
                    "args": held,
                }
            if combo in _SUBMIT_KEYS and win is not None:
                # Behind others its focused field can't be read, so always ask there.
                why = "whatever is typed" if _behind(win, {}) else _enter_sends(win)
                if why:
                    return {
                        "confirm": f"I'm about to press {combo} in {win.Name}. With {why} "
                        "there, that may send, submit or run it. Say yes to "
                        "press it, or cancel.",
                        "action": "keys",
                        "args": held,
                    }
            return execute("keys", held)

        win = _window(app)
        if win is None:
            return f"I can't see a window for {app}. Is it open?"
        # peek: Ultron looking on its own; it must not open what you minimized
        if not args.get("peek") and _behind(win, args):
            _unhide(win)

        if name == "desktop_elements":
            shown, blind = _elements(win), ""
            # Little that Windows can name: a sheet, a drawing, a game. Read it.
            if args.get("look") or (len(shown) < 12 and not args.get("peek")):
                try:
                    shown += _drawn(win)[:150]
                except _Blind as exc:
                    blind = str(exc)
            _SHOWN[win.NativeWindowHandle] = shown
            items = [f"#{i} {e.type} {e.name[:60]}" for i, e in enumerate(shown, 1)]
            page = {"window": win.Name, "elements": items}
            if blind:
                page["not_read"] = blind
            if texts := _texts(win):
                page["text"] = texts
            return {"page": page}  # untrusted, like a web page

        if name == "desktop_click":
            if args.get("id") is not None:
                ctrl, why = _numbered(win, args["id"])
                if ctrl is None:
                    return why
                target = ctrl.name
            else:
                target = str(args.get("name", "")).strip()[:100]
                ctrl = _find(win, target) if target else None
                if ctrl and (twins := _twins(win, ctrl)) > 1:
                    return (
                        f"There are {twins} called “{ctrl.name}”. Say which, like the second "
                        "one (by number: desktop_elements, then id)."
                    )
                if ctrl is None and target and _bring_into_view(win, target):
                    ctrl = _find(win, target)
                if ctrl is None and target:
                    try:
                        ctrl = _find_drawn(win, target)
                    except _Blind as exc:
                        return f"I couldn't find “{target}” in {win.Name}. {exc}"
            if ctrl is None:
                return (
                    f"I couldn't find “{target}” in {win.Name}. Try desktop_elements with "
                    "look true to read what's drawn there; desktop_point only for an icon "
                    "without words."
                )
            payload = {
                "seen": ctrl.type == _DRAWN,
                "name": ctrl.name,
                **_hold(win, args),
                "double": bool(args.get("double")),
                "right": bool(args.get("right")),
                "menu": str(args.get("menu") or "").strip()[:100],
            }
            # A right-click only opens a menu: what counts is the item chosen in it.
            acts = payload["menu"] if payload["right"] else (ctrl.name or target)
            # A text box named "Post body" only takes typing; buttons and links act.
            runs = payload["double"] and _PROGRAM.search(ctrl.name)
            if (ctrl.type not in _TEXT_BOXES or payload["right"]) and (
                runs or _RISKY.search(acts)
            ):
                return {
                    "confirm": f"I'm about to click “{acts}” in {win.Name}. That may delete, send, buy, install "
                    "or change something. Say yes to click it, or cancel.",
                    "action": "click",
                    "args": {**payload, "place": _place(win, ctrl)},
                }
            aim(ctrl)
            return execute("click", {**payload, "at": [ctrl.x, ctrl.y]})  # this one

        if name == "desktop_drag":
            path, places = [], []
            for key, label in (("id", "name"), ("to_id", "to_name")):
                if args.get(key) is not None:
                    el, why = _numbered(win, args[key])
                    if el is None:
                        return why
                else:
                    wanted = str(args.get(label, "")).strip()[:100]
                    el = _find(win, wanted) if wanted else None
                    if el is None:
                        return f"I couldn't find “{wanted}” in {win.Name}."
                path.append([el.name, el.x, el.y])
                places.append(el)
            payload = {"path": path, **_hold(win, args)}
            a, b = path[0][0], path[1][0]
            # In File Explorer a drop moves files; on a bin it deletes them.
            if win.ClassName == "CabinetWClass" or _BIN.search(f"{b}\n{a}"):
                return {
                    "confirm": f"I'm about to drag “{a}” to “{b}” in {win.Name}. That may move or "
                    "delete something. Say yes to do it, or cancel.",
                    "action": "drag",
                    "args": {
                        **payload,
                        "places": [_place(win, e) for e in places],
                    },
                }
            return execute("drag", payload)

        if name == "desktop_point":
            return _point(win, app, args)

        if name == "desktop_type":
            text, field = (
                str(args.get("text", ""))[:2000],
                str(args.get("field", "") or "").strip(),
            )
            secret = "I don't type passwords, PINs, codes or card numbers. Please type that yourself."
            if args.get("id") is not None:
                ctrl, why = _numbered(win, args["id"])
                if ctrl is None:
                    return why
                field = ctrl.name
            elif field:
                ctrl = _find(win, field)
            if re.search(lang.SECRET_FIELD, field, re.I):
                return secret  # by name or by number
            if field:
                if ctrl is None:
                    return f"I couldn't find a field called {field} in {win.Name}."
                if ctrl.password:
                    return "That's a password field, so I won't type into it. Please type it yourself."
                if _behind(win, args):
                    return _fill_behind(win, ctrl, text)
                focus(win.NativeWindowHandle)
                aim(ctrl)
                click_at(ctrl.x, ctrl.y)
            elif _behind(win, args):
                return (
                    f"{win.Name} is behind other windows: say which field to type into "
                    "(its number from desktop_elements)."
                )
            elif not focus(win.NativeWindowHandle):
                return f"Windows wouldn't let me focus {win.Name}."
            focused = auto.GetFocusedControl()
            if focused is not None and getattr(focused, "IsPassword", False):
                return "The focused field is a password field, so I won't type into it."
            if focused is not None and focused.ControlTypeName == "EditControl":
                if re.search(lang.SECRET_FIELD, focused.Name or "", re.I):
                    return secret
            if GLIDE and not field and focused is not None:  # Pilot: fly to the field
                r = focused.BoundingRectangle
                if r.right > r.left:
                    el = _El(
                        "",
                        "",
                        (r.left + r.right) // 2,
                        (r.top + r.bottom) // 2,
                        False,
                        r.right - r.left,
                        r.bottom - r.top,
                    )
                    aim(el)
                    _glide(el.x, el.y)
            if "\n" in text and (
                _enter_runs(win)
                or _TERMINAL.search((focused.Name or "") if focused else "")
            ):
                return (
                    "Not typed: in a terminal each line break runs a command. Type one "
                    "line, then press enter, which asks the user."
                )
            # A line break must not send a half-typed message: where Enter sends,
            # break lines with Shift+Enter (a new line in chats, X and comment boxes).
            newline = "shift+enter" if "\n" in text and _enter_sends(win) else "enter"
            type_text(text, newline=newline)
            return f"Typed into {field or win.Name}."

    return f"Unknown desktop tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _held_window(args)
        if action == "keys":
            if win is None and args.get("hwnd"):
                return "That window is gone."
            if win is not None and _behind(win, args):
                if args["keys"] in ("pageup", "pagedown"):
                    _unhide(win)
                    was = _user32.GetForegroundWindow()
                    if _scroll_behind(win, args["keys"] == "pageup"):
                        _give_back(was, win)
                        return (
                            f"Pressed {args['keys']} in {win.Name}, in the background."
                        )
                try:
                    with _borrow(win, f"pressing {args['keys']}"):
                        press(args["keys"])
                except _Busy as busy:
                    return str(busy)
                return (
                    f"Pressed {args['keys']} in {win.Name}, then gave your window back."
                )
            if win is not None and not focus(win.NativeWindowHandle):
                return f"Windows wouldn't let me focus {win.Name}."
            press(args["keys"])
            return f"Pressed {args['keys']}" + (
                f" in {win.Name}." if win is not None else "."
            )
        if action == "drag":
            if win is None:
                return "That window is gone."
            a, b = (_El(n, "", x, y, False) for n, x, y in args["path"])
            if args.get("places"):  # after a "yes": the page may have changed
                a, b = map(_same_again, [win, win], [a.name, b.name], args["places"])
            if a is None or b is None:
                gone = args["path"][0 if a is None else 1][0]
                return f"“{gone}” is no longer there."
            done = f"Dragged “{a.name}” to “{b.name}” in {win.Name}"
            if not _behind(win, args):
                focus(win.NativeWindowHandle)
                drag(a, b)
                return f"{done}. Check with desktop_elements that it landed."
            try:
                with _borrow(win, f"dragging “{a.name}”"):
                    drag(a, b)
            except _Busy as busy:
                return str(busy)
            return f"{done}, then gave your window back. Check that it landed."
        if action == "click":
            if win is None:
                return "That window is gone."
            if args.get("at"):  # just checked: the very item asked for, not a namesake
                ctrl = _El(args["name"], "", *args["at"], False)
            else:  # after a "yes": the page may have changed meanwhile
                ctrl = _same_again(win, args["name"], args["place"])
            if ctrl is None:
                return f"“{args['name']}” is no longer there."
            if args.get("right") and (args.get("menu") or _behind(win, args)):
                return _right_click(
                    win, ctrl, args.get("menu") or "", _behind(win, args)
                )
            # Pilot mode (GLIDE) reads the screen again itself: no checking here,
            # which took ~0.8 s a click.
            before = [] if GLIDE else [e.name for e in _snapshot(win)]
            words = {e.name for e in _drawn(win)} if args.get("seen") else set()
            dialogs = _dialogs(win)
            behind = _behind(win, args)
            if behind:
                was = _user32.GetForegroundWindow()
                if _press_behind(
                    win, ctrl.x, ctrl.y, args.get("double", False), ctrl.name
                ):
                    _give_back(was, win)
                else:
                    try:
                        with _borrow(win, f"clicking “{ctrl.name}”"):
                            click_at(ctrl.x, ctrl.y, double=args.get("double", False))
                    except _Busy as busy:
                        return str(busy)
                _unhide(win)  # so the check below sees the page as it is now
            elif _reach(win.NativeWindowHandle, ctrl.x, ctrl.y):
                click_at(
                    ctrl.x,
                    ctrl.y,
                    double=args.get("double", False),
                    right=args.get("right", False),
                )
            elif args.get("right") or not _press_behind(
                win, ctrl.x, ctrl.y, args.get("double", False), ctrl.name
            ):
                return (
                    f"Not clicked: another window covers “{ctrl.name}” in {win.Name} "
                    "and stays there. Tell the user."
                )
            # Say whether it worked, so the brain doesn't report "done" on a click
            # that did nothing. Look a few times: GitHub swaps pages after ~1-2 s.
            # ponytail: a page slower than 2.5 s reads as unchanged.
            changed = False
            for _ in range(0 if GLIDE else 5):
                time.sleep(0.5)
                changed = [e.name for e in _snapshot(win, fresh=True)] != before
                if changed:
                    break
            new = _dialogs(win) - dialogs
            if new:  # e.g. Facebook's "Reel" opens Windows' file picker over the page
                return (
                    f"Clicked “{ctrl.name}”; a window “{sorted(new)[0]}” opened over the page. If "
                    "the user didn't ask for that, close it with desktop_keys esc."
                )
            if GLIDE:
                return f"Clicked “{ctrl.name}” in {win.Name}."
            where = f"{win.Name}, in the background" if behind else win.Name
            if args.get("seen") and not changed:  # a drawing: see what is new in it
                new = [e.name[:40] for e in _drawn(win) if e.name not in words][:8]
                return f"Clicked “{ctrl.name}” in {where}. " + (
                    f"New words there: {' | '.join(new)}."
                    if new
                    else "No words there changed; a colour or a picture may have."
                )
            return f"Clicked “{ctrl.name}” in {where}" + (
                "; the page changed. If that was all the user asked, stop and say so."
                if changed
                else ", but nothing on the page changed."
            )
    return f"Unknown desktop action {action}"


if __name__ == "__main__":  # read-only self-check: what's in the active window?
    import uiautomation as auto

    with auto.UIAutomationInitializerInThread():
        win = _window("")
        print("active window:", win.Name if win else None)
        print([e.name for e in _elements(win, 15)] if win else [])
        print(
            "press parse:",
            [k for k in ("f12", "ctrl+shift+i", "alt+f4")],
            "risky alt+f4:",
            "alt+f4" in _RISKY_KEYS,
        )
