"""Keyword wake word ("Ultron" / "奥创"), the way py-xiaozhi does it: sherpa-onnx's
streaming keyword spotter, offline, on the CPU.

Two 3.3M-parameter zipformer models (Apache-2.0, k2-fsa/sherpa-onnx releases):
- English (GigaSpeech, BPE tokens): "Ultron", "Hey Ultron", "OK Ultron". Japanese and
  Spanish speakers say the name too, so this one covers them.
- Chinese (WenetSpeech, pinyin tokens): "奥创", "嘿奥创", "你好奥创".

Unlike the Whisper check it replaces, it listens all the time (no loudness gate)
and costs a few % of one core. The models download once into ~/.openjarvis/kws in
the background; until they are there, or if anything fails, Ultron keeps the
Whisper wake check. ULTRON_WAKE=whisper turns this off.
"""

from __future__ import annotations

import hashlib
import logging
import os
import tarfile
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger("ultron.wake")

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models"
MODELS = {
    "en": "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01",
    "zh": "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01",
}
# The archives as published; a download that doesn't match is thrown away unused.
SHA256 = {
    "en": "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a",
    "zh": "b2f7c89690dc8ce4c6ed6afeab7cd800c36ad1421fb6b6302b4a4b194cf7f35f",
}
# Tokens worked out with sherpa_onnx.text2token (bpe / ppinyin), so no sentencepiece
# or pypinyin at runtime. A label after @ may not contain spaces.
# ULTRON_KWS_KEYWORDS_EN / _ZH: a file in this format replaces them.
KEYWORDS = {
    "en": [
        "▁ UL T RO N @ULTRON",
        "▁HE Y ▁ UL T RO N @HEY_ULTRON",
        "▁O K ▁ UL T RO N @OK_ULTRON",
    ],
    "zh": [
        "ào ch uàng :3.5 #0.08 @奥创",
        "h ēi ào ch uàng @嘿奥创",
        "n ǐ h ǎo ào ch uàng @你好奥创",
    ],
}


def enabled() -> bool:
    return os.environ.get("ULTRON_WAKE", "kws").strip().lower() != "whisper"


def models_dir() -> Path:
    from ultron.core.paths import get_config_dir

    return get_config_dir() / "kws"


def _files(model: Path) -> dict[str, Path] | None:
    """encoder/decoder/joiner (int8 when there) + tokens, or None if incomplete."""

    def pick(part: str) -> Path | None:
        found = sorted(model.glob(f"{part}-epoch-12-*.int8.onnx")) or sorted(
            model.glob(f"{part}-*.onnx")
        )
        return found[0] if found else None

    out = {p: pick(p) for p in ("encoder", "decoder", "joiner")}
    out["tokens"] = model / "tokens.txt"
    return out if all(v and v.exists() for v in out.values()) else None


def download(code: str, root: Path | None = None) -> Path:
    """Fetch and unpack one model (about 10 MB) if it isn't there yet."""
    import httpx

    root = root or models_dir()
    name = MODELS[code]
    target = root / name
    if _files(target):
        return target
    root.mkdir(parents=True, exist_ok=True)
    archive = root / f"{name}.tar.bz2"
    log.info("Downloading wake word model %s", name)
    digest = hashlib.sha256()
    with httpx.stream(
        "GET", f"{RELEASES}/{name}.tar.bz2", follow_redirects=True, timeout=120
    ) as r:
        r.raise_for_status()
        with archive.open("wb") as f:
            for part in r.iter_bytes():
                f.write(part)
                digest.update(part)
    if digest.hexdigest() != SHA256[code]:
        archive.unlink(missing_ok=True)
        raise ValueError(f"{name}: checksum mismatch, not using it")
    with tarfile.open(archive, "r:bz2") as tar:
        _safe_extract(tar, root)
    archive.unlink(missing_ok=True)
    return target


def _safe_extract(tar: tarfile.TarFile, root: Path) -> None:
    """Regular files and folders only, all inside root (also on Python < 3.11.4,
    which has no extractall(filter=...))."""
    base = root.resolve()
    for member in tar.getmembers():
        dest = (root / member.name).resolve()
        if not (member.isfile() or member.isdir()) or not dest.is_relative_to(base):
            raise ValueError(f"unsafe path in archive: {member.name}")
    try:
        tar.extractall(root, filter="data")
    except TypeError:  # old Python: members were checked above
        tar.extractall(root)


class KeywordWake:
    """Feed 16 kHz mic audio; `accept` returns the keyword heard, or None."""

    def __init__(
        self, root: Path | None = None, languages: tuple[str, ...] = ("en", "zh")
    ):
        self.root = root or models_dir()
        self.languages = languages
        self.ready = False
        self._spotters: list[tuple] = []  # (spotter, stream)
        self._lock = threading.Lock()

    def start(self, download_missing: bool = True) -> None:
        """Load the models (downloading them first if needed) on a background thread."""

        def load() -> None:
            try:
                self._load(download_missing)
            except Exception as exc:
                log.warning("Keyword wake word unavailable (%s); using Whisper", exc)

        threading.Thread(target=load, name="ultron-kws", daemon=True).start()

    def _keywords_file(self, code: str) -> Path:
        custom = os.environ.get(f"ULTRON_KWS_KEYWORDS_{code.upper()}", "").strip()
        if custom:
            return Path(custom)
        path = self.root / f"ultron-keywords-{code}.txt"
        path.write_text("\n".join(KEYWORDS[code]) + "\n", encoding="utf-8")
        return path

    def _load(self, download_missing: bool) -> None:
        import sherpa_onnx

        spotters = []
        for code in self.languages:
            model = self.root / MODELS[code]
            if not _files(model) and download_missing:
                model = download(code, self.root)
            files = _files(model)
            if not files:
                log.info("No %s wake word model in %s", code, model)
                continue
            spotter = sherpa_onnx.KeywordSpotter(
                tokens=str(files["tokens"]),
                encoder=str(files["encoder"]),
                decoder=str(files["decoder"]),
                joiner=str(files["joiner"]),
                keywords_file=str(self._keywords_file(code)),
                num_threads=1,
                sample_rate=16000,
                feature_dim=80,
                max_active_paths=4,
                keywords_score=float(os.environ.get("ULTRON_KWS_SCORE", "1.5")),
                keywords_threshold=float(
                    os.environ.get("ULTRON_KWS_THRESHOLD", "0.25")
                ),
                num_trailing_blanks=1,
                provider="cpu",
            )
            spotters.append((spotter, spotter.create_stream()))
        with self._lock:
            self._spotters = spotters
            self.ready = bool(spotters)
        if spotters:
            log.info("Keyword wake word on (%s)", ", ".join(self.languages))

    def _gain(self, x: np.ndarray) -> np.ndarray:
        """Bring a quiet laptop mic up to a level the models were trained on. Found
        live: peaks around 3% of full scale, where "Ultron" was never spotted. The
        gain follows the loudest recent sound (slow decay) and is capped at 20x so
        silence stays quiet."""
        peak = float(np.max(np.abs(x))) if len(x) else 0.0
        self._peak = max(peak, getattr(self, "_peak", 0.0) * 0.995)
        gain = min(20.0, max(1.0, 0.5 / max(self._peak, 1e-4)))
        return np.clip(x * gain, -1.0, 1.0)

    def accept(self, chunk: np.ndarray) -> str | None:
        """16 kHz int16 or float32 audio -> the keyword, if one just ended."""
        if not self.ready:
            return None
        x = chunk.astype(np.float32)
        if chunk.dtype == np.int16:
            x /= 32768.0
        x = self._gain(x)
        hit = None
        with self._lock:
            for spotter, stream in self._spotters:
                stream.accept_waveform(16000, x)
                while spotter.is_ready(stream):
                    spotter.decode_stream(stream)
                    word = spotter.get_result(stream)
                    if word:
                        hit = hit or word
                        spotter.reset_stream(stream)  # don't fire twice on one word
        return hit
