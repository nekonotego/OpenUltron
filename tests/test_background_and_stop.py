"""Why: the user works in one window while Ultron works in another. It must not take
the mouse or the front window, never press twice, and stop or switch when told."""

import contextlib
import threading
import time
from types import SimpleNamespace as NS

import pytest

from tests.test_permissions import desktop  # noqa: F401  (faked Windows)
from ultron.server import ultron_brain as b


class Pattern:
    def __init__(self, log, name, value="", read_only=False, keeps=True):
        self.log, self.name, self.Value = log, name, value
        self.IsReadOnly, self.keeps, self.DefaultAction = read_only, keeps, "Press"

    def Invoke(self, waitTime):
        self.log.append("invoke")

    def Select(self, waitTime):
        self.log.append("select")

    def SetValue(self, v, waitTime):
        self.log.append("set")
        if self.keeps:
            self.Value = v


@pytest.fixture
def behind(desktop, monkeypatch):  # noqa: F811
    """ChatGPT (window 7) behind the window you work in (1)."""
    d = desktop
    win = NS(
        Name="ChatGPT",
        ClassName="x",
        NativeWindowHandle=7,
        BoundingRectangle=NS(left=0, top=0),
    )
    d.log, d.item, d.patterns = [], None, {}
    monkeypatch.setattr(d, "_window", lambda app: win)
    monkeypatch.setattr(d, "_held_window", lambda args: win)
    monkeypatch.setattr(d._user32, "IsIconic", lambda h: 0, raising=False)
    monkeypatch.setattr(d._user32, "GetForegroundWindow", lambda: 1, raising=False)
    monkeypatch.setattr(d, "focus", lambda h: d.log.append(f"focus {h}") or True)
    monkeypatch.setattr(d, "click_at", lambda *a, **k: d.log.append("mouse"))
    monkeypatch.setattr(d, "press", lambda k: d.log.append(f"key {k}"))
    monkeypatch.setattr(d, "_dialogs", lambda w: set())
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    monkeypatch.setattr(d, "_snapshot", lambda w, fresh=False, unnamed=False: [d.item])
    control = NS(GetPattern=lambda pid: d.patterns.get(pid))
    monkeypatch.setattr(d, "_handles", lambda w, el: [control])
    return d


def test_click_behind_uses_no_mouse_and_no_focus(behind):
    d = behind
    d.item = d._El("New chat", "Button", 50, 50, False)
    d.patterns = {d._INVOKE: Pattern(d.log, "invoke")}
    out = d.run("desktop_click", {"name": "New chat"}, "")
    assert "in the background" in out and d.log == ["invoke"]


def test_a_list_item_is_chosen_not_opened(behind):
    d = behind
    d.item = d._El("report.pdf", "ListItem", 50, 50, False)
    d.patterns = {d._INVOKE: Pattern(d.log, ""), d._SELECT: Pattern(d.log, "")}
    d.run("desktop_click", {"name": "report.pdf"}, "")
    d.run("desktop_click", {"name": "report.pdf", "double": True}, "")
    assert d.log == ["select", "invoke"]


def _borrowing(d, monkeypatch, busy=False):
    @contextlib.contextmanager
    def borrow(win, what):
        if busy:
            raise d._Busy(d._needs_front(what, win))
        d.log.append("borrow")
        yield
        d.log.append("give back")

    monkeypatch.setattr(d, "_borrow", borrow)


def test_no_way_in_the_background_borrows_the_front(behind, monkeypatch):
    d = behind
    d.item = d._El("Board", "Button", 50, 50, False)
    _borrowing(d, monkeypatch)
    d.run("desktop_click", {"name": "Board"}, "")
    assert d.log == ["borrow", "mouse", "give back"]


def test_the_front_is_not_taken_from_busy_hands(behind, monkeypatch):
    d = behind
    d.item = d._El("Board", "Button", 50, 50, False)
    _borrowing(d, monkeypatch, busy=True)
    assert d.run("desktop_click", {"name": "Board"}, "").startswith("Not done:")
    assert d.run("desktop_keys", {"keys": "f5"}, "").startswith("Not done:")
    assert d.log == []
    d.run("desktop_click", {"name": "Board", "front": True}, "")  # the user agreed
    assert d.log == ["focus 7", "mouse"]


def test_risky_click_still_asks_first(behind):
    d = behind
    d.item = d._El("发送", "Button", 50, 50, False)
    d.patterns = {d._INVOKE: Pattern(d.log, "")}
    held = d.run("desktop_click", {"name": "发送"}, "")
    assert "发送" in held["confirm"] and d.log == []
    assert "in the background" in d.execute(held["action"], held["args"])
    assert d.log == ["invoke"]


def test_typing_behind_adds_text_and_checks_it(behind):
    d = behind
    d.item = d._El("Message", "Edit", 50, 50, False)
    box = d.patterns[d._VALUE] = Pattern(d.log, "", value="草稿")
    out = d.run("desktop_type", {"text": "你好", "field": "Message"}, "")
    assert "in the background" in out and box.Value == "草稿你好"  # nothing overwritten
    d.patterns[d._VALUE] = Pattern(d.log, "", keeps=False)
    out = d.run("desktop_type", {"text": "你好", "field": "Message"}, "")
    assert out.startswith("Not done:")  # never claims text that didn't arrive
    assert "which field" in d.run("desktop_type", {"text": "x"}, "")
    assert d.typed == []


def test_keys_never_land_in_your_window(behind, monkeypatch):
    d = behind
    _borrowing(d, monkeypatch)
    # its focused field can't be seen from here, so Enter always asks
    assert "confirm" in d.run("desktop_keys", {"keys": "enter"}, "")
    assert "confirm" in d.run("desktop_keys", {"keys": "alt+f4"}, "")
    assert d.log == []
    d.run("desktop_keys", {"keys": "ctrl+k"}, "")
    assert d.log == ["borrow", "key ctrl+k", "give back"]


def test_a_menu_item_is_judged_by_its_own_name(behind, monkeypatch):
    d = behind
    d.item = d._El("发送", "Button", 50, 50, False)
    monkeypatch.setattr(d, "_right_click", lambda w, el, item, b: f"menu {item}")
    right = {"name": "发送", "right": True}
    assert d.run("desktop_click", right, "") == "menu "  # only opens the menu
    assert "confirm" in d.run("desktop_click", {**right, "menu": "删除"}, "")


def test_drags_that_could_move_or_delete_ask(behind, monkeypatch):
    d = behind
    _borrowing(d, monkeypatch)
    monkeypatch.setattr(d, "drag", lambda a, b: d.log.append(f"{a.name}>{b.name}"))
    monkeypatch.setattr(d, "_find", lambda w, n: d._El(n, "ListItem", 5, 5, False))
    cards = {"name": "Card one", "to_name": "Card two"}
    d.run("desktop_drag", cards, "")
    assert d.log == ["borrow", "Card one>Card two", "give back"]
    monkeypatch.setattr(d, "_snapshot", lambda w, **k: [])
    bin_ = d.run("desktop_drag", {"name": "a.txt", "to_name": "回收站"}, "")
    d._window("").ClassName = "CabinetWClass"  # File Explorer: a drop moves files
    assert "confirm" in bin_ and "confirm" in d.run("desktop_drag", cards, "")


def test_an_app_that_jumps_forward_is_put_back(behind, monkeypatch):
    d = behind
    d.item = d._El("New chat", "Button", 50, 50, False)
    front = [1, 7]
    monkeypatch.setattr(
        d._user32, "GetForegroundWindow", lambda: front.pop(0) if front else 7
    )
    d.patterns = {d._INVOKE: Pattern(d.log, "")}
    d.run("desktop_click", {"name": "New chat"}, "")
    assert d.log == ["invoke", "focus 1"]


def test_looking_on_its_own_never_opens_a_minimized_window(behind, monkeypatch):
    d = behind
    d.item = d._El("New chat", "Button", 50, 50, False)
    monkeypatch.setattr(d, "_unhide", lambda w: d.log.append("unhide"))
    monkeypatch.setattr(d, "_texts", lambda w: [])
    monkeypatch.setattr(d, "_drawn", lambda w: [])
    d.run("desktop_elements", {"app": "Edge", "peek": True}, "")
    assert d.log == []
    d.run("desktop_elements", {"app": "Edge"}, "")
    assert d.log == ["unhide"]


def test_without_its_eyes_it_says_what_to_do(behind, monkeypatch):
    """Updated but Setup not run again: names go on working, and you hear the reason."""
    d = behind
    d.item = d._El("New chat", "Button", 50, 50, False)
    monkeypatch.setattr(d, "_unhide", lambda w: None)
    monkeypatch.setattr(d, "_texts", lambda w: [])
    monkeypatch.setattr(d.importlib.util, "find_spec", lambda name: None)
    page = d.run("desktop_elements", {"app": "Edge"}, "")["page"]
    assert "New chat" in page["elements"][0] and "Setup Ultron" in page["not_read"]
    monkeypatch.setattr(d, "_find", lambda *a, **k: None)
    monkeypatch.setattr(d, "_bring_into_view", lambda *a: False)
    assert "Setup Ultron" in d.run("desktop_click", {"name": "下单"}, "")


# -- stop, and new instructions while it works --------------------------------------


@pytest.fixture
def busy(monkeypatch):
    """A brain that keeps pressing keys for as long as it is let."""
    ran = []

    def think(convo, *a, **k):
        if "joke" in convo[-1]["content"]:
            yield "Here is one."
            return {"content": "Here is one.", "tool_calls": None}
        n = len(ran)
        call = {"name": "desktop_keys", "arguments": '{"keys":"f%d"}' % n}
        return {"content": "", "tool_calls": [{"id": str(n), "function": call}]}

    def tool(conv, name, args, said=""):
        time.sleep(0.05)
        ran.append(said)
        return "Pressed"

    monkeypatch.setattr(b, "_chat_stream", think)
    monkeypatch.setattr(b, "_chat", lambda *a, **k: {"content": "end"})
    monkeypatch.setattr(b, "_run_tool", tool)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    monkeypatch.setattr(b, "_instant", lambda *a: None)
    said = []
    old = threading.Thread(
        target=lambda: said.extend(
            b.reply_stream("desktop", [{"role": "user", "content": "long job"}])
        )
    )
    old.start()
    while len(ran) < 2:
        time.sleep(0.005)
    return ran, old, said


@pytest.mark.parametrize("word", ["停", "stop", "止めて"])
def test_stop_ends_the_running_task(busy, word):
    ran, old, said = busy
    b._DRAFTS["voice"] = {"ts": time.time(), "kind": "pc", "say": "?"}
    # from another window than the task's: there is one mouse
    out = list(b.reply_stream("phone", [{"role": "user", "content": word}]))
    done = len(ran)
    old.join(timeout=2)
    assert out == [b.lang.stopped(word)] and not old.is_alive() and said == []
    assert len(ran) <= done + 1 < 12  # at most the step already under way
    assert b._DRAFTS == {}  # a later "yes" can't run what you stopped


def test_a_new_request_replaces_the_old_one(busy):
    ran, old, said = busy
    out = list(b.reply_stream("desktop", [{"role": "user", "content": "a joke"}]))
    old.join(timeout=2)
    assert "".join(out) == "Here is one." and not old.is_alive()
    assert said == [] and len(ran) <= 4


def test_pilot_lets_go_for_a_new_request(monkeypatch):
    from ultron.server import pilot_mode as p

    run = NS(why="")
    monkeypatch.setitem(p._NOW, "stop", run)
    b.stop_acting()
    assert run.why


def test_the_windows_calls_find_the_right_control(desktop, monkeypatch):  # noqa: F811
    """Same name twice on a page: the one at that place."""
    import sys

    def element(name, left, top, right, bottom):
        box = NS(left=left, top=top, right=right, bottom=bottom)
        return NS(CachedBoundingRectangle=box, name=name)

    hits = [element("a", 0, 0, 100, 20), element("b", 0, 500, 100, 520)]
    found = NS(Length=2, GetElement=lambda i: hits[i])
    asked = []
    iu = NS(
        CreateCacheRequest=lambda: NS(AddProperty=lambda p: None),
        RawViewCondition=None,
        CreatePropertyCondition=lambda *a: asked.append(a),
    )
    lib = NS(
        _AutomationClient=NS(instance=lambda: NS(IUIAutomation=iu)),
        Control=NS(CreateControlFromElement=lambda e: e),
    )
    monkeypatch.setattr(desktop.auto, "uiautomation", lib, raising=False)
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", lib)
    win = NS(Element=NS(FindAllBuildCache=lambda scope, cond, req: found))
    got = desktop._handles(win, desktop._El("Like", "Button", 50, 510, False))
    assert [c.name for c in got] == ["b"] and asked == [(30005, "Like")]


def test_misheard_app_names_are_fixed():
    """Found live: "打开ChatGPT" was heard as "打开XGBT", so nothing opened."""
    assert b._fix_heard("帮我打开XGBT。") == "帮我打开ChatGPT。"
    assert b._fix_heard("看看我的chat GPT吗") == "看看我的ChatGPT吗"
    assert b._fix_heard("打开克劳德") == "打开Claude"


def test_an_approved_step_that_could_not_run_says_so(monkeypatch):
    from ultron.server import pc_control

    monkeypatch.setattr(pc_control, "execute", lambda a, k: "Not done: x. Ask the user")
    draft = {"kind": "pc", "action": "x", "args": {}, "say": "?"}
    assert "还没做" in b._approved("t", draft, "好的")


# -- holes found by attacking it ----------------------------------------------------


@pytest.mark.parametrize("keys", ["Control+Return", "return", "shift+enter"])
def test_every_spelling_of_enter_asks(behind, keys):
    """ "control+return" was pressed without asking: only "ctrl+enter" was checked."""
    assert "confirm" in behind.run("desktop_keys", {"keys": keys}, "")


@pytest.mark.parametrize(
    "cls",
    ["ConsoleWindowClass", "#32770", "CabinetWClass", "CASCADIA_HOSTING_WINDOW_CLASS"],
)
def test_enter_that_runs_something_asks(behind, monkeypatch, cls):
    """A page could talk the model into Win+R, a command and Enter, with no yes."""
    d = behind
    monkeypatch.setattr(d, "_front", lambda: 7)  # it is the window in front
    d._window("").ClassName = cls
    d._window("").ProcessId = 0
    assert "confirm" in d.run("desktop_keys", {"keys": "enter"}, "")
    out = d.run("desktop_type", {"text": "dir\ndel x"}, "")
    assert out.startswith("Not typed") and d.typed == []  # a line break is an Enter


def test_opening_a_program_file_asks(behind):
    d = behind
    d.item = d._El("setup.exe", "ListItem", 50, 50, False)
    d.patterns = {d._INVOKE: Pattern(d.log, "")}
    click = {"name": "setup.exe", "double": True}
    assert "confirm" in d.run("desktop_click", click, "") and d.log == []


def test_an_item_that_needed_a_yes_is_never_pressed_instead(behind, monkeypatch):
    """A row and its Delete button share a centre: asked for the row, it could press
    whichever came first."""
    d = behind
    row = d._El("Report", "ListItem", 50, 50, False)
    bin_ = d._El("Delete", "Button", 52, 50, False)
    monkeypatch.setattr(d, "_snapshot", lambda *a, **k: [bin_, row])
    pressed = []
    monkeypatch.setattr(d, "_handles", lambda w, el: pressed.append(el.name) or [])
    d._press_behind(None, 50, 50, False, "Report")
    d._press_behind(None, 52, 50, False, "something seen")
    assert "Delete" not in pressed


def test_pointing_asks_by_the_real_name(behind, monkeypatch):
    d = behind
    d.item = d._El("Delete chat", "Button", 50, 50, False)
    monkeypatch.setattr(d, "_locate", lambda *a: (50, 50))
    held = d.run("desktop_point", {"target": "the red icon"}, "")
    assert "Delete chat" in held["confirm"] and d.log == []


def test_the_active_window_is_the_one_asked_about(desktop, monkeypatch):  # noqa: F811
    """You may switch windows between the question and your yes."""
    d = desktop
    seen = NS(Name="A", NativeWindowHandle=7, ClassName="x")
    monkeypatch.setattr(d, "_window", lambda app: seen)
    held = d.run("desktop_keys", {"keys": "alt+f4"}, "")["args"]
    monkeypatch.setattr(d, "_window", lambda app: NS(NativeWindowHandle=9))
    monkeypatch.setattr(d._user32, "IsWindow", lambda h: h == 7, raising=False)
    monkeypatch.setattr(d.auto, "ControlFromHandle", lambda h: h, raising=False)
    assert d._held_window(held) == 7
    monkeypatch.setattr(d._user32, "IsWindow", lambda h: False, raising=False)
    assert d.execute("keys", held) == "That window is gone."


def test_stop_reaches_a_step_waiting_for_your_hands(desktop, monkeypatch):  # noqa: F811
    d = desktop
    shell = NS(SHQueryUserNotificationState=lambda p: 0)
    monkeypatch.setattr(d.ctypes.windll, "shell32", shell, raising=False)
    monkeypatch.setattr(d._user32, "GetLastInputInfo", lambda p: 1, raising=False)
    monkeypatch.setattr(d._kernel32, "GetTickCount", lambda: 0, raising=False)
    monkeypatch.setattr(d.time, "sleep", lambda s: b.stop_acting())
    monkeypatch.setattr(d, "focus", lambda h: pytest.fail("took the front after stop"))
    win = NS(Name="A", NativeWindowHandle=7)
    with pytest.raises(d._Busy, match="Stopped"), d._borrow(win, "x"):
        pass
