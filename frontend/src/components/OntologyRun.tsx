'use client';

import { useMemo, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import CausalMap, { LiveStatus, MapView } from '@/components/CausalMap';

// Same validated palette as the analysis chart: actuals neutral ink, DLinear slot 1, final slot 2.
const C = { actual: '#3d3d3a', dlinear: '#2a78d6', final: '#eb6834', grid: '#e7e5e0', axis: '#6b6a64' };
const n = (x: number | null | undefined) => (x == null ? '—' : Math.round(x).toLocaleString('en-US'));
const sgn = (x: number | null | undefined) => (x == null ? '—' : `${x > 0 ? '+' : ''}${x.toFixed(1)}%`);

export type DlEvent = { target: string; label: string; unit: string; history: Record<string, number>; fitted: Record<string, number>;
  months: string[]; forecast: number[]; lower: number[]; upper: number[]; window: number[]; last_month: string };
export type PathEvent = { target: string; unit: string; history: Record<string, number>;
  path: { month: string; dlinear: number | null; base: number; final: number; effect_pct: number }[] };
export type LogEntry =
  | { kind: 'stage'; stage: number; text: string }
  | { kind: 'edge'; target: string; edge: string; ekind: string; name: string; status: LiveStatus; detail: string; size_avg?: number | null; facts?: number }
  | { kind: 'insight'; title: string; text: string }
  | { kind: 'base'; weight: number; reason: string; check?: string; bias_pct?: number }
  | { kind: 'decision'; edge: string; name: string; effect_pct: number; decided_by: string; estimated: boolean; estimate_basis: string; rationale: string }
  | { kind: 'thesis'; text: string }
  | { kind: 'warning'; text: string };
export type RunState = {
  map: MapView | null; live: Record<string, Record<string, LiveStatus>>; current: { target: string; edge: string } | null;
  log: LogEntry[]; dlinear: Record<string, DlEvent>; paths: Record<string, PathEvent>; answer: string; done: boolean; stage: number;
  contrib: Record<string, Record<string, number>>;  // per target: each edge's size — measured in stage 2, then applied in stage 3
  contribFrom: Record<string, 2 | 3>;                // which stage the sizes come from
  sizes: Record<string, Record<string, number>>;     // stage 2 measured sizes as the paths are passed
};
export const EMPTY_RUN: RunState = { map: null, live: {}, current: null, log: [], dlinear: {}, paths: {}, answer: '', done: false, stage: 0,
  contrib: {}, contribFrom: {}, sizes: {} };

/** Path inference of a target is over: rank its paths by the stage 2 measured size (stage 3 replaces it later). */
function closePaths(s: RunState, target?: string): RunState {
  if (!target || s.contribFrom[target] || !s.sizes[target]) return s;
  return { ...s, current: null, contrib: { ...s.contrib, [target]: s.sizes[target] }, contribFrom: { ...s.contribFrom, [target]: 2 } };
}

/** Fold one streamed event into the run state. */
export function reduceRun(s: RunState, ev: Record<string, any>): RunState {  // eslint-disable-line @typescript-eslint/no-explicit-any
  switch (ev.type) {
    case 'map': return { ...s, map: ev.map };
    case 'stage': return { ...(ev.target && s.live[ev.target] ? closePaths(s, ev.target) : s), stage: ev.stage, log: [...s.log, { kind: 'stage', stage: ev.stage, text: ev.text }] };
    case 'dlinear': return { ...s, dlinear: { ...s.dlinear, [ev.target]: ev as DlEvent } };
    case 'edge': return {
      ...s, current: { target: ev.target, edge: ev.edge },
      sizes: ev.size_avg ? { ...s.sizes, [ev.target]: { ...(s.sizes[ev.target] ?? {}), [ev.edge]: ev.size_avg } } : s.sizes,
      live: { ...s.live, [ev.target]: { ...(s.live[ev.target] ?? {}), [ev.edge]: ev.status } },
      log: [...s.log, { kind: 'edge', target: ev.target, edge: ev.edge, ekind: ev.kind, name: ev.name, status: ev.status, detail: ev.detail,
        size_avg: ev.size_avg, facts: ev.facts }],
    };
    case 'insight': { const c = closePaths(s, ev.target); return { ...c, log: [...c.log, { kind: 'insight', title: ev.title, text: ev.text }] }; }
    case 'base': return { ...s, current: null, log: [...s.log, { kind: 'base', weight: ev.weight, reason: ev.reason, check: ev.check, bias_pct: ev.bias_pct }] };
    case 'decision': return { ...s, current: null,
      contrib: { ...s.contrib, [ev.target]: { ...(s.contribFrom[ev.target] === 3 ? s.contrib[ev.target] : {}), [ev.edge]: ev.effect_pct ?? 0 } },
      contribFrom: { ...s.contribFrom, [ev.target]: 3 }, log: [...s.log, { kind: 'decision', edge: ev.edge, name: ev.name, effect_pct: ev.effect_pct, decided_by: ev.decided_by,
      estimated: ev.estimated, estimate_basis: ev.estimate_basis, rationale: ev.rationale }] };
    case 'path': return { ...s, paths: { ...s.paths, [ev.target]: ev as PathEvent } };
    case 'thesis': return { ...s, log: [...s.log, { kind: 'thesis', text: ev.text }] };
    case 'answer_chunk': return { ...s, answer: s.answer + ev.text };
    case 'warning': case 'error': return { ...s, log: [...s.log, { kind: 'warning', text: ev.text }] };
    case 'final': return { ...s, done: true, current: null };
    default: return s;
  }
}

function LiveChart({ dl, path }: { dl?: DlEvent; path?: PathEvent }) {
  const rows = useMemo(() => {
    if (!dl && !path) return [];
    const hist = path?.history ?? dl?.history ?? {};
    const fc: Record<string, { dlinear?: number | null; band?: [number, number] | null; final?: number | null }> = {};
    if (path) path.path.forEach(p => { fc[p.month] = { dlinear: p.dlinear, final: p.final }; });
    else if (dl) dl.months.forEach((m, i) => { fc[m] = { dlinear: dl.forecast[i], band: [dl.lower[i], dl.upper[i]] }; });
    if (dl && path && path.unit === dl.unit) dl.months.forEach((m, i) => { if (fc[m]) fc[m].band = [dl.lower[i], dl.upper[i]]; });
    const last = Object.keys(hist).sort().slice(-1)[0];
    const months = Array.from(new Set([...Object.keys(hist), ...Object.keys(fc)])).sort().slice(-36);
    return months.map(m => ({
      month: m, actual: hist[m] ?? null,
      dlinear: fc[m]?.dlinear ?? (m === last ? hist[m] : null), band: fc[m]?.band ?? null,
      final: fc[m]?.final ?? (path && m === last ? hist[m] : null),
    }));
  }, [dl, path]);
  if (!rows.length) return <div className="flex h-[260px] items-center justify-center text-xs text-slate-400">딥러닝 정량분석 예측을 불러오는 중…</div>;
  const last = Object.keys(path?.history ?? dl?.history ?? {}).sort().slice(-1)[0];
  return (
    <div>
      <div className="mb-1 text-[11px] text-slate-500">{path ? path.unit : dl?.unit} · 딥러닝 정량분석(입력 {dl?.window?.[0]}개월 → 다음 1개월){path ? ' · 주황 = 3단계 종합 예측' : ''}</div>
      <div className="h-[260px] w-full" role="img" aria-label="실적, 딥러닝 정량분석 예측, 종합 예측 그래프">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 12, right: 16, bottom: 0, left: 4 }}>
            <CartesianGrid stroke={C.grid} vertical={false} />
            <XAxis dataKey="month" tick={{ fontSize: 10, fill: C.axis }} tickLine={false} axisLine={{ stroke: C.grid }} interval="preserveStartEnd" minTickGap={28} />
            <YAxis tick={{ fontSize: 10, fill: C.axis }} tickLine={false} axisLine={false} width={48} tickFormatter={v => n(v)} />
            {last && <ReferenceLine x={last} stroke={C.axis} strokeDasharray="2 3" />}
            <Area dataKey="band" name="딥러닝 정량분석 범위" stroke="none" fill={C.dlinear} fillOpacity={0.12} isAnimationActive={false} connectNulls />
            <Line dataKey="actual" name="실적" stroke={C.actual} strokeWidth={2} dot={{ r: 1.5 }} isAnimationActive={false} connectNulls={false} />
            <Line dataKey="dlinear" name="딥러닝 정량분석 예측" stroke={C.dlinear} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            {path && <Line dataKey="final" name="종합 예측" stroke={C.final} strokeWidth={2.5} dot={{ r: 2 }} isAnimationActive={false} connectNulls />}
            <Tooltip formatter={(v: unknown) => (Array.isArray(v) ? `${n(v[0])}–${n(v[1])}` : n(v as number))} contentStyle={{ fontSize: 11 }} />
            <Legend verticalAlign="bottom" height={22} iconType="plainline" wrapperStyle={{ fontSize: 10 }} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export default function OntologyRun({ run, finalChart }: {
  run: RunState;
  finalChart?: (target: string) => ReactNode | null;  // once the answer is in: the merged chart (딥러닝 정량분석 + synthesis + turning points)
}) {
  const target = run.current?.target ?? Object.keys(run.live).slice(-1)[0] ?? Object.keys(run.dlinear)[0];
  const targets = Array.from(new Set([...Object.keys(run.dlinear), ...Object.keys(run.paths)]));
  const theses = run.log.flatMap(e => (e.kind === 'thesis' ? [e.text] : []));
  const lastStage = [...run.log].reverse().find(e => e.kind === 'stage')?.text ?? '';
  const stageName = ['', '', '2단계: 온톨로지 지도 실행', '3단계: 종합 판단', '종합 답변 작성', '일반 에이전트 답변 합치기', '결론 합치기'][run.stage] ?? '';

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-lg text-slate-600">
        {/* spins until the final answer is in (the page then scrolls to its conclusion) */}
        {!run.done && <Loader2 size={20} className="animate-spin" />}
        <span className="font-semibold text-slate-800">{run.done ? '완료' : stageName || '시작'}</span>
        {run.current && <span>· 지나가는 경로 <span className="font-mono">{run.current.edge}</span></span>}
      </div>
      <div className="space-y-3">
        <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-2">
          <div className="mb-1 px-1 text-xs font-semibold text-slate-700">온톨로지 지도{target ? ` — ${run.dlinear[target]?.label ?? target}` : ''}
            {target && run.contrib[target] && <span className="ml-2 font-normal text-slate-500">
              {run.contribFrom[target] === 3 ? '기여도 상위 10개 경로 — 3단계 적용 효과' : '기여도 상위 10개 경로 — 2단계 경로 추론의 실측 크기 (3단계 후 갱신)'}</span>}</div>
          {run.map ? <CausalMap map={run.map} targets={1} live={run.live[target] ?? {}} current={run.current && target && run.current.target === target ? run.current.edge : null} compact
            contrib={target && run.contrib[target] ? run.contrib[target] : undefined} />
            : <div className="p-4 text-xs text-slate-400">지도를 불러오는 중…</div>}
        </div>
        <div className="min-w-0 space-y-2">
          {(targets.length ? targets : [target]).filter(Boolean).map(t => (
            <div key={t} className="rounded-lg border border-slate-200 bg-white p-2">
              {(() => {
                const merged = finalChart?.(t);
                return merged ? (
                  <div data-merged-chart>
                    <div className="mb-1 px-1 text-xs font-semibold text-slate-700">
                      {run.dlinear[t]?.label ?? t} — 실적 · 딥러닝 정량분석 예측 · 종합 예측 · 변곡점 원인 (질문 기간 강조)
                    </div>
                    {merged}
                  </div>
                ) : (
                  <>
                    <div className="mb-1 px-1 text-xs font-semibold text-slate-700">딥러닝 정량분석 예측 — {run.dlinear[t]?.label ?? t}</div>
                    <LiveChart dl={run.dlinear[t]} path={run.paths[t]} />
                  </>
                );
              })()}
            </div>
          ))}
        </div>
      </div>
      {!run.done && theses.map((t, i) => (
        <div key={i} className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2 text-sm leading-relaxed text-indigo-950">
          <b>3단계 판단 요약</b> {t}
        </div>
      ))}
      {run.stage >= 4 && !run.done && (
        <div className="flex items-center gap-2 text-xs font-medium text-slate-700">
          <Loader2 size={14} className="animate-spin text-indigo-600" /> {lastStage}
        </div>
      )}
    </div>
  );
}
