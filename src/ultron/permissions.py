"""What Ultron may do, what it asks first and what it refuses (permissions.zh.md).

One text for the window's settings, the my_permissions tool and the repo, so Ultron
answers "can you...?" from the real rules instead of guessing."""

from __future__ import annotations

import re
from pathlib import Path

FILE = Path(__file__).with_name("permissions.zh.md")


def text() -> str:
    return FILE.read_text(encoding="utf-8")


def sections() -> dict[str, str]:
    """ "## key | title" blocks, by key."""
    parts = re.split(r"^## (\w+) \| ", text(), flags=re.M)[1:]
    return dict(zip(parts[::2], (p.strip() for p in parts[1::2])))
