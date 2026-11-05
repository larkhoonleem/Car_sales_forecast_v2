'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, ArrowRight, CircleAlert, FlaskConical, GitBranch, Library, Lightbulb, Loader2, Network, RefreshCw } from 'lucide-react';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type ChainRef = {
  id: string; report_idx: string; date: string; company: string; brokerage: string; title: string;
  causal_type: string; direction: string; region: string; segment: string; horizon: string;
  claim: string; mechanism: string; quote: string; quote_verified: boolean;
  source_group?: string; source_url?: string; entity?: string;
};
type Pattern = {
  id?: string; name: string; driver: string; causal_path: string; typical_direction: string; description: string;
  variations: string; chain_ids: string[];
  stats: { chains: number; reports: number; brokerages: number; first_date: string; last_date: string; directions: Record<string, number>;
    source_groups?: Record<string, number>; entities?: Record<string, number> };
};
type Summary = {
  generated_at: string; model: string; reports: number; chains: number; unassigned_chain_ids: string[];
  patterns: Pattern[]; heuristics: { id?: string; rule: string; chain_ids: string[]; source_groups?: Record<string, number> }[];
  chain_index: Record<string, ChainRef>; source_groups?: Record<string, { documents: number; chains: number }>;
};

const GROUP: Record<string, string> = { korea_broker: '한국 증권사', us_data_firm: '미국 데이터 기관' };
const ENTITY: Record<string, string> = { hyundai: '현대', kia: '기아', hyundai_kia: '현대·기아', industry: '시장 전체' };
const MAX_SHOWN = 40;
const split = (counts: Record<string, number> | undefined, names: Record<string, string>) =>
  Object.entries(counts ?? {}).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${names[k] ?? k} ${v}`).join(' · ');

const DRIVER: Record<string, string> = {
  demand_market: '시장 수요', cost_macro: '비용·거시', ev_policy: '전기차·정책',
  production_supply: '생산·공급', product_mix: '제품·차종',
};
const DIRECTION: Record<string, { label: string; cls: string }> = {
  up: { label: '▲ 증가', cls: 'bg-emerald-50 text-emerald-800' },
  down: { label: '▼ 감소', cls: 'bg-rose-50 text-rose-800' },
  mixed: { label: '◆ 혼재', cls: 'bg-amber-50 text-amber-900' },
  flat: { label: '— 보합', cls: 'bg-slate-100 text-slate-700' },
};
const CAUSAL_TYPE: Record<string, string> = {
  forecast: '전망', result_explanation: '실적 원인', miss_attribution: '기대 대비 차이', revision_reason: '추정치 변경',
};
const COMPANY_LABEL: Record<string, string> = { Hyundai: '현대차', Kia: '기아' };

function ChainRow({ chain }: { chain: ChainRef }) {
  return (
    <li className="rounded-lg bg-slate-50 p-3">
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
        <span>{chain.date}</span><span>·</span><span>{COMPANY_LABEL[chain.company] ?? chain.company}</span><span>·</span><span>{chain.brokerage}</span>
        {chain.source_group && <span className={`rounded px-1.5 py-0.5 ${chain.source_group === 'us_data_firm' ? 'bg-sky-50 text-sky-800' : 'bg-violet-50 text-violet-800'}`}>{GROUP[chain.source_group]}</span>}
        {chain.entity && <span className="rounded bg-white px-1.5 py-0.5">대상 {ENTITY[chain.entity] ?? chain.entity}</span>}
        <span className="rounded bg-white px-1.5 py-0.5">{CAUSAL_TYPE[chain.causal_type] ?? chain.causal_type}</span>
        <span className={`rounded px-1.5 py-0.5 ${DIRECTION[chain.direction]?.cls ?? ''}`}>{DIRECTION[chain.direction]?.label ?? chain.direction}</span>
        <span className="rounded bg-white px-1.5 py-0.5">{chain.region}{chain.segment && chain.segment !== '전체' ? ` · ${chain.segment}` : ''}</span>
        {chain.source_group === 'us_data_firm' && chain.source_url
          ? <a href={chain.source_url} target="_blank" rel="noreferrer" className="ml-auto text-indigo-700 hover:underline">발표문 보기 ↗</a>
          : <Link href={`/reports/library?report=${chain.report_idx}`} className="ml-auto text-indigo-700 hover:underline">보고서 보기 →</Link>}
      </div>
      <p className="mt-1 text-sm font-medium leading-6">{chain.claim}</p>
      <p className="mt-0.5 flex items-start gap-1.5 text-xs leading-5 text-slate-600"><ArrowRight size={12} className="mt-1 shrink-0 text-indigo-500" />{chain.mechanism}</p>
      <p className="mt-1.5 border-l-2 border-slate-300 pl-2 text-[11px] leading-5 text-slate-500">“{chain.quote}”</p>
    </li>
  );
}

export default function CausalLogicPage() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [driver, setDriver] = useState('All');
  const [group, setGroup] = useState('All');
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    fetch(`${BACKEND}/api/report-reasoning/patterns`)
      .then((r) => r.ok ? r.json() : null)
      .then(setSummary)
      .catch(() => setError('API에 연결할 수 없습니다.'))
      .finally(() => setLoading(false));
  }, []);

  async function rerun() {
    setRunning(true);
    setError('');
    try {
      const response = await fetch(`${BACKEND}/api/report-reasoning/patterns/run`, { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? '정리에 실패했습니다.');
      setSummary(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : '정리에 실패했습니다.');
    } finally {
      setRunning(false);
    }
  }

  const inGroup = (id: string) => group === 'All' || summary?.chain_index[id]?.source_group === group;
  const patterns = useMemo(() => (summary?.patterns ?? []).filter((p) =>
    (driver === 'All' || p.driver === driver) && (group === 'All' || (p.stats.source_groups?.[group] ?? 0) > 0)), [summary, driver, group]);
  const shown = (ids: string[]) => ids.filter(inGroup).slice(-MAX_SHOWN).reverse();
  const toggle = (name: string) => setOpen((prev) => {
    const next = new Set(prev);
    if (next.has(name)) next.delete(name); else next.add(name);
    return next;
  });

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link href="/reports/library" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 보고서 열람</Link>
          <Link href="/reports/ontology" className="inline-flex items-center gap-1.5 text-sm text-indigo-700 hover:underline"><GitBranch size={15} /> 인과 온톨로지</Link>
          <Link href="/reports/backtest" className="inline-flex items-center gap-1.5 text-sm text-indigo-700 hover:underline"><FlaskConical size={15} /> 페르소나 백테스트</Link>
          <span className="inline-flex items-center gap-2 text-sm font-semibold"><Network size={16} className="text-indigo-600" /> 판매 예측 인과 논리 정리</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-6 px-5 py-7">
        {error && <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><CircleAlert size={16} />{error}</div>}
        {loading && <div className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> 불러오는 중…</div>}
        {!loading && !summary && (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
            아직 정리된 결과가 없습니다. 보고서 열람 페이지에서 추출을 먼저 실행한 뒤 아래 버튼을 누르세요.
            <div className="mt-4"><button onClick={rerun} disabled={running} className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{running ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} 인과 패턴 정리</button></div>
          </div>
        )}

        {summary && <>
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="max-w-3xl">
                <h1 className="text-2xl font-semibold tracking-tight">애널리스트는 판매량을 어떤 인과로 예측하는가</h1>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  문서 {summary.reports}건에서 원문 인용으로 확인된 판매량 인과 chain {summary.chains}건을 추출해, 반복되는 패턴 {summary.patterns.length}개로 묶었습니다.
                  {summary.source_groups && <> ({Object.entries(summary.source_groups).map(([g, v]) => `${GROUP[g]} 문서 ${v.documents}건·chain ${v.chains}건`).join(', ')})</>}
                  인과 근거가 없는 수치·이익·밸류에이션 서술은 제외했습니다. H#·P#는 페르소나가 인용하는 번호입니다.
                </p>
              </div>
              <button onClick={rerun} disabled={running} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                {running ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} 다시 정리
              </button>
            </div>
          </section>

          <section className="rounded-2xl border border-indigo-200 bg-indigo-950 p-6 text-white shadow-sm">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-indigo-200"><Lightbulb size={16} /> 반복되는 판단 규칙</h2>
            <ol className="mt-3 space-y-2">
              {summary.heuristics.map((h, i) => (
                <li key={i} className="flex gap-3 text-sm leading-6">
                  <span className="shrink-0 font-semibold text-indigo-300">{h.id ?? i + 1}</span>
                  <span>{h.rule} <span className="text-xs text-indigo-300">· 근거 {h.chain_ids.length}건{h.source_groups ? ` (${split(h.source_groups, GROUP)})` : ''}</span></span>
                </li>
              ))}
            </ol>
          </section>

          <div className="flex flex-wrap gap-2">
            {['All', ...Object.keys(DRIVER)].map((d) => (
              <button key={d} onClick={() => setDriver(d)} className={`rounded-full px-3 py-1 text-xs font-medium ${driver === d ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white text-slate-600 hover:bg-slate-50'}`}>
                {d === 'All' ? '전체' : DRIVER[d]} <span className="opacity-60">{d === 'All' ? summary.patterns.length : summary.patterns.filter((p) => p.driver === d).length}</span>
              </button>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            {['All', ...Object.keys(GROUP)].map((g) => (
              <button key={g} onClick={() => setGroup(g)} className={`rounded-full px-3 py-1 text-xs font-medium ${group === g ? 'bg-indigo-700 text-white' : 'border border-slate-300 bg-white text-slate-600 hover:bg-slate-50'}`}>
                {g === 'All' ? '모든 출처' : GROUP[g]}
              </button>
            ))}
          </div>

          <section className="space-y-4">
            {patterns.map((p) => (
              <article key={p.name} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">{DRIVER[p.driver] ?? p.driver}</span>
                  <span className={`rounded-md px-2 py-0.5 ${DIRECTION[p.typical_direction]?.cls ?? ''}`}>{DIRECTION[p.typical_direction]?.label ?? p.typical_direction}</span>
                  <span className="text-slate-500">chain {p.stats.chains}건 · 문서 {p.stats.reports}건 · 기관 {p.stats.brokerages}곳 · {p.stats.first_date} ~ {p.stats.last_date}</span>
                </div>
                <h2 className="mt-2 text-lg font-semibold">{p.id && <span className="mr-2 text-indigo-600">{p.id}</span>}{p.name}</h2>
                {(p.stats.source_groups || p.stats.entities) && <p className="mt-1 text-xs text-slate-500">{split(p.stats.source_groups, GROUP)}{p.stats.entities ? ` · 대상: ${split(p.stats.entities, ENTITY)}` : ''}</p>}
                <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-sm font-medium text-slate-800">{p.causal_path}</p>
                <p className="mt-3 text-sm leading-6 text-slate-700">{p.description}</p>
                {p.variations && <p className="mt-2 text-xs leading-5 text-slate-500"><span className="font-semibold">차이·반대 사례:</span> {p.variations}</p>}
                <button onClick={() => toggle(p.name)} className="mt-3 text-xs font-medium text-indigo-700 hover:underline">
                  {open.has(p.name) ? '근거 chain 접기' : `근거 chain ${p.chain_ids.filter(inGroup).length}건 보기`}
                </button>
                {open.has(p.name) && <>
                  <ul className="mt-2 space-y-2">{shown(p.chain_ids).map((id) => summary.chain_index[id] && <ChainRow key={id} chain={summary.chain_index[id]} />)}</ul>
                  {p.chain_ids.filter(inGroup).length > MAX_SHOWN && <p className="mt-2 text-xs text-slate-500">최신 {MAX_SHOWN}건만 표시합니다. 전체는 data/evidence/report_reasoning/causal_chains.csv에 있습니다.</p>}
                </>}
              </article>
            ))}
          </section>

          {summary.unassigned_chain_ids.length > 0 && (
            <details className="rounded-2xl border border-dashed border-slate-300 bg-white p-5">
              <summary className="cursor-pointer text-sm font-medium text-slate-600">패턴에 묶이지 않은 chain {summary.unassigned_chain_ids.length}건</summary>
              <ul className="mt-3 space-y-2">{shown(summary.unassigned_chain_ids).map((id) => summary.chain_index[id] && <ChainRow key={id} chain={summary.chain_index[id]} />)}</ul>
            </details>
          )}

          <p className="flex items-center justify-center gap-1.5 text-center text-xs text-slate-400"><Library size={12} /> {summary.model} · {new Date(summary.generated_at).toLocaleString()} · 원문은 data/evidence/report_reasoning/ 에 저장</p>
        </>}
      </div>
    </main>
  );
}
