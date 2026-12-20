# Voices

The PC speaks with one voice everywhere: the Ultron window, the desktop app's wake-word voice and
Telegram voice notes. Choose it in the Ultron window: **Settings → Voice engine → PC voice**.
It is saved in `~/.openjarvis/voice.json`.

| PC voice | What it is |
|---|---|
| **Ultron** (default) | A deep Edge neural voice with a metallic effect. Chinese, Japanese, Spanish, Korean and Hindi sentences get a matching male voice. |
| **Edge neural voices** | Any of Microsoft Edge's free online voices, one per language (English, 中文, 日本語, Español; Korean and Hindi stay on Auto). |
| **My own TTS server** | Any server with an OpenAI-style `/v1/audio/speech` endpoint, such as Shengfang or another local TTS. |
| **ElevenLabs** | An ElevenLabs voice ID and API key. |
| **AivisSpeech / VOICEVOX** | A VOICEVOX-compatible engine on this PC, for Japanese: AivisSpeech Engine with your own `.aivmx` model (address `http://127.0.0.1:10101`) or VOICEVOX (`http://127.0.0.1:50021`). Pick the voice and style from the list the engine reports. Other languages go to your own TTS server if one is set, otherwise to Edge. |

The language of each sentence is worked out from its text, so a reply that mixes languages is read
by the right voice sentence by sentence. **Metallic effect** puts Ultron's effect on any voice
(0 = clean, the default for everything but Ultron).

## Your own TTS server

Ultron sends each sentence as

```http
POST <server address>
Authorization: Bearer <API key>        (only if you set one)
Content-Type: application/json

{"model": "tts-1", "input": "你好。", "voice": "<voice>", "response_format": "wav", "language": "zh"}
```

and plays the audio that comes back (WAV, MP3, OGG or FLAC). `language` is one of `en`, `zh`, `ja`,
`es`, `ko`, `hi`; servers that do not need it can ignore it.

Setting `ULTRON_TTS_URL` (and `ULTRON_TTS_KEY`) in the environment chooses this server without the
settings page, for example from a TTS app's installer.

API keys typed into the settings page stay in `voice.json` on the PC and are never sent back to the
window. `ELEVENLABS_API_KEY` in the environment works too.

## Your own voice model in AivisSpeech

Shengfang's line library can export **Style-Bert-VITS2 training data**. Train a Style-Bert-VITS2
(JP-Extra) model on it, convert it to ONNX, make an `.aivmx` with AIVM Generator, and put it in
AivisSpeech Engine's model folder (`%APPDATA%\AivisSpeech-Engine\Models` on Windows). With
AivisSpeech running, choose **AivisSpeech / VOICEVOX** here and pick the new voice. Set the same voice
on your Shengfang server under *My own TTS server* first, and Ultron speaks Chinese and English in it too.
