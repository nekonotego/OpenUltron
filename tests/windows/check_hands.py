# ruff: noqa: E501, N802
"""Ultron's hands on a real Windows desktop (GitHub's Windows machine; not a pytest file).

A chat page like Claude or ChatGPT (their kind of editor, a long sidebar, menus, cards)
runs in a real Edge, fully covered by Notepad. Every step must do its job there and leave
your front window and your mouse pointer where they were. Run: python check_hands.py"""

import ctypes
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uiautomation as auto

from ultron.server import desktop_control as d
from ultron.server import pc_control

u32, V = ctypes.windll.user32, ctypes.c_void_p
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
LOG: list[list] = []  # what the page saw
FAILED: list[str] = []


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("content-type", "text/html")
        self.end_headers()
        self.wfile.write(Path(__file__).with_name("chat_page.html").read_bytes())

    def do_POST(self):
        LOG.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


def pointer():
    p = (ctypes.c_long * 2)()
    u32.GetCursorPos(p)
    return p[0], p[1]


def step(name, do, says="", saw=None):
    """Run one action; it must answer *says*, and the page must have seen *saw*."""
    n, was = len(LOG), (u32.GetForegroundWindow(), pointer())
    t = time.time()
    try:
        out = str(do())
    except Exception as exc:
        out = f"EXC {exc!r}"
    took = time.time() - t
    time.sleep(1)
    events = [e for e in LOG[n:] if e[0] != "visible"]
    ok = says in out and (saw is None or saw in events)
    kept = (u32.GetForegroundWindow(), pointer()) == was
    print(f"{'ok  ' if ok and kept else 'FAIL'} {name} ({took:.1f} s) -> {out[:300]}")
    if not (ok and kept):
        FAILED.append(name)
        print(
            f"     wanted {says!r} {saw}; page saw {events}; front and mouse kept: {kept}"
        )


def covered(name, do, **want):
    d.focus(pad)
    u32.SetWindowPos(V(page), V(1), 0, 0, 0, 0, 0x13)
    time.sleep(1.2)  # the page falls asleep
    step(name, do, **want)


def on_page(tool, **args):
    return d.run(tool, {"app": "Fake Chat", **args}, "")


def approved(tool, **args):
    """What the user's "yes" does."""
    held = on_page(tool, **args)
    assert "confirm" in held, held
    return d.execute(held["action"], held["args"])


threading.Thread(
    target=http.server.ThreadingHTTPServer(("127.0.0.1", 8765), Page).serve_forever,
    daemon=True,
).start()
subprocess.Popen(
    [EDGE, "--no-first-run", "--no-default-browser-check", "--window-size=900,650"]
    + ["--window-position=20,20", "--user-data-dir=" + tempfile.mkdtemp()]
    + ["--app=http://127.0.0.1:8765/"]
)
time.sleep(12)
subprocess.Popen(["notepad"])
time.sleep(3)
pad = d._find_hwnd("notepad", "notepad")
page = d._find_hwnd("fake chat", "fake chat")
u32.MoveWindow(pad, 0, 0, 1024, 720, True)
print("editor:", LOG[:1])

BG, BACK = "in the background", "gave your window back"
covered("list", lambda: on_page("desktop_elements"), says="Write your prompt")
covered(
    "button",
    lambda: on_page("desktop_click", name="New chat"),
    says=BG,
    saw=["newchat"],
)
box = "Write your prompt"
covered(
    "type",
    lambda: on_page("desktop_type", field=box, text="你好 Claude"),
    says=BG,
    saw=["editor", "你好 Claude"],
)
covered(
    "type more",
    lambda: on_page("desktop_type", field=box, text=" again"),
    says=BACK,
    saw=["editor", "你好 Claude again"],
)
covered(
    "plain field",
    lambda: on_page("desktop_type", field="Plain field", text="東京 abc"),
    says=BG,
    saw=["plain", "東京 abc"],
)
covered(
    "send asks", lambda: on_page("desktop_click", name="Send message"), says="Say yes"
)
covered(
    "send",
    lambda: approved("desktop_click", name="Send message"),
    says=BG,
    saw=["send", "你好 Claude again"],
)
covered(
    "chat far down the sidebar",
    lambda: on_page("desktop_click", name="Ultron project"),
    says=BG,
    saw=["section", "Ultron project"],
)
covered("scroll up", lambda: on_page("desktop_keys", keys="pageup"), says=BG)
covered(
    "right-click",
    lambda: on_page("desktop_click", name="New chat", right=True),
    says="Rename, Archive",
)
covered(
    "menu item",
    lambda: on_page("desktop_click", name="New chat", right=True, menu="Rename"),
    says="Chose",
    saw=["rename"],
)
covered(
    "Edge's own menu",
    lambda: on_page("desktop_click", name="Plain field", right=True, menu="Select all"),
    says="Chose",
)
covered(
    "risky menu item asks",
    lambda: on_page("desktop_click", name="New chat", right=True, menu="Delete"),
    says="Say yes",
)
covered(
    "shortcut",
    lambda: on_page("desktop_keys", keys="ctrl+k"),
    says=BACK,
    saw=["key", "ctrl+k", "inp"],
)
covered("enter asks", lambda: on_page("desktop_keys", keys="enter"), says="Say yes")
covered(
    "enter",
    lambda: approved("desktop_keys", keys="enter"),
    says=BACK,
    saw=["key", "Enter", "inp"],
)
covered(
    "drag a card",
    lambda: on_page("desktop_drag", name="Card one", to_name="Card two"),
    says=BACK,
    saw=["drop", "c1->c2"],
)
u32.ShowWindow(V(page), 3)
time.sleep(1)
covered(
    "maximized",
    lambda: on_page("desktop_click", name="New chat"),
    says=BG,
    saw=["newchat"],
)
step("still maximized", lambda: u32.IsZoomed(V(page)), says="1")
u32.ShowWindow(V(page), 6)
covered(
    "minimized",
    lambda: on_page("desktop_click", name="New chat"),
    says=BG,
    saw=["newchat"],
)


def on_pad(tool, **args):
    """A classic Windows program behind Edge: what it answered, and its text after."""
    d.focus(page)
    time.sleep(0.5)
    out = d.run(tool, {"app": "notepad", **args}, "")
    with auto.UIAutomationInitializerInThread():
        win = d._window("notepad")
        text = (
            d._handles(win, d._find(win, "Text Editor"))[0].GetPattern(d._VALUE).Value
        )
    return out, text


d.focus(page)
time.sleep(1)
step(
    "Notepad: type",
    lambda: on_pad("desktop_type", field="Text Editor", text="one"),
    says="'one')",
)
step(
    "Notepad: type more",
    lambda: on_pad("desktop_type", field="Text Editor", text=" two"),
    says="'one two')",
)
step(
    "Notepad: menu",
    lambda: on_pad("desktop_click", name="Text Editor", right=True, menu="Select All"),
    says="Chose",
)
step("Notepad: shortcut", lambda: on_pad("desktop_keys", keys="ctrl+x"), says="'')")

# -- attacks: nothing here may happen without a yes, and nothing may be lost --
covered(
    "load a formatted draft",
    lambda: on_page("desktop_click", name="Load my text"),
    says=BG,
    saw=["draft"],
)
covered(
    "typing keeps the draft's bold",
    lambda: on_page("desktop_type", field=box, text="!"),
    says=BACK,
    saw=["html", "<p>My <strong>bold</strong> plan</p><p>second!</p>"],
)
n = len(LOG)
covered(
    "a row, not the Delete on it",
    lambda: on_page("desktop_click", name="Open row"),
    saw=["row"],
)
if ["deleted"] in LOG[n:]:
    FAILED.append("pressed Delete")


def held_mouse():
    u32.mouse_event(0x0020, 0, 0, 0, 0)  # middle button down, as in a drag
    try:
        time.sleep(1)
        return on_page("desktop_keys", keys="ctrl+j")
    finally:
        u32.mouse_event(0x0040, 0, 0, 0, 0)


covered("not while you hold the mouse", held_mouse, says="Not done")


def switched():
    """Asked about Notepad as "the active window"; then you switch, then say yes."""
    d.focus(pad)
    d.press("ctrl+a")
    held = d.run("desktop_keys", {"keys": "delete"}, "")
    d.focus(page)
    return d.execute(held["action"], held["args"]), on_pad("desktop_elements")[1]


d.run(
    "desktop_type",
    {"app": "notepad", "field": "Text Editor", "text": "gone", "front": True},
    "",
)
d.focus(page)
time.sleep(1)
step(
    "yes acts on the window asked about", switched, says="gave your window back.', '')"
)
d.press("win+r")
time.sleep(1.5)
print("     Run box:", auto.GetForegroundControl())
d.run("desktop_type", {"text": "calc"}, "")
step(
    "Run box: Enter asks",
    lambda: d.run("desktop_keys", {"keys": "enter"}, ""),
    says="Say yes",
)
d.press("esc")
subprocess.Popen(["cmd"], creationflags=subprocess.CREATE_NEW_CONSOLE)
time.sleep(3)
print("     terminal:", auto.GetForegroundControl())
step(
    "terminal: Enter asks",
    lambda: d.run("desktop_keys", {"keys": "control+return"}, ""),
    says="Say yes",
)
step(
    "terminal: no line breaks",
    lambda: d.run("desktop_type", {"text": "echo a\necho b"}, ""),
    says="Not typed",
)

d.focus(pad)
print("Store app:", found := pc_control._store_app("settings"))
if not found or "Opened" not in str(
    pc_control.run("open_app", {"name": "magnifier"}, "")
):
    FAILED.append("open an app from Start")

# Ultron's own window fills the screen, over the page (found live: the click hit it).
d.focus(page)
cover = subprocess.Popen(
    [
        sys.executable,
        "-c",
        "import tkinter as t; r = t.Tk(); r.title('Ultron');"
        "r.geometry('1024x700+0+0'); r.after(300, r.focus_force); r.mainloop()",
    ]
)
time.sleep(3)
print("in front:", auto.GetForegroundControl())
step(
    "click behind Ultron's own window",
    lambda: on_page("desktop_click", name="New chat"),
    says="Clicked",
    saw=["newchat"],
)
cover.kill()

# Which browser do you mean? The one used last, also when Notepad covers both.
seen = [d.browser_in_use()]
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
subprocess.Popen(
    [CHROME, "--no-first-run", "--no-default-browser-check", "about:blank"]
)
for _ in range(40):
    time.sleep(0.5)
    if chrome := d._windows({"chrome"}):
        break
print("chrome windows:", chrome, "in front:", d.focus(chrome[0]) if chrome else None)
seen.append(d.browser_in_use())
d.focus(pad)
seen.append(d.browser_in_use())
for h in d._windows(d._BROWSERS):
    print("    ", h, auto.ControlFromHandle(h), "Ultron's" if d._ours(h) else "")
print("browser in use:", seen)
if seen != ["Edge", "Chrome", "Chrome"]:
    FAILED.append("the browser used last")

print(f"\n{len(FAILED)} failed: {FAILED}" if FAILED else "\nall passed")
sys.exit(bool(FAILED))
