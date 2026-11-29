'use client';

import { useEffect, useMemo, useState } from 'react';
import { CircleAlert, Loader2, Plus, RotateCcw, Save, Trash2 } from 'lucide-react';

export type Issue = { table: string; row: string; level: 'error' | 'warning'; message: string };
export type EditableTable = {
  name: string; title: string; layer: string; file: string;
  columns: string[]; key: string[]; required: string[]; rows: Record<string, string>[];
};

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

/** Grid editor for one ontology CSV. Saving sends the whole table; the server refuses broken references. */
export default function TableEditor({ table, issues, onSaved, note }: {
  table: EditableTable; issues: Issue[]; onSaved: () => void; note?: string;
}) {
  const [rows, setRows] = useState(table.rows);
  const [serverIssues, setServerIssues] = useState<Issue[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [filter, setFilter] = useState('');

  useEffect(() => { setRows(table.rows); setServerIssues(null); }, [table]);

  const dirty = useMemo(() => JSON.stringify(rows) !== JSON.stringify(table.rows), [rows, table.rows]);
  const shown = (serverIssues ?? issues).filter(i => i.table === table.name);
  const badRows = new Set(shown.filter(i => i.level === 'error').map(i => Number(i.row) - 1));
  const visible = rows.map((r, i) => [r, i] as const)
    .filter(([r]) => !filter || Object.values(r).some(v => v.toLowerCase().includes(filter.toLowerCase())));

  const edit = (i: number, col: string, value: string) => setRows(rs => rs.map((r, j) => (j === i ? { ...r, [col]: value } : r)));
  const addRow = () => setRows(rs => [...rs, Object.fromEntries(table.columns.map(c => [c, '']))]);
  const removeRow = (i: number) => setRows(rs => rs.filter((_, j) => j !== i));

  const save = async () => {
    setSaving(true); setMessage('');
    try {
      const resp = await fetch(`${BACKEND}/api/ontology/tables/${table.name}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ columns: table.columns, rows }),
      });
      const body = await resp.json();
      if (resp.status === 422) { setServerIssues(body.detail.issues); setMessage(body.detail.message); return; }
      if (!resp.ok) throw new Error(body.detail ?? resp.statusText);
      setServerIssues(null); setMessage(`저장함 · ${table.file}`);
      onSaved();
    } catch (e) { setMessage(String(e)); } finally { setSaving(false); }
  };

  return (
    <section className="rounded-lg border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">{table.title} <span className="font-normal text-slate-400">{table.file} · {rows.length}행</span></h3>
          {note && <p className="mt-0.5 text-xs text-slate-500">{note}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input value={filter} onChange={e => setFilter(e.target.value)} placeholder="필터"
            className="w-32 rounded-md border border-slate-200 px-2 py-1 text-xs focus:border-indigo-400 focus:outline-none" />
          <button onClick={addRow} className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-700 hover:bg-slate-50"><Plus size={12} /> 행 추가</button>
          <button onClick={() => { setRows(table.rows); setServerIssues(null); setMessage(''); }} disabled={!dirty}
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40"><RotateCcw size={12} /> 되돌리기</button>
          <button onClick={save} disabled={!dirty || saving}
            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-40">
            {saving ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />} 저장
          </button>
        </div>
      </div>

      {(message || shown.length > 0) && (
        <div className="space-y-1 border-b border-slate-100 px-4 py-2">
          {message && <p className="text-xs font-medium text-slate-700">{message}</p>}
          {shown.map((i, n) => (
            <p key={n} className={`flex items-start gap-1.5 text-xs ${i.level === 'error' ? 'text-rose-700' : 'text-amber-700'}`}>
              <CircleAlert size={12} className="mt-0.5 shrink-0" /> {i.row && `${i.row}행: `}{i.message}
            </p>
          ))}
        </div>
      )}

      <div className="max-h-[480px] overflow-auto">
        <table className="w-full border-collapse text-xs">
          <thead className="sticky top-0 z-10 bg-slate-50 text-left text-slate-500">
            <tr>
              <th className="w-8 px-2 py-1.5 font-medium">#</th>
              {table.columns.map(c => (
                <th key={c} className="whitespace-nowrap px-1 py-1.5 font-medium">
                  {c}{table.required.includes(c) && <span className="text-rose-500">*</span>}
                </th>
              ))}
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {visible.map(([r, i]) => (
              <tr key={i} className={`border-t border-slate-100 ${badRows.has(i) ? 'bg-rose-50' : ''}`}>
                <td className="px-2 text-slate-400">{i + 1}</td>
                {table.columns.map(c => (
                  <td key={c} className="px-0.5 py-0.5">
                    <input value={r[c] ?? ''} onChange={e => edit(i, c, e.target.value)}
                      className={`w-full min-w-[88px] rounded border border-transparent bg-transparent px-1.5 py-1 text-slate-800 hover:border-slate-200 focus:border-indigo-400 focus:bg-white focus:outline-none ${table.key.includes(c) ? 'font-medium' : ''}`}
                      size={Math.min(Math.max((r[c] ?? '').length, 8), 36)} />
                  </td>
                ))}
                <td className="px-1">
                  <button onClick={() => removeRow(i)} aria-label={`${i + 1}행 삭제`} className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"><Trash2 size={12} /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
