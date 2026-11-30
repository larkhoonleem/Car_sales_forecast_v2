'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, ArrowUpRight, BarChart3, Boxes, Cpu, Loader2, MessageSquare, Network, Newspaper } from 'lucide-react';
import AnalysisChart, { SynthesisTarget } from '@/components/AnalysisChart';

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000';

type Row = {
  label: string; market: string; role: string; data_last_month: string; dlinear_next3: (number | null)[]; final_next3: number[];
  weight: number; dlinear_ok: boolean; direction: { dlinear_3m: string | null; ontology_3m: string; agreement: string };
  signals: { rule: string; effect_pct: number; basis_used: string }[]; record_3m: { n: number; median_ape: number | null };
};
type Summary = {
  id: string; built_at: string; cutoff: string; llm: string | null;
  stage1: { status: string; model_version: string; trained_at: string; note: string; torch: string };
  stage2: { snapshot: string; built_at: string };
  targets: Record<string, Row>;
};

const MARKET: Record<string, string> = { US: '미국', EU: '유럽', KR: '한국' };
const AGREE: Record<string, string> = { 일치: 'bg-emerald-50 text-emerald-800', 불일치: 'bg-rose-50 text-rose-800' };
const n = (x: number | null | undefined) => (x == null ? '—' : Math.round(x).toLocaleString('en-US'));
const avg = (xs: (number | null)[]) => (xs.length && xs.every(x => x != null) ? xs.reduce((a, b) => a + (b ?? 0), 0) / xs.length : null);
const when = (iso: string) => new Date(iso).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short' });
const BASIS: Record<string, string> = { a: '실측(a)', b: '애널리스트(b)', both: '(a)+(b)', none: '근거 없음' };

const GRADE_STYLE: Record<string, string> = { A: 'bg-emerald-100 text-emerald-800', B: 'bg-sky-100 text-sky-800', C: 'bg-slate-200 text-slate-700' };
function Grade({ g }: { g: string }) {
  return <span title={g === 'A' ? '정부·공식 자료' : g === 'B' ? '리서치·언론(직접 근거)' : '같은 원문의 다른 사실(간접)'}
    className={`inline-flex h-4 shrink-0 items-center rounded px-1 text-[10px] font-semibold ${GRADE_STYLE[g] ?? ''}`}>{g}</span>;
}

export default function AnalysisPage() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [target, setTarget] = useState<string>('');
  const [detail, setDetail] = useState<SynthesisTarget | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get('t');
    fetch(`${BACKEND}/api/synthesis`).then(r => r.ok ? r.json() : r.json().then(b => Promise.reject(b.detail))).then((s: Summary) => {
      setSummary(s);
      setTarget(t && s.targets[t] ? t : Object.keys(s.targets).find(k => s.targets[k].role === 'primary') ?? Object.keys(s.targets)[0]);
    }).catch(e => setError(String(e)));
  }, []);
  useEffect(() => {
    if (!target) return;
    setLoading(true);
    window.history.replaceState(null, '', `?t=${target}`);
    fetch(`${BACKEND}/api/synthesis/${target}`).then(r => r.json()).then(b => setDetail(b.target)).catch(e => setError(String(e))).finally(() => setLoading(false));
  }, [target]);

  const groups = useMemo(() => {
    const out: Record<string, [string, Row][]> = {};
    Object.entries(summary?.targets ?? {}).forEach(([id, r]) => { (out[`${r.market}-${r.role}`] ??= []).push([id, r]); });
    return out;
  }, [summary]);
  const row = summary?.targets[target];

  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4">
          <div className="flex items-center gap-4 text-sm">
            <Link href="/" className="inline-flex items-center gap-2 text-slate-600 hover:text-slate-950"><ArrowLeft size={16} /> 일반 질문 응답</Link>
            <Link href="/ask-ontology" className="text-slate-500 hover:text-slate-900">온톨로지 Q&A</Link>
            <Link href="/dlinear" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><Cpu size={14} /> DLinear 학습</Link>
            <Link href="/briefing" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><Newspaper size={14} /> 브리핑</Link>
            <Link href="/ontology" className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-900"><Network size={14} /> 온톨로지 뷰어</Link>
          </div>
          <span className="text-xs font-medium text-slate-500">SK On 수요 예측 에이전트</span>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-5 px-5 py-7">
        <div>
          <div className="mb-1 inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-700"><BarChart3 size={14} /> 종합 분석</div>
          <h1 className="text-2xl font-semibold tracking-tight">DLinear 정량 예측 + 온톨로지 정성 예측</h1>
          <p className="mt-1 text-sm text-slate-600">1단계 DLinear와 2단계 온톨로지는 서로의 결과를 쓰지 않고 따로 만들어지며, 3단계에서만 합쳐집니다.</p>
        </div>

        {error && <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>}
        {!summary && !error && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 불러오는 중… (처음이면 3단계 종합을 만드느라 시간이 걸립니다)</div>}

        {summary && (
          <>
            <div className="grid gap-2 md:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                <div className="mb-1 flex items-center gap-1.5 text-sm font-semibold"><Cpu size={14} className="text-sky-700" /> 1단계 DLinear (정량)</div>
                <div className="text-slate-600">차종별 PyTorch 모델 · 입력 5개(차종·제조사 전체·제조사 EV·지역 전체·지역 EV)</div>
                <div className="mt-1 text-slate-500">학습 {when(summary.stage1.trained_at)} · 데이터 {summary.stage1.model_version} · torch {summary.stage1.torch}</div>
                {summary.stage1.note && <div className="mt-1 text-amber-700">{summary.stage1.note}</div>}
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                <div className="mb-1 flex items-center gap-1.5 text-sm font-semibold"><Boxes size={14} className="text-violet-700" /> 2단계 온톨로지 (정성)</div>
                <div className="text-slate-600">규칙·이벤트·인과 메커니즘·리포트 근거 + 실적 관측값 (DLinear 미사용)</div>
                <div className="mt-1 text-slate-500">2차 지식 <Link href={`/briefing?k=${summary.stage2.snapshot}`} className="font-mono text-indigo-700 hover:underline">{summary.stage2.snapshot}</Link> · {when(summary.stage2.built_at)}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                <div className="mb-1 flex items-center gap-1.5 text-sm font-semibold"><BarChart3 size={14} className="text-orange-700" /> 3단계 종합</div>
                <div className="text-slate-600">DLinear 신뢰도 반영 + 원인별 크기((a) 실측·(b) 애널리스트를 {summary.llm ?? '규칙'}이 판단)</div>
                <div className="mt-1 text-slate-500">종합 <span className="font-mono">{summary.id.slice(0, 26)}…</span> · {when(summary.built_at)} · 기준월 {summary.cutoff}</div>
              </div>
            </div>

            <div className="space-y-1.5">
              {['US-primary', 'EU-primary', 'US-competitor', 'EU-competitor'].filter(g => groups[g]).map(g => (
                <div key={g} className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="w-28 shrink-0 text-slate-500">{MARKET[g.split('-')[0]]} {g.endsWith('primary') ? 'SK On 주 대상' : '경쟁차'}</span>
                  {groups[g].map(([id, r]) => (
                    <button key={id} onClick={() => setTarget(id)}
                      className={`rounded-full px-2.5 py-1 ${id === target ? 'bg-slate-900 text-white' : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50'}`}>
                      {r.label.split(' (')[0]}
                    </button>
                  ))}
                </div>
              ))}
            </div>

            {row && (
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-xs text-slate-500">향후 3개월 종합 월평균</div>
                  <div className="text-2xl font-semibold tabular-nums">{n(avg(row.final_next3))}<span className="ml-1 text-sm font-normal text-slate-500">대</span></div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-xs text-slate-500">DLinear 월평균 (1단계)</div>
                  <div className="text-2xl font-semibold tabular-nums">{row.dlinear_ok ? n(avg(row.dlinear_next3)) : '—'}<span className="ml-1 text-sm font-normal text-slate-500">대</span></div>
                  <div className="text-xs text-slate-500">과거 3개월 오차 중앙값 {row.record_3m.median_ape ?? '—'}% (n={row.record_3m.n})</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-xs text-slate-500">신뢰도 반영 (최근 실적 수준 가중)</div>
                  <div className="text-2xl font-semibold tabular-nums">{Math.round(row.weight * 100)}%</div>
                  <div className="text-xs text-slate-500">작동 경로 {row.signals.map(s => `${s.rule} ${s.effect_pct > 0 ? '+' : ''}${s.effect_pct}%`).join(', ') || '없음'}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-xs text-slate-500">방향 (향후 3개월)</div>
                  <div className="mt-1 text-sm">DLinear <b>{row.direction.dlinear_3m ?? '—'}</b> · 온톨로지 <b>{row.direction.ontology_3m}</b></div>
                  <span className={`mt-1 inline-block rounded px-1.5 py-0.5 text-xs ${AGREE[row.direction.agreement] ?? 'bg-slate-100 text-slate-600'}`}>{row.direction.agreement}</span>
                </div>
              </div>
            )}

            <section className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-800">{detail?.label ?? '…'} <span className="font-normal text-slate-500">{detail?.measure}</span></h2>
                {detail && (
                  <Link href={`/ask-ontology?q=${encodeURIComponent(`${detail.label.split(' (')[0]} ${MARKET[detail.market] ?? detail.market} 향후 6개월 전망`)}`}
                    className="inline-flex items-center gap-1 text-xs text-indigo-700 hover:underline"><MessageSquare size={12} /> 이 차종으로 질문</Link>
                )}
              </div>
              {loading && <div className="flex items-center gap-2 p-6 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> 그래프 준비 중…</div>}
              {detail?.europe && !loading && (
                <div className="mb-2 rounded-md bg-sky-50 px-3 py-2 text-xs text-slate-700">
                  <b>유럽 전체 환산</b> — 차종별 정량 데이터는 독일(KBA)뿐이라 독일 판매를 대리 지표로 예측한 뒤 유럽(EU+EFTA+UK, {detail.europe.countries}개국)으로 환산했습니다.
                  최근 12개월 유럽/독일 BEV 비율 <b>{detail.europe.ratio_12m}</b> × 브랜드 계수 <b>{detail.europe.brand.factor}</b>
                  {detail.europe.brand.verified === 'yes' ? ` (${detail.europe.brand.basis})` : ' (브랜드 자료 없음 — 시장 비율 사용, 초안)'}.
                  예측 달은 1년 전 같은 달 비율을 써서 계절성(영국 3·9월 등)을 반영합니다.
                  <div className="mt-1 text-slate-500">유럽 BEV 비중(최근 12개월): {Object.entries(detail.europe.shares).slice(0, 8).map(([c, v]) => `${c} ${v}%`).join(' · ')}</div>
                </div>
              )}
              {detail && !loading && <AnalysisChart t={detail} />}
              {detail?.data_gap.length ? <p className="mt-2 text-xs text-amber-700">{detail.data_last_month} 이후 실적 미공개 — 그 달부터 예측으로 표시</p> : null}
            </section>

            {detail && (
              <section className="rounded-lg border border-slate-200 bg-white p-4">
                <h2 className="mb-2 text-sm font-semibold text-slate-800">작동한 지도 경로(edge)와 적용 크기</h2>
                {detail.signals.length === 0 ? (
                  <p className="text-xs text-slate-500">예측 기간에 작동한 지도 경로가 없습니다. 종합 예측은 DLinear(신뢰도 반영)와 같습니다.</p>
                ) : (
                  <div className="space-y-3">
                    {detail.signals.map(s => (
                      <div key={s.rule} className="rounded-md border border-slate-100 p-3 text-xs">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-violet-50 px-1.5 py-0.5 font-semibold text-violet-800">{s.rule}</span>
                          <span className="font-medium text-slate-800">{s.name}</span>
                          <span className="text-slate-500">{s.months[0]}–{s.months[s.months.length - 1]} · 강도 {s.strength}</span>
                          <span className="ml-auto font-semibold tabular-nums text-slate-900">적용 {s.effect_pct > 0 ? '+' : ''}{s.effect_pct}%</span>
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">{BASIS[s.basis_used] ?? s.basis_used}{s.clipped ? ' · 범위로 제한' : ''}</span>
                        </div>
                        {s.statement && <p className="mt-1 text-slate-800">{s.statement}</p>}
                        {s.upstream && s.upstream.length > 0 && (
                          <p className="mt-1 text-slate-600"><span className="font-medium text-orange-800">상류 귀속</span> {s.upstream.map(u => u.detail).join(' / ')}</p>
                        )}
                        <p className="mt-1 text-slate-600"><span className="font-medium text-slate-700">계산</span> {s.cause}
                          {s.component && <span className="ml-1 rounded bg-slate-100 px-1 font-mono text-[10px] text-slate-600">→ {s.component}</span>}</p>
                        {s.mi_facts && s.mi_facts.length > 0 && (
                          <div className="mt-2 rounded bg-teal-50/60 p-2">
                            <div className="font-medium text-slate-700">근거 시장 정보 (MI){s.mi_score ? ` — 상승 ${s.mi_score.up}건 · 하강 ${s.mi_score.down}건 · 등급 가중 합 ${s.mi_score.net > 0 ? '+' : ''}${s.mi_score.net}` : ''}</div>
                            {s.mi_facts.slice(0, 5).map(f => (
                              <a key={f.id} href={f.url ?? undefined} target="_blank" rel="noreferrer" className="mt-0.5 flex gap-1.5 text-slate-600 hover:text-indigo-700">
                                <Grade g={f.grade} />
                                <span>{f.direction === 'up' ? '▲' : f.direction === 'down' ? '▼' : '–'} {f.text} <span className="text-slate-400">({f.source}, {f.published})</span></span>
                              </a>
                            ))}
                          </div>
                        )}
                        <div className="mt-2 grid gap-2 md:grid-cols-2">
                          <div className="rounded bg-slate-50 p-2"><div className="font-medium text-slate-700">(a) 실측</div><div className="text-slate-600">{s.measured.basis || '측정 가능한 과거 사례 없음'}</div></div>
                          <div className="rounded bg-slate-50 p-2"><div className="font-medium text-slate-700">(b) 애널리스트·시장 정보 수치</div>
                            {s.analyst.length === 0 ? <div className="text-slate-500">관련 수치 없음</div> : s.analyst.slice(0, 4).map(f => (
                              <a key={f.chain_id + f.value_text} href={f.url} target="_blank" rel="noreferrer" className="block text-slate-600 hover:text-indigo-700">
                                {f.grade && <Grade g={f.grade} />} <b>{f.value_text}</b> {f.scope} ({f.date} {f.source}) <ArrowUpRight size={10} className="inline" />
                              </a>
                            ))}
                          </div>
                        </div>
                        <p className="mt-2 text-slate-700"><span className="font-medium">종합 판단:</span> {s.rationale}</p>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {detail && (
              <section className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                <h2 className="border-b border-slate-100 px-4 py-2.5 text-sm font-semibold text-slate-800">월별 수치 (향후 12개월){detail.europe ? ' — 유럽 전체 환산' : ''}</h2>
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-left text-slate-500">
                    <tr><th className="px-4 py-2 font-medium">월</th><th className="px-2 text-right font-medium">DLinear</th><th className="px-2 text-right font-medium">DLinear 범위</th>
                      <th className="px-2 text-right font-medium">신뢰도 반영 기준</th><th className="px-2 font-medium">원인 효과</th><th className="px-4 text-right font-medium">종합</th>
                      {detail.europe && <><th className="px-2 text-right font-medium">환산 범위</th><th className="px-2 text-right font-medium">독일(대리) 종합</th><th className="px-4 text-right font-medium">환산 계수</th></>}</tr>
                  </thead>
                  <tbody>
                    {detail.path.slice(0, 12).map(p => (
                      <tr key={p.month} className="border-t border-slate-100">
                        <td className="px-4 py-1.5 tabular-nums">{p.month}{detail.data_gap.includes(p.month) && <span className="ml-1 text-amber-700">(미공개)</span>}</td>
                        <td className="px-2 text-right tabular-nums">{n(p.dlinear)}</td>
                        <td className="px-2 text-right tabular-nums text-slate-500">{p.dlinear_band ? `${n(p.dlinear_band[0])}–${n(p.dlinear_band[1])}` : '—'}</td>
                        <td className="px-2 text-right tabular-nums">{n(p.base)}</td>
                        <td className="px-2 text-slate-600">{Object.entries(p.effects).map(([k, v]) => `${k} ${v > 0 ? '+' : ''}${v}%`).join(', ') || '—'}</td>
                        <td className="px-4 text-right font-semibold tabular-nums">{n(p.final)}</td>
                        {detail.europe && <>
                          <td className="px-2 text-right tabular-nums text-slate-500">{p.europe_range ? `${n(p.europe_range[0])}–${n(p.europe_range[1])}` : '—'}</td>
                          <td className="px-2 text-right tabular-nums text-slate-500">{n(p.proxy?.final)}</td>
                          <td className="px-4 text-right tabular-nums text-slate-500">{p.europe_factor ? `×${p.europe_factor.toFixed(2)}` : '—'}</td>
                        </>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
          </>
        )}
      </div>
    </main>
  );
}
