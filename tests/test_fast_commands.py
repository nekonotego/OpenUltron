"""Why: each round with the AI costs 2-3 s. Found live: with Chrome open Ultron looked
at Edge first, and commands in Chinese, Japanese or Spanish never got the page up front,
so every one of them took a round more than it had to. And "put your answers top right"
was answered with "that needs a code change"."""

import pytest

from ultron.server import ultron_brain as b


@pytest.mark.parametrize(
    "said",
    [
        "打开第一个视频",
        "点一下那个视频",
        "帮我点第二个",
        "往下滚一点",
        "下一首",
        "最小化窗口",
    ]
    + ["動画を開いて", "次の曲", "Abre el primer video", "Open the first video"],
)
def test_a_command_in_any_language_looks_at_the_page_first(said, monkeypatch):
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(b, "_browser", lambda *a: "Chrome")
    monkeypatch.setattr(b, "_run_tool", lambda c, name, args, s="": f"{name} {args}")
    got = b._prefetch("t", said)
    assert got and "'app': 'Chrome'" in got and "app 'Chrome'" in got


@pytest.mark.parametrize(
    "said",
    ["现在几点", "今天几点下班", "讲个笑话", "你觉得怎么样", "今何時", "¿Qué hora es?"],
)
def test_talk_is_not_a_command(said):
    assert not b._PC_TASK.search(said)


def test_the_browser_you_named_or_the_one_you_use(monkeypatch):
    assert b._browser("click it in chrome", "open it in Edge") == "Chrome"
    assert b._browser("now the next one", "open it in Edge") == "Edge"


def test_moving_the_answer_box_is_a_setting():
    names = {t["function"]["name"] for t in b.TOOLS}
    assert "answers_place" in names
    before = b._CAPTION["at"]
    assert b._run_tool_raw("t", "answers_place", {"place": "top right"}) == "Moved."
    assert b._CAPTION["place"] == "corner" and b._CAPTION["at"] > before
    assert "Say where" in b._run_tool_raw("t", "answers_place", {"place": "moon"})
    assert b._CAPTION["place"] == "corner"
