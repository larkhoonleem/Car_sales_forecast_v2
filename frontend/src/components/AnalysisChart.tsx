'use client';

import { useMemo, useState } from 'react';
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ReferenceDot, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';

// Validated reference palette: slots 1 and 2 pass all-pairs CVD checks; actuals use neutral ink.
const C = { actual: '#3d3d3a', dlinear: '#2a78d6', final: '#eb6834', band: '#2a78d6', grid: '#e7e5e0', event: '#a8a69e', axis: '#6b6a64' };

export type Annotation = {
  month: string; phase: 'past' | 'forecast'; kind: string; direction: 'up' | 'down' | 'mixed'; units: number | null;
  label: string; comment: string; strength: string; rules: string[]; more?: string[];
  headline?: string; body?: string;  // briefing-style explanation written at question time
};
export type PathRow = { month: string; dlinear: number | null; dlinear_band: [number, number] | null; base: number;
  effects: Record<string, number>; effect_pct: number; final: number;
  proxy?: { dlinear: number | null; base: number; final: number }; europe_factor?: number | null; europe_range?: [number, number] | null; europe_basis?: string };
export type EuropeBlock = { ratio_12m: number | null; factor_12m: number | null; method: string; countries: number; shares: Record<string, number>;
  brand: { scope: string; factor: number; basis: string; verified: string }; proxy_measure: string; proxy_history: Record<string, number> };
export type SynthesisTarget = {
  target: string; label: string; market: string; measure: string; cutoff: string; data_last_month: string; data_gap: string[];
  europe?: EuropeBlock | null;
  history: Record<string, number>; recent_level: number; abnormal: Record<string, string>;
  dlinear: { ok: boolean; reason: string | null; window: number[] | null; fitted: Record<string, number>;
    backtest: Record<string, { n: number; median_ape: number | null }> | null; notes: string[] };
  reliability: { weight: number; candidates: { weight: number; median_ape_3m: number | null; n: number }[]; record: Record<string, { n: number; median_ape: number | null }> };
  signals: { rule: string; name: string; direction: string; months: string[]; strength: string; effect_pct: number; basis_used: string;
    rationale: string; clipped: boolean; cause: string; measured: { basis: string; by_month: Record<string, number> };
    analyst: { value_text: string; period: string; scope: string; chain_id: string; date: string; source: string; url: string; grade?: string | null; origin?: string }[];
    source?: 'mi' | 'ontology' | 'map'; component?: string; statement?: string | null; grade?: string | null;
    upstream?: { edge: string; detail: string }[];
    mi_facts?: { id: string; grade: string; direction: string | null; text: string; published: string; source: string; url: string | null }[];
    mi_score?: { net: number; up: number; down: number; grades: Record<string, number> } | null }[];
  path: PathRow[];
  direction: { dlinear_3m: string | null; ontology_3m: string; agreement: string };
  annotations: Annotation[];
};

const n = (x: number | null | undefined) => (x == null ? '—' : Math.round(x).toLocaleString('en-US'));
const ARROW: Record<string, string> = { up: '▲', down: '▼', mixed: '◆' };

/** Contiguous runs of event months, for shading. */
function eventRanges(abnormal: Record<string, string>, from: string, to: string) {
  const months = Object.keys(abnormal).filter(m => m >= from && m <= to).sort();
  const runs: { x1: string; x2: string; label: string }[] = [];
  for (const m of months) {
    const last = runs[runs.length - 1];
    const label = abnormal[m].split(' (')[0];
    const prevMonth = last ? last.x2 : '';
    const [y, mo] = prevMonth.split('-').map(Number);
    const next = prevMonth ? `${mo === 12 ? y + 1 : y}-${String(mo === 12 ? 1 : mo + 1).padStart(2, '0')}` : '';
    if (last && next === m && last.label === label) last.x2 = m; else runs.push({ x1: m, x2: m, label });
  }
  return runs;
}

function Badge({ cx, cy, index, direction, onEnter, onLeave }: {
  cx?: number; cy?: number; index: number; direction: string; onEnter: (x: number, y: number) => void; onLeave: () => void;
}) {
  if (cx == null || cy == null) return null;
  const up = direction === 'up';
  const y = up ? cy + 16 : cy - 16;
  return (
    <g onMouseEnter={() => onEnter(cx, y)} onMouseLeave={onLeave} style={{ cursor: 'help' }}>
      <circle cx={cx} cy={y} r={14} fill="transparent" />
      <line x1={cx} y1={cy} x2={cx} y2={up ? y - 8 : y + 8} stroke="#52514e" strokeWidth={1} />
      <circle cx={cx} cy={y} r={9} fill="#fff" stroke="#52514e" strokeWidth={1.5} />
      <text x={cx} y={y + 3.5} textAnchor="middle" fontSize={10} fontWeight={600} fill="#0b0b0b">{index}</text>
      <circle cx={cx} cy={cy} r={3.5} fill="#0b0b0b" stroke="#fff" strokeWidth={2} />
    </g>
  );
}

export default function AnalysisChart({ t, from, to, highlight }: { t: SynthesisTarget; from?: string; to?: string; highlight?: [string, string] }) {
  const start = from ?? Object.keys(t.history).sort().slice(-24)[0];
  const end = to ?? t.path[Math.min(11, t.path.length - 1)]?.month ?? t.data_last_month;
  const rows = useMemo(() => {
    const months = new Set<string>([...Object.keys(t.history), ...t.path.map(p => p.month)]);
    const byPath = Object.fromEntries(t.path.map(p => [p.month, p]));
    return Array.from(months).filter(m => m >= start && m <= end).sort().map(m => {
      const p = byPath[m];
      return {
        month: m, actual: t.history[m] ?? null, fitted: t.dlinear.fitted?.[m] ?? null,
        dlinear: p?.dlinear ?? (m === t.data_last_month ? t.history[m] : null),
        band: p?.dlinear_band ?? null, final: p?.final ?? (m === t.data_last_month ? t.history[m] : null),
        base: p?.base ?? null, effects: p?.effects ?? {},
      };
    });
  }, [t, start, end]);
  const notes = t.annotations.filter(a => a.month >= start && a.month <= end && a.units != null);
  const events = eventRanges(t.abnormal, start, end);
  const [hover, setHover] = useState<{ i: number; x: number; y: number } | null>(null);  // badge under the pointer
  const note = hover ? notes[hover.i] : null;

  return (
    <div className="space-y-3">
      <div className="relative h-[360px] w-full" role="img" aria-label={`${t.label} 실적, 딥러닝 정량분석 예측, 종합 예측 그래프`}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 28, right: 24, bottom: 4, left: 8 }}>
            <CartesianGrid stroke={C.grid} vertical={false} />
            <XAxis dataKey="month" tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={{ stroke: C.grid }} interval="preserveStartEnd" minTickGap={24} />
            <YAxis tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={false} width={56} tickFormatter={v => n(v)} />
            {events.map(e => (
              <ReferenceArea key={e.x1 + e.label} x1={e.x1} x2={e.x2} fill={C.event} fillOpacity={0.13} stroke="none"
                label={{ value: e.label.length > 18 ? e.label.slice(0, 18) + '…' : e.label, position: 'insideTop', fontSize: 10, fill: C.axis }} />
            ))}
            {highlight && <ReferenceArea x1={highlight[0]} x2={highlight[1]} fill={C.final} fillOpacity={0.06} stroke={C.final} strokeOpacity={0.3} strokeDasharray="3 3" />}
            <ReferenceLine x={t.data_last_month} stroke={C.axis} strokeDasharray="2 3" label={{ value: `실적 기준 ${t.data_last_month}`, position: 'top', fontSize: 10, fill: C.axis }} />
            <Area dataKey="band" name="딥러닝 정량분석 80% 범위" stroke="none" fill={C.band} fillOpacity={0.12} isAnimationActive={false} connectNulls />
            <Line dataKey="fitted" name="딥러닝 정량분석 적합(과거)" stroke={C.dlinear} strokeWidth={1.5} strokeDasharray="3 3" dot={false} isAnimationActive={false} connectNulls />
            <Line dataKey="actual" name="실적" stroke={C.actual} strokeWidth={2} dot={{ r: 2 }} isAnimationActive={false} connectNulls={false} />
            <Line dataKey="dlinear" name="딥러닝 정량분석 예측" stroke={C.dlinear} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            <Line dataKey="final" name="종합 예측" stroke={C.final} strokeWidth={2.5} dot={{ r: 2.5 }} isAnimationActive={false} connectNulls />
            {notes.map((a, i) => (
              <ReferenceDot key={a.month + a.kind + i} x={a.month} y={a.units ?? 0} r={0} ifOverflow="extendDomain"
                shape={(props: { cx?: number; cy?: number }) => <Badge {...props} index={i + 1} direction={a.direction}
                  onEnter={(x, y) => setHover({ i, x, y })} onLeave={() => setHover(null)} />} />
            ))}
            <Tooltip
              active={hover ? false : undefined}
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null;
                const r = payload[0].payload as (typeof rows)[number];
                return (
                  <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs shadow-sm">
                    <div className="mb-1 font-semibold text-slate-800">{label}</div>
                    {r.actual != null && <div>실적 <b className="tabular-nums">{n(r.actual)}</b></div>}
                    {r.fitted != null && r.actual != null && <div className="text-slate-500">딥러닝 정량분석 적합 {n(r.fitted)}</div>}
                    {r.base != null && (
                      <>
                        <div>딥러닝 정량분석 예측 <b className="tabular-nums">{n(r.dlinear)}</b>{r.band && <span className="text-slate-500"> ({n(r.band[0])}–{n(r.band[1])})</span>}</div>
                        <div className="text-slate-600">신뢰도 반영 기준 {n(r.base)}</div>
                        {Object.entries(r.effects).map(([k, v]) => <div key={k} className="text-slate-600">{k} {v > 0 ? '+' : ''}{v}%</div>)}
                        <div>종합 예측 <b className="tabular-nums">{n(r.final)}</b></div>
                      </>
                    )}
                  </div>
                );
              }}
            />
            <Legend verticalAlign="bottom" height={28} iconType="plainline" wrapperStyle={{ fontSize: 11 }} />
          </ComposedChart>
        </ResponsiveContainer>
        {note && hover && (
          <div className="pointer-events-none absolute z-10 w-[320px] rounded-md border border-slate-200 bg-white px-3 py-2 text-xs shadow-md"
            style={{ left: Math.max(0, hover.x - 160), top: hover.y + 16 }}>
            {note.headline ? (
              <>
                <div className="font-semibold text-slate-900">{note.headline}</div>
                <div className="mt-1 leading-relaxed text-slate-700">{note.body}</div>
                <div className="mt-1.5 text-[10px] text-slate-500">{hover.i + 1}. {note.month} {ARROW[note.direction]} {note.kind} · {note.phase === 'past' ? '과거 실적' : '예측'} · 근거 {note.strength}</div>
              </>
            ) : (
              <>
                <div className="font-medium text-slate-800">{hover.i + 1}. {note.month} {ARROW[note.direction]} {note.kind}</div>
                <div className="mb-1 text-[10px] text-slate-500">{note.phase === 'past' ? '과거 실적' : '예측'} · 근거 {note.strength}</div>
                <div className="text-slate-700">{note.comment}</div>
                {note.more && note.more.length > 0 && <div className="mt-1 text-slate-400">{note.more.join(' / ')}</div>}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
