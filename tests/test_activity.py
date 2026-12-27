"""Why: with work in the background you can't see what Ultron does. The bar must say it,
stop saying it when it's over, and never show what is typed."""

import pytest

from ultron.server import activity as a
from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def chinese(monkeypatch):
    monkeypatch.setenv("ULTRON_LANG", "multi")
    monkeypatch.setenv("ULTRON_LANGS", "zh,en,ja,es")
    a.STATE.update(turn=0, state="", text="", step=0, busy_until=0.0)


def test_labels_name_the_window_never_the_text():
    typed = {"app": "Claude", "text": "my secret plan", "field": "Prompt"}
    assert a.label("desktop_type", typed) == "在 Claude 里打字"
    click = {"app": "Claude", "name": "New chat"}
    assert a.label("desktop_click", click) == "在 Claude 里点击「New chat」"
    assert a.label("desktop_click", {"id": 3}) == "点击"
    assert a.label("web_search", {"query": "a\nb " * 40}).startswith("上网查：a b a")
    assert a.label("anything_new", {}) == "正在处理"


@pytest.mark.parametrize("code", ["zh", "ja", "es", "en"])
def test_every_label_reads_well_empty_and_full(monkeypatch, code):
    monkeypatch.setenv("ULTRON_LANGS", code)
    full = {"app": "A", "name": "B", "to_name": "C"}
    for tool in a._LABELS:
        for args in ({}, full):
            text = a.label(tool, args)
            assert text and not set("[]{}") & set(text), (tool, text)


@pytest.fixture
def run(monkeypatch):
    seen = []

    def go(said, tool_result="ok", then=None):
        rounds = [0]

        def think(convo, *x, **k):
            rounds[0] += 1
            if rounds[0] == 1 and tool_result is not None:
                call = {"name": "desktop_click", "arguments": '{"app":"Claude"}'}
                return {"content": "", "tool_calls": [{"id": "1", "function": call}]}
            yield "好的，都处理好了。"
            return {"content": "好的，都处理好了。", "tool_calls": None}

        def raw(conv, name, args, said=""):
            seen.append(a.now())
            if then:
                then(conv)
            return tool_result

        monkeypatch.setattr(b, "_chat_stream", think)
        monkeypatch.setattr(b, "_run_tool_raw", raw)
        monkeypatch.setattr(b, "log_action", lambda *x: None)
        monkeypatch.setattr(b, "_prefetch", lambda *x: None)
        monkeypatch.setattr(b, "_instant", lambda *x: None)
        list(b.reply_events("t-act", [{"role": "user", "content": said}]))
        return seen

    yield go
    b._DRAFTS.clear()


def test_it_shows_while_working_then_goes(run, monkeypatch):
    during = run("点一下")[0]
    assert during["state"] == "working" and during["text"] == "在 Claude 里点击"
    assert a.now()["state"] == "done" and "做完了" in a.now()["text"]
    later = a.time.time() + 5
    monkeypatch.setattr(a.time, "time", lambda: later)
    assert a.now()["state"] == ""


def test_small_talk_shows_nothing(run):
    run("你好", tool_result=None)
    assert a.now()["state"] == ""


def test_it_says_when_it_waits_for_you(run):
    ask = {"ts": b.time.time(), "kind": "pc", "say": "Say yes", "action": "x"}
    run("发送", then=lambda conv: b._DRAFTS.update({conv: ask}))
    assert a.now()["state"] == "waiting" and "等您同意" in a.now()["text"]


def test_stop_shows_stopped_only_if_there_was_something(run):
    b.stop_acting()
    assert a.now()["state"] == ""
    run("点一下", then=lambda conv: b.stop_acting())
    assert a.now()["state"] == "stopped" and a.now()["text"] == "已停下"


def test_the_bar_draws_every_state():
    pytest.importorskip("PIL")
    from ultron import activity_bar as bar

    for state in ("working", "waiting", "done", "stopped"):
        for text in ("短", "很长" * 60):
            img = bar.render(state, text, 3, 12.0, 5, 1.0)
            assert img.width <= bar.MAX_W + 2 and img.height == bar.H
            assert img.getpixel((0, 0)) == bar.KEY  # the corner stays see-through
