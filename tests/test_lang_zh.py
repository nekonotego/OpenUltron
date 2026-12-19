"""Chinese/Japanese ears and mouth (ultron.lang): what counts as a yes, a stop,
a wake word, an echo and a sentence end."""

from ultron import lang
from ultron.server.ultron_brain import _NO, _YES, _bugbounty_enabled


def test_only_a_clear_chinese_yes_approves():
    for yes in (
        "好的",
        "是的。",
        "确认",
        "可以，先生",
        "发吧！",
        "好，奥创",
        "はい",
        "お願いします",
    ):
        assert _YES.match(yes), yes
    for not_yes in (
        "不好",
        "好像不对",
        "先别发",
        "好的，不过把主题改一下",
        "可以帮我看看是谁吗",
        "发给别人",
        "嗯",
        "确认一下内容再说",
    ):
        assert not _YES.match(not_yes), not_yes


def test_chinese_no_cancels():
    for no in ("不", "不要发", "取消", "算了", "别", "いいえ", "やめて"):
        assert _NO.match(no), no
    assert not _NO.match("好的")


def test_english_approvals_unchanged():
    assert _YES.match("yes please") and _YES.match("haan bhej do")
    assert not _YES.match("yes but change the subject")
    assert _NO.match("cancel") and _NO.match("nahi")


def test_bug_bounty_is_opt_in(monkeypatch):
    monkeypatch.delenv("ULTRON_ENABLE_BUGBOUNTY", raising=False)
    monkeypatch.delenv("ULTRON_DISABLE_BUGBOUNTY", raising=False)
    assert not _bugbounty_enabled()
    monkeypatch.setenv("ULTRON_ENABLE_BUGBOUNTY", "1")
    assert _bugbounty_enabled()
    monkeypatch.setenv("ULTRON_DISABLE_BUGBOUNTY", "1")
    assert not _bugbounty_enabled()


def test_language_detection():
    assert lang.is_chinese("打开计算器")
    assert lang.is_chinese("帮我打开 Chrome")
    assert not lang.is_chinese("open Chrome please")
    assert lang.is_japanese("電卓を開いて")
    assert not lang.is_chinese("電卓を開いて")


def test_sentences_split_without_spaces():
    m = lang.SENTENCE.match("好的，先生。计算器已经打开")
    assert m and m.group(1) == "好的，先生。"
    m = lang.SENTENCE.match("Done, sir. Next")
    assert m and m.group(1) == "Done, sir."
    assert not lang.SENTENCE.match("Version 3.5 is")  # no space after the dot


def test_stop_and_hallucinations():
    assert lang.STOP_CJK.match("停！") and lang.STOP_CJK.match("别说了")
    assert not lang.STOP_CJK.match("停止播放音乐")
    assert lang.HALLUCINATION_CJK.match("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目")
    assert lang.HALLUCINATION_CJK.match("字幕由Amara.org社区提供")
    assert not lang.HALLUCINATION_CJK.match("帮我订阅这个频道")


def test_echo_works_for_chinese():
    from ultron.ultron_desktop import is_barge_in, is_echo

    said = ["好的先生，今天东京晴天，最高气温十二度。"]
    assert is_echo("今天东京晴天", said)
    assert not is_echo("打开计算器", said)
    assert is_barge_in("等一下帮我打开浏览器", said)


def test_wake_word_in_chinese():
    from ultron.ultron_desktop import _WAKE_ANY, _WAKE_PREFIX

    assert _WAKE_ANY.search("奥创打开计算器")
    assert _WAKE_ANY.search("Ultron, open Chrome")
    assert _WAKE_PREFIX.sub("", "奥创，打开计算器") == "打开计算器"
    assert _WAKE_PREFIX.sub("", "Hey Ultron, open Chrome") == "open Chrome"
