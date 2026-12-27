import io
import json

import numpy as np
import pytest

from ultron import ultron_voice as uv

sf = pytest.importorskip("soundfile")


def _wav(seconds: float = 0.1, sr: int = 24000) -> bytes:
    t = np.arange(int(sr * seconds)) / sr
    out = io.BytesIO()
    sf.write(
        out, (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), sr, format="WAV"
    )
    return out.getvalue()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    for k in ("ULTRON_TTS_URL", "ULTRON_TTS_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setitem(uv._SBV2, "proc", None)
    monkeypatch.setitem(uv._SBV2, "starting", False)
    return tmp_path


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(
        uv, "_edge", lambda text, voice, *a: seen.append(("edge", voice, a)) or _wav()
    )
    monkeypatch.setattr(
        uv,
        "_custom",
        lambda text, c, lang: seen.append(("custom", c["voice"], lang)) or _wav(),
    )
    return seen


def test_language_of_a_sentence():
    assert uv.language("Hello, how are you?") == "en"
    assert uv.language("你好，今天天气怎么样？") == "zh"
    assert uv.language("今日はいい天気ですね。") == "ja"  # kanji with kana is Japanese
    assert uv.language("¿Qué hora es?") == "es"
    assert uv.language("Hola, gracias por la ayuda") == "es"
    assert uv.language("안녕하세요") == "ko"
    assert uv.language("नमस्ते सर") == "hi"


def test_ultron_voice_speaks_every_language_with_its_effect(home, calls):
    _, sr = uv.synth("Hello there.")
    assert calls[-1][1] == uv.VOICE and sr == 24000
    uv.synth("你好。")
    assert calls[-1][1] == "zh-CN-YunjianNeural"
    uv.synth("こんにちは。")
    assert calls[-1][1] == "ja-JP-KeitaNeural"


def test_edge_voice_per_language_and_clean_by_default(home, calls, monkeypatch):
    uv.save_settings({"provider": "edge", "edge": {"zh": "zh-CN-YunxiNeural"}})
    seen_fx = []
    real_fx = uv.fx
    monkeypatch.setattr(
        uv,
        "fx",
        lambda a, sr, amount=None: seen_fx.append(amount) or real_fx(a, sr, amount),
    )
    uv.synth("你好。")
    uv.synth("Hello.")
    assert [c[1] for c in calls] == ["zh-CN-YunxiNeural", uv.EDGE_DEFAULTS["en"]]
    assert seen_fx == [0.0, 0.0]


def test_own_tts_server_and_keys_never_leave_the_pc(home, calls):
    with pytest.raises(ValueError):
        uv.save_settings(
            {"provider": "custom", "custom": {"url": "file:///etc/passwd"}}
        )
    pub = uv.save_settings(
        {
            "provider": "custom",
            "custom": {
                "url": "http://127.0.0.1:8880/v1/audio/speech",
                "voice": "mahiru",
                "api_key": "sk-1",
            },
        }
    )
    assert pub["custom"]["has_key"] and "api_key" not in pub["custom"]
    assert "sk-1" not in json.dumps(pub)
    uv.save_settings(
        {"custom": {"voice": "amane", "api_key": ""}}
    )  # empty keeps the key
    assert uv.settings()["custom"]["api_key"] == "sk-1"
    uv.synth("こんにちは。")
    assert calls[-1] == ("custom", "amane", "ja")
    uv.save_settings({"custom": {"api_key": "-"}})
    assert uv.settings()["custom"]["api_key"] == ""


def test_env_address_picks_the_own_server(home, monkeypatch):
    monkeypatch.setenv("ULTRON_TTS_URL", "http://127.0.0.1:9000/v1/audio/speech")
    s = uv.settings()
    assert s["provider"] == "custom" and s["custom"]["url"].endswith(
        ":9000/v1/audio/speech"
    )


def test_custom_server_gets_an_openai_style_request(home, monkeypatch):
    import httpx

    sent = {}

    class R:
        content = _wav()

        def raise_for_status(self):
            pass

    def post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers)
        return R()

    monkeypatch.setattr(httpx, "post", post)
    uv.save_settings(
        {
            "provider": "custom",
            "custom": {
                "url": "http://127.0.0.1:8880/v1/audio/speech",
                "voice": "v1",
                "api_key": "k",
            },
        }
    )
    audio, sr = uv.synth("你好。")
    assert sent["json"] == {
        "model": "tts-1",
        "input": "你好。",
        "voice": "v1",
        "response_format": "wav",
        "language": "zh",
    }
    assert (
        sent["headers"] == {"Authorization": "Bearer k"} and len(audio) and sr == 24000
    )


def test_voice_routes(home, calls):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app, base_url="http://127.0.0.1")
    assert c.get("/v1/ultron/voice/settings").json()["provider"] == "ultron"
    r = c.post("/v1/ultron/voice/settings", json={"provider": "nope"})
    assert r.status_code == 400
    r = c.post(
        "/v1/ultron/voice/settings",
        json={"provider": "edge", "edge": {"ja": "ja-JP-AoiNeural"}},
    )
    assert r.json()["edge"]["ja"] == "ja-JP-AoiNeural"
    r = c.post("/v1/ultron/speak", json={"text": "こんにちは。"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert calls[-1][1] == "ja-JP-AoiNeural"


def _wav() -> bytes:
    import io

    import numpy as np
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, np.zeros(240, np.float32), 24000, format="WAV")
    return buf.getvalue()


def test_voice_for_some_languages_only_rest_edge(home, monkeypatch):
    # The user's own change, merged: custom.langs = "ja" -> only Japanese uses it
    uv.save_settings(
        {
            "provider": "custom",
            "custom": {"url": "http://127.0.0.1:9/v1/audio/speech", "langs": "ja"},
        }
    )
    used = []
    monkeypatch.setattr(
        uv, "_custom", lambda text, c, lang: used.append(("custom", lang)) or _wav()
    )
    monkeypatch.setattr(
        uv, "_edge", lambda text, voice, *a: used.append(("edge", voice)) or _wav()
    )
    uv.synth("こんにちは。")
    uv.synth("你好。")
    assert used[0] == ("custom", "ja") and used[1] == ("edge", uv.EDGE_DEFAULTS["zh"])
    assert uv.settings()["custom"]["langs"] == "ja"


def test_sbv2_starts_hidden_once_edge_until_ready_then_stops(
    home, monkeypatch, tmp_path
):
    import subprocess
    import time as _t

    import httpx

    root = tmp_path / "sbv2"
    exe = (
        root / ".venv" / ("Scripts/pythonw.exe" if uv.os.name == "nt" else "bin/python")
    )
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    (root / "server_fastapi.py").write_text("")
    uv.save_settings(
        {
            "provider": "sbv2",
            "sbv2": {
                "dir": str(root),
                "model": "mymodel",
                "style": "Happy",
                "langs": "ja",
            },
        }
    )
    started = []

    class Proc:
        pid = 4321

        def __init__(self, args, **kw):
            started.append((args, kw))
            self.alive = True

        def poll(self):
            return None if self.alive else 0

        def terminate(self):
            self.alive = False

        def wait(self, timeout=None):
            return 0

    up = {"v": False}

    def popen(args, **kw):
        up["v"] = True
        return Proc(args, **kw)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(uv, "_port_open", lambda port: up["v"])
    got, edge = {}, []

    def get(url, params, timeout, headers=None):
        got.update(url=url, params=params, headers=headers)
        return httpx.Response(200, content=_wav(), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(
        uv, "_edge", lambda text, voice, *a: edge.append(voice) or _wav()
    )
    uv.synth(
        "こんにちは。"
    )  # not running yet: Edge now, server starts in the background
    assert edge == [uv.EDGE_DEFAULTS["ja"]] and not got
    end = _t.time() + 5
    while uv._SBV2.get("starting") and _t.time() < end:
        _t.sleep(0.05)
    uv.synth("お元気ですか。")
    uv.synth("Hello.")  # not Japanese: Edge, no server
    assert len(started) == 1
    args, kw = started[0]
    assert args[1].endswith("sbv2_local_server.py") and args[2:] == [
        "--port",
        "5000",
        "--device",
        "cpu",
    ]
    assert (
        kw["cwd"] == str(root) and kw["env"]["ULTRON_SBV2_TOKEN"] == uv._SBV2["token"]
    )
    assert kw["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert got["params"] == {
        "text": "お元気ですか。",
        "model_name": "mymodel",
        "language": "JP",
        "style": "Happy",
    }
    assert uv._pid_file().read_text() == "4321"
    proc = uv._SBV2["proc"]
    uv.stop_servers()
    assert proc.alive is False and not uv._pid_file().exists()


def test_failing_voice_falls_back_to_edge(home, monkeypatch):
    uv.save_settings(
        {"provider": "custom", "custom": {"url": "http://127.0.0.1:9/v1/audio/speech"}}
    )

    def down(*a):
        raise ConnectionError("server stopped")

    used = []
    monkeypatch.setattr(uv, "_custom", down)
    monkeypatch.setattr(
        uv, "_edge", lambda text, voice, *a: used.append(voice) or _wav()
    )
    audio, sr = uv.synth("你好。")
    assert used == [uv.EDGE_DEFAULTS["zh"]] and sr == 24000


def test_phone_cannot_point_ultron_at_a_program(monkeypatch, home):
    import types

    from fastapi import HTTPException

    from ultron import phone_link
    from ultron.server import ultron_brain as b

    monkeypatch.setattr(b, "_check", lambda *a, **k: None)
    monkeypatch.setattr(phone_link, "is_local", lambda headers: False)
    req = types.SimpleNamespace(headers={})
    with pytest.raises(HTTPException):
        b.ultron_voice_set(req, {"sbv2": {"dir": "D:/evil"}})
    assert (
        b.ultron_voice_set(req, {"provider": "edge"})["provider"] == "edge"
    )  # voices: fine


def test_sbv2_missing_folder_is_a_clear_error(home, tmp_path):
    uv.save_settings(
        {
            "provider": "sbv2",
            "sbv2": {"dir": str(tmp_path / "nope"), "model": "m", "port": "59999"},
        }
    )
    with pytest.raises(RuntimeError, match="not found"):
        uv._sbv2_up(uv.settings()["sbv2"])
    with pytest.raises(ValueError):
        uv.save_settings({"sbv2": {"port": "abc"}})


def test_long_reply_goes_in_whole_sentences():
    text = "これは一文目です。" * 60  # 540 characters
    parts = uv._pieces(text, 300)
    assert all(len(p) <= 300 for p in parts) and "".join(parts) == text
    assert all(p.endswith("。") for p in parts)
    assert uv._pieces("短い。", 300) == ["短い。"]


def test_local_voice_server_is_private():
    """Ultron's Style-Bert-VITS2 server: token required, no file reading, no CORS."""
    import enum
    import types
    from pathlib import Path

    import numpy as np
    from fastapi.testclient import TestClient

    from ultron import sbv2_local_server as srv

    class Lang(enum.Enum):
        JP = "JP"
        EN = "EN"
        ZH = "ZH"

    class Model:
        style2id = {"Neutral": 0, "Happy": 1}

        def infer(self, **kw):
            Model.last = kw
            return 24000, np.zeros(240, np.int16)

    holder = types.SimpleNamespace(
        model_files_dict={"m": [Path("m/x.safetensors")]},
        root_dir=Path("."),
        device="cpu",
    )
    import sys

    fake = types.ModuleType("style_bert_vits2.tts_model")
    fake.TTSModel = lambda **kw: Model()
    sys.modules.setdefault("style_bert_vits2", types.ModuleType("style_bert_vits2"))
    sys.modules["style_bert_vits2.tts_model"] = fake
    c = TestClient(srv.build_app(holder, "secret", Lang))
    assert (
        c.get("/voice", params={"text": "こんにちは", "model_name": "m"}).status_code
        == 403
    )
    h = {"X-Ultron-Token": "secret"}
    r = c.get(
        "/voice",
        params={"text": "こんにちは", "model_name": "m", "style": "Happy"},
        headers=h,
    )
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert Model.last["style"] == "Happy" and Model.last["language"] == Lang.JP
    assert (
        c.get(
            "/voice", params={"text": "x", "model_name": "nope"}, headers=h
        ).status_code
        == 404
    )
    assert (
        c.get("/tools/get_audio", params={"path": "C:/x.wav"}, headers=h).status_code
        == 404
    )
    assert c.get("/docs").status_code == 404
    pre = c.options(
        "/voice",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in pre.headers
