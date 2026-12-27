"""Why: asking "how far are you?" used to end the job. A question must be answered while
the hands go on, an addition must reach the running job, and only "stop" or another job
may end it. Between your words and that decision, the hands must not move."""

import json
import socket
import threading
import time

import httpx
import pytest

from ultron import lang
from ultron.server import assistant_tools, tasks
from ultron.server import ultron_brain as b


def call(name, **args):
    return [
        {"id": name, "function": {"name": name, "arguments": json.dumps(args)}},
    ]


class Fake:
    """The AI. The job clicks five things; what is said meanwhile gets *aside*."""

    def __init__(self):
        self.did, self.asked, self.job_heard = [], [], []
        self.aside = ("It's going well.", None)
        self.think = 0.0  # how long it takes to work out what you meant
        self.steps = 5
        self.gate = threading.Event()  # lets the job go past its second step

    def stream(self, convo, own=True, model="", effort=None, tools=None):
        if tools:  # said during the job
            self.asked.append(convo)
            time.sleep(self.think)
            text, calls = self.aside
            if any(m.get("role") == "tool" for m in convo):
                text, calls = f"Answer: {convo[-1]['content']}", None
            if text:
                yield text
            return {"content": text, "tool_calls": calls}
        self.job_heard.append([m for m in convo if m["role"] == "user"])
        done = sum(m["role"] == "tool" for m in convo)
        if done < self.steps:
            return {"content": "", "tool_calls": call("desktop_click", id=done)}
        yield "All five are done."
        return {"content": "All five are done.", "tool_calls": None}

    def tool(self, conv, name, args, said=""):
        self.did.append((name, args.get("id"), time.time()))
        if len(self.did) == 2:
            assert self.gate.wait(10)
        time.sleep(0.02)
        return f"found item {args.get('id')}; the page changed"


@pytest.fixture
def ai(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(b, "_chat_stream", fake.stream)
    monkeypatch.setattr(b, "_run_tool_raw", fake.tool)
    monkeypatch.setattr(b, "log_action", lambda *a: None)
    monkeypatch.setattr(b, "_prefetch", lambda *a: None)
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda t: False)
    monkeypatch.setattr(tasks, "NOW", None)
    b._DRAFTS.clear()
    assistant_tools._EVENTS.clear()
    yield fake
    fake.gate.set()
    b.stop_acting()


def say(text, conv="c"):
    return "".join(b.reply_stream(conv, [{"role": "user", "content": text}]))


@pytest.fixture
def job(ai):
    """A job in the middle of its second step."""
    out = []
    t = threading.Thread(target=lambda: out.append(say("click the five things")))
    t.start()
    end = time.time() + 5
    while len(ai.did) < 2 and time.time() < end:
        time.sleep(0.01)

    def finish():
        ai.gate.set()
        t.join(10)
        assert not t.is_alive()
        return out[0]

    return finish


def ids(ai):
    return [i for name, i, _ in ai.did if name == "desktop_click"]


def test_a_question_is_answered_and_the_job_goes_on(ai, job):
    assert say("how far are you?") == "It's going well."
    seen = json.dumps(ai.asked[0])
    assert "found item 0" in seen and "click the five things" in seen  # facts to tell
    assert job() == "All five are done." and ids(ai) == [0, 1, 2, 3, 4]


def test_it_can_look_something_up_meanwhile(ai, job):
    ai.aside = ("", call("get_weather", location="Tokyo"))
    assert say("what's the weather in Tokyo?").startswith("Answer: found item None")
    assert job() == "All five are done."
    assert b.activity.STATE["step"] == 5  # the bar counted the job's steps only


def test_a_question_can_never_use_the_hands(ai, job):
    ai.aside = ("", call("desktop_click", id=99))
    assert say("hm?") == "Answer: Not available now."
    job()
    assert 99 not in ids(ai)
    offered = b._ASIDE_TOOLS
    assert not [n for n in offered if n.startswith(tasks.HANDS)]


def test_an_addition_goes_into_the_same_job(ai, job):
    ai.aside = ("", call("change_job", how="add"))
    assert say("also the blue one") == lang.added("also the blue one")
    assert job() == "All five are done." and ids(ai) == [0, 1, 2, 3, 4]
    assert "also the blue one" in ai.job_heard[-1][-1]["content"]


def test_an_addition_at_the_last_moment_is_not_lost(ai):
    """Said while the job was writing its last sentence."""
    ai.gate.set()
    real, added = ai.stream, []

    def stream(convo, *a, **k):
        msg = yield from real(convo, *a, **k)
        if not msg["tool_calls"] and not added:
            added.append(tasks.NOW.add("and the blue one"))
            ai.steps = 6
        return msg

    b._chat_stream = stream  # undone by the fixture
    out = say("click the five things")
    assert added == [True] and out.count("All five are done.") == 2
    assert ids(ai) == [0, 1, 2, 3, 4, 5]
    assert tasks.NOW.add("too late") is False


def test_another_job_replaces_it(ai, job):
    ai.aside = ("", call("change_job", how="replace"))
    out = []
    t = threading.Thread(target=lambda: out.append(say("click the red thing instead")))
    t.start()
    time.sleep(0.2)
    ai.gate.set()
    t.join(10)
    assert out == ["All five are done."]
    assert job() == ""  # the first one ended, and says nothing more
    assert ids(ai) == [0, 1, 0, 1, 2, 3, 4]


def test_a_change_announced_first_still_counts(ai, job):
    """Many AIs write "Sure, changing that" and call the tool after it."""
    ai.aside = ("Sure. ", call("change_job", how="add"))
    assert say("only the red ones") == "Sure. "
    job()
    assert "only the red ones" in ai.job_heard[-1][-1]["content"]


def test_a_call_written_as_text_is_not_spoken(ai, job):
    """Small local models do that."""
    text = "<tool_call><function=change_job><parameter=how>add</parameter></function>"
    ai.aside = (text, None)
    assert say("only the red ones") == lang.added("only the red ones")
    job()


@pytest.mark.parametrize("said", ["算了，打开记事本", "Never mind, open Notepad"])
def test_never_mind_needs_no_ai(ai, job, said):
    ai.gate.set()
    assert say(said) == "All five are done." and not ai.asked
    assert job() == ""


def test_never_mind_is_not_read_into_other_words():
    for said in (
        "不用了解得太细",
        "换一个便宜的店看看？",
        "forgetting that, is it new?",
        "drop it in the cart",
        "deja de lado el precio",
    ):
        assert not lang.DROP_IT.match(said), said


def test_stop_still_stops_at_once(ai, job):
    assert say("停") == lang.stopped("停")
    assert not ai.asked  # no AI in between
    assert job() == "" and ids(ai) == [0, 1]


def test_the_hands_wait_until_it_is_clear_what_you_meant(ai, job):
    """ "No, not that one!": not one more click while Ultron works that out."""
    ai.aside, ai.think = ("", call("change_job", how="replace")), 0.6
    t0 = time.time()
    t = threading.Thread(target=lambda: say("no, not that one"))
    t.start()
    time.sleep(0.05)
    ai.gate.set()
    t.join(10)
    job()
    assert [x for *_, x in ai.did if t0 < x < t0 + 0.55] == []


def test_if_the_ai_fails_what_you_said_counts(ai, job, monkeypatch):
    """In doubt the newest wish wins, as before."""
    real, n = ai.stream, [0]

    def stream(convo, *a, tools=None, **k):
        if tools:
            n[0] += 1
            raise RuntimeError("no connection")
        return (yield from real(convo, *a, tools=tools, **k))

    monkeypatch.setattr(b, "_chat_stream", stream)
    ai.gate.set()
    assert say("click these") == "All five are done." and n == [1]
    assert job() == ""


def test_mode_commands_and_a_waiting_yes_are_not_questions(ai, job, monkeypatch):
    assert b._is_mode_command("exit pilot mode") and b._is_mode_command("重启你自己")
    assert not b._is_mode_command("what time is it")
    assert not b._is_mode_command("现在几点了")
    ask = {"ts": time.time(), "kind": "pc", "say": "ok?", "action": "x", "args": {}}
    b._DRAFTS["c"] = ask
    monkeypatch.setattr(b, "_approved", lambda *a: "approved")
    assert say("yes") == "approved" and not ai.asked


def test_plain_talk_is_replaced_as_before(ai):
    """Nothing on the PC: the new sentence simply comes instead of the old."""
    tasks.begin(b._take_turn(), "tell me a story")
    assert tasks.running(b._TURN["n"]) is None


# -- the listener goes away ----------------------------------------------------------


@pytest.fixture
def server(ai, tmp_path, monkeypatch):
    uvicorn = pytest.importorskip("uvicorn")
    from fastapi import FastAPI

    monkeypatch.setattr(b, "_history_file", lambda: tmp_path / "h.jsonl")
    app = FastAPI()
    app.include_router(b.ultron_router)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, "127.0.0.1", port, log_level="error"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True


def leave(server, ai, text="click the five things"):
    """Ask, then stop listening in the middle of the second step."""
    body = {"messages": [{"role": "user", "content": text}], "events": True}
    url = f"{server}/v1/ultron/reply/stream"
    with httpx.stream("POST", url, json=body, timeout=10) as r:
        for _ in r.iter_text():
            if len(ai.did) >= 2:
                break
    time.sleep(0.8)
    ai.gate.set()


def wait_for(what, secs=5):
    end = time.time() + secs
    while not what() and time.time() < end:
        time.sleep(0.02)
    return what()


def test_a_job_goes_on_without_a_listener_and_reports(server, ai):
    leave(server, ai)
    assert wait_for(lambda: list(assistant_tools._EVENTS))
    assert [e["text"] for e in assistant_tools.pop_events()] == ["All five are done."]
    assert ids(ai) == [0, 1, 2, 3, 4]
    chat = httpx.get(f"{server}/v1/ultron/history").json()["entries"]
    assert [(e["role"], e["text"]) for e in chat] == [("ultron", "All five are done.")]


def test_stopped_or_replaced_it_reports_nothing(server, ai):
    leave_gate, ai.gate = ai.gate, threading.Event()
    body = {"messages": [{"role": "user", "content": "click the five things"}]}
    url = f"{server}/v1/ultron/reply/stream"
    with pytest.raises(httpx.ReadTimeout):
        httpx.post(url, json=body, timeout=1)
    httpx.post(f"{server}/v1/ultron/stop")
    ai.gate.set()
    time.sleep(0.8)
    assert not assistant_tools._EVENTS and ids(ai) == [0, 1]
    leave_gate.set()


def test_a_listener_hears_everything_once(server, ai):
    ai.gate.set()
    body = {"messages": [{"role": "user", "content": "click the five things"}]}
    r = httpx.post(f"{server}/v1/ultron/reply/stream", json=body, timeout=10)
    assert r.text == "All five are done." and not assistant_tools._EVENTS


# -- the desktop app -------------------------------------------------------------------


def test_status_frames_never_reach_the_voice():
    from ultron.ultron_desktop import split_frames

    frame = b.event_frame({"type": "tool", "name": "desktop_click", "phase": "start"})
    raw, text, tools, rest = f"Hello {frame}there.", "", [], ""
    for ch in raw:  # however the network cuts it
        t, names, rest = split_frames(rest + ch)
        text, tools = text + t, tools + names
    assert (text, tools, rest) == ("Hello there.", ["desktop_click"], "")


@pytest.mark.parametrize("acting", [True, False])
def test_talking_over_it_ends_talk_not_a_job(monkeypatch, acting):
    from types import SimpleNamespace as NS

    from ultron import ultron_desktop as d

    mouth = NS(gen=0, turn=None, heard=[])
    mouth.say = mouth.heard.append
    frame = b.event_frame({"type": "tool", "name": "desktop_click", "phase": "start"})

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_text(self):
            yield (frame if acting else "") + "First sentence. And half a"
            mouth.gen += 1  # you talked over it
            yield "Finished, sir."

    monkeypatch.setattr(d.httpx, "stream", lambda *a, **k: R())
    brain = d.Brain(mouth)
    monkeypatch.setattr(brain, "_share", lambda *a: None)
    monkeypatch.setattr(brain, "_context", lambda t: [])
    brain.ask("do it")
    assert mouth.heard[0] == "First sentence."
    assert ("Finished, sir." in " ".join(mouth.heard)) == acting
    assert "half" not in " ".join(mouth.heard)
