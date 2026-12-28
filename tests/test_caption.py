"""Why: with the window closed you hear Ultron but can't check what it understood. The
caption must show both, readable in every language, and never grow over the screen."""

import pytest

pytest.importorskip("PIL")

from ultron import caption as c  # noqa: E402


def test_lines_break_where_a_reader_would():
    wide = lambda t: sum(1 if x.isascii() else 2 for x in t)  # noqa: E731
    assert c.wrap("one two three", 7, wide) == ["one two", "three"]
    assert c.wrap("今天天气很好", 8, wide) == ["今天天气", "很好"]
    assert c.wrap("今天天气，很好", 8, wide) == ["今天天气，", "很好"]  # no comma first
    assert c.wrap("x" * 20, 8, wide) == ["x" * 8, "x" * 8, "x" * 4]
    assert c.wrap("  ", 8, wide) == []


def test_sentences_join_as_written():
    assert c.joined(["Hello, sir.", "All done."]) == "Hello, sir. All done."
    assert c.joined(["好的。", "做完了。"]) == "好的。做完了。"


@pytest.mark.parametrize("said", ["", "好的。", "word " * 400, "很长" * 400])
@pytest.mark.parametrize("light", [False, True])
def test_only_words_and_never_much_of_the_screen(said, light):
    img = c.render("帮我查一下" * 40, said, 1.0, right=True, light=light)
    assert img.width <= c.MAX_W + 40 and img.height <= 100
    seen = [img.getpixel((x, y)) for x in range(img.width) for y in range(img.height)]
    clear = sum(p == c.KEY for p in seen) / len(seen)
    assert clear > 0.3  # no box: what is behind stays visible between the words
    ink = max(seen, key=sum) if not light else min(seen, key=sum)
    assert sum(ink) > 700 or light  # white on dark; on something bright, black
    assert not light or sum(p != c.KEY and sum(p) < 200 for p in seen) > 20


def test_the_answer_replaces_what_you_said():
    asked, answered = c.render("你好", "", 1.0), c.render("你好", "在。", 1.0)
    assert asked.tobytes() != answered.tobytes()
    assert answered.tobytes() == c.render("别的", "在。", 1.0).tobytes()


def test_the_buttons_are_where_they_are_drawn():
    from ultron import orb_buttons as o

    for scale in (1.0, 1.25, 2.0):
        size = round(96 * scale)
        on, off = (o.render(size, scale, x) for x in (True, False))
        y = o.H * scale / 2
        spots = {o.hit(x, y, size, scale): x for x in range(size)}
        assert set(spots) == {"", "mic", "type"}
        reds = [
            x
            for x in range(size)
            for r, g, _ in [off.getpixel((x, round(y)))]
            if r > 100 and g < 60
        ]
        assert reds and all(o.hit(x, y, size, scale) == "mic" for x in reds)
        assert on.tobytes() != off.tobytes()
        assert o.hit(size / 2, -20 * scale, size, scale) == ""  # the orb itself
