"""Why: on a quiet mic the first syllables stay under the loudness bar, so the
trigger fires on a later syllable and the first 1-3 characters never reach Whisper.
The pre-roll must reach back far enough, but never hand Ultron's own voice back."""

from types import SimpleNamespace

import numpy as np

from ultron.ultron_desktop import CHUNK, SR, PreRoll


def _chunk(rms: float) -> np.ndarray:
    return np.full(CHUNK, rms, np.int16)


def test_soft_start_reaches_whisper():
    # 0.7 s of soft first syllables (under the 500 bar), then the loud part.
    soft = [_chunk(350) for _ in range(round(0.7 * SR / CHUNK))]
    pre, mouth = PreRoll(), SimpleNamespace(speaking=False, last_spoke=0.0)
    for i, c in enumerate(soft):
        pre.append(c, at=100 + i * 0.08)
    kept = pre.frames(mouth)
    assert len(kept) == len(soft)  # the old 0.4 s buffer kept only 5 of these 9


def test_ultron_voice_left_out():
    pre = PreRoll()
    for i in range(12):
        pre.append(_chunk(300), at=10 + i * 0.08)
    # Ultron stopped talking at 10.5 s: only what came after it is kept.
    after = pre.frames(SimpleNamespace(speaking=False, last_spoke=10.5))
    assert len(after) == 5  # 10.56 ... 10.88
    # While it talks (barge-in), only the last 0.4 s, as before.
    assert len(pre.frames(SimpleNamespace(speaking=True, last_spoke=0.0))) == 5


def test_voice_id_ignores_the_silence_before():
    from ultron.voice_id import _voiced_span

    voice = np.sin(np.arange(SR) / 5).astype(np.float32) * 0.3
    clip = np.concatenate(
        [np.zeros(SR, np.float32), voice, np.zeros(SR // 2, np.float32)]
    )
    span = _voiced_span(clip)
    # only the voice plus 0.1 s on each side is judged
    assert SR <= len(span) <= SR + SR // 5 + 640
