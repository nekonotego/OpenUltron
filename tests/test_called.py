"""Hearing its name. The keyword spotter never got the audio in which the name was: as
soon as you spoke, that went to the recording only, and it never once fired."""

import collections
from types import SimpleNamespace

import numpy as np
import pytest

from ultron import ultron_desktop as d


class Mic:
    def __init__(self, levels, ears):
        self.levels, self.ears = list(levels), ears

    def read(self, n):
        if not self.levels:
            self.ears.restart.set()
        level = self.levels.pop(0) if self.levels else 0
        return np.full((n, 1), level, np.int16), False

    def waiting(self):
        return 0


@pytest.fixture
def ears():
    mouth = SimpleNamespace(
        speaking=False,
        last_spoke=0.0,
        said=collections.deque(),
        aec=SimpleNamespace(active=False, process=lambda data, at=None: data),
        stop=lambda: None,
        say=lambda t: None,
    )
    app = SimpleNamespace(
        s={**d._DEFAULTS},
        mouth=mouth,
        hud_listening=False,
        hud_talk=False,
        dictating=0,
        conversing=False,
        activity={},
        level=0.0,
        set_state=lambda s: None,
    )
    e = d.Ears(app)
    e.bursts, e.called = [], []
    e.burst_text = lambda wake, audio: e.bursts.append(len(audio)) or ""

    def hear(stream, *a, **k):
        e.called.append(k)
        while stream.levels and stream.levels[0] > 100:  # the rest of the sentence
            stream.levels.pop(0)

    e._hear = hear
    return e


def test_the_spotter_hears_the_name_while_you_speak(ears):
    got = []
    ears.kws = SimpleNamespace(
        ready=True,
        behind=0,
        accept=lambda c: got.append(1) or ("奥创" if len(got) == 18 else None),
    )
    ears._loop(Mic([10] * 12 + [3000] * 20 + [10] * 10, ears), None, None)
    assert ears.called == [{"wake_word": True}]
    assert not ears.bursts  # the big model needn't look for the name


def test_what_was_said_while_it_was_busy_is_not_lost(ears):
    """It looked at 2 s before the spotter's answer, and the name was earlier."""
    first = []
    ears._hear = lambda stream, stt, frames, *a, **k: first.append(
        (int(frames[0][0]), int(frames[-1][0]))
    )
    ears.kws = SimpleNamespace(behind=30)
    recent = collections.deque(
        [np.full(d.CHUNK, i, np.int16) for i in range(80)], maxlen=100
    )
    ears._called("奥创", None, None, recent, 100.0)
    # the name ended at 49: from 0.8 s before that, to the last thing heard
    assert first == [(40, 79)]
