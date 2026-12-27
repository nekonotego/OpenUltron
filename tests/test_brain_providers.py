"""ULTRON_PROVIDER sends the voice brain straight to a provider instead of OmniRoute."""

import pytest

from ultron import llm
from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    """Never this PC's real choice or keys."""
    monkeypatch.setattr(llm, "get_config_dir", lambda: tmp_path)


def test_default_is_omniroute(monkeypatch):
    monkeypatch.delenv("ULTRON_PROVIDER", raising=False)
    url, headers, model = b._endpoint(b.CLOUD_MODEL)
    assert url == f"{b.OMNIROUTE}/v1/chat/completions"
    assert headers == {} and model == b.CLOUD_MODEL


def test_each_provider_gets_its_url_key_and_model(monkeypatch):
    for name, p in llm.PROVIDERS.items():
        if name in ("custom", "chatgpt", "ollama"):
            continue
        monkeypatch.setenv("ULTRON_PROVIDER", name.upper())
        monkeypatch.setenv(p.key, "test-key")
        url, headers, model = b._endpoint(b.CLOUD_MODEL)
        assert url == f"{p.base}/chat/completions"
        assert headers == {"Authorization": "Bearer test-key"}
        assert model == p.model
        assert b._endpoint("my-model")[2] == "my-model"  # ULTRON_BRAIN_MODEL wins


def test_custom_provider_uses_its_base(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    monkeypatch.setenv("ULTRON_API_BASE", "https://llm.example/v1/")
    monkeypatch.setenv("ULTRON_API_KEY", "k")
    assert b._endpoint("m")[0] == "https://llm.example/v1/chat/completions"


def test_claude_and_openai_get_no_temperature():
    """Found live: Claude 4.7+ answers 400 to temperature 0.2 on the OpenAI-compatible
    endpoint, so every reply became 'Something went wrong'."""
    from ultron.server.ultron_brain import fit_for_provider

    body = {"temperature": 0.2, "top_p": 0.9, "model": "m"}
    assert fit_for_provider(
        "https://api.anthropic.com/v1/chat/completions", dict(body)
    ) == {"model": "m"}
    assert "temperature" not in fit_for_provider(
        "https://api.openai.com/v1/chat/completions", dict(body)
    )
    assert (
        fit_for_provider("https://api.deepseek.com/v1/chat/completions", dict(body))[
            "temperature"
        ]
        == 0.2
    )
