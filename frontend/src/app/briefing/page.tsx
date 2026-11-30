'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, History, Loader2, Network, Newspaper, RefreshCw } from 'lucide-react';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Item = {
  id: string; section: string; horizon?: string; importance: number; market: string | null; target: string | null; label: string | null; role: string | null;
  headline: string; body: string; numbers: Record<string, unknown>; rules: string[];
  evidence: { id: string; date: string; source: string; claim: string; url: string }[];
};
type TargetView = {
  label: string; market: string; role: string; data_last_month: string; outlook: Record<string, string>; outlook_score?: Record<string, number>;
  top_paths?: { name: string; edge: string; scope: string; avg3: number }[];
  signals: { rule: string; name: string; direction: string; strength: string; months: string[]; measured: boolean; analyst: number }[];
  turning_points: number;
};
type Knowledge = {
  snapshot: string; engine: string; built_at: string; cutoff: string; previous: string | null;
  inputs: { targets: number; nodes?: number; edges?: number; events: number; chains: number; latest_chain: string };
  briefing: { sections: { id: string; title: string; horizons?: { id: string; months: string }[] }[]; summary: { items: number }; items: Item[] };
  targets: Record<string, TargetView>;
};
type HistoryRow = { snapshot: string; built_at: string; cutoff: string; engine: string; items: number; previous: string | null };

const MARKET: Record<string, string> = { US: '미국', EU: '유럽', KR: '한국' };
const when = (iso: string) => new Date(iso).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' });

function Article({ it }: { it: Item }) {
  return (
    <article className="border-b border-slate-100 py-3 last:border-0">
      <h4 className="text-sm font-semibold leading-snug text-slate-900">
        <span className="mr-1.5 rounded bg-slate-100 px-1 py-0.5 text-[10px] font-medium text-slate-500">{MARKET[it.market] ?? it.market}</span>{it.headline}
      </h4>
      {it.body && <p className="mt-1 text-sm leading-relaxed text-slate-700">{it.body}</p>}
    </article>
  );
}

export default function BriefingPage() {
  const [k, setK] = useState<Knowledge | null>(null);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [market, setMarket] = useState<'all' | 'US' | 'EU' | 'KR'>('all');
  const [primaryOnly, setPrimaryOnly] = useState(false);

  const load = async (snapshot?: string, rebuild = false) => {
    setLoading(true); setError('');
    try {
      const url = rebuild ? `${BACKEND}/api/knowledge/build` : snapshot ? `${BACKEND}/api/knowledge/${snapshot}` : `${BACKEND}/api/knowledge`;
      const resp = await fetch(url, { method: rebuild ? 'POST' : 'GET' });
      if (!resp.ok) throw new Error((await resp.json()).detail ?? resp.statusText);
      const body: Knowledge = await resp.json();
      setK(body);
      window.history.replaceState(null, '', `?k=${body.snapshot}`);
      setHistory(await fetch(`${BACKEND}/api/knowledge/history`).then(r => r.json()));
    } catch (e) { setError(String(e)); } finally { setLoading(false); }
  };
  useEffect(() => { load(new URLSearchParams(window.location.search).get('k') ?? undefined); }, []);

  const items = useMemo(() => (k?.briefing.items ?? []).filter(it =>
    (market === 'all' || !it.market || it.market === market) && (!primaryOnly || !it.role || it.role === 'primary')), [k, market, primaryOnly]);

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4">
          <div className="flex items-center gap-4">
            <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 일반 질문 응답</Link>
            <Link href="/ask-ontology" className="text-sm text-slate-500 hover:text-slate-900">온톨로지 Q&A</Link>
            <Link href="/ontology" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900"><Network size={14} /> 온톨로지 뷰어</Link>
          </div>
          <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-6 px-5 py-7">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-4">
          <div>
            <div className="mb-1 inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-700"><Newspaper size={14} /> 온톨로지 브리핑</div>
            <h1 className="text-2xl font-semibold tracking-tight">
              {k ? `${k.cutoff} 실적 기준 2차 지식 (온톨로지)` : '2차 지식 브리핑'}
            </h1>
            {k && (
              <p className="mt-1 text-sm text-slate-600">
                {when(k.built_at)} 생성 · 지식 {k.briefing.summary.items}건
              </p>
            )}
            <p className="mt-1 text-xs text-slate-500">타깃 5개 차종별로, 온톨로지가 찾아낸 지식 중 판매에 의미 있는 것을 N+3·N+6·N+12 판매 시점별로 나눠 썼습니다(N = 실적 기준월). 근거와 계산 과정은 <Link href="/analysis" className="text-indigo-700 hover:underline">종합 분석</Link>과 <Link href="/ontology" className="text-indigo-700 hover:underline">온톨로지 뷰어</Link>에 있습니다.</p>
          </div>
          <div className="flex items-center gap-2">
            {history.length > 0 && (
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
                <History size={13} />
                <select value={k?.snapshot ?? ''} onChange={e => load(e.target.value)} className="rounded border border-slate-200 bg-white px-1.5 py-1">
                  {history.map(h => <option key={h.snapshot} value={h.snapshot}>{h.built_at.slice(0, 10)} · 기준월 {h.cutoff} · {h.snapshot}</option>)}
                </select>
              </label>
            )}
            <button onClick={() => load(undefined, true)} disabled={loading} title="현재 데이터로 2차 지식을 다시 만듭니다"
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              {loading ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} 다시 만들기
            </button>
          </div>
        </div>

        {error && <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>}
        {!k && !error && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 2차 지식을 불러오는 중… (데이터가 바뀌었다면 지금 새로 만듭니다)</div>}

        {k && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {(['all', 'US', 'EU', 'KR'] as const).map(m => (
                <button key={m} onClick={() => setMarket(m)}
                  className={`rounded-full px-3 py-1 ${market === m ? 'bg-slate-900 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50'}`}>
                  {m === 'all' ? '전체 시장' : MARKET[m]}
                </button>
              ))}
              <span className="ml-auto text-slate-500">{items.length}건 표시</span>
            </div>

            {k.briefing.sections.map(sec => {
              const list = items.filter(it => it.section === sec.id);
              if (!list.length) return null;
              return (
                <section key={sec.id} className="space-y-2">
                  <h2 className="text-lg font-semibold text-slate-900">{sec.title}</h2>
                  <div className="grid gap-3 lg:grid-cols-3">
                    {(sec.horizons ?? []).map(h => {
                      const rows = list.filter(it => it.horizon === h.id);
                      return (
                        <div key={h.id} className="rounded-lg border border-slate-200 bg-white px-4 py-3">
                          <div className="mb-1 flex items-baseline justify-between border-b border-slate-100 pb-2">
                            <span className="text-sm font-semibold text-indigo-700">{h.id} 판매에 영향</span>
                            <span className="text-xs tabular-nums text-slate-500">{h.months}</span>
                          </div>
                          {rows.length ? rows.map(it => <Article key={it.id} it={it} />) : <p className="py-3 text-sm text-slate-400">이 구간에 큰 영향을 주는 지식 없음</p>}
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </>
        )}
      </div>
    </main>
  );
}
