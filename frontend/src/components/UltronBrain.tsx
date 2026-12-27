import { useCallback, useEffect, useRef, useState } from 'react';
import { authHeaders } from '../lib/api';
import type { UiLang } from '../lib/i18n';
import { hub } from '../lib/phone';

/**
 * Which AI Ultron thinks with (src/ultron/llm.py): your ChatGPT plan ("Continue with ChatGPT",
 * no key) or any company's API key, and the model, from the company's own current list.
 * Keys go to the PC's key file and never come back here.
 */
type Provider = { id: string; label: string; model: string; needs_key: boolean; has_key: boolean; key_page: string };
type Plan = { connected: boolean; signed_in: boolean; email: string; login: string; error: string; usage_page: string };
type State = { provider: string; model: string; base: string; providers: Provider[]; chatgpt: Plan };
type Model = { id: string; label: string };

const EN = {
  ai: 'AI', free: 'Free combo (OmniRoute)', plan: 'Sign in: ChatGPT plan', keys: 'API key', local: 'On this PC, or your own address',
  planNote: 'Uses the ChatGPT Work and Codex usage included in your plan. No API key and no extra bill; Ultron can’t see your chats.',
  waiting: 'Finish signing in on the page that opened in your browser…',
  using: 'Using ChatGPT plan', manage: 'Manage usage', out: 'Sign out', other: 'Use another account',
  key: 'API key', saved: 'saved (type to replace, "-" to remove)', get: 'Get a key', address: 'Address',
  model: 'Model', auto: 'Default', list: 'Show the models I can use', type: 'type a model name',
  save: 'Save', test: 'Save and test', saving: 'Saving…', testing: 'Asking it a question…', done: 'Saved. Used from your next sentence.',
  ok: 'Works, tools included', bad: 'Doesn’t work', noList: 'No list',
  welcome: 'You’re using your ChatGPT plan', welcomeText: 'What you ask Ultron now counts toward your ChatGPT plan. You can see and limit it in ChatGPT’s settings, under Usage.', got: 'Got it',
  revoked: 'Signed out here, but ChatGPT didn’t confirm. You can also disconnect Ultron in ChatGPT’s settings.',
  errors: { declined: 'You chose not to connect.', no_plan_permission: 'Signed in, but without permission to use your plan. Try again and allow it.', other_account: 'That’s a different ChatGPT account. Press “Use another account”.', timeout: 'That took too long. Try again.', failed: 'Signing in didn’t work. Try again.' } as Record<string, string>,
};
const ZH: typeof EN = {
  ai: '用哪个 AI', free: '免费组合（OmniRoute）', plan: '登录：ChatGPT 套餐', keys: 'API 密钥', local: '本机模型或自己的地址',
  planNote: '用的是你套餐里 ChatGPT Work 和 Codex 的额度。不用 API 密钥，不另外收费；Ultron 看不到你的聊天。',
  waiting: '请在浏览器打开的页面里完成登录…',
  using: '正在使用 ChatGPT 套餐', manage: '管理使用量', out: '退出登录', other: '换一个账号',
  key: 'API 密钥', saved: '已保存（输入新的会替换，填 - 删除）', get: '去拿密钥', address: '地址',
  model: '模型', auto: '默认', list: '列出我能用的模型', type: '输入模型名',
  save: '保存', test: '保存并测试', saving: '正在保存…', testing: '正在问它一个问题…', done: '已保存，下一句话就用它。',
  ok: '可以用，工具也能用', bad: '不能用', noList: '拿不到列表',
  welcome: '正在使用你的 ChatGPT 套餐', welcomeText: '从现在起，你问 Ultron 的内容会计入 ChatGPT 套餐的使用量。可以在 ChatGPT 设置的「使用量」里查看和限制。', got: '知道了',
  revoked: '这里已退出，但 ChatGPT 那边没有确认。也可以在 ChatGPT 的设置里断开 Ultron。',
  errors: { declined: '你选择了不连接。', no_plan_permission: '登录了，但没有允许使用套餐。请再试一次并点允许。', other_account: '这是另一个 ChatGPT 账号。请点「换一个账号」。', timeout: '等太久了，请再试一次。', failed: '登录没有成功，请再试一次。' },
};

const JA: typeof EN = {
  ai: '使う AI', free: '無料の組み合わせ（OmniRoute）', plan: 'ログイン：ChatGPT プラン', keys: 'API キー', local: 'この PC、または自分のアドレス',
  planNote: 'プランに含まれる ChatGPT Work と Codex の利用枠を使います。API キーも追加料金も不要。Ultron にチャットは見えません。',
  waiting: 'ブラウザーで開いたページでログインしてください…',
  using: 'ChatGPT プランを使用中', manage: '使用状況を管理', out: 'ログアウト', other: '別のアカウントを使う',
  key: 'API キー', saved: '保存済み（入力で置き換え、「-」で削除）', get: 'キーを取得', address: 'アドレス',
  model: 'モデル', auto: '標準', list: '使えるモデルを表示', type: 'モデル名を入力',
  save: '保存', test: '保存してテスト', saving: '保存中…', testing: '質問してみています…', done: '保存しました。次の発言から使います。',
  ok: '使えます（ツールも可）', bad: '使えません', noList: '一覧を取得できません',
  welcome: 'ChatGPT プランを使用しています', welcomeText: 'これから Ultron への質問は ChatGPT プランの使用量に含まれます。ChatGPT の設定の「使用状況」で確認や制限ができます。', got: 'わかりました',
  revoked: 'ここではログアウトしましたが、ChatGPT 側の確認がありません。ChatGPT の設定からも Ultron を切断できます。',
  errors: { declined: '接続しないことを選びました。', no_plan_permission: 'ログインしましたが、プランの使用が許可されていません。もう一度試して許可してください。', other_account: '別の ChatGPT アカウントです。「別のアカウントを使う」を押してください。', timeout: '時間切れです。もう一度試してください。', failed: 'ログインできませんでした。もう一度試してください。' },
};
const ES: typeof EN = {
  ai: 'IA', free: 'Combinación gratuita (OmniRoute)', plan: 'Entrar: plan de ChatGPT', keys: 'Clave API', local: 'En este PC, o su propia dirección',
  planNote: 'Usa la cuota de ChatGPT Work y Codex incluida en su plan. Sin clave API ni cargos extra; Ultron no ve sus chats.',
  waiting: 'Termine de entrar en la página que se abrió en el navegador…',
  using: 'Usando el plan de ChatGPT', manage: 'Gestionar uso', out: 'Cerrar sesión', other: 'Usar otra cuenta',
  key: 'Clave API', saved: 'guardada (escriba para cambiarla, «-» para borrarla)', get: 'Obtener una clave', address: 'Dirección',
  model: 'Modelo', auto: 'Predeterminado', list: 'Ver los modelos que puedo usar', type: 'escriba el nombre de un modelo',
  save: 'Guardar', test: 'Guardar y probar', saving: 'Guardando…', testing: 'Haciéndole una pregunta…', done: 'Guardado. Se usa desde su próxima frase.',
  ok: 'Funciona, herramientas incluidas', bad: 'No funciona', noList: 'Sin lista',
  welcome: 'Está usando su plan de ChatGPT', welcomeText: 'Lo que pida a Ultron cuenta ahora en el uso de su plan de ChatGPT. Puede verlo y limitarlo en los ajustes de ChatGPT, en Uso.', got: 'Entendido',
  revoked: 'Sesión cerrada aquí, pero ChatGPT no lo confirmó. También puede desconectar Ultron en los ajustes de ChatGPT.',
  errors: { declined: 'Eligió no conectar.', no_plan_permission: 'Entró, pero sin permiso para usar su plan. Inténtelo de nuevo y permítalo.', other_account: 'Es otra cuenta de ChatGPT. Pulse «Usar otra cuenta».', timeout: 'Tardó demasiado. Inténtelo de nuevo.', failed: 'No se pudo entrar. Inténtelo de nuevo.' },
};
const TEXT: Record<UiLang, typeof EN> = { en: EN, zh: ZH, ja: JA, es: ES };

const LOCAL = ['ollama', 'custom'];
const row = { display: 'flex', gap: 8 } as const;

export function UltronBrain({ lang }: { lang: UiLang }) {
  const T = TEXT[lang];
  const [s, setS] = useState<State | null>(null);
  const [key, setKey] = useState('');
  const [models, setModels] = useState<Model[]>([]);
  const [note, setNote] = useState('');
  const [welcome, setWelcome] = useState(false);
  const wasWaiting = useRef(false);

  const call = useCallback(async (path: string, method = 'GET', body?: object) => {
    const r = await fetch(`${hub()}/v1/ultron/llm${path}`, {
      method,
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: body && JSON.stringify(body),
    });
    const d = await r.json().catch(() => null);
    if (!r.ok) throw new Error(typeof d?.detail === 'string' ? d.detail : String(r.status));
    return d;
  }, []);

  useEffect(() => {
    // The first start takes a while: keep asking until the server answers.
    let id = 0;
    const load = () => void call('').then(setS).catch(() => { id = window.setTimeout(load, 2000); });
    load();
    return () => window.clearTimeout(id);
  }, [call]);

  // While the browser page is open, watch for the sign-in to finish.
  const waiting = s?.chatgpt.login === 'waiting';
  useEffect(() => {
    if (!waiting) return;
    wasWaiting.current = true;
    const id = window.setInterval(() => {
      call('').then((d: State) => {
        setS((old) => old && { ...old, chatgpt: d.chatgpt });
        if (d.chatgpt.login === 'waiting' || !wasWaiting.current) return;
        wasWaiting.current = false;
        if (d.chatgpt.connected) {
          setNote('');
          if (!localStorage.getItem('ultron-plan-welcome')) setWelcome(true);
          void call('', 'POST', { provider: 'chatgpt', model: '' }).then(setS).catch(() => undefined);
        }
      }).catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(id);
  }, [waiting, call]);

  if (!s) return <small>…</small>;
  const p = s.providers.find((x) => x.id === s.provider);
  const plan = s.chatgpt;
  const isPlan = s.provider === 'chatgpt';
  const pick = (provider: string) => {
    setS({ ...s, provider, model: '', base: '' });
    setModels([]);
    setKey('');
    setNote('');
  };
  const fail = (e: unknown) => setNote(`${T.bad}: ${(e as Error).message}`);

  const save = async () => {
    setNote(T.saving);
    const d = await call('', 'POST', { provider: s.provider, model: s.model, base: s.base, api_key: key });
    setS(d);
    setKey('');
    setNote(T.done);
  };
  const test = async () => {
    await save();
    setNote(T.testing);
    const d = await call('/test', 'POST', {});
    setNote(d.ok ? `${T.ok} (${d.seconds} s)` : `${T.bad}: ${d.why}`);
  };
  const list = async () => {
    setNote('…');
    if (key || s.provider === 'custom') await save();
    try {
      setModels((await call(`/models?provider=${s.provider}`)).models);
      setNote('');
    } catch (e) {
      setNote(`${T.noList}: ${(e as Error).message}`);
    }
  };
  const signIn = (another = false) =>
    call(`/chatgpt?another_account=${another}`, 'POST', {}).then((chatgpt) => setS({ ...s, chatgpt })).catch(fail);
  const signOut = () =>
    call('/chatgpt', 'DELETE').then((d) => {
      setS({ ...s, chatgpt: d });
      setNote(d.confirmed ? '' : T.revoked);
    }).catch(fail);

  const options = (ids: Provider[]) => ids.map((x) => <option key={x.id} value={x.id}>{x.label}{x.has_key ? ' ✓' : ''}</option>);
  const usable = !isPlan || plan.connected;

  return (
    <>
      <label>
        {T.ai}
        <select value={s.provider} onChange={(e) => pick(e.target.value)}>
          <option value="">{T.free}</option>
          <optgroup label={T.plan}><option value="chatgpt">ChatGPT{plan.connected ? ' ✓' : ''}</option></optgroup>
          <optgroup label={T.keys}>{options(s.providers.filter((x) => x.id !== 'chatgpt' && !LOCAL.includes(x.id)))}</optgroup>
          <optgroup label={T.local}>{options(s.providers.filter((x) => LOCAL.includes(x.id)))}</optgroup>
        </select>
      </label>

      {isPlan && (
        <>
          <small>{T.planNote}</small>
          {plan.connected ? (
            <>
              <small>
                {T.using}{plan.email && ` · ${plan.email}`} · <a href={plan.usage_page} target="_blank" rel="noreferrer">{T.manage}</a>
              </small>
              <div style={row}>
                <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void signIn(true)}>{T.other}</button>
                <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void signOut()}>{T.out}</button>
              </div>
            </>
          ) : (
            <>
              <button type="button" className="jv-reset" style={{ background: '#fff', color: '#000', fontWeight: 600 }} onClick={() => void signIn()}>
                Continue with ChatGPT
              </button>
              {waiting && <small>{T.waiting}</small>}
              {plan.error && (
                <>
                  <small>{T.errors[plan.error] ?? T.errors.failed}</small>
                  {plan.error === 'other_account' && (
                    <button type="button" className="jv-reset" onClick={() => void signIn(true)}>{T.other}</button>
                  )}
                </>
              )}
            </>
          )}
        </>
      )}

      {s.provider === 'custom' && (
        <label>
          {T.address}
          <input value={s.base} placeholder="https://…/v1" onChange={(e) => setS({ ...s, base: e.target.value })} />
        </label>
      )}
      {p?.needs_key && (
        <label>
          {T.key}
          <input type="password" autoComplete="off" value={key} placeholder={p.has_key ? T.saved : ''} onChange={(e) => setKey(e.target.value)} />
          {p.key_page && <small><a href={p.key_page} target="_blank" rel="noreferrer">{T.get}</a></small>}
        </label>
      )}

      {s.provider && usable && (
        <>
          <label>
            {T.model}
            <input list="ultron-models" value={s.model} placeholder={p?.model ? `${T.auto}: ${p.model}` : isPlan ? T.auto : T.type}
              onChange={(e) => setS({ ...s, model: e.target.value.trim() })} />
            <datalist id="ultron-models">{models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</datalist>
          </label>
          {models.length > 0 ? (
            <select aria-label={T.model} value={models.some((m) => m.id === s.model) ? s.model : ''} onChange={(e) => setS({ ...s, model: e.target.value })}>
              <option value="">{T.auto}</option>
              {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
            </select>
          ) : (
            <button type="button" className="jv-reset" onClick={() => void list().catch(fail)}>{T.list}</button>
          )}
        </>
      )}

      {usable && (
        <div style={row}>
          <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void save().catch(fail)}>{T.save}</button>
          <button type="button" className="jv-reset" style={{ flex: 1 }} onClick={() => void test().catch(fail)}>{T.test}</button>
        </div>
      )}
      {note && <small>{note}</small>}

      {welcome && (
        <div role="dialog" aria-label={T.welcome} style={{ border: '1px solid currentColor', borderRadius: 10, padding: 12, display: 'grid', gap: 8 }}>
          <strong>{T.welcome}</strong>
          <small>{T.welcomeText}</small>
          <button type="button" className="jv-reset" onClick={() => { localStorage.setItem('ultron-plan-welcome', '1'); setWelcome(false); }}>{T.got}</button>
        </div>
      )}
    </>
  );
}
