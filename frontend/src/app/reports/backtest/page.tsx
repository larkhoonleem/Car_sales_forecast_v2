'use client';

import { Fragment, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, CircleAlert, FlaskConical, Loader2, Network, RefreshCw } from 'lucide-react';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Score = { n: number; mae_pp: number; median_ae_pp: number; bias_pp: number; direction_accuracy: number };
type Row = {
  method: string; cutoff: string; target: string; pred_yoy: number; actual_yoy: number; error_pp: number;
  direction_hit: boolean; confidence: string; rationale: string; cited: string[];
};
type Results = {
  generated_at: string; model: string; horizon_months: number; flat_band_pct: number; cutoffs: string[];
  targets: Record<string, string>; cases: number; summary: Record<string, Score>; persona_beats: Record<string, number>;
  by_year: Record<string, Record<string, Score>>; by_target: Record<string, Record<string, Score>>;
  most_cited: [string, number][]; rows: Row[];
};

const METHOD: Record<string, string> = {
  persona: '페르소나 (보고서 지식)', sales_only: '같은 모델, 판매 실적만', seasonal_naive: '작년과 같음', trend_3m: '최근 3개월 추세',
};
const pct = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;

function ScoreTable({ title, rows }: { title: string; rows: Record<string, Record<string, Score>> }) {
  const methods = Object.keys(METHOD);
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-sm font-semibold">{title} <span className="font-normal text-slate-500">· 평균 절대 오차 (%p), 낮을수록 좋음</span></h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="text-left text-xs text-slate-500"><th className="py-1.5 pr-3 font-medium"></th>{methods.map((m) => <th key={m} className="py-1.5 pr-3 font-medium">{METHOD[m]}</th>)}</tr></thead>
          <tbody>
            {Object.entries(rows).map(([key, scores]) => {
              const best = Math.min(...methods.map((m) => scores[m]?.mae_pp ?? Infinity));
              return (
                <tr key={key} className="border-t border-slate-100">
                  <td className="py-1.5 pr-3 text-xs font-medium text-slate-600">{key}</td>
                  {methods.map((m) => <td key={m} className={`py-1.5 pr-3 tabular-nums ${scores[m]?.mae_pp === best ? 'font-semibold text-emerald-700' : ''}`}>{scores[m]?.mae_pp ?? '–'}</td>)}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function BacktestPage() {
  const [results, setResults] = useState<Results | null>(null);
  const [target, setTarget] = useState('Hyundai');
  const [openRow, setOpenRow] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    fetch(`${BACKEND}/api/persona-backtest`)
      .then((r) => r.ok ? r.json() : null)
      .then(setResults)
      .catch(() => setError('API에 연결할 수 없습니다.'))
      .finally(() => setLoading(false));
  }, []);

  async function rerun() {
    setRunning(true);
    setError('');
    try {
      const response = await fetch(`${BACKEND}/api/persona-backtest/run`, { method: 'POST' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? '백테스트에 실패했습니다.');
      setResults(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : '백테스트에 실패했습니다.');
    } finally {
      setRunning(false);
    }
  }

  const byCutoff = useMemo(() => {
    const map: Record<string, Record<string, Row>> = {};
    for (const r of results?.rows ?? []) if (r.target === target) (map[r.cutoff] ??= {})[r.method] = r;
    return Object.entries(map).sort(([a], [b]) => a.localeCompare(b));
  }, [results, target]);

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
          <Link href="/reports/causal" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /><Network size={15} /> 인과 논리 정리</Link>
          <span className="inline-flex items-center gap-2 text-sm font-semibold"><FlaskConical size={16} className="text-indigo-600" /> 페르소나 백테스트</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-6 px-5 py-7">
        {error && <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><CircleAlert size={16} />{error}</div>}
        {loading && <div className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> 불러오는 중…</div>}
        {!loading && !results && (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
            아직 백테스트 결과가 없습니다.
            <div className="mt-4"><button onClick={rerun} disabled={running} className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{running ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} 백테스트 실행</button></div>
          </div>
        )}

        {results && <>
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="max-w-3xl">
                <h1 className="text-2xl font-semibold tracking-tight">페르소나는 실제로 판매를 예측할 수 있는가</h1>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  {results.cutoffs[0]}부터 {results.cutoffs[results.cutoffs.length - 1]}까지 {results.cutoffs.length}개 시점마다, 그 시점까지 나온 보고서와 판매 실적만 주고
                  다음 {results.horizon_months}개월 판매 합계의 전년 대비 증감률을 예측하게 한 뒤 실제 판매(GoodCarBadCar)와 비교했습니다. 공통 평가 사례 {results.cases}건.
                </p>
                <p className="mt-2 text-xs leading-5 text-slate-500">
                  모델이 학습 데이터에 포함된 과거 판매를 기억할 수 있어, 같은 모델에 판매 실적만 준 결과와 비교합니다. 둘의 차이가 보고서 지식의 기여에 가깝습니다.
                </p>
              </div>
              <button onClick={rerun} disabled={running} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                {running ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} 다시 실행
              </button>
            </div>
          </section>

          <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(results.summary).map(([m, s]) => (
              <div key={m} className={`rounded-2xl border p-4 shadow-sm ${m === 'persona' ? 'border-indigo-300 bg-indigo-50' : 'border-slate-200 bg-white'}`}>
                <p className="text-xs font-medium text-slate-500">{METHOD[m]}</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums">{s.mae_pp}<span className="text-sm font-normal text-slate-500">%p</span></p>
                <p className="text-xs text-slate-500">평균 절대 오차 · 방향 정확도 {(s.direction_accuracy * 100).toFixed(0)}% · 편향 {pct(s.bias_pp)}</p>
                {m !== 'persona' && results.persona_beats[m] !== undefined && <p className="mt-1 text-xs text-indigo-700">페르소나가 더 정확했던 비율 {(results.persona_beats[m] * 100).toFixed(0)}%</p>}
              </div>
            ))}
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            <ScoreTable title="연도별" rows={results.by_year} />
            <ScoreTable title="대상별" rows={results.by_target} />
          </div>

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-sm font-semibold">시점별 예측과 실제</h2>
              <select value={target} onChange={(e) => setTarget(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1 text-sm">
                {Object.entries(results.targets).map(([k, label]) => <option key={k} value={k}>{label} ({k})</option>)}
              </select>
            </div>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-slate-500">
                  <th className="py-1.5 pr-3 font-medium">시점 (다음 {results.horizon_months}개월)</th><th className="py-1.5 pr-3 font-medium">실제</th>
                  {Object.keys(METHOD).map((m) => <th key={m} className="py-1.5 pr-3 font-medium">{METHOD[m]}</th>)}
                </tr></thead>
                <tbody>
                  {byCutoff.map(([cutoff, rows]) => (
                    <Fragment key={cutoff}>
                      <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => setOpenRow(openRow === cutoff ? null : cutoff)}>
                        <td className="py-1.5 pr-3 text-xs text-slate-600">{cutoff}</td>
                        <td className="py-1.5 pr-3 font-semibold tabular-nums">{rows.persona ? pct(rows.persona.actual_yoy) : '–'}</td>
                        {Object.keys(METHOD).map((m) => (
                          <td key={m} className={`py-1.5 pr-3 tabular-nums ${rows[m] ? (rows[m].direction_hit ? '' : 'text-rose-600') : ''}`}>
                            {rows[m] ? <>{pct(rows[m].pred_yoy)} <span className="text-[11px] text-slate-400">({Math.abs(rows[m].error_pp).toFixed(1)})</span></> : '–'}
                          </td>
                        ))}
                      </tr>
                      {openRow === cutoff && rows.persona && (
                        <tr><td colSpan={2 + Object.keys(METHOD).length} className="bg-indigo-50/50 px-3 py-2 text-xs leading-5 text-slate-700">
                          <p><span className="font-semibold">페르소나 근거 ({rows.persona.confidence}):</span> {rows.persona.rationale}</p>
                          {rows.persona.cited.length > 0 && <p className="mt-1 flex flex-wrap gap-1">{rows.persona.cited.map((c) => <span key={c} className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px]">{c}</span>)}</p>}
                          {rows.sales_only && <p className="mt-1 text-slate-500"><span className="font-semibold">판매 실적만:</span> {rows.sales_only.rationale}</p>}
                        </td></tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-xs text-slate-500">괄호는 절대 오차(%p), 빨간색은 방향(±{results.flat_band_pct}% 보합 구간)을 틀린 경우. 행을 누르면 페르소나의 근거와 인용 규칙이 보입니다.</p>
          </section>

          {results.most_cited.length > 0 && (
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="text-sm font-semibold">페르소나가 가장 많이 인용한 판단 규칙·패턴</h2>
              <p className="mt-2 flex flex-wrap gap-2 text-xs">{results.most_cited.map(([id, n]) => <span key={id} className="rounded-full bg-indigo-50 px-2.5 py-1 text-indigo-800">{id} · {n}회</span>)}</p>
              <p className="mt-2 text-xs text-slate-500">번호의 내용은 인과 논리 정리 페이지와 agents/hyundai_analyst/knowledge.md에 있습니다.</p>
            </section>
          )}

          <p className="text-center text-xs text-slate-400">{results.model} · {new Date(results.generated_at).toLocaleString()} · data/evidence/persona_backtest/</p>
        </>}
      </div>
    </main>
  );
}
