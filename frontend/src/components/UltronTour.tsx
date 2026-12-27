import { useEffect, useRef, useState } from 'react';
import { Check, Mic, Square } from 'lucide-react';
import { authHeaders } from '../lib/api';
import type { UiLang } from '../lib/i18n';
import { UltronBrain } from './UltronBrain';

/** First-run tour of the Ultron window; step VOICE records the owner's voiceprint. */
export const VOICE = 5;
const MAX_MS = 10000;

type Clip = { blob: Blob; secs: number };
type Voice = { lines: string[]; enrolled: boolean } | null;

type Copy = {
  steps: string[]; count: (n: number, of: number) => string;
  welcome: [string, string, string]; aiTitle: string; ai: string;
  talk: string; talking: string[]; can: string; skills: Array<[string, string, string]>;
  screen: string; around: string[]; ready: string; try: string; tries: string[]; start: string;
  later: string; skip: string; back: string; next: string; finish: string;
  voice: string; known: string; read: string; short: string; learning: string; learned: string; forgot: string;
  noMic: string; noSave: string; stopRec: string; again: string; record: string; recording: string; save: string; reset: string;
};

const COPY: Record<UiLang, Copy> = {
  en: {
    steps: ['Welcome', 'AI', 'Talking', 'What I can do', 'Your screen', 'Your voice', 'Ready'],
    count: (n, of) => `Step ${n} of ${of}`,
    welcome: ["I'm Ultron", 'Your assistant on this PC. I answer questions, run your PC, read your mail and set reminders, all by voice, in English, Chinese, Japanese or Spanish.', 'This takes about two minutes: choose an AI, then teach me your voice so I only take orders from you.'],
    aiTitle: 'Choose my AI', ai: 'I already work with a small free AI on this PC. A bigger one is much smarter: sign in with your ChatGPT plan, or paste an API key. You can change this any time in Settings.',
    talk: 'Talking to me',
    talking: ['Start with “Ultron”, then ask. For a while after I answer, just keep talking.', 'Press Space or click the orb to turn listening on and off.', 'Talk over me, or say “stop”, and I stop talking and working.', 'Prefer typing? Use the box at the bottom.', 'Anything that sends, deletes, pays or posts waits for your “yes”.'],
    can: 'What I can do',
    skills: [
      ['Everyday', 'Weather, web search, reminders, your calendar, a morning brief', '“Ultron, remind me at 6 to call mom”'],
      ['Your PC', 'Opens apps and sites, clicks and types in the background, volume, files', '“Ultron, open Notepad and write hello”'],
      ['Mail', 'Reads unread Gmail and drafts replies; nothing is sent until you say yes', '“Ultron, any new email?”'],
      ['Screen', 'Reads what is on your screen, on this PC only', '“Ultron, what is on my screen?”'],
      ['Memory', 'Remembers facts you tell it, recalls or forgets them', '“Ultron, remember I live in Osaka”'],
    ],
    screen: 'Your screen',
    around: ['Left: the transcript of what we said.', 'Right: your PC, what I am doing, and the self test. Click a title to fold it.', 'Beside the orb at the bottom right of your desktop: a bar that says what I do in the background.', 'Top right: everything I did, and Settings. You can replay this tour there.'],
    ready: "You're set", try: 'Try saying:', tries: ["“Ultron, what's the weather?”", '“Ultron, open the calculator.”', '“Ultron, remind me in ten minutes to stretch.”'], start: 'Press Space to start listening.',
    later: 'Later', skip: 'Skip setup', back: 'Back', next: 'Next', finish: 'Finish',
    voice: 'Your voice', known: 'I already know your voice. Record again to replace it.', read: 'Read each sentence out loud in your normal voice. I use them to tell you apart from my own voice, videos and other people. They stay on this PC.',
    short: 'That was too short. Press record, read the whole sentence, then stop.', learning: 'Learning your voice…', learned: 'Done. From now on I only take orders from your voice.', forgot: 'Forgotten. I answer any voice until you record again.',
    noMic: 'Microphone unavailable', noSave: "Couldn't save it", stopRec: 'Stop recording', again: 'Record again', record: 'Record', recording: 'Recording · click to stop', save: 'Save as my voice', reset: 'Reset my voice',
  },
  zh: {
    steps: ['欢迎', '选 AI', '怎么说话', '我能做什么', '看懂界面', '你的声音', '完成'],
    count: (n, of) => `第 ${n} 步，共 ${of} 步`,
    welcome: ['我是奥创', '这台电脑上的助手。回答问题、操作电脑、看邮件、设提醒，动口就行。中文、英文、日文、西班牙语都能说。', '大约两分钟：先选一个 AI，再让我认识你的声音，这样我只听你的。'],
    aiTitle: '选一个 AI', ai: '我现在已经能用本机的免费小模型。换大一点的会聪明很多：用 ChatGPT 套餐登录，或者粘贴 API 密钥。以后随时能在设置里换。',
    talk: '怎么跟我说话',
    talking: ['先叫「奥创」或「Ultron」，再说要做什么。我回答后的一小段时间里，直接接着说就行。', '按空格键或点中间的圆球，开关聆听。', '直接打断我，或者说「停」，我就停止说话、停止操作。', '不想说话，就在底部打字。', '凡是发送、删除、付款、发布，都会先等你说「可以」。'],
    can: '我能做什么',
    skills: [
      ['日常', '天气、上网查、提醒、日历、早间简报', '「奥创，六点提醒我打电话给妈妈」'],
      ['电脑', '打开软件和网站，在后台点击和打字，调音量，找文件', '「奥创，打开记事本，写你好」'],
      ['邮件', '看 Gmail 未读邮件、写回复草稿；你同意才发', '「奥创，有新邮件吗？」'],
      ['屏幕', '看懂屏幕上的内容，只在这台电脑上处理', '「奥创，屏幕上是什么？」'],
      ['记忆', '记住你告诉我的事，也能忘掉', '「奥创，记住我住在大阪」'],
    ],
    screen: '看懂界面',
    around: ['左边：我们说过的话。', '右边：电脑状态、我在做什么、自检。点标题可以折叠。', '桌面右下角圆球旁边：一条信息条，写着我在后台做什么。', '右上角：我做过的所有事，还有设置。这个引导可以在设置里重看。'],
    ready: '好了，可以用了', try: '试着说：', tries: ['「奥创，今天天气怎么样？」', '「奥创，打开计算器。」', '「奥创，十分钟后提醒我活动一下。」'], start: '按空格键开始聆听。',
    later: '以后再说', skip: '跳过', back: '上一步', next: '下一步', finish: '完成',
    voice: '你的声音', known: '我已经认识你的声音。重新录音会替换它。', read: '用平常的声音念出每一句。我靠它分清你、我自己的声音、视频和别人。录音只留在这台电脑。',
    short: '太短了。按录音，念完整句，再按停止。', learning: '正在记住你的声音…', learned: '好了。从现在起我只听你的声音。', forgot: '已忘记。重新录音之前，谁说话我都会回应。',
    noMic: '用不了麦克风', noSave: '没能保存', stopRec: '停止录音', again: '重新录', record: '录音', recording: '正在录音 · 点一下停止', save: '保存为我的声音', reset: '清除我的声音',
  },
  ja: {
    steps: ['ようこそ', 'AI', '話し方', 'できること', '画面の見方', 'あなたの声', '完了'],
    count: (n, of) => `ステップ ${n} / ${of}`,
    welcome: ['ウルトロンです', 'この PC のアシスタントです。質問への回答、PC の操作、メールの確認、リマインダーを声だけで。日本語、英語、中国語、スペイン語で話せます。', '2 分ほどで終わります。AI を選び、あなたの声を覚えさせてください。あなたの指示だけに従います。'],
    aiTitle: 'AI を選ぶ', ai: 'この PC の無料の小さな AI で、もう動きます。大きな AI はずっと賢くなります。ChatGPT プランでログインするか、API キーを貼り付けてください。設定からいつでも変えられます。',
    talk: '話し方',
    talking: ['「ウルトロン」と呼んでから頼んでください。返事のあとしばらくは、そのまま続けて話せます。', 'スペースキーか中央の球で、聞き取りをオン・オフ。', '話をさえぎるか「止めて」と言えば、話も操作も止めます。', '入力したいときは下の欄へ。', '送信、削除、支払い、投稿は、必ず「はい」を待ちます。'],
    can: 'できること',
    skills: [
      ['日常', '天気、検索、リマインダー、カレンダー、朝のまとめ', '「ウルトロン、6 時に母に電話とリマインドして」'],
      ['PC', 'アプリやサイトを開く、裏でクリックや入力、音量、ファイル', '「ウルトロン、メモ帳を開いてこんにちはと書いて」'],
      ['メール', 'Gmail の未読を読み、返信の下書きを作成。送信は確認後', '「ウルトロン、新しいメールは？」'],
      ['画面', '画面の内容を読む。処理はこの PC の中だけ', '「ウルトロン、画面に何がある？」'],
      ['記憶', '伝えたことを覚え、忘れることもできる', '「ウルトロン、大阪に住んでいると覚えて」'],
    ],
    screen: '画面の見方',
    around: ['左：会話の記録。', '右：PC の状態、今していること、自己診断。見出しを押すとたためます。', 'デスクトップ右下の球の横：裏で何をしているかを示すバー。', '右上：これまでの操作と設定。この案内は設定からもう一度見られます。'],
    ready: '準備完了です', try: 'こう言ってみてください：', tries: ['「ウルトロン、今日の天気は？」', '「ウルトロン、電卓を開いて。」', '「ウルトロン、10 分後に休憩とリマインドして。」'], start: 'スペースキーで聞き取りを始めます。',
    later: 'あとで', skip: 'スキップ', back: '戻る', next: '次へ', finish: '完了',
    voice: 'あなたの声', known: 'あなたの声は覚えています。録音し直すと置き換わります。', read: 'ふだんの声で一文ずつ読んでください。私の声、動画、ほかの人と聞き分けるために使います。録音はこの PC の中だけに残ります。',
    short: '短すぎます。録音を押し、文を最後まで読んでから止めてください。', learning: '声を覚えています…', learned: '完了。これからはあなたの声だけに従います。', forgot: '忘れました。録音し直すまで、誰の声にも応えます。',
    noMic: 'マイクを使えません', noSave: '保存できませんでした', stopRec: '録音を止める', again: '録音し直す', record: '録音', recording: '録音中 · クリックで停止', save: '自分の声として保存', reset: '声をリセット',
  },
  es: {
    steps: ['Bienvenida', 'IA', 'Cómo hablarme', 'Qué sé hacer', 'La pantalla', 'Su voz', 'Listo'],
    count: (n, of) => `Paso ${n} de ${of}`,
    welcome: ['Soy Ultron', 'Su asistente en este PC. Respondo preguntas, manejo el PC, leo el correo y pongo recordatorios, todo por voz, en español, inglés, chino o japonés.', 'Son unos dos minutos: elija una IA y enséñeme su voz, para que solo le obedezca a usted.'],
    aiTitle: 'Elija mi IA', ai: 'Ya funciono con una IA pequeña y gratuita en este PC. Una más grande es mucho más lista: entre con su plan de ChatGPT o pegue una clave API. Puede cambiarla cuando quiera en Ajustes.',
    talk: 'Cómo hablarme',
    talking: ['Diga «Ultron» y luego lo que quiera. Tras mi respuesta puede seguir hablando un rato sin repetirlo.', 'Pulse Espacio o la esfera para activar o desactivar la escucha.', 'Interrúmpame o diga «para» y dejo de hablar y de actuar.', '¿Prefiere escribir? Use el cuadro de abajo.', 'Enviar, borrar, pagar o publicar siempre espera su «sí».'],
    can: 'Qué sé hacer',
    skills: [
      ['Día a día', 'Tiempo, búsquedas, recordatorios, calendario, resumen matinal', '«Ultron, recuérdame a las 6 llamar a mamá»'],
      ['Su PC', 'Abre programas y webs, hace clic y escribe en segundo plano, volumen, archivos', '«Ultron, abre el Bloc de notas y escribe hola»'],
      ['Correo', 'Lee el Gmail sin leer y redacta respuestas; nada se envía sin su sí', '«Ultron, ¿hay correo nuevo?»'],
      ['Pantalla', 'Lee lo que hay en pantalla, solo en este PC', '«Ultron, ¿qué hay en mi pantalla?»'],
      ['Memoria', 'Recuerda lo que le diga y también lo olvida', '«Ultron, recuerda que vivo en Madrid»'],
    ],
    screen: 'La pantalla',
    around: ['Izquierda: lo que hemos dicho.', 'Derecha: su PC, lo que hago y la autocomprobación. Pulse un título para plegarlo.', 'Junto a la esfera, abajo a la derecha del escritorio: una barra que dice qué hago en segundo plano.', 'Arriba a la derecha: todo lo que hice y los Ajustes. Allí puede repetir esta guía.'],
    ready: 'Todo listo', try: 'Pruebe a decir:', tries: ['«Ultron, ¿qué tiempo hace?»', '«Ultron, abre la calculadora.»', '«Ultron, recuérdame estirarme en diez minutos.»'], start: 'Pulse Espacio para empezar a escuchar.',
    later: 'Más tarde', skip: 'Omitir', back: 'Atrás', next: 'Siguiente', finish: 'Terminar',
    voice: 'Su voz', known: 'Ya conozco su voz. Grabe de nuevo para sustituirla.', read: 'Lea cada frase con su voz normal. Las uso para distinguirle de mi propia voz, de vídeos y de otras personas. Se quedan en este PC.',
    short: 'Demasiado corto. Pulse grabar, lea la frase entera y pare.', learning: 'Aprendiendo su voz…', learned: 'Hecho. A partir de ahora solo obedezco su voz.', forgot: 'Olvidada. Respondo a cualquiera hasta que grabe de nuevo.',
    noMic: 'Micrófono no disponible', noSave: 'No se pudo guardar', stopRec: 'Parar', again: 'Grabar de nuevo', record: 'Grabar', recording: 'Grabando · pulse para parar', save: 'Guardar como mi voz', reset: 'Borrar mi voz',
  },
};

export function UltronTour({ start, lang, onClose }: { start: number; lang: UiLang; onClose: () => void }) {
  const [step, setStep] = useState(start);
  const [voice, setVoice] = useState<Voice>(null);
  useEffect(() => {
    fetch('/v1/ultron/voice', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setVoice(d))
      .catch(() => undefined);
  }, []);
  const T = COPY[lang];
  const last = step === T.steps.length - 1;
  // Skipping or finishing without a voiceprint still asks for one (it's what keeps
  // Ultron from obeying its own voice, videos and other people). "Later" on that step closes.
  const close = () => (voice && !voice.enrolled && step !== VOICE ? setStep(VOICE) : onClose());
  const list = (items: string[]) => <ul>{items.map((x) => <li key={x}>{x}</li>)}</ul>;
  return (
    <div className="jv-scrim jv-tour-scrim">
      <section className="jv-panel jv-tour" role="dialog" aria-modal="true" aria-label={T.steps[step]}>
        <div className="jv-tour-dots" aria-hidden>
          {T.steps.map((s, i) => <span key={s} className={i === step ? 'on' : i < step ? 'done' : ''} />)}
        </div>
        <small className="jv-tour-count">{T.count(step + 1, T.steps.length)} · {T.steps[step]}</small>
        {step === 0 && <><h2>{T.welcome[0]}</h2><p>{T.welcome[1]}</p><p>{T.welcome[2]}</p></>}
        {step === 1 && <><h2>{T.aiTitle}</h2><p>{T.ai}</p><div className="jv-form"><UltronBrain lang={lang} /></div></>}
        {step === 2 && <><h2>{T.talk}</h2>{list(T.talking)}</>}
        {step === 3 && (
          <>
            <h2>{T.can}</h2>
            <dl className="jv-skills">
              {T.skills.map(([name, what, ex]) => (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{what}<small>{ex}</small></dd>
                </div>
              ))}
            </dl>
          </>
        )}
        {step === 4 && <><h2>{T.screen}</h2>{list(T.around)}</>}
        {step === VOICE && <VoiceSetup T={T} voice={voice} setVoice={setVoice} />}
        {last && <><h2>{T.ready}</h2><p>{T.try}</p>{list(T.tries)}<p>{T.start}</p></>}
        <footer className="jv-tour-foot">
          {!last && <button className="jv-reset" onClick={step === VOICE ? onClose : close}>{step === VOICE ? T.later : T.skip}</button>}
          <span />
          {step > 0 && <button className="jv-reset" onClick={() => setStep(step - 1)}>{T.back}</button>}
          <button className="jv-reset jv-go" onClick={() => (last ? close() : setStep(step + 1))} autoFocus>
            {last ? T.finish : T.next}
          </button>
        </footer>
      </section>
    </div>
  );
}

function VoiceSetup({ T, voice, setVoice }: { T: Copy; voice: Voice; setVoice: (v: Voice) => void }) {
  const lines = voice?.lines ?? [];
  const enrolled = !!voice?.enrolled;
  const setEnrolled = (e: boolean) => setVoice({ lines, enrolled: e });
  const [clips, setClips] = useState<(Clip | null)[]>([null, null, null]);
  const [rec, setRec] = useState<number | null>(null); // line being recorded
  const [secs, setSecs] = useState(0);
  const [status, setStatus] = useState('');
  const recRef = useRef<{ r: MediaRecorder; stream: MediaStream; t0: number; timer: number } | null>(null);

  useEffect(() => () => recRef.current?.stream.getTracks().forEach((t) => t.stop()), []);

  const stop = () => recRef.current?.r.state === 'recording' && recRef.current.r.stop();

  const record = async (i: number) => {
    if (rec !== null) return stop();
    setStatus('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const r = new MediaRecorder(stream);
      const parts: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && parts.push(e.data);
      const t0 = performance.now();
      r.onstop = () => {
        clearInterval(recRef.current?.timer);
        stream.getTracks().forEach((t) => t.stop());
        const s = (performance.now() - t0) / 1000;
        recRef.current = null;
        setRec(null);
        if (s < 1.5) return setStatus(T.short);
        setClips((c) => c.map((x, j) => (j === i ? { blob: new Blob(parts, { type: r.mimeType }), secs: s } : x)));
      };
      r.start();
      const timer = window.setInterval(() => {
        const ms = performance.now() - t0;
        setSecs(ms / 1000);
        if (ms > MAX_MS) r.stop();
      }, 100);
      recRef.current = { r, stream, t0, timer };
      setSecs(0);
      setRec(i);
    } catch (e) {
      setStatus(`${T.noMic}: ${(e as Error).message}`);
    }
  };

  const save = async () => {
    const form = new FormData();
    clips.forEach((c, i) => c && form.append(`clip${i}`, c.blob, `clip${i}.webm`));
    setStatus(T.learning);
    try {
      const r = await fetch('/v1/ultron/voice', { method: 'POST', headers: authHeaders(), body: form });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
      setEnrolled(true);
      setClips([null, null, null]);
      setStatus(T.learned);
    } catch (e) {
      setStatus(`${T.noSave}: ${(e as Error).message}`);
    }
  };

  const forget = async () => {
    await fetch('/v1/ultron/voice', { method: 'DELETE', headers: authHeaders() }).catch(() => undefined);
    setEnrolled(false);
    setStatus(T.forgot);
  };

  const next = clips.findIndex((c) => !c);
  return (
    <>
      <h2>{T.voice}</h2>
      <p>
        {enrolled ? T.known : T.read}
      </p>
      <ol className="jv-voice">
        {(lines.length ? lines : ['…', '…', '…']).map((line, i) => (
          <li key={i} className={rec === i ? 'rec' : clips[i] ? 'ok' : i === next ? 'next' : ''}>
            <span className="jv-voice-line">“{line}”</span>
            <button
              className="jv-icon"
              onClick={() => void record(i)}
              disabled={!lines.length || (rec !== null && rec !== i)}
              aria-label={rec === i ? T.stopRec : clips[i] ? T.again : T.record}
            >
              {rec === i ? <Square size={16} /> : clips[i] ? <Check size={16} /> : <Mic size={16} />}
            </button>
            {rec === i && <small className="jv-voice-rec">● {T.recording} · {secs.toFixed(1)} s</small>}
          </li>
        ))}
      </ol>
      <div className="jv-voice-actions">
        <button className="jv-reset jv-go" onClick={() => void save()} disabled={next !== -1 || rec !== null}>
          {T.save}
        </button>
        {enrolled && <button className="jv-reset" onClick={() => void forget()}>{T.reset}</button>}
      </div>
      <p className="jv-voice-status" role="status">{status}</p>
    </>
  );
}
