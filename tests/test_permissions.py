"""Why: the user reads permissions.zh.md to decide what to trust Ultron with. A tool
missing from it, or a rule it states that the code doesn't keep, is a false promise."""

import contextlib
import ctypes
import importlib
import re
import sys
import types
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from ultron import permissions
from ultron.server import (
    assistant_tools,
    browser_control,
    bugbounty,
    pc_control,
    self_dev,
    sentinel_mode,
    ultron_brain,
)


@pytest.fixture
def desktop(monkeypatch):
    """The real desktop_control with Windows faked, never the real mouse."""
    auto = types.ModuleType("uiautomation")
    auto.UIAutomationInitializerInThread = contextlib.nullcontext
    auto.GetFocusedControl = lambda: None
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    if not hasattr(ctypes, "windll"):
        monkeypatch.setattr(
            ctypes,
            "windll",
            NS(user32=MagicMock(), kernel32=MagicMock()),
            raising=False,
        )
    name = "ultron.server.desktop_control"
    had = sys.modules.pop(name, None)
    d = importlib.import_module(name)
    monkeypatch.setattr(d, "focus", lambda h: True)
    monkeypatch.setattr(d, "_front", lambda: 1)  # the window in these tests
    monkeypatch.setattr(d, "aim", lambda e: None)
    monkeypatch.setattr(d, "click_at", lambda *a, **k: None)
    d.typed, d.auto = [], auto
    monkeypatch.setattr(d, "type_text", lambda t, newline="": d.typed.append(t))
    yield d
    sys.modules.pop(name, None)
    if had is not None:
        sys.modules[name] = had
    else:
        import ultron.server

        if getattr(ultron.server, "desktop_control", None) is d:
            del ultron.server.desktop_control


def test_every_tool_is_documented(desktop):
    from ultron.server import table_control, web_reader

    listed = set(re.findall(r"`([a-z_]+)`", permissions.text()))
    tools = {t["function"]["name"] for t in ultron_brain.TOOLS}
    for m in (
        assistant_tools,
        browser_control,
        bugbounty,
        desktop,
        pc_control,
        self_dev,
        sentinel_mode,
        table_control,
        web_reader,
    ):
        tools |= {t["function"]["name"] for t in m.TOOLS}
    assert tools - listed == set()  # new tool: say what it may do
    assert listed - tools == set()  # removed or misspelt


def test_ultron_answers_from_the_document():
    out = ultron_brain._run_tool_raw("t", "my_permissions", {"topic": "screen"})
    assert "锁屏" in out and "最小化" in out
    assert "screen" in ultron_brain._run_tool_raw("t", "my_permissions", {"topic": "?"})


@pytest.mark.parametrize("combo", ["alt+f4", "ctrl+w", "delete", "win+l"])
def test_listed_keys_ask_first(desktop, monkeypatch, combo):
    win = NS(Name="App", NativeWindowHandle=1)
    monkeypatch.setattr(desktop, "_window", lambda app: win)
    assert "confirm" in desktop.run("desktop_keys", {"keys": combo}, "")


@pytest.mark.parametrize("label", ["删除", "发送", "送信", "Buy now", "Enviar"])
def test_listed_buttons_ask_first(desktop, monkeypatch, label):
    win = NS(Name="App", NativeWindowHandle=1, BoundingRectangle=NS(left=0, top=0))
    monkeypatch.setattr(desktop, "_window", lambda app: win)
    monkeypatch.setattr(
        desktop, "_find", lambda w, n: desktop._El(label, "Button", 1, 1, False)
    )
    monkeypatch.setattr(desktop, "_snapshot", lambda w, **k: [])
    assert "confirm" in desktop.run("desktop_click", {"name": label}, "")


@pytest.mark.parametrize("label", ["验证码", "Card number", "暗証番号"])
def test_secret_fields_are_never_typed_into(desktop, monkeypatch, label):
    """By name, by number (found missing: #3 skipped the check) and when focused."""
    win = NS(Name="Shop", NativeWindowHandle=1)
    box = desktop._El(label, "Edit", 1, 1, False)
    monkeypatch.setattr(desktop, "_window", lambda app: win)
    monkeypatch.setattr(desktop, "_find", lambda w, n: box)
    monkeypatch.setattr(desktop, "_numbered", lambda w, n: (box, ""))
    for args in ({"field": label}, {"id": 3}):
        out = desktop.run("desktop_type", {"text": "1234", **args}, "")
        assert "don't type passwords" in out
    desktop.auto.GetFocusedControl = lambda: NS(
        Name=label, IsPassword=False, ControlTypeName="EditControl"
    )
    assert "don't type" in desktop.run("desktop_type", {"text": "1234"}, "")
    assert desktop.typed == []


def test_normal_field_still_works(desktop, monkeypatch):
    win = NS(Name="Shop", NativeWindowHandle=1, ClassName="x")
    monkeypatch.setattr(desktop, "_window", lambda app: win)
    monkeypatch.setattr(
        desktop,
        "_numbered",
        lambda w, n: (desktop._El("城市", "Edit", 1, 1, False), ""),
    )
    desktop.run("desktop_type", {"text": "东京", "id": 3}, "")
    assert desktop.typed == ["东京"]
