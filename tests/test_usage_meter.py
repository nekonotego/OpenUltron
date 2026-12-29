"""API usage and cost: recorded from the provider's usage block, priced, summed."""

import json
import time

import pytest

from ultron.server import usage_meter as um


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(um, "_dir", lambda: tmp_path)
    um._CACHE.clear()
    return tmp_path


def test_cost_table_and_long_prompt_tier():
    assert um.cost("claude-haiku-5-5", 100_000, 0) == pytest.approx(0.01)
    assert um.cost("claude-haiku-5-5-20261007", 0, 1_000_000) == pytest.approx(0.50)
    # over 100K prompt tokens every rate x5
    assert um.cost("claude-haiku-5-5", 200_000, 0) == pytest.approx(0.10)
    assert um.cost("mystery-model", 10, 10) is None


def test_record_and_summary(home):
    um.record(
        "claude-haiku-5-5", {"prompt_tokens": 1000, "completion_tokens": 200}, "reply"
    )
    um.record("claude-haiku-5-5", {"input_tokens": 3000, "output_tokens": 100}, "chat")
    um.record("x", None)  # no usage block: nothing
    um.record("x", {"prompt_tokens": 0, "completion_tokens": 0})
    s = um.summary("today")
    assert s["calls"] == 2 and s["input_tokens"] == 4000 and s["output_tokens"] == 300
    assert s["usd"] == pytest.approx((4000 * 0.10 + 300 * 0.50) / 1e6, abs=1e-6)
    assert um.summary("yesterday")["calls"] == 0


def test_user_prices_and_unpriced(home):
    (home / "ultron-prices.json").write_text(json.dumps({"my-model": [1, 2]}))
    um.record("my-model", {"prompt_tokens": 1_000_000, "completion_tokens": 0})
    um.record("other", {"prompt_tokens": 5, "completion_tokens": 5})
    s = um.summary("all")
    assert s["by_model"]["my-model"]["usd"] == pytest.approx(1.0)
    assert s["unpriced_models"] == ["other"]


def test_old_lines_fall_outside_today(home):
    old = {
        "ts": time.time() - 40 * 86400,
        "model": "claude-haiku-5-5",
        "in": 10,
        "out": 10,
    }
    um.log_file().write_text(json.dumps(old) + "\n")
    assert um.summary("today")["calls"] == 0 and um.summary("all")["calls"] == 1


def test_stream_asks_for_usage_and_records_it(monkeypatch):
    from ultron.server import ultron_brain as b

    seen = {}

    class Resp:
        status_code, is_error = 200, False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield 'data: {"model":"claude-haiku-5-5","choices":[{"delta":{"content":"hi"}}]}'  # noqa: E501
            yield 'data: {"model":"claude-haiku-5-5","choices":[],"usage":{"prompt_tokens":50,"completion_tokens":7}}'  # noqa: E501
            yield "data: [DONE]"

    def stream(method, url, json, headers, timeout):
        seen["body"] = json
        return Resp()

    monkeypatch.setattr(b._HTTP, "stream", stream)
    chosen = {"provider": "claude", "model": "", "base": ""}
    monkeypatch.setattr(b.llm, "choice", lambda: chosen)
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda m: (
            "https://api.anthropic.com/v1/chat/completions",
            {"Authorization": "x"},
            "claude-haiku-5-5",
        ),
    )
    out = list(b._chat_stream([{"role": "user", "content": "hi"}]))
    assert out == ["hi"]
    assert seen["body"]["stream_options"] == {"include_usage": True}
    s = um.summary("today")
    assert s["input_tokens"] == 50 and s["output_tokens"] == 7


def test_brain_has_the_tool():
    from ultron.server import ultron_brain as b

    names = [t["function"]["name"] for t in b._tools()]
    assert "api_usage" in names
    out = json.loads(b._run_tool_raw("t", "api_usage", {"period": "today"}))
    assert "usd" in out and "by_model" in out


def test_unknown_provider_is_not_sent_stream_options(monkeypatch):
    from ultron.server import ultron_brain as b

    seen = {}

    class Resp:
        status_code, is_error = 200, False

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield "data: [DONE]"

    def stream(method, url, json, headers, timeout):
        seen["body"] = json
        return Resp()

    monkeypatch.setattr(b._HTTP, "stream", stream)
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda m: (
            "https://api.z.ai/api/paas/v4/chat/completions",
            {"Authorization": "x"},
            "glm",
        ),
    )
    list(b._chat_stream([{"role": "user", "content": "hi"}]))
    assert "stream_options" not in seen["body"]


def test_summary_cache_sees_new_calls(home):
    um.record("claude-haiku-5-5", {"prompt_tokens": 10, "completion_tokens": 1})
    assert um.summary("today")["calls"] == 1
    time.sleep(0.01)
    um.record("claude-haiku-5-5", {"prompt_tokens": 10, "completion_tokens": 1})
    assert um.summary("today")["calls"] == 2
