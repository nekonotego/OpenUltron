"""Voice identification: Ultron answers only its owner's voice.

On first start (or "learn my voice") the owner talks three times; Ultron keeps
a voiceprint (the average speaker embedding) in ~/.openjarvis/voiceid/. After that
every utterance is compared with it, and other voices (its own echo, the TV,
other people) are ignored.

Model: WeSpeaker ResNet34 trained on VoxCeleb (CC BY 4.0), run with onnxruntime.
Input is 80-band Kaldi-style log-mel filterbanks, computed here with numpy.
Without the model or a voiceprint, everyone is let through (the feature is off).
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache

import numpy as np

from ultron.core.paths import get_config_dir

log = logging.getLogger("ultron.voice_id")
DIR = get_config_dir() / "voiceid"
MODEL = DIR / "voxceleb_resnet34_LM.onnx"
PRINT = DIR / "owner.npy"
# Owner scored 0.36-0.54 live (enrolled in the window, heard by the desktop mic);
# other voices ~0.1. ponytail: one global threshold; tune with ULTRON_VOICE_ID.
# Live test (laptop mic array, owner talking): 0.29, 0.37, 0.45, 0.47; the 0.29 was
# turned away at 0.3. Other people score near 0 to 0.2 with this model.
THRESHOLD = float(os.environ.get("ULTRON_VOICE_ID", "0.25"))
# The voiceprint also learns from clips that are clearly the owner (on this mic, in
# this room), so the match gets better with use. Only clear matches teach it.
LIVE = DIR / "owner-live.npy"
LEARN_FROM = 0.40
# Within a minute of a sure match (same conversation), the same speaker needs only this.
TRUSTED_LINE = 0.15
# ...and never drifts far from the voice setup, so nobody can slowly teach it theirs.
MAX_DRIFT = 0.80  # the learned print must stay this similar to the set-up one
MIN_SECONDS = 0.8  # shorter clips ("yes", "stop") can't be judged: let them through
SR = 16000
# Read-aloud lines for learning a voice, like phone assistants use.
LINES = [
    "Ultron, what's the weather like today?",
    "Ultron, open my email and read the latest message.",
    "Ultron, set a timer for ten minutes and remind me to stretch.",
]


@lru_cache(maxsize=1)
def _mel_bank() -> np.ndarray:
    """Kaldi's 80 triangular mel filters over 256 FFT bins (20 Hz to 8 kHz)."""

    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    edges = np.linspace(mel(20.0), mel(SR / 2), 82)
    bins = mel(np.arange(256) * SR / 512)
    lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    up = (bins - lo) / (mid - lo)
    down = (hi - bins) / (hi - mid)
    return np.maximum(0.0, np.minimum(up, down))  # (80, 256)


def fbank(audio: np.ndarray) -> np.ndarray:
    """(frames, 80) log-mel features, mean-normalized, like Kaldi/WeSpeaker."""
    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


URL = (
    "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM"
    "/resolve/main/voxceleb_resnet34_LM.onnx"
)
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"


def ensure_model() -> bool:
    """Ensure the cached model matches its pinned checksum, downloading if needed."""
    import hashlib

    import httpx

    try:
        if MODEL.exists():
            if hashlib.sha256(MODEL.read_bytes()).hexdigest() == SHA256:
                return True
            log.warning(
                "Cached voice model didn't match its checksum; downloading again"
            )
            MODEL.unlink()

        DIR.mkdir(parents=True, exist_ok=True)
        tmp = MODEL.with_suffix(".part")
        r = httpx.get(URL, follow_redirects=True, timeout=120)
        r.raise_for_status()
        tmp.write_bytes(r.content)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != SHA256:
            tmp.unlink()
            log.warning("Voice model download didn't match its checksum")
            return False
        tmp.replace(MODEL)
        return True
    except Exception as exc:
        log.warning("Voice model download failed: %s", exc)
        return False


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    return ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def to_16k(pcm: np.ndarray, rate: int) -> np.ndarray:
    """float audio at `rate` Hz -> 16 kHz, low-passed first.

    The window's mic runs at 48 kHz. Plain interpolation down to 16 kHz folds
    everything above 8 kHz back into the voice band, so the voiceprint of the same
    person came out different from the one learned from decoded (properly resampled)
    recordings, and the owner was turned away as "not your voice" (live, 2026-12-20).
    """
    pcm = np.asarray(pcm, dtype=np.float32)
    if rate == SR or not len(pcm):
        return pcm
    if rate > SR:  # windowed-sinc low-pass at 7.6 kHz before dropping samples
        fc = 0.95 * (SR / 2) / rate
        n = np.arange(-64, 65)
        taps = 2 * fc * np.sinc(2 * fc * n) * np.blackman(len(n))
        pcm = np.convolve(pcm, (taps / taps.sum()).astype(np.float32), mode="same")
    t = np.arange(0, len(pcm), rate / SR)
    return np.interp(t, np.arange(len(pcm)), pcm).astype(np.float32)


def embed(audio: np.ndarray) -> np.ndarray:
    """Unit-length 256-number voiceprint of one clip (16 kHz float audio)."""
    out = _session().run(None, {"feats": fbank(audio)[None]})[0][0]
    return out / np.linalg.norm(out)


def enroll(clips: list[np.ndarray]) -> None:
    """Save the owner's voiceprint: the average of a few clips of them talking."""
    mean = np.mean([embed(c) for c in clips], axis=0)
    DIR.mkdir(parents=True, exist_ok=True)
    np.save(PRINT, mean / np.linalg.norm(mean))
    LIVE.unlink(missing_ok=True)  # a new voice setup starts learning over
    _owner.cache_clear()
    _live.cache_clear()


def forget() -> bool:
    """Delete the voiceprint (everyone is heard again). True if there was one."""
    had = PRINT.exists()
    PRINT.unlink(missing_ok=True)
    LIVE.unlink(missing_ok=True)
    _owner.cache_clear()
    _live.cache_clear()
    return had


@lru_cache(maxsize=1)
def _owner() -> np.ndarray | None:
    return np.load(PRINT) if PRINT.exists() else None


@lru_cache(maxsize=1)
def _live() -> np.ndarray | None:
    try:
        return np.load(LIVE) if LIVE.exists() else None
    except Exception:
        return None


def _learn(e: np.ndarray) -> None:
    """Move the live voiceprint a little toward a clip that is clearly the owner."""
    base = _live()
    if base is None:
        base = _owner()
    new = 0.9 * base + 0.1 * e
    new = new / np.linalg.norm(new)
    if float(new @ _owner()) < MAX_DRIFT:
        log.info("Voiceprint not updated: would drift too far from the voice setup")
        return
    try:
        np.save(LIVE, new / np.linalg.norm(new))
        _live.cache_clear()
    except Exception as exc:
        log.info("Voiceprint not updated: %s", exc)


def active() -> bool:
    return MODEL.exists() and _owner() is not None


def _speech_seconds(audio: np.ndarray) -> float:
    """Seconds of actual voice: a short "yes" in a 1.5 s clip is mostly silence, and
    judging the silence rejected the owner. ponytail: 20 ms frames above 15% of the
    loudest frame; a VAD model if this misjudges noisy rooms."""
    frames = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(frames):
        return 0.0
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    return float((rms > 0.15 * rms.max()).sum() * 0.02) if rms.max() > 0 else 0.0


def _voiced_span(audio: np.ndarray) -> np.ndarray:
    """The clip from its first to its last voiced frame (same 15% rule, 0.1 s margin).
    The mic keeps up to 1 s from before you spoke; averaged into the voiceprint that
    silence would lower the owner's score."""
    frames = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(frames):
        return audio
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    on = np.flatnonzero(rms > 0.15 * rms.max()) if rms.max() > 0 else []
    if not len(on):
        return audio
    return audio[max(0, (on[0] - 5) * 320) : (on[-1] + 6) * 320]


def score(audio: np.ndarray) -> float | None:
    """Similarity to the owner (about -1..1), or None when it can't be judged."""
    if not active() or _speech_seconds(audio) < MIN_SECONDS:
        return None
    e = embed(_voiced_span(audio))
    s = float(e @ _owner())
    live = _live()
    if live is not None:
        s = max(s, float(e @ live))
    if s >= LEARN_FROM:
        _learn(e)
    return s


def is_owner(audio: np.ndarray, line: float | None = None) -> bool:
    """True unless voice ID is on and this clearly isn't the owner speaking."""
    line = THRESHOLD if line is None else line
    try:
        s = score(audio)
    except Exception as exc:  # a broken model must never make Ultron deaf
        log.warning("Voice ID failed: %s", exc)
        return True
    if s is not None:
        log.info("Voice ID score %.2f (threshold %.2f)", s, line)
    return s is None or s >= line
