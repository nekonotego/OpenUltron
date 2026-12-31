"""Why: Ultron felt slow (it always waited 1.1 s, then the whole first sentence) and cut
"帮我设计一个 ... 10分钟的计时器" into two requests. It must answer a finished sentence
sooner, wait longer for an unfinished one, and always answer in the language you set."""

import queue
from types import SimpleNamespace

import numpy as np
import pytest

from ultron import lang, ultron_voice
from ultron import ultron_desktop as ud

STEP = ud.CHUNK / ud.SR
LOUD, SOFT, QUIET = 1500, 330, 20


class Mic:
    """A mic on a simulated clock: chunks pile up while Ultron is busy."""

    def __init__(self, monkeypatch, *parts):
        self.levels = [lv for lv, secs in parts for _ in range(round(secs / STEP))]
        self.now = 1000.0
        self.t0, self.i = self.now, 0
        monkeypatch.setattr(ud.time, "time", lambda: self.now)

    def waiting(self):
        return max(0, int((self.now - self.t0) / STEP + 1e-6) - self.i)

    def read(self):
        self.i += 1
        self.now = max(self.now, self.t0 + self.i * STEP)
        lv = self.levels[self.i - 1] if self.i <= len(self.levels) else QUIET
        return np.full(ud.CHUNK, lv, np.int16)


def record(mic, answers, check_s=0.4):
    """Run _record; returns (seconds until it stopped, audio, checks made)."""
    asked = []

    def finished(audio):
        asked.append(len(audio) / ud.SR)
        mic.now += check_s  # speech-to-text takes time; you may talk meanwhile
        return answers[len(asked) - 1]

    ears = SimpleNamespace(
        app=SimpleNamespace(s={"pause_s": 1.1}), _read=lambda st: st.read()
    )
    start = mic.now
    audio = ud.Ears._record(ears, mic, [], 30.0, finished=finished)
    return mic.now - start, audio, asked


def test_finished_sentence_is_answered_sooner(monkeypatch):
    mic = Mic(monkeypatch, (LOUD, 1.6))
    took, _, asked = record(mic, [True])
    # was: 1.1 s of silence, then 0.4 s of speech-to-text = 1.5 s
    assert len(asked) == 1 and took - 1.6 < 1.2


def test_unfinished_sentence_stays_one(monkeypatch):
    # "帮我设计一个" ... 1.4 s of thinking ... "10分钟的计时器"
    mic = Mic(monkeypatch, (LOUD, 1.0), (QUIET, 1.44), (LOUD, 1.2))
    _, audio, asked = record(mic, [False, True])
    assert len(asked) == 2 and len(audio) / ud.SR > 3.6


def test_talking_on_during_the_check_is_kept(monkeypatch):
    mic = Mic(monkeypatch, (LOUD, 1.0), (QUIET, 0.64), (LOUD, 1.0))
    _, audio, asked = record(mic, [True, True])
    assert len(asked) == 2 and len(audio) / ud.SR > 2.8


def test_a_slow_check_never_drops_what_came_meanwhile(monkeypatch):
    mic = Mic(monkeypatch, (LOUD, 1.0), (QUIET, 0.64), (LOUD, 1.0))
    _, audio, _ = record(mic, [False, True], check_s=3.0)
    assert len(audio) / ud.SR > 2.8


def test_soft_last_syllables_are_still_you_talking(monkeypatch):
    mic = Mic(monkeypatch, (LOUD, 1.0), (SOFT, 0.4))
    _, _, asked = record(mic, [True])
    assert asked[0] > 1.7  # not 1.4: the soft part counts


@pytest.mark.parametrize(
    "text,code,cut",
    [
        ("帮我设计一个。", "zh", True),
        ("然后继续,呃……", "zh", True),
        ("帮我设计25分钟的计时器。", "zh", False),
        ("算了,把它改成20分钟。", "zh", False),
        ("你说它可以吗?", "zh", False),
        ("ブラウザを開いて。", "ja", False),
        ("こんにちは。", "ja", False),
        ("明日の予定を", "ja", True),
        ("Open Chrome and", "en", True),
        ("Turn it on.", "en", False),
        ("Quiero que", "es", True),
        ("Abre el navegador.", "es", False),
        ("", "zh", True),
    ],
)
def test_unfinished(text, code, cut):
    assert lang.unfinished(text, code) is cut


def test_opening_clause():
    assert lang.opening("先生，") is None  # too short to say alone
    assert lang.opening("先生，10分钟计时器已设置，").group(1).endswith("已设置，")
    assert lang.opening("It costs 1,000 dollars in all") is None


def test_hear_reuses_the_check(monkeypatch):
    """One finished sentence is transcribed once and reaches the brain once."""
    mic = Mic(monkeypatch, (LOUD, 1.6))
    calls, asked = [], queue.Queue()

    def fake(stt, audio, model):
        calls.append(len(audio))
        mic.now += 0.4
        return ud.Heard("打开浏览器。", "zh", -0.2, 1.0, 1.0)

    monkeypatch.setattr(ud, "transcribe", fake)
    monkeypatch.setattr(ud, "_stt_model", lambda: "x")
    monkeypatch.setattr(ud.voice_id, "is_owner", lambda *a, **k: True)
    monkeypatch.setattr(ud.voice_id, "active", lambda: False)
    ears = ud.Ears.__new__(ud.Ears)
    ears.burst_stt = object()
    ears.kws = None
    ears._read = lambda st: st.read()
    ears.app = SimpleNamespace(
        s={"pause_s": 1.1, "listening": True},
        owner_at=0,
        conversing=False,
        set_state=lambda s: None,
        mouth=SimpleNamespace(
            echo=lambda *a: False, said=[], turn=None, soon=lambda heard: None
        ),
        brain=SimpleNamespace(ask=asked.put, history=[]),
    )
    ears._hear(mic, None, [], 30.0, wake_word=False)
    assert asked.get(timeout=2) == "打开浏览器。"
    assert len(calls) == 1


def _brain(monkeypatch, deltas):
    said = []
    mouth = SimpleNamespace(gen=0, turn=None, say=said.append)

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_text(self):
            yield from deltas

    monkeypatch.setattr(ud.httpx, "stream", lambda *a, **k: Reply())
    brain = ud.Brain(mouth)
    monkeypatch.setattr(brain, "_share", lambda *a: None)
    monkeypatch.setattr(brain, "_context", lambda t: [])
    brain.ask("hi")
    return [t for t in said if t]


def test_only_the_first_clause_is_split(monkeypatch):
    said = _brain(
        monkeypatch, ["10分钟计时器已设置，", "8点提醒您。", "还需要别的，", "请说。"]
    )
    assert said == ["10分钟计时器已设置，", "8点提醒您。", "还需要别的，请说。"]


@pytest.fixture
def voice_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_voice, "_file", lambda: tmp_path / "voice.json")
    monkeypatch.setenv("ULTRON_LANGS", "zh,en,ja,es")


def test_fixed_reply_language(voice_file):
    assert "language the user spoke" in lang.reply_rule()
    ultron_voice.save_settings({"reply_lang": "ja"})
    assert "Always reply in Japanese" in lang.reply_rule()
    assert lang.ack("zh") == lang.ack("ja") and lang.is_japanese(lang.not_heard("en"))
    ultron_voice.save_settings({"effect": 0})  # other changes keep it
    assert lang.fixed_reply() == "ja"
    with pytest.raises(ValueError):
        ultron_voice.save_settings({"reply_lang": "xx"})


def test_brain_is_told_last(voice_file, monkeypatch):
    """The rule must be in the final instruction: the history is in other languages."""
    from ultron.server import ultron_brain as ub

    ultron_voice.save_settings({"reply_lang": "ja"})
    seen = []

    def fake(convo, *a, **k):
        seen.append(convo)
        yield "はい。"
        return {"role": "assistant", "content": "はい。", "tool_calls": None}

    monkeypatch.setattr(ub, "_chat_stream", fake)
    ub.reply("t-reply-lang", [{"role": "user", "content": "讲个笑话"}])
    assert "Always reply in Japanese" in seen[0][-1]["content"]


# -- a quiet microphone ----------------------------------------------------------------


def talk(monkeypatch, *plan, noise_first=2.0):
    """The real loop with the window open: what reaches _hear, and how much of it."""
    mic = Mic(monkeypatch, (QUIET, noise_first), *plan, (QUIET, 3.0))
    got, end = [], len(mic.levels)
    ears = ud.Ears.__new__(ud.Ears)
    ears.kws, ears.burst_stt = None, None
    ears.restart = SimpleNamespace(is_set=lambda: mic.i >= end)
    ears._read = lambda st: st.read()
    mouth = SimpleNamespace(
        speaking=False, last_spoke=0.0, said=[], aec=SimpleNamespace(active=True)
    )
    ears.app = SimpleNamespace(
        s={"listening": True, "pause_s": 1.1, "follow_up_s": 8},
        mouth=mouth,
        hud_listening=False,
        hud_talk=True,
        dictating=0,
        conversing=False,
        activity={},
        set_state=lambda s: None,
    )

    def hear(stream, stt, frames, noise, **k):
        got.append(len(ud.Ears._record(ears, stream, frames, noise)) / ud.SR)

    ears._hear = hear
    monkeypatch.setattr(ud.voice_id, "active", lambda: True)
    ears._loop(mic, None, None)
    return got


def test_a_soft_voice_in_a_quiet_room_is_heard(monkeypatch):
    # Found live: 40 s with the window open, not one word in the log. The mic is quiet
    # (noise 22) and the voice stayed under the old fixed bar of 500.
    got = talk(monkeypatch, (300, 0.6), (190, 1.0), (300, 0.6))
    assert len(got) == 1 and got[0] > 2.2  # once, whole, not cut at the soft middle


def test_a_quiet_room_stays_quiet(monkeypatch):
    assert talk(monkeypatch, (120, 1.0), (40, 2.0)) == []


def test_ultrons_own_echo_still_needs_a_loud_voice():
    assert not ud.starts(400, 30, 4, echoing=True) and ud.starts(600, 30, 4, True)
    assert not ud.starts(500, 200)  # a noisy room raises the bar as before


def test_it_says_whether_it_can_hear_you(monkeypatch):
    for key in ("starting", "waking", "ready", "ready_name", "standby"):
        assert lang.note(key)
        assert set(lang._NOTES[key]) == {"zh", "ja", "es", "en"}


def test_closing_the_microphone_stops_everything_it_was_hearing(monkeypatch, tmp_path):
    """The button under the orb: while you dictate to someone else, nothing you say may
    reach the AI, not even the sentence that was being recorded."""
    monkeypatch.setattr(ud, "SETTINGS", tmp_path / "desktop.json")
    told, stopped = [], []
    app = ud.UltronApp.__new__(ud.UltronApp)
    app.s, app.hud_talk, app.conversing = ud.load_settings(), True, True
    app.mouth = SimpleNamespace(stop=lambda: stopped.append(1), tell=told.append)
    app.set_state = lambda s: None
    app.brain = SimpleNamespace(ask=lambda t: pytest.fail("it was sent"))
    mic = Mic(monkeypatch, (LOUD, 1.0))
    ears = ud.Ears.__new__(ud.Ears)
    ears.app, ears.burst_stt, app.ears = app, None, ears
    ears.hearing = object()  # the speech models are loaded

    def read(stream):
        if mic.i == 5:
            app.mute(True)
        return stream.read()

    ears._read = read
    monkeypatch.setattr(ud, "transcribe", lambda *a: pytest.fail("it was heard"))
    ears._hear(mic, None, [], 30.0, wake_word=False)
    assert stopped and told == ["muted"] and not app.conversing
    assert not ud.load_settings()["listening"]  # still closed after a restart
    app.mute(False)
    assert told[-1] == "ready" and ud.load_settings()["listening"]


@pytest.mark.parametrize("answer_after, plays", [(None, True), (0.2, False)])
def test_a_short_word_fills_the_silence(monkeypatch, answer_after, plays):
    """6 s without a sound felt broken. The word is only for a late answer, never on
    top of one, and is not what "Latency" in the log measures."""
    m = ud.Mouth.__new__(ud.Mouth)
    m.s, m.gen, m.busy, m.lang_hint = {"private_voice": False}, 0, False, "zh"
    m.q, m.ready = queue.Queue(), queue.Queue()
    m.turn, m.words = ud.Turn(0, 0), {}
    monkeypatch.setattr(m, "_edge", lambda text: ("sound", 24000))
    monkeypatch.setattr(ud.lang, "fixed_reply", lambda: "")
    ran = []
    monkeypatch.setattr(
        ud.threading,
        "Thread",
        lambda target, **k: SimpleNamespace(start=lambda: ran.append(target)),
    )
    monkeypatch.setattr(ud.time, "sleep", lambda s: None)
    m.soon("帮我打开第一个视频")
    if answer_after is not None:
        m.turn.mark("first_sentence")
    ran[0]()
    assert m.ready.empty() is not plays
    if plays:
        assert m.ready.get()[1] in ud.lang.SOON["zh"]["do"]
