# ruff: noqa: E501  (word tables in four languages: long lines read better whole)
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
from datetime import datetime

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


# The opening clause of a reply, up to a comma: spoken at once instead of waiting for
# the whole first sentence. Long enough not to be a lone "Sir," or "先生，".
_OPENING = re.compile(r"^([\s\S]{6,}?[，、：；]|[\s\S]{20,}?[,;:](?=\s))\s*")


def opening(text: str) -> re.Match[str] | None:
    return _OPENING.match(text)


# -- is the sentence finished? (how long to wait before answering) -----------------

# Words nobody stops on: hearing one last means you are still thinking.
_TRAILING = {
    "zh": r"(然后|还有|就是|就是说|那个|这个|一个|的话|因为|所以|如果|但是|而且|或者"
    r"|和|跟|把|帮我|给我|我想|我要|呃|嗯)",
    "ja": r"(えっと|ええと|あの|その|それで|それから|あと|とか|けど|ので|が|を|に|と"
    r"|(?<!こんにち)(?<!こんばん)は)",
    "en": r"\b(and|or|but|because|then|the|an?|to|of|for|with|my|your|if|when|is|are"
    r"|i|um|uh)",
    "es": r"\b(y|o|pero|porque|que|de|del|el|los|las|una?|para|con|en|mi|tu|si|cuando"
    r"|es|eh|entonces|al|a|por)",
}
_CUT_OFF = re.compile(r"([,，、…—-]|\.\.\.)\s*$")


def unfinished(text: str, code: str) -> bool:
    """True when a sentence was probably cut mid-thought ("帮我设计一个", "and then")."""
    text = text.strip()
    if not text or _CUT_OFF.search(text):
        return True
    if re.search(r"[?？]\s*$", text):
        return False
    bare = re.sub(r"[\W_]+$", "", text)
    tail = _TRAILING.get(code)
    return not bare or bool(tail and re.search(tail + "$", bare, re.I))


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
# Also cuts it short, but is an answer as well (see NO_INTL): what follows decides.
HOLD_INTL = re.compile(
    r"^\W*(等等|等一下|别|不要|算了|(ちょっと)?(待って|やめて)|espera|no|nada)\W*$",
    re.I,
)

# What Whisper invents from silence (it learned on subtitled video).
HALLUCINATION_INTL = re.compile(
    r"^\W*(请不吝点赞|請不吝點贊|字幕由|字幕志愿者|字幕志願者|谢谢观看|謝謝觀看"
    r"|感谢观看|感謝觀看|订阅我的频道|明镜与点点|ご視聴ありがとう|チャンネル登録"
    r"|subt[ií]tulos (realizados )?por|gracias por ver|suscr[ií]bete|amara\.org)",
    re.I,
)
HALLUCINATION_CJK = HALLUCINATION_INTL
# A cough, a laugh, humming: nothing was said. Found live: "Ahem." got an answer in the
# middle of a job. Not 嗯, うん or "uh-huh": those can be a yes.
NOISE = re.compile(
    r"^(?!\W*u+h+\W*huh)\W*((ahem|a+h+|e+h+|u+h+|u+m+|h+m+|o+h*|ooh|huh|ha|heh?|ho|咳|啊|呃|额|哦|噢|喔|唔|哈|"
    r"ええと|えっと|えー|あー|うーん|ふむ|eh)\W*)+$"
    r"|^\W*(?P<w>bye|bum|do|da|la|na|boom)(\W+(?P=w)){3,}\W*$",
    re.I,
)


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
    "zh": "奥创，打开浏览器。帮我看一下今天的日程。Claude、ChatGPT、Google、Gmail、YouTube。",
    "ja": "ウルトロン、ブラウザを開いて。今日の予定を教えて。Claude、ChatGPT、Google、Gmail、YouTube。",
    "es": "Ultrón, abre el navegador. ¿Qué tengo hoy en el calendario? Claude, ChatGPT, Google, Gmail, YouTube.",
    "en": "Ultron, Claude, ChatGPT, Google, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, "
    "reminder, YouTube, Chrome.",
}


def fixed_reply() -> str:
    """The one language Ultron always answers in (voice settings), or "" to follow
    the language you spoke."""
    if not multilingual():
        return ""
    from ultron import ultron_voice

    return ultron_voice.settings()["reply_lang"]


# A new conversation, as the window takes it: nothing before this line goes to an AI.
NEW_CHAT = re.compile(
    r"^\W*(ultron\W+)?((start (a )?)?(new|fresh)|forget (this|our)) (conversation|chat)\W*$|"
    r"^\W*((ultron|奥创|ウルトロン)\W*)?(新しい会話|会話を(リセット|忘れて|始め直して)|(开始|開始|来个|换个)?新(的)?(对话|對話|会话|聊天)|重新开始(对话|聊天)|忘(掉|了)(刚才|之前)的(对话|聊天)|nueva conversaci[oó]n).{0,6}$",
    re.I,
)

_NOTES = {  # shown on the screen, not spoken
    "starting": {
        "zh": "正在启动，还听不见。大约一分钟后会告诉你可以说话。",
        "ja": "起動中です。まだ聞こえません。約1分後にお知らせします。",
        "es": "Arrancando: aún no te oigo. Te aviso en un minuto.",
        "en": "Starting: I can't hear you yet. I'll tell you in about a minute.",
    },
    "waking": {  # the microphone was off for a while and you turned it on
        "zh": "正在打开耳朵，几秒后就能听见。",
        "ja": "耳を準備しています。数秒で聞こえます。",
        "es": "Preparando el oído: te oiré en unos segundos.",
        "en": "Getting my ears ready: a few seconds.",
    },
    "ready": {
        "zh": "可以说话了。",
        "ja": "どうぞ、話してください。",
        "es": "Ya puedes hablar.",
        "en": "You can talk now.",
    },
    "ready_name": {
        "zh": "准备好了。先叫一声「奥创」再说。",
        "ja": "準備できました。「ウルトロン」と呼んでから話してください。",
        "es": "Listo. Di «Ultron» y luego habla.",
        "en": 'Ready. Say "Ultron" first.',
    },
    "muted": {
        "zh": "麦克风已关。点光球下面的话筒再打开。",
        "ja": "マイクはオフです。オーブ下のマイクを押すとオンになります。",
        "es": "Micrófono apagado. Púlsalo bajo el orbe para encenderlo.",
        "en": "Microphone off. Press it under the orb to turn it on.",
    },
    "mic_gone": {
        "zh": "找不到你选的麦克风。请重新插上，或右键图标，在「麦克风」里另选一个。",
        "ja": "選んだマイクが見つかりません。つなぎ直すか、アイコンを右クリックして選び直してください。",
        "es": "No encuentro el micrófono elegido. Conéctalo o elige otro en el menú del icono.",
        "en": "The microphone you chose isn't there. Plug it in, or choose another in the icon's menu.",
    },
    "no_voice": {
        "zh": "这台电脑没有装这种语言的离线声音，所以读不出来。可以在 Windows 设置的「语音」里添加，或在图标菜单里关掉「私密语音」。",
        "ja": "このパソコンには、その言語の声が入っていないので読み上げられません。",
        "es": "Este PC no tiene una voz para ese idioma, así que no puedo leerlo en voz alta.",
        "en": "This PC has no voice for that language, so I can't read it aloud.",
    },
    "standby": {
        "zh": "待机中。先叫一声「奥创」，我才会听。",
        "ja": "待機中です。「ウルトロン」と呼ぶと聞きます。",
        "es": "En espera. Di «Ultron» y te escucho.",
        "en": 'On standby. Say "Ultron" and I\'ll listen.',
    },
}


def note(key: str) -> str:
    """Can Ultron hear you right now, and what to do if not."""
    code = (fixed_reply() or primary()) if multilingual() else "en"
    return _NOTES[key].get(code, _NOTES[key]["en"])


def ack(code: str | None = None) -> str:
    """What Ultron says when it heard its name and nothing after it."""
    if not multilingual():
        return _ACK["en"]
    return _ACK.get(fixed_reply() or code or primary(), _ACK["en"])


_STOPPED = {
    "zh": "好的，已停下。",
    "ja": "はい、止めました。",
    "es": "De acuerdo, me detengo.",
    "en": "Stopped.",
}


def stopped(said: str) -> str:
    return _STOPPED[fixed_reply() or text_language(said)]


_ADDED = {
    "zh": "好，加进去了，继续做。",
    "ja": "承知しました。それも含めて続けます。",
    "es": "De acuerdo, lo añado y sigo.",
    "en": "Got it, I'll add that and carry on.",
}


# "Never mind, ...": what is running is over, whatever comes after. No AI needed.
DROP_IT = re.compile(
    r"^\W*((算了|不用了|[别別](查|找|弄|做|搞|看)了|不(查|找|弄|做|搞|看|要)了|先[别別](查|找|弄|做|管)了?)"
    r"(?=$|\W|[我你帮幫给給打换換改先直吧]))"
    r"|^\W*(换一?个任务"
    r"|もういい|やっぱり(いい|やめ)|それはいいから|代わりに"
    r"|(ultron\W+)?(forget|drop|scrap) (it|that|this)(?=\W*$|[,.;!]| and | instead)|never ?mind\b"
    r"|olv[ií]da(lo|te)|d[eé]jalo\b|mejor (abre|busca|pon))",
    re.I,
)


def added(said: str) -> str:
    """Something for the job that is already going on."""
    return _ADDED[fixed_reply() or text_language(said)]


_BUSY = {
    "zh": "先生，您正在用电脑，我没有打断，这一步还没做。需要时请再说一次。",
    "ja": "PCをお使い中でしたので、まだ実行していません。必要でしたら、もう一度お願いします。",
    "es": "Estaba usando el PC y no quise interrumpir: aún no lo he hecho. Pídamelo de nuevo.",
    "en": "You were using the PC, so I didn't interrupt: it isn't done yet. Ask me again.",
}


def busy(said: str) -> str:
    """An approved step that needed the front while your hands were on the PC."""
    return _BUSY[fixed_reply() or text_language(said)]


def not_heard(code: str | None = None) -> str:
    return _NOT_HEARD.get(fixed_reply() or code or primary(), _NOT_HEARD["en"])


def stt_hint(code: str | None = None) -> str:
    return _HINT.get(code or primary(), _HINT["en"])


_LANGUAGE = {
    "zh": "Simplified Chinese (call the user 先生)",
    "ja": "Japanese",
    "es": "Spanish (call the user señor)",
    "en": "English",
}


def reply_rule() -> str:
    """The brain's language rule."""
    if not multilingual():
        return ""
    if code := fixed_reply():
        name = _LANGUAGE[code]
        return (
            f" Always reply in {name}, whatever language the user speaks. This overrides"
            " every other instruction about the reply language. Keep product names as"
            " they are."
        )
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
        "Show answers on the screen": "在画面上显示回答",
        "In the middle": "正中间",
        "At the bottom": "下方",
        "At the top right": "右上角",
        "At the top": "上方",
        "Off": "不显示",
        'Listening ("Ultron")': "监听中（喊 Ultron / 奥创）",
        "Private voice (offline, robotic)": "私密语音（离线、机器音）",
        "Microphone": "麦克风",
        "Start with Windows": "开机启动",
        "Pilot mode (I drive the PC)": "Pilot 模式（由我操作电脑）",
        "Quit Ultron": "退出 Ultron",
        "Talk without the wake word": "不叫名字也能说话",
        "Dictation (Ctrl+Alt+Space)": "语音输入（Ctrl+Alt+空格 或 D）",
        "Voice samples": "录音样本",
        "Save voice samples": "保存录音样本",
        "Re-check voice samples": "用样本重新检查",
    },
    "ja": {
        "Open Ultron": "Ultron を開く",
        "Floating widget": "フローティングボタン",
        "Show answers on the screen": "回答を画面に表示",
        "In the middle": "中央",
        "At the bottom": "下",
        "At the top right": "右上",
        "At the top": "上",
        "Off": "表示しない",
        'Listening ("Ultron")': "待ち受け中（ウルトロン）",
        "Private voice (offline, robotic)": "プライベート音声（オフライン・機械的）",
        "Microphone": "マイク",
        "Start with Windows": "Windows と同時に起動",
        "Pilot mode (I drive the PC)": "パイロットモード（PC を操作）",
        "Quit Ultron": "Ultron を終了",
        "Talk without the wake word": "呼ばなくても話せる",
        "Dictation (Ctrl+Alt+Space)": "音声入力（Ctrl+Alt+Space / D）",
        "Voice samples": "録音サンプル",
        "Save voice samples": "録音サンプルを保存",
        "Re-check voice samples": "サンプルで再チェック",
    },
    "es": {
        "Open Ultron": "Abrir Ultron",
        "Floating widget": "Botón flotante",
        "Show answers on the screen": "Mostrar las respuestas en pantalla",
        "In the middle": "En el centro",
        "At the bottom": "Abajo",
        "At the top right": "Arriba a la derecha",
        "At the top": "Arriba",
        "Off": "No mostrar",
        'Listening ("Ultron")': "Escuchando («Ultrón»)",
        "Private voice (offline, robotic)": "Voz privada (sin conexión, robótica)",
        "Microphone": "Micrófono",
        "Start with Windows": "Iniciar con Windows",
        "Pilot mode (I drive the PC)": "Modo piloto (yo manejo el PC)",
        "Quit Ultron": "Salir de Ultron",
        "Talk without the wake word": "Hablar sin decir su nombre",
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
        # Found live: "你现在看看我的ChatGPT" / "你自己现在看它的回复" were refused.
        r"看(看|一下|一看|下|它|这|這|那|我的)|你看|帮我看|幫我看|读一下|讀一下|念一下|上面写|上面寫|写了什么|寫了什麼|回了什么|回了什麼|"
        r"屏幕|螢幕|画面|窗口|視窗|看看这|看看這|这是什么|這是什麼|"
        r"スクリーン|これは何|見て|みて|読んで|(?<![a-z])l[eé]e(me)?(?![a-z])|(?<![a-z])pantalla(?![a-z])|(?<![a-z])ventana(?![a-z])|qu[eé] es esto|mira esto"  # noqa: E501
    ),
    "clipboard": r"剪贴板|剪貼簿|复制|複製|粘贴|貼上|クリップボード|コピー|貼り付け|portapapeles|(?<![a-z])copia(?![a-z])|(?<![a-z])pega(?![a-z])",  # noqa: E501
}


# Spoken commands that upstream only knows in English (ultron_brain._INSTANT) and that
# have no tool the model could call instead: without these, "打开驾驶模式" or
# "忘掉我的声音" could never work. Matched against the whole sentence, after
# INSTANT_TRIM has taken off the wake word, polite words and end punctuation.
_ON = r"(打开|开启|开|进入|启动|切换到|切到)(一下)?"
_OFF = r"(关闭|关掉|关|退出|停止|结束|离开)(一下)?"
_PILOT = r"(pilot|パイロット|驾驶|駕駛|领航|領航)\s*(模式|mode|モード)"
_VISION = (
    r"(vision|视觉|視覺|摄像头|攝像頭|相机|相機|ビジョン|カメラ)\s*(模式|mode|モード)"
)
INSTANT_INTL: list[tuple[str, str]] = [
    (
        "pilot_off",
        rf"{_OFF}{_PILOT}|{_PILOT}(关闭|关掉|退出|off)|{_PILOT}を?(終了|止めて|やめて|オフ)(にして)?(して)?|(salir del|desactiva|apaga|cierra|termina) (el )?modo piloto",
    ),
    (
        "pilot_on",
        rf"{_ON}?{_PILOT}(打开|开启|on)?|{_PILOT}(を|に)?(オン|開始|起動|して|にして|入って)*|(activa|abre|entra en|inicia|enciende|pon) (el )?modo piloto|modo piloto",
    ),
    (
        "vision_off",
        rf"{_OFF}{_VISION}|{_VISION}(关闭|关掉|退出|off)|{_VISION}を?(終了|止めて|やめて|オフ)(にして)?(して)?|(salir del|desactiva|apaga|cierra|termina) (el )?modo (visi[oó]n|c[aá]mara)",
    ),
    (
        "vision_on",
        rf"{_ON}?{_VISION}(打开|开启|on)?|{_VISION}(を|に)?(オン|開始|起動|して|にして|入って)*|(activa|abre|entra en|inicia|enciende|pon) (el )?modo (visi[oó]n|c[aá]mara)|modo (visi[oó]n|c[aá]mara)",
    ),
    (
        "voice_forget",
        r"(忘掉|忘记|忘記|删除|刪除|删掉|重置|清除)(一下)?我的(声音|聲音|声纹|聲紋)|(私の)?(声|声紋)を(忘れて|削除して?|リセットして?|消して)|(olvida|borra|reinicia|elimina) mi voz",
    ),
    (
        "voice_learn",
        r"(学习|學習|记住|記住|录入|錄入|录制|錄製|设置|設置|学一下|认识)(一下)?我的(声音|聲音|声纹|聲紋)|(私の)?(声|声紋)を(覚えて|登録して?|学習して?|記録して?)|(aprende|graba|configura|recuerda|registra) mi voz",
    ),
    (
        "restart",
        r"(重启|重啟|重新启动|重新啟動)(一下)?(你自己|自己|ultron|奥创|奧創)?|(自分を)?再起動(して)?|re(inicia|arranca)(te)?( ultron)?",
    ),
]
INSTANT_TRIM = re.compile(
    r"^\W*((嘿|喂|你好|hey|oye|hola|ねえ)\W*)?(ultron|奥创|奧創|ウルトロン)?\W*"
    r"(请|請|帮我|幫我|给我|給我|麻烦|麻煩|por favor,?\s*)?"
    r"|\W*(吧|一下|好吗|好嗎|ください|お願い(します)?|por favor)?\W*$",
    re.I,
)

# Something to do on the PC or the page that is open (ultron_brain._PC_TASK in English).
# Not "几点" (what time), 点 alone, or a search on the web.
PC_TASK_INTL = re.compile(
    r"点击|點擊|点一下|點一下|点开|點開|(?<!几)(?<!幾)[点點][这那第這]|按一下|按下|打开|打開|"
    r"开一下|关掉|關掉|关闭|關閉|关上|往[下上]|[下上][滑翻滚]|滚动|滾動|输入|輸入|播放|暂停|暫停|"
    r"静音|靜音|[下上]一[个個首页頁集条條]|返回|切换|切換|切到|最小化|最大化|选中|選中|选择|選擇|拖[到动動]|"
    r"クリック|押して|開[いけ]|閉じて|スクロール|入力して|再生して|一時停止|ミュート|"
    r"次の(動画|曲|ページ|タブ)|前の(動画|曲|ページ|タブ)|戻って|選んで|切り替え|"
    r"\b(haz clic|abre|abrir|cierra|cerrar|pulsa|desplaza|escribe|reproduce|pausa|"
    r"silencia|siguiente|anterior|vuelve|selecciona|minimiza|maximiza)\b",
    re.I,
)

# What Ultron says about a change to its own code; {0} the plan, files or reason.
SELF_DEV = {
    "plan": {
        "zh": "改法是这样：{0} 到现在花了约 {1} 美元，整件事最多 {2} 美元。要写就说「开始」，不要就说「算了」。",
        "ja": "変更の計画です。{0} ここまで約{1}ドル、全体で最大{2}ドルです。進めるなら「始めて」、やめるなら「やめて」と言ってください。",
        "es": "Este es el plan. {0} Llevo unos {1} dólares; en total, {2} como máximo. Di «adelante» para hacerlo o «para».",
        "en": "Here's my plan. {0} It has cost about ${1} so far, ${2} at most in all. Say go to build it, or stop.",
    },
    "done": {
        "zh": "改好了，检查也通过了，一共花了约 {1} 美元。改动的文件：{0}。说「应用」就换上，再说「重启」生效。",
        "ja": "できました。チェックも通りました。費用は約{1}ドル、変更したファイルは {0} です。「適用」と言えば入れ替え、「再起動」で有効になります。",
        "es": "Listo y comprobado, por unos {1} dólares. Archivos: {0}. Di «aplica» para ponerlo y «reinicia» para usarlo.",
        "en": "Done, and my checks passed, for about ${1}. Files: {0}. Say apply it, then restart yourself.",
    },
    "failed": {
        "zh": "这次没改成，正在用的代码没有动。原因：{0} 花了约 {1} 美元。",
        "ja": "うまくいきませんでした。動いているコードはそのままです。理由：{0} 費用は約{1}ドルです。",
        "es": "No ha salido bien; mi código sigue como estaba. Motivo: {0} Costó unos {1} dólares.",
        "en": "That didn't work out; my running code is untouched. Reason: {0} It cost about ${1}.",
    },
}

# Approvals for Ultron's own code changes (self_dev), in every language.
GO_INTL = r"开始|開始|可以|批准|同意|继续|繼續|做吧|动手|動手|去做|好的|是的|进行|進行|はい|お願い|進めて|始めて|やって|(?<![a-z])s[ií](?![a-z])|adelante|hazlo|aprueba|contin[uú]a|empieza"
APPLY_INTL = r"应用|應用|合并|合併|安装|安裝|装上|裝上|適用|マージ|インストール|反映|(?<![a-z])aplica|fusiona|instala"
NEW_INTL = r"新的|再开|再開|另一个|另一個|多开|もう一つ|新しい|別の|(?<![a-z])otr[oa](?![a-z])|nuev[oa]"
# Sites people name in their own language, for "did the user name this site?"
SITE_NAMES = {
    "youtube": r"油管|优兔|優兔|ユーチューブ|ようつべ",
    "google": r"谷歌|グーグル",
    "bilibili": r"哔哩哔哩|嗶哩嗶哩|b站|ビリビリ",
    "baidu": r"百度",
    "zhihu": r"知乎",
    "taobao": r"淘宝|淘寶",
    "weibo": r"微博",
    "twitter": r"推特|ツイッター",
    "x": r"推特|ツイッター",
    "amazon": r"亚马逊|亞馬遜|アマゾン",
    "github": r"ギットハブ",
    "wikipedia": r"维基|維基|ウィキペディア|ウィキ",
    "netflix": r"网飞|網飛|ネットフリックス",
    "spotify": r"スポティファイ",
    "gmail": r"谷歌邮箱|Gメール",
}


# Asked for every day, so they are done without the AI: 3 s sooner. The names people say,
# and where they lead. Not here: names that are also apps (ChatGPT, Spotify, Discord).
SITES = {
    r"youtube": "youtube.com",
    r"google": "google.com",
    r"gmail|谷歌邮箱": "mail.google.com",
    r"bilibili": "bilibili.com",
    r"baidu": "baidu.com",
    r"zhihu": "zhihu.com",
    r"weibo": "weibo.com",
    r"twitter|x": "x.com",
    r"github": "github.com",
    r"wikipedia": "wikipedia.org",
    r"netflix": "netflix.com",
    r"reddit": "reddit.com",
    r"xiaohongshu": "xiaohongshu.com",
    r"douyin": "douyin.com",
}
_PLEASE = re.compile(
    r"^\W*(ultron|奥创|奧創|ウルトロン)?\W*((请问|請問|你|能不能|能否|可不可以|可以|能|请|請|帮我|幫我|给我|給我|"
    r"麻烦你?|麻煩你?|(can|could|would) you|please|puedes|por favor)\s*)*"
    r"|((一下|吧|吗|嗎|呢|啊|呀|好吗|好嗎|可以吗|可以嗎|好不好|行吗|please|por favor|ください|くれる)|\W)*$",
    re.I,
)
_OPEN_SITE = re.compile(
    r"(?:打开|打開|点开|點開|开一下|进入|進入|去|上|open(?: up)?|go to|abre|entra en)\s*(?:一下)?\s*(.+?)"
    r"(?:的?(?:网站|網站|官网|官網|首页|首頁|网页|網頁))?"
    r"|(.+?)(?:を)?(?:開いて|ひらいて|開けて)",
    re.I,
)
_TIME = re.compile(
    r"(现在|現在|目前)?(就|是|到底|大概)*(几点|幾點|什么时间|什麼時間|什么时候了)(了|钟|鐘)*"
    r"|(今|いま)(は|って)?何時(ですか|だっけ|なの|かな)?|¿?qu[eé] hora es( ahora)?",
    re.I,
)
_SAY_TIME = {
    "zh": "现在 {0} 点 {1} 分。",
    "ja": "{0}時{1}分です。",
    "es": "Son las {0}:{1:02d}.",
}
_SAY_OPEN = {
    "zh": "{0} 打开了。",
    "ja": "{0} を開きました。",
    "es": "{0} abierto.",
    "en": "{0} is open.",
}


def time_asked(said: str) -> str:
    """The answer to "what time is it", or ""."""
    if not _TIME.fullmatch(_PLEASE.sub("", said)):
        return ""
    code = fixed_reply() or (
        "ja"
        if "何" in said
        else "zh"
        if "点" in said or "點" in said or "时" in said or "時" in said
        else "es"
    )
    now = datetime.now()
    return _SAY_TIME.get(code, "It's {0}:{1:02d}.").format(now.hour, now.minute)


def site_asked(said: str) -> tuple[str, str]:
    """("youtube.com", what to say once it is open) for "打开油管", else ("", "")."""
    m = _OPEN_SITE.fullmatch(_PLEASE.sub("", said))
    name = (m[1] or m[2]).strip() if m else ""
    for pat, site in SITES.items():
        other = SITE_NAMES.get(pat.split("|")[0], r"(?!)")
        if name and re.fullmatch(f"{pat}|{other}", name, re.I):
            code = "ja" if re.search(r"[\u3040-\u30ff]", said) else ""
            code = code or ("zh" if re.search(r"[\u4e00-\u9fff]", said) else "")
            code = code or (
                "es" if re.match(r"\W*(abre|entra|puedes)", said, re.I) else "en"
            )
            return site, _SAY_OPEN.get(fixed_reply() or code, _SAY_OPEN["en"]).format(
                name
            )
    return "", ""


# Said when the answer takes a moment (Mouth.soon): for something to do, for a question.
SOON = {
    "zh": {"do": ["好的。", "马上。"], "ask": ["我看看。", "稍等。"]},
    "ja": {"do": ["はい。", "すぐに。"], "ask": ["ええと。", "確認します。"]},
    "es": {"do": ["Vale.", "Enseguida."], "ask": ["A ver.", "Un momento."]},
    "en": {"do": ["Right away.", "On it."], "ask": ["Let me see.", "One moment."]},
}
_DO = re.compile(
    r"\b(open|click|play|pause|scroll|close|press|type|go to|switch|set|turn|add|write|"
    r"send|find|search|look up)\b|帮我|幫我|搜|查|设|設|写|寫|発|探して|調べて|busca|pon\b",
    re.I,
)
_ASK = re.compile(
    r"[?？]|吗|嗎|什么|什麼|怎么|怎麼|多少|哪|谁|誰|为什么|為什麼|几|幾|何|どう|なぜ|いつ|どこ|"
    r"\b(what|when|where|who|why|how|which|qu[eé]|c[oó]mo|cu[aá]ndo|d[oó]nde)\b",
    re.I,
)


def soon(said: str, code: str) -> list[str]:
    """Short words for "I'm on it"; none for a thank-you or a yes."""
    words = SOON.get(code, SOON["en"])
    if PC_TASK_INTL.search(said) or _DO.search(said):
        return words["do"]
    return words["ask"] if _ASK.search(said) else []


def site_named(base: str, said: str) -> bool:
    """The user named this site in Chinese, Japanese or Spanish words."""
    name = base.lower().removeprefix("www.").split(".")[0]
    pat = SITE_NAMES.get(name)
    return bool(pat and re.search(pat, said or "", re.I))


# Safety words for buttons and fields in apps and pages shown in Chinese, Japanese or
# Spanish. Upstream checks only English names, so on a Japanese Windows a "送信" or
# "削除" button would be clicked without asking you first.
RISKY_INTL = (
    r"删除|刪除|移除|格式化|卸载|卸載|安装|安裝|发送|發送|发布|發佈|发表|發表|提交|购买|購買|支付|付款|下单|下單|"
    r"转账|轉賬|轉帳|清空回收站|重置|注销|註銷|登出|退出登录|退出登錄|关机|關機|重启|重啟|允许|允許|授权|授權|接受|同意|"
    r"削除|消去|フォーマット|アンインストール|インストール|送信|投稿|公開|購入|支払|注文|送金|振込|ゴミ箱を空|"
    r"リセット|サインアウト|ログアウト|シャットダウン|再起動|許可|承認|同意|"
    r"(?<![a-z])(eliminar|borrar|formatear|desinstalar|instalar|enviar|publicar|comprar|pagar|transferir|"
    r"vaciar papelera|restablecer|cerrar sesi[oó]n|apagar|reiniciar|permitir|aceptar|conceder)(?![a-z])"
)
OUTBOUND_INTL = (
    r"发送|發送|发布|發佈|发表|發表|提交|回复|回覆|评论|評論|分享|购买|購買|支付|付款|下单|下單|结账|結賬|结算|結算|转账|轉賬|"
    r"送信|投稿|返信|コメント|共有|シェア|購入|支払|注文|レジに進む|送金|"
    r"(?<![a-z])(enviar|publicar|responder|comentar|compartir|comprar|pagar|realizar pedido|transferir)(?![a-z])"
)
SECRET_FIELD = (
    r"pass(word|code)|\bpin\b|otp|cvv|card number|"
    r"密码|密碼|口令|验证码|驗證碼|卡号|卡號|安全码|安全碼|"
    r"パスワード|暗証番号|認証コード|確認コード|カード番号|セキュリティコード|"
    r"contrase[nñ]a|c[oó]digo|n[uú]mero de tarjeta"
)
