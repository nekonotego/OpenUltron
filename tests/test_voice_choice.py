import io
import json

import numpy as np
import pytest
import soundfile as sf

from ultron import ultron_voice as uv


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
    assert c.get("/v1/ultron/voice").json()["provider"] == "ultron"
    r = c.post("/v1/ultron/voice", json={"provider": "nope"})
    assert r.status_code == 400
    r = c.post(
        "/v1/ultron/voice", json={"provider": "edge", "edge": {"ja": "ja-JP-AoiNeural"}}
    )
    assert r.json()["edge"]["ja"] == "ja-JP-AoiNeural"
    r = c.post("/v1/ultron/speak", json={"text": "こんにちは。"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert calls[-1][1] == "ja-JP-AoiNeural"


def test_voicevox_engine_speaks_japanese_and_hands_other_languages_on(
    home, calls, monkeypatch
):
    import httpx

    sent = []

    class R:
        def __init__(self, body=None, content=b""):
            self._body, self.content = body, content

        def raise_for_status(self):
            pass

        def json(self):
            return self._body

    def post(url, params=None, json=None, timeout=None, **kw):
        sent.append((url, params, json))
        if url.endswith("/audio_query"):
            return R(body={"accent_phrases": [], "speedScale": 1.0})
        return R(content=_wav())

    def get(url, timeout=None):
        assert url == "http://127.0.0.1:10101/speakers"
        return R(
            body=[
                {
                    "name": "真昼",
                    "styles": [
                        {"name": "Neutral", "id": 888753760},
                        {"name": "Shy", "id": 888753761},
                    ],
                }
            ]
        )

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", get)
    assert uv.voicevox_speakers() == [
        {"name": "真昼", "style": "Neutral", "id": 888753760},
        {"name": "真昼", "style": "Shy", "id": 888753761},
    ]
    with pytest.raises(ValueError):
        uv.save_settings({"provider": "voicevox", "voicevox": {"speaker": "Neutral"}})
    uv.save_settings({"provider": "voicevox", "voicevox": {"speaker": "888753760"}})
    audio, sr = uv.synth("おはようございます。")
    assert sent[0] == (
        "http://127.0.0.1:10101/audio_query",
        {"text": "おはようございます。", "speaker": "888753760"},
        None,
    )
    assert (
        sent[1][0] == "http://127.0.0.1:10101/synthesis"
        and sent[1][2]["speedScale"] == 1.0
    )
    assert len(audio) and not calls  # Japanese never left the engine
    uv.synth("Hello there.")  # English: no custom server set, so Edge
    assert calls[-1][:2] == ("edge", uv.EDGE_DEFAULTS["en"])
    uv.save_settings(
        {"custom": {"url": "http://127.0.0.1:7860/v1/audio/speech", "voice": "真昼"}}
    )
    uv.synth("你好。")  # with Shengfang set, other languages go there in the same voice
    assert calls[-1] == ("custom", "真昼", "zh")
