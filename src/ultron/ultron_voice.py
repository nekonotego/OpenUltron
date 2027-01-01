"""Ultron's voice, used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.

Which voice speaks is set in ~/.openjarvis/voice.json (the HUD's voice settings write it):

* ``ultron``     - the default: a deep Edge neural voice plus a metallic, layered effect,
                   with a matching male voice for Chinese, Japanese, Spanish, Korean and Hindi;
* ``edge``       - any Microsoft Edge neural voice (free, online), one per language;
* ``custom``     - your own TTS server, any with an OpenAI-style
                   ``/v1/audio/speech`` endpoint; ULTRON_TTS_URL overrides its address;
* ``elevenlabs`` - an ElevenLabs voice (needs an API key).

The metallic effect can be put on any of them ("effect": 0 = clean, 1 = Ultron, 2 = heavy).
ponytail: plain numpy/scipy filters (comb + doubling + ring mod), no DSP library.
Tune the Ultron voice with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX.
"""

from __future__ import annotations

import asyncio
import atexit
import io
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from ultron import llm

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
REPLY_LANGS = ("", "zh", "ja", "en", "es")
PROVIDERS = ("ultron", "edge", "custom", "elevenlabs", "sbv2")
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
        "reply_lang": "",  # "" = the language you spoke; "ja" = always Japanese, ...
        "effect": None,  # None: the Ultron voice gets the effect, the others are clean
        "edge": {lang: "" for lang in LANGS},  # "" = auto (EDGE_DEFAULTS)
        # langs: "ja" or "ja,zh" = this voice speaks only those; the rest use Edge
        "custom": {"url": "", "voice": "", "model": "", "api_key": "", "langs": ""},
        "elevenlabs": {"voice_id": "", "model": "", "api_key": ""},
        # A local Style-Bert-VITS2 folder, started only when first needed (see _sbv2)
        "sbv2": {"dir": "", "model": "", "style": "", "langs": "ja", "port": "5000"},
    }


def private() -> bool:
    """ "Private voice" in the tray menu: nothing said may leave this PC. Found in
    review: only the microphone's side kept to it, and the window still went online."""
    try:
        desk = _file().with_name("desktop.json").read_text(encoding="utf-8")
        return bool(json.loads(desk).get("private_voice"))
    except (OSError, ValueError, AttributeError):
        return False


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
    if saved.get("reply_lang") in REPLY_LANGS:
        out["reply_lang"] = saved["reply_lang"]
    eff = saved.get("effect")
    if isinstance(eff, (int, float)) and not isinstance(eff, bool):
        out["effect"] = max(0.0, min(2.0, float(eff)))
    for group in ("edge", "custom", "elevenlabs", "sbv2"):
        part = saved.get(group)
        if isinstance(part, dict):
            for k in out[group]:
                if isinstance(part.get(k), str):
                    out[group][k] = part[k].strip()[:500]
    url = os.environ.get("ULTRON_TTS_URL", "").strip()
    if url:  # set outside the app (e.g. by a TTS app's installer): use that server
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


_SAVING = threading.Lock()


def save_settings(new: dict[str, Any]) -> dict[str, Any]:
    """Save what the HUD sent. An empty api_key keeps the saved key; "-" deletes it."""
    with _SAVING:  # two at once would each forget what the other one set
        old = settings()
        merged = {
            "provider": new.get("provider", old["provider"]),
            "reply_lang": new.get("reply_lang", old["reply_lang"]),
            "effect": new.get("effect", old["effect"]),
        }
        if merged["reply_lang"] not in REPLY_LANGS:
            raise ValueError("unknown reply language")
        if merged["provider"] not in PROVIDERS:
            raise ValueError("unknown voice provider")
        for group in ("edge", "custom", "elevenlabs", "sbv2"):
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
        if merged["sbv2"]["port"] and not merged["sbv2"]["port"].isdigit():
            raise ValueError("the Style-Bert-VITS2 port must be a number")
        url = merged["custom"]["url"]
        if url and not re.match(r"^https?://", url, re.I):
            raise ValueError(
                "the TTS server address must start with http:// or https://"
            )
        # In one step: a PC that goes off meanwhile must not leave half a file.
        llm.write_private(_file(), json.dumps(merged, ensure_ascii=False, indent=1))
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
    """An OpenAI-style /v1/audio/speech server."""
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


def _elevenlabs(text: str, e: dict[str, str]) -> bytes:
    from ultron.speech.elevenlabs_tts import ElevenLabsTTSBackend

    tts = ElevenLabsTTSBackend(
        api_key=e["api_key"], model=e["model"], voice_id=e["voice_id"]
    )
    return tts.synthesize(text, output_format="wav").audio


def synth(
    text: str, voice: str | None = None, hint: str | None = None
) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio, sample rate) in the chosen voice.

    ``voice`` is the desktop app's own pick for the English Ultron voice. ``hint`` is
    the language you last spoke: a short Latin reply ("OK.", "Sí.") follows it.
    Needs internet except with a local custom server.
    """
    import soundfile as sf

    if private():
        raise RuntimeError("You chose the voice that uses no internet")
    s = settings()
    provider, lang = s["provider"], language(text)
    if (
        lang == "en"
        and hint in EDGE_DEFAULTS
        and hint != "en"
        and len(re.findall(r"\w+", text)) <= 3
    ):
        lang = hint
    group = s.get(provider) if provider in ("custom", "sbv2") else None
    only = [x.strip() for x in (group or {}).get("langs", "").split(",") if x.strip()]
    if group is not None and only and lang not in only:
        # this voice speaks only some languages (e.g. a Japanese-only character):
        # the rest use the Edge voice picked for that language
        data = _edge(text, s["edge"].get(lang) or EDGE_DEFAULTS[lang])
    elif provider in ("sbv2", "custom", "elevenlabs"):
        try:
            if provider == "sbv2":
                data = _sbv2(text, s["sbv2"], lang)
            elif provider == "custom":
                data = _custom(text, s["custom"], lang)
            else:
                data = _elevenlabs(text, s["elevenlabs"])
        except Exception:
            # Review: a stopped server, a slow first start, a key that ran out or a
            # sentence too long for the model must not silence Ultron: say it in the
            # Edge voice for that language instead.
            import logging

            logging.getLogger("ultron.voice").warning(
                "%s voice failed; using Edge for this sentence", provider, exc_info=True
            )
            data = _edge(text, s["edge"].get(lang) or EDGE_DEFAULTS[lang])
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
    try:
        return fx(audio, sr, effect), sr
    except Exception:  # found live: a broken scipy import must not silence Ultron
        import logging

        logging.getLogger("ultron.voice").warning(
            "Voice effect failed; speaking without it", exc_info=True
        )
        x = audio.mean(axis=1) if audio.ndim > 1 else audio
        return x.astype(np.float32), sr


# -- without the internet ---------------------------------------------------------------

_WINDOWS_LANG = {
    "en": ("409", "809"),
    "zh": ("804", "404"),
    "ja": ("411",),
    "es": ("C0A", "80A"),
}  # as Windows numbers them


class NoVoice(RuntimeError):
    """This PC has no voice for that language."""


def _windows_voice(text: str, code: str) -> tuple[np.ndarray, int]:
    """Windows' own voice for that language. Never another one: found live, an English
    voice given a Japanese sentence says only the numbers in it, in English."""
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    talker = comtypes.client.CreateObject("SAPI.SpVoice")
    for number in _WINDOWS_LANG[code]:
        found = talker.GetVoices(f"Language={number}")
        if found.Count:
            break
    else:
        raise NoVoice(code)
    talker.Voice = found.Item(0)
    out = comtypes.client.CreateObject("SAPI.SpMemoryStream")
    out.Format.Type = 22  # SAFT22kHz16BitMono
    talker.AudioOutputStream = out
    talker.Speak(text, 16)  # SVSFIsNotXML: wait until all of it is made
    sound = np.frombuffer(bytes(out.GetData()), dtype="<i2")
    if not len(sound):
        raise NoVoice(code)
    return sound.astype(np.float32) / 32768, 22050


def offline(text: str) -> tuple[np.ndarray, int]:
    """Read aloud by this PC alone. Raises NoVoice when it can't in that language."""
    code = language(text)
    return _windows_voice(text, code)


def speak(
    text: str, voice: str | None = None, hint: str | None = None
) -> tuple[np.ndarray, int, str]:
    """synth(), or the voice of this PC when you chose that or the other one fails.
    The third part says why it was this PC's: "private", "failed" or ""."""
    if private():
        return *offline(text), "private"
    try:
        return *synth(text, voice, hint=hint), ""
    except Exception as exc:
        import logging

        logging.getLogger("ultron.voice").warning(
            "Online voice failed (%s); using the offline voice", type(exc).__name__
        )
    return *offline(text), "failed"


# -- Style-Bert-VITS2, started on demand ------------------------------------------------
_SBV2: dict[str, Any] = {"proc": None, "token": ""}
_SBV2_LOCK = threading.Lock()
_SBV2_LANG = {"ja": "JP", "zh": "ZH", "en": "EN"}


def _port_open(port: int) -> bool:
    import socket

    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _sbv2_up(cfg: dict[str, str]) -> int:
    """Make sure the Style-Bert-VITS2 server is running; start it, hidden, if not.

    It runs from its own folder with its own environment: <dir>\\.venv\\Scripts\\pythonw.exe
    server_fastapi.py --cpu. pythonw plus CREATE_NO_WINDOW: no console window ever.
    Loading the model takes a while, so the first sentence waits up to two minutes."""
    import subprocess

    port = int(cfg.get("port") or 5000)
    if _port_open(port):
        return port
    with _SBV2_LOCK:
        if _port_open(port):
            return port
        proc = _SBV2["proc"]
        if proc is None or proc.poll() is not None:
            root = Path(cfg.get("dir", ""))
            exe = (
                root
                / ".venv"
                / ("Scripts/pythonw.exe" if os.name == "nt" else "bin/python")
            )
            if not (exe.is_file() and (root / "server_fastapi.py").is_file()):
                raise RuntimeError(
                    f"Style-Bert-VITS2 not found in {root} (needs .venv and server_fastapi.py)"
                )
            # Review: its own server_fastapi.py listens on every address with CORS open
            # and serves any .wav by path. Ours (sbv2_local_server.py, run with its
            # Python) listens on 127.0.0.1 only and wants this run's token.
            import secrets

            _SBV2["token"] = secrets.token_urlsafe(24)
            env = {**os.environ, "ULTRON_SBV2_TOKEN": _SBV2["token"]}
            _SBV2["proc"] = subprocess.Popen(  # noqa: S603 - fixed programs, the user's folder
                [
                    str(exe),
                    str(Path(__file__).with_name("sbv2_local_server.py")),
                    "--port",
                    str(port),
                    "--device",
                    "cpu",
                ],
                cwd=str(root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                _pid_file().write_text(str(_SBV2["proc"].pid), encoding="utf-8")
            except OSError:
                pass
        end = time.time() + 120
        while time.time() < end:
            if _port_open(port):
                return port
            # Ours may exit because the other Ultron process (desktop or server) won the
            # port: keep waiting for the port rather than failing at once.
            time.sleep(0.5)
    raise TimeoutError("Style-Bert-VITS2 did not start within two minutes")


def _pid_file() -> Path:
    return _file().parent / "sbv2.pid"


def _sbv2(text: str, cfg: dict[str, str], lang: str) -> bytes:
    """Review: waiting up to two minutes for the model to load left Ultron silent.
    Started on demand, it loads in the background; until it's ready, synth() says the
    sentence in the Edge voice (the fallback below), then switches over by itself."""
    import httpx

    port = int(cfg.get("port") or 5000)
    if not _port_open(port):
        if not _SBV2.get("starting"):
            _SBV2["starting"] = True

            def start() -> None:
                try:
                    _sbv2_up(cfg)
                except Exception as exc:
                    import logging

                    logging.getLogger("ultron.voice").warning(
                        "Voice server not started: %s", exc
                    )
                finally:
                    _SBV2["starting"] = False

            threading.Thread(
                target=start, daemon=True, name="ultron-sbv2-start"
            ).start()
        raise RuntimeError("Style-Bert-VITS2 is still starting")
    params = {
        "text": text,
        "model_name": cfg.get("model", ""),
        "language": _SBV2_LANG.get(lang, "JP"),
    }
    if cfg.get("style"):
        params["style"] = cfg["style"]
    # A whole reply (Telegram, the window's test) can be longer than one request may
    # be: say it in pieces of whole sentences and join them.
    pieces = _pieces(text, 300)
    clips, rate = [], 0
    import soundfile as sf

    for piece in pieces:
        r = httpx.get(
            f"http://127.0.0.1:{port}/voice",
            params={**params, "text": piece},
            headers={"X-Ultron-Token": _SBV2.get("token", "")},
            timeout=60,
        )
        r.raise_for_status()
        if len(pieces) == 1:
            return r.content
        audio, rate = sf.read(io.BytesIO(r.content), dtype="float32")
        clips.append(audio)
    out = io.BytesIO()
    sf.write(out, np.concatenate(clips), rate, format="WAV")
    return out.getvalue()


def _pieces(text: str, size: int) -> list[str]:
    """Whole sentences, at most `size` characters each (a longer sentence is cut)."""
    parts = re.findall(r"[^。！？!?\n]+[。！？!?]?\s*|\n+", text)
    out, cur = [], ""
    for part in parts:
        while len(part) > size:
            out.append(part[:size])
            part = part[size:]
        if len(cur) + len(part) > size and cur.strip():
            out.append(cur)
            cur = ""
        cur += part
    if cur.strip():
        out.append(cur)
    return [p.strip() for p in out if p.strip()] or [text[:size]]


def stop_servers() -> None:
    """Stop the voice server Ultron started (call on quit). One the user started stays.

    Review: the desktop app and the server are separate processes, and either may have
    started it, so the pid is kept in sbv2.pid. Style-Bert-VITS2 also starts a helper
    (pyopenjtalk_worker) in its own process group that outlives it; both go."""
    proc = _SBV2.get("proc")
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    _SBV2["proc"] = None
    try:
        pid = int(_pid_file().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return
    try:
        import psutil
    except ImportError:
        return
    try:
        root = psutil.Process(pid)
        if "sbv2_local_server.py" in " ".join(root.cmdline()):
            root.terminate()
    except Exception:
        pass  # already gone, or not ours any more (pid reused): leave it
    # Its helper, found by its folder: it may outlive the server we just stopped.
    folder = (
        os.path.normcase(os.path.abspath(settings()["sbv2"].get("dir") or ""))
        if settings()["sbv2"].get("dir")
        else ""
    )
    if folder:
        for p in psutil.process_iter(["cmdline", "cwd"]):
            try:
                line = " ".join(p.info.get("cmdline") or [])
                cwd = os.path.normcase(os.path.abspath(p.info.get("cwd") or ""))
                if "pyopenjtalk_worker" in line and cwd == folder:
                    p.terminate()
            except Exception:
                continue
    try:
        _pid_file().unlink()
    except OSError:
        pass


atexit.register(stop_servers)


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
