"""How much memory and processor Ultron takes in the background: microphone off, its
window closed. Run by .github/workflows/windows-install.yml after Setup."""

import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil

HOME = Path.home() / ".openjarvis"
ROOT = Path(__file__).resolve().parents[2]
MB = 1024 * 1024


def ours() -> list[psutil.Process]:
    """Every program that runs from Ultron's folder, and what those started."""
    found = {}
    for p in psutil.process_iter():
        try:
            line = " ".join(p.cmdline())
            if p.pid != psutil.Process().pid and "ultron" in line.lower():
                if "check_memory" in line:
                    continue
                for q in [p, *p.children(recursive=True)]:
                    if q.name().lower() not in ("msedge.exe", "conhost.exe"):
                        found[q.pid] = q
        except psutil.Error:
            pass
    return list(found.values())


def report(title: str) -> float:
    procs, total, ram, cpu = ours(), 0.0, 0.0, 0.0
    before = {}
    for p in procs:
        try:
            before[p.pid] = sum(p.cpu_times()[:2])
        except psutil.Error:
            pass
    time.sleep(20)
    print(f"\n== {title}")
    for p in procs:
        try:
            m = p.memory_info()
            used = (sum(p.cpu_times()[:2]) - before[p.pid]) / 20 * 100
            line = " ".join(p.cmdline())[-90:]
            size = f"{m.private / MB:6.0f} MB own {m.rss / MB:6.0f} MB in RAM"
            print(f"{size} {used:5.1f} % of a core  {p.name()}  {line}")
            ram += m.rss / MB
            total += m.private / MB
            cpu += used
        except (psutil.Error, KeyError):
            pass
    print(
        f"{total:6.0f} MB own {ram:6.0f} MB in RAM together, {cpu:.1f} % of a core",
        flush=True,
    )
    return total


def stop() -> None:
    for p in ours():
        try:
            p.kill()
        except psutil.Error:
            pass
    time.sleep(3)


def start(listening: bool) -> None:
    s = {"listening": listening, "caption": "off"}
    (HOME / "desktop.json").write_text(json.dumps(s), encoding="utf-8")
    exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    subprocess.Popen([str(exe), "-m", "ultron.ultron_desktop"], cwd=ROOT)


def close_window() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], capture_output=True)


def window_server() -> bool:
    try:
        return "Ultron" in httpx.get("http://localhost:5173/", timeout=3).text
    except httpx.HTTPError:
        return False


def models() -> None:
    """The speech models come, hear a sentence, go completely, and come back."""
    import numpy as np

    from ultron import ultron_desktop as desk
    from ultron.hearing import Hearing

    wav = HOME / "check.wav"
    say = (
        "Add-Type -AssemblyName System.Speech; $s = New-Object "
        "System.Speech.Synthesis.SpeechSynthesizer; $f = New-Object System.Speech."
        "AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono'); "
        f"$s.SetOutputToWaveFile('{wav}', $f); "
        "$s.Speak('Please open the weather page'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", say], check=True)
    sound = np.frombuffer(wav.read_bytes()[44:], np.int16).astype(np.float32) / 32768
    me = psutil.Process()
    for turn in ("first time", "again"):
        t = time.time()
        h = Hearing()
        print(f"models {h.model} on {h.device}, {turn}: {time.time() - t:.1f} s")
        t = time.time()
        text = desk.transcribe(h.stt, sound, h.model).text
        print(f"heard {text!r} in {time.time() - t:.1f} s")
        check("the sentence is understood", "weather" in text.lower(), text)
        kids = me.children(recursive=True)
        size = sum(k.memory_info().private for k in kids) / MB
        print(f"the models take {size:.0f} MB own")
        h.close()
        time.sleep(1)
        gone = not [k for k in kids if k.is_running()]
        check("putting them away gives all of it back", gone)


FAILED = []


def check(name: str, ok: bool, info: object = "") -> None:
    print("ok  " if ok else "FAIL", name, info, flush=True)
    if not ok:
        FAILED.append(name)


if __name__ == "__main__":
    stop()
    models()
    start(listening=False)
    time.sleep(120)
    report("microphone off, window open")
    check("the window's page is there", window_server())
    close_window()
    time.sleep(130)
    report("microphone off, window closed")
    check("the window's server is stopped", not window_server())
    exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    t = time.time()
    subprocess.Popen([str(exe), "-m", "ultron.ultron_desktop", "--open"], cwd=ROOT)
    while not window_server() and time.time() - t < 90:
        time.sleep(0.3)
    print(f"window opened again: its page after {time.time() - t:.1f} s")
    check("the shortcut opens the window again", window_server())
    time.sleep(100)
    check("it stays while the window is open", window_server())
    log = (HOME / "desktop.log").read_text(encoding="utf-8", errors="replace")
    errors = log.split("Echo cancelling on")[-1].count("Traceback")
    errors -= log.split("Echo cancelling on")[-1].count("Speaking failed")
    check("nothing went wrong (but for the missing speakers)", errors <= 0, errors)
    print("\n--- desktop.log\n" + log[-3500:])
    stop()
    print(f"{len(FAILED)} failed: {FAILED}" if FAILED else "all passed")
    sys.exit(bool(FAILED))
