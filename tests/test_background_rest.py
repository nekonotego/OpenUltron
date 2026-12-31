"""In the background with the microphone off, Ultron gives its memory back."""

import threading
from types import SimpleNamespace

import pytest

from ultron import ultron_desktop as ud


class Models:
    """Stands in for the program with the speech models."""

    made: list = []

    def __init__(self):
        self.model, self.device, self.up = "small", "cpu", True
        self.wake = self.stt = object()
        Models.made.append(self)

    def alive(self):
        return self.up

    def close(self):
        self.up = False


@pytest.fixture
def ears(monkeypatch):
    Models.made = []
    monkeypatch.setattr("ultron.hearing.Hearing", Models)
    monkeypatch.setattr("ultron.wake_kws.enabled", lambda: False)
    e = ud.Ears.__new__(ud.Ears)
    e.hearing = e.kws = e.stt = e.burst_stt = e._rescue = None
    e.online, e.restart, e.told = True, threading.Event(), []
    e.app = SimpleNamespace(
        s={"listening": True, "mic": ""},
        hud_listening=False,
        hud_talk=False,
        set_state=lambda s: None,
        mouth=SimpleNamespace(tell=e.told.append),
    )
    yield e
    ud._LOADED.clear()


def test_a_short_mute_keeps_the_models_a_long_one_lets_them_go(ears, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ud.time, "time", lambda: now[0])
    monkeypatch.setattr(ears, "_read", lambda st: now.__setitem__(0, now[0] + 1), False)
    ears.app.s["listening"] = False
    ears._loop(None, None, None)
    assert ud.REST_AFTER_S <= now[0] - 1000 <= ud.REST_AFTER_S + 3


def test_the_window_listening_is_not_a_closed_microphone(ears, monkeypatch):
    reads = []

    def read(_st):
        reads.append(1)
        if len(reads) > 5000:
            ears.restart.set()

    monkeypatch.setattr(ears, "_read", read, False)
    now = [1000.0]
    monkeypatch.setattr(
        ud.time, "time", lambda: now.__setitem__(0, now[0] + 1) or now[0]
    )
    ears.app.hud_listening = True
    ears._loop(None, None, None)
    assert len(reads) > 5000  # only the restart ended it


def test_rest_then_wake_brings_new_models(ears):
    ears._wake_up()
    assert ud._stt_model() == "small" and ears.stt is not None
    ears._rest()
    assert not Models.made[0].up and ears.stt is None and not ud._LOADED
    ears._wake_up()
    assert len(Models.made) == 2 and ears.hearing.alive()


def test_turning_it_on_never_says_ready_before_it_can_hear(ears, monkeypatch):
    monkeypatch.setattr(ud, "save_settings", lambda s: None)
    app = ears.app
    app.ears, app.conversing = ears, False
    ud.UltronApp.mute(app, False)
    assert ears.told == []  # the ears say "waking", then "ready"
    ears._wake_up()
    ud.UltronApp.mute(app, False)
    assert ears.told == ["ready_name"]


def test_the_windows_server_is_left_alone_while_a_page_is_open(monkeypatch):
    import psutil

    def conn(status):
        return SimpleNamespace(
            laddr=SimpleNamespace(port=ud.HUD_PORT), status=status, pid=1
        )

    monkeypatch.setattr(
        psutil, "net_connections", lambda k: [conn("LISTEN"), conn("ESTABLISHED")]
    )
    assert not ud.rest_hud() and not ud._HUD_ASLEEP.is_set()


def test_listening_never_loads_pytorch():
    """400 MB in every program that listens, only because Kokoro had installed it."""
    import subprocess
    import sys

    code = (
        "import sys; from ultron.speech.light_whisper import WhisperModel; "
        "assert sys.modules.get('torch') is None and 'torch' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
