"""Your own recordings as test samples, so tuning needs no re-testing by voice.

With "Save voice samples" on (tray menu, off by default), each thing Ultron hears is
kept in %USERPROFILE%\\.openjarvis\\samples: a 16 kHz WAV plus a JSON note of what
Whisper heard and how sure it was. Nothing leaves the PC. The newest 300 are kept.

"Re-check voice samples" (tray) runs every sample through the current model and
writes report.md there. If you type what you really said into a note's "expected"
field, the re-check also works out, per language, the "ask again" line that keeps
the most right answers and stops the most wrong ones, and saves it to
stt-thresholds.json, which Ultron then uses (a ULTRON_STT_MIN_LOGPROB_<LANG> line in
cloud-keys.env still wins).
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import time
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("ultron.samples")

KEEP = 300
SR = 16000


def home() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".openjarvis"


def samples_dir() -> Path:
    return home() / "samples"


def thresholds_file() -> Path:
    return home() / "stt-thresholds.json"


class _Burst:
    """A wake-word attempt: only the short model's text, no confidence numbers."""

    def __init__(self, text: str):
        self.text, self.lang, self.share = text, "", 0.0
        self.logprob, self.ratio, self.confident = 0.0, 0.0, False


def save_burst(audio: np.ndarray, text: str, woke: bool) -> Path | None:
    """Keep a loud moment checked for the wake word (to tune the wake word later)."""
    return save(audio, _Burst(text), {"kind": "wake", "woke": woke})


def save(
    audio: np.ndarray, heard, extra: dict | None = None, root: Path | None = None
) -> Path | None:
    """Keep one utterance (float32 at 16 kHz) and what was heard. Never raises."""
    try:
        root = root or samples_dir()
        root.mkdir(parents=True, exist_ok=True)
        stem = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
        with wave.open(str(root / f"{stem}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        note = {
            "heard": heard.text,
            "lang": heard.lang,
            "share": round(heard.share, 3),
            "logprob": round(heard.logprob, 3),
            "ratio": round(heard.ratio, 3),
            "confident": heard.confident,
            "expected": "",  # type what you really said here, for the re-check
            **(extra or {}),
        }
        (root / f"{stem}.json").write_text(
            json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        _trim(root)
        return root / f"{stem}.wav"
    except Exception:
        log.warning("Voice sample not saved", exc_info=True)
        return None


def _trim(root: Path) -> None:
    wavs = sorted(root.glob("*.wav"))
    for old in wavs[:-KEEP]:
        for f in (old, old.with_suffix(".json")):
            try:
                f.unlink()
            except OSError:
                pass


def load(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def matches(heard: str, expected: str) -> bool:
    a, b = _norm(heard), _norm(expected)
    if not b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def best_line(rows: list[tuple[float, bool]]) -> float | None:
    """The logprob line that keeps the most right and stops the most wrong
    (a wrong answer counts double: acting on a mishearing is worse than asking)."""
    if len(rows) < 5 or all(ok for _, ok in rows):
        return None
    cands = sorted({lp for lp, _ in rows})
    best, score = None, -1e9
    for c in cands:
        kept_right = sum(ok and lp >= c for lp, ok in rows)
        stopped_wrong = sum((not ok) and lp < c for lp, ok in rows)
        s = kept_right + 2 * stopped_wrong
        if s > score:
            best, score = c, s
    return round(best - 0.01, 2) if best is not None else None


def evaluate(transcribe_fn, root: Path | None = None, current=None) -> Path:
    """Re-run every sample; write report.md (and stt-thresholds.json when labelled).

    transcribe_fn(audio) -> Heard. current(lang) -> the line in use now."""
    root = root or samples_dir()
    rows = []
    for wav in sorted(root.glob("*.wav")):
        try:
            note = json.loads(wav.with_suffix(".json").read_text(encoding="utf-8"))
        except Exception:
            note = {}
        if note.get("kind") == "wake":
            continue  # wake-word attempts are for tuning the wake word, not Whisper
        try:
            h = transcribe_fn(load(wav))
        except Exception as exc:
            log.warning("Re-check failed on %s: %s", wav.name, exc)
            continue
        expected = str(note.get("expected") or "").strip()
        rows.append(
            {
                "file": wav.name,
                "lang": h.lang,
                "logprob": h.logprob,
                "heard": h.text,
                "expected": expected,
                "ok": matches(h.text, expected) if expected else None,
            }
        )
    by_lang: dict[str, list[dict]] = {}
    for r in rows:
        by_lang.setdefault(r["lang"], []).append(r)
    lines = [
        "# Ultron voice sample re-check",
        "",
        f"{time.strftime('%Y-%m-%d %H:%M')} · {len(rows)} samples",
        "",
        "| language | samples | lowest | median | line now | asked again | labelled | right | suggested line |",  # noqa: E501
        "|---|---|---|---|---|---|---|---|---|",
    ]
    suggested = {}
    for code, rs in sorted(by_lang.items()):
        lps = sorted(r["logprob"] for r in rs)
        now = current(code) if current else -0.9
        labelled = [(r["logprob"], bool(r["ok"])) for r in rs if r["ok"] is not None]
        line = best_line(labelled)
        if line is not None:
            suggested[code] = line
        lines.append(
            f"| {code} | {len(rs)} | {lps[0]:.2f} | {lps[len(lps) // 2]:.2f} | {now:.2f} "  # noqa: E501
            f"| {sum(lp < now for lp in lps)} | {len(labelled)} "
            f"| {sum(ok for _, ok in labelled)} | {'' if line is None else f'{line:.2f}'} |"  # noqa: E501
        )
    lines += ["", "## Every sample (least sure first)", ""]
    for r in sorted(rows, key=lambda r: r["logprob"]):
        mark = "" if r["ok"] is None else (" ✓" if r["ok"] else " ✗")
        exp = f" — expected: {r['expected']}" if r["expected"] else ""
        lines.append(
            f"- `{r['file']}` [{r['lang']} {r['logprob']:.2f}]{mark} {r['heard']}{exp}"
        )
    report = root / "report.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if suggested:
        old = read_thresholds()
        thresholds_file().write_text(
            json.dumps({**old, **suggested}, indent=1), encoding="utf-8"
        )
    return report


def read_thresholds() -> dict[str, float]:
    try:
        data = json.loads(thresholds_file().read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in data.items()}
    except Exception:
        return {}
