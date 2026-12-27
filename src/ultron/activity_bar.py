"""The info bar beside Ultron's orb, drawn with PIL like Pilot's pill: a dark glass
capsule with a turning ring, what it is doing, the step and the time."""

from __future__ import annotations

import functools
import math

from PIL import Image, ImageDraw, ImageFont

from ultron.pilot_pill import ACCENT, KEY, SS, _mix

H, MAX_W = 34, 380  # logical size; scaled by the screen's size factor
_MOOD = {"working": "busy", "done": "done", "waiting": "halt", "stopped": "halt"}
# Fonts with Chinese and Japanese (Windows, then Linux for tests).
_FONTS = ("msyh.ttc", "YuGothM.ttc", "NotoSansCJK-Regular.ttc", "segoeui.ttf")


@functools.cache
def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in _FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _fit(text: str, font: ImageFont.FreeTypeFont, width: float) -> str:
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def render(
    state: str, text: str, step: int, secs: float, tick: int, scale: float
) -> Image.Image:
    """One frame, as wide as its text. *tick* counts frames and turns the ring."""
    s = SS * scale
    h, acc, working = round(H * s), ACCENT[_MOOD[state]], state == "working"
    font, small = _font(round(13 * s)), _font(round(11 * s))
    side = f"{step} · {secs:.0f}s" if step else ""
    side_w = small.getlength(side) + 12 * s if side else 0
    room = MAX_W * s - 34 * s - side_w - 16 * s
    text = _fit(text, font, room)
    w = round(34 * s + font.getlength(text) + side_w + 16 * s)

    img = Image.new("RGB", (w, h), KEY)
    d = ImageDraw.Draw(img)
    r = h // 2
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=(14, 16, 21))
    d.rounded_rectangle(
        (s * 0.5, s * 0.5, w - s * 1.5, h - s * 1.5),
        radius=r,
        outline=_mix((40, 44, 52), acc, 0.8),
        width=round(s * 1.2),
    )
    cx, cy, ring = 18 * s, h / 2, 6.5 * s
    if working:
        spin = (tick * 14) % 360
        d.arc(
            (cx - ring, cy - ring, cx + ring, cy + ring),
            spin,
            spin + 270,
            fill=acc,
            width=round(s * 1.8),
        )
    else:
        beat = 0.6 + 0.12 * math.sin(tick * 0.3) if state == "waiting" else 0.6
        dot = ring * beat
        d.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=acc)
    d.text((34 * s, cy), text, font=font, fill=(236, 239, 244), anchor="lm")
    if side:
        d.text((w - 16 * s, cy), side, font=small, fill=(139, 147, 161), anchor="rm")
    return img.resize((round(w / SS), round(h / SS)), Image.LANCZOS)
