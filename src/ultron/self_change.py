"""Ultron's own files: a copy to work in, putting a finished change in place, taking it
back. No git: a PC that downloaded Ultron as a zip has none, and an updated one has
files its git knows nothing about. Standard library only: the watchdog uses it to undo a
change that keeps Ultron from starting."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from ultron.core.paths import get_config_dir

REPO = Path(__file__).resolve().parents[2]
HOME = get_config_dir() / "self-dev"
APPLIED = HOME / "applied.json"  # what was put in place, newest last
# What a change may touch, and what it may never touch: its own rules and checks, the
# locks that keep others out, and where keys are read.
ALLOWED = re.compile(
    r"src/ultron/.+\.(py|md)|tests/test_\w+\.py|frontend/src/.+\.(ts|tsx|css)"
)
PROTECTED = re.compile(
    r"src/ultron/(self_change|owner_lock|llm|voice_id)\.py|src/ultron/security/.*"
    r"|src/ultron/server/(self_dev|ultron_safety)\.py"
)
_COPY = ("src/ultron", "tests", "frontend/src")
_FILES = ("pyproject.toml", "README.zh.md", "frontend/package.json")
_SKIP = shutil.ignore_patterns("__pycache__", "evals", "widget_orb", "*.pyc")


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def _all(root: Path) -> dict[str, str]:
    found = [
        p
        for d in _COPY
        for p in (root / d).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    return {p.relative_to(root).as_posix(): _hash(p) for p in found}


def copy_to(work: Path) -> None:
    """A copy of the running code to change, and a note of how each file was."""
    for d in _COPY:
        if d == "tests":  # only our own tests, not the original project's thousands
            (work / d).mkdir(parents=True)
            for p in (REPO / d).glob("*.py"):
                shutil.copy2(p, work / d / p.name)
        else:
            shutil.copytree(REPO / d, work / d, ignore=_SKIP)
    for f in (*_FILES, *(p.name for p in (REPO / "frontend").glob("tsconfig*.json"))):
        src = REPO / f if (REPO / f).is_file() else REPO / "frontend" / f
        if src.is_file():
            shutil.copy2(src, work / src.relative_to(REPO))
    (work / "base.json").write_text(json.dumps(_all(work)), encoding="utf-8")


def changed(work: Path) -> list[str]:
    base = json.loads((work / "base.json").read_text(encoding="utf-8"))
    now = _all(work)
    return sorted(f for f in base.keys() | now.keys() if base.get(f) != now.get(f))


def refused(files: list[str]) -> list[str]:
    return [f for f in files if PROTECTED.fullmatch(f) or not ALLOWED.fullmatch(f)]


def _history() -> list[dict]:
    try:
        return json.loads(APPLIED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _keep(history: list[dict]) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    APPLIED.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")


def put_in_place(work: Path, request: str) -> list[str]:
    """Copy the changed files over the running ones; the old ones are kept beside the
    work. Raises before touching anything if one was changed by someone else since."""
    base = json.loads((work / "base.json").read_text(encoding="utf-8"))
    files = changed(work)
    if bad := refused(files):
        raise RuntimeError(f"it touches files it may not: {', '.join(bad)}")
    if moved := [f for f in files if _hash(REPO / f) != base.get(f, "")]:
        raise RuntimeError(f"updated since the change was made: {', '.join(moved)}")
    for f in files:
        if (REPO / f).is_file():
            (work / "before" / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / f, work / "before" / f)
    # Written down first: a crash half-way must still be possible to take back.
    new = {f: _hash(work / f) for f in files}
    entry = {"work": str(work), "request": request, "files": new, "at": time.time()}
    _keep([*_history(), entry])
    for f in files:
        if new[f]:
            (REPO / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work / f, REPO / f)
        else:
            (REPO / f).unlink(missing_ok=True)
    return files


def take_back() -> str:
    """Undo the newest change. Returns what it was, or "" when there is none."""
    history = _history()
    if not history:
        return ""
    last = history[-1]
    before = Path(last["work"]) / "before"
    ours = [f for f in last["files"] if _hash(REPO / f) == last["files"][f]]
    if len(ours) < len(last["files"]) and any(
        _hash(REPO / f) != _hash(before / f) for f in last["files"] if f not in ours
    ):
        raise RuntimeError("those files were changed again since, so I left them")
    for f in ours:
        if (before / f).is_file():
            shutil.copy2(before / f, REPO / f)
        else:
            (REPO / f).unlink(missing_ok=True)
    _keep(history[:-1])
    return last["request"]


def unproven() -> bool:
    """Is the newest change one that Ultron hasn't run with yet?"""
    history = _history()
    return bool(history) and not history[-1].get("proven")


def proven() -> None:
    if unproven():
        history = _history()
        history[-1]["proven"] = True
        _keep(history)
