"""The two small buttons under the orb: microphone on/off, and type instead."""

from __future__ import annotations

from PIL import Image, ImageDraw

from ultron.pilot_pill import KEY, SS

R, GAP = 13, 8  # logical radius of a button, and the space between the two
H = 2 * R + 4


def hit(x: float, y: float, width: float, scale: float) -> str:
    """Which button is at this point of the row: "mic", "type" or ""."""
    for name, cx in _centres(width, scale):
        if (x - cx) ** 2 + (y - H * scale / 2) ** 2 <= ((R + 3) * scale) ** 2:
            return name
    return ""


def _centres(width: float, scale: float):  # noqa: ANN202
    off = (R + GAP / 2) * scale
    return ("mic", width / 2 - off), ("type", width / 2 + off)


def render(width: int, scale: float, listening: bool) -> Image.Image:
    """The row, as wide as the orb. A closed microphone is red and struck through."""
    s = SS * scale
    img = Image.new("RGB", (width * SS, round(H * s)), KEY)
    d = ImageDraw.Draw(img)
    (_, mx), (_, tx) = _centres(width * SS, s)
    cy, line = H * s / 2, round(1.5 * s)
    ink = (226, 230, 238)
    for cx, on in ((mx, listening), (tx, True)):
        d.ellipse(
            (cx - R * s, cy - R * s, cx + R * s, cy + R * s),
            fill=(24, 27, 34) if on else (150, 24, 20),
            outline=(74, 80, 92) if on else (255, 92, 80),
            width=round(s),
        )

    def at(cx: float, *box: float) -> tuple[float, ...]:
        return tuple((cx if i % 2 == 0 else cy) + v * s for i, v in enumerate(box))

    d.rounded_rectangle(at(mx, -2.4, -6.5, 2.4, 1.5), radius=2.4 * s, fill=ink)
    d.arc(at(mx, -4.8, -4, 4.8, 4.2), 0, 180, fill=ink, width=line)
    d.line(at(mx, 0, 4.2, 0, 6.8), fill=ink, width=line)
    if not listening:
        d.line(at(mx, -6.5, -6.5, 6.5, 6.5), fill=ink, width=round(1.8 * s))
    d.rounded_rectangle(
        at(tx, -7, -4.8, 7, 4.8), radius=1.6 * s, outline=ink, width=line
    )
    for kx in (-3.8, 0, 3.8):
        d.rectangle(at(tx, kx - 0.7, -2.1, kx + 0.7, -0.7), fill=ink)
    d.line(at(tx, -3.4, 2, 3.4, 2), fill=ink, width=line)
    return img.resize((width, round(H * scale)), Image.LANCZOS)


def ring(size: int, level: float) -> Image.Image:
    """Around the orb while you talk: the louder (0 to 1), the thicker and brighter."""
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    width = round(size * SS * (0.015 + 0.03 * level))
    colour = (255, round(90 + 110 * level), round(60 + 60 * level), 255)
    end = size * SS - SS
    ImageDraw.Draw(img).ellipse((SS, SS, end, end), outline=colour, width=width)
    img = img.resize((size, size), Image.LANCZOS)
    img.putalpha(img.getchannel("A").point(lambda v: 255 * (v > 127)))
    return img
