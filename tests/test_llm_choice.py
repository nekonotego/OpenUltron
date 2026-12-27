"""Why: this decides where everything you say is sent, and holds your keys and your
ChatGPT sign-in. A wrong address, a leaked key or a forged sign-in must be impossible;
a ChatGPT limit must be said, not hidden behind another AI."""

import base64
import hashlib
import json
import os
import stat
import subprocess
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from ultron import chatgpt_plan as plan
from ultron import llm
from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for mod in (llm, plan):
        monkeypatch.setattr(mod, "get_config_dir", lambda: tmp_path)
    for name in ("ULTRON_PROVIDER", "ULTRON_BRAIN_MODEL", "ULTRON_API_BASE"):
        monkeypatch.delenv(name, raising=False)
    for p in llm.PROVIDERS.values():
        if p.key:
            monkeypatch.setenv(p.key, "x")  # so the save's change is undone after
            monkeypatch.delenv(p.key)
    yield tmp_path
    plan.cancel_login()


KEY = "sk-test-1234567890"


# -- choosing an AI and saving its key ----------------------------------------------


def test_the_window_choice_is_used_at_once(home):
    (home / "cloud-keys.env").write_text(
        "# mine\nULTRON_LANG=multi\nDEEPSEEK_API_KEY=old-old-old\nGMAIL_ADDRESS=a@b.c\n"
    )
    llm.save({"provider": "deepseek", "model": "deepseek-x", "api_key": KEY})
    url, headers, model = b._endpoint(b.CLOUD_MODEL)
    assert url.startswith("https://api.deepseek.com/") and model == "deepseek-x"
    assert headers["Authorization"] == f"Bearer {KEY}"
    # every other line of the file is still there
    assert (home / "cloud-keys.env").read_text() == (
        f"# mine\nULTRON_LANG=multi\nDEEPSEEK_API_KEY={KEY}\nGMAIL_ADDRESS=a@b.c\n"
    )
    llm.save({"provider": "deepseek", "model": "other"})
    assert llm.key_of("deepseek") == KEY  # an empty box keeps the key
    llm.save({"provider": "deepseek", "api_key": "-"})
    assert llm.key_of("deepseek") == ""


def test_a_key_is_never_shown_again(home):
    out = llm.save({"provider": "claude", "api_key": KEY})
    assert KEY not in json.dumps(out)
    assert next(p for p in out["providers"] if p["id"] == "claude")["has_key"]
    if os.name != "nt":
        mode = stat.S_IMODE((home / "cloud-keys.env").stat().st_mode)
        assert mode == 0o600


@pytest.mark.parametrize("bad", ["good-key\nULTRON_SELF_DEV=1", "has space in it"])
def test_a_key_cannot_add_other_settings(home, bad):
    with pytest.raises(ValueError):
        llm.save({"provider": "claude", "api_key": bad})
    assert not (home / "cloud-keys.env").exists()


def test_a_saved_key_never_goes_to_a_new_address(home):
    mine = {"provider": "custom", "base": "https://a.example/v1", "model": "m"}
    llm.save({**mine, "api_key": KEY})
    with pytest.raises(ValueError, match="enter its API key again"):
        llm.save({**mine, "base": "https://evil.example/v1"})
    assert b._endpoint("")[0].startswith("https://a.example/")
    for base in ("http://a.example/v1", "file:///x", "https://u:p@a.example", ""):
        with pytest.raises(ValueError):
            llm.save({**mine, "base": base, "api_key": KEY})
    llm.save({**mine, "base": "http://127.0.0.1:1234/v1", "api_key": KEY})  # this PC


def test_only_chat_models_are_offered(monkeypatch):
    listed = ["models/gemini-9", "text-embedding-3", "tts-1", "gpt-image-2", "a-chat"]
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: httpx.Response(
            200,
            json={"data": [{"id": m} for m in listed]},
            request=httpx.Request("GET", "https://x"),
        ),
    )
    llm.save({"provider": "gemini", "api_key": KEY})
    assert [m["id"] for m in llm.models("gemini")] == ["a-chat", "gemini-9"]


def test_openai_gets_the_length_limit_it_accepts():
    """GPT models refuse "max_tokens", so the small local model answered instead."""
    body = b.fit_for_provider(
        "https://api.openai.com/v1/chat/completions", {"max_tokens": 700}
    )
    assert body == {"max_completion_tokens": 700}


@pytest.mark.parametrize(
    "said, used",
    [
        ("", "http://127.0.0.1:11434"),
        ("0.0.0.0", "http://127.0.0.1:11434"),  # Ollama's "listen everywhere"
        ("0.0.0.0:11500", "http://127.0.0.1:11500"),
        ("http://box.lan:11434/", "http://box.lan:11434"),
        ("[::1]:11434", "http://[::1]:11434"),
    ],
)
def test_ollamas_own_address_setting_works(monkeypatch, said, used):
    monkeypatch.setenv("OLLAMA_HOST", said)
    assert llm._ollama() == used


def test_an_ai_without_a_key_can_be_asked(monkeypatch):
    """Ollama never answered: "Bearer " with nothing after it is an illegal header, and
    only a real connection notices."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = {}

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen["key"] = self.headers.get("Authorization")
            n = int(self.headers["Content-Length"])
            seen["body"] = json.loads(self.rfile.read(n))
            out = b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_port}/v1"
    monkeypatch.setitem(
        llm.PROVIDERS, "ollama", llm.PROVIDERS["ollama"]._replace(base=here)
    )
    monkeypatch.setattr(b, "_local", lambda m: pytest.fail("fell back"))
    for choice in ("ollama", "custom"):
        llm.save({"provider": choice, "model": "m", "base": here})
        assert "".join(b._chat_stream([{"role": "user", "content": "hi"}])) == "hi"
        assert seen["key"] is None
        # Ollama is told not to think aloud; an unknown server might refuse the word
        assert ("reasoning_effort" in seen["body"]) == (choice == "ollama")
    server.shutdown()


def test_a_slow_pc_gets_time_to_answer():
    """On a PC without a graphics card the first answer took over a minute, and was
    given up after 20 s."""
    llm.save({"provider": "ollama"})
    assert b._patience(20).read >= 180
    llm.save({"provider": "claude"})
    assert b._patience(20).read == 20


def test_every_setting_in_the_template_is_real():
    """Seven of them were read by nothing: people filled them in for no effect."""
    import re
    from pathlib import Path

    root = Path(__file__).parents[1]
    text = (root / "configs/ultron/cloud-keys.example.env").read_text(encoding="utf-8")
    names = set(re.findall(r"^#? ?([A-Z][A-Z0-9_]+)=", text, re.M))
    code = "".join(p.read_text("utf-8") for p in (root / "src/ultron").rglob("*.py"))
    assert len(names) > 8 and [n for n in names if f'"{n}"' not in code] == []


def test_the_phone_cannot_change_the_ai():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(b.ultron_router)
    pc = TestClient(app, base_url="http://127.0.0.1:8000")
    assert pc.get("/v1/ultron/llm").status_code == 200
    from ultron import phone_link

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(phone_link, "verify", lambda t: True)
        phone = TestClient(app, base_url="https://pc.tail.ts.net")
        assert phone.post("/v1/ultron/llm", json={}).status_code == 403
        assert phone.post("/v1/ultron/llm/chatgpt", json={}).status_code == 403
        assert phone.delete("/v1/ultron/llm/chatgpt").status_code == 403
    evil = {"origin": "https://evil.example"}
    assert pc.post("/v1/ultron/llm", json={}, headers=evil).status_code == 403


# -- Continue with ChatGPT -------------------------------------------------------------


@pytest.fixture(scope="module")
def rsa(tmp_path_factory):
    """A real RSA key made by openssl, and a signer for ID tokens."""
    pem = tmp_path_factory.mktemp("rsa") / "k.pem"
    run = ["openssl", "genrsa", "-out", str(pem), "2048"]
    try:
        subprocess.run(run, check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("needs openssl")
    out = subprocess.run(
        ["openssl", "rsa", "-in", str(pem), "-noout", "-modulus"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    n = bytes.fromhex(out.strip().split("=")[1])

    def b64(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    def sign(claims, alg="RS256"):
        head = b64(json.dumps({"alg": alg, "kid": "k1"}).encode())
        text = f"{head}.{b64(json.dumps(claims).encode())}"
        sig = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(pem)],
            input=text.encode(),
            check=True,
            capture_output=True,
        ).stdout
        return f"{text}.{b64(sig)}"

    sign.jwks = {"keys": [{"kid": "k1", "n": b64(n), "e": "AQAB"}]}
    return sign


class OpenAI:
    """auth.openai.com and api.openai.com, as their documentation describes them."""

    def __init__(self, sign):
        self.sign, self.asked, self.refreshes = sign, [], 0
        self.nonce = self.challenge = ""
        self.scope = plan.SCOPES
        self.claims: dict = {}
        self.token_error = ""
        self.replies: list = []

    def reply(self, url, status=200, **kw):
        return httpx.Response(status, request=httpx.Request("POST", url), **kw)

    def get(self, url, **kw):
        if url == plan.JWKS:
            return self.reply(url, json=self.sign.jwks)
        assert kw["headers"]["Authorization"].startswith("Bearer at-")
        listed = [
            {"slug": "hidden", "visibility": "hide"},
            {"slug": "gpt-a", "display_name": "GPT A", "visibility": "list"},
        ]
        return self.reply(url, json={"models": listed})

    def post(self, url, data=None, **kw):
        self.asked.append((url, data))
        if url == plan.REVOKE:
            return self.reply(url)
        if self.token_error:
            return self.reply(url, 400, json={"error": self.token_error})
        self.refreshes += 1
        out = {
            "access_token": f"at-{self.refreshes}",
            "refresh_token": f"rt-{self.refreshes}",
            "expires_in": 3600,
            "scope": self.scope,
        }
        if data["grant_type"] == "authorization_code":
            made = hashlib.sha256(data["code_verifier"].encode()).digest()
            made = base64.urlsafe_b64encode(made).rstrip(b"=").decode()
            assert made == self.challenge  # PKCE: only who asked can use the code
            claims = {
                "iss": plan.ISSUER,
                "aud": data["client_id"],
                "exp": time.time() + 600,
                "nonce": self.nonce,
                "sub": "user-1",
                "email": "me@example.com",
            }
            out["id_token"] = self.sign({**claims, **self.claims})
        return self.reply(url, json=out)


@pytest.fixture
def openai(rsa, monkeypatch):
    fake = OpenAI(rsa)
    monkeypatch.setattr(plan.httpx, "get", fake.get)
    monkeypatch.setattr(plan.httpx, "post", fake.post)
    plan._DEFAULT.clear()
    return fake


def sign_in(fake, **callback):
    """The browser's part: read the page's address, agree, come back."""
    import urllib.error
    import urllib.request

    q = {k: v[0] for k, v in parse_qs(urlparse(plan.start_login()).query).items()}
    fake.nonce, fake.challenge = q["nonce"], q["code_challenge"]
    back = {"code": "c1", "state": q["state"], "client_id": "oaiapp_1", **callback}
    back = {k: v for k, v in back.items() if v is not None}
    url = f"{q['redirect_uri']}?{httpx.QueryParams(back)}"
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            assert "at-" not in r.read().decode()
    except urllib.error.HTTPError as exc:
        return q, exc.code
    return q, 200


def test_signing_in(openai, home):
    q, _ = sign_in(openai)
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Ultron"
    assert q["redirect_uri"].startswith("http://127.0.0.1:")
    s = plan.status()
    assert s["connected"] and s["email"] == "me@example.com" and s["login"] == "done"
    assert "at-" not in json.dumps(s) and "rt-" not in json.dumps(s)
    if os.name != "nt":
        assert stat.S_IMODE((home / "chatgpt-plan.json").stat().st_mode) == 0o600
    # later sign-ins reuse the registration, from the same PC id
    q2 = parse_qs(urlparse(plan.start_login()).query)
    assert q2["client_id"] == ["oaiapp_1"] and "agent_name_hint" not in q2
    assert q2["ext_agent_host_id"] == [q["ext_agent_host_id"]]


def test_another_page_cannot_finish_the_sign_in(openai):
    _, code = sign_in(openai, state="guess")
    assert code == 404 and plan.status()["login"] == "waiting"
    assert openai.asked == []  # its code was never used


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"nonce": "other"},
        {"exp": 1},
    ],
)
def test_a_wrong_id_token_is_refused(openai, claims):
    openai.claims = claims
    sign_in(openai)
    assert plan.status()["login"] == "error" and not plan.status()["signed_in"]


def test_a_forged_signature_is_refused(openai, rsa, monkeypatch):
    def forged(claims):
        head, body, sig = rsa(claims).split(".")
        other = json.loads(plan._b64(body)) | {"sub": "attacker"}
        body = base64.urlsafe_b64encode(json.dumps(other).encode()).decode()
        return f"{head}.{body.rstrip('=')}.{sig}"

    forged.jwks = rsa.jwks
    openai.sign = forged
    sign_in(openai)
    assert not plan.status()["signed_in"]


def test_saying_no_is_not_signed_in(openai):
    sign_in(openai, code=None, error="access_denied")
    assert plan.status()["error"] == "declined" and openai.asked == []
    openai.scope = "openid profile email"  # signed in, but plan use left off
    sign_in(openai)
    assert plan.status()["error"] == "no_plan_permission"
    assert not plan.status()["connected"]


def test_tokens_renew_and_rotate(openai, home):
    sign_in(openai)
    assert plan._access_token() == "at-1"  # still good: no renewal
    saved = plan._load()
    plan._store({**saved, "expires_at": time.time() + 60})
    assert plan._access_token() == "at-2"
    assert openai.asked[-1][1]["refresh_token"] == "rt-1"
    assert plan._load()["refresh_token"] == "rt-2"  # the old one is now worthless
    plan._store({**plan._load(), "expires_at": 0})
    openai.token_error = "refresh_token_reused"
    with pytest.raises(plan.PlanError):
        plan._access_token()
    assert not plan.status()["signed_in"]


def test_a_passing_problem_keeps_the_sign_in(openai):
    sign_in(openai)
    plan._store({**plan._load(), "expires_at": 0})
    openai.token_error = "server_error"
    with pytest.raises(httpx.HTTPStatusError):
        plan._access_token()
    assert plan.status()["signed_in"]


def test_sign_out_ends_it_at_openai(openai):
    sign_in(openai)
    assert plan.sign_out() is True
    url, data = openai.asked[-1]
    assert url == plan.REVOKE and data["token"] == "rt-1"
    assert not plan.status()["signed_in"]


def test_another_account_ends_the_first_one_at_openai(openai):
    sign_in(openai)
    q = parse_qs(urlparse(plan.start_login(another_account=True)).query)
    assert openai.asked[-1][0] == plan.REVOKE  # not left alive for 30 days
    assert q["client_id"] == ["dynamic_agent_client"]
    assert not plan.status()["signed_in"]


def test_signing_out_during_a_sign_in_wins(openai, monkeypatch):
    real = openai.post

    def post(url, data=None, **kw):
        out = real(url, data=data, **kw)
        if url == plan.TOKEN:
            plan.cancel_login()  # you pressed "Sign out" while OpenAI was answering
        return out

    monkeypatch.setattr(plan.httpx, "post", post)
    sign_in(openai)
    assert not plan.status()["signed_in"] and plan.status()["login"] == ""


def test_a_silent_connection_does_not_block_the_sign_in(openai, monkeypatch):
    import socket

    real, held = plan.start_login, []

    def start(*a):
        url = real(*a)
        back = urlparse(parse_qs(urlparse(url).query)["redirect_uri"][0])
        held.append(socket.create_connection((back.hostname, back.port)))
        return url

    monkeypatch.setattr(plan, "start_login", start)
    sign_in(openai)
    assert plan.status()["connected"]


# -- answering through the plan -----------------------------------------------------


def _sse(*events):
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


DONE = {
    "type": "response.completed",
    "response": {"usage": {"input_tokens": 9, "output_tokens": 3}},
}


@pytest.fixture
def ask(openai, monkeypatch):
    sign_in(openai)
    llm.save({"provider": "chatgpt"})
    sent, answers = [], []

    class Stream:
        def __init__(self, method, url, json=None, headers=None, timeout=None):
            sent.append(json and {**json})
            status, content = answers.pop(0)
            self.r = httpx.Response(
                status, content=content, request=httpx.Request(method, url)
            )

        def __enter__(self):
            return self.r

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(plan.httpx, "stream", Stream)
    from ultron.server import usage_meter

    monkeypatch.setattr(usage_meter, "record", lambda *a: None)

    def go(messages, *replies):
        answers[:] = replies
        said, gen = [], b._chat_stream(messages)
        while True:
            try:
                said.append(next(gen))
            except StopIteration as stop:
                return said, stop.value, sent

    return go


CHAT = [
    {"role": "system", "content": "You are Ultron."},
    {"role": "user", "content": "weather?"},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": "c1", "function": {"name": "get_weather", "arguments": "{}"}}
        ],
    },
    {"role": "tool", "tool_call_id": "c1", "content": "sunny"},
    {"role": "system", "content": "Answer now."},
]


def test_a_conversation_with_tools(ask):
    call = {
        "type": "function_call",
        "call_id": "c2",
        "namespace": "ultron",
        "name": "open_app",
        "arguments": '{"name":"Claude"}',
    }
    said, msg, sent = ask(
        CHAT,
        (
            200,
            _sse(
                {"type": "response.output_text.delta", "delta": "Sun"},
                {"type": "response.output_text.delta", "delta": "ny."},
                {"type": "response.output_item.done", "item": call},
                DONE,
            ),
        ),
    )
    assert said == ["Sun", "ny."]
    assert msg["tool_calls"][0]["function"]["name"] == "open_app"
    body = sent[0]
    assert body["model"] == "gpt-a"  # the plan's own first visible model
    assert body["store"] is False and body["stream"] is True
    assert body["instructions"] == "You are Ultron."
    assert [i.get("type") or i["role"] for i in body["input"]] == [
        "user",
        "function_call",
        "function_call_output",
        "developer",  # system items are refused
    ]
    refused = {"temperature", "max_output_tokens", "metadata", "user", "top_p"}
    assert not refused & set(body)
    assert body["tools"][0]["type"] == "namespace"  # bare functions are refused


def test_running_out_is_said_not_hidden(ask, monkeypatch):
    monkeypatch.setattr(b, "_local", lambda m: pytest.fail("quietly used another AI"))
    code = "subscription_sharing_usage_limit_exceeded"
    said, _, _ = ask(CHAT, (429, json.dumps({"error": {"code": code}}).encode()))
    assert "ChatGPT" in said[0]
    failed = {"type": "response.failed", "response": {"error": {"code": code}}}
    said, _, _ = ask(CHAT, (200, _sse(failed)))
    assert "ChatGPT" in said[0]


def test_an_answer_that_breaks_off_is_not_a_success(ask, monkeypatch):
    monkeypatch.setattr(b, "_local", lambda m: {"content": "local"})
    said, _, _ = ask(CHAT, (200, b""))
    assert said == ["local"]
    with pytest.raises(RuntimeError, match="broke off"):
        ask(
            CHAT,
            (200, _sse({"type": "response.output_text.delta", "delta": "Half a"})),
        )


def test_an_expired_token_is_renewed_once(ask):
    ok = (200, _sse({"type": "response.output_text.delta", "delta": "Hi"}, DONE))
    said, _, sent = ask(CHAT, (401, b"{}"), ok)
    assert said == ["Hi"] and len(sent) == 2


def test_a_model_without_thinking_levels(ask):
    bad = json.dumps(
        {
            "error": {
                "code": "subscription_sharing_unsupported_capability",
                "param": "reasoning.effort",
            }
        }
    ).encode()
    ok = (200, _sse({"type": "response.output_text.delta", "delta": "Hi"}, DONE))
    said, _, sent = ask(CHAT, (400, bad), ok)
    assert said == ["Hi"] and "reasoning" not in sent[1]
