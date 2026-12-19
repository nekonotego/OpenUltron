"""Echo cancelling for the desktop mic (WebRTC AEC3, via livekit's audio module).

Ultron knows exactly what it plays, so that audio is the far-end reference: every
10 ms of mic audio is paired with the same 10 ms of Ultron's own voice, and WebRTC
removes the voice from the mic. Then you can talk over Ultron from laptop speakers,
no headphones, and it doesn't hear itself as a command. Same idea as py-xiaozhi's
aec_engine.py (MIT), on a maintained pip package instead of bundled DLLs.

Fails open: no livekit, a bad frame, or ULTRON_AEC=0 just passes the mic through.
"""

from __future__ import annotations

import logging
import os
import threading
import time

import numpy as np

log = logging.getLogger("ultron.aec")

RATE = 16000
FRAME = RATE // 100  # WebRTC works in 10 ms frames
_MAX_FAILURES = 5


def _to_16k_int16(audio: np.ndarray, sr: int) -> np.ndarray:
    """Mono 16 kHz int16. Plain linear interpolation: plenty for an echo reference,
    and numpy only. (scipy's resampler probes for torch, which crashed when another
    thread was still importing it.)"""
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = np.asarray(x, dtype=np.float32)
    if sr != RATE and len(x):
        n = int(round(len(x) * RATE / sr))
        x = np.interp(np.arange(n) * (sr / RATE), np.arange(len(x)), x).astype(
            np.float32
        )
    return (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16)


class EchoCanceller:
    def __init__(self, noise_suppression: bool | None = None):
        self.active = False
        self._apm = None
        self._rtc = None
        self._far = np.zeros(0, np.int16)
        self._cursor = 0
        self._segments: list[tuple[float, np.ndarray]] = []  # (start time, audio)
        self._lock = threading.Lock()
        self._failures = 0
        if os.environ.get("ULTRON_AEC", "1").strip().lower() in (
            "0",
            "false",
            "off",
            "no",
        ):
            log.info("Echo cancelling off (ULTRON_AEC=0)")
            return
        if noise_suppression is None:
            noise_suppression = os.environ.get("ULTRON_NS", "0") == "1"
        try:
            from livekit import rtc

            self._rtc = rtc
            self._apm = rtc.AudioProcessingModule(
                echo_cancellation=True,
                noise_suppression=noise_suppression,
                high_pass_filter=True,
                auto_gain_control=False,  # keeps the noise floor estimate honest
            )
            self.active = True
            log.info("Echo cancelling on")
        except Exception as exc:  # no wheel, no native lib: just pass through
            log.warning("Echo cancelling unavailable (%s); mic passes through", exc)

    def play(self, audio: np.ndarray, sr: int, at: float | None = None) -> None:
        """Ultron is about to play this: it becomes the far-end reference."""
        if not self.active:
            return
        try:
            far = _to_16k_int16(audio, sr)
        except Exception as exc:  # never let echo cancelling stop Ultron speaking
            log.warning("Echo reference skipped: %s", exc)
            return
        with self._lock:
            rest = self._far[self._cursor :]
            self._far = np.concatenate([rest, far]) if len(rest) else far
            self._cursor = 0
            # The same audio on the clock, for mic chunks that carry capture times.
            now = time.monotonic() if at is None else at
            self._segments = [
                (t0, a) for t0, a in self._segments if t0 + len(a) / RATE > now - 5
            ] + [(now, far)]

    def stop(self) -> None:
        """Playback was cut off: nothing more is coming out of the speakers."""
        with self._lock:
            self._far = np.zeros(0, np.int16)
            self._cursor = 0
            now = time.monotonic()
            self._segments = [
                (t0, a[: max(0, int((now - t0) * RATE))]) for t0, a in self._segments
            ]

    def _far_at(self, t: float) -> np.ndarray:
        """The 10 ms of Ultron's voice that was playing at monotonic time t."""
        out = np.zeros(FRAME, np.int16)
        with self._lock:
            for t0, a in self._segments:
                i = int(round((t - t0) * RATE))
                if i + FRAME <= 0 or i >= len(a):
                    continue
                lo, hi = max(i, 0), min(i + FRAME, len(a))
                out[lo - i : hi - i] = a[lo:hi]
        return out

    def _next_far(self) -> np.ndarray:
        with self._lock:
            out = self._far[self._cursor : self._cursor + FRAME]
            self._cursor += FRAME
            if self._cursor >= len(self._far):
                self._far, self._cursor = np.zeros(0, np.int16), 0
        if len(out) < FRAME:
            out = np.concatenate([out, np.zeros(FRAME - len(out), np.int16)])
        return out

    def process(self, chunk: np.ndarray, captured: float | None = None) -> np.ndarray:
        """16 kHz int16 mic audio (whole 10 ms frames) -> the same, Ultron removed.

        `captured` is when the chunk's last sample was recorded (monotonic clock).
        With it, the matching 10 ms of Ultron's voice is looked up by time, so mic
        audio that waited in a queue still lines up. Found in review: without it,
        a few seconds of backlog paired old mic audio with Ultron's current voice."""
        if not self.active or len(chunk) % FRAME:
            return chunk
        rtc = self._rtc
        out = np.empty_like(chunk, dtype=np.int16)
        try:
            start = None if captured is None else captured - len(chunk) / RATE
            for i in range(0, len(chunk), FRAME):
                ref = (
                    self._next_far()
                    if start is None
                    else self._far_at(start + i / RATE)
                )
                far = rtc.AudioFrame(ref.tobytes(), RATE, 1, FRAME)
                self._apm.process_reverse_stream(far)
                near = rtc.AudioFrame(
                    np.ascontiguousarray(
                        chunk[i : i + FRAME], dtype=np.int16
                    ).tobytes(),
                    RATE,
                    1,
                    FRAME,
                )
                self._apm.process_stream(near)
                out[i : i + FRAME] = np.frombuffer(near.data, dtype=np.int16)
            self._failures = 0
            return out
        except Exception as exc:
            self._failures += 1
            if self._failures >= _MAX_FAILURES:
                self.active = False
                log.warning(
                    "Echo cancelling failed %d times; off (%s)", self._failures, exc
                )
            return chunk
