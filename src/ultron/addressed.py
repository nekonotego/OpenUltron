"""Is a follow-up meant for Ultron? (the "context window" after a reply)

After Ultron answers you can keep talking without the wake word for a few seconds.
Without a check, anyone talking in the room in those seconds gets an answer too.
Design idea from other assistants (rewritten here, no code copied): first cheap rules
that are sure either way, then, only for the unclear middle, one short question to
the brain. Anything that fails or takes too long counts as "yes": you are mid-
conversation, and a missed reply is worse than an extra one.

ULTRON_ADDRESSED=rules  rules only, never asks the brain
ULTRON_ADDRESSED=off    no check (the old behaviour)
"""

from __future__ import annotations

import logging
import os
import re

from ultron import lang

log = logging.getLogger("ultron.addressed")

# Commands and requests: someone asking a machine to do something.
_ASK = re.compile(
    r"(?i)(^|\b)(open|close|play|pause|stop|search|find|look up|tell me|show|set|turn|"
    r"remind|call|send|write|read|what|why|how|when|where|who|which|can you|could you|"
    r"please|again|repeat|more|continue|next)\b"
    r"|帮我|给我|告诉我|打开|关掉|关闭|播放|暂停|搜|查|再|继续|下一|为什么|怎么|什么|多少|哪|几|能不能|可以|请"
    r"|て(ください|くれ|ほしい)|して|開いて|閉じて|教えて|調べて|なに|何|なぜ|どう|どこ|いつ|もう一回"
    r"|(^|\b)(abre|cierra|pon|busca|dime|muestra|qué|que|por qué|cómo|cuándo|dónde|quién|puedes|otra vez|sigue)\b"  # noqa: E501
)
_YOU = re.compile(r"(?i)\b(you|your|tú|tu|usted|te)\b|你|您|あなた|君")
_QUESTION = re.compile(r"[?？¿]|[吗呢吧嘛][\W]*$|か[\W]*$")
# Talking to a person in the room: "Mom, ..." / "老婆，..."
_OTHER = re.compile(
    r"(?i)^\W*(mom|mum|dad|honey|babe|guys|妈|爸|老婆|老公|宝贝|亲爱的|お母さん|お父さん|ママ|パパ|mamá|papá|cariño)\W"
)


def _rules(text: str, context: list[str]) -> bool | None:
    """True / False when sure, None when it is unclear."""
    t = text.strip()
    if not t:
        return False
    if lang.YES_INTL.match(t) or lang.NO_INTL.match(t) or lang.STOP_INTL.match(t):
        return True  # answers to Ultron's questions ("好的", "no", "やめて")
    if re.match(r"(?i)^\W*(yes|yeah|yep|no|nope|ok|okay|sure|cancel)\b", t):
        return True
    if _OTHER.search(t):
        return False
    if _ASK.search(t) or _YOU.search(t) or _QUESTION.search(t):
        return True
    said = set().union(*(lang.words(c) for c in context)) if context else set()
    if said and set(lang.words(t)) & said:
        return True  # same topic as what Ultron just said
    return None


JUDGE = (
    "You judge one thing for a voice assistant named Ultron. The user just talked "
    "with Ultron; then the microphone heard the text below. Is it said TO Ultron (a "
    "question, request, or reply to it), or is it someone talking to another person, "
    "to themselves, or a TV/video in the room? Answer with one word: YES or NO."
)


def _ask_brain(text: str, context: list[str], api: str, timeout: float) -> bool | None:
    import httpx

    try:
        r = httpx.post(
            f"{api}/v1/ultron/addressed",
            json={"text": text[:1000], "context": [c[:300] for c in context[-4:]]},
            timeout=timeout,
        )
        r.raise_for_status()
        return r.json().get("for_ultron")
    except Exception as exc:
        log.info("Addressed check skipped (%s): counting it as for Ultron", exc)
        return None


def for_ultron(
    text: str, context: list[str], api: str = "", timeout: float = 2.5
) -> bool:
    """Should Ultron answer this follow-up (said without the wake word)?"""
    mode = os.environ.get("ULTRON_ADDRESSED", "auto").strip().lower()
    if mode in ("off", "0", "no"):
        return True
    sure = _rules(text, context)
    if sure is not None:
        return sure
    if mode == "rules" or not api:
        return True
    judged = _ask_brain(text, context, api, timeout)
    return True if judged is None else judged
