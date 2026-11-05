'use client';
import React, { useEffect, useMemo, useState } from 'react';
import {
  ComposedChart,
  BarChart,
  Bar,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from 'recharts';
import type { ForecastData, AgencyRecord, FactorGroup, GradCAMData } from '@/types/forecast';

// ── Formatters ───────────────────────────────────────────────────────────────

function fmtSales(value: number): string {
  if (Math.abs(value) >= 1000) return `${(value / 1000).toFixed(0)}K`;
  return String(Math.round(value));
}

function fmtNum(value: number): string {
  if (Math.abs(value) >= 1000) return `${(value / 1000).toFixed(0)}K`;
  if (Math.abs(value) < 10) return value.toFixed(1);
  return String(Math.round(value));
}

const COUNTRY_PALETTE = ['#2563eb', '#dc2626', '#059669', '#d97706', '#7c3aed', '#0891b2'];
const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type PointEvidence = {
  date: string;
  kind: string;
  agents: {
    id: string; name: string; description: string; reading: string;
    matching_reports_recent: number; matching_reports_previous: number;
    recent_tone_counts: Record<string, number>;
    recent_evidence: { report_idx: string; date: string; title: string; brokerage: string; url: string; excerpt: string; tone: string }[];
    previous_evidence: { report_idx: string; date: string; title: string; brokerage: string; url: string; excerpt: string; tone: string }[];
  }[];
};

// ── Sub-chart wrapper ────────────────────────────────────────────────────────

interface SubChartProps {
  title: string;
  data: Record<string, number | string | null | undefined>[];
  children: React.ReactNode;
  height?: number;
}

function SubChart({ title, data, children, height = 180 }: SubChartProps) {
  // Derive explicit January ticks from actual data — robust regardless of start month
  const yearTicks = useMemo(
    () => data.filter((d) => String(d.date).endsWith('-01')).map((d) => String(d.date)),
    [data],
  );

  return (
    <div>
      <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-1">
        {title}
      </p>
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 4, right: 16, left: 8, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.07)" />
          <XAxis
            dataKey="date"
            ticks={yearTicks}
            tickFormatter={(v: string) => v.slice(0, 4)}
            tick={{ fontSize: 10 }}
            tickLine={false}
          />
          <YAxis
            tickFormatter={fmtSales}
            tick={{ fontSize: 10 }}
            tickLine={false}
            axisLine={false}
            width={40}
            domain={[
              (dataMin: number) => Math.floor(dataMin * 0.92),
              (dataMax: number) => Math.ceil(dataMax * 1.05),
            ]}
          />
          <Tooltip
            formatter={(v: number, name: string) => [fmtSales(v), name]}
            labelStyle={{ fontSize: 11 }}
            contentStyle={{ fontSize: 11 }}
          />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          {children}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

// ── Agency chart ─────────────────────────────────────────────────────────────

interface AgencyChartProps {
  data: AgencyRecord[];
}

const AGENCY_COLORS: Record<string, string> = {
  IHS:  '#f97316',
  LMCA: '#0ea5e9',
  HMG:  '#8b5cf6',
};

function AgencyChart({ data }: AgencyChartProps) {
  const keys = data.length > 0 ? Object.keys(data[0]).filter((k) => k !== 'date') : [];
  const yearTicks = useMemo(
    () => data.filter((d) => String(d.date).endsWith('-01')).map((d) => String(d.date)),
    [data],
  );

  return (
    <div className="bg-muted rounded-lg overflow-hidden w-full mt-3">
      <div className="flex items-center gap-2 px-4 py-2.5 border-b border-border">
        <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-orange-100 text-orange-700">기관</span>
        <span className="font-semibold text-sm">시장 전망 기관 예측</span>
      </div>
      <div className="px-4 py-3">
        <ResponsiveContainer width="100%" height={200}>
          <ComposedChart data={data} margin={{ top: 4, right: 16, left: 8, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.07)" />
            <XAxis
              dataKey="date"
              ticks={yearTicks}
              tickFormatter={(v: string) => v.slice(0, 4)}
              tick={{ fontSize: 10 }}
              tickLine={false}
            />
            <YAxis
              tickFormatter={fmtSales}
              tick={{ fontSize: 10 }}
              tickLine={false}
              axisLine={false}
              width={40}
              domain={[
                (dataMin: number) => Math.floor(dataMin * 0.92),
                (dataMax: number) => Math.ceil(dataMax * 1.05),
              ]}
            />
            <Tooltip
              formatter={(v: number, name: string) => [fmtSales(v), name]}
              labelStyle={{ fontSize: 11 }}
              contentStyle={{ fontSize: 11 }}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {keys.map((k, i) => (
              <Line key={k} type="monotone" dataKey={k}
                stroke={AGENCY_COLORS[k] ?? COUNTRY_PALETTE[i % COUNTRY_PALETTE.length]}
                strokeWidth={2} dot={false} name={k} connectNulls={false} />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// ── Factors panel ─────────────────────────────────────────────────────────────

const FACTOR_LABELS: Record<string, string> = {
  gdp_growth:             '국내총생산 성장률',
  cpi:                    '소비자 물가지수',
  interest_rate:          '금리',
  employment_rate:        '고용률',
  exchange_rates:         '환율',
  stock_index:            '주가지수',
  gasoline_price:         '휘발유 가격',
  ev_policy_change_score: '전기차 정책 변화',
  tariff_change_score:    '관세 변화',
};

const FACTOR_THEMES: { label: string; metrics: string[] }[] = [
  { label: '거시경제', metrics: ['gdp_growth', 'cpi', 'interest_rate', 'employment_rate'] },
  { label: '금융·에너지', metrics: ['exchange_rates', 'stock_index', 'gasoline_price'] },
  { label: '정책', metrics: ['ev_policy_change_score', 'tariff_change_score'] },
];

interface FactorsPanelProps {
  factors: FactorGroup[];
}

function FactorChart({ name, data, yDomain }: { name: string; data: FactorGroup['data']; yDomain?: [number, number]; key?: string }) {
  const countries = data.length > 0 ? Object.keys(data[0]).filter((k) => k !== 'date') : [];
  const yearTicks = data
    .filter((d) => String(d.date).endsWith('-01'))
    .map((d) => String(d.date));
  const autoDomain: [(v: number) => number, (v: number) => number] = [
    (dataMin: number) => Math.floor(dataMin * 0.95),
    (dataMax: number) => Math.ceil(dataMax * 1.05),
  ];
  return (
    <div>
      <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-1">
        {FACTOR_LABELS[name] ?? name.replace(/_/g, ' ')}
      </p>
      <ResponsiveContainer width="100%" height={150}>
        <ComposedChart data={data} margin={{ top: 4, right: 8, left: 8, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.07)" />
          <XAxis
            dataKey="date"
            ticks={yearTicks}
            tickFormatter={(v: string) => v.slice(0, 4)}
            tick={{ fontSize: 9 }}
            tickLine={false}
          />
          <YAxis
            tickFormatter={fmtNum}
            tick={{ fontSize: 9 }}
            tickLine={false}
            axisLine={false}
            width={36}
            domain={yDomain ?? autoDomain}
          />
          <Tooltip
            formatter={(v: number, n: string) => [fmtNum(v), n]}
            labelStyle={{ fontSize: 10 }}
            contentStyle={{ fontSize: 10 }}
          />
          <Legend wrapperStyle={{ fontSize: 9 }} />
          {countries.map((country, i) => (
            <Line
              key={country}
              type="monotone"
              dataKey={country}
              name={country}
              stroke={COUNTRY_PALETTE[i % COUNTRY_PALETTE.length]}
              strokeWidth={1.5}
              dot={false}
              connectNulls={false}
            />
          ))}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

function FactorsPanel({ factors }: FactorsPanelProps) {
  const factorMap = new Map(factors.map((f) => [f.name, f]));

  return (
    <div className="bg-muted rounded-lg overflow-hidden w-full mt-3">
      <div className="flex items-center gap-2 px-4 py-2.5 border-b border-border">
        <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-green-100 text-green-700">요인</span>
        <span className="font-semibold text-sm">거시경제 지표</span>
      </div>
      <div className="px-4 py-3 space-y-4">
        {FACTOR_THEMES.map((theme) => {
          const available = theme.metrics.filter((m) => factorMap.has(m));
          // Fall through to unknown factors under the last theme
          if (available.length === 0) return null;
          return (
            <div key={theme.label}>
              <p className="text-xs font-bold text-muted-foreground mb-2 border-b border-border pb-1">
                {theme.label}
              </p>
              <div className="grid grid-cols-2 gap-4">
                {available.map((m) => {
                  const fg = factorMap.get(m)!;
                  const isPolicy = theme.label === '정책';
                  return <FactorChart key={m} name={m} data={fg.data} yDomain={isPolicy ? [-3, 3] : undefined} />;
                })}
              </div>
            </div>
          );
        })}
        {/* Any factors not covered by FACTOR_THEMES */}
        {(() => {
          const known = new Set(FACTOR_THEMES.flatMap((t) => t.metrics));
          const extra = factors.filter((f) => !known.has(f.name));
          if (extra.length === 0) return null;
          return (
            <div>
              <p className="text-xs font-bold text-muted-foreground mb-2 border-b border-border pb-1">
                기타
              </p>
              <div className="grid grid-cols-2 gap-4">
                {extra.map((f) => <FactorChart key={f.name} name={f.name} data={f.data} />)}
              </div>
            </div>
          );
        })()}
      </div>
    </div>
  );
}

// ── Grad-CAM chart ───────────────────────────────────────────────────────────

const GCAM_COLORS = ['#3b82f6', '#f97316', '#8b5cf6', '#10b981', '#ef4444', '#06b6d4', '#f59e0b'];

function GradCAMChart({ gradcam }: { gradcam: GradCAMData }) {
  const sections: { title: string; groups: string[]; data: Record<string, number | string | null>[] }[] = [];

  if (gradcam.trend_gradcam && gradcam.trend_groups) {
    sections.push({ title: '트렌드 기여도', groups: gradcam.trend_groups, data: gradcam.trend_gradcam });
  }
  if (gradcam.seasonal_gradcam && gradcam.seasonal_groups) {
    sections.push({ title: '계절성 기여도', groups: gradcam.seasonal_groups, data: gradcam.seasonal_gradcam });
  }
  if (sections.length === 0) return null;

  return (
    <div className="bg-muted rounded-lg overflow-hidden w-full mt-3">
      <div className="flex items-center gap-2 px-4 py-2.5 border-b border-border">
        <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-rose-100 text-rose-700">설명</span>
        <span className="font-semibold text-sm">입력 특성별 예측 기여도</span>
        <span className="text-xs text-muted-foreground ml-2">예측값에 대한 각 입력 그룹의 영향도</span>
      </div>
      <div className={`px-4 py-3 ${sections.length > 1 ? 'grid grid-cols-2 gap-4' : ''}`}>
        {sections.map(({ title, groups, data }) => {
          const yearTicks = data
            .filter((d) => String(d.date).endsWith('-01'))
            .map((d) => String(d.date));
          return (
            <div key={title}>
              <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-1">{title}</p>
              <ResponsiveContainer width="100%" height={180}>
                <BarChart data={data} margin={{ top: 4, right: 8, left: 8, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.07)" />
                  <XAxis
                    dataKey="date"
                    ticks={yearTicks}
                    tickFormatter={(v: string) => v.slice(0, 4)}
                    tick={{ fontSize: 9 }}
                    tickLine={false}
                  />
                  <YAxis tick={{ fontSize: 9 }} tickLine={false} axisLine={false} width={32} />
                  <Tooltip
                    formatter={(v: number, name: string) => [v.toFixed(4), name]}
                    labelStyle={{ fontSize: 10 }}
                    contentStyle={{ fontSize: 10 }}
                  />
                  <Legend wrapperStyle={{ fontSize: 9 }} />
                  {groups.map((g, i) => (
                    <Bar key={g} dataKey={g} stackId="gcam" fill={GCAM_COLORS[i % GCAM_COLORS.length]} />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

interface Props {
  data: ForecastData;
}

export default function ForecastChart({ data }: Props) {
  const target = data.target;
  const [turningResearch, setTurningResearch] = useState<PointEvidence[]>([]);
  const [turningResearchLoading, setTurningResearchLoading] = useState(false);
  const [turningResearchError, setTurningResearchError] = useState('');
  const outlook = useMemo(() => {
    const actual = data.data.map((row) => row[target]).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    const forecast = data.data.map((row) => row.forecast).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    if (!actual.length || !forecast.length) return null;
    const recent = actual.slice(-Math.min(12, actual.length));
    const recentAverage = recent.reduce((sum, value) => sum + value, 0) / recent.length;
    const forecastAverage = forecast.reduce((sum, value) => sum + value, 0) / forecast.length;
    const change = recentAverage ? (forecastAverage / recentAverage - 1) * 100 : 0;
    return { recentAverage, forecastAverage, change, direction: change > 2 ? '상승' : change < -2 ? '하락' : '보합' };
  }, [data.data, target]);
  const turningAnalysis = useMemo(() => {
    const history = data.data.map((row) => ({ date: String(row.date), sales: row[target] as number | null }))
      .filter((row): row is { date: string; sales: number } => typeof row.sales === 'number' && Number.isFinite(row.sales));
    const smooth = history.map((_, i) => {
      const slice = history.slice(Math.max(0, i - 1), Math.min(history.length, i + 2));
      return slice.reduce((sum, item) => sum + item.sales, 0) / slice.length;
    });
    const sorted = history.map((row) => row.sales).sort((a, b) => a - b);
    // ZigZag on the smoothed series: an extreme is confirmed once the trend
    // reverses by at least the threshold, so peaks and troughs alternate and
    // every major swing (not just the single largest one) is kept.
    const threshold = Math.max(250, (sorted[Math.floor(sorted.length / 2)] ?? 0) * 0.2);
    const turns: { index: number; kind: 'peak' | 'trough' }[] = [];
    let direction: 'up' | 'down' | null = null;
    let high = 0;
    let low = 0;
    for (let i = 1; i < smooth.length; i++) {
      if (direction !== 'down') {
        if (smooth[i] >= smooth[high]) high = i;
        else if (smooth[high] - smooth[i] >= threshold) {
          if (direction === 'up' || high > 0) turns.push({ index: high, kind: 'peak' });
          direction = 'down';
          low = i;
          continue;
        }
      }
      if (direction !== 'up') {
        if (smooth[i] <= smooth[low]) low = i;
        else if (smooth[i] - smooth[low] >= threshold) {
          if (direction === 'down' || low > 0) turns.push({ index: low, kind: 'trough' });
          direction = 'up';
          high = i;
        }
      }
    }
    return {
      chart: history.map((row, index) => ({ ...row, smoothed: smooth[index], turningPoint: turns.some((p) => p.index === index) ? smooth[index] : null,
        turningPointKind: turns.find((p) => p.index === index)?.kind ?? null })),
      points: turns.map((p) => ({ ...history[p.index], smoothed: smooth[p.index], kind: p.kind, reference: history[Math.max(0, p.index - 3)]?.sales ?? history[p.index].sales })),
    };
  }, [data.data, target]);

  useEffect(() => {
    if (target !== 'Hyundai_Ioniq5' || turningAnalysis.points.length === 0) return;
    const controller = new AbortController();
    setTurningResearchLoading(true);
    setTurningResearchError('');
    fetch(`${BACKEND}/api/turning-point-research/${target}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(turningAnalysis.points.map(({ date, kind }) => ({ date, kind }))),
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error('리서치 자료를 불러오지 못했습니다.');
      const result = await response.json();
      setTurningResearch(result.turning_points ?? []);
    }).catch((error: unknown) => {
      if (error instanceof DOMException && error.name === 'AbortError') return;
      setTurningResearchError('변곡점별 보고서 근거를 불러오지 못했습니다. 리서치 에이전트 연결 상태를 확인해 주세요.');
    }).finally(() => {
      if (!controller.signal.aborted) setTurningResearchLoading(false);
    });
    return () => controller.abort();
  }, [target, turningAnalysis.points]);

  // Bridge point: index of last row with actual data — mirrors forecasting.py's real_range
  const realRange = useMemo(() => {
    for (let i = data.data.length - 1; i >= 0; i--) {
      const v = data.data[i][target];
      if (v !== null && v !== undefined) return i;
    }
    return -1;
  }, [data.data, target]);

  // Build date → trend lookup for overlay on main chart
  const trendMap = useMemo(() => {
    const m = new Map<string, { actual: number | null; pred: number | null }>();
    for (const d of (data.trend ?? [])) {
      m.set(String(d.date), {
        actual: (d[target]      ?? null) as number | null,
        pred:   (d.pred_trend   ?? null) as number | null,
      });
    }
    return m;
  }, [data.trend, target]);

  // Main chart — bridge point pattern matching forecasting.py matplotlib output:
  // • actual line     : historical period only (i ≤ realRange)
  // • forecast line   : starts at bridge point with actual value, then shows predicted values
  // • trendActual     : STL trend component overlaid on historical period
  // • trendForecast   : predicted trend overlaid on forecast period
  const mainData = useMemo(() =>
    data.data.map((d, i) => {
      const actualVal    = (d[target]           ?? null) as number | null;
      const predictedVal = (d[`${target}_pred`] ?? null) as number | null;
      const upper        = (d.upper             ?? null) as number | null;
      const lower        = (d.lower             ?? null) as number | null;
      const td           = trendMap.get(String(d.date));
      const trendActual  = (td?.actual ?? null) as number | null;
      const trendPred    = (td?.pred   ?? null) as number | null;

      if (realRange < 0) {
        return { date: d.date, actual: null, forecast: predictedVal, upper, lower, trendActual: null, trendForecast: trendPred };
      }
      if (i < realRange) {
        return { date: d.date, actual: actualVal, forecast: null, upper: null, lower: null, trendActual, trendForecast: null };
      }
      if (i === realRange) {
        return { date: d.date, actual: actualVal, forecast: actualVal, upper: actualVal, lower: actualVal, trendActual, trendForecast: trendActual };
      }
      return { date: d.date, actual: null, forecast: predictedVal, upper, lower, trendActual: null, trendForecast: trendPred };
    }),
    [data.data, target, realRange, trendMap],
  );

  // Trend component sub-chart
  const trendData = (data.trend ?? []).map((d) => ({
    date:      d.date,
    actual:    (d[target]    ?? null) as number | null,
    predicted: (d.pred_trend ?? null) as number | null,
  }));

  // Seasonal component sub-chart
  const seasonalData = (data.seasonal ?? []).map((d) => ({
    date:      d.date,
    actual:    (d[target]       ?? null) as number | null,
    predicted: (d.pred_seasonal ?? null) as number | null,
  }));

  // Residual component (iteration 0, optional)
  const residualData = (data.residual ?? []).map((d) => ({
    date:      d.date,
    actual:    d[`${target}_residual`] as number | null,
    predicted: d.pred_residual as number | null,
  }));

  // Agency data aligned to the full forecast date range (nulls for future months)
  const mergedAgencyData = useMemo((): AgencyRecord[] | null => {
    if (!data.agency || data.agency.length === 0) return null;
    const agencyMap = new Map<string, AgencyRecord>();
    for (const r of data.agency) agencyMap.set(String(r.date), r);
    const keys = Object.keys(data.agency[0]).filter((k) => k !== 'date');
    return data.data.map((d) => {
      const dateStr = String(d.date);
      const a = agencyMap.get(dateStr);
      const record: AgencyRecord = { date: dateStr };
      for (const k of keys) record[k] = a ? (a[k] ?? null) : null;
      return record;
    });
  }, [data.data, data.agency]);

  // Factor groups aligned to the full forecast date range (nulls for future months)
  const mergedFactors = useMemo((): FactorGroup[] | null => {
    if (!data.factors || data.factors.length === 0) return null;
    const fullDates = data.data.map((d) => String(d.date));
    return data.factors.map(({ name, data: fdata }) => {
      const rowMap = new Map<string, Record<string, number | null>>();
      for (const r of fdata) {
        const { date, ...vals } = r;
        rowMap.set(String(date), vals as Record<string, number | null>);
      }
      const countries = fdata.length > 0 ? Object.keys(fdata[0]).filter((k) => k !== 'date') : [];
      const merged = fullDates.map((dateStr) => {
        const row = rowMap.get(dateStr);
        const record: FactorGroup['data'][number] = { date: dateStr };
        for (const c of countries) record[c] = row ? (row[c] ?? null) : null;
        return record;
      });
      return { name, data: merged };
    });
  }, [data.data, data.factors]);

  // Keep only the country column that matches this target (e.g. "United States" for Hyundai_IONIQ5_United States)
  const filteredFactors = useMemo((): FactorGroup[] | null => {
    if (!mergedFactors) return null;
    const countries = mergedFactors.length > 0 && mergedFactors[0].data.length > 0
      ? Object.keys(mergedFactors[0].data[0]).filter((k) => k !== 'date')
      : [];
    const matchedCountry = countries.find((c) => target.endsWith(`_${c}`));
    if (!matchedCountry) return mergedFactors;
    return mergedFactors.map((g: FactorGroup) => ({
      name: g.name,
      data: g.data.map((row: FactorGroup['data'][number]) => ({
        date: row.date,
        [matchedCountry]: row[matchedCountry] ?? null,
      })),
    }));
  }, [mergedFactors, target]);

  const modelLabel = target === 'Hyundai_Ioniq5' ? '현대 아이오닉 5' : target.replace(/_/g, ' ');

  return (
    <>
    <div className="bg-muted rounded-lg overflow-hidden w-full">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-border">
        <div className="flex items-center gap-2">
          <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-blue-100 text-blue-700">FC</span>
          <span className="font-semibold text-sm">{modelLabel} 판매 예측</span>
        </div>
        <span className="text-xs text-muted-foreground">{data.output_date}</span>
      </div>

      <div className="px-4 py-3 space-y-5">

        {outlook && <section className="rounded-lg border border-blue-200 bg-blue-50/70 p-3">
          <h3 className="text-sm font-semibold text-blue-950">향후 12개월 기준 수요 전망: {outlook.direction}</h3>
          <p className="mt-1 text-xs leading-5 text-slate-700">
            DLinear 기준 월평균 예측은 {Math.round(outlook.forecastAverage).toLocaleString()}대이며, 최근 12개월 실적 월평균 {Math.round(outlook.recentAverage).toLocaleString()}대와 비교해 {outlook.change >= 0 ? '+' : ''}{outlook.change.toFixed(1)}%입니다.
            이는 판매 이력의 추세와 계절성을 연장한 기준선입니다. 실제 방향을 설명하는 원인은 아래 변곡점과 리서치 자료를 함께 대조해야 합니다.
          </p>
        </section>}

        {/* ── Chart 1: Combined forecast ── */}
        <SubChart title="종합 예측 (Trend + Seasonal + Residual)" data={mainData} height={220}>
          {/* CI bounds — shown only in forecast region, rendered as thin dashed lines */}
          <Line
            type="monotone"
            dataKey="upper"
            stroke="#94a3b8"
            strokeWidth={1}
            strokeDasharray="3 2"
            dot={false}
            legendType="none"
            activeDot={false}
            connectNulls={false}
          />
          <Line
            type="monotone"
            dataKey="lower"
            stroke="#94a3b8"
            strokeWidth={1}
            strokeDasharray="3 2"
            dot={false}
            legendType="none"
            activeDot={false}
            connectNulls={false}
          />
          <Line
            type="monotone"
            dataKey="actual"
            stroke="#2563eb"
            strokeWidth={2}
            dot={false}
            name="실제"
            connectNulls={false}
          />
          <Line
            type="monotone"
            dataKey="forecast"
            stroke="#dc2626"
            strokeWidth={2}
            dot={false}
            name="예측"
            connectNulls={false}
          />
          {trendMap.size > 0 && (
            <Line
              type="monotone"
              dataKey="trendActual"
              stroke="#7c3aed"
              strokeWidth={1.5}
              strokeOpacity={0.7}
              dot={false}
              name="트렌드 (실제)"
              connectNulls={false}
            />
          )}
          {trendMap.size > 0 && (
            <Line
              type="monotone"
              dataKey="trendForecast"
              stroke="#a78bfa"
              strokeWidth={1.5}
              strokeOpacity={0.7}
              strokeDasharray="5 3"
              dot={false}
              name="트렌드 (예측)"
              connectNulls={false}
            />
          )}
        </SubChart>

        <section className="rounded-lg border border-violet-200 bg-white/70 p-3 space-y-3">
          <div>
            <h3 className="text-sm font-semibold text-violet-950">과거 판매 변곡점 분석</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">실제 월별 판매량과 3개월 이동평균입니다. 고점·저점은 3개월 이동평균이 직전 극값 대비 중앙값의 20% 이상 반전한 지점으로, 판매 이력에서 탐지했으며 그 자체만으로 원인을 단정하지 않습니다.</p>
          </div>
          <SubChart title="월별 실제 판매량과 3개월 이동평균" data={turningAnalysis.chart} height={250}>
            <Line type="monotone" dataKey="sales" stroke="#334155" strokeWidth={1.5} dot={false} name="실제 판매량" />
            <Line type="monotone" dataKey="smoothed" stroke="#0ea5e9" strokeWidth={2} strokeDasharray="5 3" dot={false} name="3개월 이동평균" />
            <Line type="monotone" dataKey="turningPoint" stroke="transparent" strokeWidth={0} name="탐지된 변곡점"
              dot={(props) => {
                const kind = props.payload?.turningPointKind;
                if (!kind || props.cx == null || props.cy == null) return <g />;
                return <circle cx={props.cx} cy={props.cy} r={5} fill={kind === 'peak' ? '#dc2626' : '#2563eb'} stroke="white" strokeWidth={2} />;
              }} />
          </SubChart>
          {turningAnalysis.points.length ? <div className="grid gap-2 sm:grid-cols-2">
            {turningAnalysis.points.map((point) => {
              const delta = point.sales - point.reference;
              const pct = point.reference ? Math.round(delta / point.reference * 100) : 0;
              const evidence = turningResearch.find((item) => item.date === point.date);
              return <article key={point.date} className="rounded-md border border-border bg-white p-3">
                <h4 className="text-xs font-semibold">{point.date} {point.kind === 'peak' ? '추세 고점' : '추세 저점'} · {point.sales.toLocaleString()}대</h4>
                <p className="mt-1 text-xs text-muted-foreground">3개월 평균 {Math.round(point.smoothed).toLocaleString()}대 · 3개월 전 대비 {delta >= 0 ? '+' : ''}{delta.toLocaleString()}대 ({pct >= 0 ? '+' : ''}{pct}%)</p>
                <p className="mt-1 text-xs text-slate-600">{point.kind === 'peak' ? '이후 판매 흐름이 둔화됐는지 다음 달 실적과 함께 살펴볼 필요가 있습니다.' : '이후 반등이 이어졌는지와 시장·정책 변화 자료를 대조해 볼 지점입니다.'}</p>
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <h5 className="text-xs font-semibold text-slate-800">다중 리서치 에이전트 설명</h5>
                  <p className="mt-1 text-[11px] leading-4 text-muted-foreground">변곡점 전후 3개월을 직전 6개월과 비교한 현대차 보고서 분석입니다. 보고서 근거는 원인 후보이며, 판매 변화와의 인과관계를 확정하지 않습니다.</p>
                  {turningResearchLoading && !evidence && <p className="mt-2 text-xs text-slate-500">5개 분야 에이전트가 보고서를 살펴보는 중…</p>}
                  {turningResearchError && !evidence && <p className="mt-2 text-xs text-amber-700">{turningResearchError}</p>}
                  {evidence?.agents.map((agent) => (
                    <section key={`${point.date}-${agent.id}`} className="mt-2 rounded bg-slate-50 p-2.5">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1">
                        <h6 className="text-[11px] font-semibold text-slate-800">{agent.name}</h6>
                        <span className="text-[10px] text-slate-500">전후 {agent.matching_reports_recent}건 · 직전 {agent.matching_reports_previous}건</span>
                      </div>
                      <p className="mt-0.5 text-[10px] text-slate-500">{agent.description}</p>
                      <p className="mt-1 text-[10px] text-slate-500">긍정 표현 {agent.recent_tone_counts.supportive ?? 0}건 · 주의 표현 {agent.recent_tone_counts.cautionary ?? 0}건 · 복합 표현 {agent.recent_tone_counts.mixed ?? 0}건</p>
                      <p className="mt-1 text-[11px] leading-4 text-slate-600">{agent.reading}</p>
                      {agent.recent_evidence.slice(0, 2).map((item) => (
                        <div key={item.report_idx} className="mt-2 border-l-2 border-indigo-200 pl-2">
                          <div className="text-[10px] text-slate-500">{item.date} · {item.brokerage}</div>
                          <a href={item.url} target="_blank" rel="noreferrer" className="text-[11px] font-medium text-indigo-700 hover:underline">{item.title}</a>
                          <p className="mt-0.5 text-[11px] leading-4 text-slate-600">{item.excerpt}</p>
                        </div>
                      ))}
                      {agent.recent_evidence.length === 0 && <p className="mt-1 text-[10px] text-slate-500">해당 기간에 인용할 만한 보고서 문장을 찾지 못했습니다.</p>}
                      {agent.previous_evidence.slice(0, 1).map((item) => (
                        <div key={`${item.report_idx}-previous`} className="mt-2 border-l-2 border-slate-300 pl-2">
                          <div className="text-[10px] text-slate-500">직전 기간 참고 · {item.date} · {item.brokerage}</div>
                          <a href={item.url} target="_blank" rel="noreferrer" className="text-[11px] font-medium text-indigo-700 hover:underline">{item.title}</a>
                          <p className="mt-0.5 text-[11px] leading-4 text-slate-600">{item.excerpt}</p>
                        </div>
                      ))}
                    </section>
                  ))}
                  {!turningResearchLoading && !turningResearchError && !evidence && <p className="mt-2 text-xs text-slate-500">변곡점별 조사 결과가 아직 없습니다.</p>}
                </div>
              </article>;
            })}
          </div> : <p className="text-xs text-muted-foreground">현재 판매 이력에서 기준을 충족하는 변곡점을 찾지 못했습니다.</p>}
        </section>

        {/* ── Charts 2 & 3: Trend and Seasonal side-by-side ── */}
        {(trendData.length > 0 || seasonalData.length > 0) && (
          <div className="grid grid-cols-2 gap-4">
            {trendData.length > 0 && (
              <SubChart title="트렌드 컴포넌트" data={trendData} height={160}>
                <Line
                  type="monotone"
                  dataKey="actual"
                  stroke="#7c3aed"
                  strokeWidth={1.5}
                  dot={false}
                  name="실제"
                  connectNulls={false}
                />
                <Line
                  type="monotone"
                  dataKey="predicted"
                  stroke="#a78bfa"
                  strokeWidth={1.5}
                  strokeDasharray="5 3"
                  dot={false}
                  name="예측"
                  connectNulls={false}
                />
              </SubChart>
            )}
            {seasonalData.length > 0 && (
              <SubChart title="계절성 컴포넌트" data={seasonalData} height={160}>
                <Line
                  type="monotone"
                  dataKey="actual"
                  stroke="#059669"
                  strokeWidth={1.5}
                  dot={false}
                  name="실제"
                  connectNulls={false}
                />
                <Line
                  type="monotone"
                  dataKey="predicted"
                  stroke="#34d399"
                  strokeWidth={1.5}
                  strokeDasharray="5 3"
                  dot={false}
                  name="예측"
                  connectNulls={false}
                />
              </SubChart>
            )}
          </div>
        )}

        {/* ── Chart 4: Residual (only shown when residual model was trained) ── */}
        {residualData.length > 0 && (
          <SubChart title="특이 요인 및 불규칙 변동" data={residualData} height={160}>
            <Line
              type="monotone"
              dataKey="actual"
              stroke="#b45309"
              strokeWidth={1.5}
              dot={false}
              name="실제"
              connectNulls={false}
            />
            <Line
              type="monotone"
              dataKey="predicted"
              stroke="#fbbf24"
              strokeWidth={1.5}
              strokeDasharray="5 3"
              dot={false}
              name="예측"
              connectNulls={false}
            />
          </SubChart>
        )}

      </div>
    </div>

    {/* Agency forecasts */}
    {mergedAgencyData && (
      <AgencyChart data={mergedAgencyData} />
    )}

    {/* Macro factor charts */}
    {filteredFactors && (
      <FactorsPanel factors={filteredFactors} />
    )}

    {/* Grad-CAM feature attribution */}
    {data.gradcam && <GradCAMChart gradcam={data.gradcam} />}
    </>
  );
}
