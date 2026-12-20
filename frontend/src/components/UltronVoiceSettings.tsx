import { useEffect, useState } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

/**
 * Which voice the PC speaks with (src/ultron/ultron_voice.py): Ultron's own, any Edge neural voice
 * per language, your own TTS server (Shengfang or any OpenAI-style /v1/audio/speech), ElevenLabs, or a
 * VOICEVOX-compatible engine (AivisSpeech with your own .aivmx model) for Japanese.
 * Saved on the PC, so the desktop app's wake-word voice and Telegram voice notes use it too.
 */
type Provider = 'ultron' | 'edge' | 'custom' | 'elevenlabs' | 'voicevox';
type Lang = 'en' | 'zh' | 'ja' | 'es' | 'ko' | 'hi';
type VoiceSettings = {
  provider: Provider;
  effect: number | null;
  edge: Record<Lang, string>;
  custom: { url: string; voice: string; model: string; has_key: boolean };
  elevenlabs: { voice_id: string; model: string; has_key: boolean };
  voicevox: { url: string; speaker: string };
  has_env_key: { custom: boolean; elevenlabs: boolean };
  url_from_env: boolean;
};
type EdgeVoice = { name: string; lang: Lang; locale: string; gender: string };
type VvStyle = { name: string; style: string; id: number };

const LANGS: Array<[Lang, string, string]> = [
  ['en', 'English', 'Hello, I am ready when you are.'],
  ['zh', '中文', '你好，有什么我可以帮你的吗？'],
  ['ja', '日本語', 'こんにちは、何かお手伝いできることはありますか？'],
  ['es', 'Español', 'Hola, ¿en qué te puedo ayudar hoy?'],
];

export function UltronVoiceSettings() {
  const [v, setV] = useState<VoiceSettings | null>(null);
  const [edge, setEdge] = useState<EdgeVoice[]>([]);
  const [keys, setKeys] = useState({ custom: '', elevenlabs: '' });
  const [note, setNote] = useState('');
  const [testLang, setTestLang] = useState<Lang>('en');
  const [vv, setVv] = useState<VvStyle[] | null>(null);

  useEffect(() => {
    fetch(`${hub()}/v1/ultron/voice`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setV(d))
      .catch(() => setNote('Voice settings are on the PC: open this window there.'));
  }, []);
  useEffect(() => {
    if (v?.provider !== 'edge' || edge.length) return;
    fetch(`${hub()}/v1/ultron/voice/edge`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setEdge(d.voices))
      .catch(() => undefined);
  }, [v?.provider, edge.length]);

  if (!v) return note ? <small>{note}</small> : null;
  // Voices in the VOICEVOX / AivisSpeech engine at the address typed (it must be running).
  const loadVv = () => {
    setVv(null);
    setNote('Asking the engine…');
    fetch(`${hub()}/v1/ultron/voice/voicevox?url=${encodeURIComponent(v.voicevox.url)}`, { headers: authHeaders() })
      .then(async (r) => (r.ok ? r.json() : Promise.reject(await r.json().catch(() => null))))
      .then((d) => { setVv(d.speakers); setNote(d.speakers.length ? '' : 'The engine has no voices yet.'); })
      .catch((e) => setNote(e?.detail || 'The engine did not answer: is AivisSpeech (or VOICEVOX) running?'));
  };
  const set = (patch: Partial<VoiceSettings>) => setV({ ...v, ...patch });

  const save = async () => {
    setNote('Saving…');
    const body = {
      provider: v.provider,
      effect: v.effect,
      edge: v.edge,
      custom: { url: v.custom.url, voice: v.custom.voice, model: v.custom.model, api_key: keys.custom },
      elevenlabs: { voice_id: v.elevenlabs.voice_id, model: v.elevenlabs.model, api_key: keys.elevenlabs },
      voicevox: v.voicevox,
    };
    const r = await fetch(`${hub()}/v1/ultron/voice`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body),
    }).catch(() => null);
    if (!r?.ok) {
      const d = await r?.json().catch(() => null);
      return setNote(`Not saved: ${d?.detail || 'the PC did not answer'}`);
    }
    setV(await r.json());
    setKeys({ custom: '', elevenlabs: '' });
    setNote('Saved. The desktop app uses it from its next sentence.');
  };

  const test = async () => {
    await save();
    setNote('Speaking…');
    const text = LANGS.find(([l]) => l === testLang)?.[2] ?? 'Hello.';
    const r = await fetch(`${hub()}/v1/ultron/speak`, {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ text }),
    }).catch(() => null);
    if (!r?.ok) return setNote('That voice did not answer: check the server address, voice name or key.');
    const url = URL.createObjectURL(await r.blob());
    const audio = new Audio(url);
    audio.onended = () => URL.revokeObjectURL(url);
    await audio.play().catch(() => undefined);
    setNote('');
  };

  const effect = v.effect ?? (v.provider === 'ultron' ? 1 : 0);
  const keyField = (which: 'custom' | 'elevenlabs', label: string) => (
    <label>
      {label}
      <input type="password" autoComplete="off" value={keys[which]}
        placeholder={v[which].has_key ? 'saved (type to replace, "-" to remove)' : v.has_env_key[which] ? 'from the environment' : ''}
        onChange={(e) => setKeys({ ...keys, [which]: e.target.value })} />
    </label>
  );

  return (
    <>
      <label>
        PC voice
        <select value={v.provider} onChange={(e) => set({ provider: e.target.value as Provider })}>
          <option value="ultron">Ultron (deep, metallic; matching voice in each language)</option>
          <option value="edge">Edge neural voices (free; pick one per language)</option>
          <option value="custom">My own TTS server (Shengfang, or any /v1/audio/speech)</option>
          <option value="elevenlabs">ElevenLabs (API key)</option>
          <option value="voicevox">AivisSpeech / VOICEVOX (Japanese; your own .aivmx model)</option>
        </select>
      </label>

      {v.provider === 'edge' &&
        LANGS.map(([lang, label]) => (
          <label key={lang}>
            {label}
            <select value={v.edge[lang]} onChange={(e) => set({ edge: { ...v.edge, [lang]: e.target.value } })}>
              <option value="">Auto</option>
              {edge
                .filter((x) => x.lang === lang)
                .map((x) => (
                  <option key={x.name} value={x.name}>
                    {x.name.replace(/Neural$/, '')} · {x.gender}
                  </option>
                ))}
            </select>
          </label>
        ))}

      {v.provider === 'custom' && (
        <>
          <label>
            Server address
            <input value={v.custom.url} disabled={v.url_from_env} placeholder="http://127.0.0.1:8880/v1/audio/speech"
              onChange={(e) => set({ custom: { ...v.custom, url: e.target.value } })} />
          </label>
          <label>
            Voice
            <input value={v.custom.voice} placeholder="the voice's name on that server"
              onChange={(e) => set({ custom: { ...v.custom, voice: e.target.value } })} />
          </label>
          <label>
            Model
            <input value={v.custom.model} placeholder="optional"
              onChange={(e) => set({ custom: { ...v.custom, model: e.target.value } })} />
          </label>
          {keyField('custom', 'API key (if the server needs one)')}
        </>
      )}

      {v.provider === 'elevenlabs' && (
        <>
          <label>
            Voice ID
            <input value={v.elevenlabs.voice_id} placeholder="from your ElevenLabs voice library"
              onChange={(e) => set({ elevenlabs: { ...v.elevenlabs, voice_id: e.target.value } })} />
          </label>
          {keyField('elevenlabs', 'API key')}
        </>
      )}

      {v.provider === 'voicevox' && (
        <>
          <label>
            Engine address
            <input value={v.voicevox.url} placeholder="AivisSpeech http://127.0.0.1:10101 · VOICEVOX http://127.0.0.1:50021"
              onChange={(e) => { set({ voicevox: { ...v.voicevox, url: e.target.value } }); setVv(null); }} />
          </label>
          <label>
            Voice and style
            <select value={v.voicevox.speaker} onFocus={() => vv === null && loadVv()}
              onChange={(e) => set({ voicevox: { ...v.voicevox, speaker: e.target.value } })}>
              <option value="">{vv === null ? 'Click to load from the engine' : 'Choose'}</option>
              {v.voicevox.speaker && !vv?.some((x) => String(x.id) === v.voicevox.speaker) && (
                <option value={v.voicevox.speaker}>Saved style {v.voicevox.speaker}</option>
              )}
              {(vv ?? []).map((x) => (
                <option key={x.id} value={String(x.id)}>{x.name} · {x.style}</option>
              ))}
            </select>
          </label>
          <small>
            This engine speaks Japanese only. Other languages use your own TTS server if one is set
            (choose &ldquo;My own TTS server&rdquo;, fill it in, save, then come back here), otherwise Edge voices.
          </small>
        </>
      )}

      <label>
        Metallic effect <output>{effect === 0 ? 'off' : effect.toFixed(1)}</output>
        <input type="range" min="0" max="2" step="0.1" value={effect}
          onChange={(e) => set({ effect: Number(e.target.value) })} />
      </label>

      <label>
        Try it in
        <select value={testLang} onChange={(e) => setTestLang(e.target.value as Lang)}>
          {LANGS.map(([lang, label]) => (
            <option key={lang} value={lang}>{label}</option>
          ))}
        </select>
      </label>
      <div style={{ display: 'flex', gap: 8 }}>
        <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void save()}>Save voice</button>
        <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void test()}>Save and test</button>
      </div>
      {note && <small>{note}</small>}
    </>
  );
}
