"""What an AI reads of the screen: words, not codes."""

from types import SimpleNamespace

from ultron.server import ultron_brain as b


def test_a_page_is_given_in_its_own_script(monkeypatch):
    page = {"window": "视频", "elements": ["#1 Hyperlink 小猫看雪"]}
    mod = SimpleNamespace(NAMES={"desktop_elements"}, run=lambda *a: {"page": page})
    monkeypatch.setattr(b, "_modules", lambda: (mod,))
    read = b._run_tool("t", "desktop_elements", {})
    assert "#1 Hyperlink 小猫看雪" in read and "\\u" not in read


def test_an_item_is_found_by_the_name_you_said():
    assert b._names_it("历史", "打开历史记录")
    assert b._names_it("Reels", "click on Reels")
    assert not b._names_it("Reel", "click on Reels")
