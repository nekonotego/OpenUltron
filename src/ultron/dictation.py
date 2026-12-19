"""Global dictation: speak instead of typing, into whatever box has focus.

Ctrl+Alt+Space turns it on and off (tray menu too). While on, Ultron does not answer:
each thing you say is typed where your cursor is, in whichever of your languages you
spoke. Typed as keystrokes, so your clipboard is untouched. It never presses Enter, so
nothing is sent by itself, and it refuses to type into a password box it can detect.
Design idea from other assistants, written here from scratch.

ULTRON_DICTATION=0 turns the hotkey off.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import threading
from ctypes import wintypes

log = logging.getLogger("ultron.dictation")

MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
VK_SPACE, WM_HOTKEY = 0x20, 0x0312
ES_PASSWORD, GWL_STYLE = 0x20, -16
INPUT_KEYBOARD, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 1, 0x2, 0x4


def enabled() -> bool:
    return os.environ.get("ULTRON_DICTATION", "1").strip() not in ("0", "off", "no")


def start_hotkey(on_toggle) -> None:
    """Ctrl+Alt+Space calls on_toggle() (on its own thread, Windows only)."""
    if os.name != "nt" or not enabled():
        return

    def loop() -> None:
        user32 = ctypes.windll.user32
        # Ctrl+Alt+Space first; if another app (often an input method) has it,
        # Ctrl+Alt+D. Found live: Ctrl+Alt+Space was taken.
        for vk, name in ((VK_SPACE, "Ctrl+Alt+Space"), (0x44, "Ctrl+Alt+D")):
            if user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk):
                log.info("Dictation hotkey: %s", name)
                break
            log.warning("Dictation hotkey %s is taken by another app", name)
        else:
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    on_toggle()
                except Exception:
                    log.warning("Dictation toggle failed", exc_info=True)

    threading.Thread(target=loop, name="ultron-dictation-hotkey", daemon=True).start()


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def password_focused() -> bool:
    """A classic Windows password box has focus. (Browser password fields can't be
    seen from outside the browser; there, it's up to you.)"""
    user32 = ctypes.windll.user32
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not user32.GetGUIThreadInfo(0, ctypes.byref(info)) or not info.hwndFocus:
        return False
    style = user32.GetWindowLongW(info.hwndFocus, GWL_STYLE)
    cls = ctypes.create_unicode_buffer(32)
    user32.GetClassNameW(info.hwndFocus, cls, 32)
    return bool(style & ES_PASSWORD) and "edit" in cls.value.lower()


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def clean(text: str, after_latin: bool) -> str:
    """One line, no Enter; a space before Latin text that follows earlier Latin text."""
    text = re.sub(r"[\r\n]+", " ", text).strip()
    if text and after_latin and re.match(r"[A-Za-zÀ-ÿ0-9¿¡]", text):
        text = " " + text
    return text


def type_text(text: str) -> bool:
    """Type text as Unicode keystrokes into the focused window. False if refused."""
    if os.name != "nt" or not text:
        return False
    if password_focused():
        log.info("Dictation: not typing into a password box")
        return False
    events = []
    units = text.encode("utf-16-le")
    for i in range(0, len(units), 2):
        code = int.from_bytes(units[i : i + 2], "little")
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            events.append(
                _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code, flags, 0, 0))
            )
    arr = (_INPUT * len(events))(*events)
    sent = ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    return sent == len(events)
