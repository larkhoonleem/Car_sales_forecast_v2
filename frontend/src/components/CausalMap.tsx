'use client';

import { useMemo, useState } from 'react';

export type MapNode = { id: string; kind: 'event' | 'variable' | 'component' | 'target'; name: string; data?: string | null;
  grade?: string | null; measure?: string | null; detail: string };
export type MapEdge = { id: string; source: string; target: string; kind: 'effect' | 'attribution' | 'compose'; sign: number; lag?: number | null;
  method: string; statement: string; condition: string; falsify: string; exposure: string; chains: number; direct: number;
  patterns: string[]; mi_categories: number[]; sample: { id: string; date: string; source: string; claim: string }[]; fired: string[] };
export type MapView = { version: string; nodes: MapNode[]; edges: MapEdge[]; actions: { id: string; does: string }[]; built: boolean;
  chains_total: number; chains_on_edges: number };

const COLS: { kind: MapNode['kind']; label: string }[] = [
  { kind: 'event', label: '사건 E' }, { kind: 'variable', label: '변수 V' }, { kind: 'component', label: '구성요소 C' }, { kind: 'target', label: '대상 T' },
];
// Edge identity is carried by dash and arrow label as well as color (effect = solid, attribution = dashed, compose = dotted).
const KIND: Record<MapEdge['kind'], { label: string; color: string; dash: string }> = {
  effect: { label: '효과 (크기 전달)', color: '#2a78d6', dash: '' },
  attribution: { label: '귀속 (원인 설명, 크기 없음)', color: '#eb6834', dash: '6 4' },
  compose: { label: '합성 (판매 = 곱)', color: '#52514e', dash: '1 4' },
};
const GRADE: Record<string, string> = { official: '공식 통계', industry: '업계 집계', synthetic: '합성 데이터', facts: 'MI 사실' };
const NODE_W = 176, NODE_H = 28, COL_GAP = 92, ROW_H = 36, TOP = 30, PAD = 12;

export type LiveStatus = 'fired' | 'not_fired' | 'unobserved';

export default function CausalMap({ map, targets, live, current, compact, contrib }: {
  map: MapView; targets: number;
  live?: Record<string, LiveStatus>;   // run in progress: each edge's result so far (absent = not reached yet)
  current?: string | null;             // the edge being passed now
  compact?: boolean;                   // no property panel
  contrib?: Record<string, number>;    // each edge's effect (%) once path inference is over; the top 10 by size are highlighted
}) {
  const top = useMemo(() => {
    if (!contrib) return null;
    const ranked = Object.entries(contrib).filter(([, v]) => v).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 10);
    const max = Math.max(...ranked.map(([, v]) => Math.abs(v)), 1e-9);
    // line width: a gentle slope (2–5 px); arrowhead: its own size, 6–18 px, also by contribution
    return Object.fromEntries(ranked.map(([k, v], i) => {
      const r = Math.abs(v) / max;
      return [k, { v, rank: i + 1, w: 2 + 3 * r, head: 6 + 12 * r }];
    }));
  }, [contrib]);
  const [sel, setSel] = useState<string | null>(live ? null : map.edges.find(e => e.id === 'V_FUEL>C_EVSHARE')?.id ?? null);
  const [hoverNode, setHoverNode] = useState<string | null>(null);
  const { pos, width, height } = useMemo(() => {
    const pos: Record<string, { x: number; y: number }> = {};
    let h = 0;
    COLS.forEach((c, ci) => {
      const ids = map.nodes.filter(n => n.kind === c.kind);
      const colH = ids.length * ROW_H;
      ids.forEach((n, i) => { pos[n.id] = { x: PAD + ci * (NODE_W + COL_GAP), y: TOP + i * ROW_H + (c.kind === 'target' ? 6 * ROW_H : c.kind === 'component' ? 4 * ROW_H : 0) }; });
      h = Math.max(h, TOP + colH + (c.kind === 'target' ? 6 * ROW_H : c.kind === 'component' ? 4 * ROW_H : 0));
    });
    return { pos, width: PAD * 2 + COLS.length * NODE_W + (COLS.length - 1) * COL_GAP, height: h + PAD };
  }, [map]);
  const edge = map.edges.find(e => e.id === (sel ?? current)) ?? null;
  const nodeName = (id: string) => map.nodes.find(n => n.id === id)?.name ?? id;

  const path = (e: MapEdge) => {
    const a = pos[e.source], b = pos[e.target];
    if (!a || !b) return '';
    const ay = a.y + NODE_H / 2, by = b.y + NODE_H / 2;
    if (a.x === b.x) { // same column (attribution between variables): loop on the right
      const x = a.x + NODE_W, bulge = 26 + Math.abs(by - ay) * 0.2;
      return `M${x},${ay} C${x + bulge},${ay} ${x + bulge},${by} ${x + 6},${by}`;
    }
    const forward = b.x > a.x;
    const sx = forward ? a.x + NODE_W : a.x, ex = forward ? b.x - 6 : b.x + NODE_W + 6;
    const dx = (ex - sx) / 2;
    return `M${sx},${ay} C${sx + dx},${ay} ${ex - dx},${by} ${ex},${by}`;
  };

  return (
    <div className={compact ? '' : 'grid gap-3 lg:grid-cols-[minmax(0,1fr)_340px]'}>
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white p-2">
        <div className="mb-1 flex flex-wrap gap-3 px-1 text-[11px] text-slate-600">
          {Object.entries(KIND).map(([k, v]) => (
            <span key={k} className="inline-flex items-center gap-1">
              <svg width="20" height="8" aria-hidden><line x1="1" y1="4" x2="19" y2="4" stroke={v.color} strokeWidth="2" strokeDasharray={v.dash} /></svg>{v.label}
            </span>
          ))}
          <span>{top ? `· 파란 선 = 기여도 상위 ${Object.keys(top).length}개 경로(최대 10개), 굵기 = 기여도(효과 %의 크기), 회색 = 나머지` : live ? '· 굵은 선 = 이번 실행에서 작동 · 흐린 선 = 작동 안 함 · 주황 테두리 = 지금 지나가는 edge' : '· 굵은 선 = 최근 2단계에서 작동한 edge · 선을 누르면 오른쪽에 속성이 나옵니다'}</span>
        </div>
        <svg width={width} height={height} role="img" aria-label={`온톨로지 지도: 노드 ${map.nodes.length}개, edge ${map.edges.length}개`}>
          {COLS.map((c, ci) => (
            <text key={c.kind} x={PAD + ci * (NODE_W + COL_GAP)} y={16} fontSize={11} fontWeight={600} fill="#52514e">{c.label}</text>
          ))}
          <defs>
            {/* one arrowhead per highlighted path, sized by its contribution in px (independent of the line width) */}
            {top && Object.entries(top).map(([id, h]) => (
              <marker key={`m-${id}`} id={`arrow-hot-${h.rank}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth={h.head} markerHeight={h.head}
                markerUnits="userSpaceOnUse" orient="auto-start-reverse">
                <path d="M0,0 L10,5 L0,10 z" fill="#2a78d6" />
              </marker>
            ))}
            {Object.entries(KIND).map(([k, v]) => (
              <marker key={k} id={`arrow-${k}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M0,0 L10,5 L0,10 z" fill={v.color} />
              </marker>
            ))}
          </defs>
          {map.edges.map(e => {
            const k = KIND[e.kind];
            const hot = top?.[e.id];
            if (top) {  // stage 3 done: the top 5 contributions, thickness = size
              return (
                <g key={e.id} onClick={() => setSel(e.id)} className="cursor-pointer">
                  <path d={path(e)} fill="none" stroke="transparent" strokeWidth={12} />
                  <path d={path(e)} fill="none" stroke={hot ? '#2a78d6' : '#a8a69e'} strokeDasharray={hot ? '' : KIND[e.kind].dash}
                    markerEnd={hot ? `url(#arrow-hot-${hot.rank})` : undefined} strokeWidth={hot ? hot.w : 1} opacity={hot ? 0.95 : 0.35}>
                    <title>{hot ? `${hot.rank}위 ${e.id}: 효과 ${hot.v > 0 ? '+' : ''}${hot.v}%` : e.id}</title>
                  </path>
                </g>
              );
            }
            const now = current === e.id;
            const on = sel === e.id || now;
            const dim = hoverNode && e.source !== hoverNode && e.target !== hoverNode;
            const st = live ? live[e.id] : undefined;
            const fired = live ? st === 'fired' : e.fired.length > 0;
            const reached = !live || st !== undefined || e.kind === 'compose';
            return (
              <g key={e.id} onClick={() => setSel(e.id)} className="cursor-pointer">
                <path d={path(e)} fill="none" stroke="transparent" strokeWidth={12} />
                {now && <path d={path(e)} fill="none" stroke="#eb6834" strokeWidth={7} opacity={0.35} />}
                <path d={path(e)} fill="none" stroke={k.color} strokeDasharray={k.dash} markerEnd={`url(#arrow-${e.kind})`}
                  strokeWidth={on ? 3.5 : fired ? 2.4 : 1.2} opacity={dim ? 0.12 : on ? 1 : fired ? 0.9 : reached ? 0.3 : 0.12}>
                  <title>{`${e.id} (${e.sign > 0 ? '+' : '−'}) ${e.statement}`}</title>
                </path>
              </g>
            );
          })}
          {map.nodes.map(n => {
            const p = pos[n.id];
            const selected = edge && (edge.source === n.id || edge.target === n.id);
            return (
              <g key={n.id} onMouseEnter={() => setHoverNode(n.id)} onMouseLeave={() => setHoverNode(null)}>
                <rect x={p.x} y={p.y} width={NODE_W} height={NODE_H} rx={6} fill={selected ? '#eef4fc' : '#fff'}
                  stroke={selected ? '#2a78d6' : n.grade === 'synthetic' ? '#a8a69e' : '#d6d3cc'} strokeDasharray={n.grade === 'synthetic' ? '3 3' : ''} />
                <text x={p.x + 8} y={p.y + 12} fontSize={10} fill="#6b6a64" fontFamily="ui-monospace, monospace">{n.id}</text>
                <text x={p.x + 8} y={p.y + 23} fontSize={11} fill="#0b0b0b">{n.name.length > 22 ? n.name.slice(0, 22) + '…' : n.name}</text>
                <title>{`${n.name}\n${n.data ?? n.measure ?? ''}\n${n.detail}${n.grade ? `\n등급: ${GRADE[n.grade] ?? n.grade}` : ''}`}</title>
              </g>
            );
          })}
          {top && map.edges.filter(e => top[e.id]).map(e => {
            const a = pos[e.source], b = pos[e.target];
            if (!a || !b) return null;
            const x = (a.x + NODE_W + b.x) / 2, y = (a.y + b.y) / 2 + NODE_H / 2;
            const h = top[e.id];
            const label = `${h.rank}. ${h.v > 0 ? '+' : ''}${h.v}%`;
            return (
              <g key={`lbl-${e.id}`}>
                <rect x={x - 28} y={y - 9} width={56} height={16} rx={4} fill="#fff" stroke="#2a78d6" />
                <text x={x} y={y + 3} textAnchor="middle" fontSize={10} fontWeight={600} fill="#0b0b0b">{label}</text>
              </g>
            );
          })}
        </svg>
        {!live && <p className="px-1 pt-1 text-[11px] text-slate-500">점선 테두리 노드 = 합성 데이터. 보고서 chain {map.chains_total.toLocaleString('en-US')}건 중 {map.chains_on_edges.toLocaleString('en-US')}건이 edge의 근거로 배정됨.</p>}
      </div>
      {!compact && (

      <aside className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
        {!edge ? <p className="text-slate-500">edge를 누르면 속성이 나옵니다.</p> : (
          <div className="space-y-2">
            <div>
              <div className="font-mono text-[11px] text-slate-500">{edge.id}</div>
              <div className="text-sm font-semibold text-slate-900">{nodeName(edge.source)} → {nodeName(edge.target)}</div>
              <div className="mt-1 flex flex-wrap gap-1">
                <span className="rounded px-1.5 py-0.5 text-white" style={{ background: KIND[edge.kind].color }}>{KIND[edge.kind].label}</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">부호 {edge.sign > 0 ? '+' : '−'}{edge.lag ? ` · 시차 ${edge.lag}개월` : ''}</span>
                <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-slate-700">{edge.method}</span>
              </div>
            </div>
            <p className="leading-relaxed text-slate-800">{edge.statement}</p>
            {edge.condition && <div><span className="font-medium text-slate-700">발동 조건</span> <span className="text-slate-600">{edge.condition}</span></div>}
            {edge.exposure && <div><span className="font-medium text-slate-700">노출 조건</span> <span className="text-slate-600">{edge.exposure}</span></div>}
            {edge.falsify && <div><span className="font-medium text-slate-700">반증 조건</span> <span className="text-slate-600">{edge.falsify}</span></div>}
            <div><span className="font-medium text-slate-700">최근 작동</span> <span className="text-slate-600">{edge.fired.length ? `${edge.fired.length}/${targets}개 대상` : '작동 안 함'}</span></div>
            <div><span className="font-medium text-slate-700">근거</span> <span className="text-slate-600">보고서 chain {edge.chains}건 (주제어 직접 일치 {edge.direct}건){edge.mi_categories.length ? ` · MI 분류 ${edge.mi_categories.join(', ')}` : ''}</span></div>
            {edge.patterns.length > 0 && <div className="text-slate-500">흡수한 패턴: {edge.patterns.map(p => p.replace(/^P\d+ /, '')).join(' · ')}</div>}
            {edge.sample.length > 0 && (
              <ul className="space-y-1 border-t border-slate-100 pt-2">
                {edge.sample.map(c => <li key={c.id} className="text-slate-600"><span className="font-mono text-[10px] text-slate-400">{c.id}</span> {c.date} {c.source}: {c.claim}</li>)}
              </ul>
            )}
          </div>
        )}
      </aside>
      )}
    </div>
  );
}
