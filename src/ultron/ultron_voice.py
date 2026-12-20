"""Ultron's voice, used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.

Which voice speaks is set in ~/.openjarvis/voice.json (the HUD's voice settings write it):

* ``ultron``     - the default: a deep Edge neural voice plus a metallic, layered effect,
                   with a matching male voice for Chinese, Japanese, Spanish, Korean and Hindi;
* ``edge``       - any Microsoft Edge neural voice (free, online), one per language;
* ``custom``     - your own TTS server (Shengfang or any other) with an OpenAI-style
                   ``/v1/audio/speech`` endpoint; ULTRON_TTS_URL overrides its address;
* ``elevenlabs`` - an ElevenLabs voice (needs an API key).
* ``voicevox``   - a VOICEVOX-compatible engine (AivisSpeech Engine with your own .aivmx model, or
                   VOICEVOX) for Japanese; other languages use the custom server if one is set, else Edge.

The metallic effect can be put on any of them ("effect": 0 = clean, 1 = Ultron, 2 = heavy).
ponytail: plain numpy/scipy filters (comb + doubling + ring mod), no DSP library.
Tune the Ultron voice with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import threading
from typing import Any

import numpy as np

VOICE = os.environ.get("ULTRON_VOICE", "en-US-ChristopherNeural")
PITCH = os.environ.get("ULTRON_PITCH", "-12Hz")
RATE = os.environ.get("ULTRON_RATE", "-6%")
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice.
HINDI_VOICE = os.environ.get("ULTRON_HINDI_VOICE", "hi-IN-MadhurNeural")
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what Ultron actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


# Ultron's own voice in other languages: deep male neural voices, same effect on top.
ULTRON_VOICES = {
    "zh": "zh-CN-YunjianNeural",
    "ja": "ja-JP-KeitaNeural",
    "es": "es-ES-AlvaroNeural",
    "ko": "ko-KR-InJoonNeural",
    "hi": HINDI_VOICE,
}
# Edge voices used for a language the user left on "auto".
EDGE_DEFAULTS = {
    "en": "en-US-AndrewNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "ja": "ja-JP-NanamiNeural",
    "es": "es-ES-ElviraNeural",
    "ko": "ko-KR-SunHiNeural",
    "hi": "hi-IN-SwaraNeural",
}
LANGS = tuple(EDGE_DEFAULTS)
PROVIDERS = ("ultron", "edge", "custom", "elevenlabs", "voicevox")
_ES_WORDS = set(
    "el la los las que de y en un una es por para con no se lo como pero muy está "
    "estoy hola gracias sí también ahora hoy tengo tienes puedo puedes".split()
)


def language(text: str) -> str:
    """The language a sentence is spoken in: en, zh, ja, es, ko or hi.

    By script (kana means Japanese even with kanji in it), then Spanish marks or words.
    """
    if re.search("[\u3040-\u30ff]", text):
        return "ja"
    if re.search("[\uac00-\ud7af]", text):
        return "ko"
    if re.search("[\u4e00-\u9fff]", text):
        return "zh"
    if is_hindi(text):
        return "hi"
    if re.search("[ñ¿¡]", text, re.I):
        return "es"
    words = re.findall(r"[a-záéíóúü]+", text.lower())
    hits = sum(w in _ES_WORDS for w in words)
    return "es" if hits >= 2 and hits >= 0.3 * len(words) else "en"


# -- settings ---------------------------------------------------------------------------------


def _file():
    from ultron.core.paths import get_config_dir

    return get_config_dir() / "voice.json"


def _defaults() -> dict[str, Any]:
    return {
        "provider": "ultron",
        "effect": None,  # None: the Ultron voice gets the effect, the others are clean
        "edge": {lang: "" for lang in LANGS},  # "" = auto (EDGE_DEFAULTS)
        "custom": {"url": "", "voice": "", "model": "", "api_key": ""},
        "elevenlabs": {"voice_id": "", "model": "", "api_key": ""},
        # AivisSpeech Engine listens on 10101, VOICEVOX on 50021; speaker = a style id from /speakers
        "voicevox": {"url": "http://127.0.0.1:10101", "speaker": ""},
    }


def settings() -> dict[str, Any]:
    """The saved voice settings, filled in with defaults (keys included: server side only)."""
    out = _defaults()
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    if saved.get("provider") in PROVIDERS:
        out["provider"] = saved["provider"]
    eff = saved.get("effect")
    if isinstance(eff, (int, float)) and not isinstance(eff, bool):
        out["effect"] = max(0.0, min(2.0, float(eff)))
    for group in ("edge", "custom", "elevenlabs", "voicevox"):
        part = saved.get(group)
        if isinstance(part, dict):
            for k in out[group]:
                if isinstance(part.get(k), str):
                    out[group][k] = part[k].strip()[:500]
    url = os.environ.get("ULTRON_TTS_URL", "").strip()
    if url:  # set outside the app (e.g. Shengfang's installer): use that server
        out["custom"]["url"] = url
        if not saved.get("provider"):
            out["provider"] = "custom"
    return out


def public_settings() -> dict[str, Any]:
    """Settings for the HUD: API keys are never sent back, only whether one is saved."""
    s = settings()
    for group in ("custom", "elevenlabs"):
        s[group]["has_key"] = bool(s[group].pop("api_key"))
    s["has_env_key"] = {
        "custom": bool(os.environ.get("ULTRON_TTS_KEY")),
        "elevenlabs": bool(os.environ.get("ELEVENLABS_API_KEY")),
    }
    s["url_from_env"] = bool(os.environ.get("ULTRON_TTS_URL", "").strip())
    return s


def save_settings(new: dict[str, Any]) -> dict[str, Any]:
    """Save what the HUD sent. An empty api_key keeps the saved key; "-" deletes it."""
    old = settings()
    merged = {
        "provider": new.get("provider", old["provider"]),
        "effect": new.get("effect", old["effect"]),
    }
    if merged["provider"] not in PROVIDERS:
        raise ValueError("unknown voice provider")
    for group in ("edge", "custom", "elevenlabs", "voicevox"):
        part = dict(old[group])
        incoming = new.get(group) if isinstance(new.get(group), dict) else {}
        for k in part:
            v = incoming.get(k)
            if not isinstance(v, str):
                continue
            if k == "api_key":
                part[k] = "" if v.strip() == "-" else (v.strip() or part[k])
            else:
                part[k] = v.strip()[:500]
        merged[group] = part
    for url in (merged["custom"]["url"], merged["voicevox"]["url"]):
        if url and not re.match(r"^https?://", url, re.I):
            raise ValueError(
                "the TTS server address must start with http:// or https://"
            )
    if merged["voicevox"]["speaker"] and not merged["voicevox"]["speaker"].isdigit():
        raise ValueError("the VOICEVOX speaker must be a style id (a number)")
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    return public_settings()


_EDGE_LIST: list[dict[str, str]] = []


def edge_voices() -> list[dict[str, str]]:
    """Edge's neural voices for the languages Ultron speaks (fetched once, online)."""
    if not _EDGE_LIST:
        import edge_tts

        for v in asyncio.run(edge_tts.list_voices()):
            lang = v.get("Locale", "")[:2].lower()
            if lang in LANGS:
                _EDGE_LIST.append(
                    {
                        "name": v["ShortName"],
                        "lang": lang,
                        "locale": v.get("Locale", ""),
                        "gender": v.get("Gender", ""),
                    }
                )
    return _EDGE_LIST


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz."""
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


def _edge(text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz") -> bytes:
    import edge_tts

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text, voice, rate=rate, pitch=pitch
        ).stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return buf

    return asyncio.run(grab())


def _custom(text: str, c: dict[str, str], lang: str) -> bytes:
    """An OpenAI-style /v1/audio/speech server: Shengfang, or any other."""
    import httpx

    if not c["url"]:
        raise RuntimeError("no TTS server address set")
    key = c["api_key"] or os.environ.get("ULTRON_TTS_KEY", "")
    r = httpx.post(
        c["url"],
        json={
            "model": c["model"] or "tts-1",
            "input": text,
            "voice": c["voice"] or "default",
            "response_format": "wav",
            "language": lang,
        },
        headers={"Authorization": f"Bearer {key}"} if key else {},
        timeout=60,
    )
    r.raise_for_status()
    return r.content


def _voicevox(text: str, v: dict[str, str]) -> bytes:
    """VOICEVOX ENGINE API (AivisSpeech Engine has the same): audio_query, then synthesis."""
    import httpx

    if not v["speaker"]:
        raise RuntimeError("no VOICEVOX speaker chosen")
    base = v["url"].rstrip("/")
    q = httpx.post(
        f"{base}/audio_query",
        params={"text": text, "speaker": v["speaker"]},
        timeout=30,
    )
    q.raise_for_status()
    r = httpx.post(
        f"{base}/synthesis", params={"speaker": v["speaker"]}, json=q.json(), timeout=60
    )
    r.raise_for_status()
    return r.content


def voicevox_speakers(url: str = "") -> list[dict[str, Any]]:
    """Every style of every voice in the engine: {name, style, id}."""
    import httpx

    base = (url or settings()["voicevox"]["url"]).rstrip("/")
    if not re.match(r"^https?://", base, re.I):
        raise ValueError("bad address")
    r = httpx.get(f"{base}/speakers", timeout=10)
    r.raise_for_status()
    return [
        {"name": sp.get("name", ""), "style": st.get("name", ""), "id": st.get("id")}
        for sp in r.json()
        for st in sp.get("styles", [])
        if isinstance(st.get("id"), int)
    ]


def _elevenlabs(text: str, e: dict[str, str]) -> bytes:
    from ultron.speech.elevenlabs_tts import ElevenLabsTTSBackend

    tts = ElevenLabsTTSBackend(
        api_key=e["api_key"], model=e["model"], voice_id=e["voice_id"]
    )
    return tts.synthesize(text, output_format="wav").audio


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio, sample rate) in the chosen voice.

    ``voice`` is the desktop app's own pick for the English Ultron voice.
    Needs internet except with a local custom server.
    """
    import soundfile as sf

    s = settings()
    provider, lang = s["provider"], language(text)
    if provider == "custom":
        data = _custom(text, s["custom"], lang)
    elif provider == "elevenlabs":
        data = _elevenlabs(text, s["elevenlabs"])
    elif provider == "voicevox" and lang == "ja":
        data = _voicevox(text, s["voicevox"])
    elif provider == "voicevox":  # these engines speak Japanese only
        data = (
            _custom(text, s["custom"], lang)
            if s["custom"]["url"]
            else _edge(text, s["edge"].get(lang) or EDGE_DEFAULTS[lang])
        )
    elif provider == "edge":
        data = _edge(text, s["edge"].get(lang) or EDGE_DEFAULTS[lang])
    else:
        name = ULTRON_VOICES.get(lang) or voice or VOICE
        data = _edge(text, name, RATE, PITCH)
    audio, sr = sf.read(io.BytesIO(data), dtype="float32")
    effect = s["effect"]
    if (
        effect is None
    ):  # the Ultron voice keeps its effect (ULTRON_FX), others are clean
        effect = None if provider == "ultron" else 0.0
    return fx(audio, sr, effect), sr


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
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("ultron fx ok")
    if len(sys.argv) > 1:  # python -m ultron.ultron_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am Ultron. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
