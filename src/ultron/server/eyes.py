"""Ultron's own eyes: the words drawn in a window and where they are, read on this PC.

For what Windows has no names for: cells of a sheet, a drawing, a game's menu. No
picture leaves the PC or is written to disk; the AI gets words and places, like button
names. Like eyes, it looks again only where something changed. Model: PP-OCR (Chinese,
Japanese, English, Spanish...) through RapidOCR, both Apache-2.0, about 240 MB while in
use and dropped after two idle minutes."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, NamedTuple

IDLE_S = 120
_LOCK = threading.RLock()
_SEEN: dict[int, tuple[Any, list["Word"], float]] = {}  # window -> picture, words, when
_ENGINE: list[Any] = []
_BLOCK = 16  # pixels; changes are looked for in squares of this size


class Word(NamedTuple):
    text: str
    x: int  # left, top, width, height in the picture
    y: int
    w: int
    h: int


def _engine() -> Any:
    if not _ENGINE:
        from rapidocr import RapidOCR

        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        params = {
            "Global.use_cls": False,  # text on a screen is never upside down
            "Global.log_level": "critical",
            "Det.limit_type": "max",  # as it is: small pieces aren't blown up
            "Det.limit_side_len": 4096,
            # half the cores: your own work and the voice go on
            "EngineConfig.onnxruntime.intra_op_num_threads": max(
                2, (os.cpu_count() or 4) // 2
            ),
        }
        _ENGINE.append(RapidOCR(params=params))
    return _ENGINE[0]


def _read(img: Any, box: tuple[int, int, int, int]) -> list[Word]:
    x0, y0, x1, y1 = box
    got = _engine()(img[y0:y1, x0:x1])
    out = []
    for text, b in zip(got.txts or (), got.boxes if got.boxes is not None else ()):
        left, top = b[:, 0].min(), b[:, 1].min()
        w, h = b[:, 0].max() - left, b[:, 1].max() - top
        if text.strip():
            place = (int(left) + x0, int(top) + y0, int(w), int(h))
            out.append(Word(text.strip(), *place))
    return out


def _changed(old: Any, new: Any) -> list[tuple[int, int, int, int]]:
    """Where two pictures of the same size differ, as boxes."""
    import cv2
    import numpy as np

    h, w = new.shape[:2]
    diff = cv2.absdiff(old, new).max(axis=2) > 24
    rows, cols = -(-h // _BLOCK), -(-w // _BLOCK)
    pad = np.zeros((rows * _BLOCK, cols * _BLOCK), bool)
    pad[:h, :w] = diff
    grid = pad.reshape(rows, _BLOCK, cols, _BLOCK).any(axis=(1, 3)).astype(np.uint8)
    grid = cv2.dilate(grid, np.ones((3, 7), np.uint8))  # neighbours on a line join
    _, _, stats, _ = cv2.connectedComponentsWithStats(grid)
    return [
        (x * _BLOCK, y * _BLOCK, min(w, (x + a) * _BLOCK), min(h, (y + b) * _BLOCK))
        for x, y, a, b, _ in stats[1:].tolist()
    ]


def _touch(word: Word, box: tuple[int, int, int, int]) -> bool:
    return (
        word.x < box[2]
        and box[0] < word.x + word.w
        and word.y < box[3]
        and box[1] < word.y + word.h
    )


def _whole(boxes: list[Any], words: list[Word], size: Any) -> list[Any]:
    """The boxes, grown until they cut no word and no longer overlap: a word read by
    half is wrong, one read in two boxes is there twice."""
    h, w = size
    todo, out = list(boxes), []
    while todo:
        box = todo.pop()
        for k in words:
            if _touch(k, box):
                box = _join(box, (k.x - 6, k.y - 6, k.x + k.w + 6, k.y + k.h + 6))
        box = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
        near = [
            b for b in out if _touch(Word("", *b[:2], b[2] - b[0], b[3] - b[1]), box)
        ]
        cut = [k for k in words if _touch(k, box) and _join(box, _box(k)) != box]
        if near or cut:
            for b in near:
                out.remove(b)
                box = _join(box, b)
            todo.append(box)
        else:
            out.append(box)
    return out


def _box(k: Word) -> tuple[int, int, int, int]:
    return k.x, k.y, k.x + k.w, k.y + k.h


def _join(a: Any, b: Any) -> tuple[int, int, int, int]:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _in_rows(words: list[Word]) -> list[Word]:
    """Reading order: words of about the same height are one row, left to right."""
    rows: list[list[Word]] = []
    for k in sorted(words, key=lambda k: k.y + k.h / 2):
        last = rows[-1][-1] if rows else None
        if last and abs(k.y + k.h / 2 - last.y - last.h / 2) < 0.5 * min(k.h, last.h):
            rows[-1].append(k)
        else:
            rows.append([k])
    return [k for row in rows for k in sorted(row, key=lambda k: k.x)]


def look(window: int, picture: Any) -> list[Word]:
    """The words in *picture* (a PIL image of that window), top to bottom."""
    import numpy as np

    img = np.asarray(picture.convert("RGB"))[:, :, ::-1]
    h, w = img.shape[:2]
    with _LOCK:
        old = _SEEN.get(window)
        boxes = [(0, 0, w, h)]
        words: list[Word] = []
        if old and old[0].shape == img.shape:
            part = _whole(_changed(old[0], img), old[1], (h, w))
            if sum((b[2] - b[0]) * (b[3] - b[1]) for b in part) < 0.6 * w * h:
                boxes = part
                words = [k for k in old[1] if not any(_touch(k, b) for b in part)]
        for b in boxes:
            words += [k for k in _read(img, b) if k not in words]
        words = _in_rows(words)
        _SEEN.clear()  # one window at a time: a picture is about 7 MB
        _SEEN[window] = (img, words, time.time())
        timer = threading.Timer(IDLE_S + 1, _rest)
        timer.daemon = True
        timer.start()
        return words


def _rest() -> None:
    """Close the eyes when nobody has looked for a while: picture and model go."""
    with _LOCK:
        if all(time.time() - when > IDLE_S for *_, when in _SEEN.values()):
            _SEEN.clear()
            _ENGINE.clear()
