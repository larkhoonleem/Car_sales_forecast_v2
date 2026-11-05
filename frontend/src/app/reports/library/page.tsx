'use client';

import { Fragment, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, ArrowRight, ArrowUpRight, BrainCircuit, CheckCircle2, CircleAlert, FileText, Library, Loader2, Network, Play, Search, TriangleAlert } from 'lucide-react';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type ReportItem = {
  report_idx: string; company: string; ticker: string; date: string; title: string;
  analyst: string; brokerage: string; text_chars: number; hits: number; snippet: string;
};
type ReportDetail = Omit<ReportItem, 'text_chars' | 'hits' | 'snippet'> & { source_url: string; text: string; cleaned_text: string };
type Evidence = { type: string; text: string; quote: string; quote_verified: boolean };
type Condition = { text: string; quote: string; quote_verified: boolean };
type Chain = {
  claim: string; causal_type: string; segment: string; direction: string; metric: string; horizon: string; region: string; evidence: Evidence[];
  mechanism: string; conditions_risks: Condition[]; drivers: string[]; confidence: string; hedge_wording: string;
  quote: string; quote_verified: boolean;
};
type VolumeForecast = { scope: string; period: string; units: number | null; unit_label: string; yoy_pct: number | null; is_forecast: boolean; quote: string; quote_verified: boolean };
type Revision = { what: string; change: string; reason: string; quote: string; quote_verified: boolean };
type Reasoning = {
  model: string; generated_at: string; volume_stance: string; summary: string; chains: Chain[];
  volume_forecasts: VolumeForecast[]; revisions?: Revision[]; dropped_chains?: (Chain & { drop_reason: string })[];
  verification: { quotes: number; verified: number }; input_chars: { raw: number; cleaned: number };
};
type Pilot = { configured: boolean; model: string; reports: { report_idx: string; extracted: boolean }[] };

const COMPANY_LABEL: Record<string, string> = { Hyundai: '현대차', Kia: '기아' };
const DIRECTION: Record<string, { label: string; cls: string }> = {
  up: { label: '▲ 증가', cls: 'bg-emerald-50 text-emerald-800' },
  down: { label: '▼ 감소', cls: 'bg-rose-50 text-rose-800' },
  flat: { label: '— 보합', cls: 'bg-slate-100 text-slate-700' },
  mixed: { label: '◆ 혼재', cls: 'bg-amber-50 text-amber-900' },
  not_discussed: { label: '언급 없음', cls: 'bg-slate-100 text-slate-500' },
  unchanged: { label: '유지', cls: 'bg-slate-100 text-slate-700' },
};
const METRIC: Record<string, string> = {
  sales_volume: '판매량', production: '생산', mix: '믹스', market_share: '점유율',
  inventory_incentive: '재고·인센티브', pricing: '가격', other: '기타',
};
const DRIVER: Record<string, string> = {
  demand_market: '시장 수요', cost_macro: '비용·거시', ev_policy: '전기차·정책',
  production_supply: '생산·공급', product_mix: '제품·차종',
};
const EVIDENCE_TYPE: Record<string, string> = {
  fact: '실적', shock: '충격', launch: '신차', policy: '정책', macro: '거시',
  market: '시장', guidance: '가이던스', comparison: '비교',
};
const CAUSAL_TYPE: Record<string, string> = {
  forecast: '전망', result_explanation: '실적 원인', miss_attribution: '기대 대비 차이 원인', revision_reason: '추정치 변경 이유',
};
const CONFIDENCE: Record<string, string> = { high: '확신 높음', medium: '확신 보통', low: '확신 낮음' };

function cleanText(text: string) {
  return text.split('\n').map((line) => line.replace(/\s+$/, '')).join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// Quotes are verified whitespace-insensitively, so match them the same way in the displayed text.
function quotePattern(quote: string) {
  const chars = quote.replace(/^[….\s"'“”]+|[….\s"'“”]+$/g, '').replace(/\s+/g, '').split('');
  return chars.length ? new RegExp(chars.map(escapeRe).join('\\s*'), 'g') : null;
}

type Mark = { start: number; end: number; kind: 'quote' | 'active' | 'term' };

function MarkedText({ text, quotes, active, term }: { text: string; quotes: string[]; active: string | null; term: string }) {
  const marks: Mark[] = [];
  const add = (pattern: RegExp | null, kind: Mark['kind']) => {
    if (!pattern) return;
    for (const m of Array.from(text.matchAll(pattern))) {
      if (m[0].length) marks.push({ start: m.index ?? 0, end: (m.index ?? 0) + m[0].length, kind });
    }
  };
  if (active) add(quotePattern(active), 'active');
  quotes.filter((q) => q !== active).forEach((q) => add(quotePattern(q), 'quote'));
  if (term) add(new RegExp(escapeRe(term), 'gi'), 'term');
  const priority = { active: 0, quote: 1, term: 2 };
  marks.sort((a, b) => a.start - b.start || priority[a.kind] - priority[b.kind]);
  const parts: JSX.Element[] = [];
  let cursor = 0;
  let activeSeen = false;
  for (const mark of marks) {
    if (mark.start < cursor) continue;
    parts.push(<Fragment key={`t${cursor}`}>{text.slice(cursor, mark.start)}</Fragment>);
    const cls = mark.kind === 'active' ? 'bg-indigo-200 ring-2 ring-indigo-300' : mark.kind === 'quote' ? 'bg-indigo-50 underline decoration-indigo-300 decoration-2 underline-offset-4' : 'bg-amber-200';
    const id = mark.kind === 'active' && !activeSeen ? 'active-quote' : undefined;
    if (id) activeSeen = true;
    parts.push(<mark key={`m${mark.start}`} id={id} className={`rounded px-0.5 text-slate-900 ${cls}`}>{text.slice(mark.start, mark.end)}</mark>);
    cursor = mark.end;
  }
  parts.push(<Fragment key="tail">{text.slice(cursor)}</Fragment>);
  return <>{parts}</>;
}

function QuoteButton({ quote, verified, onSelect, active }: { quote: string; verified: boolean; onSelect: (q: string) => void; active: boolean }) {
  return (
    <button onClick={() => onSelect(quote)} title={verified ? '원문에서 확인된 인용 · 클릭하면 본문에서 표시' : '원문에서 찾지 못한 인용 (모델이 바꿔 쓴 것일 수 있음)'}
      className={`mt-1.5 flex w-full items-start gap-1.5 rounded-md border px-2 py-1.5 text-left text-[11px] leading-5 ${active ? 'border-indigo-300 bg-indigo-50' : 'border-slate-200 bg-white hover:bg-slate-50'} ${verified ? 'text-slate-600' : 'text-rose-700'}`}>
      {verified ? <CheckCircle2 size={12} className="mt-1 shrink-0 text-emerald-600" /> : <TriangleAlert size={12} className="mt-1 shrink-0 text-rose-500" />}
      <span>“{quote}”</span>
    </button>
  );
}

export default function ReportLibraryPage() {
  const [reports, setReports] = useState<ReportItem[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState('');
  const [term, setTerm] = useState('');
  const [company, setCompany] = useState('All');
  const [brokerage, setBrokerage] = useState('All');
  const [year, setYear] = useState('All');
  const [pilotOnly, setPilotOnly] = useState(true);
  const [pilot, setPilot] = useState<Pilot | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ReportDetail | null>(null);
  const [reasoning, setReasoning] = useState<Reasoning | null>(null);
  const [showRaw, setShowRaw] = useState(false);
  const [activeQuote, setActiveQuote] = useState<string | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [extracting, setExtracting] = useState<'one' | 'pilot' | null>(null);
  const [error, setError] = useState('');

  const loadPilot = () => fetch(`${BACKEND}/api/report-reasoning/pilot`).then((r) => r.ok ? r.json() : null).then(setPilot).catch(() => setPilot(null));

  useEffect(() => {
    void loadPilot();
    const fromUrl = new URLSearchParams(window.location.search).get('report');
    if (fromUrl) { setSelected(fromUrl); setPilotOnly(false); }
  }, []);

  useEffect(() => {
    const handle = setTimeout(() => setTerm(query.trim()), 300);
    return () => clearTimeout(handle);
  }, [query]);

  useEffect(() => {
    setListLoading(true);
    fetch(`${BACKEND}/api/report-library?q=${encodeURIComponent(term)}`)
      .then((r) => r.ok ? r.json() : Promise.reject())
      .then((body) => { setReports(body.reports); setTotal(body.total); setError(''); })
      .catch(() => setError('보고서 API에 연결할 수 없습니다. 백엔드 실행 상태를 확인하세요.'))
      .finally(() => setListLoading(false));
  }, [term]);

  useEffect(() => {
    if (!selected) return;
    setDetailLoading(true);
    setActiveQuote(null);
    Promise.all([
      fetch(`${BACKEND}/api/report-library/${selected}`).then((r) => r.ok ? r.json() : Promise.reject()),
      fetch(`${BACKEND}/api/report-reasoning/${selected}`).then((r) => r.ok ? r.json() : null),
    ])
      .then(([d, r]) => { setDetail(d); setReasoning(r); })
      .catch(() => setError('보고서 본문을 불러오지 못했습니다.'))
      .finally(() => setDetailLoading(false));
  }, [selected]);

  useEffect(() => {
    if (activeQuote) document.getElementById('active-quote')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [activeQuote]);

  async function extractOne() {
    if (!selected) return;
    setExtracting('one');
    setError('');
    try {
      const response = await fetch(`${BACKEND}/api/report-reasoning/${selected}/extract`, { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? '추론 추출에 실패했습니다.');
      setReasoning(body);
      void loadPilot();
    } catch (e) {
      setError(e instanceof Error ? e.message : '추론 추출에 실패했습니다.');
    } finally {
      setExtracting(null);
    }
  }

  async function runPilot() {
    setExtracting('pilot');
    setError('');
    try {
      const response = await fetch(`${BACKEND}/api/report-reasoning/pilot/run`, { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? '파일럿 실행에 실패했습니다.');
      const failed = Object.entries(body.results as Record<string, string>).filter(([, s]) => s.startsWith('error'));
      if (failed.length) setError(`${failed.length}건 실패: ${failed.map(([id, s]) => `${id} ${s}`).join(' / ')}`);
      await loadPilot();
      if (selected) setReasoning(await fetch(`${BACKEND}/api/report-reasoning/${selected}`).then((r) => r.ok ? r.json() : null));
    } catch (e) {
      setError(e instanceof Error ? e.message : '파일럿 실행에 실패했습니다.');
    } finally {
      setExtracting(null);
    }
  }

  const pilotIds = useMemo(() => new Map((pilot?.reports ?? []).map((r) => [r.report_idx, r.extracted])), [pilot]);
  const brokerages = useMemo(() => Array.from(new Set(reports.map((r) => r.brokerage))).filter(Boolean).sort(), [reports]);
  const years = useMemo(() => Array.from(new Set(reports.map((r) => r.date.slice(0, 4)))).sort().reverse(), [reports]);
  const visible = useMemo(() => reports.filter((r) =>
    (!pilotOnly || pilotIds.has(r.report_idx))
    && (company === 'All' || r.company === company)
    && (brokerage === 'All' || r.brokerage === brokerage)
    && (year === 'All' || r.date.startsWith(year))
  ), [reports, pilotOnly, pilotIds, company, brokerage, year]);

  const body = useMemo(() => detail ? cleanText(showRaw ? detail.text : detail.cleaned_text) : '', [detail, showRaw]);
  const quotes = useMemo(() => reasoning ? [
    ...reasoning.chains.flatMap((c) => [c.quote, ...c.evidence.map((e) => e.quote), ...c.conditions_risks.map((x) => x.quote)]),
    ...reasoning.volume_forecasts.map((v) => v.quote), ...(reasoning.revisions ?? []).map((v) => v.quote),
  ].filter(Boolean) : [], [reasoning]);
  const pilotDone = (pilot?.reports ?? []).filter((r) => r.extracted).length;

  return (
    <main className="flex h-screen flex-col bg-slate-50 text-slate-900">
      <header className="shrink-0 border-b border-slate-200 bg-white">
        <div className="flex items-center justify-between gap-4 px-5 py-3">
          <div className="flex items-center gap-4">
            <Link href="/reports" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 리서치 에이전트</Link>
            <span className="inline-flex items-center gap-2 text-sm font-semibold"><Library size={16} className="text-indigo-600" /> 보고서 열람 · 애널리스트 추론 파일럿</span>
          </div>
          <div className="flex items-center gap-3">
            <Link href="/reports/causal" className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"><Network size={13} /> 인과 논리 정리</Link>
            {pilot && <span className="text-xs text-slate-500">파일럿 {pilotDone}/{pilot.reports.length}건 추출 · 모델 {pilot.model}</span>}
            <button onClick={runPilot} disabled={!pilot?.configured || extracting !== null}
              title={pilot?.configured ? '' : 'OPENAI_API_KEY를 설정해야 합니다'}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50">
              {extracting === 'pilot' ? <Loader2 size={13} className="animate-spin" /> : <Play size={12} fill="currentColor" />}
              {extracting === 'pilot' ? '파일럿 추출 중… (몇 분 걸립니다)' : '파일럿 전체 추출'}
            </button>
          </div>
        </div>
      </header>

      {pilot && !pilot.configured && <div className="mx-5 mt-3 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><CircleAlert size={16} />추론 추출에는 OpenAI API 키가 필요합니다. 프로젝트 루트 <code className="mx-1 rounded bg-white px-1">.env</code>에 OPENAI_API_KEY를 넣고 백엔드를 다시 시작하세요.</div>}
      {error && <div className="mx-5 mt-3 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><CircleAlert size={16} />{error}</div>}

      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[330px] shrink-0 flex-col border-r border-slate-200 bg-white">
          <div className="space-y-2 border-b border-slate-100 p-3">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="본문·제목 검색 (예: 판매 전망, 관세)"
                className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none" />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <select value={company} onChange={(e) => setCompany(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs">
                <option value="All">전체 회사</option><option value="Hyundai">현대차</option><option value="Kia">기아</option>
              </select>
              <select value={year} onChange={(e) => setYear(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs">
                <option value="All">전체 연도</option>{years.map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
              <select value={brokerage} onChange={(e) => setBrokerage(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs">
                <option value="All">전체 증권사</option>{brokerages.map((b) => <option key={b} value={b}>{b}</option>)}
              </select>
            </div>
            <div className="flex items-center justify-between text-[11px] text-slate-500">
              <label className="inline-flex cursor-pointer items-center gap-1.5"><input type="checkbox" checked={pilotOnly} onChange={(e) => setPilotOnly(e.target.checked)} /> 파일럿 보고서만</label>
              <span>{listLoading ? '불러오는 중…' : `${visible.length} / ${total}건`}</span>
            </div>
          </div>
          <ul className="custom-scrollbar flex-1 overflow-y-auto">
            {visible.map((r) => (
              <li key={r.report_idx}>
                <button onClick={() => setSelected(r.report_idx)}
                  className={`w-full border-b border-slate-100 px-4 py-3 text-left hover:bg-slate-50 ${selected === r.report_idx ? 'bg-indigo-50 hover:bg-indigo-50' : ''}`}>
                  <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                    <span>{r.date}</span><span>·</span><span>{COMPANY_LABEL[r.company] ?? r.company}</span><span>·</span><span className="truncate">{r.brokerage}</span>
                    <span className="ml-auto flex shrink-0 gap-1">
                      {pilotIds.has(r.report_idx) && <span className={`rounded-full px-2 py-0.5 ${pilotIds.get(r.report_idx) ? 'bg-indigo-100 text-indigo-800' : 'bg-slate-100 text-slate-600'}`}>{pilotIds.get(r.report_idx) ? '추론 ✓' : '파일럿'}</span>}
                      {term && r.hits > 0 && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-900">{r.hits}회</span>}
                    </span>
                  </div>
                  <div className="mt-0.5 text-sm font-medium leading-5">{r.title}</div>
                  {term && r.snippet && <div className="mt-1 line-clamp-2 text-xs leading-5 text-slate-500"><MarkedText text={r.snippet} quotes={[]} active={null} term={term} /></div>}
                </button>
              </li>
            ))}
            {!listLoading && visible.length === 0 && <li className="p-6 text-center text-sm text-slate-500">일치하는 보고서가 없습니다.</li>}
          </ul>
        </aside>

        {!selected && <div className="flex flex-1 flex-col items-center justify-center gap-3 text-slate-400"><FileText size={36} /><p className="text-sm">왼쪽 목록에서 보고서를 선택하세요.</p></div>}
        {selected && detailLoading && <div className="flex flex-1 items-center justify-center gap-2 text-sm text-slate-500"><Loader2 size={18} className="animate-spin" /> 본문을 불러오는 중…</div>}
        {selected && !detailLoading && detail && <>
          <section className="custom-scrollbar min-w-0 flex-1 overflow-y-auto">
            <article className="px-7 py-6">
              <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                <span>{detail.date}</span><span>·</span><span>{COMPANY_LABEL[detail.company] ?? detail.company} ({detail.ticker})</span>
                <span>·</span><span>{detail.brokerage}</span>{detail.analyst && <><span>·</span><span>{detail.analyst}</span></>}
              </div>
              <h1 className="mt-1 text-xl font-semibold tracking-tight">{detail.title}</h1>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 text-xs">
                  <button onClick={() => setShowRaw(false)} className={`rounded-md px-2.5 py-1 ${!showRaw ? 'bg-slate-900 text-white' : 'text-slate-600'}`}>정제본</button>
                  <button onClick={() => setShowRaw(true)} className={`rounded-md px-2.5 py-1 ${showRaw ? 'bg-slate-900 text-white' : 'text-slate-600'}`}>원문 전체</button>
                </div>
                <a href={`${BACKEND}/api/report-library/${detail.report_idx}/pdf`} target="_blank" rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700"><FileText size={13} /> PDF</a>
                <a href={detail.source_url} target="_blank" rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">한경 컨센서스 <ArrowUpRight size={13} /></a>
                <span className="text-[11px] text-slate-400">{showRaw ? `${detail.text.length.toLocaleString()}자` : `정제본 ${detail.cleaned_text.length.toLocaleString()}자 / 원문 ${detail.text.length.toLocaleString()}자`}</span>
              </div>
              <div className="mt-4 whitespace-pre-wrap rounded-xl border border-slate-200 bg-white p-6 text-sm leading-7 text-slate-800 shadow-sm">
                {body ? <MarkedText text={body} quotes={quotes} active={activeQuote} term={term} /> : <span className="text-slate-400">추출된 본문이 없습니다. PDF를 열어 확인하세요.</span>}
              </div>
              <p className="mt-3 text-[11px] text-slate-400">정제본은 재무제표·차트 숫자·고지문을 규칙으로 제거한 텍스트로, 모델에 입력되는 내용입니다. 밑줄은 추출된 인용 위치입니다.</p>
            </article>
          </section>

          <aside className="custom-scrollbar w-[480px] shrink-0 overflow-y-auto border-l border-slate-200 bg-slate-100/60">
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3">
              <span className="inline-flex items-center gap-2 text-sm font-semibold"><BrainCircuit size={16} className="text-indigo-600" /> 애널리스트 추론</span>
              <button onClick={extractOne} disabled={!pilot?.configured || extracting !== null}
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50">
                {extracting === 'one' ? <Loader2 size={12} className="animate-spin" /> : <Play size={11} fill="currentColor" />}
                {reasoning ? '다시 추출' : '추론 추출'}
              </button>
            </div>
            {!reasoning && <p className="p-6 text-center text-sm text-slate-500">{extracting ? '모델이 보고서를 읽는 중…' : '아직 추출된 추론이 없습니다.'}</p>}
            {reasoning && (
              <div className="space-y-4 p-4">
                <div className="rounded-xl bg-indigo-950 p-4 text-white">
                  <div className="flex items-center gap-2 text-[11px] text-indigo-200">
                    <span>판매량 시각</span>
                    <span className={`rounded-full px-2 py-0.5 ${DIRECTION[reasoning.volume_stance]?.cls ?? ''}`}>{DIRECTION[reasoning.volume_stance]?.label ?? reasoning.volume_stance}</span>
                    <span className="ml-auto">인용 {reasoning.verification.verified}/{reasoning.verification.quotes} 원문 확인</span>
                  </div>
                  <p className="mt-2 text-sm leading-6">{reasoning.summary}</p>
                </div>

                {reasoning.chains.map((chain, i) => (
                  <div key={i} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex flex-wrap gap-1.5 text-[11px]">
                      {chain.causal_type && <span className="rounded-md bg-slate-900 px-1.5 py-0.5 text-white">{CAUSAL_TYPE[chain.causal_type] ?? chain.causal_type}</span>}
                      <span className={`rounded-md px-1.5 py-0.5 ${DIRECTION[chain.direction]?.cls ?? ''}`}>{DIRECTION[chain.direction]?.label ?? chain.direction}</span>
                      <span className="rounded-md bg-slate-100 px-1.5 py-0.5">{METRIC[chain.metric] ?? chain.metric}</span>
                      <span className="rounded-md bg-slate-100 px-1.5 py-0.5">{chain.horizon}</span>
                      <span className="rounded-md bg-slate-100 px-1.5 py-0.5">{chain.region}</span>
                      {chain.segment && <span className="rounded-md bg-slate-100 px-1.5 py-0.5">{chain.segment}</span>}
                      {chain.drivers.map((d) => <span key={d} className="rounded-md bg-indigo-50 px-1.5 py-0.5 text-indigo-700">{DRIVER[d] ?? d}</span>)}
                    </div>
                    <h3 className="mt-2 text-sm font-semibold leading-6">{chain.claim}</h3>

                    <div className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">근거</div>
                    <ul className="mt-1 space-y-2">
                      {chain.evidence.map((e, j) => (
                        <li key={j} className="text-xs leading-5 text-slate-700">
                          <span className="mr-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">{EVIDENCE_TYPE[e.type] ?? e.type}</span>{e.text}
                          <QuoteButton quote={e.quote} verified={e.quote_verified} onSelect={setActiveQuote} active={activeQuote === e.quote} />
                        </li>
                      ))}
                    </ul>

                    <div className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">인과 경로</div>
                    <p className="mt-1 flex items-start gap-1.5 text-xs leading-5 text-slate-700"><ArrowRight size={12} className="mt-1 shrink-0 text-indigo-500" />{chain.mechanism}</p>

                    {chain.conditions_risks.length > 0 && <>
                      <div className="mt-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">전제·리스크</div>
                      <ul className="mt-1 space-y-1.5 text-xs leading-5 text-slate-700">{chain.conditions_risks.map((c, j) => (
                        <li key={j}>{typeof c === 'string' ? c : <>{c.text}<QuoteButton quote={c.quote} verified={c.quote_verified} onSelect={setActiveQuote} active={activeQuote === c.quote} /></>}</li>
                      ))}</ul>
                    </>}

                    <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500">
                      <span>{CONFIDENCE[chain.confidence] ?? chain.confidence}</span>
                      {chain.hedge_wording && <span className="rounded bg-slate-100 px-1.5 py-0.5">“{chain.hedge_wording}”</span>}
                    </div>
                    <QuoteButton quote={chain.quote} verified={chain.quote_verified} onSelect={setActiveQuote} active={activeQuote === chain.quote} />
                  </div>
                ))}

                {reasoning.volume_forecasts.length > 0 && (
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <h3 className="text-sm font-semibold">판매량 수치</h3>
                    <table className="mt-2 w-full text-xs">
                      <thead className="text-left text-[11px] text-slate-400"><tr><th className="py-1 font-medium">범위</th><th className="font-medium">기간</th><th className="text-right font-medium">수량</th><th className="text-right font-medium">YoY</th><th className="text-right font-medium">구분</th></tr></thead>
                      <tbody>
                        {reasoning.volume_forecasts.map((v, i) => (
                          <tr key={i} onClick={() => setActiveQuote(v.quote)} className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" title={v.quote}>
                            <td className="py-1.5">{v.scope}</td><td>{v.period}</td>
                            <td className="text-right">{v.units?.toLocaleString() ?? '—'} {v.unit_label}</td>
                            <td className="text-right">{v.yoy_pct == null ? '—' : `${v.yoy_pct}%`}</td>
                            <td className="text-right">{v.is_forecast ? '전망' : '실적'}{!v.quote_verified && <TriangleAlert size={11} className="ml-1 inline text-rose-500" />}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {(reasoning.dropped_chains?.length ?? 0) > 0 && (
                  <details className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-3 text-xs text-slate-500">
                    <summary className="cursor-pointer">인과 근거가 부족해 제외된 chain {reasoning.dropped_chains!.length}건</summary>
                    <ul className="mt-2 space-y-1">{reasoning.dropped_chains!.map((c, i) => <li key={i}><span className="rounded bg-slate-100 px-1.5 py-0.5">{c.drop_reason}</span> {c.claim}</li>)}</ul>
                  </details>
                )}

                {reasoning.revisions && reasoning.revisions.length > 0 && (
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <h3 className="text-sm font-semibold">추정치 변경과 이유</h3>
                    {reasoning.revisions.map((r, i) => (
                      <div key={i} className="mt-2 text-xs leading-5 text-slate-700">
                        <span className={`mr-1.5 rounded px-1.5 py-0.5 text-[10px] ${DIRECTION[r.change]?.cls ?? ''}`}>{DIRECTION[r.change]?.label ?? r.change}</span>
                        <span className="font-medium">{r.what}</span> — {r.reason}
                        <QuoteButton quote={r.quote} verified={r.quote_verified} onSelect={setActiveQuote} active={activeQuote === r.quote} />
                      </div>
                    ))}
                  </div>
                )}

                <p className="text-center text-[11px] text-slate-400">{reasoning.model} · {new Date(reasoning.generated_at).toLocaleString()} · 입력 {reasoning.input_chars.cleaned.toLocaleString()}자</p>
              </div>
            )}
          </aside>
        </>}
      </div>
    </main>
  );
}
