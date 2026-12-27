import { useState } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

const cell = { border: '1px solid rgba(128, 200, 255, .25)', padding: '4px 6px', verticalAlign: 'top' } as const;
const STYLED: Components = {
  table: ({ children }) => <table style={{ borderCollapse: 'collapse', fontSize: 12, margin: '6px 0' }}>{children}</table>,
  th: ({ children }) => <th style={{ ...cell, textAlign: 'left' }}>{children}</th>,
  td: ({ children }) => <td style={cell}>{children}</td>,
  ul: ({ children }) => <ul style={{ listStyle: 'disc', paddingLeft: 18 }}>{children}</ul>,
  li: ({ children }) => <li style={{ margin: '4px 0' }}>{children}</li>,
};

/** What Ultron may do, asks first and refuses (src/ultron/permissions.zh.md), one section at a time. */
export function UltronPermissions() {
  const [parts, setParts] = useState<Array<{ title: string; body: string }>>([]);
  const [note, setNote] = useState('');

  const load = () => {
    if (parts.length) return;
    setNote('…');
    fetch(`${hub()}/v1/ultron/permissions`, { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: { text: string }) => {
        setParts(
          d.text.split(/^## \w+ \| /m).slice(1).map((s) => {
            const end = s.indexOf('\n');
            return { title: s.slice(0, end), body: s.slice(end) };
          }),
        );
        setNote('');
      })
      .catch((e: Error) => setNote(`读不到说明（${e.message}）`));
  };

  return (
    <details onToggle={(e) => e.currentTarget.open && load()}>
      <summary style={{ cursor: 'pointer' }}>能做什么、先问什么、拒绝什么</summary>
      {note && <small>{note}</small>}
      {parts.map((p) => (
        <details key={p.title} style={{ margin: '8px 0 0 8px' }}>
          <summary style={{ cursor: 'pointer' }}>{p.title}</summary>
          <div style={{ fontSize: 12, lineHeight: 1.6, overflowX: 'auto', textTransform: 'none', letterSpacing: 0 }}>
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={STYLED}>{p.body}</ReactMarkdown>
          </div>
        </details>
      ))}
    </details>
  );
}
