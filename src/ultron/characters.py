"""Character slots: a Live2D or VRM character in place of Ultron's orb.

Nothing ships with Ultron. Each user puts a model they have the right to use in
``~/.openjarvis/characters/<folder>/``:

* a Live2D model (``*.model3.json`` with its textures, motions...) or a ``*.vrm`` file;
* optionally ``character.json`` with the name and persona that replace Ultron's::

      {
        "name": "Mahiru",
        "persona": "Who the character is and how she talks.",
        "language": "Reply in Japanese.",
        "call_user": "Fujimiya-san",
        "model": "model/mahiru.model3.json"
      }

Live2D also needs Live2D's own Cubism Core, which may not be redistributed:
download it from live2d.com and put ``live2dcubismcore.min.js`` in
``~/.openjarvis/live2d/``.

The window shows the character in a sandboxed frame with no access to Ultron's
API. It loads the model files through a route that needs :data:`ASSET_KEY`, a
random key made at start-up and handed only to the Ultron window.
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

ASSET_KEY = secrets.token_urlsafe(18)
CORE_NAME = "live2dcubismcore.min.js"
# What a model folder may serve to the frame; character.json (persona) stays private.
_ASSET_TYPES = {
    ".json",
    ".moc3",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".vrm",
    ".wav",
    ".mp3",
    ".ogg",
}


def root() -> Path:
    return get_config_dir() / "characters"


def core_path() -> Path:
    return get_config_dir() / "live2d" / CORE_NAME


def _folder(name: str) -> Path | None:
    """The character's folder, or None for a missing or unsafe name."""
    if (
        not name
        or name.startswith(".")
        or "/" in name
        or "\\" in name
        or name != name.strip()
    ):
        return None
    folder = root() / name
    return folder if folder.is_dir() else None


def _settings(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / "character.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {"error": "character.json could not be read"}
    return (
        data
        if isinstance(data, dict)
        else {"error": "character.json must be an object"}
    )


def _model(folder: Path, chosen: Any) -> tuple[str, str]:
    """(kind, path inside the folder) of the model: live2d, vrm, or ('', '')."""
    if isinstance(chosen, str) and chosen:
        path = (folder / chosen).resolve()
        if path.is_relative_to(folder.resolve()) and path.is_file():
            rel = path.relative_to(folder.resolve()).as_posix()
            if rel.endswith(".model3.json"):
                return "live2d", rel
            if rel.endswith(".vrm"):
                return "vrm", rel
    for kind, pattern in (("live2d", "*.model3.json"), ("vrm", "*.vrm")):
        found = sorted(
            folder.rglob(pattern), key=lambda p: (len(p.parts), p.as_posix())
        )
        if found:
            return kind, found[0].relative_to(folder).as_posix()
    return "", ""


def load(name: str) -> dict[str, Any] | None:
    """Everything about one character, or None when there is no such folder."""
    folder = _folder(name)
    if folder is None:
        return None
    s = _settings(folder)
    kind, model = _model(folder, s.get("model"))

    def text(key: str, limit: int) -> str:
        v = s.get(key)
        return v.strip()[:limit] if isinstance(v, str) else ""

    return {
        "id": name,
        "name": text("name", 60) or name,
        "persona": text("persona", 4000),
        "language": text("language", 300),
        "call_user": text("call_user", 60),
        "kind": kind,
        "model": model,
        "error": s.get("error", "")
        or ("" if kind else "no .model3.json or .vrm in this folder"),
    }


def list_all() -> list[dict[str, Any]]:
    if not root().is_dir():
        return []
    out = []
    for folder in sorted(root().iterdir()):
        info = load(folder.name) if folder.is_dir() else None
        if info:
            out.append(info)
    return out


def active() -> dict[str, Any] | None:
    """The character on show, or None while Ultron is the orb or the humanoid."""
    from ultron.server import sentinel_mode

    if sentinel_mode.look() != "character":
        return None
    return load(sentinel_mode.character())


def asset(name: str, rel: str) -> Path | None:
    """A model file the frame may load, or None. ``_core`` is Live2D's Cubism Core."""
    if name == "_core":
        path = core_path()
        return path if rel == CORE_NAME and path.is_file() else None
    folder = _folder(name)
    if folder is None or not rel:
        return None
    base = folder.resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        return None
    if path.suffix.lower() not in _ASSET_TYPES or path == base / "character.json":
        return None
    return path


def system_prompt(info: dict[str, Any]) -> str:
    """The persona part of the system prompt, for the desktop app's voice."""
    name = info["name"]
    lines = [
        f"Your name is {name}.",
        "You are the user's personal AI assistant, speaking out loud.",
    ]
    if info["persona"]:
        lines.append(info["persona"])
    if info["call_user"]:
        lines.append(f'Address the user as "{info["call_user"]}".')
    if info["language"]:
        lines.append(info["language"])
    lines.append("Never call yourself Ultron or any model name.")
    lines.append(f"If asked who you are, say you are {name}.")
    return " ".join(lines)
