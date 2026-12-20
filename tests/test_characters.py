import json

import pytest

from ultron import characters
from ultron.server import sentinel_mode, ultron_brain


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(sentinel_mode, "_FILE", tmp_path / "ultron-look.json")
    chars = tmp_path / "characters"
    live = chars / "mahiru" / "model"
    live.mkdir(parents=True)
    (live / "mahiru.model3.json").write_text("{}")
    (live / "texture_00.png").write_bytes(b"png")
    (chars / "mahiru" / "character.json").write_text(
        json.dumps(
            {
                "name": "真昼",
                "persona": "温柔、会照顾人，有点嘴硬。",
                "language": "Reply in Japanese.",
                "call_user": "周くん",
            }
        ),
        encoding="utf-8",
    )
    (chars / "vrm-girl").mkdir()
    (chars / "vrm-girl" / "girl.vrm").write_bytes(b"glTF")
    (chars / "empty").mkdir()
    (tmp_path / "secret.txt").write_text("no")
    return tmp_path


def test_slots_are_found_with_their_model_and_persona(home):
    by_id = {c["id"]: c for c in characters.list_all()}
    m = by_id["mahiru"]
    assert (m["name"], m["kind"], m["model"]) == (
        "真昼",
        "live2d",
        "model/mahiru.model3.json",
    )
    assert m["call_user"] == "周くん" and not m["error"]
    assert (
        by_id["vrm-girl"]["kind"] == "vrm" and by_id["vrm-girl"]["name"] == "vrm-girl"
    )
    assert by_id["empty"]["kind"] == "" and by_id["empty"]["error"]


def test_bad_names_and_files_outside_the_folder_are_refused(home):
    for name in ("", "..", "../characters", ".hidden", "a/b", "a\\b", "missing"):
        assert characters.load(name) is None
    assert characters.asset("mahiru", "model/texture_00.png") is not None
    assert characters.asset("mahiru", "../../secret.txt") is None
    assert (
        characters.asset("mahiru", "character.json") is None
    )  # the persona stays private
    assert characters.asset("_core", characters.CORE_NAME) is None  # not downloaded yet
    core = characters.core_path()
    core.parent.mkdir()
    core.write_text("// core")
    assert characters.asset("_core", characters.CORE_NAME) == core
    assert characters.asset("_core", "../secret.txt") is None


def test_the_chosen_character_replaces_ultrons_persona(home):
    assert characters.active() is None
    sentinel_mode.set_look("character", "mahiru")
    on = characters.active()
    assert on and on["id"] == "mahiru"
    prompt = characters.system_prompt(on)
    assert "Your name is 真昼" in prompt and "周くん" in prompt and "Japanese" in prompt
    sentinel_mode.set_look("orb")  # back to the orb keeps the choice for next time
    assert characters.active() is None and sentinel_mode.character() == "mahiru"


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    return TestClient(app, base_url="http://127.0.0.1")


def test_routes_switch_the_look_and_serve_model_files_with_the_key(home):
    c = _client()
    d = c.get("/v1/ultron/characters").json()
    assert d["key"] == characters.ASSET_KEY and d["core"] is False
    assert [x["id"] for x in d["characters"]] == ["empty", "mahiru", "vrm-girl"]

    assert c.post("/v1/ultron/look?look=character&name=nobody").status_code == 404
    assert c.post("/v1/ultron/look?look=sparkles").status_code == 400
    r = c.post("/v1/ultron/look?look=character&name=mahiru").json()
    assert (r["look"], r["character"]) == ("character", "mahiru")
    assert c.get("/v1/ultron/events").json()["character"] == "mahiru"

    url = f"/character-assets/{characters.ASSET_KEY}/mahiru/model/texture_00.png"
    r = c.get(url, headers={"origin": "null"})  # the sandboxed frame's origin
    assert r.status_code == 200 and r.content == b"png"
    assert r.headers["access-control-allow-origin"] == "*"
    assert (
        c.get("/character-assets/wrong-key/mahiru/model/texture_00.png").status_code
        == 404
    )
    assert (
        c.get(
            f"/character-assets/{characters.ASSET_KEY}/mahiru/character.json"
        ).status_code
        == 404
    )
    # Another host name (DNS rebinding) gets nothing even with the key.
    assert c.get(url, headers={"host": "evil.example"}).status_code == 404


def test_desktop_voice_speaks_as_the_character(home, monkeypatch):
    from ultron import ultron_desktop

    monkeypatch.setattr(
        "ultron.engine.openai_compat_engines.OmniRouteEngine._persona",
        staticmethod(lambda t: t.replace("Nemotron", "Ultron")),
    )
    assert ultron_desktop._persona("I am Nemotron.") == "I am Ultron."
    sentinel_mode.set_look("character", "mahiru")
    assert ultron_desktop._persona("I am Nemotron.") == "I am 真昼."
