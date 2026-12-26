import { useEffect, useState } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

/**
 * Which voice the PC speaks with (src/ultron/ultron_voice.py): Ultron's own, any Edge neural voice
 * per language, your own TTS server (Shengfang or any OpenAI-style /v1/audio/speech), or ElevenLabs.
 * Saved on the PC, so the desktop app's wake-word voice and Telegram voice notes use it too.
 */
type Provider = 'ultron' | 'edge' | 'custom' | 'elevenlabs' | 'sbv2';
type Lang = 'en' | 'zh' | 'ja' | 'es' | 'ko' | 'hi';
type VoiceSettings = {
  provider: Provider;
  reply_lang: '' | 'zh' | 'ja' | 'en' | 'es';
  effect: number | null;
  edge: Record<Lang, string>;
  custom: { url: string; voice: string; model: string; langs: string; has_key: boolean };
  sbv2: { dir: string; model: string; style: string; langs: string; port: string };
  elevenlabs: { voice_id: string; model: string; has_key: boolean };
  has_env_key: { custom: boolean; elevenlabs: boolean };
  url_from_env: boolean;
};
type EdgeVoice = { name: string; lang: Lang; locale: string; gender: string };

const LANGS: Array<[Lang, string, string]> = [
  ['en', 'English', 'Hello, I am ready when you are.'],
  ['zh', '中文', '你好，有什么我可以帮你的吗？'],
  ['ja', '日本語', 'こんにちは、何かお手伝いできることはありますか？'],
  ['es', 'Español', 'Hola, ¿en qué te puedo ayudar hoy?'],
];

/** Ready-made voice sets: one Edge voice per language, no metallic effect. */
const PRESETS: Array<{ name: string; edge: Record<Lang, string> }> = [
  {
    // A soft, polite young woman's voice in every language (free Edge voices).
    name: 'Gentle young woman (soft, polite)',
    edge: {
      en: 'en-US-JennyNeural',
      zh: 'zh-CN-XiaoxiaoNeural',
      ja: 'ja-JP-NanamiNeural',
      es: 'es-ES-ElviraNeural',
      ko: 'ko-KR-SunHiNeural',
      hi: 'hi-IN-SwaraNeural',
    },
  },
];

export function UltronVoiceSettings() {
  const [v, setV] = useState<VoiceSettings | null>(null);
  const [edge, setEdge] = useState<EdgeVoice[]>([]);
  const [keys, setKeys] = useState({ custom: '', elevenlabs: '' });
  const [note, setNote] = useState('');
  const [testLang, setTestLang] = useState<Lang>('en');

  useEffect(() => {
    fetch(`${hub()}/v1/ultron/voice/settings`, { headers: authHeaders() })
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
  const set = (patch: Partial<VoiceSettings>) => setV({ ...v, ...patch });

  const save = async () => {
    setNote('Saving…');
    const body = {
      provider: v.provider,
      reply_lang: v.reply_lang,
      effect: v.effect,
      edge: v.edge,
      custom: { url: v.custom.url, voice: v.custom.voice, model: v.custom.model, langs: v.custom.langs, api_key: keys.custom },
      sbv2: v.sbv2,
      elevenlabs: { voice_id: v.elevenlabs.voice_id, model: v.elevenlabs.model, api_key: keys.elevenlabs },
    };
    const r = await fetch(`${hub()}/v1/ultron/voice/settings`, {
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
  const langsField = (value: string, onChange: (langs: string) => void) => (
    <label>
      Only for languages
      <input value={value} placeholder="e.g. ja (empty = all); the rest use Edge voices"
        onChange={(e) => onChange(e.target.value)} />
    </label>
  );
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
        Answer in (回答语言)
        <select value={v.reply_lang} onChange={(e) => set({ reply_lang: e.target.value as VoiceSettings['reply_lang'] })}>
          <option value="">The language I speak (跟着我说的语言)</option>
          <option value="ja">Always 日本語</option>
          <option value="zh">Always 中文</option>
          <option value="en">Always English</option>
          <option value="es">Always Español</option>
        </select>
      </label>

      <label>
        PC voice
        <select value={v.provider} onChange={(e) => set({ provider: e.target.value as Provider })}>
          <option value="ultron">Ultron (deep, metallic; matching voice in each language)</option>
          <option value="edge">Edge neural voices (free; pick one per language)</option>
          <option value="custom">My own TTS server (Shengfang, or any /v1/audio/speech)</option>
          <option value="elevenlabs">ElevenLabs (API key)</option>
          <option value="sbv2">Style-Bert-VITS2 on this PC (started when needed)</option>
        </select>
      </label>

      <label>
        Ready-made voices
        <select value="" onChange={(e) => {
          const p = PRESETS.find((x) => x.name === e.target.value);
          if (p) set({ provider: 'edge', edge: { ...v.edge, ...p.edge }, effect: 0 });
        }}>
          <option value="">Choose…</option>
          {PRESETS.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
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
          {langsField(v.custom.langs, (langs) => set({ custom: { ...v.custom, langs } }))}
        </>
      )}

      {v.provider === 'sbv2' && (
        <>
          <label>
            Style-Bert-VITS2 folder
            <input value={v.sbv2.dir} placeholder="C:\…\sbv2 (has .venv and server_fastapi.py)"
              onChange={(e) => set({ sbv2: { ...v.sbv2, dir: e.target.value } })} />
          </label>
          <label>
            Model name
            <input value={v.sbv2.model} placeholder="a folder in model_assets"
              onChange={(e) => set({ sbv2: { ...v.sbv2, model: e.target.value } })} />
          </label>
          <label>
            Style
            <input value={v.sbv2.style} placeholder="optional (Neutral)"
              onChange={(e) => set({ sbv2: { ...v.sbv2, style: e.target.value } })} />
          </label>
          <label>
            Port
            <input value={v.sbv2.port} inputMode="numeric"
              onChange={(e) => set({ sbv2: { ...v.sbv2, port: e.target.value } })} />
          </label>
          {langsField(v.sbv2.langs, (langs) => set({ sbv2: { ...v.sbv2, langs } }))}
          <small>Starts hidden the first time it is needed; while its model loads (about a minute), Ultron speaks with the Edge voice, then switches by itself. Stops when Ultron quits.</small>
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
