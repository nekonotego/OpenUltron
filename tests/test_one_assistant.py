# Modified for 1W14504 (ULTRON) by nekonotego, 2026; see NOTICE.
"""The window and the microphone are one assistant. Found in review (ChatGPT, January
2027): each kept its own open question, its own idea of a new talk and of privacy."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from ultron import ultron_desktop as desk
from ultron import ultron_voice
from ultron.server import ultron_brain as b


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ULTRON_HOME", str(tmp_path))
    b._DRAFTS.clear()
    yield tmp_path
    b._DRAFTS.clear()


def _app():
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(b.ultron_router)
    return app


def _ask(client, who, text):
    body = {
        "conversation_id": who,
        "messages": [{"role": "user", "content": text}],
    }
    return client.post("/v1/ultron/reply/stream", json=body).text


def test_a_yes_aloud_is_for_what_the_window_asked(home, monkeypatch):
    done = []
    monkeypatch.setattr(b, "_instant", lambda conv, said: _hold(conv, said))
    monkeypatch.setattr(b, "_modules", lambda: (Hands,))
    monkeypatch.setattr(
        Hands, "execute", lambda a, args: done.append(args["x"]) or "ok"
    )
    client = TestClient(_app(), base_url="http://127.0.0.1:14504")
    _ask(client, "desktop", "A")
    _ask(client, "voice", "B")
    _ask(client, "desktop", "はい")
    assert done == ["B"]
    _ask(client, "voice", "はい")
    assert done == ["B"]


def test_no_in_one_is_no_in_both_and_an_old_question_is_over(home, monkeypatch):
    done = []
    monkeypatch.setattr(b, "_instant", lambda conv, said: _hold(conv, said))
    monkeypatch.setattr(b, "_modules", lambda: (Hands,))
    monkeypatch.setattr(
        Hands, "execute", lambda a, args: done.append(args["x"]) or "ok"
    )
    client = TestClient(_app(), base_url="http://127.0.0.1:14504")
    _ask(client, "desktop", "A")
    _ask(client, "voice", "いいえ")
    _ask(client, "desktop", "はい")
    _ask(client, "voice", "B")
    b._DRAFTS["pc"]["ts"] -= b.PENDING_SECONDS + 1
    _ask(client, "desktop", "はい")
    assert not done


def test_two_yeses_at_once_do_it_once(home, monkeypatch):
    done, both = [], threading.Barrier(2)
    monkeypatch.setattr(b, "_modules", lambda: (Hands,))
    monkeypatch.setattr(b, "_instant", lambda *a: "?")
    monkeypatch.setattr(Hands, "execute", lambda a, args: done.append(1) or "ok")
    _hold("pc", "A")

    def yes():
        both.wait()
        list(b.reply_stream("pc", [{"role": "user", "content": "はい"}]))

    threads = [threading.Thread(target=yes) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(done) <= 1


def test_stop_while_it_waits_for_its_turn(home, monkeypatch):
    """The last click was still running: this one was then done after the stop."""
    clicks, began = [], threading.Event()
    monkeypatch.setattr(
        b, "_run_tool_raw", lambda *a, **k: clicks.append(a) or "Clicked"
    )
    out = []

    def work():
        b._MINE.turn = b._take_turn()
        began.set()
        out.append(b._run_tool("pc", "desktop_click", {"name": "x"}))

    with b._ACTING:
        t = threading.Thread(target=work)
        t.start()
        began.wait()
        time.sleep(0.1)
        b.stop_acting()
    t.join()
    assert not clicks and out[0].startswith("Not done")


def test_a_question_that_comes_after_the_stop_is_dropped(home):
    b._MINE.turn = b._take_turn()
    b.stop_acting()
    assert b._hold("pc", {"kind": "pc", "say": "?"}) is False and not b._DRAFTS
    b._MINE.__dict__.clear()


class Hands:
    NAMES = ()
    execute = None


Hands.__name__ = "hands"


def _hold(conv, said):
    if said in "AB":
        b._DRAFTS[conv] = {
            "kind": "pc", "mod": "hands", "say": said, "action": "x",
            "args": {"x": said}, "ts": time.time(),
        }  # fmt: skip
        return said
    return "?"


def test_a_new_talk_is_new_for_the_microphone_too(home, monkeypatch):
    now = time.time()
    lines = [("私の秘密", 90), ("新しい会話", 60), ("今日の天気は？", 30)]
    entries = [{"role": "user", "text": t, "ts": now - ago} for t, ago in lines]

    class Got:
        def json(self):
            return {"entries": entries}

    monkeypatch.setattr(desk.httpx, "get", lambda *a, **k: Got())
    sent = desk.Brain(None)._context("明日は？")
    assert [m["content"] for m in sent] == ["今日の天気は？", "明日は？"]
    b._DRAFTS["pc"] = {"kind": "pc", "ts": now}
    b._history_add([{"id": "n", "role": "user", "text": "新しい会話"}])
    assert not b._DRAFTS


def test_the_voice_without_internet_is_kept_to_everywhere(home, monkeypatch):
    monkeypatch.setattr(ultron_voice, "_edge", lambda *a: pytest.fail("went online"))
    file = ultron_voice._file().with_name("desktop.json")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"private_voice": True}))
    made = ("made here", 48000)
    monkeypatch.setattr(ultron_voice, "offline", lambda text: made)
    assert ultron_voice.speak("私の秘密") == (*made, "private")


def test_a_microphone_you_chose_is_not_replaced(monkeypatch):
    import sys
    from types import SimpleNamespace

    mics = [{"name": "内蔵マイク", "max_input_channels": 1, "hostapi": 0}]
    sd = SimpleNamespace(
        query_hostapis=lambda: [{"name": "MME"}],
        query_devices=lambda i=None: mics if i is None else mics[i],
        default=SimpleNamespace(device=[0, 0]),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    assert desk.pick_mic("") == 0
    with pytest.raises(desk.MicGone):
        desk.pick_mic("USB")


def test_two_voice_settings_saved_at_once_both_stay(home):
    a = {"reply_lang": "ja"}
    c = {"effect": 1} if isinstance(ultron_voice.settings()["effect"], int) else {}
    threads = [
        threading.Thread(target=ultron_voice.save_settings, args=(x,)) for x in (a, c)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    now = ultron_voice.settings()
    assert now["reply_lang"] == "ja" and all(now[k] == v for k, v in c.items())
