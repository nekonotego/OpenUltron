"""Ultron's answer as text on the screen while its window is closed or covered: what it
heard you say, small, and what it is saying, below. Drawn with PIL like the info bar."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ultron.activity_bar import _font
from ultron.pilot_pill import KEY, SS, _mix

MAX_W, LINES = 640, 4  # logical width of the text; lines of an answer shown at once
PLACES = ("center", "bottom", "top", "off")


def joined(sentences: list[str]) -> str:
    """One text again: a space between sentences, none in Chinese and Japanese."""
    out = ""
    for x in sentences:
        out += (" " if out[-1:].isascii() and out else "") + x.strip()
    return out


def wrap(text: str, width: float, measure) -> list[str]:  # noqa: ANN001
    """Lines no wider than *width*. Between words; Chinese and Japanese anywhere, but
    no line starts with a comma or a closing mark."""
    lines, line = [], ""
    word = ""

    def put(piece: str) -> None:
        nonlocal line
        if line and measure(line + piece) > width:
            if piece[:1] in "，。、！？；：,.!?;:）」』”’…" and len(piece) == 1:
                line += piece  # hangs over a little instead
                return
            lines.append(line.rstrip())
            piece = piece.lstrip()
            line = ""
        while measure(piece) > width:  # one endless word, an address
            cut = next(
                i for i in range(len(piece), 0, -1) if measure(piece[:i]) <= width
            )
            lines.append(piece[:cut])
            piece = piece[cut:]
        line += piece

    for ch in " ".join(text.split()):
        if ch.isascii() and ch != " ":
            word += ch
            continue
        if word:
            put(word)
            word = ""
        put(ch)
    if word:
        put(word)
    return [*lines, line.rstrip()] if line.strip() else lines


def render(you: str, said: str, scale: float) -> Image.Image:
    """One caption, as wide as its text. *said* may still be empty: it is thinking."""
    s = SS * scale
    big, small = _font(round(20 * s)), _font(round(13 * s))
    top = wrap(you, MAX_W * s, small.getlength)[:2]
    # a long answer: its newest lines, as in subtitles
    main = wrap(said, MAX_W * s, big.getlength)[-LINES:] or ["…"]
    pad, gap, step, tiny = 20 * s, 8 * s, 30 * s, 19 * s
    text_w = max([small.getlength(x) for x in top] + [big.getlength(x) for x in main])
    w = round(text_w + 2 * pad)
    h = round(2 * pad * 0.8 + len(top) * tiny + (gap if top else 0) + len(main) * step)
    img = Image.new("RGB", (w, h), KEY)
    d = ImageDraw.Draw(img)
    edge = _mix((40, 44, 52), (255, 59, 46), 0.45)
    box = (s, s, w - 1 - s, h - 1 - s)
    d.rounded_rectangle(
        box, radius=16 * s, fill=(14, 16, 21), outline=edge, width=round(1.2 * s)
    )
    y = pad * 0.8
    for line in top:
        d.text(
            (w / 2, y + tiny / 2), line, font=small, fill=(150, 158, 172), anchor="mm"
        )
        y += tiny
    y += gap if top else 0
    for line in main:
        d.text((w / 2, y + step / 2), line, font=big, fill=(240, 243, 248), anchor="mm")
        y += step
    return img.resize((round(w / SS), round(h / SS)), Image.LANCZOS)
