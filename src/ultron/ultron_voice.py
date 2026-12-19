"""Ultron's voice: a deep neural voice plus a metallic, layered effect.

Used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.
Where the voice comes from, first that works (each per language: zh, ja, es, en):
1. ULTRON_TTS_URL: your own local voice server, POST {"text","lang","voice"}
   (e.g. 声坊: http://127.0.0.1:7860/v1/tts)
   -> audio file (wav/flac/ogg). ULTRON_TTS_VOICE_<LANG> picks the voice per language.
2. ElevenLabs: ELEVENLABS_API_KEY + ELEVENLABS_VOICE (one multilingual voice keeps the
   same Ultron in every language) or ELEVENLABS_VOICE_<LANG>.
3. Edge neural voices (online; an unofficial read-aloud endpoint: fine for yourself,
   ULTRON_EDGE=0 to never use it).
4. The desktop app's offline Windows voice (SAPI) when all of these fail.
ponytail: plain numpy/scipy filters (comb + doubling + ring mod), no DSP library.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import threading

import numpy as np

VOICE = os.environ.get("ULTRON_VOICE", "en-US-ChristopherNeural")
PITCH = os.environ.get("ULTRON_PITCH", "-12Hz")
RATE = os.environ.get("ULTRON_RATE", "-6%")
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice.
HINDI_VOICE = os.environ.get("ULTRON_HINDI_VOICE", "hi-IN-MadhurNeural")
# Chinese / Japanese read by an English voice come out as noise: they get their own voice.
# Yunjian is the deepest Mandarin male voice, so the Ultron effect still fits it.
ZH_VOICE = os.environ.get("ULTRON_ZH_VOICE", "zh-CN-YunjianNeural")
JA_VOICE = os.environ.get("ULTRON_JA_VOICE", "ja-JP-KeitaNeural")
ES_VOICE = os.environ.get("ULTRON_ES_VOICE", "es-ES-AlvaroNeural")
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what Ultron actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


def pick_voice(text: str, voice: str | None = None, hint: str | None = None) -> str:
    """The Edge voice for this sentence: its language decides, then the user's choice."""
    from ultron import lang

    code = lang.text_language(text, hint) if lang.multilingual() else "en"
    if code in ("ja", "zh", "es"):
        return {"ja": JA_VOICE, "zh": ZH_VOICE, "es": ES_VOICE}[code]
    return HINDI_VOICE if is_hindi(text) else voice or VOICE


def _per_lang(name: str, code: str) -> str:
    return (
        os.environ.get(f"{name}_{code.upper()}", "").strip()
        or os.environ.get(name, "").strip()
    )


def _local_tts(text: str, code: str) -> tuple[np.ndarray, int] | None:
    """Your own voice server (ULTRON_TTS_URL), e.g. 声坊 on this PC."""
    url = os.environ.get("ULTRON_TTS_URL", "").strip()
    if not url:
        return None
    import httpx
    import soundfile as sf

    r = httpx.post(
        url,
        json={"text": text, "lang": code, "voice": _per_lang("ULTRON_TTS_VOICE", code)},
        timeout=float(os.environ.get("ULTRON_TTS_TIMEOUT", "20")),
    )
    r.raise_for_status()
    data, sr = sf.read(io.BytesIO(r.content), dtype="float32")
    return data, sr


def _elevenlabs(text: str, code: str) -> tuple[np.ndarray, int] | None:
    """ElevenLabs: one multilingual voice speaks every language with the same timbre."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice = _per_lang("ELEVENLABS_VOICE", code)
    if not key or not voice:
        return None
    import httpx

    model = os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    body = {"text": text, "model_id": model}
    if "multilingual_v2" not in model:  # v2 rejects/ignores language_code
        body["language_code"] = code
    r = httpx.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
        params={"output_format": "pcm_24000"},  # raw 16-bit mono: nothing to decode
        headers={"xi-api-key": key},
        json=body,
        timeout=15,
    )
    r.raise_for_status()
    return np.frombuffer(r.content, dtype="<i2").astype(np.float32) / 32768.0, 24000


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz.
    If the effect fails (scipy can trip over a half-imported torch on another
    thread), the clean voice is returned: never silence."""
    try:
        return _fx(audio, sr, amount)
    except Exception as exc:
        import logging

        logging.getLogger("ultron.voice").warning("Voice effect skipped: %s", exc)
        x = audio.mean(axis=1) if audio.ndim > 1 else audio
        return np.asarray(x, dtype=np.float32)


def _fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    from scipy.signal import butter, lfilter

    k = float(os.environ.get("ULTRON_FX", "1")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    a = np.zeros(d + 1)
    a[0], a[d] = 1.0, -0.5
    comb = lfilter([1.0], a, x)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    b, a2 = butter(2, 260 / (sr / 2))
    low = lfilter(b, a2, x)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    y = x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.9).astype(np.float32)


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late.

    scipy.signal alone took ~40 s to import on a busy PC, and the HUD waited on
    it before speaking the first sentence after every server start.
    """

    def load() -> None:
        import edge_tts  # noqa: F401
        import scipy.signal  # noqa: F401
        import soundfile  # noqa: F401

    threading.Thread(target=load, name="ultron-voice-warm", daemon=True).start()


def synth(
    text: str, voice: str | None = None, hint: str | None = None
) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio with the Ultron effect, sample rate).

    Tries your voice server, then ElevenLabs, then Edge; raises if none works (the
    desktop app then uses the offline Windows voice)."""
    import logging

    from ultron import lang

    code = lang.text_language(text, hint) if lang.multilingual() else "en"
    for source in (_local_tts, _elevenlabs):
        try:
            got = source(text, code)
        except Exception as exc:  # a voice server being down must not silence Ultron
            logging.getLogger("ultron.voice").warning(
                "%s failed (%s); trying the next voice", source.__name__, exc
            )
            continue
        if got is not None:
            return fx(*got), got[1]
    if os.environ.get("ULTRON_EDGE", "1").strip() in ("0", "false", "off"):
        raise RuntimeError("no voice configured (ULTRON_EDGE=0)")
    return _edge_synth(text, pick_voice(text, voice, hint))


def _edge_synth(text: str, edge_voice: str) -> tuple[np.ndarray, int]:
    import edge_tts
    import soundfile as sf

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text,
            edge_voice,
            rate=RATE,
            pitch=PITCH,
        ).stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return buf

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    return fx(data, sr), sr


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()


if __name__ == "__main__":
    import sys

    sr = 24000
    tone = np.sin(2 * np.pi * 220 * np.arange(sr) / sr).astype(np.float32) * 0.5
    y = fx(tone, sr)
    assert (
        y.shape == tone.shape and np.max(np.abs(y)) <= 0.91 and not np.allclose(y, tone)
    )
    assert np.allclose(fx(tone, sr, 0), tone)
    assert is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert is_hindi(
        "Aaj Hyderabad mein clear sky hai, temperature 23.7°C aur feels like 24.9°C."
    )
    assert is_hindi("नमस्ते सर")
    assert pick_voice("好的先生，计算器已经打开了。") == ZH_VOICE
    assert pick_voice("はい、電卓を開きました。") == JA_VOICE
    assert (
        pick_voice("Done, sir. Chrome is open.", "en-GB-RyanNeural")
        == "en-GB-RyanNeural"
    )
    assert pick_voice("已经在 Chrome 里打开了 YouTube。") == ZH_VOICE
    assert pick_voice("Listo, señor. Abrí el navegador.") == ES_VOICE
    assert pick_voice("Vale.", hint="es") == ES_VOICE
    assert pick_voice("Vale.") != ES_VOICE  # no hint: can't tell, stays English
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("ultron fx ok")
    if len(sys.argv) > 1:  # python -m ultron.ultron_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am Ultron. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
