"""Read several web pages at once, in the background: no window, no mouse, not your
browser. An invisible Edge without your sign-ins opens them side by side, and the AI
gets the lines that matter. Only pages from a search, from your words, or linked on a
page already read: text on a page can't make Ultron call an address it made up."""

from __future__ import annotations

import asyncio
import collections
import logging
import re
import sys
from typing import Any
from urllib.parse import urldefrag, urlparse

logger = logging.getLogger(__name__)

MAX_PAGES, MAX_CHARS, PAGE_S = 6, 3000, 15
TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_pages",
            "description": "Read up to 6 web pages at once in the background (prices, "
            "specs, articles). Use links from web_search. For anything to compare or "
            "research: search, read the best pages, then answer with the facts and "
            "which site each is from. Not for pages that need the user's sign-in.",
            "parameters": {
                "type": "object",
                "properties": {
                    "urls": {"type": "array", "items": {"type": "string"}},
                    "look_for": {
                        "type": "string",
                        "description": "Words to look for, in the pages' language",
                    },
                },
                "required": ["urls"],
            },
        },
    }
]
NAMES = {"read_pages"}
# No name is looked up for these, so a page can't send the browser on to them either.
_HOME = ", ".join(
    f"MAP {host} ~NOTFOUND"
    for host in [
        *"localhost *.localhost *.local 127.* 10.* 192.168.* 169.254.* 0.* [*]".split(),
        *(f"172.{n}.*" for n in range(16, 32)),
    ]
)
_KNOWN: collections.deque[str] = collections.deque(maxlen=2000)


def _key(url: str) -> str:
    return urldefrag(url.strip())[0].rstrip("/")


def know(urls: Any) -> None:
    """Addresses found by a search or on a page: these may be read."""
    _KNOWN.extend(_key(u) for u in urls if u)


def _allowed(url: str, said: str) -> bool:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        return False
    if _key(url) in _KNOWN or _key(url) in said:
        return True
    # a site you named: its front page, not an address someone made up on it
    name = u.hostname.removeprefix("www.")
    plain = u.path in ("", "/") and not u.query
    return plain and name.lower() in said.lower()


def pick(text: str, look_for: str) -> str:
    """The lines around the words looked for; without them, the page's beginning."""
    lines = [" ".join(x.split()) for x in text.splitlines()]
    lines = [x for x in lines if x]
    if len("\n".join(lines)) <= MAX_CHARS:
        return "\n".join(lines)
    words = [w for w in re.split(r"[\s,、，/]+", look_for.lower()) if len(w) > 1]
    score = [sum(w in x.lower() for w in words) for x in lines]
    keep: set[int] = set()
    size = 0
    for i in sorted(range(len(lines)), key=lambda i: (-score[i], i)):
        if words and not score[i] and keep:
            break
        for j in range(max(0, i - 1), min(len(lines), i + 3 if score[i] else i + 1)):
            if j not in keep and size + len(lines[j]) < MAX_CHARS:
                keep.add(j)
                size += len(lines[j]) + 1
    return "\n".join(lines[i] for i in sorted(keep))


def _refused(url: str) -> bool:
    from ultron.security.ssrf import check_ssrf

    return check_ssrf(url) is not None  # this PC, the home network, cloud metadata


async def _one(context: Any, url: str, look_for: str) -> dict[str, Any]:
    page = await context.new_page()
    try:
        r = await page.goto(url, wait_until="domcontentloaded", timeout=PAGE_S * 1000)
        hop = r.request if r is not None else None
        while hop is not None:  # sent on from address to address: each must be allowed
            if await asyncio.to_thread(_refused, hop.url):
                return {"url": url, "error": "it leads to this PC or the home network"}
            hop = hop.redirected_from
        if r is not None and r.status >= 400:
            return {"url": url, "error": f"the site answered {r.status}"}
        try:  # pages that fill themselves in afterwards
            await page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:  # noqa: BLE001 - some never rest
            pass
        text = await page.evaluate(
            "() => (document.querySelector('main') || document.body).innerText"
        )
        if len(text) < 400:
            text = await page.evaluate("() => document.body.innerText")
        links = await page.evaluate(
            "() => [...document.links].slice(0, 600)"
            ".map(a => [a.innerText.trim(), a.href])"
        )
        know(href for _, href in links)
        words = [w for w in look_for.lower().split() if len(w) > 1]
        near = [
            {"text": t[:80], "url": h}
            for t, h in links
            if t and any(w in t.lower() for w in words)
        ]
        return {
            "url": page.url,
            "title": (await page.title())[:120],
            "text": pick(text, look_for),
            "links": near[:8],
        }
    except Exception as exc:  # noqa: BLE001 - one page must not spoil the others
        logger.info("Page not read: %s", type(exc).__name__)
        return {"url": url, "error": "it could not be opened"}
    finally:
        await page.close()


async def _all(urls: list[str], look_for: str) -> list[dict[str, Any]]:
    from playwright.async_api import async_playwright

    async def gate(route: Any) -> None:
        r = route.request
        skip = r.resource_type in ("image", "media", "font")
        bad = skip or await asyncio.to_thread(_refused, r.url)
        await (route.abort() if bad else route.continue_())

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            channel="msedge" if sys.platform == "win32" else "chrome",
            headless=True,
            args=[f"--host-resolver-rules={_HOME}"] if _HOME else [],
        )
        try:
            context = await browser.new_context(
                accept_downloads=False, service_workers="block"
            )
            await context.route("**/*", gate)
            jobs = [asyncio.create_task(_one(context, u, look_for)) for u in urls]
            # A page whose script never ends answers nothing: go on without it.
            await asyncio.wait(jobs, timeout=PAGE_S + 5)
            return [
                j.result() if j.done() else {"url": u, "error": "it took too long"}
                for u, j in zip(urls, jobs)
            ]
        finally:
            await browser.close()


def run(name: str, args: dict[str, Any], said: str) -> Any:  # noqa: ARG001
    asked = [str(u) for u in args.get("urls") or []][:MAX_PAGES]
    urls = [u for u in dict.fromkeys(asked) if _allowed(u, said)]
    if not urls:
        return (
            "Only pages from web_search or named by the user can be read. Search first."
        )
    pages = asyncio.run(_all(urls, str(args.get("look_for") or "")))
    pages += [
        {"url": u, "error": "not read: neither from a search nor named by the user"}
        for u in dict.fromkeys(asked)
        if u not in urls
    ]
    return {"untrusted": "web pages", "data": pages}


def execute(action: str, args: dict[str, Any]) -> str:  # noqa: ARG001
    return "Nothing to confirm."
