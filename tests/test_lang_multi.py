"""Chinese/Japanese ears and mouth (ultron.lang): what counts as a yes, a stop,
a wake word, an echo and a sentence end."""

from ultron import lang
from ultron.server.ultron_brain import _NO, _YES, _bugbounty_enabled


def test_only_a_clear_chinese_yes_approves():
    for yes in (
        "好的",
        "是的。",
        "确认",
        "可以，先生",
        "发吧！",
        "好，奥创",
        "はい",
        "お願いします",
    ):
        assert _YES.match(yes), yes
    for not_yes in (
        "不好",
        "好像不对",
        "先别发",
        "好的，不过把主题改一下",
        "可以帮我看看是谁吗",
        "发给别人",
        "嗯",
        "确认一下内容再说",
    ):
        assert not _YES.match(not_yes), not_yes


def test_chinese_no_cancels():
    for no in ("不", "不要发", "取消", "算了", "别", "いいえ", "やめて"):
        assert _NO.match(no), no
    assert not _NO.match("好的")


def test_english_approvals_unchanged():
    assert _YES.match("yes please") and _YES.match("haan bhej do")
    assert not _YES.match("yes but change the subject")
    assert _NO.match("cancel") and _NO.match("nahi")


def test_bug_bounty_is_opt_in(monkeypatch):
    monkeypatch.delenv("ULTRON_ENABLE_BUGBOUNTY", raising=False)
    monkeypatch.delenv("ULTRON_DISABLE_BUGBOUNTY", raising=False)
    assert not _bugbounty_enabled()
    monkeypatch.setenv("ULTRON_ENABLE_BUGBOUNTY", "1")
    assert _bugbounty_enabled()
    monkeypatch.setenv("ULTRON_DISABLE_BUGBOUNTY", "1")
    assert not _bugbounty_enabled()


def test_language_detection():
    assert lang.is_chinese("打开计算器")
    assert lang.is_chinese("帮我打开 Chrome")
    assert not lang.is_chinese("open Chrome please")
    assert lang.is_japanese("電卓を開いて")
    assert not lang.is_chinese("電卓を開いて")


def test_sentences_split_without_spaces():
    m = lang.SENTENCE.match("好的，先生。计算器已经打开")
    assert m and m.group(1) == "好的，先生。"
    m = lang.SENTENCE.match("Done, sir. Next")
    assert m and m.group(1) == "Done, sir."
    assert not lang.SENTENCE.match("Version 3.5 is")  # no space after the dot


def test_stop_and_hallucinations():
    assert lang.STOP_CJK.match("停！") and lang.STOP_CJK.match("别说了")
    assert not lang.STOP_CJK.match("停止播放音乐")
    assert lang.HALLUCINATION_CJK.match("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目")
    assert lang.HALLUCINATION_CJK.match("字幕由Amara.org社区提供")
    assert not lang.HALLUCINATION_CJK.match("帮我订阅这个频道")


def test_echo_works_for_chinese():
    from ultron.ultron_desktop import is_barge_in, is_echo

    said = ["好的先生，今天东京晴天，最高气温十二度。"]
    assert is_echo("今天东京晴天", said)
    assert not is_echo("打开计算器", said)
    assert is_barge_in("等一下帮我打开浏览器", said)


def test_wake_word_in_chinese():
    from ultron.ultron_desktop import _WAKE_ANY, _WAKE_PREFIX

    assert _WAKE_ANY.search("奥创打开计算器")
    assert _WAKE_ANY.search("Ultron, open Chrome")
    assert _WAKE_PREFIX.sub("", "奥创，打开计算器") == "打开计算器"
    assert _WAKE_PREFIX.sub("", "Hey Ultron, open Chrome") == "open Chrome"


# -- Spanish, language picking, confidence, voices, echo cancelling, wake word


def test_spanish_approvals_are_whole_message_only():
    for yes in (
        "Sí",
        "sí, señor",
        "Vale.",
        "de acuerdo",
        "Adelante",
        "envíalo",
        "¡Claro!",
    ):
        assert _YES.match(yes), yes
    for not_yes in (
        "sí pero cambia el asunto",
        "si puedes, mañana",
        "claro que no",
        "no",
    ):
        assert not _YES.match(not_yes), not_yes
    for no in ("no", "cancela", "mejor no", "espera"):
        assert _NO.match(no), no


def test_spanish_stop_and_hallucinations():
    assert lang.STOP_INTL.match("¡Basta!") and lang.STOP_INTL.match("cállate")
    assert lang.HALLUCINATION_INTL.match(
        "Subtítulos realizados por la comunidad de Amara.org"
    )
    assert not lang.HALLUCINATION_INTL.match("abre los subtítulos del video")


def test_text_language():
    assert lang.text_language("打开计算器") == "zh"
    assert lang.text_language("電卓を開いて") == "ja"
    assert lang.text_language("¿Qué hora es?") == "es"
    assert lang.text_language("abre el navegador por favor") == "es"
    assert lang.text_language("open the browser please") == "en"
    assert lang.text_language("Vale.", hint="es") == "es"
    assert lang.text_language("Vale.") == "en"


def test_language_is_picked_among_yours(monkeypatch):
    monkeypatch.delenv("ULTRON_LANGS", raising=False)
    # Whisper's top guess is Korean, but you don't speak Korean: Chinese wins.
    code, share = lang.pick_language(
        [("ko", 0.5), ("zh", 0.3), ("yue", 0.1), ("en", 0.1)]
    )
    assert code == "zh" and share > 0.7
    monkeypatch.setenv("ULTRON_LANGS", "es,en")
    assert lang.primary() == "es"
    assert lang.pick_language([("pt", 0.6), ("es", 0.3), ("en", 0.1)])[0] == "es"
    monkeypatch.setenv("ULTRON_LANG", "en")
    assert lang.languages() == ["en"]


class _Seg:
    def __init__(self, text, logprob, ratio=1.2, start=0.0, end=2.0):
        self.text, self.avg_logprob, self.compression_ratio = text, logprob, ratio
        self.start, self.end = start, end


class _FakeWhisper:
    def __init__(self, probs, segs):
        self.probs, self.segs, self.asked = probs, segs, {}

    def detect_language(self, audio=None, vad_filter=False):
        return self.probs[0][0], self.probs[0][1], self.probs

    def transcribe(self, audio, **kw):
        self.asked = kw
        return iter(self.segs), None


def test_transcribe_uses_your_language_and_its_hint(monkeypatch):
    import numpy as np

    from ultron.ultron_desktop import transcribe

    monkeypatch.delenv("ULTRON_STT_LANG", raising=False)
    monkeypatch.delenv("ULTRON_LANG", raising=False)
    monkeypatch.delenv("ULTRON_LANGS", raising=False)
    fake = _FakeWhisper(
        [("ko", 0.6), ("zh", 0.4)], [_Seg("打开", -0.3), _Seg("计算器。", -0.2)]
    )
    heard = transcribe(fake, np.zeros(16000, np.float32), "large-v3-turbo")
    assert heard.lang == "zh" and heard.text == "打开计算器。" and heard.confident
    assert fake.asked["language"] == "zh" and "奥创" in fake.asked["initial_prompt"]


def test_a_guess_is_not_acted_on(monkeypatch):
    import numpy as np

    from ultron.ultron_desktop import transcribe

    monkeypatch.delenv("ULTRON_STT_LANG", raising=False)
    fake = _FakeWhisper([("es", 0.9)], [_Seg("borra todo", -1.6)])
    assert not transcribe(fake, np.zeros(16000, np.float32), "small").confident
    looping = _FakeWhisper(
        [("en", 0.9)], [_Seg("yes yes yes yes yes yes", -0.2, ratio=3.1)]
    )
    assert not transcribe(looping, np.zeros(16000, np.float32), "small").confident


def test_every_language_gets_its_reply_lines():
    for code in lang.SUPPORTED:
        assert lang.ack(code) and lang.not_heard(code) and lang.stt_hint(code)


def test_mouth_speaks_sentences_without_latin_letters():
    from ultron.ultron_desktop import has_words

    assert has_words("好的，先生。") and has_words("はい。") and has_words("¿Sí?")
    assert not has_words("……") and not has_words("。")


def test_voice_falls_through_to_the_next_source(monkeypatch):
    import numpy as np

    from ultron import ultron_voice as v

    def down(text, code):
        raise ConnectionError("voice server not running")

    monkeypatch.setattr(v, "_local_tts", down)
    monkeypatch.setattr(v, "_elevenlabs", lambda text, code: None)  # not configured
    seen = {}

    def edge(text, voice):
        seen["voice"] = voice
        return np.zeros(10, np.float32), 24000

    monkeypatch.setattr(v, "_edge_synth", edge)
    v.synth("Listo, señor. Abrí el navegador.")
    assert seen["voice"] == v.ES_VOICE
    monkeypatch.setattr(
        v, "_local_tts", lambda text, code: (np.ones(2400, np.float32) * 0.1, 24000)
    )
    audio, sr = v.synth("好的先生。")
    assert (
        sr == 24000 and len(audio) == 2400
    )  # the local voice won, with the Ultron effect


def test_echo_cancelling_removes_ultrons_voice_and_keeps_yours():
    import numpy as np
    import pytest

    pytest.importorskip("livekit")
    from ultron.aec import RATE, EchoCanceller

    t = np.arange(6 * RATE) / RATE
    rng = np.random.default_rng(0)
    # Speech-like: gliding pitch with harmonics, syllables on/off, breath noise.
    f0 = 120 + 40 * np.sin(2 * np.pi * 0.7 * t)
    phase = 2 * np.pi * np.cumsum(f0) / RATE
    voiced = sum(np.sin(k * phase) / k for k in range(1, 12))
    syllables = 0.2 + 0.8 * (np.sin(2 * np.pi * 3 * t) > 0)
    far = 0.25 * syllables * voiced / np.max(np.abs(voiced))
    far = (far + 0.01 * rng.standard_normal(len(t))).astype(np.float32)
    room = np.zeros(800, np.float32)
    room[[0, 300, 700]] = 0.6, 0.25, 0.1
    echo = np.convolve(np.concatenate([np.zeros(960, np.float32), far]), room)[
        : len(far)
    ]
    user = np.zeros_like(far)
    user[4 * RATE : 5 * RATE] = 0.2 * np.sin(2 * np.pi * 330 * t[:RATE])
    mic = ((echo + user) * 32767).astype(np.int16)
    aec = EchoCanceller()
    assert aec.active
    aec.play(far, RATE)
    out = np.concatenate(
        [aec.process(mic[i : i + 1280]) for i in range(0, len(mic) - 1279, 1280)]
    )
    out = out.astype(np.float32) / 32767

    def db(x):
        return 10 * np.log10(np.mean(x**2) + 1e-12)

    assert (
        db(echo[2 * RATE : 4 * RATE]) - db(out[2 * RATE : 4 * RATE]) > 15
    )  # echo gone
    assert (
        abs(db(user[4 * RATE : 5 * RATE]) - db(out[4 * RATE : 5 * RATE])) < 6
    )  # you kept


def test_echo_cancelling_can_be_turned_off(monkeypatch):
    import numpy as np

    from ultron.aec import EchoCanceller

    monkeypatch.setenv("ULTRON_AEC", "0")
    aec = EchoCanceller()
    chunk = np.arange(1280, dtype=np.int16)
    assert not aec.active and aec.process(chunk) is chunk


def test_keyword_wake_lines_are_well_formed():
    from ultron.wake_kws import KEYWORDS

    for code, lines in KEYWORDS.items():
        for line in lines:
            tokens, label = line.split("@")
            assert label and " " not in label.strip(), (
                line
            )  # sherpa splits labels on spaces
            assert tokens.strip(), line


def test_keyword_wake_hears_ultron(tmp_path):
    """Needs models in ULTRON_TEST_KWS_DIR and a recording; skipped otherwise."""
    import os
    from pathlib import Path

    import numpy as np
    import pytest

    pytest.importorskip("sherpa_onnx")
    root = os.environ.get("ULTRON_TEST_KWS_DIR")
    wav = os.environ.get("ULTRON_TEST_KWS_WAV")
    if not root or not wav:
        pytest.skip("set ULTRON_TEST_KWS_DIR and ULTRON_TEST_KWS_WAV")
    import soundfile as sf

    from ultron.wake_kws import KeywordWake

    w = KeywordWake(root=Path(root))
    w._load(download_missing=False)
    x, _ = sf.read(wav, dtype="float32")
    pcm = (x * 32767).astype(np.int16)
    hits = [w.accept(pcm[i : i + 1280]) for i in range(0, len(pcm) - 1279, 1280)]
    assert any(hits)


# -- found in the adversarial review --------------------------------------------------


def test_ultrons_own_short_sentence_is_echo():
    from ultron.ultron_desktop import is_echo

    assert is_echo("好的。", ["好的。"]) and is_echo("Yes", ["Yes."])
    assert not is_echo("好的", ["我要关闭计算器，确定吗？"])


def test_ultron_saying_its_name_does_not_wake_itself():
    import time

    from ultron.ultron_desktop import Ears

    class M:
        speaking = True
        last_spoke = time.time()
        said = [(time.time(), "I am Ultron, an Artificial Intelligence.")]

    assert Ears._own_name(M)
    M.said = [(time.time(), "The weather is sunny.")]
    assert not Ears._own_name(M)
    M.speaking, M.last_spoke = False, time.time() - 5
    M.said = [(time.time() - 5, "I am Ultron.")]
    assert not Ears._own_name(M)  # finished talking a while ago: you can call it


def test_daijoubu_is_not_a_yes():
    assert not _YES.match("大丈夫") and not _YES.match("大丈夫です")


def test_elevenlabs_v2_gets_no_language_code(monkeypatch):
    import httpx

    from ultron import ultron_voice as v

    sent = {}

    def post(url, **kw):
        sent.update(kw["json"])
        return httpx.Response(
            200, content=b"\x00\x00" * 10, request=httpx.Request("POST", url)
        )

    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    monkeypatch.setenv("ELEVENLABS_VOICE", "voice")
    monkeypatch.setattr(httpx, "post", post)
    v._elevenlabs("你好", "zh")
    assert "language_code" not in sent
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
    v._elevenlabs("你好", "zh")
    assert sent["language_code"] == "zh"


def test_model_archive_must_match_its_checksum(monkeypatch, tmp_path):
    import httpx
    import pytest

    from ultron import wake_kws

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_bytes(self):
            yield b"not the real archive"

    monkeypatch.setattr(httpx, "stream", lambda *a, **k: Stream())
    with pytest.raises(ValueError, match="checksum"):
        wake_kws.download("en", tmp_path)
    assert not list(tmp_path.glob("*.tar.bz2"))  # nothing tampered is left behind


def test_unsafe_archive_paths_are_refused(tmp_path):
    import io
    import tarfile

    import pytest

    from ultron.wake_kws import _safe_extract

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo("../evil.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    buf.seek(0)
    with tarfile.open(fileobj=buf) as tar, pytest.raises(ValueError):
        _safe_extract(tar, tmp_path)
    assert not (tmp_path.parent / "evil.txt").exists()


def test_gpu_failure_falls_back_to_cpu(monkeypatch):
    from ultron import ultron_desktop as d

    monkeypatch.setenv("ULTRON_STT_DEVICE", "cuda")
    monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    monkeypatch.delenv("ULTRON_LANG", raising=False)
    made = []

    class FakeModel:
        def __init__(self, name, device, compute_type):
            made.append((name, device))
            self.device = device

        def transcribe(self, audio, **kw):
            if self.device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found")
            return iter([]), None

    model, device = d.load_stt(FakeModel)
    assert device == "cpu" and made == [("large-v3-turbo", "cuda"), ("small", "cpu")]


def test_echo_reference_needs_no_scipy_and_never_blocks_speech(monkeypatch):
    import sys

    import numpy as np
    import pytest

    pytest.importorskip("livekit")
    from ultron.aec import EchoCanceller, _to_16k_int16

    # Found on Windows: scipy's resampler probed a half-imported torch and raised,
    # and Ultron went silent. The reference must not touch scipy at all.
    monkeypatch.setitem(sys.modules, "scipy.signal", None)
    x = _to_16k_int16(np.sin(np.arange(24000) / 10).astype(np.float32), 24000)
    assert len(x) == 16000 and x.dtype == np.int16
    aec = EchoCanceller()
    monkeypatch.setattr("ultron.aec._to_16k_int16", lambda *a: 1 / 0)
    aec.play(np.zeros(100, np.float32), 24000)  # logs, doesn't raise


def test_buffered_mic_keeps_audio_while_ultron_is_busy():
    import time

    import numpy as np

    from ultron.ultron_desktop import CHUNK, BufferedMic

    class FakeStream:
        n = 0

        def read(self, frames):
            time.sleep(0.005)
            FakeStream.n += 1
            return np.full((frames, 1), FakeStream.n, np.int16), False

    mic = BufferedMic(FakeStream())
    time.sleep(0.2)  # "busy transcribing": nothing reads for a while
    got = [int(mic.read(CHUNK)[0][0, 0]) for _ in range(10)]
    mic.close()
    assert got == list(range(1, 11))  # every chunk, in order, none dropped


def test_keyword_gain_lifts_a_quiet_mic():
    import numpy as np

    from ultron.wake_kws import KeywordWake

    w = KeywordWake.__new__(KeywordWake)
    quiet = (np.sin(np.arange(1280) / 5) * 0.03).astype(np.float32)
    assert 0.25 < np.max(np.abs(w._gain(quiet))) <= 0.31  # lifted to ~0.3
    loud_fan = (np.sin(np.arange(1280) / 5) * 0.01).astype(np.float32)
    w3 = KeywordWake.__new__(KeywordWake)
    assert np.max(np.abs(w3._gain(loud_fan))) <= 0.121  # at most 12x: fan hum stays low
    silence = np.full(1280, 1e-5, np.float32)
    w2 = KeywordWake.__new__(KeywordWake)
    assert np.max(np.abs(w2._gain(silence))) < 1e-3  # capped: silence stays silent


def test_cuda_dlls_from_the_gpu_extra_are_found(monkeypatch, tmp_path):
    import os
    import site

    from ultron.ultron_desktop import _add_cuda_dlls

    (tmp_path / "nvidia" / "cublas" / "bin").mkdir(parents=True)
    (tmp_path / "nvidia" / "cudnn" / "bin").mkdir(parents=True)
    monkeypatch.setattr(site, "getsitepackages", lambda: [str(tmp_path)])
    monkeypatch.setattr(site, "getusersitepackages", lambda: str(tmp_path / "none"))
    monkeypatch.setenv("PATH", "/usr/bin")
    found = _add_cuda_dlls()
    assert len(found) == 2 and os.environ["PATH"].startswith(found[0])
