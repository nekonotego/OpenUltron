"""After Setup on a clean Windows: is Ultron really up, and does it answer with nothing
but what Setup installed? Run by .github/workflows/windows-install.yml."""

import json
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home() / ".openjarvis"
FAILED = []


def check(name: str, ok: bool, info: object = "") -> None:
    print("ok  " if ok else "FAIL", name, info, flush=True)
    if not ok:
        FAILED.append(name)


def ask(url: str, body: dict | None = None, timeout: int = 180) -> str:
    data = None if body is None else json.dumps(body).encode()
    head = {"Content-Type": "application/json"}
    with urllib.request.urlopen(
        urllib.request.Request(url, data, head), timeout=timeout
    ) as r:
        return r.read().decode()


def wait(name: str, url: str, minutes: float) -> None:
    t, why = time.time(), ""
    while time.time() - t < minutes * 60:
        try:
            ask(url, timeout=10)
            return check(name, True, f"after {time.time() - t:.0f} s")
        except OSError as exc:
            why = str(exc)
            time.sleep(3)
    check(name, False, why)


settings = (HOME / "cloud-keys.env").read_text(encoding="utf-8")
check(
    "settings written, Windows' language first", "ULTRON_LANGS=en,zh,ja,es" in settings
)
API = "http://127.0.0.1:8000"
wait("the server answers", f"{API}/v1/ultron/llm", 5)
wait("the window's page loads", "http://localhost:5173/ultron", 3)
now = json.loads(ask(f"{API}/v1/ultron/llm"))
check("the free local AI is chosen", now["provider"] == "ollama", now["provider"])
t = time.time()
test = json.loads(ask(f"{API}/v1/ultron/llm/test", {}))
check("the AI answers and uses tools", test["ok"], test)
events = json.loads(ask(f"{API}/v1/ultron/events?client=desktop"))
check("the info bar has something to read", "activity" in events, events)
log = (HOME / "desktop.log").read_text(encoding="utf-8", errors="replace")
check("the tray app runs", "Traceback" not in log.split("Starting Ultron HUD")[0])
print("\n--- desktop.log\n" + log[-5000:])
print(f"\n{len(FAILED)} failed: {FAILED}" if FAILED else "\nall passed")
sys.exit(bool(FAILED))
