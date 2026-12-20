# Characters

Ultron can show a character of your own (a Live2D or VRM model) in place of the orb, and speak with
that character's name and persona. Ultron ships with **no** characters: use only models and voices
you have the right to use.

## Add a character

Each character is one folder in `~/.openjarvis/characters/` (on Windows
`C:\Users\<you>\.openjarvis\characters\`). The folder name is the character's id.

```text
~/.openjarvis/characters/
  hana/
    character.json          # optional: name and persona
    model/hana.model3.json  # a Live2D model with its .moc3, textures, motions...
  robo/
    robo.vrm                # or a VRM model
```

Ultron finds the first `*.model3.json` (or else `*.vrm`) in the folder. If there are several,
name one with `"model"` in `character.json`.

### Live2D: Cubism Core

Live2D models need Live2D's **Cubism Core**, which may not be redistributed with Ultron. Download
the *Cubism SDK for Web* from [live2d.com](https://www.live2d.com/en/sdk/download/web/), accept its
license, and copy `Core/live2dcubismcore.min.js` to `~/.openjarvis/live2d/live2dcubismcore.min.js`.
VRM models need nothing extra.

For a first test, Live2D's free sample models (for example Hiyori from the SDK's `Samples/Resources`)
work as they are.

## Persona: `character.json`

All fields are optional.

```json
{
  "name": "Hana",
  "persona": "Gentle and caring, a little stubborn. Speaks politely and briefly.",
  "language": "Reply in Japanese.",
  "call_user": "Sora-kun",
  "model": "model/hana.model3.json"
}
```

| Field | What it does |
|---|---|
| `name` | Replaces "Ultron" in the prompt and in what the voice says. Defaults to the folder name. |
| `persona` | Who the character is and how they talk. Replaces Ultron's own manner. |
| `language` | Replaces the default reply-language instruction. |
| `call_user` | How the character addresses you. |
| `model` | The model file inside the folder, when there is more than one. |

The persona is used by both the Ultron window and the desktop app's wake-word voice.
`character.json` is never sent to the character frame.

## Switch to it

In the Ultron window choose **Look → Character: <name>**, or use **Settings → Appearance**.
Saying "back to the orb" switches back; the character stays chosen for next time.

## How it is shown

The character is drawn in a sandboxed frame, like the humanoid look, with no access to Ultron's
API. It loads the model files from `/character-assets/<key>/…`, where the key is made fresh each
time the server starts and is given only to the Ultron window. Only model file types are served
(`.json`, `.moc3`, images, `.vrm`, sounds), never `character.json`.
