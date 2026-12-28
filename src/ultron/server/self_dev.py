"""Self-dev: Ultron changes its own code when you ask.

You ask for something; it reads its code and tells you a short plan with the cost so far;
only your own "go" starts the coding, in a copy (ultron.self_change), never in the
running files. Ultron then checks the result itself, a second look reviews it, and only
your own "apply" puts it in place. "Undo" takes it back, and a change that keeps Ultron
from starting is taken back by itself.

The work is done by Claude Code (inside the claude-agent-sdk package Setup installs) with
your own Claude key, in its own config folder. It gets no shell and no web: it reads and
edits the copy, nothing else. One job at a time."""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ultron import lang, llm, self_change
from ultron.core.utils import open_path
from ultron.self_change import HOME, REPO

BUDGET = 0.50  # US dollars one job may cost, all its steps together
OMNIROUTE = os.environ.get("ULTRON_DEV_GATEWAY", "http://127.0.0.1:20128")
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Only the user's own words can approve: a model or a web page can't say "go" for them.
_GO = re.compile(r"\b(go|go ahead|yes|approve[d]?|proceed|do it|start coding)\b", re.I)
_APPLY = re.compile(r"\b(apply|merge|install|yes)\b", re.I)
_NOT = re.compile(
    r"\b(no|not|don'?t|stop|wait|later)\b|不|别|別|先等|待って|ない|まだ", re.I
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "self_dev",
            "description": (
                "Change Ultron's own code. Not for settings (answers_place, the voice, the "
                "microphone). action=start with the feature or fix the user wants in "
                "Ultron itself: plans it, then tells the plan. action=go only when the "
                "user just approved that plan. action=apply puts a finished change into "
                "the running code (only when the user says apply). action=undo takes the "
                "last applied change back. action=status for progress, action=stop to "
                "cancel, action=test to run my regression checks on myself, "
                "action=report opens the last self-test report, action=list says what "
                "the self test checks, action=syscheck scores the PC and Ultron's health."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "start",
                            "go",
                            "note",
                            "apply",
                            "undo",
                            "status",
                            "stop",
                            "test",
                            "report",
                            "list",
                            "syscheck",
                        ],
                    },
                    "request": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]
NAMES = {"self_dev"}
RULES = """You work on Ultron, a voice and desktop assistant for Windows (Python in
src/ultron, its window in frontend/src). The desktop app is ultron_desktop.py (orb, tray,
microphone, captions in caption.py, the bar in activity_bar.py); the server's brain and
tools are in server/. You have a copy of the code; nothing you do reaches the running one.
- The smallest change that fully does what was asked. No extra options, no rewrites, no
  tidying beside it. Match the code around it.
- Text the user sees or hears: Chinese, Japanese, Spanish and English (see lang.py).
- Never weaken a confirmation, a refusal, a password or privacy rule.
- No new packages. Windows calls go through ctypes, as the code already does.
- You have no shell: Ultron runs the checks and tells you what failed."""
_NAMES = {
    "zh": "Simplified Chinese",
    "ja": "Japanese",
    "es": "Spanish",
    "en": "English",
}

_job: dict[str, Any] = {}
_lock = threading.Lock()
_SAVED = HOME / "job.json"  # a job waiting on the user survives "restart yourself"
_BUSY = ("planning", "awaiting_go", "coding", "reviewing", "checking")


def _save() -> None:
    keep = {k: str(v) if k == "dir" else v for k, v in _job.items() if k != "proc"}
    HOME.mkdir(parents=True, exist_ok=True)
    _SAVED.write_text(json.dumps(keep), encoding="utf-8")


def _load() -> None:
    try:
        saved = json.loads(_SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if saved.get("state") in ("awaiting_go", "done", "failed", "applied"):
        _job.update(saved, dir=Path(saved["dir"]))  # mid-run jobs died with the restart


def _say(key: str, what: str) -> None:
    from ultron.server import assistant_tools

    _save()  # every milestone is spoken, so every milestone is saved
    text = lang.SELF_DEV[key][_job["lang"]].format(
        what, f"{_job['cost']:.2f}", f"{BUDGET:.2f}"
    )
    assistant_tools.push_event("selfdev", text)


def _language(said: str) -> str:
    if code := lang.fixed_reply():
        return code if code in _NAMES else "en"
    if re.search(r"[\u3040-\u30ff]", said):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", said):
        return "zh"
    return "es" if lang.primary() == "es" else "en"


def _engine() -> Path | None:
    try:
        import claude_agent_sdk
    except ImportError:
        return None
    exe = "claude.exe" if sys.platform == "win32" else "claude"
    path = Path(claude_agent_sdk.__file__).parent / "_bundled" / exe
    return path if path.is_file() else None


def _missing() -> str:
    """What this PC lacks for it, as a sentence for the user; "" when all is there."""
    now = llm.choice()
    if now["provider"] != "claude" or not llm.key_of("claude"):
        return (
            "I can only change my own code with Claude: choose Claude and paste its key "
            "in Settings, under which AI to use."
        )
    if _engine() is None:
        return (
            "The part that writes code isn't installed yet: double-click Setup "
            "Ultron.cmd once, then start me again."
        )
    return ""


def _kill(proc: subprocess.Popen) -> None:
    """End the agent and everything it started."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            creationflags=_NOWIN,
        )
    else:
        proc.kill()


def _claude(prompt: str, edit: bool, timeout: int) -> str:
    """One run of Claude Code in the copy; what it costs is added to the job."""
    left = BUDGET - _job["cost"]
    if left < 0.01:
        raise RuntimeError("the budget for one change is used up.")
    env = {
        k: v
        for k, v in os.environ.items()  # it never sees the user's other secrets
        if not k.upper().endswith(("_KEY", "_TOKEN", "_PASSWORD", "_SECRET"))
        and not k.startswith(("ANTHROPIC_", "CLAUDE"))
    }
    env |= {
        "ANTHROPIC_API_KEY": llm.key_of("claude"),
        "ANTHROPIC_BASE_URL": llm.base_of("claude").removesuffix("/v1"),
        "CLAUDE_CONFIG_DIR": str(HOME / "claude-config"),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    model = llm.choice()["model"] or llm.PROVIDERS["claude"].model
    # Fixed argv, no shell; the prompt goes in by stdin. No folder but the copy: outside
    # it even reading needs a permission that nobody is there to give.
    proc = subprocess.Popen(  # nosemgrep
        [  # nosemgrep
            str(_engine()),
            "-p",
            "--model",
            model,
            "--append-system-prompt",
            RULES,
            "--permission-mode",
            "acceptEdits" if edit else "default",
            "--tools",
            "Read,Grep,Glob,Edit,Write" if edit else "Read,Grep,Glob",
            "--max-turns",
            "40",
            "--max-budget-usd",
            f"{left:.2f}",
            "--output-format",
            "json",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ],
        cwd=_job["dir"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        creationflags=_NOWIN,
    )
    _job["proc"] = proc
    try:
        out, _ = proc.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        raise RuntimeError(f"it took longer than {timeout // 60} minutes.") from None
    if _job.get("state") == "stopped":
        raise RuntimeError("stopped")
    try:
        got = json.loads(out)
    except ValueError:
        raise RuntimeError("the part that writes code gave no answer.") from None
    _job["cost"] += float(got.get("total_cost_usd") or 0)
    if got.get("is_error") or got.get("subtype") != "success":
        why = str(got.get("result") or got.get("subtype") or "unknown error")
        raise RuntimeError(why[:200])
    return str(got.get("result") or "").strip()


def _run_check(cmd: list[str], cwd: Path) -> str:
    """ "" when it passes, else the end of what it printed."""
    env = {**os.environ, "PYTHONPATH": str(_job["dir"] / "src"), "PYTHONUTF8": "1"}
    env["OPENJARVIS_HOME"] = str(HOME / "check-home")  # never your settings or keys
    r = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        creationflags=_NOWIN,
    )
    return "" if r.returncode == 0 else (r.stdout + r.stderr)[-3000:] or "failed"


_STARTS = (
    "import ultron.ultron_desktop, ultron.caption, ultron.activity_bar\n"
    "from ultron.server import ultron_brain as b\n"
    "assert b._tools(True) and b._guard_prompt()"
)


def _checks(work: Path) -> str:
    """Ultron's own gate: it never takes the agent's word that the change is fine.
    Returns what is wrong, or ""."""
    files = self_change.changed(work)
    if not files:
        return "Nothing was changed."
    if bad := self_change.refused(files):
        return f"These files may not be changed: {', '.join(bad)}. Put them back."
    py = [f for f in files if f.endswith(".py") and (work / f).is_file()]
    if py and (out := _run_check([sys.executable, "-m", "py_compile", *py], work)):
        return out
    if py and (out := _run_check([sys.executable, "-c", _STARTS], work)):
        return f"Ultron would not start any more:\n{out}"
    tests = [f for f in py if f.startswith("tests/")]
    pytest = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if tests and (out := _run_check([*pytest, *tests], work)):
        return out
    if any(f.startswith("frontend/") for f in files):
        return _window_check(work)
    return ""


def _window_check(work: Path) -> str:
    """The types of Ultron's window, with the packages of the running copy lent to it."""
    real, lent = REPO / "frontend/node_modules", work / "frontend/node_modules"
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(real), str(lent))  # needs no admin rights
    else:
        lent.symlink_to(real)
    try:
        tsc = real / "typescript/bin/tsc"
        return _run_check(["node", str(tsc), "--noEmit"], work / "frontend")
    finally:
        (lent.rmdir if sys.platform == "win32" else lent.unlink)()  # only the link


def _diff(work: Path) -> str:
    out: list[str] = []
    for f in self_change.changed(work):
        old, new = (
            p.read_text(encoding="utf-8").splitlines(keepends=True)
            if p.is_file()
            else []
            for p in (REPO / f, work / f)
        )
        out += difflib.unified_diff(old, new, f"a/{f}", f"b/{f}")
    return "".join(out)[:60000]


def _plan() -> None:
    self_change.copy_to(_job["dir"])
    plan = _claude(
        f"Plan this change to Ultron, don't edit anything: {_job['request']}\n\n"
        "Read the code concerned first. If Ultron can already do it (a setting, a word "
        "to say), say so instead. Reply in at most 4 short sentences in "
        f"{_NAMES[_job['lang']]}, for someone who doesn't program: what will be "
        "different, and the main risk. No code and no file names: it is read aloud.",
        edit=False,
        timeout=600,
    )
    _job.update(plan=plan, state="awaiting_go")
    _say("plan", plan[:700])


def _build() -> None:
    work = _job["dir"]
    task = f"Make this change: {_job['request']}\n\nAgreed plan:\n{_job['plan']}"
    ask = "Add one small test for it as tests/test_<name>.py if it can be tested there."
    wrong = ""
    for _ in range(
        3
    ):  # write, then twice put right what the checks or the review found
        _job["state"] = "coding"
        _claude(f"{task}\n\n{ask}", edit=True, timeout=1500)
        _job["state"] = "checking"
        wrong = _checks(work)
        if not wrong:
            _job["state"] = "reviewing"
            verdict = _claude(
                f"Review this change to Ultron. Asked for: {_job['request']}\n\nLook "
                "for bugs, weakened safety, and anything that wasn't asked for. Read "
                "the code around it. Begin with APPROVE if it can be used, otherwise with "
                f"CHANGES and at most 5 fixes that are really needed.\n\n{_diff(work)}",
                edit=False,
                timeout=900,
            )
            if verdict.upper().lstrip("*# ").startswith("APPROVE"):
                _job.update(state="done", files=self_change.changed(work))
                _say("done", ", ".join(Path(f).name for f in _job["files"]))
                return
            wrong = verdict
        task = (
            f"Your change for “{_job['request']}” is in the files. Put right:\n{wrong}"
        )
    raise RuntimeError(wrong.strip().splitlines()[-1][:200])


def _run(step) -> None:  # noqa: ANN001
    try:
        step()
    except Exception as exc:  # noqa: BLE001 - whatever it was, you must hear of it
        if _job.get("state") != "stopped":
            _job.update(state="failed", error=str(exc))
            _say("failed", str(exc))


def start(request: str, said: str = "") -> str:
    if why := _missing():
        return why
    with _lock:
        if _job.get("state") in _BUSY:
            return "I'm already working on one change. Ask for its status, or stop it."
        jid = time.strftime("%Y%m%d-%H%M%S")
        _job.clear()
        _job.update(
            id=jid,
            request=f"{request} (the user's own words: {said})" if said else request,
            dir=HOME / "jobs" / jid,
            lang=_language(said or request),
            state="planning",
            cost=0.0,
            at=time.time(),
        )
    threading.Thread(target=_run, args=(_plan,), daemon=True, name="self-dev").start()
    return (
        "I'm reading my code and will tell the plan in a minute or two. This uses the "
        f"user's Claude key, at most ${BUDGET:.2f} for the whole change; nothing is "
        "written before they say go."
    )


def go(said: str) -> str:
    if _job.get("state") != "awaiting_go":
        return "There's no plan waiting for approval."
    if _NOT.search(said) or not (
        _GO.search(said) or re.search(lang.GO_INTL, said, re.I)
    ):
        return "I need you to say go yourself before I change my code."
    _job["state"] = "coding"
    _save()
    threading.Thread(target=_run, args=(_build,), daemon=True, name="self-dev").start()
    return "Building it now in a separate copy of my code. I'll report when it's done."


def note(text: str) -> str:
    """Add the user's extra wish to the change before it is coded."""
    if _job.get("state") not in ("planning", "awaiting_go"):
        return "There's no change waiting to be coded."
    _job["request"] += f" Also: {text[:300]}"
    return "Noted; I'll follow that when I code it."


def apply(said: str) -> str:
    """Put a finished, checked change into the running code: only on the user's word."""
    if _job.get("state") != "done":
        return "There's no finished change to apply."
    if _NOT.search(said) or not (
        _APPLY.search(said) or re.search(lang.APPLY_INTL, said, re.I)
    ):
        return "I need you to say apply it yourself before I change my running code."
    try:
        self_change.put_in_place(_job["dir"], _job["request"])
    except RuntimeError as exc:
        return f"Not applied: {exc}."
    _job["state"] = "applied"
    _save()
    return "Applied to my running code. Say restart yourself to load it, or undo it."


def undo() -> str:
    try:
        what = self_change.take_back()
    except RuntimeError as exc:
        return f"Not undone: {exc}."
    if not what:
        return "There's no change of mine to undo."
    return f"Taken back: {what[:120]}. Say restart yourself to load it."


def stop() -> str:
    if _job.get("state") not in _BUSY:
        return "Nothing is running."
    _job["state"] = "stopped"
    if p := _job.get("proc"):
        _kill(p)
    return "Stopped. My running code was never touched."


REPORT = HOME / "last-self-test.txt"
_test: dict[str, Any] = {}  # the running or last self-test


def _last_total() -> int:
    """Checks in the last run: the yardstick for a real percentage."""
    try:
        return int(re.search(r"(\d+) checks", REPORT.read_text("utf-8"))[1])
    except (OSError, TypeError):
        return 0


def selftest() -> str:
    """Run the quick regression check on the running code; progress and a report."""
    if _test.get("state") == "running":
        return test_line()
    _test.clear()
    _test.update(
        state="running", at=time.time(), done=0, failed=[], section="start", checks=[]
    )
    _test["total"] = _last_total()

    def work() -> None:
        lines: list[str] = []
        try:
            proc = subprocess.Popen(
                [str(REPO / ".venv" / "Scripts" / "python.exe"), "-u"]
                + ["scripts/regress.py", "--quick"],
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=_NOWIN,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            for line in proc.stdout or []:
                lines.append(line.rstrip())
                item = line.strip()
                if item.startswith(("PASS", "FAIL")):
                    _test["done"] += 1
                    _test["checks"].append(
                        {
                            "name": item[4:].strip().split("  ")[0],
                            "ok": item.startswith("PASS"),
                            "section": _test["section"],
                        }
                    )
                    if item.startswith("FAIL"):
                        _test["failed"].append(item[4:].strip())
                elif item and not line.startswith(" "):
                    _test["section"] = item  # "Sanity", "Live (running Ultron)"
            ok = proc.wait() == 0
        except Exception as exc:
            ok = False
            _test["failed"].append(f"could not run: {exc}")
        took = time.time() - _test["at"]
        _test.update(state="passed" if ok else "failed", took=took, end=time.time())
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(
            f"Self test {time.ctime()}: {_test['done']} checks, "
            f"{len(_test['failed'])} failed, {took:.0f} s\n\n" + "\n".join(lines),
            encoding="utf-8",
        )
        _say(test_line())

    threading.Thread(target=work, daemon=True, name="self-test").start()
    total = _test["total"]
    return (
        f"Running my regression checks now, about {total} of them; "
        "ask me for the progress any time."
        if total
        else "Running my regression checks now; ask me for the progress any time."
    )


def test_line() -> str:
    """The self-test in one spoken sentence: progress while running, then the report."""
    if not _test:
        return ""
    t, done, bad = _test, _test["done"], _test["failed"]
    if t["state"] == "running":
        pct = f", about {min(99, 100 * done // t['total'])}%" if t["total"] else ""
        return (
            f"My self test is running: {done} checks done{pct}, now on "
            f"{t['section']}, {time.time() - t['at']:.0f} seconds in."
        )
    if t["state"] == "passed":
        return (
            f"Self test passed: all {done} checks good in {t['took']:.0f} seconds "
            "(lint, format, types, imports, and the live server). "
            "Say show the report to see every check."
        )
    return (
        f"Self test failed: {len(bad)} of {done} checks failed: "
        f"{'; '.join(bad[:3])}. Say show the report to see every check."
    )


def checklist() -> str:
    """What the self test checks, from the last run (or the script's groups)."""
    groups: dict[str, list[str]] = {}
    section = ""
    try:
        for line in REPORT.read_text("utf-8").splitlines()[2:]:
            item = line.strip()
            if item.startswith(("PASS", "FAIL")):
                name = re.sub(r"\s+@ \w+.*|^GET ", "", item[4:].strip().split("  ")[0])
                groups.setdefault(section, []).append(name)
            elif item and not line.startswith(" ") and item != "ALL GOOD":
                section = re.sub(r"\s*\(.*\)", "", item)
    except OSError:
        pass
    if not groups:
        return (
            "My self test checks GitHub CI, then lint, formatting, TypeScript types "
            "and imports, then the live server: health, the HUD, its endpoints, the "
            "security guards, the brain and the voice. Say run it to start."
        )
    total = sum(len(v) for v in groups.values())
    parts = [f"{k}: {', '.join(v)}" for k, v in groups.items()]
    return (
        f"I run {total} checks in {len(groups)} groups. "
        + ". ".join(parts)
        + ". Say run the self test to start."
    )


_health: dict[str, Any] = {}  # the last system check


def syscheck() -> str:
    """Score the PC and Ultron itself (0-100 each) and say the weakest spot."""
    import psutil

    from ultron.server import ultron_brain

    st = ultron_brain.machine_stats(sample=0.5)
    items = [
        ("CPU headroom", 100 - st["cpu"], f"{st['cpu']:.0f}% busy"),
        (
            "Memory free",
            100 - 100 * st["ram_used"] / st["ram_total"],
            f"{st['ram_used']} of {st['ram_total']} GB used",
        ),
    ]
    if gpu := st.get("gpu"):
        items.append(("GPU headroom", 100 - gpu["util"], f"{gpu['util']:.0f}% busy"))
        items.append(
            (
                "GPU mem free",
                100 - 100 * gpu["vram_used"] / gpu["vram_total"],
                f"{gpu['vram_used']} of {gpu['vram_total']} GB used",
            )
        )
    disk = psutil.disk_usage(Path.home().anchor)
    items.append(("Disk free", 100 - disk.percent, f"{disk.free / 2**30:.0f} GB free"))
    if (bat := psutil.sensors_battery()) is not None:
        items.append(("Battery", bat.percent, "charging" if bat.power_plugged else ""))
    try:  # the cloud brain's gateway answers
        import httpx

        if httpx.get(f"{OMNIROUTE}/v1/models", timeout=3).status_code >= 500:
            raise RuntimeError  # any answer (even 401: needs a key) means it's up
        items.append(("Brain link", 100, "OmniRoute up"))
    except Exception:
        items.append(("Brain link", 0, "OmniRoute down: local fallback"))
    if ms := st["reply_ms"]:
        items.append(
            (
                "Brain speed",
                max(0, min(100, 100 - (ms - 1500) / 100)),
                f"{ms / 1000:.1f} s",
            )
        )
    if _test.get("done") and _test["state"] != "running":
        ok = sum(c["ok"] for c in _test.get("checks", [])) or (
            _test["done"] - len(_test["failed"])
        )
        items.append(("Self test", 100 * ok / _test["done"], _test["state"]))
    scored = [
        {"name": n, "score": round(max(0, min(100, v))), "detail": d}
        for n, v, d in items
    ]
    overall = round(sum(i["score"] for i in scored) / len(scored))
    _health.clear()
    _health.update(score=overall, items=scored, at=time.time())
    weak = min(scored, key=lambda i: i["score"])
    return (
        f"System check: {overall}% healthy across {len(scored)} checks. "
        + (
            f"Weakest is {weak['name'].lower()} at {weak['score']}%, {weak['detail']}."
            if weak["score"] < 60
            else "Everything looks good."
        )
        + " The details are on the System panel."
    )


def activity() -> str:
    """What Ultron is doing in the background right now, for its own prompt."""
    parts = []
    if _job.get("state"):
        parts.append(
            f"Self-dev job '{_job.get('request', '')[:80]}' is {_job['state']}"
            + (f" ({_job['error']})" if _job.get("error") else "")
            + "."
        )
    if _test and (_test["state"] == "running" or time.time() - _test["end"] < 3600):
        parts.append(test_line())
    return " ".join(parts)


def waiting() -> bool:
    return _job.get("state") == "awaiting_go"


def board() -> dict[str, Any]:
    """Self test and system check, for the HUD."""
    test = {k: v for k, v in _test.items() if k != "failed"} if _test else None
    return {"test": test, "health": _health or None}


def status() -> dict[str, Any]:
    keys = ("id", "request", "state", "plan", "files", "cost", "error")
    return {k: _job[k] for k in keys if k in _job}


def run(name: str, args: dict[str, Any], said: str) -> str:
    action = args.get("action")
    if action == "start":
        return start(str(args.get("request") or said)[:500], said[:300])
    if action == "go":
        return go(said)
    if action == "apply":
        return apply(said)
    if action == "undo":
        return undo()
    if action == "note":
        return note(str(args.get("request") or said))
    if action == "stop":
        return stop()
    if action == "test":
        return selftest()
    if action == "list":
        return checklist()
    if action == "syscheck":
        return syscheck()
    if action == "report" and REPORT.exists():
        open_path(REPORT)  # our own report file, in the default text viewer
        return test_line() or "Opened my last self-test report."
    return activity() or "Nothing is running right now."


_load()
