# ruff: noqa: E501
"""What Ultron is doing right now, in one short line, for the bar beside its orb.

It names the action and the window ("在 ChatGPT 里点「New chat」"), never what it types:
the bar is on your screen, where others may look."""

from __future__ import annotations

import time
from typing import Any

from ultron import lang
from ultron.server import tasks

# state: "" (nothing), working, waiting (for your yes), done, stopped
STATE: dict[str, Any] = {"turn": 0, "state": "", "text": "", "step": 0}
STATE |= {"since": 0.0, "at": 0.0, "took": 0.0, "busy_until": 0.0}

# {app}, {name}, {to}: from the tool's arguments; a part in [] goes when it's empty.
_LABELS: dict[str, dict[str, str]] = {
    "desktop_elements": {"zh": "看窗口[：{app}]", "ja": "画面を確認[：{app}]", "es": "Mirando[ {app}]", "en": "Looking at[ {app}]"},
    "desktop_click": {"zh": "[在 {app} 里]点击[「{name}」]", "ja": "[{app} で][「{name}」を]クリック", "es": "Clic[ en «{name}»][ ({app})]", "en": "Clicking[ “{name}”][ in {app}]"},
    "desktop_point": {"zh": "[在 {app} 里]找图标并点击", "ja": "[{app} で]アイコンを探してクリック", "es": "Buscando un icono[ en {app}]", "en": "Finding an icon[ in {app}]"},
    "desktop_type": {"zh": "[在 {app} 里]打字", "ja": "[{app} に]入力中", "es": "Escribiendo[ en {app}]", "en": "Typing[ in {app}]"},
    "desktop_keys": {"zh": "[在 {app} 里]按键[ {name}]", "ja": "[{app} で]キー操作[ {name}]", "es": "Tecla[ {name}][ en {app}]", "en": "Pressing[ {name}][ in {app}]"},
    "desktop_table": {"zh": "[在 {app} 里]填写、读取表格", "ja": "[{app} の]表を入力・確認", "es": "Trabajando en la hoja[ {app}]", "en": "Working in the sheet[ {app}]"},
    "desktop_drag": {"zh": "拖动[「{name}」][到「{to}」]", "ja": "[「{name}」を][「{to}」へ]ドラッグ", "es": "Arrastrando[ «{name}»][ a «{to}»]", "en": "Dragging[ “{name}”][ to “{to}”]"},
    "browser_open": {"zh": "打开网页[：{name}]", "ja": "ページを開く[：{name}]", "es": "Abriendo[ {name}]", "en": "Opening[ {name}]"},
    "browser_": {"zh": "操作网页", "ja": "ページを操作中", "es": "Usando la página", "en": "Using the page"},
    "open_app": {"zh": "打开[ {name}]", "ja": "[{name} を]起動", "es": "Abriendo[ {name}]", "en": "Opening[ {name}]"},
    "open_website": {"zh": "打开[ {name}]", "ja": "[{name} を]開く", "es": "Abriendo[ {name}]", "en": "Opening[ {name}]"},
    "web_search": {"zh": "上网查[：{name}]", "ja": "検索中[：{name}]", "es": "Buscando[: {name}]", "en": "Searching[: {name}]"},
    "read_pages": {"zh": "在后台读网页", "ja": "裏でページを読む", "es": "Leyendo páginas en segundo plano", "en": "Reading pages in the background"},
    "read_screen": {"zh": "看屏幕[：{app}]", "ja": "画面を読む[：{app}]", "es": "Leyendo la pantalla[: {app}]", "en": "Reading the screen[: {app}]"},
    "check_email": {"zh": "查看邮件", "ja": "メールを確認", "es": "Mirando el correo", "en": "Checking mail"},
    "find_files": {"zh": "找文件[：{name}]", "ja": "ファイルを検索[：{name}]", "es": "Buscando archivos[: {name}]", "en": "Finding files[: {name}]"},
    "": {"zh": "正在处理", "ja": "作業中", "es": "Trabajando", "en": "Working"},
}  # fmt: skip
_STATES = {
    "waiting": {
        "zh": "等您同意",
        "ja": "確認をお待ちしています",
        "es": "Espera su sí",
        "en": "Waiting for your yes",
    },
    "done": {"zh": "做完了", "ja": "完了", "es": "Hecho", "en": "Done"},
    "stopped": {
        "zh": "已停下",
        "ja": "停止しました",
        "es": "Detenido",
        "en": "Stopped",
    },
}


def _code() -> str:
    """Your language, as in the tray menu."""
    return lang.primary() if lang.multilingual() else "en"


def label(tool: str, args: dict[str, Any]) -> str:
    import re

    table = _LABELS.get(tool) or (
        _LABELS["browser_"] if tool.startswith("browser_") else _LABELS[""]
    )
    names = ("name", "target", "keys", "url", "url_or_search", "query")
    values = {
        "app": args.get("app"),
        "name": next((args[k] for k in names if args.get(k)), ""),
        "to": args.get("to_name"),
    }

    def part(m: re.Match[str]) -> str:
        field = re.search(r"\{(\w+)\}", m[1])
        value = " ".join(str(values.get(field[1]) or "").split())[:40] if field else ""
        return m[1].replace(field[0], value) if field and value else ""

    return re.sub(r"\[([^\]]*)\]", part, table[_code()]).strip()


def begin(turn: int) -> None:
    t = time.time()
    if STATE["state"] in ("working", "waiting"):
        STATE["busy_until"] = t
    STATE.update(turn=turn, state="", text="", step=0, since=t, at=t, took=0.0)


def stopped() -> None:
    """You said stop: say so, if there was something to stop."""
    if time.time() - STATE["busy_until"] < 2:
        STATE.update(state="stopped", at=time.time())


def tool(turn: int, name: str, args: dict[str, Any]) -> None:
    """A tool starts. Answers without one never show the bar."""
    if turn == STATE["turn"]:
        STATE.update(state="working", text=label(name, args), at=time.time())
        STATE["step"] += 1


def end(turn: int, state: str) -> None:
    """The request is over: done, or waiting for your yes. A newer one keeps the bar."""
    if turn != STATE["turn"] or not (STATE["step"] or state == "waiting"):
        return
    now = time.time()
    STATE.update(state=state, at=now, took=now - STATE["since"])
    if state != "done":
        STATE["text"] = ""


def now() -> dict[str, Any]:
    """For the desktop app: gone 4 s after the end, or when a yes no longer counts."""
    s, age = dict(STATE), time.time() - STATE["at"]
    if (s["state"] in ("done", "stopped") and age > 4) or (
        s["state"] == "waiting" and age > 120
    ):
        s["state"] = ""
    title = _STATES.get(s["state"], {}).get(_code(), "")
    if (t := tasks.NOW) and t.turn == s["turn"] and s["state"] == "working":
        s["text"] = " · ".join(x for x in (t.progress(), s["text"]) if x)
    if s["state"] == "done" and t and t.turn == s["turn"] and t.title:
        s["text"] = t.title
    s["text"] = "：".join(x for x in (title, s["text"]) if x) if title else s["text"]
    if title and _code() in ("en", "es"):
        s["text"] = s["text"].replace("：", ": ", 1)
    return {k: s[k] for k in ("state", "text", "step", "since", "took")}
