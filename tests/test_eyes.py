"""Why: Ultron must see what Windows has no names for without sending or storing
pictures, and look again only where something changed, or every step costs seconds."""

import pytest

pytest.importorskip("rapidocr")
Image = pytest.importorskip("PIL.Image")

import numpy as np  # noqa: E402

from ultron.server import eyes  # noqa: E402


class Reader:
    """Stands in for the model: "reads" every coloured block as its colour."""

    def __init__(self):
        self.pixels = []

    def __call__(self, img):
        from types import SimpleNamespace as NS

        self.pixels.append(img.shape[0] * img.shape[1])
        txts, boxes = [], []
        for c in sorted({int(v) for v in np.unique(img[:, :, 0])} - {255}):
            ys, xs = np.where(img[:, :, 0] == c)
            a, b, c0, r = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            txts.append(f"w{c}")
            boxes.append([[c0, a], [r, a], [r, b], [c0, b]])
        return NS(txts=txts, boxes=np.array(boxes) if boxes else None)


@pytest.fixture
def reader(monkeypatch):
    r = Reader()
    monkeypatch.setattr(eyes, "_engine", lambda: r)
    eyes._SEEN.clear()
    yield r
    eyes._SEEN.clear()


def screen(*blocks):
    img = np.full((600, 1000, 3), 255, np.uint8)
    for colour, x, y, w, h in blocks:
        img[y : y + h, x : x + w] = colour
    return Image.fromarray(img)


A, B = (10, 40, 40, 120, 20), (60, 700, 500, 100, 20)


def test_it_looks_again_only_where_something_changed(reader):
    assert [w.text for w in eyes.look(1, screen(A, B))] == ["w10", "w60"]
    eyes.look(1, screen(A, B))
    assert len(reader.pixels) == 1  # nothing changed: nothing read
    words = eyes.look(1, screen(A, (90, 700, 500, 140, 20)))
    assert [(w.text, w.x, w.w) for w in words] == [("w10", 40, 120), ("w90", 700, 140)]
    assert reader.pixels[1] < 0.05 * reader.pixels[0]


def test_a_table_reads_row_by_row():
    w = [eyes.Word("760", 200, 39, 30, 14), eyes.Word("food", 20, 42, 40, 14)]
    w += [eyes.Word("item", 20, 20, 40, 14), eyes.Word("price", 200, 21, 40, 14)]
    assert [k.text for k in eyes._in_rows(w)] == ["item", "price", "food", "760"]


def test_a_word_that_went_away_is_gone(reader):
    eyes.look(1, screen(A, B))
    assert [w.text for w in eyes.look(1, screen(A))] == ["w10"]


def test_another_window_or_size_is_read_anew(reader):
    eyes.look(1, screen(A))
    assert [w.text for w in eyes.look(2, screen(B))] == ["w60"]
    small = screen(A).crop((0, 0, 500, 300))
    assert [w.text for w in eyes.look(2, small)] == ["w10"]
    assert len(eyes._SEEN) == 1  # one picture in memory, not a collection


def test_picture_and_model_go_after_a_while(reader, monkeypatch):
    eyes.look(1, screen(A))
    eyes._ENGINE.append("model")
    eyes._rest()
    assert eyes._SEEN and eyes._ENGINE  # just used
    now = eyes.time.time()
    monkeypatch.setattr(eyes.time, "time", lambda: now + eyes.IDLE_S + 1)
    eyes._rest()
    assert not eyes._SEEN and not eyes._ENGINE


def test_it_never_writes_a_file():
    from pathlib import Path

    code = Path(eyes.__file__).read_text(encoding="utf-8")
    assert ".save(" not in code and "imwrite" not in code and "open(" not in code


def test_a_word_half_inside_what_is_read_again_stays_whole(reader):
    # A changes and reaches B; C only touches B. Cutting C would lose half its text.
    a, b, c = (10, 40, 40, 120, 20), (60, 150, 48, 300, 40), (90, 440, 80, 200, 20)
    eyes.look(1, screen(a, b, c))
    words = eyes.look(1, screen((160, 40, 40, 120, 20), b, c))
    fresh = {(w.text, w.x, w.y, w.w, w.h) for w in words}
    eyes._SEEN.clear()
    whole = eyes.look(1, screen((160, 40, 40, 120, 20), b, c))
    assert fresh == {(w.text, w.x, w.y, w.w, w.h) for w in whole}
    assert len(words) == 3  # and none of them twice
