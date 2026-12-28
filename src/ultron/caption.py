"""Ultron's answer as text on the screen while its window is closed or covered. Drawn
with PIL like the info bar."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ultron.activity_bar import _font
from ultron.pilot_pill import KEY, SS

MAX_W, LINES = 420, 3  # logical width of the text; lines of an answer shown at once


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


def render(
    you: str, said: str, scale: float, right: bool = False, light: bool = False
) -> Image.Image:
    """Only words, like subtitles: no box. White on something dark, black on something
    *light*, with a thin edge of the other colour for what is neither.
    What it heard you say stands there until the answer comes, then the answer."""
    s = SS * scale
    font = _font(round((17 if said else 14) * s))
    # a long answer: its newest lines
    lines = wrap(said or you, MAX_W * s, font.getlength)[-LINES:] or ["…"]
    pad, step = 4 * s, (25 if said else 21) * s
    w = round(max(font.getlength(x) for x in lines) + 2 * pad)
    ink, edge = (245, 247, 250), (20, 21, 26)
    if light:
        ink, edge = edge, ink
    words = Image.new("RGB", (w, round(len(lines) * step + 2 * pad)), edge)
    around = Image.new("L", words.size)
    d, m = ImageDraw.Draw(words), ImageDraw.Draw(around)
    for i, line in enumerate(lines):
        at = (w - pad if right else w / 2, pad + (i + 0.5) * step)
        anchor = "rm" if right else "mm"
        d.text(at, line, font=font, fill=ink, anchor=anchor)
        m.text(at, line, 255, font=font, anchor=anchor, stroke_width=round(1.5 * s))
    size = round(w / SS), round(words.height / SS)
    # See-through is all or nothing: a half-blended rim would be a dark, ragged line.
    around = around.resize(size, Image.LANCZOS).point(lambda v: 255 * (v > 127))
    img = Image.new("RGB", size, KEY)
    img.paste(words.resize(size, Image.LANCZOS), mask=around)
    return img
