"""Ultron's languages: Chinese, Japanese and Spanish next to English.

Two switches (read on every call: the desktop app loads cloud-keys.env after import):
- ULTRON_LANG: "en" = upstream English-only behaviour; anything else (default "multi")
  = hear and answer in any of ULTRON_LANGS.
- ULTRON_LANGS: the languages you speak, first = the one Ultron uses when it can't
  tell (default "zh,en,ja,es"). Speech recognition only ever picks one of these, so
  a Chinese sentence can't come out as Korean or Cantonese.

Only the ears, the mouth and the words Ultron matches on change here. What Ultron
can do (tools, Pilot mode, approvals) is untouched: an approval still needs a clear,
whole-message yes, now in any of these languages.
"""

from __future__ import annotations

import os
import re

SUPPORTED = ("zh", "en", "ja", "es")


def setting() -> str:
    return os.environ.get("ULTRON_LANG", "multi").strip().lower() or "multi"


def multilingual() -> bool:
    return not setting().startswith("en")


def languages() -> list[str]:
    """The languages Ultron listens for, primary first."""
    if not multilingual():
        return ["en"]
    raw = os.environ.get("ULTRON_LANGS", "zh,en,ja,es")
    out = [c.strip().lower()[:2] for c in raw.split(",") if c.strip()]
    return [c for c in dict.fromkeys(out) if c in SUPPORTED] or ["zh", "en", "ja", "es"]


def primary() -> str:
    return languages()[0]


# -- telling languages apart ------------------------------------------------------

_HAN = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_KANA = "\u3040-\u309f\u30a0-\u30ff"
_CJK_CHARS = re.compile(f"[{_HAN}{_KANA}]")
_ES_MARKS = re.compile(r"[ñ¿¡áéíóúü]", re.I)
_ES_WORDS = set(
    "el la los las un una unos unas de del que y en por para con es son está están "
    "estoy muy pero como más ya también hay al lo le se su sus mi tu yo usted señor "
    "sí no qué cómo cuándo dónde hola gracias favor abre abrir pon busca dime".split()
)
_EN_WORDS = set(
    "the a an of to and in on for with is are was were it this that you your my i "
    "what how when where please open sir yes no can will do does have has be".split()
)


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


def is_spanish(text: str) -> bool:
    """Spanish letters/marks, or more Spanish than English function words."""
    if _CJK_CHARS.search(text):
        return False
    if _ES_MARKS.search(text):
        return True
    found = re.findall(r"[a-z]+", text.lower())
    es = sum(w in _ES_WORDS for w in found)
    en = sum(w in _EN_WORDS for w in found)
    return es >= 2 and es > en


def text_language(text: str, hint: str | None = None) -> str:
    """The language a sentence is written in: zh, ja, es or en. `hint` (the language
    the user last spoke) settles short Latin-script sentences like "Vale." """
    if is_japanese(text):
        return "ja"
    if is_chinese(text):
        return "zh"
    if is_spanish(text):
        return "es"
    found = re.findall(r"[a-z]+", text.lower())
    if hint == "es" and not sum(w in _EN_WORDS for w in found):
        return "es"
    return "en"


def has_cjk(text: str) -> bool:
    return bool(_CJK_CHARS.search(text))


def words(text: str) -> list[str]:
    """Tokens for echo checks: words of 3+ letters in any script (ñ, é...) or numbers,
    plus CJK character pairs (Chinese has no spaces, so two characters stand in for
    a word)."""
    out = [
        w
        for w in re.findall(r"[^\W\d_]{3,}|\d+", text.lower())
        if not _CJK_CHARS.search(w)
    ]
    for run in re.findall(f"[{_HAN}{_KANA}]+", text):
        out += [run[i : i + 2] for i in range(len(run) - 1)] or [run]
    return out


def pick_language(probs: list[tuple[str, float]], allowed: list[str] | None = None):
    """Whisper's language guesses -> (best allowed language, its share among allowed).
    A Chinese sentence guessed as Cantonese or Korean still lands on zh."""
    allowed = allowed or languages()
    scores = dict.fromkeys(allowed, 0.0)
    for code, p in probs:
        code = {"yue": "zh"}.get(code, code)
        if code in scores:
            scores[code] += p
    total = sum(scores.values())
    best = max(allowed, key=lambda c: scores[c])
    return best, (scores[best] / total if total else 0.0)


# -- sentence ends (so Ultron starts speaking before the whole reply is in) ---------

# Latin and Devanagari ends need a following space ("3.5" isn't a sentence end);
# CJK full-width ends don't, because no space follows them.
SENTENCE = re.compile(r"^([\s\S]*?(?:[.!?…।](?=\s)|[。！？；]))\s*")


# -- wake word ---------------------------------------------------------------------

# How Whisper writes "Ultron" in Chinese ("奥创" is the Marvel name) and Japanese.
WAKE_ZH = r"(奥创|奧創|澳创|傲创|奥川|奥窗|ウルトロン|ウルトラン)"


# -- approvals: only a clear, whole-message yes runs a held action -----------------

_ZH_YES = (
    r"(是|是的|好|好的|好吧|可以|行|对|确认|确定|没问题"
    r"|发|发吧|发送|发出去|执行|做吧|去吧|就这样)"
)
_JA_YES = (
    r"(はい|うん|ええ|お願い(します)?|送って(ください)?"
    r"|どうぞ|オッケー|いいよ)"  # not 大丈夫: it often means "no thanks"
)
_ES_YES = (
    r"(s[ií]|s[ií],? s[ií]|claro|vale|de acuerdo|adelante|hazlo|h[aá]galo|confirmo"
    r"|confirmado|env[ií]alo|m[aá]ndalo|dale|perfecto|correcto)"
)
_TAIL = r"(?:奥创|先生|ultron|señor|por favor)"
YES_INTL = re.compile(
    rf"^\s*¡?(?:{_ZH_YES}|{_JA_YES}|{_ES_YES})[\s。！，、,.!～~]*"
    rf"((?:{_TAIL})[\s。！，、,.!]*){{0,2}}$",
    re.I,
)
NO_INTL = re.compile(
    r"^\s*¡?(不|别|取消|算了|停|不要|不用|不行|等等|等一下"
    r"|いいえ|いや|やめて|キャンセル|待って"
    r"|no\b|cancela|cancelar|para\b|detente|espera|mejor no|ni hablar|nada)",
    re.I,
)
# Kept for code that imported the first (Chinese/Japanese-only) names.
YES_CJK, NO_CJK = YES_INTL, NO_INTL

# "Stop talking" while Ultron speaks.
STOP_INTL = re.compile(
    r"^\W*(停|停下|停一下|别说了|闭嘴|安静|够了|好了好了|取消|ストップ|止めて|静かに"
    r"|para|basta|c[aá]llate|silencio|detente|ya est[aá])\W*$",
    re.I,
)
STOP_CJK = STOP_INTL

# What Whisper invents from silence (it learned on subtitled video).
HALLUCINATION_INTL = re.compile(
    r"^\W*(请不吝点赞|請不吝點贊|字幕由|字幕志愿者|字幕志願者|谢谢观看|謝謝觀看"
    r"|感谢观看|感謝觀看|订阅我的频道|明镜与点点|ご視聴ありがとう|チャンネル登録"
    r"|subt[ií]tulos (realizados )?por|gracias por ver|suscr[ií]bete|amara\.org)",
    re.I,
)
HALLUCINATION_CJK = HALLUCINATION_INTL


# -- what Ultron says in each language ---------------------------------------------

_ACK = {
    "zh": "我在，先生。",
    "ja": "はい、何でしょう。",
    "es": "¿Sí, señor?",
    "en": "Yes, sir?",
}
_NOT_HEARD = {
    "zh": "抱歉先生，我没听清，请再说一遍。",
    "ja": "すみません、聞き取れませんでした。もう一度お願いします。",
    "es": "Perdón, señor, no le entendí bien. ¿Puede repetirlo?",
    "en": "Sorry sir, I didn't catch that. Please say it again.",
}
# Whisper's initial prompt: punctuated, in the right script, with names it mishears.
_HINT = {
    "zh": "奥创，打开浏览器。帮我看一下今天的日程。Telegram、Gmail、YouTube。",
    "ja": "ウルトロン、ブラウザを開いて。今日の予定を教えて。Gmail、YouTube。",
    "es": "Ultrón, abre el navegador. ¿Qué tengo hoy en el calendario? Gmail, YouTube.",
    "en": "Ultron, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, "
    "reminder, YouTube, Chrome.",
}


def ack(code: str | None = None) -> str:
    """What Ultron says when it heard its name and nothing after it."""
    if not multilingual():
        return _ACK["en"]
    return _ACK.get(code or primary(), _ACK["en"])


def not_heard(code: str | None = None) -> str:
    return _NOT_HEARD.get(code or primary(), _NOT_HEARD["en"])


def stt_hint(code: str | None = None) -> str:
    return _HINT.get(code or primary(), _HINT["en"])


def reply_rule() -> str:
    """The brain's language rule."""
    if not multilingual():
        return ""
    return (
        " Reply in the language the user spoke: Chinese gets Simplified Chinese"
        " (call the user 先生), Japanese gets Japanese, Spanish gets Spanish"
        " (call the user señor), English gets English. Don't mix scripts in one"
        " sentence."
    )


# -- the tray menu, in your primary language ---------------------------------------

_MENU = {
    "zh": {
        "Open Ultron": "打开 Ultron",
        "Floating widget": "悬浮球",
        'Listening ("Ultron")': "监听中（喊 Ultron / 奥创）",
        "Private voice (offline, robotic)": "私密语音（离线、机器音）",
        "Microphone": "麦克风",
        "Start with Windows": "开机启动",
        "Pilot mode (I drive the PC)": "Pilot 模式（由我操作电脑）",
        "Quit Ultron": "退出 Ultron",
        "Dictation (Ctrl+Alt+Space)": "语音输入（Ctrl+Alt+空格 或 D）",
        "Voice samples": "录音样本",
        "Save voice samples": "保存录音样本",
        "Re-check voice samples": "用样本重新检查",
    },
    "ja": {
        "Open Ultron": "Ultron を開く",
        "Floating widget": "フローティングボタン",
        'Listening ("Ultron")': "待ち受け中（ウルトロン）",
        "Private voice (offline, robotic)": "プライベート音声（オフライン・機械的）",
        "Microphone": "マイク",
        "Start with Windows": "Windows と同時に起動",
        "Pilot mode (I drive the PC)": "パイロットモード（PC を操作）",
        "Quit Ultron": "Ultron を終了",
        "Dictation (Ctrl+Alt+Space)": "音声入力（Ctrl+Alt+Space / D）",
        "Voice samples": "録音サンプル",
        "Save voice samples": "録音サンプルを保存",
        "Re-check voice samples": "サンプルで再チェック",
    },
    "es": {
        "Open Ultron": "Abrir Ultron",
        "Floating widget": "Botón flotante",
        'Listening ("Ultron")': "Escuchando («Ultrón»)",
        "Private voice (offline, robotic)": "Voz privada (sin conexión, robótica)",
        "Microphone": "Micrófono",
        "Start with Windows": "Iniciar con Windows",
        "Pilot mode (I drive the PC)": "Modo piloto (yo manejo el PC)",
        "Quit Ultron": "Salir de Ultron",
        "Dictation (Ctrl+Alt+Space)": "Dictado (Ctrl+Alt+Espacio o D)",
        "Voice samples": "Muestras de voz",
        "Save voice samples": "Guardar muestras de voz",
        "Re-check voice samples": "Revisar con las muestras",
    },
}


def menu(text: str) -> str:
    """A tray menu label in your primary language (English if not translated)."""
    if not multilingual():
        return text
    return _MENU.get(primary(), {}).get(text, text)


# What counts as "the user asked for this" in their own words, for the tools that
# only act when asked (assistant_tools._asked). The upstream patterns are English
# and Hindi only. Found live: "10分钟的Timer" was refused as "not asked for".
INTENT_EXTRA = {
    "remind": (
        r"提醒|叫我|闹钟|鬧鐘|计时|計時|定时|倒计时|倒數|分钟后|分鐘後|小时后|小時後|(?<![a-z])timer(?![a-z])|"
        r"タイマー|リマインド|知らせて|起こして|アラーム|分後|時間後|"
        r"temporizador|recu[eé]rdame|av[ií]same|alarma|despi[eé]rtame"
    ),
    "remember": (
        r"记住|記住|记下|記下|别忘了|別忘了|覚えて|おぼえて|メモして|忘れないで|"
        r"(?<![a-z])recuerda(?![a-z])|ap[uú]ntalo|no olvides|guarda (esto|eso)"
    ),
    "forget": r"忘掉|忘记|忘記|删除|刪除|删掉|刪掉|忘れて|削除|消して|(?<![a-z])olvida(?![a-z])|(?<![a-z])borra(?![a-z])|(?<![a-z])elimina(?![a-z])",  # noqa: E501
    "screen": (
        r"屏幕|螢幕|画面|窗口|視窗|看看这|看看這|这是什么|這是什麼|"
        r"スクリーン|これは何|見て|(?<![a-z])pantalla(?![a-z])|(?<![a-z])ventana(?![a-z])|qu[eé] es esto|mira esto"  # noqa: E501
    ),
    "clipboard": r"剪贴板|剪貼簿|复制|複製|粘贴|貼上|クリップボード|コピー|貼り付け|portapapeles|(?<![a-z])copia(?![a-z])|(?<![a-z])pega(?![a-z])",  # noqa: E501
}
