"""A yes is for the very thing that was asked about. Found in review: after yes to the
second "Delete" the first was pressed, or "Delete all" when the page had changed."""

from types import SimpleNamespace as NS

import pytest

from tests.test_desktop_risky_keys import d

WIN = NS(Name="Notes", NativeWindowHandle=7, BoundingRectangle=NS(left=0, top=0))


def _el(name, kind, x, y):
    return d._El(name, kind, x, y, False, 40, 20)


def _rows(*names):
    out = []
    for i, name in enumerate(names):
        out += [_el(name, "ListItem", 50, 30 * i), _el("削除", "Button", 200, 30 * i)]
    return out


@pytest.fixture
def page(monkeypatch):
    now = {"els": _rows("買い物", "日記")}
    monkeypatch.setattr(d, "_snapshot", lambda w, **k: now["els"])
    return now


def test_the_second_delete_stays_the_second(page):
    second = page["els"][3]
    place = d._place(WIN, second)
    assert d._same_again(WIN, "削除", place) == second


@pytest.mark.parametrize(
    "after",
    [
        _rows("買い物"),  # only the other row's is left
        _rows("買い物", "写真"),  # another thing is in its place
        [_el("すべて削除", "Button", 200, 30)],
        [],
    ],
)
def test_another_one_is_never_pressed(page, after):
    place = d._place(WIN, page["els"][3])  # diary's
    page["els"] = after
    assert d._same_again(WIN, "削除", place) is None


def test_it_is_followed_when_the_rows_change_places(page):
    place = d._place(WIN, page["els"][3])
    page["els"] = _rows("日記", "買い物")
    assert d._same_again(WIN, "削除", place) == page["els"][1]


def test_one_of_a_kind_may_have_moved(page):
    page["els"] = [_el("送信", "Button", 300, 400)]
    place = d._place(WIN, page["els"][0])
    page["els"] = [_el("送信", "Button", 300, 460)]
    assert d._same_again(WIN, "送信", place).y == 460
