# ruff: noqa: E501
"""Every action that works in English also works in Chinese, Japanese and Spanish,
and every safety check that stops an English action also stops the same action in
those languages. Found live: '10分钟的Timer' was refused; on a Japanese or Chinese
screen a 送信/删除 button would have been clicked without asking."""

import re

import pytest

from ultron import lang
from ultron.server import ultron_brain as b


@pytest.fixture
def acts(monkeypatch):
    seen = []
    for key in list(b._INSTANT_ACTS):
        monkeypatch.setitem(b._INSTANT_ACTS, key, lambda k=key: seen.append(k) or k)
    return seen


@pytest.mark.parametrize(
    "said,key",
    [
        ("打开驾驶模式。", "pilot_on"),
        ("奥创，请打开Pilot模式", "pilot_on"),
        ("关闭驾驶模式", "pilot_off"),
        ("退出pilot模式吧", "pilot_off"),
        ("パイロットモードをオンにして", "pilot_on"),
        ("パイロットモードを終了して", "pilot_off"),
        ("activa el modo piloto", "pilot_on"),
        ("desactiva el modo piloto", "pilot_off"),
        ("进入视觉模式", "vision_on"),
        ("关掉视觉模式", "vision_off"),
        ("カメラモードにして", "vision_on"),
        ("modo visión", "vision_on"),
        ("忘掉我的声音", "voice_forget"),
        ("私の声を忘れて", "voice_forget"),
        ("olvida mi voz", "voice_forget"),
        ("学习一下我的声音", "voice_learn"),
        ("私の声を覚えて", "voice_learn"),
        ("aprende mi voz", "voice_learn"),
        ("重启一下你自己", "restart"),
        ("再起動して", "restart"),
        ("reinicia", "restart"),
    ],
)
def test_commands_without_a_tool_work_in_every_language(acts, said, key):
    assert b._instant_intl(said) == key


@pytest.mark.parametrize(
    "said", ["驾驶模式是什么？", "打开浏览器", "今天天气怎么样", "我的声音好听吗"]
)
def test_questions_are_not_commands(acts, said):
    assert b._instant_intl(said) is None


def test_desktop_learn_my_voice_opens_the_window():
    from ultron import ultron_desktop as d

    assert d._LEARN.search("学习一下我的声音")
    assert d._LEARN.search("learn my voice")


@pytest.mark.parametrize(
    "said,ok",
    [
        ("开始吧", True),
        ("はい、進めて", True),
        ("sí, adelante", True),
        ("今天天气", False),
    ],
)
def test_self_dev_go_in_every_language(said, ok):
    from ultron.server import self_dev

    assert bool(self_dev._GO.search(said) or re.search(lang.GO_INTL, said, re.I)) is ok


@pytest.mark.parametrize("said", ["打开油管", "ユーチューブを開いて", "开一下B站"])
def test_sites_named_in_other_languages(said):
    base = {"油管": "youtube.com", "ユーチューブ": "youtube.com", "B站": "bilibili.com"}
    host = next(v for k, v in base.items() if k in said)
    assert lang.site_named(host, said)
    assert not lang.site_named("evil.example", said)


@pytest.mark.parametrize(
    "name",
    ["送信", "削除", "发送", "删除", "購入する", "Enviar", "Comprar ahora", "确认付款"],
)
def test_risky_buttons_need_a_yes_in_every_language(name):
    assert re.search(lang.RISKY_INTL + "|" + lang.OUTBOUND_INTL, name, re.I)


@pytest.mark.parametrize("name", ["保存", "検索", "打开", "Buscar"])
def test_ordinary_buttons_stay_free(name):
    assert not re.search(lang.RISKY_INTL + "|" + lang.OUTBOUND_INTL, name, re.I)


@pytest.mark.parametrize(
    "field,secret",
    [
        ("密码", True),
        ("パスワード", True),
        ("Contraseña", True),
        ("用户名", False),
        ("メールアドレス", False),
    ],
)
def test_never_types_secrets_in_any_language(field, secret):
    assert bool(re.search(lang.SECRET_FIELD, field, re.I)) is secret


def test_browser_click_check_covers_other_languages():
    from ultron.server import browser_control

    assert browser_control._RISKY_CLICK.search("送信する")
    assert browser_control._RISKY_CLICK.search("立即购买")
    assert not browser_control._RISKY_CLICK.search("次へ")


def test_open_another_copy_in_other_languages():
    assert re.search(lang.NEW_INTL, "再开一个记事本")
    assert re.search(lang.NEW_INTL, "新しいメモ帳を開いて")


@pytest.mark.parametrize(
    "said",
    [
        "你现在看看我的ChatGPT",
        "你自己现在看它的回复",
        "ChatGPTの画面を読んで",
        "léeme lo que dice ChatGPT",
    ],
)
def test_screen_requests_from_live_test(said):
    # Found live: both were refused with "Only look at the screen when the user asks".
    from ultron.server import assistant_tools as at

    assert at._asked(
        said,
        r"\b(screen|display|monitor|window|looking at|on my (pc|laptop|computer)|dekh|see this|what('s| is) this)\b",
    )


def test_read_screen_can_name_a_window(monkeypatch):
    from ultron.server import assistant_tools as at

    seen = {}
    monkeypatch.setattr(
        at,
        "read_screen",
        lambda q, app="": seen.update(q=q, app=app) or "It says done.",
    )
    out = at.run(
        "read_screen", {"question": "what does it say", "app": "ChatGPT"}, "看看ChatGPT"
    )
    assert out == {"final": "It says done."} and seen["app"] == "ChatGPT"
    schema = next(t for t in at.TOOLS if t["function"]["name"] == "read_screen")
    assert "app" in schema["function"]["parameters"]["properties"]


def test_standby_ends_the_follow_up_window():
    from pathlib import Path

    from ultron import ultron_desktop as d

    src = Path(d.__file__).read_text(encoding="utf-8")
    i = src.index('"on standby or closed"')
    assert "self.conversing = False" in src[i : i + 600]
