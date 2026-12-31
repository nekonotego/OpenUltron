"""The speech-to-text models in a program of their own (pythonw: no window).

They take most of Ultron's memory, on the graphics card too, and freeing them inside
the desktop app gives only part of it back: the libraries and the card's driver keep
theirs. A program that ends gives all of it back, so with the microphone off for a
while this one ends, and starts again when you turn it on."""

from __future__ import annotations

import logging
import threading
from types import SimpleNamespace
from typing import Any

log = logging.getLogger("ultron.desktop")

_KEPT = ("text", "start", "end", "avg_logprob", "compression_ratio")


def _worker(conn) -> None:  # noqa: ANN001
    from ultron import ultron_desktop as desk

    desk.log_to_file()
    try:
        wake, stt, device = desk.load_models()
        conn.send(("ready", (desk._stt_model(), device)))
    except Exception as exc:
        log.exception("Speech models not loaded")
        conn.send(("error", f"{type(exc).__name__}: {exc}"))
        return
    models = {"wake": wake, "stt": stt}
    while True:
        try:
            which, what, args, kwargs = conn.recv()
        except (EOFError, OSError):  # Ultron is gone, or doesn't need this any more
            return
        try:
            got = getattr(models[which], what)(*args, **kwargs)
            if what == "transcribe":  # plain values: no Whisper needed to read them
                got = [{k: getattr(seg, k) for k in _KEPT} for seg in got[0]]
            conn.send(("ok", got))
        except Exception as exc:
            conn.send(("error", f"{type(exc).__name__}: {exc}"))


class _Model:
    """Used like faster-whisper's WhisperModel; the other program does the work."""

    def __init__(self, home: Hearing, which: str):
        self._home, self._which = home, which

    def transcribe(self, audio, **kw):  # noqa: ANN001, ANN201
        got = self._home.ask(self._which, "transcribe", (audio,), kw)
        return [SimpleNamespace(**seg) for seg in got], None

    def detect_language(self, **kw):  # noqa: ANN201
        return self._home.ask(self._which, "detect_language", (), kw)


class Hearing:
    def __init__(self) -> None:
        """Start it and wait until the models are loaded."""
        import multiprocessing

        ctx = multiprocessing.get_context("spawn")
        self._lock = threading.Lock()
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(
            target=_worker, args=(child,), daemon=True, name="ultron-hearing"
        )
        self._proc.start()
        child.close()  # so that its end is noticed here
        self.model, self.device = self._answer()
        self.wake, self.stt = _Model(self, "wake"), _Model(self, "stt")

    def _answer(self) -> Any:
        kind, value = self._conn.recv()
        if kind == "error":
            raise RuntimeError(value)
        return value

    def ask(self, which: str, what: str, args: tuple, kw: dict) -> Any:
        with self._lock:
            self._conn.send((which, what, args, kw))
            return self._answer()

    def alive(self) -> bool:
        return self._proc.is_alive()

    def close(self) -> None:
        with self._lock:  # never in the middle of a sentence
            self._conn.close()
        self._proc.join(timeout=5)
        if self._proc.is_alive():
            self._proc.kill()
