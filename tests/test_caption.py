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
def test_it_never_grows_over_the_screen(said):
    img = c.render("帮我查一下" * 40, said, 1.0)
    assert img.width <= c.MAX_W + 60 and img.height <= 260
    assert img.getpixel((0, 0)) == c.KEY  # the corner stays see-through
