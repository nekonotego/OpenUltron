"""Ultron's languages: Chinese (and Japanese) next to English.

One switch, ULTRON_LANG:
- "zh" (this fork's default): Ultron hears any language (multilingual Whisper,
  language auto-detected per sentence) and answers in the language you used.
  Chinese and Japanese replies get a Chinese / Japanese voice.
- "en": upstream behaviour (English-only Whisper models, English acknowledgements).

Only the ears, the mouth and the words Ultron matches on change here. What Ultron
can do (tools, Pilot mode, approvals) is untouched: an approval still needs a clear
yes, now also a Chinese or Japanese one.
"""

from __future__ import annotations

import os
import re


def setting() -> str:
    """Read every call: the desktop app loads cloud-keys.env after import."""
    return os.environ.get("ULTRON_LANG", "zh").strip().lower() or "zh"


def multilingual() -> bool:
    return not setting().startswith("en")


# -- telling languages apart -----------------------------------------------------

_HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_KANA = "\u3040-\u309f\u30a0-\u30ff"
_CJK_CHARS = re.compile(f"[{_HAN}{_KANA}]")


def is_japanese(text: str) -> bool:
    """Any kana: Chinese never uses it, Japanese nearly always does."""
    return bool(re.search(f"[{_KANA}]", text))


def is_chinese(text: str) -> bool:
    """Mostly Han characters and no kana."""
    if is_japanese(text):
        return False
    han = len(re.findall(f"[{_HAN}]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return han > 0 and han * 2 >= latin  # one Han char ~ one word ~ several letters


def has_cjk(text: str) -> bool:
    return bool(_CJK_CHARS.search(text))


def words(text: str) -> list[str]:
    """Tokens for echo checks: Latin words of 3+ letters, plus CJK character pairs
    (Chinese has no spaces, so two characters stand in for a word)."""
    out = [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2]
    for run in re.findall(f"[{_HAN}{_KANA}]+", text):
        out += [run[i : i + 2] for i in range(len(run) - 1)] or [run]
    return out


# -- sentence ends (so Ultron starts speaking before the whole reply is in) ----------

# Latin and Devanagari ends need a following space ("3.5" isn't a sentence end);
# CJK full-width ends don't, because no space follows them.
SENTENCE = re.compile(r"^([\s\S]*?(?:[.!?…।](?=\s)|[。！？；]))\s*")


# -- wake word ----------------------------------------------------------------------

# How Whisper writes "Ultron" in Chinese ("奥创" is the Marvel name).
WAKE_ZH = r"(奥创|奧創|澳创|奥川|奥窗)"


# -- approvals: only a clear yes runs a held action --------------------------------

# Whole-message matches only, so "不好" / "好像不对" / "先别发" never count as yes.
_ZH_YES = (
    r"(是|是的|好|好的|好吧|可以|行|对|确认|确定|没问题"
    r"|发|发吧|发送|发出去|执行|做吧|去吧|就这样)"
)
_JA_YES = (
    r"(はい|うん|ええ|お願い(します)?|送って(ください)?|どうぞ|オッケー|いいよ|大丈夫)"
)
YES_CJK = re.compile(
    rf"^\s*(?:{_ZH_YES}|{_JA_YES})[\s。！，、,.!～~]*((?:{WAKE_ZH}|先生|ultron)[\s。！，、,.!]*)?$",
    re.I,
)
NO_CJK = re.compile(
    r"^\s*(不|别|取消|算了|停|不要|不用|不行|等等|等一下|いいえ|いや|やめて|キャンセル|待って)"
)

# "Stop talking" while Ultron speaks.
STOP_CJK = re.compile(
    r"^\W*(停|停下|停一下|别说了|闭嘴|安静|够了|好了好了|取消|ストップ|止めて|静かに)\W*$"
)

# What Whisper invents from silence in Chinese and Japanese (it learned subtitles).
HALLUCINATION_CJK = re.compile(
    r"^\W*(请不吝点赞|請不吝點贊|字幕由|字幕志愿者|字幕志願者|谢谢观看|謝謝觀看|感谢观看|感謝觀看"
    r"|订阅我的频道|明镜与点点|ご視聴ありがとう|チャンネル登録)"
)


def ack() -> str:
    """What Ultron says when it heard its name and nothing after it."""
    return "我在，先生。" if multilingual() else "Yes, sir?"


def stt_hint() -> str:
    """Whisper's initial prompt. Simplified Chinese with punctuation nudges it to
    write simplified characters and put in full stops (it often leaves both out)."""
    return (
        "奥创，打开浏览器。帮我看一下今天的日程。Ultron, open Chrome. "
        "Telegram, Gmail, calendar, reminder, YouTube."
    )


def reply_rule() -> str:
    """The brain's language rule."""
    if not multilingual():
        return ""
    return (
        " Reply in the language the user spoke: Chinese gets Simplified Chinese"
        " (call the user 先生), Japanese gets Japanese, English gets English."
        " Don't mix scripts in one sentence."
    )
