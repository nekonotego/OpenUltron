"""A small Style-Bert-VITS2 voice server for Ultron (run with its own Python).

Why not its server_fastapi.py: that one listens on every network address (0.0.0.0) with
CORS open to every website, and also serves /tools/get_audio (any .wav on the disk by
path) and a reference_audio_path that reads any file. Started automatically, that would
put those on the local network and let any web page in a browser use them, and Windows
would pop up a firewall question. This one listens on 127.0.0.1 only, has no CORS, needs
Ultron's per-run token, and only makes speech.

Started by ultron_voice._sbv2_up() as:
  <sbv2>/.venv/Scripts/pythonw.exe <this file> --port 5000 --device cpu
with the Style-Bert-VITS2 folder as working directory and ULTRON_SBV2_TOKEN set.
Uses only Style-Bert-VITS2's own packages (no Ultron imports): it runs in that venv.
"""

import argparse
import hmac
import os
import sys
from io import BytesIO

from fastapi import FastAPI, HTTPException, Query, Request, Response

MAX_TEXT = 400


def build_app(model_holder, token: str, languages):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    models: dict[str, object] = {}

    def model_for(name: str):
        if name not in models:
            paths = model_holder.model_files_dict.get(name)
            if not paths:
                raise HTTPException(404, f"model {name!r} not found")
            from style_bert_vits2.tts_model import TTSModel

            models[name] = TTSModel(
                model_path=paths[0],
                config_path=model_holder.root_dir / name / "config.json",
                style_vec_path=model_holder.root_dir / name / "style_vectors.npy",
                device=model_holder.device,
            )
        return models[name]

    @app.get("/status")
    def status(request: Request):
        _auth(request, token)
        return {"ok": True, "models": list(model_holder.model_files_dict)}

    @app.get("/voice")
    def voice(
        request: Request,
        text: str = Query(..., min_length=1, max_length=MAX_TEXT),
        model_name: str = Query(..., min_length=1, max_length=200),
        style: str | None = Query(None, max_length=100),
        language: str = Query("JP", max_length=4),
    ):
        _auth(request, token)
        model = model_for(model_name)
        lang = (
            languages(language) if language in languages.__members__ else languages.JP
        )
        kw = {}
        if style:
            if style not in model.style2id:
                raise HTTPException(422, f"style {style!r} not in this model")
            kw["style"] = style
        sr, audio = model.infer(
            text=text, language=lang, speaker_id=0, line_split=True, **kw
        )
        from scipy.io import wavfile

        with BytesIO() as out:
            wavfile.write(out, sr, audio)
            return Response(content=out.getvalue(), media_type="audio/wav")

    return app


def _auth(request: Request, token: str) -> None:
    got = request.headers.get("x-ultron-token", "")
    if not token or not hmac.compare_digest(got, token):
        raise HTTPException(403, "not Ultron")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--device", default="cpu")
    args = p.parse_args()
    token = os.environ.get("ULTRON_SBV2_TOKEN", "")
    if not token:
        sys.exit("ULTRON_SBV2_TOKEN is not set")

    sys.path.insert(0, os.getcwd())  # Style-Bert-VITS2's own folder
    # Found live: under pythonw there is no stdout/stderr, and Style-Bert-VITS2
    # starts its pyopenjtalk worker with sys.executable (pythonw too), whose logger
    # then crashes, so the worker never listens. Give this process somewhere to
    # write, and start the worker with python.exe: Style-Bert-VITS2 already starts
    # it with its console hidden (SW_HIDE).
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if os.path.basename(sys.executable).lower() == "pythonw.exe":
        console_py = os.path.join(os.path.dirname(sys.executable), "python.exe")
        if os.path.isfile(console_py):
            sys.executable = console_py
    from pathlib import Path

    import uvicorn
    from config import get_config
    from style_bert_vits2.constants import Languages
    from style_bert_vits2.nlp import bert_models
    from style_bert_vits2.nlp.japanese import pyopenjtalk_worker as pyopenjtalk
    from style_bert_vits2.nlp.japanese.user_dict import update_dict
    from style_bert_vits2.tts_model import TTSModelHolder
    from style_bert_vits2.utils import torch_device_to_onnx_providers

    config = get_config()
    pyopenjtalk.initialize_worker()
    update_dict()
    bert_models.load_model(Languages.JP, device_map=args.device)
    bert_models.load_tokenizer(Languages.JP)
    holder = TTSModelHolder(
        Path(config.assets_root),
        args.device,
        torch_device_to_onnx_providers(args.device),
    )
    app = build_app(holder, token, Languages)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
