"""Use your ChatGPT plan as Ultron's brain: "Continue with ChatGPT", no API key.

OpenAI's own way for open-source and locally run apps (Sign in with ChatGPT, plan
usage): https://developers.openai.com/siwc/token-sharing-open-source. You sign in and
agree in your browser; Ultron gets a token that can only ask models questions, counted
against the plan's ChatGPT Work and Codex allowance. It can't see your chats, and it
never sees your password.

The token file is ~/.openjarvis/chatgpt-plan.json (yours only). It is never logged and
never sent to the window."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ultron.core.paths import get_config_dir
from ultron.llm import write_private

logger = logging.getLogger(__name__)

ISSUER = "https://auth.openai.com"
AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
TOKEN = f"{ISSUER}/api/accounts/oauth/token"
REVOKE = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS = f"{ISSUER}/.well-known/jwks.json"
API = "https://api.openai.com/v1"  # the public API, and the token's only audience
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
APP = "Ultron"
USAGE_PAGE = "https://chatgpt.com/settings/usage"
SIGN_IN_S = 300  # how long the browser page may take
_GONE = {  # the saved sign-in is over: only a new one helps
    "invalid_grant",
    "invalid_refresh_token",
    "token_expired",
    "refresh_token_expired",
    "refresh_token_invalidated",
    "refresh_token_reused",
}
_LOCK = threading.RLock()  # the refresh token changes with every use: one at a time
_LOGIN: dict[str, Any] = {"state": "", "error": "", "server": None}


class PlanError(Exception):
    """Something only you can fix. *kind*: signin, limit, eligible."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(detail or kind)
        self.kind = kind


# -- the saved sign-in ----------------------------------------------------------------


def _file() -> Path:
    return get_config_dir() / "chatgpt-plan.json"


def _load() -> dict[str, Any]:
    try:
        saved = json.loads(_file().read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def _store(saved: dict[str, Any]) -> None:
    write_private(_file(), json.dumps(saved, indent=1))


def status() -> dict[str, Any]:
    """For the window. No tokens."""
    saved = _load()
    signed_in = bool(saved.get("refresh_token"))
    return {
        "connected": signed_in and PLAN_SCOPE in saved.get("scopes", []),
        "signed_in": signed_in,
        "email": saved.get("email", ""),
        "login": _LOGIN["state"],
        "error": _LOGIN["error"],
        "usage_page": USAGE_PAGE,
    }


# -- checking who signed in ------------------------------------------------------------


def _b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _rs256_ok(signed: bytes, signature: bytes, n: int, e: int) -> bool:
    """RSA PKCS#1 v1.5 with SHA-256, checked against the one right padding.
    Only a check with a public key, so no crypto package is needed for it."""
    size = (n.bit_length() + 7) // 8
    if size < 256 or len(signature) != size:
        return False
    digest = bytes.fromhex("3031300d060960864801650304020105000420")
    digest += hashlib.sha256(signed).digest()
    want = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return pow(int.from_bytes(signature, "big"), e, n).to_bytes(size, "big") == want


def _check_id_token(token: str, client_id: str, nonce: str) -> dict[str, Any]:
    head, body, signature = token.split(".")
    header, claims = json.loads(_b64(head)), json.loads(_b64(body))
    if header.get("alg") != "RS256":
        raise ValueError("unexpected signature type")
    keys = httpx.get(JWKS, timeout=15).raise_for_status().json()["keys"]
    key = next(k for k in keys if k.get("kid") == header.get("kid"))
    n, e = (int.from_bytes(_b64(key[x]), "big") for x in ("n", "e"))
    if not _rs256_ok(f"{head}.{body}".encode(), _b64(signature), n, e):
        raise ValueError("bad signature")
    audience = claims.get("aud")
    if (
        claims.get("iss") != ISSUER
        or client_id not in (audience if isinstance(audience, list) else [audience])
        or float(claims.get("exp", 0)) < time.time() - 60
        or not secrets.compare_digest(str(claims.get("nonce", "")), nonce)
        or not claims.get("sub")
    ):
        raise ValueError("the sign-in is for someone or something else")
    return claims


# -- signing in ------------------------------------------------------------------------

_PAGE = (
    "<!doctype html><meta charset=utf-8><title>Ultron</title>"
    "<body style='background:#0a0a0f;color:#eee;font:18px sans-serif;text-align:center;"
    "padding-top:20vh'>{}<p style='color:#999'>You can close this page. "
    "可以关掉这个页面了。"
)


def start_login(another_account: bool = False) -> str:
    """Wait for the browser on a free port of this PC and return the page to open."""
    cancel_login()
    if another_account:  # end the old sign-in at OpenAI too, not only here
        sign_out()
    saved = _load()
    if another_account:  # each account has its own registration at OpenAI
        for k in ("client_id", "subject", "email"):
            saved.pop(k, None)
        _store(saved)
    if not saved.get("ext_agent_host_id"):  # this PC's fixed, meaningless id
        saved["ext_agent_host_id"] = f"urn:uuid:{uuid.uuid4()}"
        _store(saved)
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))

    class Callback(BaseHTTPRequestHandler):
        timeout = 5  # a connection that says nothing must not block the real one

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            ours = secrets.compare_digest(q.get("state", ""), state)
            if url.path != "/auth/callback" or not ours:
                self.send_error(404)  # another page knocking: keep waiting
                return
            try:
                _finish(q, saved, redirect, verifier, nonce, server)
                _LOGIN.update(state="done", error="")
                said = "Signed in. 登录好了。"
            except Exception as exc:
                logger.warning("ChatGPT sign-in failed: %s", type(exc).__name__)
                error = exc.kind if isinstance(exc, PlanError) else "failed"
                if _LOGIN["server"] is server:
                    _LOGIN.update(state="error", error=error)
                said = "Not signed in. 没有登录成功。"
            page = _PAGE.format(said).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_a: Any) -> None:
            pass  # the address holds the one-time code

    server = HTTPServer(("127.0.0.1", 0), Callback)
    server.timeout = 1
    redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
    _LOGIN.update(state="waiting", error="", server=server)

    def wait() -> None:
        end = time.time() + SIGN_IN_S
        while _LOGIN["server"] is server and _LOGIN["state"] == "waiting":
            if time.time() > end:
                _LOGIN.update(state="error", error="timeout")
                break
            server.handle_request()
        server.server_close()

    threading.Thread(target=wait, daemon=True, name="chatgpt-sign-in").start()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    ask = {
        "client_id": saved.get("client_id") or "dynamic_agent_client",
        "ext_agent_host_id": saved["ext_agent_host_id"],
        "response_type": "code",
        "redirect_uri": redirect,
        "scope": SCOPES,
        "resource": API,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": challenge.rstrip(b"=").decode(),
    }
    if not saved.get("client_id"):
        ask["agent_name_hint"] = APP
    return f"{AUTHORIZE}?{urlencode(ask)}"


def cancel_login() -> None:
    _LOGIN.update(state="", error="", server=None)  # its thread closes the port


def _finish(
    q: dict[str, str],
    saved: dict[str, Any],
    redirect: str,
    verifier: str,
    nonce: str,
    server: HTTPServer,
) -> None:
    """The browser came back: trade the one-time code for tokens and check them."""
    if q.get("error"):
        raise PlanError("declined" if q["error"] == "access_denied" else "failed")
    known, issued = saved.get("client_id", ""), q.get("client_id", "")
    client_id = known or issued
    if not client_id or client_id == "dynamic_agent_client":
        raise PlanError("failed", "no client id was issued")
    if known and issued and issued != known:
        raise PlanError("failed", "a different client id came back")
    saved.update(_load(), client_id=client_id)  # tokens may have renewed meanwhile
    _store(saved)  # kept even if the next step fails: OpenAI has registered it
    r = httpx.post(
        TOKEN,
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": q.get("code", ""),
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "resource": API,
        },
        timeout=30,
    )
    r.raise_for_status()
    got = r.json()
    claims = _check_id_token(got["id_token"], client_id, nonce)
    if saved.get("subject") and saved["subject"] != claims["sub"]:
        raise PlanError("other_account")  # "Use another account" registers it
    with _LOCK:
        if _LOGIN["server"] is not server:  # cancelled or signed out meanwhile
            raise PlanError("declined")
        saved.update(subject=claims["sub"], email=claims.get("email", ""))
        _keep_tokens(saved, got)
    if PLAN_SCOPE not in saved["scopes"]:
        raise PlanError("no_plan_permission")


def _keep_tokens(saved: dict[str, Any], got: dict[str, Any]) -> None:
    saved["access_token"] = got["access_token"]
    saved["refresh_token"] = got.get("refresh_token") or saved.get("refresh_token", "")
    saved["expires_at"] = time.time() + float(got.get("expires_in") or 3600)
    if "scope" in got or "scopes" not in saved:
        saved["scopes"] = str(got.get("scope") or "").split()
    _store(saved)


def _access_token(renew: bool = False) -> str:
    with _LOCK:
        saved = _load()
        if not saved.get("refresh_token"):
            raise PlanError("signin")
        if PLAN_SCOPE not in saved.get("scopes", []):
            raise PlanError("no_plan_permission")
        if not renew and saved.get("expires_at", 0) - time.time() > 300:
            return saved["access_token"]
        r = httpx.post(
            TOKEN,
            data={
                "grant_type": "refresh_token",
                "client_id": saved["client_id"],
                "refresh_token": saved["refresh_token"],
                "resource": API,
            },
            timeout=30,
        )
        if r.status_code >= 400:
            if _error(r)[0] in _GONE:
                _forget_tokens(saved)
                raise PlanError("signin")
            r.raise_for_status()  # a passing problem: the sign-in stays
        _keep_tokens(saved, r.json())
        return saved["access_token"]


def _forget_tokens(saved: dict[str, Any]) -> None:
    for k in ("access_token", "refresh_token", "expires_at", "scopes"):
        saved.pop(k, None)
    _store(saved)


def sign_out() -> bool:
    """Forget the sign-in here and end it at OpenAI. False: OpenAI didn't confirm."""
    cancel_login()
    with _LOCK:
        saved = _load()
        token, confirmed = saved.get("refresh_token"), True
        if token:
            try:
                httpx.post(
                    REVOKE,
                    data={
                        "token": token,
                        "token_type_hint": "refresh_token",
                        "client_id": saved["client_id"],
                    },
                    timeout=15,
                ).raise_for_status()
            except httpx.HTTPError:
                confirmed = False
        _forget_tokens(saved)
    return confirmed


# -- asking the model ------------------------------------------------------------------


def _error(r: httpx.Response) -> tuple[str, str]:
    """(code, param) of an error answer; both "" when it has none."""
    try:
        r.read()
        err = r.json().get("error")
    except (ValueError, httpx.HTTPError, AttributeError):
        return "", ""
    if isinstance(err, dict):
        return str(err.get("code") or ""), str(err.get("param") or "")
    return str(err or ""), ""


def _raise_for(code: str) -> None:
    if code == "subscription_sharing_usage_limit_exceeded":
        raise PlanError("limit")
    if code == "subscription_sharing_user_not_eligible":
        raise PlanError("eligible")


def models() -> list[dict[str, str]]:
    r = httpx.get(
        f"{API}/models",
        headers={"Authorization": f"Bearer {_access_token()}"},
        timeout=15,
    )
    if r.status_code >= 400:
        _raise_for(_error(r)[0])
    r.raise_for_status()
    return [
        {"id": m["slug"], "label": m.get("display_name") or m["slug"]}
        for m in r.json().get("models") or []
        if m.get("visibility") == "list" and m.get("slug")
    ]


_DEFAULT: dict[str, str] = {}


def _default_model() -> str:
    """The first model the plan offers, asked once per sign-in."""
    who = _load().get("subject", "")
    if who not in _DEFAULT:
        offered = models()
        if not offered:
            raise PlanError("eligible")
        _DEFAULT[who] = offered[0]["id"]
    return _DEFAULT[who]


def _content(content: Any) -> Any:
    """Chat content -> Responses content (text stays text, pictures are renamed)."""
    if not isinstance(content, list):
        return str(content or "")
    out = []
    for part in content:
        if part.get("type") == "image_url":
            image = part["image_url"]
            url = image["url"] if isinstance(image, dict) else image
            out.append({"type": "input_image", "image_url": url})
        else:
            out.append({"type": "input_text", "text": part.get("text", "")})
    return out


NAMESPACE = "ultron"


def request(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    model: str,
    effort: str,
) -> dict[str, Any]:
    """Ultron's chat messages and tools as a plan request. The plan takes no system
    items, no temperature or length limit, and only tools grouped in a namespace."""
    items: list[dict[str, Any]] = []
    instructions: list[str] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            if items:
                items.append({"role": "developer", "content": _content(m["content"])})
            else:
                instructions.append(str(m.get("content") or ""))
        elif role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": m.get("tool_call_id", ""),
                    "output": str(m.get("content") or ""),
                }
            )
        else:
            if m.get("content"):
                items.append({"role": role, "content": _content(m["content"])})
            for call in m.get("tool_calls") or []:
                items.append(
                    {
                        "type": "function_call",
                        "call_id": call["id"],
                        "namespace": NAMESPACE,
                        "name": call["function"]["name"],
                        "arguments": call["function"]["arguments"],
                    }
                )
    body: dict[str, Any] = {
        "model": model,
        "input": items,
        "store": False,
        "stream": True,
        "reasoning": {"effort": effort},
    }
    if instructions:
        body["instructions"] = "\n\n".join(instructions)
    if tools:
        body["tools"] = [
            {
                "type": "namespace",
                "name": NAMESPACE,
                "description": "What Ultron can do on the user's PC.",
                "tools": [
                    {"type": "function", **t["function"], "strict": False}
                    for t in tools
                ],
            }
        ]
    return body


def stream(  # -> Generator[str, None, dict]
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    model: str = "",
    effort: str = "low",
):
    """Text as it is written; returns {"message", "model", "usage"} in chat form."""
    body = request(messages, tools, model or _default_model(), effort)
    renewed = False
    while True:
        with httpx.stream(
            "POST",
            f"{API}/responses",
            json=body,
            headers={"Authorization": f"Bearer {_access_token(renewed)}"},
            timeout=httpx.Timeout(60, read=60),
        ) as r:
            if r.status_code >= 400:
                code, param = _error(r)
                _raise_for(code)
                if r.status_code == 401 and not renewed:
                    renewed = True
                    continue
                if r.status_code == 400 and param.startswith("reasoning"):
                    if body.pop("reasoning", None):  # this model has no such setting
                        continue
                logger.warning(
                    "ChatGPT plan said %s: %s %s", r.status_code, code, param
                )
                r.raise_for_status()
            return (yield from _read(r, body["model"]))


def _read(r: httpx.Response, model: str):  # -> Generator[str, None, dict]
    text, calls = "", []
    for line in r.iter_lines():
        if not line.startswith("data:") or line[5:].strip() in ("", "[DONE]"):
            continue
        ev = json.loads(line[5:])
        kind = ev.get("type")
        if kind == "response.output_text.delta":
            text += ev["delta"]
            yield ev["delta"]
        elif kind == "response.output_item.done":
            item = ev.get("item") or {}
            if item.get("type") == "function_call":
                fn = {"name": item["name"], "arguments": item.get("arguments") or "{}"}
                calls.append(
                    {"id": item["call_id"], "type": "function", "function": fn}
                )
        elif kind == "response.completed":  # the only sign of success
            return {
                "message": {
                    "role": "assistant",
                    "content": text,
                    "tool_calls": calls or None,
                },
                "model": model,
                "usage": (ev.get("response") or {}).get("usage"),
            }
        elif kind in ("response.failed", "response.incomplete", "error"):
            err = (ev.get("response") or {}).get("error") or ev.get("error") or ev
            code = str(err.get("code") or kind) if isinstance(err, dict) else kind
            _raise_for(code)
            raise RuntimeError(f"ChatGPT plan: {code}")
    raise RuntimeError("ChatGPT plan: the answer broke off")
