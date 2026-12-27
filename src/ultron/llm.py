"""Which AI is Ultron's brain: the company, the model, and how you pay for it.

Two ways in, picked in the window's settings:
- your ChatGPT plan ("Continue with ChatGPT", ultron.chatgpt_plan), no key;
- an API key from any company below, or a model on this PC (Ollama), or any other
  OpenAI-compatible address.

The choice is ~/.openjarvis/brain.json. Keys stay where they always were, in
~/.openjarvis/cloud-keys.env, and are never sent back to the window. Without a
brain.json, ULTRON_PROVIDER in that file decides (Setup writes it)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlparse

from ultron.core.paths import get_config_dir


class Provider(NamedTuple):
    base: str  # OpenAI-compatible address
    key: str  # name of its key in cloud-keys.env ("" = needs none)
    model: str  # default model ("" = pick one from its list)
    label: str
    key_page: str = ""  # where you get a key


def _ollama() -> str:
    """Ollama's address. OLLAMA_HOST is Ollama's own setting, where "0.0.0.0" (listen
    everywhere) and addresses without http:// or a port are normal."""
    raw = os.environ.get("OLLAMA_HOST", "").strip() or "127.0.0.1"
    u = urlparse(raw if "://" in raw else f"http://{raw}")
    host = "127.0.0.1" if u.hostname in (None, "0.0.0.0", "::") else u.hostname
    return f"{u.scheme}://{f'[{host}]' if ':' in host else host}:{u.port or 11434}"


OLLAMA = _ollama()
LOCAL_MODEL = os.environ.get("OMNIROUTE_LOCAL_FALLBACK", "qwen3.5:2b")  # Setup gets it
# Defaults checked 2026-12-16; models come and go, so the window lists the company's
# own current models instead of names written here.
PROVIDERS: dict[str, Provider] = {
    "chatgpt": Provider("https://api.openai.com/v1", "", "", "ChatGPT plan"),
    "claude": Provider(
        "https://api.anthropic.com/v1",
        "ANTHROPIC_API_KEY",
        "claude-haiku-5-5",
        "Claude (Anthropic)",
        "https://console.anthropic.com/settings/keys",
    ),
    "openai": Provider(
        "https://api.openai.com/v1",
        "OPENAI_API_KEY",
        "gpt-6-luna",
        "OpenAI (GPT)",
        "https://platform.openai.com/api-keys",
    ),
    "gemini": Provider(
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
        "gemini-3.8-flash",
        "Gemini (Google)",
        "https://aistudio.google.com/apikey",
    ),
    "deepseek": Provider(
        "https://api.deepseek.com/v1",
        "DEEPSEEK_API_KEY",
        "deepseek-chat",
        "DeepSeek",
        "https://platform.deepseek.com/api_keys",
    ),
    "glm": Provider(
        "https://api.z.ai/api/paas/v4",
        "ZAI_API_KEY",
        "glm-5.3-flash",
        "GLM (Z.ai)",
        "https://z.ai",
    ),
    "kimi": Provider(
        "https://api.moonshot.ai/v1",
        "MOONSHOT_API_KEY",
        "",
        "Kimi (Moonshot)",
        "https://platform.moonshot.ai",
    ),
    "qwen": Provider(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "DASHSCOPE_API_KEY",
        "",
        "Qwen (Alibaba)",
        "https://modelstudio.console.alibabacloud.com",
    ),
    "minimax": Provider(
        "https://api.minimax.io/v1",
        "MINIMAX_API_KEY",
        "",
        "MiniMax",
        "https://platform.minimax.io",
    ),
    "grok": Provider(
        "https://api.x.ai/v1", "XAI_API_KEY", "", "Grok (xAI)", "https://console.x.ai"
    ),
    "mistral": Provider(
        "https://api.mistral.ai/v1",
        "MISTRAL_API_KEY",
        "",
        "Mistral",
        "https://console.mistral.ai/api-keys",
    ),
    "groq": Provider(
        "https://api.groq.com/openai/v1",
        "GROQ_API_KEY",
        "",
        "Groq",
        "https://console.groq.com/keys",
    ),
    "openrouter": Provider(
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "nvidia/nemotron-3.5-lightning:free",
        "OpenRouter (many models, some free)",
        "https://openrouter.ai/keys",
    ),
    "nvidia": Provider(
        "https://integrate.api.nvidia.com/v1",
        "NVIDIA_API_KEY",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "NVIDIA (free key)",
        "https://build.nvidia.com",
    ),
    "ollama": Provider(
        f"{OLLAMA}/v1", "", LOCAL_MODEL, "Ollama (on this PC, free and private)"
    ),
    "custom": Provider("", "ULTRON_API_KEY", "", "Any OpenAI-compatible address"),
}
# "" / "omniroute" = the free OmniRoute combo, upstream's default.

_LOCK = threading.Lock()
# Not chat models: a list mixes them in.
_NOT_CHAT = re.compile(
    r"embed|whisper|tts|speech|audio|realtime|transcri|image|dall-e|imagen|veo|video"
    r"|moderation|guard|rerank|ocr|sora|lyria|search-preview|instruct-0|babbage|davinci",
    re.I,
)


def _file() -> Path:
    return get_config_dir() / "brain.json"


def _keys_file() -> Path:
    return get_config_dir() / "cloud-keys.env"


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step, readable by you only: never half a key file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)  # 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def choice() -> dict[str, str]:
    """{"provider", "model", "base"}: the window's choice, else the environment's."""
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
        if saved.get("provider") in PROVIDERS or saved.get("provider") == "":
            return {k: str(saved.get(k) or "") for k in ("provider", "model", "base")}
    except (OSError, ValueError, AttributeError):
        pass
    name = os.environ.get("ULTRON_PROVIDER", "").strip().lower()
    return {
        "provider": name if name in PROVIDERS else "",
        "model": os.environ.get("ULTRON_BRAIN_MODEL", "").strip(),
        "base": os.environ.get("ULTRON_API_BASE", "").strip(),
    }


def key_of(name: str) -> str:
    """This company's key. The file first: it is where the window saves a new one."""
    var = PROVIDERS[name].key
    if not var:
        return ""
    try:
        for raw in _keys_file().read_text(encoding="utf-8-sig").splitlines():
            k, eq, v = raw.strip().partition("=")
            if eq and k.strip() == var and v.strip():
                return v.strip().strip("\"'")
    except OSError:
        pass
    return os.environ.get(var, "").strip()


def base_of(name: str, base: str = "") -> str:
    """The address to call. Only `custom` (or ULTRON_API_BASE) can point elsewhere."""
    return (base or PROVIDERS[name].base).rstrip("/")


def _check_base(url: str) -> str:
    u = urlparse(url.strip())
    local = u.hostname in ("127.0.0.1", "localhost", "::1")
    if not u.hostname or not (u.scheme == "https" or (u.scheme == "http" and local)):
        raise ValueError(
            "The address must start with https:// (http:// only for this PC)"
        )
    if u.username or u.password or u.query or u.fragment:
        raise ValueError("The address can't contain a name, password, ? or #")
    return url.strip().rstrip("/")


def _save_key(var: str, value: str) -> None:
    """Set one line of cloud-keys.env, leaving every other line as it is."""
    if value and not re.fullmatch(r"[\x21-\x7e]{8,500}", value):
        raise ValueError("That doesn't look like an API key (no spaces or line breaks)")
    path = _keys_file()
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        lines = []
    mine = re.compile(rf"^\s*{re.escape(var)}\s*=")
    at = next((i for i, x in enumerate(lines) if mine.match(x)), len(lines))
    lines = [x for x in lines if not mine.match(x)]
    lines.insert(min(at, len(lines)), f"{var}={value}")
    write_private(path, "\n".join(lines) + "\n")
    if value:
        os.environ[var] = value
    else:
        os.environ.pop(var, None)


def save(new: dict[str, Any]) -> dict[str, Any]:
    """What the window sent: {"provider", "model", "base", "api_key"}. An empty api_key
    keeps the saved one, "-" removes it."""
    name = str(new.get("provider") or "")
    if name and name not in PROVIDERS:
        raise ValueError("Unknown AI")
    model = str(new.get("model") or "").strip()
    if len(model) > 200 or re.search(r"\s", model):
        raise ValueError("That isn't a model name")
    key = str(new.get("api_key") or "").strip()
    with _LOCK:
        base = ""
        if name == "custom":
            base = _check_base(str(new.get("base") or ""))
            if not model:
                raise ValueError("Type the model's name")
            if base != choice()["base"].rstrip("/") and key_of(name) and not key:
                # A saved key must never travel to an address it wasn't given for.
                raise ValueError("New address: enter its API key again ('-' for none)")
        if key and name and PROVIDERS[name].key:
            _save_key(PROVIDERS[name].key, "" if key == "-" else key)
        write_private(
            _file(),
            json.dumps({"provider": name, "model": model, "base": base}, indent=1),
        )
    return public()


def public() -> dict[str, Any]:
    """For the window: every way in, and whether a key is saved. Never a key."""
    now = choice()
    return {
        **now,
        "providers": [
            {
                "id": name,
                "label": p.label,
                "model": p.model,
                "needs_key": bool(p.key),
                "has_key": bool(key_of(name)),
                "key_page": p.key_page,
            }
            for name, p in PROVIDERS.items()
        ],
    }


def models(name: str) -> list[dict[str, str]]:
    """The models you can use right now, from the company's own list."""
    import httpx

    if name == "chatgpt":
        from ultron import chatgpt_plan

        return chatgpt_plan.models()
    p, key = PROVIDERS[name], key_of(name)
    if p.key and not key and name != "custom":
        raise ValueError("Save an API key first")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if name == "claude":  # its list wants its own header
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    base = base_of(name, choice()["base"] if name == "custom" else "")
    r = httpx.get(
        f"{base}/models",
        headers=headers,
        params={"limit": 100} if name == "claude" else None,
        timeout=15,
    )
    r.raise_for_status()
    out = []
    for m in r.json().get("data") or []:
        slug = str(m.get("id") or "").removeprefix("models/")
        if slug and not _NOT_CHAT.search(slug):
            label = m.get("display_name") or m.get("name") or slug
            out.append({"id": slug, "label": str(label)})
    return sorted(out, key=lambda m: m["id"].lower())
