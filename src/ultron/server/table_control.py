"""Read and fill cells of a spreadsheet open in a window (Google Sheets, Excel,
LibreOffice): their cells are a drawing, without names Windows could give.

The name box (the small field that shows "A1") takes you to a range; the block is
pasted in one go and copied back to see what is really there. Your clipboard is put
back. Behind other windows the front is borrowed for a few seconds (_borrow)."""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as w
import re
import time
from typing import Any

MAX_CELLS = 2000
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "desktop_table",
            "description": "Read or fill cells of a spreadsheet the user has open "
            "(Google Sheets, Excel). To read, give only range (like A1:D20). To fill, "
            "give the top left cell as range and all rows at once; formulas start with "
            "=. Never fill a table click by click.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string", "description": "The window's title"},
                    "range": {"type": "string", "description": "A1, or A1:D20"},
                    "rows": {
                        "type": "array",
                        "items": {"type": "array", "items": {"type": "string"}},
                    },
                },
                "required": ["range"],
            },
        },
    }
]
NAMES = {"desktop_table"}
_REF = re.compile(r"^\$?([A-Z]{1,3})\$?(\d{1,7})(?::\$?([A-Z]{1,3})\$?(\d{1,7}))?$")
# Formulas that reach the internet or other programs: a page could have asked for one.
_REACHES_OUT = re.compile(
    r"\b(IMPORT\w+|WEBSERVICE|FILTERXML|HYPERLINK|IMAGE|GOOGLEFINANCE|RTD|DDE|CALL|EXEC"
    r"|QUERY)\s*\(|\|",
    re.I,
)


def _column(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n


def _letters(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def area(ref: str, rows: list[list[str]] | None) -> tuple[str, int, int] | None:
    """(range as "B2:C5", its height, its width), or None when *ref* isn't one."""
    m = _REF.match(ref.strip().upper())
    if not m:
        return None
    col, row = _column(m[1]), int(m[2])
    if rows:
        high, wide = len(rows), max(len(r) for r in rows)
    else:
        high = int(m[4] or row) - row + 1
        wide = _column(m[3] or m[1]) - col + 1
    if row < 1 or high < 1 or wide < 1 or high * wide > MAX_CELLS:
        return None
    end = f"{_letters(col + wide - 1)}{row + high - 1}"
    start = f"{m[1]}{row}"
    return start if start == end else f"{start}:{end}", high, wide


def as_text(rows: list[list[str]], wide: int) -> str:
    """Rows as spreadsheets paste them. A tab or line break would move cells."""
    clean = [
        [" ".join(str(c).split()) for c in r] + [""] * (wide - len(r)) for r in rows
    ]
    return "\r\n".join("\t".join(r) for r in clean)


def as_rows(text: str) -> list[list[str]]:
    lines = text.replace("\r\n", "\n").rstrip("\n").split("\n")
    return [[c.strip() for c in line.split("\t")] for line in lines]


# -- the clipboard -----------------------------------------------------------------

_u32, _k32 = ctypes.windll.user32, ctypes.windll.kernel32
_u32.GetClipboardData.restype = w.HANDLE
_u32.GetClipboardData.argtypes = [w.UINT]
_u32.SetClipboardData.restype = w.HANDLE
_u32.SetClipboardData.argtypes = [w.UINT, w.HANDLE]
_u32.OpenClipboard.argtypes = [w.HWND]
_k32.GlobalAlloc.restype = w.HGLOBAL
_k32.GlobalAlloc.argtypes = [w.UINT, ctypes.c_size_t]
_k32.GlobalLock.restype = ctypes.c_void_p
_k32.GlobalLock.argtypes = _k32.GlobalUnlock.argtypes = [w.HGLOBAL]
_TEXT = 13  # CF_UNICODETEXT


@contextlib.contextmanager
def _clipboard(owner: int = 0):
    for _ in range(40):  # another program may hold it for a moment
        if _u32.OpenClipboard(owner or None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("another program is using the clipboard")
    try:
        yield
    finally:
        _u32.CloseClipboard()


def _get() -> str | None:
    """The clipboard's text; None when it holds something else (a picture, files)."""
    with _clipboard():
        h = _u32.GetClipboardData(_TEXT)
        if not h:
            return None if _u32.CountClipboardFormats() else ""
        p = _k32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            _k32.GlobalUnlock(h)


def _set(text: str) -> None:
    make = _u32.CreateWindowExW
    make.restype = w.HWND
    owner = make(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        with _clipboard(owner):
            _u32.EmptyClipboard()
            data = (text + "\0").encode("utf-16-le")
            h = _k32.GlobalAlloc(2, len(data))
            ctypes.memmove(_k32.GlobalLock(h), data, len(data))
            _k32.GlobalUnlock(h)
            _u32.SetClipboardData(_TEXT, h)
            # not into Windows' clipboard history, nor to your other devices
            private = _u32.RegisterClipboardFormatW(
                "ExcludeClipboardContentFromMonitorProcessing"
            )
            _u32.SetClipboardData(private, _k32.GlobalAlloc(2, 1))
    finally:
        _u32.DestroyWindow(owner)


# -- in the window ------------------------------------------------------------------


def _name_box(win: Any) -> tuple[Any, str] | None:
    """The field that shows which cell is selected, known by what it shows."""
    from ultron.server import desktop_control as d

    for el in d._snapshot(win, fresh=True, unnamed=True):
        if el.type not in ("Edit", "ComboBox") or el.w > 400:
            continue
        for c in d._handles(win, el):
            p = c.GetPattern(d._VALUE)
            if p is not None and _REF.match(str(p.Value or "").strip().upper()):
                return el, str(p.Value).strip()
    return None


def _select(win: Any, ref: str) -> None:
    from ultron.server import desktop_control as d

    box = _name_box(win)
    if box is None:
        raise RuntimeError("the cell box disappeared")
    d.click_at(box[0].x, box[0].y)
    time.sleep(0.15)
    d.press("ctrl+a")
    d.type_text(ref)
    d.press("enter")
    time.sleep(0.3)


def _copy(win: Any, ref: str) -> list[list[str]]:
    """What the cells show now."""
    from ultron.server import desktop_control as d

    _select(win, ref)
    n = _u32.GetClipboardSequenceNumber()
    d.press("ctrl+c")
    for _ in range(40):
        time.sleep(0.05)
        if _u32.GetClipboardSequenceNumber() != n:
            time.sleep(0.1)
            return as_rows(_get() or "")
    raise RuntimeError("copying the cells gave nothing")


def _filled(rows: list[list[str]]) -> int:
    return sum(bool(c) for r in rows for c in r)


def run(name: str, args: dict[str, Any], said: str) -> Any:  # noqa: ARG001
    rows = args.get("rows") or None
    if rows and not all(isinstance(r, list) and r for r in rows):
        return "rows must be a list of rows, each a list of cells."
    where = area(str(args.get("range", "")), rows)
    if where is None:
        return f"Give a range like A1 or A1:D20, {MAX_CELLS} cells at most."
    return _do({"app": args.get("app", ""), "range": where[0], "rows": rows})


def execute(action: str, args: dict[str, Any]) -> Any:  # noqa: ARG001
    """After a yes. It may end in another question (the cells turned out to be full)."""
    return _do(args)


def _ask(question: str, args: dict[str, Any], flag: str) -> dict[str, Any]:
    return {
        "confirm": question + " Say yes to go on, or cancel.",
        "action": "table",
        "args": {**args, flag: True},
    }


def _do(args: dict[str, Any]) -> Any:
    import uiautomation as auto

    from ultron.server import desktop_control as d

    with auto.UIAutomationInitializerInThread():
        win = d._held_window(args)
        if win is None:
            return f"I can't see a window for {args['app']}. Is it open?"
        args = {**args, **d._hold(win, args)}
        behind = d._behind(win, args)
        if behind:
            d._unhide(win)
        if _name_box(win) is None:
            return (
                f"I see no spreadsheet in {win.Name}: no box shows the selected cell. "
                "Is a sheet open, and not a cell being edited?"
            )
        cells = [str(c) for r in args.get("rows") or [] for c in r]
        odd = [c for c in cells if c[:1] in "=+@" and _REACHES_OUT.search(c)]
        if odd and not args.get("reach"):
            ask = (
                f"The formula “{odd[0][:80]}” can reach the internet or other programs."
            )
            return _ask(ask, args, "reach")
        if (old := _get()) is None and not args.get("drop"):
            ask = (
                "You have a picture or files on the clipboard, which this would remove."
            )
            return _ask(ask, args, "drop")
        try:
            with (
                d._borrow(win, "working in the sheet")
                if behind
                else contextlib.nullcontext()
            ):
                if not behind:
                    d.focus(win.NativeWindowHandle)
                try:
                    return _work(win, args)
                finally:
                    d.press("esc")  # the copied cells' moving border
                    if old is not None:
                        _set(old)
        except d._Busy as busy:
            return str(busy)


def _work(win: Any, args: dict[str, Any]) -> Any:
    from ultron.server import desktop_control as d

    ref, rows = args["range"], args.get("rows")
    before = _copy(win, ref)
    if not rows:
        return {"untrusted": "a sheet", "data": {"range": ref, "cells": before}}
    if _filled(before) and not args.get("over"):
        some = ", ".join(c for r in before for c in r if c)[:120]
        ask = f"{ref} in {win.Name} already holds: {some}. I would replace it."
        return _ask(ask, args, "over")
    high, wide = len(rows), max(len(r) for r in rows)
    _select(win, ref.split(":")[0])
    _set(as_text(rows, wide))
    d.press("ctrl+v")
    time.sleep(0.8 + high * wide / 500)
    if d._exe(win) == "soffice.bin" and _u32.GetForegroundWindow() != (
        win.NativeWindowHandle
    ):  # LibreOffice asks how to split pasted text; by tabs is already chosen
        d.press("enter")
        time.sleep(1)
    now = _copy(win, ref)
    want = [
        (i, j)
        for i, r in enumerate(rows)
        for j, c in enumerate(r)
        if " ".join(str(c).split())
    ]
    missing = [
        f"{_letters(_column(_REF.match(ref)[1]) + j)}{int(_REF.match(ref)[2]) + i}"
        for i, j in want
        if i >= len(now) or j >= len(now[i]) or not now[i][j]
    ]
    if missing:
        return (
            f"Not all of it arrived in {win.Name}: empty are {', '.join(missing[:8])}. "
            "Tell the user plainly, and that Ctrl+Z undoes it."
        )
    shows = " | ".join(", ".join(r) for r in now)[:600]
    return f"Filled {ref} in {win.Name}, and checked. The cells now show: {shows}"
