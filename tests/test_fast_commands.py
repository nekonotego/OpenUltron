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


def test_the_box_really_moves_when_you_ask(monkeypatch, tmp_path):
    """From your words to the desktop app: the server's answer reaches the setting,
    is kept for the next start, and isn't applied again and again."""
    import json
    from types import SimpleNamespace as NS

    from ultron import ultron_desktop as ud

    monkeypatch.setattr(ud, "SETTINGS", tmp_path / "desktop.json")
    app = ud.UltronApp.__new__(ud.UltronApp)
    app.s, app.icon, app.mouth = ud.load_settings(), None, None
    assert app.s["caption"] == "corner"  # where it is without asking
    app.hud_talk, app.state, app.started, app.moved = False, "idle", 1e12, 0.0
    b._run_tool_raw("t", "answers_place", {"place": "bottom"})
    said = {"caption_at": b._CAPTION["at"], "caption": b._CAPTION["place"]}
    monkeypatch.setattr(ud.httpx.Client, "get", lambda *a, **k: NS(json=lambda: said))
    monkeypatch.setattr(ud, "float_hud", lambda on: None)
    turns = []

    def rest(_secs):
        turns.append(app.s["caption"])
        if len(turns) == 1:
            app.s["caption"] = "top"  # you chose another in the tray meanwhile
        if len(turns) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(ud.time, "sleep", rest)
    with pytest.raises(KeyboardInterrupt):
        app._events()
    assert turns == ["bottom", "top"]
    assert json.loads(ud.SETTINGS.read_text())["caption"] == "bottom"


@pytest.mark.parametrize(
    "heard",
    [
        "Ahem.",
        "Oh, oh, oh.",
        "Ha ha ha.",
        "Hmm.",
        "咳咳。",
        "哈哈哈",
        "呃……",
        "うーん。",
    ]
    + ["Bye, bye, bye, bye, bye, bye, bye, bye.", "Bum, bum, bum, bum."],
)
def test_a_cough_or_a_laugh_is_not_a_request(heard):
    from ultron import lang

    assert lang.NOISE.match(heard)


@pytest.mark.parametrize(
    "heard",
    ["嗯", "嗯嗯", "うん", "uh-huh", "Bye.", "好", "no no no no", "你好", "Open it"],
)
def test_short_answers_still_count(heard):
    from ultron import lang

    assert not lang.NOISE.match(heard)


def test_a_command_is_answered_in_its_language(monkeypatch):
    seen = []

    def stream(convo, *a, **k):
        yield "好的。"
        seen.append(convo)
        return {"content": "好的。", "tool_calls": None}

    monkeypatch.setattr(b, "_chat_stream", stream)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(b.lang, "multilingual", lambda: True)
    monkeypatch.setattr(b.lang, "fixed_reply", lambda: "")
    "".join(b.reply_stream("lang", [{"role": "user", "content": "打开第一个视频"}]))
    assert "Chinese gets Simplified Chinese" in seen[0][-1]["content"]


@pytest.mark.parametrize(
    "said, answer",
    [("现在就几点。", "点"), ("请问现在几点了？", "点"), ("今何時ですか？", "時")]
    + [("¿Qué hora es?", "Son las"), ("今天几点下班", ""), ("几点开会", "")],
)
def test_the_time_needs_no_ai(said, answer, monkeypatch):
    # Found live: 6.7 s for "what time is it", 3.7 of them waiting for the AI.
    monkeypatch.setattr(b.lang, "fixed_reply", lambda: "")
    got = b.lang.time_asked(said)
    assert answer in got and bool(got) == bool(answer)


@pytest.mark.parametrize(
    "said, site",
    [
        ("能不能帮我点开YouTube?", "youtube.com"),
        ("打开油管", "youtube.com"),
        ("打开B站官网吧。", "bilibili.com"),
        ("YouTubeを開いて", "youtube.com"),
        ("Abre YouTube, por favor", "youtube.com"),
        ("Open YouTube.", "youtube.com"),
        ("打开YouTube的第一个视频", ""),  # more than the site: that needs the AI
        ("不要打开YouTube", ""),
        ("打开ChatGPT", ""),  # may be the app
        ("打开设置", ""),
    ],
)
def test_a_site_you_name_opens_without_the_ai(said, site):
    assert b.lang.site_asked(said)[0] == site


def test_opening_a_site_says_so_in_your_language(monkeypatch):
    monkeypatch.setattr(b.lang, "fixed_reply", lambda: "")
    done = []
    out = "www.youtube.com was already open; I switched to its tab."
    monkeypatch.setattr(b, "_run_tool", lambda c, n, a, s="": done.append(a) or out)
    assert b._instant("t", "帮我打开YouTube") == "YouTube 打开了。"
    assert done == [{"url_or_search": "youtube.com"}]


@pytest.mark.parametrize(
    "said, kind",
    [
        ("帮我把第三行填上", "do"),
        ("Play the next one", "do"),
        ("明天天气怎么样？", "ask"),
    ]
    + [("谢谢", ""), ("好的", ""), ("Thank you", "")],
)
def test_a_short_word_only_when_you_asked_for_something(said, kind):
    code = "zh" if any(c > "一" for c in said) else "en"
    want = b.lang.SOON[code][kind] if kind else []
    assert b.lang.soon(said, code) == want
