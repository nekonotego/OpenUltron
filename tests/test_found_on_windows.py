"""What the first tests by hand on a real PC found."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from ultron import ultron_voice as v
from ultron.server import ultron_brain as b


@pytest.fixture
def windows(monkeypatch):
    """SAPI with only the voices of an English Windows."""
    used = SimpleNamespace(voice=None, text="")

    class Talker:
        def GetVoices(self, wanted):  # noqa: N802
            has = wanted == "Language=409"
            return SimpleNamespace(Count=int(has), Item=lambda i: "Zira")

        def Speak(self, text, flags):  # noqa: N802
            used.voice, used.text = self.Voice, text

    out = SimpleNamespace(
        Format=SimpleNamespace(Type=0), GetData=lambda: (0, 64, 0, 192)
    )
    client = SimpleNamespace(
        CreateObject=lambda name: Talker() if name.endswith("SpVoice") else out
    )
    com = SimpleNamespace(CoInitialize=lambda: None, client=client)
    monkeypatch.setitem(sys.modules, "comtypes", com)
    monkeypatch.setitem(sys.modules, "comtypes.client", client)
    return used


def test_a_voice_of_another_language_never_stands_in(windows, monkeypatch):
    """An English Windows voice said only the numbers in a Japanese sentence."""
    for said in ("16です。", "一共是三百块。"):
        with pytest.raises(v.NoVoice):
            v.offline(said)
    assert windows.voice is None


def test_english_is_read_by_windows(windows):
    sound, rate = v.offline("It is sixteen.")
    assert windows.voice == "Zira" and rate == 22050
    assert list(sound) == [0.5, -0.5]


def test_each_search_engine_is_asked_once():
    from ddgs.engines import ENGINES

    assert set(b._SEARCH_ENGINES) <= set(ENGINES["text"])


def test_a_search_opens_no_port_to_the_network(monkeypatch):
    """Windows' firewall asked whether Python may be reached from the network."""
    import ddgs.http_client as client

    made = {}
    monkeypatch.setattr(client.primp, "Client", lambda **k: made.update(k))
    b._system_dns()
    client.HttpClient()
    assert made["dns_resolver"] == "system"


def test_a_short_stop_cuts_it_off():
    from ultron.ultron_desktop import is_barge_in

    said = ["东京塔高三百三十三米，位于港区。"]
    for heard in ("停。", "停下", "别说了", "等一下", "Stop.", "止めて", "やめて"):
        assert is_barge_in(heard, said), heard
    assert not is_barge_in("停", ["公交车站可以停车。"])
    assert not is_barge_in("嗯", said)
