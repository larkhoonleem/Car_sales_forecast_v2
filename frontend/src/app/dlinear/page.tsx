'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, BarChart3, Cpu, Loader2, Network, Newspaper } from 'lucide-react';
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';
// Same validated palette as the analysis chart: actuals neutral ink, DLinear slot 1.
const C = { actual: '#3d3d3a', dlinear: '#2a78d6', grid: '#e7e5e0', event: '#a8a69e', axis: '#6b6a64' };

type FitRow = { month: string; fitted: number; actual: number; error_pct: number; abnormal: boolean };
type Diag = {
  target: string; label: string; market: string; role: string; competes_with: string; status: string; reason?: string;
  data?: { first: string; last: string; months: number; unit: string };
  model?: { lookback: number; horizon: number; trained_on_last_month: string; notes: string[] };
  training?: { inputs: string; method: string; setting: string; months: number; examples: number; lookback: number; alpha: number;
    excluded_months: string[]; fit_rmse_units: number; residual_q: [number, number] };
  history?: Record<string, number>; fitted?: Record<string, number>;
  forecast?: { month: string; forecast: number; lower: number; upper: number }[];
  abnormal?: Record<string, string>;
  fit_recent?: FitRow[];
  diagnosis?: { fit_median_ape: number | null; recent_fit_bias_pct: number | null; next3_avg: number; last3_avg: number | null;
    last_actual: number | null; next3_vs_last3_pct: number | null };
};
type Payload = { model_version: string; trained_at: string; settings: Record<string, unknown>; targets: Record<string, Diag> };

const n = (x: number | null | undefined) => (x == null ? '—' : Math.round(x).toLocaleString('en-US'));
const pct = (x: number | null | undefined) => (x == null ? '—' : `${x > 0 ? '+' : ''}${x.toFixed(1)}%`);
const tone = (x: number | null | undefined) => (x == null ? 'text-slate-400' : Math.abs(x) <= 15 ? 'text-slate-700' : 'text-rose-700 font-semibold');

function Summary({ rows, selected, onSelect }: { rows: Diag[]; selected: string; onSelect: (t: string) => void }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table className="w-full min-w-[760px] text-xs">
        <thead className="border-b border-slate-200 bg-slate-50 text-left text-slate-500">
          <tr>
            <th className="px-3 py-2 font-medium">차종</th>
            <th className="px-2 text-right font-medium">데이터</th>
            <th className="px-2 text-right font-medium">입력</th>
            <th className="px-2 text-right font-medium">학습 예제</th>
            <th className="px-2 text-right font-medium">적합 오차 중앙값</th>
            <th className="px-2 text-right font-medium">최근 3개월 적합 편향</th>
            <th className="px-2 text-right font-medium">최근 3개월 평균</th>
            <th className="px-2 text-right font-medium">다음 3개월 예측</th>
            <th className="px-3 text-right font-medium">차이</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const g = r.diagnosis;
            return (
              <tr key={r.target} onClick={() => onSelect(r.target)}
                className={`cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50 ${selected === r.target ? 'bg-sky-50' : ''}`}>
                <td className="px-3 py-1.5">
                  <span className="font-medium text-slate-900">{r.label}</span>
                  {r.role === 'primary' && <span className="ml-1.5 rounded bg-indigo-50 px-1 py-0.5 text-[10px] font-semibold text-indigo-700">SK On</span>}
                </td>
                {r.status !== 'ok' ? <td colSpan={8} className="px-2 text-slate-500">{r.reason}</td> : (
                  <>
                    <td className="px-2 text-right tabular-nums">{r.data?.months}개월</td>
                    <td className="px-2 text-right tabular-nums">{r.model?.lookback}개월</td>
                    <td className="px-2 text-right tabular-nums">{r.training?.examples}개</td>
                    <td className="px-2 text-right tabular-nums">{g?.fit_median_ape != null ? `${g.fit_median_ape}%` : '—'}</td>
                    <td className={`px-2 text-right tabular-nums ${tone(g?.recent_fit_bias_pct)}`}>{pct(g?.recent_fit_bias_pct)}</td>
                    <td className="px-2 text-right tabular-nums">{n(g?.last3_avg)}</td>
                    <td className="px-2 text-right tabular-nums">{n(g?.next3_avg)}</td>
                    <td className={`px-3 text-right tabular-nums ${tone(g?.next3_vs_last3_pct)}`}>{pct(g?.next3_vs_last3_pct)}</td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function eventRanges(abnormal: Record<string, string>, from: string) {
  const out: { x1: string; x2: string; label: string }[] = [];
  for (const m of Object.keys(abnormal).filter(x => x >= from).sort()) {
    const last = out[out.length - 1];
    if (last && last.label === abnormal[m]) last.x2 = m; else out.push({ x1: m, x2: m, label: abnormal[m] });
  }
  return out;
}

function Detail({ d }: { d: Diag }) {
  const tr = d.training!;
  const start = Object.keys(d.history!).sort().slice(-36)[0];
  const rows = useMemo(() => {
    const fc = Object.fromEntries(d.forecast!.map(f => [f.month, f]));
    const months = Array.from(new Set([...Object.keys(d.history!), ...d.forecast!.map(f => f.month)])).filter(m => m >= start).sort();
    return months.map(m => ({
      month: m, actual: d.history![m] ?? null, fitted: d.fitted![m] ?? null,
      forecast: fc[m]?.forecast ?? (m === d.data!.last ? d.history![m] : null),
      band: fc[m] ? [fc[m].lower, fc[m].upper] : null,
    }));
  }, [d, start]);
  const events = eventRanges(d.abnormal ?? {}, start);

  return (
    <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{d.label}</h2>
        <span className="text-xs text-slate-500">{d.data!.unit} · 데이터 {d.data!.first}–{d.data!.last} ({d.data!.months}개월) · 학습 마지막 달 {d.model!.trained_on_last_month}</span>
      </div>

      <div className="h-[340px] w-full" role="img" aria-label={`${d.label} 실적, DLinear 적합, 예측 그래프`}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 20, right: 24, bottom: 4, left: 8 }}>
            <CartesianGrid stroke={C.grid} vertical={false} />
            <XAxis dataKey="month" tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={{ stroke: C.grid }} interval="preserveStartEnd" minTickGap={24} />
            <YAxis tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={false} width={56} tickFormatter={v => n(v)} />
            {events.map(e => (
              <ReferenceArea key={e.x1 + e.label} x1={e.x1} x2={e.x2} fill={C.event} fillOpacity={0.13} stroke="none"
                label={{ value: e.label.length > 16 ? e.label.slice(0, 16) + '…' : e.label, position: 'insideTop', fontSize: 10, fill: C.axis }} />
            ))}
            <ReferenceLine x={d.data!.last} stroke={C.axis} strokeDasharray="2 3" label={{ value: `학습 마지막 ${d.data!.last}`, position: 'top', fontSize: 10, fill: C.axis }} />
            <Area dataKey="band" name="학습 잔차 범위(10–90%)" stroke="none" fill={C.dlinear} fillOpacity={0.12} isAnimationActive={false} connectNulls />
            <Line dataKey="actual" name="실적" stroke={C.actual} strokeWidth={2} dot={{ r: 2 }} isAnimationActive={false} connectNulls={false} />
            <Line dataKey="fitted" name="적합(최종 모델, 과거)" stroke={C.dlinear} strokeWidth={1.5} strokeDasharray="3 3" dot={false} isAnimationActive={false} connectNulls />
            <Line dataKey="forecast" name="예측" stroke={C.dlinear} strokeWidth={2.5} dot={false} isAnimationActive={false} connectNulls />
            <Tooltip content={({ active, payload, label }) => {
              if (!active || !payload?.length) return null;
              const r = payload[0].payload as (typeof rows)[number];
              return (
                <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs shadow-sm">
                  <div className="mb-1 font-semibold text-slate-800">{label}</div>
                  {r.actual != null && <div>실적 <b className="tabular-nums">{n(r.actual)}</b></div>}
                  {r.fitted != null && <div className="text-slate-600">적합 {n(r.fitted)}{r.actual ? ` (${pct((r.fitted / r.actual - 1) * 100)})` : ''}</div>}
                  {r.band && <div>예측 <b className="tabular-nums">{n(r.forecast)}</b> <span className="text-slate-500">({n(r.band[0])}–{n(r.band[1])})</span></div>}
                  {d.abnormal?.[label as string] && <div className="mt-1 text-slate-500">{d.abnormal[label as string]}</div>}
                </div>
              );
            }} />
            <Legend verticalAlign="bottom" height={28} iconType="plainline" wrapperStyle={{ fontSize: 11 }} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-md border border-slate-200 p-3 text-xs">
          <div className="mb-2 font-semibold text-slate-800">모델</div>
          <dl className="grid grid-cols-[auto,1fr] gap-x-3 gap-y-1">
            <dt className="text-slate-500">입력</dt><dd>{tr.inputs} — 최근 {tr.lookback}개월</dd>
            <dt className="text-slate-500">출력</dt><dd>이 차종의 다음 1개월</dd>
            <dt className="text-slate-500">설정</dt><dd>{tr.setting} · 백테스트·설정 선택 없음</dd>
            <dt className="text-slate-500">학습</dt><dd>{tr.method}, 가중치 {2 * tr.lookback + 1}개</dd>
            <dt className="text-slate-500">학습 예제</dt><dd>{tr.examples}개 (정책 왜곡 달 {tr.excluded_months.length}개월은 정답에서 제외, 입력은 직전 3개월 수준으로 대체)</dd>
            <dt className="text-slate-500">2개월 이후</dt><dd>자기 예측값을 입력 끝에 붙여 한 달씩 굴려서 예측</dd>
            <dt className="text-slate-500">학습 오차(RMSE)</dt><dd>{n(tr.fit_rmse_units)}대</dd>
            <dt className="text-slate-500">범위</dt><dd>학습 잔차의 10%·90% 값({n(tr.residual_q[0])}대 / {n(tr.residual_q[1])}대) × √(몇 개월 앞)</dd>
            {d.model!.notes.length > 0 && <><dt className="text-slate-500">메모</dt><dd>{d.model!.notes.join('; ')}</dd></>}
          </dl>
        </div>
        <div className="rounded-md border border-slate-200 p-3 text-xs">
          <div className="mb-2 font-semibold text-slate-800">최근 12개월 적합 (최종 모델이 그 전 달까지로 계산한 값)</div>
          <table className="w-full">
            <thead className="text-left text-slate-500"><tr><th className="font-medium">달</th><th className="text-right font-medium">적합</th><th className="text-right font-medium">실적</th><th className="text-right font-medium">오차</th></tr></thead>
            <tbody>
              {[...(d.fit_recent ?? [])].reverse().map(r => (
                <tr key={r.month} className={r.abnormal ? 'text-slate-400' : ''}>
                  <td>{r.month}{r.abnormal ? ' (정책 왜곡)' : ''}</td><td className="text-right tabular-nums">{n(r.fitted)}</td>
                  <td className="text-right tabular-nums">{n(r.actual)}</td><td className={`text-right tabular-nums ${r.abnormal ? '' : tone(r.error_pct)}`}>{pct(r.error_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export default function DlinearPage() {
  const [data, setData] = useState<Payload | null>(null);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState('Hyundai_Ioniq5');
  const [market, setMarket] = useState<'US' | 'EU' | 'KR'>('US');
  useEffect(() => {
    fetch(`${BACKEND}/api/dlinear/diagnostics`).then(r => r.json()).then(setData).catch(e => setError(String(e)));
  }, []);
  const rows = useMemo(() => Object.values(data?.targets ?? {}).filter(r => r.market === market)
    .sort((a, b) => (a.role === b.role ? a.label.localeCompare(b.label) : a.role === 'primary' ? -1 : 1)), [data, market]);
  useEffect(() => {
    if (rows.length && !rows.some(r => r.target === selected)) setSelected(rows[0].target);
  }, [rows, selected]);
  const d = data?.targets[selected];

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4">
          <div className="flex items-center gap-4 text-sm">
            <Link href="/" className="inline-flex items-center gap-2 text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 일반 질문 응답</Link>
            <Link href="/analysis" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><BarChart3 size={14} /> 종합 분석</Link>
            <Link href="/ask-ontology" className="text-slate-500 hover:text-slate-900">온톨로지 Q&A</Link>
            <Link href="/briefing" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><Newspaper size={14} /> 브리핑</Link>
            <Link href="/ontology" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><Network size={14} /> 온톨로지 뷰어</Link>
          </div>
          <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-5 px-5 py-7">
        <div>
          <div className="mb-1 inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sky-700"><Cpu size={14} /> 1단계 DLinear</div>
          <h1 className="text-2xl font-semibold tracking-tight">DLinear 학습 결과</h1>
          <p className="mt-1 text-sm text-slate-600">
            SK On 타겟 차종과 경쟁 차종의 차종별 DLinear 모델. 입력은 이 차종 판매만(정규화 없음), 출력은 다음 1개월, 최소제곱 학습, 벌점·백테스트·설정 선택 없음.
          </p>
        </div>

        {error && <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>}
        {!data && !error && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 불러오는 중…</div>}

        {data && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
              <span>모델 {data.model_version} · 학습 {data.trained_at?.slice(0, 16).replace('T', ' ')} UTC · {Object.keys(data.targets).length}개 차종</span>
              <div className="inline-flex rounded-md border border-slate-300 bg-white p-0.5">
                {(['US', 'EU', 'KR'] as const).map(m => (
                  <button key={m} onClick={() => setMarket(m)}
                    className={`rounded px-3 py-1 text-xs font-medium ${market === m ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
                    {{ US: '미국', EU: '유럽', KR: '한국' }[m]}
                  </button>
                ))}
              </div>
            </div>
            <Summary rows={rows} selected={selected} onSelect={setSelected} />
            <p className="text-xs text-slate-500">
              적합 = 최종 모델이 각 달을 그 전 달까지의 실적으로 계산한 값(학습에 쓴 달이라 실제 예측 성능보다 좋게 나옴). 적합 오차 중앙값과 최근 3개월 적합 편향은 정책 왜곡 달을 뺍니다.
              차이 = 다음 3개월 예측 평균 ÷ 최근 3개월 평균 − 1. ±15%를 넘으면 붉게 표시합니다. 행을 누르면 아래에 자세히 나옵니다.
            </p>
            {d && d.status === 'ok' && <Detail d={d} />}
          </>
        )}
      </div>
    </main>
  );
}
