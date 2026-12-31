"""faster-whisper without PyTorch.

CTranslate2 imports PyTorch and transformers when they are installed (Kokoro brings
them), only for converting models, which Ultron never does. That is about 400 MB in
every program that listens, so they are hidden while it is imported."""

from __future__ import annotations

import sys

_UNUSED = [m for m in ("torch", "transformers") if m not in sys.modules]
sys.modules.update(dict.fromkeys(_UNUSED))  # None: "not installed"
try:
    import ctranslate2
    from faster_whisper import WhisperModel
except ImportError:
    ctranslate2 = WhisperModel = None  # type: ignore[assignment, misc]
finally:
    for _m in _UNUSED:
        sys.modules.pop(_m, None)

__all__ = ["WhisperModel", "ctranslate2"]
