'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, Battery, Boxes, CircleAlert, Clock, Cog, Loader2, RefreshCw } from 'lucide-react';
import CausalMap, { MapView } from '@/components/CausalMap';
import TableEditor, { EditableTable, Issue } from '@/components/TableEditor';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Status = 'built' | 'planned' | 'text';
type TypeRow = { type: string; label: string; count: number; source?: string; status: Status };
type Coverage = { target: string; label: string; market: string; role: string; source: string; first: string | null; last: string | null;
  months: number; avg12: number | null; recent: { month: string; units: number }[] };
type Catalog = {
  as_of: string | null; markets: Record<string, string>;
  tables: Record<'targets' | 'models' | 'battery_supply' | 'production' | 'europe_scale', EditableTable>;
  issues: Issue[]; warnings: string[];
  map: MapView;
  semantic: { object_types: TypeRow[]; link_types: TypeRow[] };
  kinetic: {
    actions: { id: string; does: string }[];
    events: { id: string; type: string; name: string; market: string | null; start: string; end: string | null; edges: string[] | null; note: string | null }[];
  };
  dynamic: {
    parts: { name: string; status: Status; detail: string }[];
    coverage: Coverage[];
    backtest: { generated_at: string; model: string; cases: number; cutoffs: string[]; horizon_months: number;
      summary: { method: string; mae_pp: number; direction_accuracy: number }[]; covered_targets: string[]; missing_targets: string[] } | null;
  };
};

const LAYERS = [
  { id: 'semantic', label: 'Semantic', ko: '의미 계층', icon: Boxes, blurb: '온톨로지 지도 — 노드(사건·변수·구성요소·대상)와 edge(효과·귀속·합성), 각 edge의 속성과 근거' },
  { id: 'kinetic', label: 'Kinetic', ko: '실행 계층', icon: Cog, blurb: '지도 위의 action — 관측·추정·귀속·전파·합성·검증, 그리고 edge가 읽는 사건' },
  { id: 'dynamic', label: 'Dynamic', ko: '동적 계층', icon: Clock, blurb: '1·2·3단계 구성, 판매 시계열, 백테스트' },
] as const;
type LayerId = typeof LAYERS[number]['id'];

const STATUS: Record<Status, { label: string; cls: string }> = {
  built: { label: '구축됨', cls: 'bg-emerald-50 text-emerald-800 ring-emerald-200' },
  planned: { label: '예정', cls: 'bg-slate-100 text-slate-500 ring-slate-200' },
  text: { label: '전제 데이터 필요', cls: 'bg-amber-50 text-amber-900 ring-amber-200' },
};

function Badge({ status }: { status: Status }) {
  const s = STATUS[status];
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${s.cls}`}>{s.label}</span>;
}

const fmt = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString('en-US'));

function Sparkline({ points }: { points: { month: string; units: number }[] }) {
  if (points.length < 2) return <span className="text-xs text-slate-400">—</span>;
  const w = 140, h = 28, max = Math.max(...points.map(p => p.units)) || 1;
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${(i / (points.length - 1)) * w},${h - 2 - (p.units / max) * (h - 4)}`).join(' ');
  const last = points[points.length - 1];
  return (
    <svg width={w} height={h} role="img" aria-label={`최근 ${points.length}개월 판매 추이, 마지막 ${last.month} ${fmt(last.units)}대`}>
      <path d={d} fill="none" stroke="#4f46e5" strokeWidth="1.5" strokeLinejoin="round" />
      <circle cx={w} cy={h - 2 - (last.units / max) * (h - 4)} r="2" fill="#4f46e5" />
    </svg>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
        {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function TypeGrid({ rows }: { rows: TypeRow[] }) {
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
      {rows.map(t => (
        <div key={t.type} className={`rounded-lg border p-3 ${t.status === 'planned' ? 'border-dashed border-slate-300 bg-slate-50' : 'border-slate-200 bg-white'}`}>
          <div className="flex items-start justify-between gap-2">
            <span className="font-mono text-[11px] text-slate-500">{t.type}</span>
            <Badge status={t.status} />
          </div>
          <div className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{fmt(t.count)}</div>
          <div className="text-xs text-slate-600">{t.label}</div>
          {t.source && <div className="mt-1 truncate text-[11px] text-slate-400" title={t.source}>{t.source}</div>}
        </div>
      ))}
    </div>
  );
}

/** Per market: each SK On primary car with its battery product, and the EV competitors that point at it. */
function VehicleNetwork({ c }: { c: Catalog }) {
  const targets = c.tables.targets.rows;
  const supply = c.tables.battery_supply.rows;
  const cover = Object.fromEntries(c.dynamic.coverage.map(x => [x.target, x]));
  const brandOf = Object.fromEntries(c.tables.models.rows.map(m => [m.target, m.brand]));
  const markets = Array.from(new Set([...supply.map(s => s.market), ...targets.map(t => t.market)]));
  const order = ['US', 'EU', 'KR'];
  markets.sort((a, b) => order.indexOf(a) - order.indexOf(b));

  return (
    <div className="grid gap-3 lg:grid-cols-3">
      {markets.map(market => {
        const primaries = Array.from(new Set(supply.filter(s => s.market === market).map(s => s.target)));
        const marketTargets = targets.filter(t => t.market === market);
        const skipped = market === 'KR';
        return (
          <div key={market} className={`rounded-lg border p-3 ${skipped ? 'border-dashed border-slate-300 bg-slate-50' : 'border-slate-200 bg-white'}`}>
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-800">{c.markets[market] ?? market}</h3>
              <span className="text-[11px] text-slate-500">{skipped ? '당분간 제외' : `대상 ${marketTargets.length}개`}</span>
            </div>
            <ul className="space-y-2">
              {primaries.map(model => {
                const t = marketTargets.find(x => x.model === model && x.role === 'primary');
                const product = supply.find(s => s.target === model && s.market === market)?.battery_product;
                const rivals = marketTargets.filter(x => x.role === 'competitor' && x.competes_with.split(/[;,]/).map(s => s.trim()).includes(model));
                return (
                  <li key={model} className="rounded-md border border-slate-100 bg-slate-50/60 p-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-medium text-slate-900">{t?.label.replace(/\s*\(.*\)$/, '') ?? model.replace('_', ' ')}</span>
                      <span className="inline-flex items-center gap-0.5 rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[11px] text-indigo-700"><Battery size={10} /> {product}</span>
                      {t ? <span className="ml-auto text-[11px] tabular-nums text-slate-500">월 {fmt(cover[t.target]?.avg12)}대</span>
                        : <span className="ml-auto text-[11px] text-slate-400">{skipped ? '' : '대상 미등록'}</span>}
                    </div>
                    {rivals.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {rivals.map(r => (
                          <span key={r.target} className="rounded bg-white px-1.5 py-0.5 text-[11px] text-slate-600 ring-1 ring-inset ring-slate-200"
                            title={`${brandOf[r.model] ?? ''} · 최근 12개월 월평균 ${fmt(cover[r.target]?.avg12)}대`}>
                            vs {r.label.replace(/\s*\(.*\)$/, '')} <span className="tabular-nums text-slate-400">{fmt(cover[r.target]?.avg12)}</span>
                          </span>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

export default function OntologyStudio() {
  const [data, setData] = useState<Catalog | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [layer, setLayer] = useState<LayerId>('semantic');
  const [semTable, setSemTable] = useState<'targets' | 'models' | 'battery_supply' | 'production' | 'europe_scale'>('targets');

  const load = async () => {
    setLoading(true); setError('');
    try {
      const resp = await fetch(`${BACKEND}/api/ontology/catalog`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      setData(await resp.json());
    } catch (e) { setError(String(e)); } finally { setLoading(false); }
  };
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get('layer');
    if (LAYERS.some(l => l.id === fromUrl)) setLayer(fromUrl as LayerId);
    load();
  }, []);
  useEffect(() => { window.history.replaceState(null, '', `?layer=${layer}`); }, [layer]);

  const errorCount = useMemo(() => data?.issues.filter(i => i.level === 'error').length ?? 0, [data]);
  const active = LAYERS.find(l => l.id === layer)!;

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-4">
          <div className="flex items-center gap-4">
            <Link href="/" className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 예측 작업 공간</Link>
          </div>
          <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
        </div>
      </header>

      <div className="mx-auto max-w-7xl space-y-6 px-5 py-7">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">온톨로지 뷰어·편집기</h1>
            <p className="mt-1 text-sm text-slate-600">
              에이전트가 지금 알고 있는 것 전체. 판매 실적 기준월 <span className="font-medium tabular-nums">{data?.as_of ?? '—'}</span>
              {data && <> · 검증 {errorCount ? <span className="font-medium text-rose-700">오류 {errorCount}건</span> : <span className="text-emerald-700">오류 없음</span>}</>}
            </p>
          </div>
          <button onClick={load} disabled={loading} className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            {loading ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} 새로고침
          </button>
        </div>

        <nav className="grid gap-2 sm:grid-cols-3" role="tablist">
          {LAYERS.map(l => {
            const Icon = l.icon;
            const on = l.id === layer;
            return (
              <button key={l.id} role="tab" aria-selected={on} onClick={() => setLayer(l.id)}
                className={`rounded-lg border p-3 text-left transition ${on ? 'border-indigo-500 bg-white shadow-sm ring-1 ring-indigo-500' : 'border-slate-200 bg-white/60 hover:bg-white'}`}>
                <div className="flex items-center gap-2 text-sm font-semibold"><Icon size={15} className={on ? 'text-indigo-600' : 'text-slate-500'} /> {l.label} <span className="font-normal text-slate-500">{l.ko}</span></div>
                <p className="mt-1 text-xs text-slate-500">{l.blurb}</p>
              </button>
            );
          })}
        </nav>

        {error && <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><CircleAlert size={15} /> 불러오지 못함: {error}</div>}
        {data?.warnings.map(w => <div key={w} className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><CircleAlert size={15} /> {w}</div>)}
        {!data && !error && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 불러오는 중…</div>}

        {data && layer === 'semantic' && (
          <div className="space-y-7">
            <Section title={`온톨로지 지도 · 노드 ${data.map.nodes.length}개 · edge ${data.map.edges.length}개`}
              hint="2단계 2차 지식은 이 지도의 edge로만 계산됩니다. 효과 edge만 판매에 크기를 전달하고, 귀속 edge는 변수 변화의 원인을 설명하며, 합성 edge는 판매 = 시장 수요 × EV 비중 × 점유율 (공급 상한)입니다.">
              <CausalMap map={data.map} targets={data.dynamic.coverage.length} />
            </Section>
            <Section title="노드·객체 유형" hint="지도의 노드 종류와 그 속성이 들어 있는 표·데이터입니다.">
              <TypeGrid rows={data.semantic.object_types} />
            </Section>
            <Section title="edge·링크 유형">
              <TypeGrid rows={data.semantic.link_types} />
            </Section>
            <Section title="차종 네트워크" hint="시장별 SK On 주 대상 차종(배터리 제품)과 그 EV 경쟁차. 숫자는 최근 12개월 월평균 판매(미국) 또는 BEV 등록(유럽).">
              <VehicleNetwork c={data} />
            </Section>
            <Section title="편집 가능한 표" hint="저장하면 data/ontology의 CSV 파일이 바뀝니다. 참조가 깨지는 수정(없는 차종, 잘못된 시장 등)은 저장되지 않습니다.">
              <div className="flex flex-wrap gap-1">
                {(['targets', 'models', 'battery_supply', 'production', 'europe_scale'] as const).map(n => (
                  <button key={n} onClick={() => setSemTable(n)}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium ${semTable === n ? 'bg-indigo-600 text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50'}`}>
                    {data.tables[n].title}
                  </button>
                ))}
              </div>
              <TableEditor table={data.tables[semTable]} issues={data.issues} onSaved={load} />
            </Section>
          </div>
        )}

        {data && layer === 'kinetic' && (
          <div className="space-y-7">
            <Section title={`Action · ${data.kinetic.actions.length}개`} hint="2단계 엔진(onto_map.py)이 지도 위에서 이 순서로 실행합니다. 결과는 3단계 LLM에 주는 생각의 재료(경로·크기·근거·상충·설명력)입니다.">
              <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
                {data.kinetic.actions.map((a, i) => (
                  <div key={a.id} className="flex items-start gap-3 border-b border-slate-100 px-3 py-2 last:border-0">
                    <span className="w-5 shrink-0 text-right text-xs tabular-nums text-slate-400">{i + 1}</span>
                    <span className="w-32 shrink-0 font-mono text-xs text-slate-800">{a.id}</span>
                    <span className="text-xs text-slate-600">{a.does}</span>
                  </div>
                ))}
              </div>
            </Section>
            <Section title={`사건 · ${data.kinetic.events.length}개`} hint="사건 노드(E)의 실제 사례. 각 사건이 어느 edge에서 읽히는지 표시합니다 (data/ontology/kinetic/events.yaml).">
              <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-left text-slate-500"><tr><th className="px-3 py-2 font-medium">사건</th><th className="px-2 font-medium">종류</th><th className="px-2 font-medium">시장</th><th className="px-2 font-medium">기간</th><th className="px-3 font-medium">읽는 edge</th></tr></thead>
                  <tbody>
                    {data.kinetic.events.map(e => (
                      <tr key={e.id} className="border-t border-slate-100 align-top">
                        <td className="px-3 py-1.5 text-slate-800" title={e.note ?? ''}>{e.name}</td>
                        <td className="px-2 font-mono text-slate-500">{e.type}</td>
                        <td className="px-2 text-slate-600">{e.market ?? '전체'}</td>
                        <td className="whitespace-nowrap px-2 tabular-nums text-slate-600">{e.start} ~ {e.end ?? '진행 중'}</td>
                        <td className="px-3 font-mono text-[11px] text-slate-600">{(e.edges ?? []).join(', ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
          </div>
        )}

        {data && layer === 'dynamic' && (
          <div className="space-y-7">
            <Section title="구성 요소">
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {data.dynamic.parts.map(p => (
                  <div key={p.name} className={`rounded-lg border p-3 ${p.status === 'planned' ? 'border-dashed border-slate-300 bg-slate-50' : 'border-slate-200 bg-white'}`}>
                    <div className="flex items-start justify-between gap-2"><span className="text-sm font-medium text-slate-800">{p.name}</span><Badge status={p.status} /></div>
                    <p className="mt-1 text-xs text-slate-500">{p.detail}</p>
                  </div>
                ))}
              </div>
            </Section>
            <Section title="판매 시계열" hint="대상별 데이터 범위와 최근 24개월 추이. 유럽은 독일 KBA BEV 신규등록(대리 지표, 예측은 유럽 전체로 환산)입니다.">
              <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-left text-slate-500">
                    <tr><th className="px-3 py-2 font-medium">대상</th><th className="px-2 font-medium">시장</th><th className="px-2 font-medium">역할</th><th className="px-2 font-medium">기간</th>
                      <th className="px-2 text-right font-medium">월평균 (12개월)</th><th className="px-3 font-medium">최근 24개월</th><th className="px-2 font-medium">출처</th></tr>
                  </thead>
                  <tbody>
                    {data.dynamic.coverage.map(x => (
                      <tr key={x.target} className="border-t border-slate-100">
                        <td className="px-3 py-1.5 font-medium text-slate-800">{x.label}</td>
                        <td className="px-2 text-slate-600">{x.market}</td>
                        <td className="px-2">{x.role === 'primary' ? <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] text-indigo-700">주 대상</span> : <span className="text-slate-500">경쟁차</span>}</td>
                        <td className="whitespace-nowrap px-2 tabular-nums text-slate-600">{x.first ?? '—'} ~ {x.last ?? '—'} <span className="text-slate-400">({x.months})</span></td>
                        <td className="px-2 text-right tabular-nums text-slate-800">{fmt(x.avg12)}</td>
                        <td className="px-3"><Sparkline points={x.recent} /></td>
                        <td className="px-2 text-slate-500">{x.source}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Section>
            <Section title="백테스트 (기존 LLM 페르소나)" hint="온톨로지 엔진이 생기면 같은 시점에서 다시 재생해 비교합니다.">
              {!data.dynamic.backtest ? <p className="text-sm text-slate-500">백테스트 결과 없음</p> : (
                <div className="space-y-2">
                  <p className="text-xs text-slate-500">{data.dynamic.backtest.cutoffs.join(' ~ ')} · {data.dynamic.backtest.cases}건 · 다음 {data.dynamic.backtest.horizon_months}개월 합계 YoY 예측 · 모델 {data.dynamic.backtest.model}</p>
                  <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50 text-left text-slate-500"><tr><th className="px-3 py-2 font-medium">방법</th><th className="px-2 text-right font-medium">MAE (%p)</th><th className="px-3 text-right font-medium">방향 정확도</th></tr></thead>
                      <tbody>
                        {data.dynamic.backtest.summary.map(s => (
                          <tr key={s.method} className="border-t border-slate-100"><td className="px-3 py-1.5 text-slate-800">{s.method}</td>
                            <td className="px-2 text-right tabular-nums">{s.mae_pp}</td><td className="px-3 text-right tabular-nums">{Math.round(s.direction_accuracy * 100)}%</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {data.dynamic.backtest.missing_targets.length > 0 && (
                    <p className="flex items-start gap-1.5 text-xs text-amber-800"><CircleAlert size={13} className="mt-0.5 shrink-0" />
                      현재 대상 중 백테스트에 없는 것 {data.dynamic.backtest.missing_targets.length}개: {data.dynamic.backtest.missing_targets.join(', ')}. 다시 실행해야 합니다.</p>
                  )}
                </div>
              )}
            </Section>
          </div>
        )}

        <p className="pt-2 text-xs text-slate-400">{active.label} 계층 보기 · 데이터는 data/ontology, data/sales, agents/hyundai_analyst에서 읽습니다.</p>
      </div>
    </main>
  );
}
