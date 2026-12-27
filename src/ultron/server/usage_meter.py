"""Tokens and money spent on the cloud brain: an answer to "how much have you used?"

Every call to the cloud model reports its token counts (the provider's `usage`
block); each one is kept as a line in ~/.openjarvis/ultron-usage.jsonl and priced
from the table below. Prices change: add or fix a model in
~/.openjarvis/ultron-prices.json, e.g. {"my-model": [0.2, 0.8]} (USD per million
input and output tokens). A model with no price is counted in tokens only.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# USD per million tokens (input, output), list prices checked 2026-12-20.
# Claude Haiku 5.5 is priced by prompt length: over 100K prompt tokens every rate x5.
PRICES: dict[str, tuple[float, float]] = {
    "chatgpt-plan/": (0.0, 0.0),  # counted by your ChatGPT plan, not by the token
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-haiku-4-5": (1.0, 5.0),
}
LONG_PROMPT = {"claude-haiku-5-5": (100_000, 5.0)}  # (prompt tokens, multiplier)

_LOCK = threading.Lock()


def _dir() -> Path:
    from ultron.core.paths import get_config_dir

    return get_config_dir()


def log_file() -> Path:
    return _dir() / "ultron-usage.jsonl"


def _prices() -> dict[str, tuple[float, float]]:
    table = dict(PRICES)
    try:
        extra = json.loads((_dir() / "ultron-prices.json").read_text(encoding="utf-8"))
        for k, v in extra.items():
            table[str(k)] = (float(v[0]), float(v[1]))
    except FileNotFoundError:
        pass
    except Exception as exc:
        logger.warning("ultron-prices.json not read: %s", exc)
    return table


def _price_for(model: str, table: dict[str, tuple[float, float]]):
    """Exact name, else the longest known name the model id starts with
    (providers add dates or suffixes: claude-haiku-5-5-20261007)."""
    if model in table:
        return model, table[model]
    best = max((k for k in table if model.startswith(k)), key=len, default=None)
    return (best, table[best]) if best else (None, None)


def cost(model: str, prompt: int, completion: int, table=None) -> float | None:
    table = table if table is not None else _prices()
    name, price = _price_for(model, table)
    if price is None:
        return None
    mult = 1.0
    if name in LONG_PROMPT and prompt > LONG_PROMPT[name][0]:
        mult = LONG_PROMPT[name][1]
    return (prompt * price[0] + completion * price[1]) * mult / 1_000_000


def record(model: str, usage: dict[str, Any] | None, where: str = "") -> None:
    """Keep one call's token counts. Never raises: metering must not break replies."""
    if not usage:
        return
    try:
        prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion = int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        )
        if not prompt and not completion:
            return
        line = {
            "ts": time.time(),
            "model": model or "unknown",
            "in": prompt,
            "out": completion,
            "where": where,
        }
        with _LOCK:
            path = log_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
    except Exception as exc:
        logger.info("Usage not recorded: %s", exc)


def _since(period: str) -> float:
    now = datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "yesterday":
        return (start - timedelta(days=1)).timestamp()
    if period == "week":
        return (start - timedelta(days=6)).timestamp()
    if period == "month":
        return start.replace(day=1).timestamp()
    if period == "all":
        return 0.0
    return start.timestamp()  # today


_CACHE: dict[str, Any] = {}


def summary(period: str = "today") -> dict[str, Any]:
    """Cached until the log or the price file changes (the window asks every 2.5 s)."""
    key = []
    for f in (log_file(), _dir() / "ultron-prices.json"):
        try:
            st = f.stat()
            key.append((st.st_mtime_ns, st.st_size))
        except OSError:
            key.append(None)
    stamp = (period, tuple(key), _since("today"))
    if _CACHE.get("stamp") != stamp:
        _CACHE.update(stamp=stamp, value=_summary(period))
    return _CACHE["value"]


def _summary(period: str = "today") -> dict[str, Any]:
    """Calls, tokens and estimated USD for today, yesterday, week, month or all."""
    period = (
        period if period in ("today", "yesterday", "week", "month", "all") else "today"
    )
    start = _since(period)
    end = _since("today") if period == "yesterday" else float("inf")
    table = _prices()
    models: dict[str, dict[str, Any]] = {}
    try:
        lines = log_file().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for raw in lines:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if not (start <= e.get("ts", 0) < end):
            continue
        m = models.setdefault(
            e["model"], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0}
        )
        m["calls"] += 1
        m["input_tokens"] += e.get("in", 0)
        m["output_tokens"] += e.get("out", 0)
        c = cost(e["model"], e.get("in", 0), e.get("out", 0), table)
        if c is None:
            m["usd"] = None
        elif m["usd"] is not None:
            m["usd"] += c
    priced = [m["usd"] for m in models.values() if m["usd"] is not None]
    for m in models.values():
        if m["usd"] is not None:
            m["usd"] = round(m["usd"], 6)
    return {
        "period": period,
        "calls": sum(m["calls"] for m in models.values()),
        "input_tokens": sum(m["input_tokens"] for m in models.values()),
        "output_tokens": sum(m["output_tokens"] for m in models.values()),
        "usd": round(sum(priced), 6),
        "unpriced_models": [k for k, m in models.items() if m["usd"] is None],
        "by_model": models,
        "note": "Estimated from list prices; the provider's bill is the final word. "
        "Only the cloud brain's calls since this was added are counted.",
    }
