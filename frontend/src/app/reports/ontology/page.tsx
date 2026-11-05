'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, CircleAlert, GitBranch, Loader2, RefreshCw } from 'lucide-react';
import OntologyMap, { RELATIONS, RelationSwatch } from '@/components/OntologyMap';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Mechanism = { id: string; name: string; driver: string; direction: string; description: string; pattern_ids: string[]; chains: number };
type LinkRow = { source: string; target: string; relation: string; rationale: string; pattern_ids: string[] };
type Trigger = { series: string; target: string; condition: string; threshold: number; patterns: string[]; heuristics: string[]; note?: string };
type ModelRow = Record<string, string>;
type Ontology = {
  generated_at?: string; model?: string; mechanisms: Mechanism[]; links: LinkRow[];
  heuristics: { id: string; mechanism_ids: string[] }[]; triggers: Trigger[]; models: ModelRow[]; warnings: string[];
  pattern_names?: Record<string, { name: string; chains: number; causal_path: string }>; heuristic_rules?: Record<string, string>;
};

const DRIVER: Record<string, string> = {
  demand_market: '시장 수요', cost_macro: '비용·거시', ev_policy: '전기차·정책',
  production_supply: '생산·공급', product_mix: '제품·차종',
};
const DIRECTION: Record<string, { label: string; cls: string }> = {
  up: { label: '▲ 증가', cls: 'bg-emerald-50 text-emerald-800' },
  down: { label: '▼ 감소', cls: 'bg-rose-50 text-rose-800' },
  mixed: { label: '◆ 혼재', cls: 'bg-amber-50 text-amber-900' },
};
const CONDITION: Record<string, string> = {
  below: '<', above: '>', yoy_below: '전년 대비 <', yoy_above: '전년 대비 >', mom_below: '전월 대비 <', mom_above: '전월 대비 >',
};

function LinkLine({ link, other, names, incoming }: { link: LinkRow; other: string; names: Record<string, string>; incoming?: boolean }) {
  const rel = RELATIONS[link.relation] ?? RELATIONS.causes;
  return (
    <li className="text-xs leading-relaxed text-slate-600">
      {incoming
        ? <><a href={`#${other}`} className="font-medium text-slate-800 hover:underline">{other} {names[other]}</a> <RelationSwatch relation={link.relation} /> <span className="text-slate-800">[{rel.label}]</span> 이 메커니즘</>
        : <>이 메커니즘 <RelationSwatch relation={link.relation} /> <span className="text-slate-800">[{rel.label}]</span> <a href={`#${other}`} className="font-medium text-slate-800 hover:underline">{other} {names[other]}</a></>}
      <span className="text-slate-500">: {link.rationale}</span>
      {link.pattern_ids.length > 0 && <span className="text-slate-400"> ({link.pattern_ids.join(', ')})</span>}
    </li>
  );
}

export default function OntologyPage() {
  const [data, setData] = useState<Ontology | null>(null);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);

  const load = () => fetch(`${BACKEND}/api/ontology`).then(r => r.json()).then(setData).catch(e => setError(String(e)));
  useEffect(() => { load(); }, []);

  const rebuild = async () => {
    setRunning(true); setError('');
    try {
      const resp = await fetch(`${BACKEND}/api/ontology/run`, { method: 'POST' });
      if (!resp.ok) throw new Error((await resp.json()).detail ?? resp.statusText);
      await load();
    } catch (e) { setError(String(e)); } finally { setRunning(false); }
  };

  const names = useMemo(() => Object.fromEntries((data?.mechanisms ?? []).map(m => [m.id, m.name])), [data]);
  const rulesBy = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const h of data?.heuristics ?? []) for (const m of h.mechanism_ids) (out[m] ??= []).push(h.id);
    return out;
  }, [data]);
  const mechanismOf = useMemo(() => Object.fromEntries((data?.mechanisms ?? []).flatMap(m => m.pattern_ids.map(p => [p, m.id]))), [data]);
  const drivers = Object.keys(DRIVER).filter(d => data?.mechanisms.some(m => m.driver === d));

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link href="/reports/causal" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 인과 논리 정리</Link>
          <span className="inline-flex items-center gap-2 text-sm font-semibold"><GitBranch size={16} className="text-indigo-600" /> 인과 온톨로지</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-6 px-5 py-6">
        <section className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white p-4 text-sm">
          {data ? (
            <span className="text-slate-600">
              메커니즘 {data.mechanisms.length} · 연결 {data.links.length} · 트리거 {data.triggers.length} · 차종 {data.models.length}
              {data.generated_at && <> · 생성 {data.generated_at.slice(0, 16).replace('T', ' ')} ({data.model})</>}
            </span>
          ) : <Loader2 size={16} className="animate-spin text-slate-400" />}
          <button onClick={rebuild} disabled={running}
            className="ml-auto inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50">
            {running ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} 메커니즘 다시 만들기
          </button>
          <p className="w-full text-xs text-slate-500">
            패턴(P#)을 메커니즘(M#)으로 묶고 그 사이의 인과 연결을 정리한 것입니다. 페르소나는 답변의 &lsquo;인과 경로&rsquo;를 이 연결을 따라 만듭니다.
            트리거와 차종 속성은 <code>data/ontology/</code>의 CSV를 직접 고칩니다.
          </p>
        </section>

        {[...(data?.warnings ?? []), ...(error ? [error] : [])].map(w => (
          <div key={w} className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><CircleAlert size={15} /> {w}</div>
        ))}

        {data && data.mechanisms.length === 0 && (
          <div className="rounded-lg border border-slate-200 bg-white p-6 text-sm text-slate-600">아직 메커니즘이 없습니다. &lsquo;메커니즘 다시 만들기&rsquo;를 누르세요.</div>
        )}

        {data && data.mechanisms.length > 0 && (
          <OntologyMap mechanisms={data.mechanisms} links={data.links} patternNames={data.pattern_names} />
        )}

        {drivers.map(driver => (
          <section key={driver} className="space-y-3">
            <h2 className="text-sm font-semibold text-slate-700">{DRIVER[driver]}</h2>
            {data!.mechanisms.filter(m => m.driver === driver).map(m => {
              const out = data!.links.filter(l => l.source === m.id);
              const inc = data!.links.filter(l => l.target === m.id);
              return (
                <article key={m.id} id={m.id} className="scroll-mt-4 rounded-lg border border-slate-200 bg-white p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-xs font-semibold text-indigo-700">{m.id}</span>
                    <h3 className="font-semibold">{m.name}</h3>
                    <span className={`rounded px-1.5 py-0.5 text-xs ${DIRECTION[m.direction]?.cls ?? ''}`}>{DIRECTION[m.direction]?.label ?? m.direction}</span>
                    <span className="text-xs text-slate-500">chain {m.chains}</span>
                    {(rulesBy[m.id] ?? []).map(h => (
                      <span key={h} title={data!.heuristic_rules?.[h]} className="cursor-help rounded bg-violet-50 px-1.5 py-0.5 text-xs text-violet-800">{h}</span>
                    ))}
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-slate-700">{m.description}</p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {m.pattern_ids.map(p => (
                      <span key={p} title={data!.pattern_names?.[p]?.causal_path} className="cursor-help rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                        {p} {data!.pattern_names?.[p]?.name} <span className="text-slate-400">{data!.pattern_names?.[p]?.chains}</span>
                      </span>
                    ))}
                  </div>
                  {(out.length > 0 || inc.length > 0) && (
                    <ul className="mt-3 space-y-1 border-t border-slate-100 pt-3">
                      {inc.map(l => <LinkLine key={`i-${l.source}-${l.relation}`} link={l} other={l.source} names={names} incoming />)}
                      {out.map(l => <LinkLine key={`o-${l.target}-${l.relation}`} link={l} other={l.target} names={names} />)}
                    </ul>
                  )}
                </article>
              );
            })}
          </section>
        ))}

        {data && (
          <section className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="mb-1 text-sm font-semibold text-slate-700">트리거 <span className="font-normal text-slate-500">data/ontology/triggers.csv</span></h2>
            <p className="mb-3 text-xs text-slate-500">data/signals의 최신값이 조건을 만족하면 페르소나에게 해당 패턴·규칙·메커니즘이 &lsquo;활성 트리거&rsquo;로 전달됩니다.</p>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-left text-slate-500"><tr><th className="py-1 pr-3">시리즈</th><th className="pr-3">대상</th><th className="pr-3">조건</th><th className="pr-3">메커니즘</th><th className="pr-3">패턴·규칙</th><th>의미</th></tr></thead>
                <tbody>
                  {data.triggers.map((t, i) => {
                    const ms = Array.from(new Set(t.patterns.map(p => mechanismOf[p]).filter(Boolean)));
                    return (
                      <tr key={i} className="border-t border-slate-100 align-top">
                        <td className="py-1.5 pr-3 font-mono">{t.series}</td><td className="pr-3">{t.target}</td>
                        <td className="whitespace-nowrap pr-3">{CONDITION[t.condition] ?? t.condition} {t.threshold}{t.condition.includes('_') ? '%' : ''}</td>
                        <td className="pr-3">{ms.map(m => <a key={m} href={`#${m}`} className="mr-1 text-indigo-700 hover:underline">{m}</a>)}</td>
                        <td className="pr-3">{[...t.patterns, ...t.heuristics].join(' ')}</td><td className="text-slate-600">{t.note}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {data && (
          <section className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-700">차종 속성 <span className="font-normal text-slate-500">data/ontology/models.csv</span></h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-left text-slate-500"><tr><th className="py-1 pr-3">차종</th><th className="pr-3">세그먼트</th><th className="pr-3">파워트레인</th><th className="pr-3">미국 판매분 생산지</th><th className="pr-3">판매 시작</th><th className="pr-3">메모</th><th>확인</th></tr></thead>
                <tbody>
                  {data.models.map(r => (
                    <tr key={r.target} className="border-t border-slate-100">
                      <td className="py-1.5 pr-3 font-medium">{r.target}</td><td className="pr-3">{r.segment}</td><td className="pr-3">{r.powertrains}</td>
                      <td className="pr-3">{r.us_plant}</td><td className="pr-3">{r.first_us_sales}</td><td className="pr-3 text-slate-600">{r.notes}</td>
                      <td>{['yes', 'y', 'true', '1'].includes((r.verified ?? '').toLowerCase())
                        ? <span className="text-emerald-700">확인</span> : <span className="text-amber-700" title={r.source}>미확인</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
