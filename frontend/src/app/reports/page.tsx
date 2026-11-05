'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, ArrowUpRight, BrainCircuit, CheckCircle2, CircleAlert, Library, Loader2, Play, Search } from 'lucide-react';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Evidence = {
  report_idx: string; company: string; date: string; title: string;
  brokerage: string; url: string; excerpt: string; tone: string;
};
type Subagent = {
  id: string; name: string; description: string; matching_reports_5y: number;
  matching_reports_recent: number; matching_reports_previous: number;
  change_vs_previous_window: number; recent_tone_counts: Record<string, number>;
  reading: string; recent_evidence: Evidence[]; previous_evidence: Evidence[];
};
type Result = {
  generated_at: string; companies: string[]; latest_report_date: string;
  lookback_months: number; comparison_windows: { recent_start: string; end: string; previous_start: string };
  coverage: { manifest_records: number; reports_loaded: number; duplicate_files_collapsed: number; reports_recent_window: number; reports_previous_window: number };
  assessment: string; tone_screen_note: string; subagents: Subagent[];
};
type Status = { available: boolean; reports: number; companies: Record<string, number>; subagents: number };

const TONE_LABEL: Record<string, string> = {
  supportive: '긍정 표현', cautionary: '주의 표현', mixed: '복합 표현',
};

export default function ReportsPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [company, setCompany] = useState('Both');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    void Promise.all([
      fetch(`${BACKEND}/api/report-agents/status`).then((r) => r.json()).then(setStatus),
      fetch(`${BACKEND}/api/report-agents/latest`).then((r) => r.ok ? r.json() : null).then(setResult),
    ]).catch(() => setError('리서치 API에 연결할 수 없습니다. Docker 서비스 실행 상태를 확인하세요.'));
  }, []);

  async function runAgents() {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(`${BACKEND}/api/report-agents/run`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ companies: company === 'Both' ? ['Hyundai', 'Kia'] : [company], lookback_months: 12 }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? '보고서 분석에 실패했습니다.');
      setResult(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : '보고서 분석에 실패했습니다.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4">
          <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 예측 작업 공간</Link>
          <div className="flex items-center gap-4">
            <Link href="/reports/library" className="inline-flex items-center gap-1.5 rounded-md bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"><Library size={13} /> 보고서 열람</Link>
            <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-7 px-5 py-8">
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm md:p-8">
          <div className="flex flex-wrap items-start justify-between gap-6">
            <div className="max-w-3xl">
              <div className="mb-3 inline-flex items-center gap-2 rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700"><BrainCircuit size={14} /> 다중 에이전트 보고서 조사</div>
              <h1 className="text-3xl font-semibold tracking-tight">현대차·기아 판매에 영향을 주는 요인은?</h1>
              <p className="mt-3 text-sm leading-6 text-slate-600">5개 전문 에이전트가 내려받은 애널리스트 보고서를 살펴보고, 최근 12개월과 직전 12개월을 비교해 원문에서 확인할 수 있는 날짜별 인용문을 제시합니다.</p>
            </div>
            <div className="min-w-56 rounded-xl bg-slate-50 px-4 py-3">
              <div className="text-xs uppercase tracking-wide text-slate-500">보고서 자료</div>
              <div className="mt-1 text-2xl font-semibold">{status?.reports ?? '—'} <span className="text-sm font-normal text-slate-500">건</span></div>
              <div className="mt-1 text-xs text-slate-500">Hyundai {status?.companies?.Hyundai ?? '—'} · Kia {status?.companies?.Kia ?? '—'}</div>
            </div>
          </div>
          <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-5">
            <label htmlFor="company" className="text-sm font-medium text-slate-700">회사</label>
            <select id="company" value={company} onChange={(e) => setCompany(e.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
              <option value="Both">현대차·기아</option><option value="Hyundai">현대차</option><option value="Kia">기아</option>
            </select>
            <button onClick={runAgents} disabled={loading || !status?.available} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60">
              {loading ? <Loader2 size={16} className="animate-spin" /> : <Play size={15} fill="currentColor" />}
              {loading ? '보고서를 읽고 에이전트를 실행하는 중…' : '리서치 에이전트 실행'}
            </button>
            <span className="text-xs text-slate-500">이 근거 선별 작업에는 외부 AI 키가 필요하지 않습니다.</span>
          </div>
        </section>

        {error && <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800"><CircleAlert size={17} />{error}</div>}

        {loading && <div className="flex items-center gap-3 rounded-xl border border-indigo-100 bg-indigo-50 p-5 text-sm text-indigo-900"><Loader2 size={18} className="animate-spin" />첫 실행에서는 PDF 보고서의 텍스트를 추출하며, 이후에는 로컬 캐시를 재사용합니다.</div>}

        {result && !loading && <>
          <section className="rounded-2xl border border-indigo-200 bg-indigo-950 p-6 text-white shadow-sm">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-200"><CheckCircle2 size={15} /> 자료 분석 요약</div>
            <p className="mt-3 text-xl font-medium leading-8">{result.assessment}</p>
            <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-xs text-indigo-200">
              <span>최신 보고서: {result.latest_report_date}</span>
              <span>최근 기간: {result.comparison_windows.recent_start}~{result.comparison_windows.end}</span>
              <span>중복 제외 PDF {result.coverage.reports_loaded}건 분석 · 중복 파일 {result.coverage.duplicate_files_collapsed}건 제외</span>
              <span>최근 기간 보고서 {result.coverage.reports_recent_window}건 · 직전 기간 {result.coverage.reports_previous_window}건</span>
            </div>
            <p className="mt-4 border-t border-indigo-800 pt-3 text-xs leading-5 text-indigo-200">{result.tone_screen_note}</p>
          </section>

          <section className="grid gap-4 md:grid-cols-2">
            {result.subagents.map((agent) => (
              <article key={agent.id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                <div className="border-b border-slate-100 p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div><h2 className="font-semibold">{agent.name}</h2><p className="mt-1 text-xs leading-5 text-slate-500">{agent.description}</p></div>
                    <Search size={17} className="shrink-0 text-indigo-500" />
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2 text-xs">
                    <span className="rounded-md bg-slate-100 px-2 py-1">최근 보고서 {agent.matching_reports_recent}건</span>
                    <span className="rounded-md bg-slate-100 px-2 py-1">직전 {agent.matching_reports_previous}건</span>
                    <span className="rounded-md bg-emerald-50 px-2 py-1 text-emerald-800">긍정 표현 {agent.recent_tone_counts.supportive}건</span>
                    <span className="rounded-md bg-amber-50 px-2 py-1 text-amber-900">주의 표현 {agent.recent_tone_counts.cautionary}건</span>
                  </div>
                  <p className="mt-3 text-sm leading-6 text-slate-700">{agent.reading}</p>
                </div>
                <div className="space-y-3 p-5">
                  {agent.recent_evidence.length === 0 && <p className="text-sm text-slate-500">최근 기간에 일치하는 인용문이 없습니다.</p>}
                  {agent.recent_evidence.map((evidence) => (
                    <div key={`${agent.id}-${evidence.report_idx}`} className="rounded-xl bg-slate-50 p-3.5">
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                        <span>{evidence.date}</span><span>·</span><span>{evidence.company}</span><span>·</span><span>{evidence.brokerage}</span>
                        <span className="ml-auto rounded-full bg-white px-2 py-0.5">{TONE_LABEL[evidence.tone] ?? '복합 표현'}</span>
                      </div>
                      <a href={evidence.url} target="_blank" rel="noreferrer" className="mt-1 inline-flex items-center gap-1 text-sm font-medium text-indigo-700 hover:underline">{evidence.title}<ArrowUpRight size={13} /></a>
                      <p className="mt-2 text-xs leading-5 text-slate-600">{evidence.excerpt}</p>
                    </div>
                  ))}
                  {agent.previous_evidence.length > 0 && <div className="border-t border-slate-100 pt-3">
                    <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-400">직전 기간 참고 자료</h3>
                    {agent.previous_evidence.map((evidence) => (
                      <div key={`${agent.id}-prior-${evidence.report_idx}`} className="mb-2 text-xs leading-5 text-slate-600">
                        <span className="text-slate-400">{evidence.date} · {evidence.company} · </span>
                        <a href={evidence.url} target="_blank" rel="noreferrer" className="font-medium text-indigo-700 hover:underline">{evidence.title}<ArrowUpRight size={11} className="ml-0.5 inline" /></a>
                      </div>
                    ))}
                  </div>}
                </div>
              </article>
            ))}
          </section>
          <p className="text-center text-xs text-slate-400">생성 시각 {new Date(result.generated_at).toLocaleString()} · 내려받은 한경 컨센서스 보고서에서 근거를 수집했습니다.</p>
        </>}
      </div>
    </main>
  );
}
