"""Ultron desktop app: a tray icon that keeps Ultron running in the background
and always listening for "Ultron".

Run:  .venv\\Scripts\\pythonw.exe -m ultron.ultron_desktop
(the tray menu can also make it start with Windows).

Privacy by design:
- Microphone audio never leaves this PC. The wake word (openWakeWord) and
  speech-to-text (faster-whisper) both run locally. Only the sentence you say
  after "Ultron" is sent, as text, to the Ultron server on 127.0.0.1.
- After a reply Ultron listens for a follow-up for a few seconds only, so
  nearby conversation isn't transcribed and sent to the cloud.
- "Private voice" in the tray speaks with the offline Windows voice, so reply
  text isn't sent to Microsoft's online neural voice either.
- The mic pauses while the HUD page is listening (no double answers), and
  "Listening" in the tray turns it off completely.
"""

from __future__ import annotations

import collections
import ctypes
import functools
import json
import logging
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

import httpx
import numpy as np

from ultron import addressed, dictation, lang, samples, self_change, voice_id
from ultron.core.paths import get_config_dir

ROOT = Path(__file__).resolve().parents[2]
HOME_DIR = get_config_dir()
KEYS = HOME_DIR / "cloud-keys.env"
SETTINGS = HOME_DIR / "desktop.json"
API = "http://127.0.0.1:8000"
HUD_PORT = 5173  # ensure_services moves API/HUD to free ports if other apps hold these
HUD = "http://localhost:5173/ultron"  # vite binds IPv6 localhost; 127.0.0.1 gives a network error
SR = 16000
CHUNK = 1280  # 80 ms, openWakeWord's frame size
PAUSE_CHECK = 5  # quiet chunks (0.4 s) before asking "is that sentence finished?"
REST_AFTER_S = 60  # microphone off this long: put the speech models away
UNFINISHED_PAUSE_S = 1.8  # how long to wait when it isn't
OPEN_BELL = "Local\\UltronOpen"  # rung when you click the shortcut again
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

log = logging.getLogger("ultron.desktop")

_DEFAULTS = {
    "listening": True,
    "private_voice": False,
    "mic": "",
    "voice": "",  # "" = Ultron voice
    "wake_threshold": 0.5,
    "follow_up_s": 8,
    "pause_s": 1.1,
    "save_samples": False,
    # Talk without "Ultron" even with the window closed. Each sentence must still be
    # your voice (voiceprint) and pass the "said to Ultron?" check.
    "always_talk": False,
    # Ultron's answer as text on the screen while its window isn't in view:
    # center, bottom, top, corner (top right) or off
    "caption": "corner",
}
_HALLUCINATION = re.compile(
    r"^\W*(thank you|thanks for watching|you|bye|\.+|okay)\W*$", re.I
)
_STOP = re.compile(
    r"^\W*(stop|wait|enough|quiet|shut up|cancel|ruko|bas|chup)\b\W*$", re.I
)
# ponytail: speech-to-text spellings of "Ultron"; add more here if it misses you.
_ULTRON = r"(ultron|ultrons|iron ?tron|iron throne|ultran|ultrin|altron|alltron|all tron|ul tron|ultra on|ultraon|ultra|old ron|ultrón)"  # "Ultra," heard live
# "奥创" has no word boundary before the Chinese that follows it, so it gets no \b.
_WAKE_PREFIX = re.compile(
    r"^\W*(?:(hey|hi|he|okay|ok|oye|hola)?\W*"
    + _ULTRON
    + r"\b|(嘿|喂|你好)?\W*"
    + lang.WAKE_ZH
    + r")\W*",
    re.I,
)
_WAKE_ANY = re.compile(
    r"\b" + _ULTRON + r"\b|" + lang.WAKE_ZH, re.I
)  # detection: "Ultron" (or "奥创") anywhere in the burst


def _wake_model() -> str:  # read late: cloud-keys.env is loaded after import
    """tiny.en upstream; multilingual tiny here, so "奥创" is heard too (tiny.en wrote
    it as "What?" and "Work on" in a live test)."""
    default = "tiny" if lang.multilingual() else "tiny.en"
    return os.environ.get("ULTRON_WAKE_MODEL", default)


@functools.lru_cache(maxsize=1)
def _vram_mb() -> tuple[int, int] | None:
    """(total, free) MB on the first NVIDIA GPU, read once at start; None if unknown.
    nvidia-smi runs with no window."""
    import subprocess

    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        total, free = (int(float(x)) for x in out.splitlines()[0].split(","))
        return total, free
    except Exception:
        return None


# Speech model by free GPU memory at start (a game or 3D editor may be holding most of it).
# large-v3-turbo in int8_float16 needs about 1 GB plus working room.
_TURBO_FREE_MB = 2500
_GPU_FREE_MB = 900  # below this even "small" would fight the other app: use the CPU


@functools.lru_cache(maxsize=1)
def _auto_stt() -> tuple[str, str]:
    """(device, model) for ULTRON_STT_DEVICE=auto and no ULTRON_DESKTOP_STT."""
    try:
        import ctranslate2

        gpus = ctranslate2.get_cuda_device_count()
    except Exception:
        gpus = 0
    if not gpus:
        choice, why = ("cpu", "small"), "no NVIDIA GPU"
    else:
        mem = _vram_mb()
        if mem is None:
            choice, why = ("cuda", "large-v3-turbo"), "GPU memory unknown"
        else:
            total, free = mem
            why = f"GPU {free} MB free of {total} MB"
            if free >= _TURBO_FREE_MB:
                choice = ("cuda", "large-v3-turbo")
            elif free >= _GPU_FREE_MB:
                choice = ("cuda", "small")
            else:
                choice = ("cpu", "small")
    log.info("Speech model: %s on %s (%s)", choice[1], choice[0], why)
    return choice


def _stt_device() -> str:
    """cuda or cpu (ULTRON_STT_DEVICE=auto, the default, decides by GPU memory)."""
    want = os.environ.get("ULTRON_STT_DEVICE", "auto").strip().lower() or "auto"
    if want != "auto":
        return want
    return _auto_stt()[0]


# (model, device) that the program with the speech models really uses, see hearing.py
_LOADED: list[tuple[str, str]] = []


def _stt_model() -> str:
    """Accuracy first: large-v3-turbo on a GPU (~1 GB VRAM in int8_float16), small on
    a CPU. English-only mode keeps upstream's base.en."""
    if _LOADED:
        return _LOADED[0][0]
    if not lang.multilingual():
        return os.environ.get("ULTRON_DESKTOP_STT", "base.en")
    chosen = os.environ.get("ULTRON_DESKTOP_STT", "").strip()
    if chosen:
        return chosen
    if os.environ.get("ULTRON_STT_DEVICE", "auto").strip().lower() in ("", "auto"):
        return _auto_stt()[1]
    return "large-v3-turbo" if _stt_device() == "cuda" else "small"


# Below this mean log-probability Whisper is guessing: Ultron asks you to repeat
# instead of acting on a guess (-1.0 is Whisper's own "this failed" line).
def _min_logprob(code: str | None = None) -> float:
    """Per language: ULTRON_STT_MIN_LOGPROB_ZH (etc.) > the line the sample re-check
    worked out (stt-thresholds.json) > ULTRON_STT_MIN_LOGPROB > -0.9."""
    for name in ([f"ULTRON_STT_MIN_LOGPROB_{code.upper()}"] if code else []) + [None]:
        if name is None:
            if code and code in samples.read_thresholds():
                return samples.read_thresholds()[code]
            name = "ULTRON_STT_MIN_LOGPROB"
        raw = os.environ.get(name, "").strip()
        if raw:
            try:
                return float(raw)
            except ValueError:
                pass
    return -0.9


_DLL_DIRS: list = []


def _add_cuda_dlls() -> list[str]:
    """Make the CUDA DLLs from the `gpu` extra (pip wheels under nvidia/*/bin)
    findable. Found live: cublas64_12.dll missing, so Whisper fell back to the CPU."""
    import site

    found = []
    for root in [*site.getsitepackages(), site.getusersitepackages()]:
        for bin_dir in sorted(Path(root).glob("nvidia/*/bin")):
            found.append(str(bin_dir))
            if hasattr(os, "add_dll_directory"):
                try:  # keep the handle: closing it would remove the folder again
                    _DLL_DIRS.append(os.add_dll_directory(str(bin_dir)))
                except OSError:
                    pass
    if found:
        os.environ["PATH"] = os.pathsep.join([*found, os.environ.get("PATH", "")])
    return found


def load_stt(factory):
    """The speech-to-text model on the GPU when it really works there, else the CPU.

    CUDA can fail late on Windows: the cuBLAS/cuDNN DLLs load on the first transcribe,
    not when the model loads, and a brand-new GPU may have no kernels yet. So one
    second of silence is transcribed right away; any failure falls back to the CPU
    instead of leaving Ultron deaf."""
    # A driver or kernel problem can kill the process outright instead of raising.
    # This file is there only while the GPU is being tried: found at start, it means
    # the last try crashed, so this start uses the CPU instead of crashing again.
    trying = HOME_DIR / "stt-gpu-trying"
    if _stt_device() == "cuda" and trying.exists():
        log.warning("The GPU crashed Ultron last time; speech-to-text on the CPU")
        trying.unlink(missing_ok=True)  # next start tries the GPU again
        os.environ["ULTRON_STT_DEVICE"] = "cpu"
    if _stt_device() == "cuda":
        _add_cuda_dlls()
        try:
            trying.write_text(str(time.time()), encoding="utf-8")
            model = factory(_stt_model(), device="cuda", compute_type="int8_float16")
            segs, _ = model.transcribe(
                np.zeros(SR, np.float32), language="en", beam_size=1
            )
            list(segs)
            trying.unlink(missing_ok=True)
            return model, "cuda"
        except Exception as exc:
            trying.unlink(missing_ok=True)
            log.warning("GPU speech-to-text failed (%s); using the CPU", exc)
            os.environ["ULTRON_STT_DEVICE"] = "cpu"  # the CPU default model from now on
    return factory(_stt_model(), device="cpu", compute_type="int8"), "cpu"


def load_models() -> tuple:
    """(wake word check, speech-to-text, device). Runs in the program of hearing.py."""
    from ultron.speech.light_whisper import WhisperModel

    # No ready-made offline "Ultron" detector exists, so a tiny Whisper model checks the
    # first moment of every burst of speech (~0.3 s on an idle CPU), then base.en hears the rest.
    # ULTRON_WAKE_MODEL=tiny (multilingual) also hears "奥创"; tiny.en is the tested
    # default and hears "Ultron" best.
    wake = WhisperModel(_wake_model(), device="cpu", compute_type="int8", cpu_threads=2)
    # Chinese needs a multilingual model: "small" on the CPU by default (base is too
    # weak for Chinese). With VRAM to spare: ULTRON_STT_DEVICE=cuda and
    # ULTRON_DESKTOP_STT=large-v3-turbo.
    stt, device = load_stt(WhisperModel)
    log.info("Speech-to-text: %s on %s", _stt_model(), device)
    return wake, stt, device


class Heard:
    """One transcribed utterance: text, its language and whether Whisper was sure."""

    def __init__(
        self, text: str, code: str, logprob: float, ratio: float, share: float
    ):
        self.text, self.lang, self.logprob = text, code, logprob
        self.ratio, self.share = ratio, share

    @property
    def confident(self) -> bool:
        # A compression ratio over 2.4 is Whisper looping on itself.
        return self.logprob >= _min_logprob(self.lang) and self.ratio <= 2.4


def transcribe(stt, audio: np.ndarray, model: str) -> Heard:
    """Pick the language among yours first, then transcribe in it with that language's
    hint. Auto-detect alone turns short Chinese into Cantonese or Korean now and then."""
    code, share = _language(model), 1.0
    if code is None:
        try:
            _, _, probs = stt.detect_language(audio=audio, vad_filter=True)
        except Exception:
            log.warning("Language detection failed", exc_info=True)
            probs = []
        code, share = lang.pick_language(probs) if probs else (lang.primary(), 0.0)
    segs, _ = stt.transcribe(
        audio,
        language=code,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
        initial_prompt=lang.stt_hint(code) if lang.multilingual() else _STT_HINTS,
        hotwords=os.environ.get("ULTRON_STT_HOTWORDS", "").strip() or None,
    )
    segs = [seg for seg in segs if seg.text.strip()]
    glue = "" if code in ("zh", "ja") else " "
    text = glue.join(seg.text.strip() for seg in segs).strip()
    weight = [max(seg.end - seg.start, 0.1) for seg in segs]
    logprob = (
        sum(seg.avg_logprob * w for seg, w in zip(segs, weight)) / sum(weight)
        if segs
        else -9.0
    )
    ratio = max((seg.compression_ratio for seg in segs), default=0.0)
    return Heard(text, code, logprob, ratio, share)


def _language(model: str) -> str | None:
    """English-only models get "en"; multilingual ones ULTRON_STT_LANG (zh, ja...)
    or None, which lets Whisper detect the language of each sentence."""
    if model.endswith(".en") or not lang.multilingual():
        return "en"
    return os.environ.get("ULTRON_STT_LANG", "").strip() or None


_STT_HINTS = "Ultron, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, reminder, YouTube, Chrome."
_VIRTUAL = re.compile(
    r"virtual|oculus|vad|stereo mix|sound mapper|hands-free|cable|voicemeeter", re.I
)


# -- settings / environment --------------------------------------------------------


def load_settings() -> dict:
    try:
        s = {**_DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
        if s["voice"] == "en-GB-RyanNeural":  # the old Ultron voice -> Ultron's
            s["voice"] = ""
        return s
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s: dict) -> None:
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def load_env() -> None:
    """Same environment as 'Start Ultron.cmd' (keys stay in memory, never logged)."""
    for k, v in {
        "OMNIROUTE_SERVER_HOST": "127.0.0.1",
        "ULTRON_NUM_CTX": "8192",
        "ULTRON_NUM_GPU": "999",
        "UV_NO_SYNC": "1",
    }.items():
        os.environ.setdefault(k, v)
    os.environ["PATH"] += os.pathsep + r"C:\Program Files\eSpeak NG"
    try:
        for line in KEYS.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ[k.strip()] = v.strip()
    except OSError:
        log.warning("No key file at %s", KEYS)


def _port_open(port: int) -> bool:
    # "localhost" resolves to both ::1 and 127.0.0.1, so this sees a server
    # bound to either family. Vite (the HUD) binds IPv6 localhost only, so a
    # 127.0.0.1-only check would wrongly report it down and open a dead URL.
    try:
        socket.create_connection(("localhost", port), 0.5).close()
        return True
    except OSError:
        return False


_CHILDREN: list[subprocess.Popen] = []


def _is_ultron(port: int) -> bool:
    try:
        return (
            "level"  # not /v1/speech/health: that loads a speech model just to answer
            in httpx.get(
                f"http://127.0.0.1:{port}/v1/ultron/presence", timeout=2
            ).json()
        )
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _is_hud(port: int) -> bool:
    try:
        return (
            "<title>Ultron</title>"
            in httpx.get(f"http://localhost:{port}/", timeout=2).text
        )
    except httpx.HTTPError:
        return False


def _pick_port(first: int, ours, env: str) -> int:
    """`first`, unless another app already holds it: then the next free port. `env` pins it."""
    if os.environ.get(env, "").isdigit():
        return int(os.environ[env])
    for port in range(first, first + 10):
        if not _port_open(port) or ours(port):
            return port
    return first


def _api_port() -> int:
    return _pick_port(8000, _is_ultron, "ULTRON_API_PORT")


def _uses_local_omniroute() -> bool:
    """False when OMNIROUTE_URL points elsewhere or another AI was chosen."""
    from ultron import llm

    if llm.choice()["provider"]:
        return False
    url = urlparse(os.environ.get("OMNIROUTE_URL", "http://127.0.0.1:20128"))
    return url.hostname in ("127.0.0.1", "localhost", "::1") and url.port == 20128


def ensure_services() -> None:
    """Start OmniRoute and the Ultron server (hidden) unless already running."""
    global API, HUD, HUD_PORT
    out = open(HOME_DIR / "desktop-services.log", "ab")  # noqa: SIM115 -- lives as long as the children
    if _uses_local_omniroute() and not _port_open(20128):
        omni = Path(os.environ.get("APPDATA", "")) / "npm" / "omniroute.cmd"
        log.info("Starting OmniRoute")
        _CHILDREN.append(
            subprocess.Popen(
                [str(omni), "--no-open"],  # nosemgrep
                cwd=Path.home(),
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    port = _api_port()
    API = f"http://127.0.0.1:{port}"
    HUD_PORT = _pick_port(5173, _is_hud, "ULTRON_HUD_PORT")
    HUD = f"http://localhost:{HUD_PORT}/ultron"
    if (port, HUD_PORT) != (8000, 5173):
        log.info(
            "Default ports are used by another app; Ultron uses API %d, HUD %d",
            port,
            HUD_PORT,
        )
    # The server runs straight from Ultron's own Python: `ultron gui` would start it
    # through `uv`, which isn't installed everywhere ("uv is required"), so the HUD
    # alone goes through `ultron gui --no-server`.
    if not _port_open(port):
        log.info("Starting Ultron server")
        _CHILDREN.append(
            subprocess.Popen(
                [str(ROOT / ".venv" / "Scripts" / "python.exe"), "-m", "ultron.cli"]
                + ["serve", "--port", str(port)],
                cwd=ROOT,
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    if not _is_hud(HUD_PORT):
        start_hud()
    for _ in range(180):
        if (not _uses_local_omniroute() or _port_open(20128)) and _port_open(port):
            return
        time.sleep(1)
    log.warning("Services did not come up in time")


_HUD_LOCK = threading.Lock()
_HUD_ASLEEP = threading.Event()  # Ultron's window was closed for a while


def start_hud() -> None:
    """The web server behind Ultron's window (hidden)."""
    log.info("Starting Ultron HUD")
    with open(HOME_DIR / "desktop-services.log", "ab") as out:
        _CHILDREN.append(
            subprocess.Popen(
                [
                    str(ROOT / ".venv" / "Scripts" / "ultron.exe"),
                    "gui",
                    "--no-browser",
                    "--no-server",
                    "--api-port",
                    API.rsplit(":", 1)[1],
                    "--frontend-port",
                    str(HUD_PORT),
                ],
                cwd=ROOT,
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )


def _hud_programs() -> list:
    """The programs of the window's web server, whichever Ultron started them; none
    while a page is open in any browser (each keeps a connection to it)."""
    import psutil

    on_port = [c for c in psutil.net_connections("tcp") if c.laddr.port == HUD_PORT]
    if any(c.status == "ESTABLISHED" for c in on_port):
        return []
    for pid in {c.pid for c in on_port if c.status == "LISTEN" and c.pid}:
        try:
            line = [
                p
                for p in psutil.Process(pid).parents()
                if "--frontend-port" in p.cmdline()
            ]
            if line:  # never another app's
                return [line[-1], *line[-1].children(recursive=True)]
        except psutil.Error:
            pass
    return []


def rest_hud() -> bool:
    """Nobody looks at Ultron's window: stop its web server. open_hud starts it again."""
    import psutil

    with _HUD_LOCK:
        programs = _hud_programs()
        if not programs:
            return False
        _HUD_ASLEEP.set()
        for p in reversed(programs):
            try:
                p.terminate()
            except psutil.Error:
                pass
        log.info("Window closed: its web server is stopped")
        return True


def wake_hud() -> None:
    with _HUD_LOCK:
        if _HUD_ASLEEP.is_set():
            _HUD_ASLEEP.clear()
            start_hud()


def stop_server() -> None:
    """Stop Ultron's own server on its port (to load new code), whoever started it."""
    import psutil

    port = int(API.rsplit(":", 1)[1])
    for c in psutil.net_connections("tcp"):
        if c.laddr and c.laddr.port == port and c.status == "LISTEN" and c.pid:
            try:
                proc = psutil.Process(c.pid)
                if "ultron.cli" in " ".join(proc.cmdline()):  # never another app's
                    for parent in proc.parents():  # the venv launcher above it
                        if "ultron.cli" in " ".join(parent.cmdline()):
                            parent.terminate()
                    for child in proc.children(recursive=True):  # e.g. a self-dev agent
                        child.terminate()
                    proc.terminate()
            except psutil.Error:
                pass


def stop_services() -> None:
    import psutil

    for p in _CHILDREN:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.terminate()
            p.terminate()
        except psutil.Error:
            pass


def set_autostart(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
            winreg.SetValueEx(
                k, "Ultron", 0, winreg.REG_SZ, f'"{exe}" -m ultron.ultron_desktop'
            )
        else:
            try:
                winreg.DeleteValue(k, "Ultron")
            except FileNotFoundError:
                pass


def autostart_moves_along() -> None:
    """A new version in another folder: starting with Windows must start that one."""
    if autostart_on():
        set_autostart(True)


def autostart_on() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "Ultron")
            return True
    except OSError:
        return False


# -- presence ------------------------------------------------------------------------------


def report_presence(app: UltronApp) -> None:
    """Tell the server what the voice is doing, so the orb in Ultron's window moves with
    it: each change at once, and while you talk how loud you are."""
    with httpx.Client(trust_env=False, timeout=2) as client:
        while True:
            app.news.wait(0.12 if app.state == "hearing" else None)
            app.news.clear()
            try:
                now = {"state": app.state, "level": round(app.level, 2)}
                client.post(f"{API}/v1/ultron/presence", json=now)
            except httpx.HTTPError:
                time.sleep(1)  # the server is starting, or gone


# -- voice out ------------------------------------------------------------------------

# PortAudio is reset after a mic error; playback must not run while that happens.
AUDIO_LOCK = threading.Lock()


def _words(text: str) -> list[str]:
    return lang.words(text)  # Latin words, plus character pairs for Chinese/Japanese


def has_words(text: str) -> bool:
    return bool(re.search(r"[^\W_]", text))


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def is_echo(heard: str, said: list[str]) -> bool:
    """Most of what was heard is words Ultron just spoke, or it is one of Ultron's own
    sentences word for word. The second catches short ones ("好的。", "Yes.") that are
    too short to compare by words, and that would otherwise approve a held action."""
    if _plain(heard) and any(_plain(heard) == _plain(t) for t in said):
        return True
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 2 and sum(w in spoken for w in words) >= 0.7 * len(words)


def is_barge_in(heard: str, said: list[str]) -> bool:
    """The user talking over Ultron: 3+ real words, under 30% of them its own. Whisper
    invents words from short noise ("I'm sorry, I'm sorry"), so two isn't enough."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 3 and sum(w in spoken for w in words) < 0.3 * len(words)


def _stop_voice_servers() -> None:
    """Stop the on-demand voice server (Style-Bert-VITS2), if this process started one."""
    import sys

    mod = sys.modules.get("ultron.ultron_voice")
    if mod is not None:
        try:
            mod.stop_servers()
        except Exception:
            log.warning("Voice server not stopped", exc_info=True)


class Mouth:
    """Speaks sentences in order on its own thread; stop() cuts it off at once."""

    def __init__(self, settings: dict):
        self.s = settings
        self.q: queue.Queue[tuple[int, str]] = queue.Queue()
        # Sentences are synthesized one ahead of playback, so there's no gap between them.
        self.ready: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.gen = 0
        self.busy = False
        self.turn: Turn | None = None  # timing of the spoken turn being answered
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)  # (time, sentence)
        self.you, self.caption = "", []  # what you said, and the answer to it so far
        self.asked = 0.0
        self.note, self.note_until = lang.note("starting"), time.time() + 10
        self._sapi = None
        from ultron import ultron_voice
        from ultron.aec import EchoCanceller

        # Ultron's own voice, removed from the mic (talk over it without headphones).
        self.aec = EchoCanceller()
        self.lang_hint: str | None = None  # the language you last spoke
        self.words: dict[tuple[str, str], object] = {}  # "好的。" ready to be played

        ultron_voice.warm()  # so the first reply isn't held up by scipy's import
        threading.Thread(target=self._synth, daemon=True, name="ultron-voice").start()
        threading.Thread(target=self._loop, daemon=True, name="ultron-mouth").start()

    def tell(self, key: str) -> None:
        """A line on the screen for a few seconds, not spoken: can it hear you now?"""
        self.note, self.note_until = lang.note(key), time.time() + 5

    def soon(self, heard: str) -> None:
        """You asked for something and the answer isn't there within half a second: a
        short word that it is on its way. Found live: 6 s of silence before it spoke."""
        code = lang.fixed_reply() or self.lang_hint or lang.primary()
        words, gen, turn = lang.soon(heard, code), self.gen, self.turn
        if not words or self.s["private_voice"]:
            return

        def wait() -> None:
            time.sleep(0.5)
            audio = self.word(random.choice(words))
            if audio is None or gen != self.gen or self.speaking:
                return
            if turn is None or "first_sentence" not in turn.t:
                self.ready.put((gen, *audio))

        threading.Thread(target=wait, daemon=True, name="ultron-soon").start()

    def word(self, text: str):  # noqa: ANN201
        """(text, its sound in the voice you chose), made once. None if that failed."""
        from ultron import ultron_voice

        key = (text, repr(ultron_voice.settings()) + str(self.s.get("voice")))
        if key not in self.words:
            try:
                self.words[key] = self._edge(text)
            except Exception as exc:  # offline: there is just no word in between
                log.info("No short word ready: %s", exc)
                return None
        return text, self.words[key]

    def say(self, text: str) -> None:
        if has_words(text):  # any letter or digit, in any script (not just a-z)
            self.q.put((self.gen, text))

    def stop(self) -> None:
        import sounddevice as sd

        self.gen += 1
        sd.stop()
        self.aec.stop()  # the speakers went quiet: nothing left to cancel
        if self._sapi is not None:
            try:
                self._sapi.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak
            except Exception:
                pass

    def echo(self, heard: str, started: float | None = None) -> bool:
        """True when the mic only caught Ultron's own recent words.

        Only if Ultron was talking when the recording began (or had just stopped):
        found live, the user repeating Ultron's own hint ("Say show the report")
        a few seconds later was thrown away as Ultron's echo."""
        if (
            started is not None
            and not self.speaking
            and started > self.last_spoke + 1.0
        ):
            return False
        return is_echo(heard, [t for at, t in self.said if time.time() - at < 20])

    @property
    def speaking(self) -> bool:
        return self.busy or not self.q.empty() or not self.ready.empty()

    def _edge(self, text: str) -> np.ndarray | None:
        from ultron import ultron_voice

        return ultron_voice.synth(
            text, self.s.get("voice") or None, hint=self.lang_hint
        )

    def _local(self, text: str, gen: int) -> None:
        import comtypes.client

        if self._sapi is None:
            self._sapi = comtypes.client.CreateObject("SAPI.SpVoice")
        self._sapi.Speak(text, 1)  # async
        while gen == self.gen and not self._sapi.WaitUntilDone(100):
            pass

    def _synth(self) -> None:
        while True:
            gen, text = self.q.get()
            if gen != self.gen:
                continue
            audio = None
            if not self.s["private_voice"]:
                try:
                    audio = self._edge(text)
                except Exception as exc:
                    log.warning(
                        "Online voice failed (%s); using the offline voice",
                        type(exc).__name__,
                    )
            self.ready.put((gen, text, audio))

    def _loop(self) -> None:
        import comtypes
        import sounddevice as sd

        comtypes.CoInitialize()
        while True:
            gen, text, audio = self.ready.get()
            if gen != self.gen:
                continue
            self.busy = True
            if time.time() - max(self.last_spoke, self.asked) > 60:
                self.you, self.caption = "", []  # a reminder, not an answer
            self.said.append((time.time(), text))
            self.caption.append(text)
            try:
                if gen == self.gen:
                    if audio is not None:
                        with AUDIO_LOCK:
                            try:
                                self.aec.play(*audio)
                            except Exception:  # speak anyway
                                log.warning("Echo reference failed", exc_info=True)
                            word = any(text == t for t, _ in self.words)
                            turn, self.turn = self.turn, self.turn if word else None
                            if turn is not None and not word:
                                turn.mark("speaking")
                                log.info(turn.report())
                            sd.play(*audio)
                            sd.wait()
                    else:
                        self._local(text, gen)
            except Exception:
                log.warning("Speaking failed", exc_info=True)
            finally:
                self.busy = False
                self.last_spoke = time.time()


# How loud is speech? Measured against the room; the floors only keep out a silent room's
# hiss. Found live on a laptop mic: noise 12-60 and half of what was said under 890, so
# the old floor of 500 threw soft sentences away without a word in the log.
def starts(level: float, noise: float, over: float = 3, echoing: bool = False) -> bool:
    """You began to talk. While Ultron's own voice may be in the mic: only loud."""
    return level > max(noise * over, 500 if echoing else 220)


def goes_on(level: float, noise: float) -> bool:
    """Still talking: soft last syllables count too."""
    return level > max(noise * 1.8, 150)


class PreRoll:
    """The audio just before speech crossed the loudness bar.

    A quiet mic keeps the first syllable or two under the bar (bursts peak near it,
    500-750), so the trigger fires on a later, louder syllable. 1 s back reaches the
    first ~4 characters; Whisper's own VAD trims the silence. Ultron's own voice is
    left out: right after it stops only what came after it is kept, and while it talks
    only the last 0.4 s, as before."""

    SECONDS = 1.0
    WHILE_SPEAKING = 5  # chunks

    def __init__(self) -> None:
        self.items: collections.deque = collections.deque(
            maxlen=round(self.SECONDS * SR / CHUNK)
        )

    def append(self, chunk: np.ndarray, at: float | None = None) -> None:
        self.items.append((time.time() if at is None else at, chunk))

    def clear(self) -> None:
        self.items.clear()

    def frames(self, mouth) -> list[np.ndarray]:
        if mouth.speaking:
            return [c for _, c in list(self.items)[-self.WHILE_SPEAKING :]]
        return [c for t, c in self.items if t > mouth.last_spoke]


class Turn:
    """When each step of one spoken turn finished, for one "Latency" log line.

    Measures what makes Ultron feel slow (you stop talking -> its voice starts):
    the pause it waits for, speech-to-text, the brain's first words and first whole
    sentence, and making the voice."""

    def __init__(self, spoke: float, heard: float):
        self.t = {"spoke": spoke, "heard": heard}

    def mark(self, step: str) -> None:
        self.t.setdefault(step, time.time())

    def report(self) -> str:
        t, out, prev = self.t, [], self.t["spoke"]
        for step, label in (
            ("heard", "pause+speech-to-text"),
            ("first_text", "brain first words"),
            ("first_sentence", "first sentence"),
            ("speaking", "voice"),
        ):
            if step in t:
                out.append(f"{label} {t[step] - prev:.2f}")
                prev = t[step]
        total = t.get("speaking", prev) - t["spoke"]
        return f"Latency {total:.2f} s (" + ", ".join(out) + ")"


# -- brain --------------------------------------------------------------------------------


def _persona(text: str) -> str:
    from ultron.engine.openai_compat_engines import OmniRouteEngine

    text = OmniRouteEngine._persona(text)
    creator = os.environ.get("ULTRON_CREATOR", "").strip()
    if creator:  # swapped in on this PC only, right before speaking
        text = re.sub(
            r"\bcreated by (my|your) creator\b",
            f"created by {creator}",
            text,
            flags=re.I,
        )
    return text


HANDS = ("desktop_", "browser_", "open_app", "open_website", "close_app")


def split_frames(raw: str) -> tuple[str, list[str], str]:
    """(text, names of the tools that started, an unfinished status frame)."""
    text, tools = "", []
    while "\x1e" in raw:
        before, _, rest = raw.partition("\x1e")
        text += before
        frame, newline, raw = rest.partition("\n")
        if not newline:
            return text, tools, "\x1e" + rest
        event = json.loads(frame)
        if event.get("type") == "tool" and event.get("phase") == "start":
            tools.append(event.get("name", ""))
    return text + raw, tools, ""


class Brain:
    SYSTEM = (
        "You are Ultron, the user's personal AI assistant, created by your creator. Address the user as 'sir'. "
        "Your manner is calm, confident, precise and a little dramatic, but always loyal and helpful to the user. "
        "You are speaking out loud: answer in one to three short sentences, no lists or markdown."
    )

    def __init__(self, mouth: Mouth):
        self.mouth = mouth
        self.history: list[dict] = []

    @staticmethod
    def _share(role: str, text: str) -> None:
        """Put one line in the chat the window and the phone show (in the background).
        Ids start with pc-desk-, so the window knows these came from the PC app."""
        import uuid

        def post() -> None:
            try:
                httpx.post(
                    f"{API}/v1/ultron/history",
                    json={
                        "entries": [
                            {
                                "id": f"pc-desk-{uuid.uuid4()}",
                                "ts": time.time(),
                                "role": role,
                                "text": text,
                                "from": "pc",
                            }
                        ]
                    },
                    timeout=5,
                )
            except Exception as exc:
                log.info("Chat line not shared: %s", exc)

        if text.strip():
            threading.Thread(target=post, daemon=True, name="ultron-share").start()

    @staticmethod
    def stop_acting() -> None:
        """Hands too, not only the voice: end the running task before its next step."""

        def post() -> None:
            try:
                httpx.post(f"{API}/v1/ultron/stop", timeout=5)
            except Exception as exc:
                log.warning("Couldn't stop the running task: %s", exc)

        threading.Thread(target=post, daemon=True, name="ultron-stop").start()

    def _context(self, text: str) -> list[dict]:
        """The recent conversation, wherever it happened. Found live: context didn't
        carry over, because the PC kept its own 12 lines, separate from what you typed
        in the window or the phone, and lost them on every restart. Now the shared chat
        of the last 30 minutes (up to 24 lines), ending with this sentence."""
        lines: list[dict] = []
        try:
            r = httpx.get(f"{API}/v1/ultron/history", params={"limit": 40}, timeout=3)
            cutoff = time.time() - 30 * 60
            for e in r.json().get("entries", []):
                if e.get("role") == "user" and lang.NEW_CHAT.match(e.get("text") or ""):
                    lines = []
                    continue
                if e.get("ts", 0) >= cutoff and e.get("text"):
                    role = "assistant" if e.get("role") == "ultron" else "user"
                    lines.append({"role": role, "content": e["text"]})
        except Exception:
            lines = list(self.history[-12:-1])
            new = [i for i, m in enumerate(lines) if lang.NEW_CHAT.match(m["content"])]
            lines = lines[new[-1] + 1 :] if new else lines
        lines = lines[-23:]
        if lines and lines[-1]["role"] == "user" and lines[-1]["content"] == text:
            lines.pop()  # our own share of this sentence may already be there
        return [*lines, {"role": "user", "content": text}]

    def ask(self, text: str, on_text=None) -> str:
        self.history.append({"role": "user", "content": text})
        self._share("user", text)
        self.mouth.you, self.mouth.caption = text, []  # on the screen at once
        self.mouth.asked = time.time()
        messages = [
            {"role": "system", "content": self.SYSTEM + lang.reply_rule()},
            {"role": "user", "content": "Who are you, and are you made by NVIDIA?"},
            {
                "role": "assistant",
                "content": "I am Ultron, sir, an Artificial Intelligence created by your creator.",
            },
            *self._context(text),
        ]
        gen = self.mouth.gen
        full = pending = ""
        spoke = False  # the first clause goes out at its comma, the rest by sentence
        acting = False  # its hands are on the PC: that goes on when you talk over it
        frames = ""
        try:
            with httpx.stream(
                "POST",
                f"{API}/v1/ultron/reply/stream",
                timeout=180,
                json={
                    "conversation_id": "desktop",
                    "messages": messages,
                    "events": True,
                },
            ) as r:
                r.raise_for_status()
                turn = self.mouth.turn
                for raw in r.iter_text():
                    delta, tools, frames = split_frames(frames + raw)
                    acting = acting or any(t.startswith(HANDS) for t in tools)
                    if gen != self.mouth.gen:  # you talked over it
                        if not acting:
                            break
                        gen, pending = self.mouth.gen, ""  # what comes next is new
                    if turn is not None and delta:
                        turn.mark("first_text")
                    full += delta
                    pending += delta
                    while m := lang.SENTENCE.match(pending) or (
                        None if spoke else lang.opening(pending)
                    ):
                        spoke = True
                        if turn is not None:
                            turn.mark("first_sentence")
                        self.mouth.say(_persona(m.group(1)))
                        pending = pending[m.end() :]
        except Exception as exc:
            log.warning("Brain request failed: %s", exc)
            full = full or "Sorry sir, I can't reach my brain right now."
            pending = pending or full
        if gen == self.mouth.gen:
            self.mouth.say(_persona(pending))
        # History goes back to the cloud, so it keeps "my creator" (no name).
        self.history.append({"role": "assistant", "content": full.strip()})
        self._share("ultron", _persona(full.strip()))
        return full


# -- ears ------------------------------------------------------------------------------------


class MicGone(Exception):
    """The microphone you chose isn't plugged in."""


def pick_mic(wanted: str) -> int | None:
    import sounddevice as sd

    mme = next(
        (i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME"), None
    )
    mics = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and d["hostapi"] == mme
    ]
    if wanted:
        hit = next((i for i, n in mics if wanted.lower() in n.lower()), None)
        if hit is not None:
            return hit
        # You chose one and it was unplugged: never listen with another instead.
        raise MicGone(f"The microphone you chose isn't there: {wanted}")
    default = sd.default.device[0]
    if (
        default is not None
        and default >= 0
        and not _VIRTUAL.search(sd.query_devices(default)["name"])
    ):
        return default
    return next((i for i, n in mics if not _VIRTUAL.search(n)), None)


def list_mics() -> list[str]:
    import sounddevice as sd

    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    return [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"] > 0
        and d["hostapi"] == mme
        and not _VIRTUAL.search(d["name"])
    ]


# "Learn my voice" opens the voice setup in the window (recording there, never by ear:
# by ear it learned Ultron's own prompts). The server answers it and "forget my voice".
_LEARN = re.compile(
    r"\b(learn|train on|record|set up|remember) my voice\b|"
    + dict(lang.INSTANT_INTL)["voice_learn"],
    re.I,
)


class BufferedMic:
    """Reads the mic on its own thread into a queue, so nothing is lost while Ultron
    is busy (transcribing, waking up). Found live: a slow CPU check of the wake word
    left the stream unread and the start of the next sentence was dropped.
    Same read() shape as a sounddevice stream: (frames, overflowed)."""

    def __init__(self, stream, seconds: int = 60):
        self.stream = stream
        self.q: queue.Queue = queue.Queue(maxsize=seconds * SR // CHUNK)
        self.error: Exception | None = None
        self.closed = threading.Event()
        self.thread = threading.Thread(
            target=self._pump, daemon=True, name="ultron-mic"
        )
        self.thread.start()

    def _pump(self) -> None:
        while not self.closed.is_set():
            try:
                data, _ = self.stream.read(CHUNK)
            except Exception as exc:
                self.error = exc
                self.q.put(None)
                return
            item = (data.copy(), time.monotonic())  # when it was captured, for AEC
            try:
                self.q.put_nowait(item)
            except queue.Full:  # a minute behind: drop the oldest, keep listening
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    pass
                self.q.put_nowait(item)

    def read(self, frames: int = CHUNK):
        item = self.q.get(timeout=5)
        if item is None:
            raise self.error or RuntimeError("microphone stopped")
        data, self.last_captured = item
        return data, False

    def waiting(self) -> int:
        """Chunks already captured but not read yet."""
        return self.q.qsize()

    def close(self) -> None:
        """Stop reading before the stream is closed under it."""
        self.closed.set()
        self.thread.join(timeout=1.0)


class Ears:
    def __init__(self, app: UltronApp):
        self.app = app
        self.restart = threading.Event()
        self.hearing = None  # the program with the speech models, while it is needed
        self.kws = self.stt = self.burst_stt = None
        self.online = False  # said so once
        self._rescue = None  # restarts Ultron unless the microphone comes back

    @staticmethod
    def _own_name(mouth) -> bool:
        """Ultron is (or just was) saying "Ultron"/"奥创" itself. Echo cancelling removes
        most of it, but without it the keyword spotter would wake on Ultron's own voice."""
        if not (mouth.speaking or time.time() - mouth.last_spoke < 1.0):
            return False
        recent = [t for at, t in mouth.said if time.time() - at < 15]
        return any(_WAKE_ANY.search(t) for t in recent)

    def _read(self, stream) -> np.ndarray:
        """80 ms of mic audio with Ultron's own voice taken out (when AEC is on)."""
        data = stream.read(CHUNK)[0][:, 0]
        mouth = self.app.mouth
        data = mouth.aec.process(data, getattr(stream, "last_captured", None))
        loud = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
        # a soft voice (220) shows a little, a loud one (3000) fully
        level = max(0.0, min(1.0, np.log10(max(loud, 1) / 100) / 1.5))
        self.app.level = 0.0 if mouth.speaking else level
        return data

    def _wake_up(self) -> None:
        """Load what is needed to hear you."""
        from ultron import wake_kws
        from ultron.hearing import Hearing

        # "Ultron" / "奥创" keyword spotter (sherpa-onnx, like py-xiaozhi). It loads in
        # the background; the Whisper check below keeps working either way.
        self.kws = wake_kws.KeywordWakeProcess() if wake_kws.enabled() else None
        if self.kws is not None:
            self.kws.start()
        self.hearing = Hearing()
        _LOADED[:] = [(self.hearing.model, self.hearing.device)]
        self.stt = self.hearing.stt
        # On a GPU the big model checks wake bursts too: a fraction of a second there,
        # and it hears "奥创" where tiny on the CPU wrote "Bon wah, bon, bon" (live test).
        big = self.hearing.device == "cuda" and lang.multilingual()
        self.burst_stt = self.stt if big else None
        log.info("Ears ready")

    def _rest(self) -> None:
        """Give the memory back: with the microphone off none of it is used."""
        hearing, self.hearing, self.stt = self.hearing, None, None
        self.burst_stt = None
        _LOADED.clear()
        if self.kws is not None:
            self.kws.close()
        self.kws = None
        if hearing is not None:
            hearing.close()
            log.info("Microphone off: speech models put away")

    def burst_text(self, wake, audio: np.ndarray) -> str:
        big = getattr(self, "burst_stt", None)
        if big is not None:
            try:
                heard = transcribe(big, audio, _stt_model())
                log.info("Burst [%s]: %r", heard.lang, heard.text[:80])
                return heard.text
            except Exception:
                log.warning(
                    "Burst on the GPU failed; using the small model", exc_info=True
                )
        segs, _ = wake.transcribe(
            audio,
            language=_language(_wake_model()),
            beam_size=1,
            hotwords="Ultron",
            without_timestamps=True,
        )
        heard = " ".join(seg.text for seg in segs)
        log.info("Burst: %r", heard.strip()[:80])
        return heard

    def run(self) -> None:
        import sounddevice as sd

        if not self.app.s["listening"]:  # you closed the microphone last time
            self._online()
        while True:
            self.restart.clear()
            if not self.app.s["listening"]:
                self._rest()
                self._mic_is_back()  # nothing to rescue: it is closed on purpose
                self.app.set_state("paused")
                while not self.app.s["listening"]:
                    time.sleep(0.2)
            if self.hearing is None or not self.hearing.alive():
                self.app.set_state("starting")
                self.app.mouth.tell("waking" if self.online else "starting")
                try:
                    self._rest()  # what is left of one that ended by itself
                    self._wake_up()
                except Exception:
                    log.warning("Can't hear yet; trying again in 5 s", exc_info=True)
                    self.app.set_state("error")
                    time.sleep(5)
                    continue
                self._online()
            try:
                dev = pick_mic(self.app.s["mic"])
            except MicGone as exc:
                log.info("%s", exc)
                self._mic_is_back()  # nothing to rescue: it waits for yours
                self.app.set_state("error")
                self.app.mouth.tell("mic_gone")
                time.sleep(3)
                self._audio_afresh()  # or a new one is never seen
                continue
            except Exception:
                log.warning("Can't choose a microphone; trying again", exc_info=True)
                time.sleep(3)
                self._audio_afresh()
                continue
            try:
                with sd.InputStream(
                    samplerate=SR,
                    channels=1,
                    dtype="int16",
                    blocksize=CHUNK,
                    device=dev,
                ) as stream:
                    log.info(
                        "Listening on %s",
                        sd.query_devices(dev)["name"]
                        if dev is not None
                        else "default mic",
                    )
                    self._mic_is_back()
                    mic = BufferedMic(stream)
                    try:
                        self._loop(mic, self.hearing.wake, self.stt)
                    finally:
                        mic.close()
            except Exception:
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                self.app.set_state("error")
                # Found live: after "Stream is stopped" the log went silent for good, the
                # ears stuck in the audio reset or the reopen. If the mic is not back within
                # 45 s, exit with an error: the watchdog starts a fresh process, which
                # always gets the mic back.
                if self._rescue is None:  # one, from the first failure on
                    self._rescue = threading.Timer(45, self._stuck)
                    self._rescue.daemon = True
                    self._rescue.start()
                time.sleep(5)
                # A dead stream (device reset, sleep, a mic unplugged) leaves PortAudio in a bad
                # state; reopening on top of it can corrupt memory and kill the app. Start it fresh.
                try:
                    # Never wait forever for Ultron's own playback to let go of the audio.
                    got = AUDIO_LOCK.acquire(timeout=5)
                    try:
                        self.app.mouth.stop()
                        sd._terminate()
                        sd._initialize()
                    finally:
                        if got:
                            AUDIO_LOCK.release()
                except Exception:
                    log.warning("Audio reset failed", exc_info=True)

    def _online(self) -> None:
        self._tell()
        if self.online:
            return
        self.online = True
        self.app.mouth.say("Ultron online.")
        for code in lang.languages():
            for word in lang.SOON.get(code, {}).values():
                for text in word:
                    self.app.mouth.word(text)
        self.app.check_own_change()
        voice_id.ensure_model()  # first start: fetch it now, for the voice setup

    def _mic_is_back(self) -> None:
        if self._rescue is not None:
            self._rescue.cancel()
            self._rescue = None

    def _tell(self) -> None:
        talk = self.app.hud_talk or self.app.s.get("always_talk")
        on = self.app.s["listening"]
        self.app.mouth.tell("muted" if not on else "ready" if talk else "ready_name")

    def _stuck(self) -> None:
        log.error("Microphone did not come back in 45 s; restarting Ultron")
        _stop_voice_servers()
        logging.shutdown()
        os._exit(4)  # nonzero: the watchdog starts a fresh process

    def _loop(self, stream, wake, stt) -> None:
        s = self.app.s
        mouth = self.app.mouth
        noise = 100.0  # a usual room, until this one is known
        pre = PreRoll()  # the soft start of what you say is under the loudness bar
        recent: collections.deque = collections.deque(maxlen=100)  # 8 s, for the name
        off = 0.0  # since when the microphone is off
        while not self.restart.is_set():
            chunk = self._read(stream)
            if not s["listening"] or self.app.hud_listening:
                self.app.set_state("paused")
                off = 0.0 if s["listening"] else off or time.time()
                if off and time.time() - off > REST_AFTER_S:
                    return  # the microphone closes and the models go
                continue
            off = 0.0
            recent.append(chunk)
            if self.app.dictating:
                noise = self._dictate(stream, stt, chunk, pre, noise)
                continue
            word = self.kws.accept(chunk) if self.kws is not None else None
            if word and self._own_name(mouth):
                log.info("Wake word ignored: Ultron just said its own name")
                word = None
            if word:
                self._called(word, stream, stt, recent, noise)
                pre.clear()
                continue
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            follow = (
                not mouth.speaking
                and self.app.conversing
                and (
                    time.time() - mouth.last_spoke < s["follow_up_s"]
                    # a job is on: ask about it, or add to it, without the name
                    or self.app.activity.get("state") == "working"
                )
            )
            # Found live: with the window open the user just talked, never said
            # "Ultron", and got nothing back. With the window open and on screen,
            # everything you say is for Ultron.
            always = bool(s.get("always_talk"))
            talk = (self.app.hud_talk or always) and not mouth.speaking
            # While Ultron talks (and for the room's echo just after) its own voice reaches the
            # mic, so only a much louder voice counts.
            echoing = mouth.speaking or time.time() - mouth.last_spoke < 0.6
            # With echo cancelling the leftover echo is faint, so a normal voice gets through.
            over = 4 if mouth.aec.active else 6
            loud = starts(level, noise, over if echoing else 3, echoing)
            if talk and loud:
                self.app.set_state("hearing")
                # No voiceprint: anyone in the room, or the TV, would be answered.
                # Then each sentence must pass the "said to Ultron?" check too.
                self._hear(
                    stream,
                    stt,
                    [*pre.frames(self.app.mouth), chunk],
                    noise,
                    wake_word=False,
                    # Always-on: people in the room talk to each other, so it must
                    # also sound like it was said to Ultron.
                    follow=(always and not self.app.hud_talk) or not voice_id.active(),
                    talk=True,
                )
                pre.clear()
            elif follow and loud:
                self.app.set_state("hearing")
                self._hear(
                    stream,
                    stt,
                    [*pre.frames(self.app.mouth), chunk],
                    noise,
                    wake_word=False,
                    follow=True,
                )
                pre.clear()
            elif loud:
                frames, quiet, peak = [chunk], 0, level
                # Up to 1.6 s, or until 0.48 s of silence. Staying in needs a lower bar than
                # getting in: a quiet laptop mic dips below the trigger level mid-word.
                while len(frames) < 20 and quiet < 6 and not word:
                    c = self._read(stream)
                    frames.append(c)
                    recent.append(c)
                    # It must hear this too: the name is nearly always in here.
                    word = self.kws.accept(c) if self.kws is not None else None
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = 0 if goes_on(lv, noise) else quiet + 1
                if word and not self._own_name(mouth):
                    pre.clear()
                    self._called(word, stream, stt, recent, noise)
                    continue
                frames = [*pre.frames(mouth), *frames]
                audio = np.concatenate(frames).astype(np.float32) / 32768.0
                audio = np.concatenate(
                    [audio, np.zeros(SR // 4, np.float32)]
                )  # Whisper mishears clipped endings
                log.info(
                    "Wake burst %.2fs, peak %.0f, noise %.0f",
                    len(audio) / SR,
                    peak,
                    noise,
                )
                pre.clear()
                heard = self.burst_text(wake, audio)
                if s.get("save_samples"):
                    samples.save_burst(audio, heard, bool(_WAKE_ANY.search(heard)))
                if _WAKE_ANY.search(heard) and voice_id.is_owner(audio):
                    mouth.stop()
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=True)
                elif (
                    mouth.speaking
                    and is_barge_in(
                        heard, [t for at, t in mouth.said if time.time() - at < 20]
                    )
                    and voice_id.is_owner(audio)
                ):
                    # You talked over Ultron: stop and listen, no wake word needed.
                    log.info("Barge-in")
                    mouth.stop()
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=False)
            else:
                captured = getattr(stream, "last_captured", None)  # monotonic
                pre.append(
                    chunk,
                    time.time() - (time.monotonic() - captured) if captured else None,
                )
                noise = noise * 0.98 + level * 0.02 if not mouth.speaking else noise
                self.app.set_state(
                    "speaking"
                    if mouth.speaking
                    else "follow"
                    if follow or talk
                    else "idle"
                )

    def _called(self, word: str, stream, stt, recent, noise: float) -> None:
        """The keyword spotter heard the name."""
        ago = self.kws.behind
        frames = list(recent)[-(25 + ago) :]  # the name, and all you said since
        said = np.concatenate(frames[:25]).astype(np.float32) / 32768.0
        log.info("Wake word (keyword): %s, %d ms ago", word, ago * 80)
        if self.app.s.get("save_samples"):
            samples.save_burst(said, f"[keyword] {word}", True)
        if voice_id.is_owner(said):
            self.app.mouth.stop()
            self.app.set_state("hearing")
            # From just before the name: "Ultron, open..." said in one breath.
            self._hear(stream, stt, frames[-(10 + ago) :], noise, wake_word=True)
        recent.clear()

    def _record(self, stream, frames, noise, limit_s: float = 20, finished=None):
        """Keep reading until a pause; None if nobody spoke within 5 s.

        ``finished(audio)`` is asked once per short pause whether the sentence sounds
        complete. Yes: stop there, unless you went on talking while it was checking.
        No ("帮我设计一个..."): wait longer than usual instead of cutting you in two."""
        s = self.app.s
        start = last_voice = time.time()
        voiced = bool(frames)
        still, pause, done = 0, s["pause_s"], False
        while time.time() - start < limit_s:
            chunk = self._read(stream)
            frames.append(chunk)
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            # A lower bar than "voiced": soft last syllables are still you talking.
            still = 0 if goes_on(level, noise) else still + 1
            if not still:
                pause, done = s["pause_s"], False
            if done and not stream.waiting():
                break
            if finished is not None and voiced and still == PAUSE_CHECK:
                done = finished(np.concatenate(frames).astype(np.float32) / 32768.0)
                if done and not stream.waiting():
                    break
                if not done:
                    pause = max(pause, UNFINISHED_PAUSE_S)
            if level > max(noise * 2.5, 180):
                last_voice, voiced = time.time(), True
                # when that sound was captured (the mic queue can lag behind)
                captured = getattr(stream, "last_captured", None)  # monotonic clock
                self.last_voice_at = (
                    last_voice - (time.monotonic() - captured)
                    if captured
                    else last_voice
                )
            if (
                voiced
                and not done
                and time.time() - last_voice > pause
                and not stream.waiting()  # a slow check: hear what came meanwhile
            ):
                break
            if not voiced and time.time() - start > 5:
                return None
        return np.concatenate(frames).astype(np.float32) / 32768.0

    @staticmethod
    def _voiced(audio: np.ndarray, noise: float) -> bool:
        """Any 80 ms above the "still talking" bar of _record."""
        n = len(audio) // CHUNK
        level = np.sqrt((audio[: n * CHUNK].reshape(n, CHUNK) ** 2).mean(axis=1))
        return any(goes_on(lv, noise) for lv in level * 32768)

    def _dictate(self, stream, stt, chunk, pre, noise: float) -> float:
        """Dictation on: type what you say where your cursor is; no answers."""
        level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
        if not starts(level, noise):
            pre.append(chunk)
            self.app.set_state("dictating")
            if time.time() - self.app.dictating > 60:  # a minute of silence: off
                self.app.toggle_dictation()
            return noise * 0.98 + level * 0.02
        self.app.set_state("hearing")
        audio = self._record(
            stream, [*pre.frames(self.app.mouth), chunk], noise, limit_s=30
        )
        pre.clear()
        if audio is None:
            return noise
        heard = transcribe(stt, audio, _stt_model())
        text = heard.text.strip()
        log.info(
            "Dictated [%s, logprob %.2f]: %s", heard.lang, heard.logprob, text[:200]
        )
        if self.app.s.get("save_samples"):
            samples.save(audio, heard, {"model": _stt_model(), "dictation": True})
        if (
            not text
            or _HALLUCINATION.match(text)
            or lang.HALLUCINATION_INTL.match(text)
            or lang.NOISE.match(text)
            or not voice_id.is_owner(audio)
        ):
            return noise
        typed = dictation.clean(text, self.app.dictated_latin)
        if dictation.type_text(typed):
            self.app.dictated_latin = bool(re.search(r"[A-Za-z0-9.,!?]$", typed))
        self.app.dictating = time.time() if self.app.dictating else 0
        return noise

    def _hear(
        self,
        stream,
        stt,
        frames,
        noise,
        wake_word: bool,
        follow: bool = False,
        talk: bool = False,
    ) -> None:
        started = time.time() - len(frames) * CHUNK / SR
        early: dict = {}

        def finished(clip: np.ndarray) -> bool:
            early["samples"] = len(clip)
            early["heard"] = h = transcribe(stt, clip, _stt_model())
            said = _WAKE_PREFIX.sub("", h.text).strip()
            return h.confident and not lang.unfinished(said, h.lang)

        # Only with speech-to-text on the GPU (~0.4 s): on a CPU a wasted check is slow.
        audio = self._record(
            stream, frames, noise, finished=finished if self.burst_stt else None
        )
        if audio is None:
            self.app.set_state("idle")
            if wake_word:
                self.app.mouth.say(lang.ack())
                self.app.conversing = True
            return
        if not self.app.s["listening"]:  # you closed the microphone meanwhile
            return
        self.app.set_state("thinking")
        # Nothing but silence since the check: its text still stands.
        tail = audio[early.get("samples", 0) :]
        if early and not self._voiced(tail, noise):
            heard = early["heard"]
        else:
            heard = transcribe(stt, audio, _stt_model())
        text = _WAKE_PREFIX.sub("", heard.text).strip()
        log.info(
            "Heard [%s %.0f%%, logprob %.2f]: %s",
            heard.lang,
            heard.share * 100,
            heard.logprob,
            text[:200],
        )
        if self.app.s.get("save_samples"):
            samples.save(
                audio,
                heard,
                {"model": _stt_model(), "wake_word": wake_word, "follow": follow},
            )
        if (
            not text
            or _HALLUCINATION.match(text)
            or lang.HALLUCINATION_INTL.match(text)
            or lang.NOISE.match(text)
        ):
            if wake_word:
                self.app.mouth.say(lang.ack(heard.lang if text else None))
                self.app.conversing = True
            return
        # Found live: short sentences right after a clear match scored 0.23 and were
        # turned away. Within a minute of a sure match, a lower line is enough.
        trusted = time.time() - self.app.owner_at < 60
        if not voice_id.is_owner(
            audio, line=voice_id.TRUSTED_LINE if trusted else None
        ):
            log.info("Ignored: not the owner's voice")
            return
        if voice_id.active():
            self.app.owner_at = time.time()
        if _LEARN.search(text):
            open_hud()
        if self.app.mouth.echo(text, started):
            log.info("Ignored: Ultron's own voice")
            return
        if _STOP.match(text) or lang.STOP_INTL.match(text):
            self.app.mouth.stop()
            self.app.brain.stop_acting()
            self.app.conversing = False
            return
        # short Latin replies follow the reply language, or yours
        self.app.mouth.lang_hint = lang.fixed_reply() or heard.lang
        if not heard.confident:
            if talk and len(_plain(text)) < 3:
                log.info("Not sure what was said (a short sound); ignored in talk mode")
                return
            # Never act on a guess: a misheard "yes" or "delete" is worse than asking.
            log.info("Not sure what was said; asking again")
            self.app.mouth.say(lang.not_heard(heard.lang))
            self.app.conversing = True  # answer without the wake word
            return
        if follow:
            context = [t for _, t in list(self.app.mouth.said)[-3:]] + [
                m["content"]
                for m in self.app.brain.history[-2:]
                if m.get("role") == "user"
            ]
            if not addressed.for_ultron(text, context, API):
                log.info("Ignored: not said to Ultron")
                self.app.conversing = False
                self.app.set_state("idle")
                return
        self.app.conversing = True
        self.app.mouth.turn = Turn(
            getattr(self, "last_voice_at", time.time()), time.time()
        )
        threading.Thread(target=self.app.brain.ask, args=(text,), daemon=True).start()
        self.app.mouth.soon(text)


# -- HUD window + floating widget ------------------------------------------------------------------

EDGE = next(
    (
        p
        for p in (
            Path(os.environ.get("ProgramFiles(x86)", ""))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", ""))
            / "Microsoft/Edge/Application/msedge.exe",
        )
        if p.is_file()
    ),
    None,
)


def _hud_window() -> int:
    """The open HUD app window (Edge, titled just "Ultron"), or 0."""
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []

    def check(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64)
        user32.GetClassNameW(hwnd, cls, 64)
        if title.value == "Ultron" and cls.value == "Chrome_WidgetWin_1":
            found.append(hwnd)
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(check)
    user32.EnumWindows(proc, 0)
    return found[0] if found else 0


def hud_in_view() -> bool:
    """Is Ultron's window on the screen, with its middle not covered?"""
    from ctypes import wintypes

    user32, hwnd = ctypes.windll.user32, _hud_window()
    if not hwnd or user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        return False
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    middle = wintypes.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    top = user32.GetAncestor(user32.WindowFromPoint(middle), 2)
    return top & 0xFFFFFFFF == hwnd & 0xFFFFFFFF


def is_light(x: int, y: int, w: int, h: int) -> bool:
    """Is this part of the screen bright? Fifteen points are looked at, no picture."""
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    dc = user32.GetDC(0)
    try:
        seen = [
            gdi32.GetPixel(dc, x + w * i // 6, y + h * j // 4)
            for i in range(1, 6)
            for j in range(1, 4)
        ]
    finally:
        user32.ReleaseDC(0, dc)
    bright = [(c & 255) + (c >> 8 & 255) + (c >> 16 & 255) > 380 for c in seen]
    return sum(bright) > len(bright) / 2


def open_hud() -> None:
    """Open the HUD in its own app window (no tabs, no address bar) once the web server
    is up, or bring the one already open to the front."""
    if hwnd := _hud_window():
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Windows only lets a background app raise a window right after a key press.
        user32.keybd_event(0x12, 0, 0, 0)  # Alt down
        user32.keybd_event(0x12, 0, 2, 0)  # Alt up
        user32.SetForegroundWindow(hwnd)
        return

    def go():
        # Wait for Ultron's own HUD. Another app (e.g. a different vite site) may hold
        # the default port, so check the page itself, not just that the port is open.
        wake_hud()
        url = HUD
        for _ in range(120):
            env = os.environ.get("ULTRON_HUD_PORT", "")
            ports = [int(env)] if env.isdigit() else range(5173, 5183)
            port = next((p for p in ports if _is_hud(p)), None)
            if port:
                url = (
                    f"http://localhost:{port}/ultron?app=1"  # app=1: the page can float
                )
                break
            time.sleep(1)
        if EDGE:  # fixed exe paths, arg lists, no shell (semgrep false positive)
            subprocess.Popen(
                [str(EDGE), f"--app={url}", "--window-size=1280,820"],  # nosemgrep
                creationflags=NOWIN,
            )
        else:
            webbrowser.open(url)

    threading.Thread(target=go, daemon=True, name="ultron-open-hud").start()


_HUD_RECT: list[int] = []  # where the HUD window was before it floated


def float_hud(on: bool) -> None:
    """Vision mode while Ultron works on the PC: shrink the HUD window to a small camera
    that stays on top of every app (drag it by its title bar), then put it back."""
    from ctypes import wintypes

    user32, hwnd = ctypes.windll.user32, _hud_window()
    if not hwnd or on == bool(_HUD_RECT):
        return
    flags = 0x0010 | 0x0040  # SWP_NOACTIVATE | SWP_SHOWWINDOW: never steal focus
    pos = (
        ctypes.WINFUNCTYPE(  # typed, so HWND_TOPMOST (-1) reaches Windows as a pointer
            wintypes.BOOL,
            wintypes.HWND,
            wintypes.HWND,
            *[ctypes.c_int] * 4,
            wintypes.UINT,
        )(("SetWindowPos", user32))
    )
    if on:
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        _HUD_RECT[:] = [r.left, r.top, r.right - r.left, r.bottom - r.top]
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE: un-maximize first
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        k = user32.GetDpiForSystem() / 96
        w, h = round(400 * k), round(290 * k)
        x, y = work.right - w - round(16 * k), work.bottom - h - round(16 * k)
        pos(hwnd, -1, x, y, w, h, flags)  # HWND_TOPMOST
    else:
        pos(hwnd, -2, *_HUD_RECT, flags)  # HWND_NOTOPMOST
        _HUD_RECT.clear()


def orb_frames(state: str, size: int):
    """The floating orb: loops rendered from the HUD's v3 neural orb (scripts/make_widget_orb.py)."""
    from PIL import Image, ImageOps, ImageSequence

    # Waiting for you looks calm: found live, with the same look as "hearing" nothing
    # on the orb changed when you began to talk.
    look = {"follow": "idle", "starting": "idle", "paused": "idle"}.get(state, state)
    frames = []
    with Image.open(Path(__file__).with_name("widget_orb") / f"{look}.webp") as im:
        for f in ImageSequence.Iterator(im):
            f = f.convert("RGBA").resize((size, size), Image.LANCZOS)
            if state in (
                "starting",
                "paused",
            ):  # grey while starting up or with the mic off
                f = Image.merge(
                    "RGBA",
                    (*ImageOps.grayscale(f).convert("RGB").split(), f.getchannel("A")),
                )
            frames.append(f)
    return frames


def widget_label_font(size: int) -> tuple[str, int, str]:
    """Font for the "ULTRON" label under the orb, which is ``size`` pixels wide.

    ``size`` is already scaled to real pixels for the display DPI. Tk reads a
    positive font size as points and scales points by the DPI again, so the
    size is given in pixels instead (a negative size). At 96 DPI the 15 pt
    label is 20 px tall, and it keeps that share of the orb at any scale.
    """
    return ("Segoe UI", -max(13, round(size * 0.16 * 96 / 72)), "bold")


class Widget:
    """Small always-on-top orb: dim when idle, bright while you talk to Ultron. Click = open Ultron, drag = move."""

    KEY = "#010203"  # this colour is see-through on Windows
    ALPHA = {
        "idle": 0.9,
        "follow": 1.0,
        "hearing": 1.0,
        "thinking": 1.0,
        "speaking": 1.0,
        "paused": 0.55,
        "error": 0.9,
        "starting": 0.6,
    }
    ACTIVE = ("hearing", "thinking", "speaking")
    SIZE = 96

    def __init__(self, app: UltronApp):
        import tkinter as tk

        from PIL import ImageTk

        from ultron import orb_buttons

        self.app = app
        self.SIZE = round(
            96 * ctypes.windll.user32.GetDpiForSystem() / 96
        )  # same look at any display scale
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes(
            "-topmost", True, "-transparentcolor", self.KEY, "-alpha", 0.4
        )
        self.win.configure(bg=self.KEY)
        self.LABEL_H = round(self.SIZE * 0.3)
        self.pill_k = self.SIZE / 96
        self.H = self.SIZE + self.LABEL_H + round(orb_buttons.H * self.pill_k)
        self.canvas = tk.Canvas(
            self.win,
            width=self.SIZE,
            height=self.H,
            bg=self.KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.img = self.canvas.create_image(0, 0, anchor="nw")
        # "ULTRON" under the orb — shadow first for legibility on any wallpaper.
        font = widget_label_font(self.SIZE)
        ty = self.SIZE + self.LABEL_H // 2
        self.canvas.create_text(
            self.SIZE // 2 + 1, ty + 1, text="ULTRON", fill="#1a0202", font=font
        )
        self.canvas.create_text(
            self.SIZE // 2, ty, text="ULTRON", fill="#ff3b2e", font=font
        )
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = app.s.get("widget_pos") or (sw - self.SIZE - 24, sh - self.H - 60)
        # keep it on screen, counting every monitor (the virtual desktop)
        m = ctypes.windll.user32.GetSystemMetrics
        vx, vy, vw, vh = m(76), m(77), m(78), m(79)
        x, y = (
            min(max(vx, x), vx + vw - self.SIZE),
            min(max(vy, y), vy + vh - self.H),
        )
        self.win.geometry(f"{self.SIZE}x{self.H}+{x}+{y}")
        self.rings = [
            ImageTk.PhotoImage(orb_buttons.ring(self.SIZE, n / 3)) for n in range(4)
        ]
        self.ring = self.canvas.create_image(0, 0, anchor="nw")
        self.row = self.canvas.create_image(0, self.SIZE + self.LABEL_H, anchor="nw")
        self.row_shows: bool | None = None
        self.box = None  # where you type, while it is open
        self.frames: dict[str, list] = {}
        self.tick, self.press, self.shown = 0, None, None
        # Rendering all looks takes a few seconds, so do it off the UI thread.
        self.pil: dict[str, list] = {}

        def render():
            try:
                for st in (
                    "idle",
                    "starting",
                    "paused",
                    "hearing",
                    "speaking",
                    "thinking",
                    "follow",
                    "error",
                ):
                    self.pil[st] = orb_frames(st, self.SIZE)
            except Exception:
                log.exception("Orb rendering failed")

        threading.Thread(target=render, daemon=True, name="ultron-orb").start()
        self._pill_init(tk, sw)
        self._bar_init(tk)
        self.menu = tk.Menu(self.win, tearoff=0)
        self.menu.add_command(label="Open Ultron", command=open_hud)
        self.menu.add_command(label="Hide this widget", command=app.toggle_widget)
        self.yours = 0  # the window you work in: a press on the orb takes its keyboard
        for ev, fn in (
            ("<ButtonPress-1>", self._down),
            ("<B1-Motion>", self._drag),
            ("<ButtonRelease-1>", self._up),
            ("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root)),
        ):
            self.canvas.bind(ev, fn)
        self._frame()

    def _pill_init(self, tk, sw: int) -> None:  # noqa: ANN001
        """Pilot mode's pill (drawn by pilot_pill): top centre, see-through to clicks."""
        from ultron import pilot_pill

        w, h = round(pilot_pill.W * self.pill_k), round(pilot_pill.H * self.pill_k)
        self.pill = tk.Toplevel(self.root)
        self.pill.overrideredirect(True)
        self.pill.attributes("-topmost", True, "-transparentcolor", self.KEY)
        self.pill.configure(bg=self.KEY)
        self.pill_label = tk.Label(self.pill, bg=self.KEY, bd=0, highlightthickness=0)
        self.pill_label.pack()
        self.pill.geometry(f"{w}x{h}+{(sw - w) // 2}+{round(10 * self.pill_k)}")
        self.pill.withdraw()
        self.pill_shown = False
        self.pill_last: tuple = ()
        self.pill.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.pill.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE: layered, click-through
        user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)

    def _ghost(self, tk):  # noqa: ANN001, ANN202
        """A window for a picture that takes no focus and lets clicks through, so it is
        never in the way (or in the way of Ultron's own mouse)."""
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True, "-transparentcolor", self.KEY)
        win.configure(bg=self.KEY)
        label = tk.Label(win, bg=self.KEY, bd=0, highlightthickness=0)
        label.pack()
        win.withdraw()
        win.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(win.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)  # layered, click-through, no focus
        user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20 | 0x08000000)
        return win, label

    def _bar_init(self, tk) -> None:  # noqa: ANN001
        """The info bar (what Ultron is doing) and the caption (what it says)."""
        self.bar, self.bar_label = self._ghost(tk)
        self.cap, self.cap_label = self._ghost(tk)
        self.bar_last: tuple = ()
        self.cap_last: tuple = ()

    def _caption_frame(self) -> None:
        """Your words and Ultron's answer, while its window isn't there to show them."""
        from PIL import ImageTk

        from ultron import caption

        mouth, place = self.app.mouth, self.app.s["caption"]
        said = caption.joined(mouth.caption[-3:])  # subtitles: what it says now
        quiet = time.time() - max(mouth.last_spoke, mouth.asked)
        # Gone 3 s after the last word. With no answer yet it waits for one, but not in
        # the middle of a job: the info bar shows that.
        busy = self.app.activity.get("state") == "working"
        stay = mouth.speaking or quiet < (3 if said or busy else 20)
        you = mouth.you
        note = time.time() < mouth.note_until and not (stay and (you or said))
        if note:  # whether it can hear you: shown over its own window too, and with
            # the answers off. Found live: both off, it looked broken for hours.
            you, said, place = "", mouth.note, "corner"
        elif not (you or said) or not stay or hud_in_view():
            place = "off"
        if place == "off":
            if self.cap_last:
                self.cap.withdraw()
                self.cap_last = ()
            return
        frame = (you, said, place)
        if frame == self.cap_last:
            return
        shown, self.cap_last = bool(self.cap_last), frame
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        gap = round(70 * self.pill_k)

        def place_of(w: int, h: int) -> tuple[int, int]:
            if place == "corner":
                return sw - w - gap // 3, gap
            y = {"top": gap, "bottom": sh - h - gap}.get(place, (sh - h) // 2)
            return (sw - w) // 2, y

        k, right = self.pill_k * (0.85 if note else 1), place == "corner"
        img = caption.render(you, said, k, right)
        if not shown:  # what is behind it; its own words aren't there yet
            self.cap_light = is_light(*place_of(*img.size), *img.size)
        if self.cap_light:
            img = caption.render(you, said, k, right, light=True)
        self.cap_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.cap_label.configure(image=self.cap_img)
        if not shown:
            self.cap.deiconify()
        self.cap.attributes("-topmost", True)
        (w, h), (x, y) = img.size, place_of(*img.size)
        self.cap.geometry(f"{w}x{h}+{x}+{y}")

    def _bar_frame(self) -> None:
        from PIL import ImageTk

        from ultron import activity_bar

        a = self.app.activity
        state = "" if self.app.pilot else a.get("state", "")  # Pilot has its own pill
        if not state:
            if self.bar_last:
                self.bar.withdraw()
                self.bar_last = ()
            return
        secs = a["took"] if state != "working" else time.time() - a["since"]
        turn = self.tick if state == "working" else 0
        # the orb's place too: you may drag it while the bar has nothing new to say
        orb = (self.win.winfo_x(), self.win.winfo_y(), self.shown)
        frame = (state, a["text"], a["step"], int(secs), turn, orb)
        if frame == self.bar_last:
            return
        shown, self.bar_last = bool(self.bar_last), frame
        img = activity_bar.render(state, a["text"], a["step"], secs, turn, self.pill_k)
        self.bar_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.bar_label.configure(image=self.bar_img)
        if not shown:
            self.bar.deiconify()
        # Before the move: setting it afterwards made Tk forget the new place.
        self.bar.attributes("-topmost", True)
        (w, h), (x, y) = img.size, self._bar_place(*img.size)
        self.bar.geometry(f"{w}x{h}+{x}+{y}")

    def _bar_place(self, w: int, h: int) -> tuple[int, int]:
        """Beside the orb, on the side with room; above the clock when it's hidden."""
        gap = round(8 * self.pill_k)
        if self.shown is False:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            return sw - w - 2 * gap, sh - h - round(60 * self.pill_k)
        x, y = self.win.winfo_x(), self.win.winfo_y() + (self.SIZE - h) // 2
        left = ctypes.windll.user32.GetSystemMetrics(76)  # leftmost monitor's edge
        return (x - w - gap if x - w - gap >= left else x + self.SIZE + gap), y

    def _pill_frame(self) -> None:
        from PIL import ImageTk

        from ultron import pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if bool(status) != self.pill_shown:
            (self.pill.deiconify if status else self.pill.withdraw)()
            self.pill_shown = bool(status)
        if not status:
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        secs = (
            time.time() - info["since"] if working and info["since"] else info["took"]
        )
        frame = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if frame == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = frame
        self.pill.attributes("-topmost", True)
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.pill_k)
        self.pill_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.pill_label.configure(image=self.pill_img)

    def _note_yours(self) -> None:
        user32, pid = ctypes.windll.user32, ctypes.c_ulong()
        front = user32.GetForegroundWindow()
        user32.GetWindowThreadProcessId(front, ctypes.byref(pid))
        if front and pid.value != os.getpid():
            self.yours = front

    def _down(self, e):
        self.press = [e.x_root, e.y_root, self.win.winfo_x(), self.win.winfo_y(), False]

    def _drag(self, e):
        x0, y0, wx, wy, moved = self.press
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 4:
            self.press[4] = True
            self.win.geometry(f"+{wx + dx}+{wy + dy}")

    def _up(self, e):
        if self.press and self.press[4]:
            self.app.s["widget_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
            save_settings(self.app.s)
        else:
            from ultron import orb_buttons

            y = e.y - self.SIZE - self.LABEL_H
            button = orb_buttons.hit(e.x, y, self.SIZE, self.pill_k)
            if button == "mic":
                self.app.mute(self.app.s["listening"])
                ctypes.windll.user32.SetForegroundWindow(self.yours)
            elif button == "type":
                self._type_box()
            elif y < 0:
                open_hud()
        self.press = None

    def _type_box(self) -> None:
        """A line to type to Ultron, beside the orb. Enter sends it, Esc closes it."""
        import tkinter as tk

        if self.box is not None:
            self._close_box()
            return
        k, user32 = self.pill_k, ctypes.windll.user32
        self.box = box = tk.Toplevel(self.root, bg="#4a505c")
        box.overrideredirect(True)
        box.attributes("-topmost", True)
        entry = tk.Entry(
            box,
            bg="#181b22",
            fg="#f5f7fa",
            insertbackground="#f5f7fa",
            relief="flat",
            font=("Segoe UI", 11),
        )
        w, h = round(320 * k), round(34 * k)
        pad = max(1, round(k))
        entry.place(x=pad, y=pad, width=w - 2 * pad, height=h - 2 * pad)
        x, y = self._bar_place(w, h)
        box.geometry(f"{w}x{h}+{x}+{y + round(44 * k)}")  # the info bar is above it

        def send(_e) -> None:  # noqa: ANN001
            text = entry.get().strip()
            self._close_box()
            if text:
                self.app.typed(text)

        entry.bind("<Return>", send)
        entry.bind("<Escape>", lambda _e: self._close_box())
        box.update_idletasks()
        user32.SetForegroundWindow(user32.GetParent(box.winfo_id()))
        entry.focus_force()

    def _close_box(self) -> None:
        if self.box is not None:
            self.box.destroy()
            self.box = None
            ctypes.windll.user32.SetForegroundWindow(self.yours)

    def _row_frame(self) -> None:
        """The buttons, drawn again only when the microphone changed."""
        from PIL import ImageTk

        from ultron import orb_buttons

        on = bool(self.app.s["listening"])
        if on != self.row_shows:
            self.row_shows = on
            img = orb_buttons.render(self.SIZE, self.pill_k, on)
            self.row_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced ones
            self.canvas.itemconfigure(self.row, image=self.row_img)

    def _frame(self):
        if self.app.done:
            self.root.destroy()
            return
        self._note_yours()
        self._pill_frame()
        try:
            self._bar_frame()
            self._caption_frame()
            self._row_frame()
        except Exception:  # these must never freeze the orb
            log.exception("Info bar or caption not drawn")
            self.app.activity, self.app.mouth.you = {}, ""
            self.app.mouth.caption = []
        self.tick += 1
        state = self.app.state or "starting"
        visible = self.app.s.get("widget", True)
        if visible != self.shown:
            (self.win.deiconify if visible else self.win.withdraw)()
            self.shown = visible
        if visible:
            self.win.attributes("-topmost", True, "-alpha", self.ALPHA[state])
            from PIL import ImageTk

            for st in (
                state,
                "idle",
            ):  # the idle look stands in until this state's frames are drawn
                if st not in self.frames and st in self.pil:
                    self.frames[st] = [ImageTk.PhotoImage(f) for f in self.pil[st]]
            frames = self.frames.get(state) or self.frames.get("idle")
            if frames:
                # calm states turn slowly; with the microphone off it stands still
                i = 0 if state == "paused" else self.tick
                i = i if state in self.ACTIVE else i // 2
                self.canvas.itemconfigure(self.img, image=frames[i % len(frames)])
            lit = state in ("hearing", "follow", "idle") and self.app.level > 0.2
            step = min(3, int(self.app.level * 4)) if lit else -1
            self.canvas.itemconfigure(self.ring, image=self.rings[step] if lit else "")
        self.root.after(250 if self._nothing_new() else 70, self._frame)

    def _nothing_new(self) -> bool:
        """Microphone off and nothing going on: look less often, it costs power."""
        app, mouth = self.app, self.app.mouth
        busy = app.activity.get("state") or app.pilot or mouth.speaking
        shown = max(mouth.note_until, mouth.last_spoke + 15, mouth.asked + 60)
        return app.state == "paused" and not busy and time.time() > shown

    def run(self):
        self.root.mainloop()


# -- tray app -----------------------------------------------------------------------------------


class UltronApp:
    COLORS = {
        "idle": (255, 40, 30),
        "follow": (255, 90, 40),
        "hearing": (255, 70, 50),
        "thinking": (255, 150, 30),
        "speaking": (255, 30, 20),
        "paused": (110, 110, 110),
        "error": (180, 0, 200),
        "starting": (110, 110, 110),
        "dictating": (40, 160, 255),
    }
    TIPS = {
        "idle": 'Ultron: say "Ultron"',
        "follow": "Ultron: listening for your follow-up",
        "hearing": "Ultron: hearing you",
        "thinking": "Ultron: thinking",
        "speaking": "Ultron: speaking",
        "paused": "Ultron: microphone off",
        "error": "Ultron: microphone problem (see desktop.log)",
        "starting": "Ultron: starting up",
        "dictating": "Ultron: dictation on (Ctrl+Alt+Space to stop)",
    }

    def __init__(self):
        self.started = self.moved = time.time()
        self.s = load_settings()
        self.mouth = Mouth(self.s)
        self.brain = Brain(self.mouth)
        self.ears = Ears(self)
        self.hud_listening = False
        self.hud_talk = False  # Ultron's window is open: no wake word needed
        self.owner_at = 0.0  # last time the voiceprint matched you
        self.pilot = ""  # Pilot mode's status while it is on ("" = off)
        self.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
        self.activity: dict = {}  # what Ultron is doing, for the info bar
        self.level = 0.0  # how loud you are now, 0 to 1
        self.news = threading.Event()  # a new state for Ultron's window
        self.conversing = False
        self.dictating = 0.0  # when dictation last heard you (0 = off)
        self.dictated_latin = False
        self.state = ""
        self.icon = None
        self.done = False

    def _image(self, rgb):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((4, 4, 60, 60), outline=rgb + (255,), width=6)
        d.ellipse((22, 22, 42, 42), fill=rgb + (255,))
        return img

    def set_state(self, state: str) -> None:
        if state == self.state or self.icon is None:
            return
        self.state = state
        self.news.set()
        self.icon.icon = self._image(self.COLORS[state])
        self.icon.title = self.TIPS[state]

    def _events(self) -> None:
        """Speak reminders / morning brief and pause while the HUD listens."""
        vision = False
        # one client: a new one every second read the certificates each time
        client = httpx.Client(trust_env=False)
        while True:
            try:
                d = client.get(
                    f"{API}/v1/ultron/events", params={"client": "desktop"}, timeout=5
                ).json()
                self.hud_listening = bool(d.get("hud_listening"))
                talk = bool(d.get("hud_talk"))
                if talk != self.hud_talk:
                    log.info(
                        "Talk mode %s (the window is %s)",
                        "on" if talk else "off",
                        "open" if talk else "on standby or closed",
                    )
                    if not talk:
                        # Found live: on standby it still answered for a few seconds
                        # (the follow-up window after its last reply). Standby means
                        # only "Ultron" wakes it.
                        self.conversing = False
                        if not self.s.get("always_talk"):
                            on = self.s["listening"]
                            self.mouth.tell("standby" if on else "muted")
                    elif not self.s["listening"]:  # you opened it to talk: it can't
                        self.mouth.tell("muted")
                self.hud_talk = talk
                vision = bool(d.get("vision_on"))
                float_hud(vision and bool(d.get("vision_mini")))
                self.pilot = (
                    (d.get("pilot_status") or "ready") if d.get("pilot_on") else ""
                )
                self.activity = d.get("activity") or {}
                self._tray_tip()
                self.pilot_info = {
                    k: d.get(f"pilot_{k}") or 0 for k in ("step", "since", "took")
                }
                if d.get("caption_at", 0) > self.moved:  # "put your answers top right"
                    self.moved = d["caption_at"]
                    self._set_caption(d["caption"])(None, None)
                if d.get("restart_at", 0) > self.started:  # "Ultron, restart yourself"
                    self._restart()
                for ev in d.get("events", []):
                    if (
                        time.time() - ev.get("ts", 0) < 600
                    ):  # don't read out stale reminders
                        self.mouth.say(_persona(ev["text"]))
                        if self.icon is not None:
                            self.icon.notify(ev["text"][:250], "Ultron")
            except Exception:
                self.activity = {}  # the server is gone: so is what it was doing
            # the float, Pilot's pill and the info bar follow quickly
            busy = self.activity.get("state")
            time.sleep(0.4 if busy else 1)

    def _tidy(self) -> None:
        """In the background with the window closed: stop what only the window needs, and
        with the microphone off too, the voice program (Style-Bert-VITS2)."""
        shut = 0  # half minutes without the window
        while True:
            time.sleep(30)
            try:
                shut = 0 if _hud_window() or not _hud_programs() else shut + 1
                if shut >= 2:
                    rest_hud()
                    shut = 0
                quiet = time.time() - self.mouth.last_spoke > 600
                if not self.s["listening"] and quiet and not _hud_window():
                    _stop_voice_servers()
            except Exception:
                log.warning("Couldn't tidy up", exc_info=True)

    def _open_calls(self) -> None:
        """The shortcut was clicked while Ultron runs: only this copy can wake the
        window's web server, so the other one just rings here (see main)."""
        k = ctypes.windll.kernel32
        k.CreateEventW.restype = ctypes.c_void_p
        bell = ctypes.c_void_p(k.CreateEventW(None, False, False, OPEN_BELL))
        while k.WaitForSingleObject(bell, 0xFFFFFFFF) == 0:
            open_hud()

    def _tray_tip(self) -> None:
        """The icon by the clock says it too, when you point at it."""
        if self.icon is None or self.state not in self.TIPS:
            return
        text = self.activity.get("text") if self.activity.get("state") else ""
        tip = f"Ultron: {text}"[:120] if text else self.TIPS[self.state]
        if self.icon.title != tip:
            self.icon.title = tip

    def _restart(self) -> None:
        """Finish speaking, stop the services this app started, and exit: the watchdog
        starts a fresh copy, which starts the server again on the current code.
        ponytail: a server this app didn't start keeps running its old code."""
        end = time.time() + 15
        while self.mouth.speaking and time.time() < end:
            time.sleep(0.2)
        log.info("Restarting on request")
        stop_services()
        _stop_voice_servers()  # a voice server Ultron started on demand
        stop_server()
        os._exit(3)  # nonzero: the watchdog restarts us

    def _set_pilot(self, on: bool) -> None:
        try:
            r = httpx.post(f"{API}/v1/ultron/pilot", params={"on": on}, timeout=5)
            self.pilot = ("ready" if r.json().get("on") else "") if r.is_success else ""
            self.mouth.say(r.json().get("say", ""))
        except Exception:
            log.warning("Couldn't switch Pilot mode", exc_info=True)

    def toggle_dictation(self) -> None:
        """Ctrl+Alt+Space / tray: speak instead of typing, on or off."""
        self.dictating = 0.0 if self.dictating else time.time()
        self.dictated_latin = False
        if self.dictating:
            self.mouth.stop()
            self.conversing = False
        log.info("Dictation %s", "on" if self.dictating else "off")
        try:
            import winsound

            winsound.Beep(880 if self.dictating else 440, 120)
        except Exception:
            pass
        self.set_state("dictating" if self.dictating else "idle")

    def recheck_samples(self) -> None:
        """Run the saved voice samples through the current model; open the report."""
        stt = getattr(self.ears, "stt", None)
        if stt is None:
            self.mouth.say(lang.ack())
            return

        def run() -> None:
            try:
                report = samples.evaluate(
                    lambda a: transcribe(stt, a, _stt_model()), current=_min_logprob
                )
                log.info("Voice sample re-check written: %s", report)
                if hasattr(os, "startfile"):
                    os.startfile(report)  # noqa: S606 - our own report file
            except Exception:
                log.warning("Voice sample re-check failed", exc_info=True)

        threading.Thread(target=run, name="ultron-recheck", daemon=True).start()

    def _toggle(self, key: str):
        def fn(_icon, _item):
            self.s[key] = not self.s[key]
            save_settings(self.s)
            if key == "listening" and not self.s[key]:
                self.mouth.stop()

        return fn

    def check_own_change(self) -> None:
        """First start after Ultron changed its own code: does the server answer? If
        not, the change is taken back and it starts again as it was."""
        if not self_change.unproven():
            return
        try:
            httpx.get(f"{API}/health", timeout=20).raise_for_status()
        except httpx.HTTPError:
            log.error("Took back my own change: %s", self_change.take_back())
            self._restart()
        else:
            self_change.proven()

    def mute(self, off: bool) -> None:
        """The microphone, from the button under the orb. What it is saying stops too."""
        self.s["listening"] = not off
        save_settings(self.s)
        if off:
            self.mouth.stop()
            self.conversing = False
        if off or self.ears.hearing is not None:  # else it says so once it can hear
            self.ears._tell()

    def typed(self, text: str) -> None:
        """Something typed beside the orb: the same as saying it."""
        self.mouth.stop()
        threading.Thread(target=self.brain.ask, args=(text,), daemon=True).start()

    def _set_mic(self, name: str):
        def fn(_icon, _item):
            self.s["mic"] = name
            save_settings(self.s)
            self.ears.restart.set()

        return fn

    def menu(self):
        import pystray
        from pystray import MenuItem as Item

        mics = [
            Item(
                n,
                self._set_mic(n),
                checked=lambda _i, n=n: self.s["mic"] == n,
                radio=True,
            )
            for n in list_mics()
        ]
        return pystray.Menu(
            Item(lang.menu("Open Ultron"), lambda *_: open_hud(), default=True),
            Item(
                lang.menu("Floating widget"),
                lambda *_: self.toggle_widget(),
                checked=lambda _i: self.s.get("widget", True),
            ),
            Item(
                lang.menu("Show answers on the screen"),
                pystray.Menu(
                    *[
                        Item(
                            lang.menu(label),
                            self._set_caption(place),
                            checked=lambda _i, p=place: self.s["caption"] == p,
                            radio=True,
                        )
                        for place, label in (
                            ("center", "In the middle"),
                            ("bottom", "At the bottom"),
                            ("top", "At the top"),
                            ("corner", "At the top right"),
                            ("off", "Off"),
                        )
                    ]
                ),
            ),
            Item(
                lang.menu('Listening ("Ultron")'),
                self._toggle("listening"),
                checked=lambda _i: self.s["listening"],
            ),
            Item(
                lang.menu("Private voice (offline, robotic)"),
                self._toggle("private_voice"),
                checked=lambda _i: self.s["private_voice"],
            ),
            Item(
                lang.menu("Talk without the wake word"),
                self._toggle("always_talk"),
                checked=lambda _i: bool(self.s.get("always_talk")),
            ),
            Item(
                lang.menu("Dictation (Ctrl+Alt+Space)"),
                lambda *_: self.toggle_dictation(),
                checked=lambda _i: bool(self.dictating),
            ),
            Item(lang.menu("Microphone"), pystray.Menu(*mics)),
            Item(
                lang.menu("Voice samples"),
                pystray.Menu(
                    Item(
                        lang.menu("Save voice samples"),
                        self._toggle("save_samples"),
                        checked=lambda _i: bool(self.s.get("save_samples")),
                    ),
                    Item(
                        lang.menu("Re-check voice samples"),
                        lambda *_: self.recheck_samples(),
                    ),
                ),
            ),
            Item(
                lang.menu("Start with Windows"),
                lambda *_: set_autostart(not autostart_on()),
                checked=lambda _i: autostart_on(),
            ),
            Item(
                lang.menu("Pilot mode (I drive the PC)"),
                lambda *_: self._set_pilot(not self.pilot),
                checked=lambda _i: bool(self.pilot),
            ),
            pystray.Menu.SEPARATOR,
            Item(lang.menu("Quit Ultron"), self.quit),
        )

    def _set_caption(self, place: str):  # noqa: ANN202
        def fn(_icon, _item) -> None:  # noqa: ANN001
            self.s["caption"] = place
            save_settings(self.s)

        return fn

    def toggle_widget(self) -> None:
        self.s["widget"] = not self.s.get("widget", True)
        save_settings(self.s)

    def quit(self, icon, _item) -> None:
        self.mouth.stop()
        stop_services()
        _stop_voice_servers()  # a voice server Ultron started on demand
        self.done = True
        icon.stop()

    def _boot(self) -> None:
        self.set_state("starting")
        ensure_services()
        # Still "starting" until the ears are ready: found live, it said "online" 50 s
        # before it could hear, and everything said in between was lost.
        threading.Thread(target=self._events, daemon=True, name="ultron-events").start()
        threading.Thread(target=report_presence, args=(self,), daemon=True).start()
        threading.Thread(target=self.ears.run, daemon=True, name="ultron-ears").start()
        threading.Thread(target=self._tidy, daemon=True, name="ultron-tidy").start()

    def run(self) -> None:
        import pystray

        self.icon = pystray.Icon(
            "ultron",
            self._image(self.COLORS["starting"]),
            "Ultron: starting up",
            self.menu(),
        )
        threading.Thread(target=self._boot, daemon=True, name="ultron-boot").start()
        threading.Thread(target=self._open_calls, daemon=True).start()
        dictation.start_hotkey(self.toggle_dictation)
        self.icon.run_detached()  # tray runs in the background; the widget needs the main thread
        Widget(self).run()


def watchdog() -> None:
    """Run the app in a child process and start it again if it crashes.

    The audio and tray libraries are native code; a crash there (Windows heap corruption)
    can't be caught in Python. Quit from the tray exits with 0 and ends this too.
    """
    args = [a for a in sys.argv[1:] if a != "--child"]
    crashes: list[float] = []
    while True:
        rc = subprocess.call(
            [sys.executable, "-m", "ultron.ultron_desktop", "--child", *args]
        )
        if rc == 0:
            return
        if rc == 4:  # the mic did not come back (see Ears._stuck): not a crash
            log.warning("Restarting Ultron to get the microphone back")
            time.sleep(10)  # an unplugged mic: try again calmly, without giving up
            continue
        # 3 is a restart you asked for, maybe just to load that change
        if rc != 3 and self_change.unproven() and (what := self_change.take_back()):
            # it changed its own code, and with that it doesn't even start
            log.error("Took back my own change, it kept me from starting: %s", what)
        now = time.time()
        crashes = [t for t in crashes if now - t < 300] + [now]
        log.error("Ultron desktop exited with code %#x; restarting", rc & 0xFFFFFFFF)
        if len(crashes) > 5:  # crashing over and over: stop instead of looping forever
            log.error("Ultron desktop keeps crashing; giving up")
            return
        time.sleep(3)


def log_to_file() -> None:
    logging.basicConfig(
        filename=HOME_DIR / "desktop.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8",  # Chinese came out garbled in the log (Windows code page)
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per 4-second poll


def main() -> None:
    HOME_DIR.mkdir(exist_ok=True)
    log_to_file()
    if "--child" not in sys.argv:
        watchdog()
        return
    # One copy only (a second one would answer every question twice).
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\UltronDesktop")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        if "--open" in sys.argv:  # already running: the shortcut just opens the window
            k = ctypes.windll.kernel32
            k.CreateEventW.restype = ctypes.c_void_p
            bell = k.CreateEventW(None, False, False, OPEN_BELL)
            k.SetEvent(ctypes.c_void_p(bell))
        return
    try:  # draw the orb at real pixels (sharp) instead of letting Windows stretch it
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    load_env()
    autostart_moves_along()
    open_hud()  # always show the window with the orb, also after a restart
    try:
        UltronApp().run()
    except Exception:
        log.exception("Ultron desktop crashed")
        raise


if __name__ == "__main__":
    if "--check" in sys.argv:  # quick self-check, no mic or tray
        assert (
            _WAKE_PREFIX.sub("", "Hey Ultron, what's the time?").strip()
            == "what's the time?"
        )
        assert (
            _WAKE_PREFIX.match(" He Ultron")
            and _WAKE_PREFIX.match("Altron.")
            and not _WAKE_PREFIX.match("Ultraviolet light")
        )
        assert _HALLUCINATION.match("Thank you.") and not _HALLUCINATION.match(
            "thank you for the help"
        )
        assert _STOP.match("stop") and not _STOP.match("stop the music")
        print("mic:", pick_mic(""), list_mics())
        print("desktop checks ok")
    else:
        main()
