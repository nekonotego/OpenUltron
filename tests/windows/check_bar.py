"""The info bar on a real Windows desktop: it shows beside the orb, never takes the
keyboard, and clicks go through it to whatever is underneath.

Run by .github/workflows/windows-hands.yml."""

import base64
import ctypes
import ctypes.wintypes
import io
import subprocess
import sys
import time
from types import SimpleNamespace

import uiautomation as auto
from PIL import ImageGrab

from ultron import orb_buttons
from ultron import ultron_desktop as desk
from ultron.server import desktop_control as hands

u32 = ctypes.windll.user32
FAILED = []


def check(name: str, ok: bool, info: object = "") -> None:
    print("ok  " if ok else "FAIL", name, info)
    if not ok:
        FAILED.append(name)


subprocess.Popen(["notepad"])
time.sleep(4)
front = u32.GetForegroundWindow()

app = SimpleNamespace(
    s={"widget": True, "caption": "center", "listening": True},
    state="idle",
    done=False,
    pilot="",
    activity={},
    level=0.0,
)
app.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
app.toggle_widget = lambda: None
TYPED: list[str] = []
app.mute = lambda off: app.s.update(listening=not off)
app.typed = TYPED.append
app.mouth = SimpleNamespace(
    you="", caption=[], speaking=False, last_spoke=0.0, asked=0.0
)
app.mouth.note, app.mouth.note_until = "", 0.0
w = desk.Widget(app)


def spin(secs: float) -> None:
    end = time.time() + secs
    while time.time() < end:
        w.root.update()
        time.sleep(0.02)


def box(win) -> tuple[int, int, int, int]:  # noqa: ANN001
    r = ctypes.wintypes.RECT()  # Windows' own answer, not Tk's memory of it
    u32.GetWindowRect(u32.GetParent(win.winfo_id()), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def photo(name: str) -> None:
    x0, y0, x1, y1 = box(w.bar)
    img = ImageGrab.grab((x0 - 20, y0 - 50, x1 + 130, y1 + 60))
    out = io.BytesIO()
    img.save(out, "PNG")
    print(f"IMG {name} {base64.b64encode(out.getvalue()).decode()}")


def who() -> str:
    c = auto.ControlFromHandle(u32.GetForegroundWindow())
    return f"{c.Name if c else None!r} (orb {hex(u32.GetParent(w.win.winfo_id()))})"


spin(4)
# Making the orb takes the front once, when Ultron starts. That isn't tested here.
u32.keybd_event(0x12, 0, 0, 0)  # Alt lets this script give Notepad the front
u32.SetForegroundWindow(front)
u32.keybd_event(0x12, 0, 2, 0)
spin(1)
check("Notepad in front", u32.GetForegroundWindow() == front, who())
check("nothing to say, nothing shown", not w.bar.winfo_viewable())

now = time.time()
app.activity = {"state": "working", "text": "在 ChatGPT 里点击「New chat」", "step": 3}
app.activity |= {"since": now, "took": 0.0}
spin(1.5)
bar, orb = box(w.bar), box(w.win)
check("shown while working", bool(w.bar.winfo_viewable()), bar)
sw, sh = w.root.winfo_screenwidth(), w.root.winfo_screenheight()
check("on the screen", 0 <= bar[0] and bar[2] <= sw and bar[3] <= sh, (sw, sh))
check("beside the orb, not over it", bar[2] <= orb[0] or bar[0] >= orb[2], orb)
check("the keyboard stays where it was", u32.GetForegroundWindow() == front, who())
photo("working")

mid = ((bar[0] + bar[2]) // 2, (bar[1] + bar[3]) // 2)
under = auto.ControlFromPoint(*mid)
mine = u32.GetParent(w.bar.winfo_id())
check(
    "clicks go through it",
    u32.WindowFromPoint(ctypes.wintypes.POINT(*mid)) not in (mine, w.bar.winfo_id()),
    under,
)

app.activity = {"state": "waiting", "text": "等您同意", "step": 4, "since": now}
app.activity["took"] = 9.0
spin(0.6)
photo("waiting")
check("still not in front", u32.GetForegroundWindow() == front, who())
check("stays beside the orb when shorter", 0 < orb[0] - box(w.bar)[2] < 20, box(w.bar))

w.win.geometry(f"+20+{orb[1]}")  # you dragged the orb to the left edge
app.activity["step"] = 5
spin(0.6)
moved = box(w.bar)[0] - box(w.win)[2]
check("moves to the side with room", 0 < moved < 20, box(w.bar))

app.s["widget"] = False  # orb hidden: above the clock
app.activity["step"] = 6
spin(0.6)
app.activity["step"] = 7
spin(0.6)
check("orb hidden: bottom right", box(w.bar)[2] > sw - 60, box(w.bar))

app.pilot = "looking"
spin(0.6)
check("Pilot's own pill instead", not w.bar.winfo_viewable())
app.pilot = ""
app.activity = {"state": "", "text": "", "step": 0, "since": 0.0, "took": 0.0}
spin(0.6)
check("gone when it's over", not w.bar.winfo_viewable())

# the caption: your words and Ultron's answer, while its window isn't in view
check("no caption without an answer", not w.cap.winfo_viewable())
app.mouth.you, app.mouth.asked = "帮我查一下 16GB 的内存多少钱", time.time()
spin(0.6)
check("caption: what it heard, at once", bool(w.cap.winfo_viewable()), box(w.cap))
app.mouth.caption = ["BIWIN 的 16GB 最便宜，32,230 日元，有库存。", "要我填进表格吗？"]
app.mouth.speaking = True
spin(0.6)
cap = box(w.cap)
middle = abs((cap[0] + cap[2]) - sw) < 8 and abs((cap[1] + cap[3]) - sh) < 8
check("caption in the middle", middle, (cap, sw, sh))
check("the keyboard stays", u32.GetForegroundWindow() == front, who())
mid = ctypes.wintypes.POINT((cap[0] + cap[2]) // 2, (cap[1] + cap[3]) // 2)
mine = (u32.GetParent(w.cap.winfo_id()), w.cap.winfo_id())
check("clicks go through it", u32.WindowFromPoint(mid) not in mine)
img, out = ImageGrab.grab(), io.BytesIO()
img.save(out, "PNG")
print(f"IMG caption {base64.b64encode(out.getvalue()).decode()}")
app.s["caption"] = "bottom"
spin(0.6)
check("caption at the bottom", box(w.cap)[3] > sh * 0.8, box(w.cap))
app.mouth.speaking, app.mouth.last_spoke = False, time.time()
spin(3.6)
check("gone after the last word", not w.cap.winfo_viewable())
real, desk.hud_in_view = desk.hud_in_view, lambda: True
app.mouth.speaking = True
spin(0.6)
check("not while Ultron's window shows it", not w.cap.winfo_viewable())
check("no Ultron window here", real() is False)
app.mouth.speaking, app.mouth.last_spoke, app.mouth.asked = False, 0.0, 0.0
app.mouth.note, app.mouth.note_until = "可以说话了。", time.time() + 1.5
spin(0.6)
check("can it hear you: also over its window", bool(w.cap.winfo_viewable()))
cap = box(w.cap)
corner = cap[0] > sw / 2 and sw - 60 < cap[2] <= sw and cap[3] < sh * 0.25
check("in the top right corner, out of the way", corner, (cap, sw, sh))
spin(1.5)
check("that line goes by itself", not w.cap.winfo_viewable())
app.s["caption"] = "off"
app.mouth.note_until = time.time() + 1.5
spin(0.6)
check("also with the answers off", bool(w.cap.winfo_viewable()))
app.s["caption"] = "center"
spin(1.5)

# the buttons under the orb, pressed with the real mouse; and the real keyboard
app.s["widget"] = True
spin(1)


def picture(name: str) -> None:
    out = io.BytesIO()
    ImageGrab.grab().save(out, "PNG")
    print(f"IMG {name} {base64.b64encode(out.getvalue()).decode()}")


def push(button: str) -> None:
    left, top, _, _ = box(w.win)
    y = orb_buttons.H * w.pill_k / 2
    spots = [
        x for x in range(w.SIZE) if orb_buttons.hit(x, y, w.SIZE, w.pill_k) == button
    ]
    x = left + spots[len(spots) // 2]
    u32.SetCursorPos(x, round(top + w.SIZE + w.LABEL_H + y))
    for flag in (2, 4):
        u32.mouse_event(flag, 0, 0, 0, 0)
        spin(0.1)
    spin(0.5)


u32.SetForegroundWindow(front)
push("mic")
check("mute button", app.s["listening"] is False)
check("the keyboard stays", u32.GetForegroundWindow() == front, who())
picture("muted")
# You begin to talk: the orb must show it at once, not when the answer comes.
app.level, began = 0.8, time.time()
while not w.canvas.itemcget(w.ring, "image") and time.time() - began < 3:
    spin(0.02)
took = time.time() - began
check("the orb lights up while you talk", took < 0.2, f"{took * 1000:.0f} ms")
picture("talking")
app.level = 0.0
spin(0.2)
check("and goes calm again", not w.canvas.itemcget(w.ring, "image"))
push("mic")
check("and on again", app.s["listening"] is True)
push("type")
check("the line to type in is open", w.box is not None)
hands.type_text("现在几点 now")
spin(0.5)
picture("typing")
hands.press("enter")
spin(0.5)
check("Enter sends what was typed", TYPED == ["现在几点 now"], TYPED)
check("and it closes", w.box is None)
check("your window has the keyboard again", u32.GetForegroundWindow() == front, who())
push("type")
hands.press("esc")
spin(0.5)
check("Esc closes it", w.box is None and len(TYPED) == 1)

print(f"\n{len(FAILED)} failed: {FAILED}" if FAILED else "\nall passed")
sys.exit(bool(FAILED))
