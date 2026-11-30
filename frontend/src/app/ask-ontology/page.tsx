'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { ArrowLeft, ChevronDown, ChevronRight, Loader2, Network, Send } from 'lucide-react';
import AnalysisChart, { SynthesisTarget } from '@/components/AnalysisChart';
import OntologyRun, { EMPTY_RUN, reduceRun, RunState } from '@/components/OntologyRun';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type RuleResult = {
  id: string; name: string; status: 'fired' | 'not_fired' | 'unobserved'; detail: string; effect_pct: number; applied: boolean;
  mechanisms: { id: string; name: string }[]; evidence: { id: string; date: string; source: string; claim: string; url: string }[];
};
type TargetTrace = {
  target: string; label: string; market: string; role: string;
  production: { plant: string; country: string; verified: string } | null; battery_product: string | null;
  facts: { recent: { month: string; units: number }[]; last3_avg: number | null; last3_yoy_pct: number | null; last3_yoy_distorted: boolean };
  start: { dlinear: boolean; dlinear_reason: string | null; dlinear_window: number[] | null; dlinear_window_total: number | null;
    dlinear_backtest_3m: { n: number; median_ape: number | null } | null; review_weight: number; recent_level: number; base_window_total: number | null };
  signals: { rule: string; name: string; effect_pct: number; basis_used: string; rationale: string; measured: string;
    analyst: { value_text: string; chain_id: string; date: string; source: string }[]; months_in_window: string[] }[];
  direction: { dlinear_3m: string | null; ontology_3m: string; agreement: string };
  chart: { from: string; to: string };
  rules: RuleResult[]; effect_total_pct: number;
  forecast: { months: { month: string; units: number }[]; total: number; monthly_avg: number | null };
  window: { label: string; range: string; months: { month: string; units: number | null; kind: string }[]; total: number; monthly_avg: number; actual_total: number; forecast_total: number;
    observed_months: number; forecast_month_count: number; yoy_pct: number | null; yoy_distorted: boolean; yoy_distortion: string[] };
  out_of_range?: boolean; note?: string; cutoff: string; measure: string;
  scenarios: { name: string; monthly_avg: number; total: number; premise: string }[];
  track_record: { n: number; median_ape: number | null; mean_ape: number | null }; strength: string;
  paths: { rule: string; text: string }[]; falsify: string[];
};
type Trace = { trace_id: string; engine: string; snapshot: string; cutoff: string; knowledge: { id: string; built_at: string }; synthesis: { id?: string; built_at?: string; computed_at?: string; note?: string };
  query: { skill: string; targets: string[]; markets: string[]; period: { label: string }; unresolved?: boolean }; query_text: string; targets: TargetTrace[] };
type OntoResult = { trace_id: string | null; mode: 'llm' | 'template' | 'clarify' | 'general'; cached: boolean; answer: string; rejected_numbers: string[]; question: string;
  trace: Trace | null; stage3?: Record<string, SynthesisTarget>; route?: { route: string; reason: string; by: string } };
type HistoryRow = { question: string; trace_id: string; cached: boolean; mode: string; period: string; forecasts: { label: string; total: number | null }[]; at: string };

const EXAMPLES = [
  '아이오닉 5 미국 판매 향후 3개월 전망은?',
  '미국에서 아이오닉5 앞으로 3개월 판매 예측해줘',
  'EV9 미국 판매 6개월 전망',
  '아이오닉 5 한국 판매 향후 3개월 전망은?',
  'Model Y와 경쟁차 전망',
  '미국 주 대상 차종 전망',
  '미국 EV 세액공제 폐지 영향은?',
];

const STATUS: Record<RuleResult['status'], { label: string; cls: string }> = {
  fired: { label: '발동', cls: 'bg-indigo-50 text-indigo-800 ring-indigo-200' },
  not_fired: { label: '미발동', cls: 'bg-slate-50 text-slate-500 ring-slate-200' },
  unobserved: { label: '전제 미관측', cls: 'bg-amber-50 text-amber-900 ring-amber-200' },
};
const SKILL: Record<string, string> = {
  forecast: '판매 전망', 'scenario-forecast': '시나리오 예측', 'turning-point-diagnosis': '변곡점 진단', 'monthly-sales-comment': '월간 코멘트',
};
const n = (x: number | null | undefined) => (x == null ? '—' : x.toLocaleString('en-US'));
const pct = (x: number | null | undefined) => (x == null ? '—' : `${x > 0 ? '+' : ''}${x}%`);

function TargetTraceView({ t }: { t: TargetTrace }) {
  const [open, setOpen] = useState(false);
  const fired = t.rules.filter(r => r.status === 'fired');
  return (
    <div className="rounded-lg border border-slate-200">
      <button onClick={() => setOpen(o => !o)} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-left text-xs hover:bg-slate-50">
        {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        <span className="font-semibold text-slate-800">{t.label}</span>
        <span className="tabular-nums text-slate-700">{t.window.label} 합계 {n(t.window.total)}대 · 월평균 {n(t.window.monthly_avg)}대</span>
        {t.window.observed_months > 0 && <span className="text-slate-500">실적 {t.window.observed_months}개월 + 예측 {t.window.forecast_month_count}개월</span>}
        <span className="text-slate-500">전년 대비 {pct(t.window.yoy_pct)}{t.window.yoy_distorted && ' (기저 왜곡)'}</span>
        <span className="text-slate-500">규칙 효과 {pct(t.effect_total_pct)}</span>
        <span className="text-slate-500">발동 {fired.map(r => r.id).join(', ') || '없음'}</span>
        <span className="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">근거 강도 {t.strength}</span>
      </button>
      {open && (
        <div className="space-y-3 border-t border-slate-100 px-3 py-3 text-xs">
          <div className="grid gap-2 sm:grid-cols-3">
            <div className="rounded bg-slate-50 p-2">
              <div className="text-slate-500">1단계 딥러닝 정량분석 (예측 구간 합계)</div>
              <div className="font-medium tabular-nums text-slate-800">{t.start.dlinear ? `${n(t.start.dlinear_window_total)}대` : '사용 불가'}</div>
              <div className="text-slate-500">{t.start.dlinear ? `창 ${t.start.dlinear_window?.join('→')} · 과거 3개월 오차 ${t.start.dlinear_backtest_3m?.median_ape ?? '—'}%` : t.start.dlinear_reason}</div>
            </div>
            <div className="rounded bg-slate-50 p-2">
              <div className="text-slate-500">3단계: 신뢰도 반영 → 원인 효과 → 종합</div>
              <div className="font-medium tabular-nums text-slate-800">{n(t.start.base_window_total)}대 → {n(t.forecast.total)}대</div>
              <div className="text-slate-500">최근 실적 수준 가중 {Math.round(t.start.review_weight * 100)}% · {t.signals.map(s => `${s.rule} ${pct(s.effect_pct)}`).join(', ') || '원인 효과 없음'} · 방향 {t.direction.agreement}</div>
            </div>
            <div className="rounded bg-slate-50 p-2">
              <div className="text-slate-500">같은 방법의 과거 오차</div>
              <div className="font-medium tabular-nums text-slate-800">중앙값 {t.track_record.median_ape ?? '—'}%</div>
              <div className="text-slate-500">{t.track_record.n}개 시점 · 생산 {t.production ? `${t.production.plant}(${t.production.country})` : '—'} · 배터리 {t.battery_product ?? '—'}</div>
            </div>
          </div>
          <table className="w-full">
            <thead className="text-left text-slate-500"><tr><th className="py-1 pr-2 font-medium">규칙</th><th className="pr-2 font-medium">판정</th><th className="pr-2 text-right font-medium">효과</th><th className="font-medium">판정 근거</th></tr></thead>
            <tbody>
              {t.rules.map(r => (
                <tr key={r.id} className="border-t border-slate-100 align-top">
                  <td className="whitespace-nowrap py-1 pr-2"><span className="font-semibold text-slate-800">{r.id}</span> <span className="text-slate-500">{r.name}</span></td>
                  <td className="pr-2"><span className={`whitespace-nowrap rounded-full px-1.5 py-0.5 text-[11px] ring-1 ring-inset ${STATUS[r.status].cls}`}>{STATUS[r.status].label}</span></td>
                  <td className="whitespace-nowrap pr-2 text-right tabular-nums">{r.effect_pct ? `${pct(r.effect_pct)}${r.applied ? '' : ' (기준선)'}` : ''}</td>
                  <td className="py-1 text-slate-600">{r.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {t.paths.length > 0 && (
            <div>
              <div className="mb-1 font-medium text-slate-700">인과 경로 (온톨로지 메커니즘)</div>
              <ol className="list-decimal space-y-0.5 pl-4 text-slate-600">{t.paths.map(p => <li key={p.rule + p.text}>{p.text}</li>)}</ol>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function AskOntologyPage() {
  const [question, setQuestion] = useState('');
  const [mode, setMode] = useState<'llm' | 'template'>('llm');
  const [result, setResult] = useState<OntoResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [showJson, setShowJson] = useState(false);
  const [run, setRun] = useState<RunState | null>(null);
  // a question outside the ontology: the general agent's answer streams here instead of the map
  const [bypass, setBypass] = useState<{ reason: string; text: string } | null>(null);
  const agentHead = useRef<HTMLHeadingElement>(null);
  const answerBox = useRef<HTMLElement>(null);
  // Stage 3 starts: pin the agent heading and its status line to the top of the screen; content below grows downward,
  // so the view stays put until the answer arrives. Answer arrives: bring its "결론" heading to the top.
  const stage = run?.stage ?? 0;
  useEffect(() => {
    if (stage === 3) agentHead.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [stage]);
  useEffect(() => {
    if (!result) return;
    // the merged chart (real · deep-learning forecast · synthesis · turning points) goes to the top of the screen
    const el = (document.querySelector('[data-merged-chart]') as HTMLElement | null) ?? answerBox.current;
    if (!el) return;
    const top = el.getBoundingClientRect().top + window.scrollY - 8;
    window.scrollTo({ top, behavior: 'smooth' });
  }, [result]);

  const record = (text: string, body: OntoResult) => {
    setResult(body);
    setHistory(h => [{ question: text, trace_id: body.trace_id ?? '—', cached: body.cached, mode: body.mode,
      period: body.trace?.query.period.label ?? (body.mode === 'general' ? '일반 에이전트' : '—'),
      forecasts: (body.trace?.targets ?? []).map((t: TargetTrace) => ({ label: t.label, total: t.out_of_range ? null : t.window.total })),
      at: new Date().toLocaleTimeString('ko-KR') }, ...h]);
  };

  // LLM mode: stream the run — the map, each path as it is passed, DLinear, stage 3 decisions, then the synthesis
  const streamAsk = async (text: string) => {
    setRun(EMPTY_RUN);
    const resp = await fetch(`${BACKEND}/api/onto/ask/stream`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: text }),
    });
    if (!resp.ok || !resp.body) throw new Error((await resp.text()) || resp.statusText);
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (!line) continue;
        const ev = JSON.parse(line);
        if (ev.type === 'route') { setRun(null); setBypass({ reason: ev.text, text: '' }); continue; }
        if (ev.type === 'answer_chunk') { setBypass(b => b && { ...b, text: b.text + ev.text }); continue; }
        setRun(s => reduceRun(s ?? EMPTY_RUN, ev));
        if (ev.type === 'final') record(text, ev as OntoResult);
        if (ev.type === 'error') throw new Error(ev.text);
      }
    }
  };

  const submit = async (q: string) => {
    const text = q.trim();
    if (!text || loading) return;
    setQuestion(text); setLoading(true); setError(''); setResult(null); setRun(null); setBypass(null);
    try {
      if (mode === 'llm') { await streamAsk(text); return; }
      const resp = await fetch(`${BACKEND}/api/onto/ask`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: text, mode }),
      });
      const body = await resp.json();
      if (!resp.ok) throw new Error(body.detail ?? resp.statusText);
      record(text, body);
    } catch (e) { setError(String(e)); } finally { setLoading(false); }
  };

  // ?q=... opens with a question already asked (shareable links)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const q = params.get('q');
    if (q) setPending(q);
  }, []);
  const [pending, setPending] = useState<string | null>(null);
  useEffect(() => {
    if (pending) { submit(pending); setPending(null); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending]);

  const trace = result?.trace;
  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between px-5 py-4">
          <div className="flex items-center gap-4">
            <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 일반 질문 응답</Link>
            <Link href="/ontology" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900"><Network size={14} /> 온톨로지 뷰어</Link>
          </div>
          <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
        </div>
      </header>

      <div className="mx-auto max-w-[1400px] space-y-5 px-5 py-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">온톨로지 기반 질문 응답</h1>
          <p className="mt-1 text-sm text-slate-600">질문마다 온톨로지 지도를 실행하고(2단계), 1단계 딥러닝 정량분석 예측과 함께 에이전트가 기준과 원인별 효과를 판단한 뒤(3단계), 지나온 경로의 추론 결과를 모아 답을 씁니다. 실행 과정이 화면에 차례로 나옵니다.</p>
        </div>

        <form onSubmit={e => { e.preventDefault(); submit(question); }} className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
          <div className="flex gap-2">
            <input value={question} onChange={e => setQuestion(e.target.value)} placeholder="예: 아이오닉 5 미국 판매 향후 3개월 전망은?"
              className="flex-1 rounded-md border border-slate-200 px-3 py-2 text-sm focus:border-indigo-400 focus:outline-none" />
            <button type="submit" disabled={loading || !question.trim()}
              className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40">
              {loading ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} 질문
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {EXAMPLES.map(x => (
              <button type="button" key={x} onClick={() => submit(x)} className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-700 hover:bg-slate-200">{x}</button>
            ))}
            <span className="ml-auto inline-flex items-center gap-3">
              <label className="inline-flex items-center gap-1 text-slate-600">
                <select value={mode} onChange={e => setMode(e.target.value as 'llm' | 'template')} className="rounded border border-slate-200 px-1 py-0.5">
                  <option value="llm">문장: LLM (숫자 검증)</option>
                  <option value="template">문장: 고정 템플릿</option>
                </select>
              </label>
            </span>
          </div>
        </form>

        {error && <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>}

        <div className="space-y-4">
          <section className="min-w-0 space-y-3">
            <h2 ref={agentHead} className="scroll-mt-2 text-lg font-semibold uppercase tracking-wider text-indigo-700">온톨로지 에이전트</h2>
            {loading && !run && <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 추론하고 문장으로 옮기는 중…</div>}
            {bypass && (
              <>
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                  <b>일반 에이전트 답변</b> — {bypass.reason}{!result && <Loader2 size={14} className="ml-2 inline animate-spin" />}
                </div>
                <article className="prose prose-sm max-w-none rounded-lg border border-slate-200 bg-white p-5 prose-headings:mb-2 prose-headings:mt-4 prose-table:text-xs">
                  <ReactMarkdown remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{result?.mode === 'general' ? result.answer : bypass.text.replace(/^\s*\**질문 해석[^\n]*(\n+|$)/, '')}</ReactMarkdown>
                </article>
              </>
            )}
            {result?.mode === 'clarify' && !result.trace && (
              <article className="prose prose-sm max-w-none rounded-lg border border-slate-200 bg-white p-5">
                <ReactMarkdown remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{result.answer}</ReactMarkdown>
              </article>
            )}
            {run && !bypass && result?.mode !== 'clarify' && !result?.trace?.query?.unresolved && <OntologyRun run={run} finalChart={tid => {
              const t = trace?.targets.find(x => x.target === tid);
              const d = result?.stage3?.[tid];
              if (!t || !d || t.out_of_range) return null;
              // whole history on the left; on the right, every month the deep-learning forecast covers
              const first = Object.keys(d.history).sort()[0];
              const last = [...d.path].reverse().find(p => p.dlinear != null)?.month ?? d.path[d.path.length - 1]?.month;
              return <AnalysisChart t={d} from={first} to={last} highlight={[t.window.months[0].month, t.window.months[t.window.months.length - 1].month]} />;
            }} />}
            {result && trace && (
              <>
                <article ref={answerBox} className="prose prose-sm max-w-none rounded-lg border border-slate-200 bg-white p-5 prose-headings:mb-2 prose-headings:mt-4 prose-table:text-xs">
                  <ReactMarkdown remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{result.answer}</ReactMarkdown>
                </article>
                <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold text-slate-700">추론 trace — 1단계 딥러닝 정량분석 · 2단계 2차 지식 · 3단계 종합에서 고른 결과</h3>
                    <button onClick={() => setShowJson(s => !s)} className="text-xs text-slate-500 hover:text-slate-800">{showJson ? 'JSON 닫기' : 'JSON 보기'}</button>
                  </div>
                  {trace.targets.map(t => t.out_of_range
                    ? <p key={t.target} className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{t.label}: {t.note}</p>
                    : <TargetTraceView key={t.target} t={t} />)}
                  {showJson && <pre className="max-h-96 overflow-auto rounded bg-slate-900 p-3 text-[11px] text-slate-100">{JSON.stringify(trace, null, 2)}</pre>}
                </div>
              </>
            )}
          </section>
        </div>

        {history.length > 0 && (
          <section className="rounded-lg border border-slate-200 bg-white p-3">
            <h3 className="mb-1 text-xs font-semibold text-slate-700">이번 세션의 온톨로지 응답 기록 — 일관성 확인</h3>
            <p className="mb-2 text-xs text-slate-500">표현이 달라도 같은 질의로 해석되면 추론 ID와 숫자가 같습니다.</p>
            <table className="w-full text-xs">
              <thead className="text-left text-slate-500"><tr><th className="py-1 pr-2 font-medium">시각</th><th className="pr-2 font-medium">질문</th><th className="pr-2 font-medium">추론 ID</th><th className="pr-2 font-medium">답</th><th className="font-medium">질문 기간 · 대상별 합계</th></tr></thead>
              <tbody>
                {history.map((h, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    <td className="py-1 pr-2 text-slate-500">{h.at}</td>
                    <td className="pr-2 text-slate-800">{h.question}</td>
                    <td className="pr-2 font-mono text-slate-700">{h.trace_id}</td>
                    <td className="pr-2 text-slate-500">{h.cached ? '재사용' : '신규'} · {h.mode}</td>
                    <td className="tabular-nums text-slate-700">{h.period} · {h.forecasts.map(f => `${f.label} ${n(f.total)}`).join(' · ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </div>
    </main>
  );
}
