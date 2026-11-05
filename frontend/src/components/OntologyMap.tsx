'use client';

import { useMemo, useRef, useState } from 'react';

export type MapMechanism = { id: string; name: string; driver: string; direction: string; description: string; pattern_ids: string[]; chains: number };
export type MapLink = { source: string; target: string; relation: string; rationale: string; pattern_ids: string[] };

const DRIVERS: [string, string][] = [
  ['demand_market', '시장 수요'], ['cost_macro', '비용·거시'], ['ev_policy', '전기차·정책'],
  ['production_supply', '생산·공급'], ['product_mix', '제품·차종'],
];
// Categorical slots 1-3 validated all-pairs (light); "precedes" is a time relation drawn in neutral ink.
// Each relation also has its own dash so identity never rests on color alone.
export const RELATIONS: Record<string, { label: string; color: string; dash: string }> = {
  causes: { label: '유발', color: '#2a78d6', dash: '' },
  amplifies: { label: '증폭', color: '#eb6834', dash: '8 4' },
  offsets: { label: '상쇄', color: '#1baf7a', dash: '3 3' },
  precedes: { label: '선행', color: '#52514e', dash: '1 4' },
};
const ARROW: Record<string, string> = { up: '▲', down: '▼', mixed: '◆' };

const COL_W = 244, NODE_W = 208, NODE_H = 30, ROW_H = 40, TOP = 44, PAD = 16, LOOP_ROOM = 72;

type Pos = { x: number; y: number; col: number };

/** Line sample for a relation: color plus dash, so the relation is never identified by color alone. */
export function RelationSwatch({ relation }: { relation: string }) {
  const r = RELATIONS[relation] ?? RELATIONS.causes;
  return (
    <svg width="18" height="8" className="inline align-middle" aria-hidden>
      <line x1="1" y1="4" x2="17" y2="4" stroke={r.color} strokeWidth="2" strokeDasharray={r.dash} strokeLinecap="round" />
    </svg>
  );
}

/** Columns by driver; rows ordered by a few barycenter passes so linked mechanisms sit near each other. */
function layout(mechanisms: MapMechanism[], links: MapLink[]) {
  const cols = DRIVERS.map(([d]) => mechanisms.filter(m => m.driver === d).sort((a, b) => b.chains - a.chains).map(m => m.id));
  const neighbors: Record<string, string[]> = {};
  for (const l of links) {
    (neighbors[l.source] ??= []).push(l.target);
    (neighbors[l.target] ??= []).push(l.source);
  }
  for (let pass = 0; pass < 6; pass++) {
    const row: Record<string, number> = {};
    cols.forEach(c => c.forEach((id, i) => { row[id] = i / Math.max(1, c.length - 1); }));
    cols.forEach((c, ci) => {
      const score = (id: string) => {
        const ns = (neighbors[id] ?? []).filter(n => !c.includes(n));
        return ns.length ? ns.reduce((s, n) => s + row[n], 0) / ns.length : row[id];
      };
      cols[ci] = [...c].sort((a, b) => score(a) - score(b));
    });
  }
  const pos: Record<string, Pos> = {};
  cols.forEach((c, ci) => c.forEach((id, i) => { pos[id] = { x: PAD + ci * COL_W, y: TOP + i * ROW_H, col: ci }; }));
  const height = TOP + Math.max(...cols.map(c => c.length)) * ROW_H + PAD;
  // LOOP_ROOM keeps the last column's same-driver loops inside the drawing
  return { pos, height, width: PAD + (DRIVERS.length - 1) * COL_W + NODE_W + LOOP_ROOM };
}

function edgePath(a: Pos, b: Pos): string {
  const ay = a.y + NODE_H / 2, by = b.y + NODE_H / 2;
  if (a.col === b.col) {
    // Same driver: loop out to the right of the column
    const x = a.x + NODE_W, bulge = 28 + Math.abs(by - ay) * 0.25;
    return `M${x},${ay} C${x + bulge},${ay} ${x + bulge},${by} ${x + 6},${by}`;
  }
  const forward = b.col > a.col;
  const sx = forward ? a.x + NODE_W : a.x, ex = forward ? b.x - 6 : b.x + NODE_W + 6;
  const dx = (ex - sx) / 2;
  return `M${sx},${ay} C${sx + dx},${ay} ${ex - dx},${by} ${ex},${by}`;
}

type Tip = { x: number; y: number; title: string; body: string } | null;

export default function OntologyMap({ mechanisms, links, patternNames }: {
  mechanisms: MapMechanism[]; links: MapLink[]; patternNames?: Record<string, { name: string }>;
}) {
  const [hover, setHover] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [tip, setTip] = useState<Tip>(null);
  const box = useRef<HTMLDivElement>(null);

  const visible = useMemo(() => links.filter(l => !hidden.has(l.relation)), [links, hidden]);
  const { pos, height, width } = useMemo(() => layout(mechanisms, links), [mechanisms, links]);
  const byId = useMemo(() => Object.fromEntries(mechanisms.map(m => [m.id, m])), [mechanisms]);

  const focus = hover ?? selected;
  const linked = useMemo(() => {
    if (!focus) return null;
    const set = new Set([focus]);
    visible.forEach(l => { if (l.source === focus) set.add(l.target); if (l.target === focus) set.add(l.source); });
    return set;
  }, [focus, visible]);

  const place = (e: React.MouseEvent, title: string, body: string) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setTip({ x: e.clientX - r.left + 12, y: e.clientY - r.top + 12, title, body });
  };
  const toggle = (rel: string) => setHidden(prev => {
    const next = new Set(prev);
    next.has(rel) ? next.delete(rel) : next.add(rel);
    return next;
  });

  const detail = selected ? byId[selected] : null;
  const detailLinks = selected ? visible.filter(l => l.source === selected || l.target === selected) : [];

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-sm font-semibold text-slate-700">온톨로지 지도</h2>
        {Object.entries(RELATIONS).map(([key, r]) => (
          <button key={key} onClick={() => toggle(key)} aria-pressed={!hidden.has(key)}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${hidden.has(key) ? 'border-slate-200 text-slate-400' : 'border-slate-300 text-slate-700'}`}>
            <svg width="22" height="8" aria-hidden><line x1="1" y1="4" x2="21" y2="4" stroke={hidden.has(key) ? '#cbd5e1' : r.color} strokeWidth="2" strokeDasharray={r.dash} strokeLinecap="round" /></svg>
            {r.label} {links.filter(l => l.relation === key).length}
          </button>
        ))}
        <span className="ml-auto text-xs text-slate-500">▲ 판매 증가 · ▼ 감소 · ◆ 혼재 — 마우스를 올리면 연결이 강조되고, 클릭하면 고정됩니다</span>
      </div>

      <div ref={box} className="relative overflow-x-auto" onMouseLeave={() => { setHover(null); setTip(null); }}>
        <svg viewBox={`0 0 ${width} ${height}`} className="min-w-[900px]" style={{ width: '100%' }} role="img"
          aria-label={`메커니즘 ${mechanisms.length}개와 연결 ${links.length}개의 인과 지도`}
          onClick={e => { if (e.target === e.currentTarget) setSelected(null); }}>
          <defs>
            {Object.entries(RELATIONS).map(([key, r]) => (
              <marker key={key} id={`arrow-${key}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L8,4 L0,8 z" fill={r.color} />
              </marker>
            ))}
          </defs>

          {DRIVERS.map(([key, label], i) => (
            <text key={key} x={PAD + i * COL_W} y={22} fontSize="12" fontWeight={600} fill="#52514e">{label}</text>
          ))}

          {visible.map(l => {
            const a = pos[l.source], b = pos[l.target];
            if (!a || !b) return null;
            const r = RELATIONS[l.relation] ?? RELATIONS.causes;
            const on = !focus || l.source === focus || l.target === focus;
            const d = edgePath(a, b);
            const title = `${l.source} ${byId[l.source]?.name} →[${r.label}] ${l.target} ${byId[l.target]?.name}`;
            return (
              <g key={`${l.source}-${l.target}-${l.relation}`} opacity={on ? (focus ? 1 : 0.5) : 0.06}>
                <path d={d} fill="none" stroke={r.color} strokeWidth={focus && on ? 2 : 1.5} strokeDasharray={r.dash}
                  strokeLinecap="round" markerEnd={`url(#arrow-${l.relation})`} />
                {/* Wide transparent hit target for the edge tooltip */}
                <path d={d} fill="none" stroke="transparent" strokeWidth={10} style={{ cursor: 'help' }}
                  onMouseMove={e => place(e, title, l.rationale)} onMouseLeave={() => setTip(null)} />
              </g>
            );
          })}

          {mechanisms.map(m => {
            const p = pos[m.id];
            if (!p) return null;
            const dim = linked && !linked.has(m.id);
            const isFocus = focus === m.id;
            const name = m.name.length > 14 ? `${m.name.slice(0, 13)}…` : m.name;
            return (
              <g key={m.id} transform={`translate(${p.x},${p.y})`} opacity={dim ? 0.25 : 1} style={{ cursor: 'pointer' }}
                onMouseEnter={() => setHover(m.id)} onMouseLeave={() => { setHover(null); setTip(null); }}
                onMouseMove={e => place(e, `${m.id} ${m.name} ${ARROW[m.direction] ?? ''}`,
                  `${m.description}\n패턴: ${m.pattern_ids.map(id => `${id} ${patternNames?.[id]?.name ?? ''}`).join(', ')}`)}
                onClick={() => setSelected(s => (s === m.id ? null : m.id))}>
                <rect width={NODE_W} height={NODE_H} rx={6} fill={isFocus ? '#eef2ff' : '#fcfcfb'}
                  stroke={isFocus ? '#4338ca' : '#cbd5e1'} strokeWidth={isFocus ? 1.5 : 1} />
                <text x={8} y={19} fontSize="11" fontWeight={600} fill="#4338ca">{m.id}</text>
                <text x={36} y={19} fontSize="12" fill="#0b0b0b">{name}</text>
                <text x={NODE_W - 8} y={19} fontSize="11" textAnchor="end" fill="#52514e">{ARROW[m.direction] ?? ''}</text>
              </g>
            );
          })}
        </svg>

        {tip && (
          <div className="pointer-events-none absolute z-10 max-w-sm whitespace-pre-line rounded-md border border-slate-200 bg-white p-2.5 text-xs leading-relaxed text-slate-700 shadow-lg"
            style={{ left: tip.x, top: tip.y }}>
            <div className="mb-1 font-semibold text-slate-900">{tip.title}</div>{tip.body}
          </div>
        )}
      </div>

      {detail && (
        <div className="mt-3 rounded-md bg-slate-50 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-xs font-semibold text-indigo-700">{detail.id}</span>
            <span className="font-semibold">{detail.name} {ARROW[detail.direction]}</span>
            <a href={`#${detail.id}`} className="ml-auto text-xs text-indigo-700 hover:underline">카드에서 보기 ↓</a>
          </div>
          <p className="mt-1.5 text-slate-700">{detail.description}</p>
          <ul className="mt-2 space-y-1">
            {detailLinks.map(l => {
              const r = RELATIONS[l.relation] ?? RELATIONS.causes;
              const other = l.source === detail.id ? l.target : l.source;
              return (
                <li key={`${l.source}-${l.target}-${l.relation}`} className="text-xs text-slate-600">
                  {l.source === detail.id ? '이 메커니즘' : `${other} ${byId[other]?.name}`}
                  {' '}<RelationSwatch relation={l.relation} />
                  <span className="font-medium text-slate-800">[{r.label}]</span>{' '}
                  {l.target === detail.id ? '이 메커니즘' : `${other} ${byId[other]?.name}`}: {l.rationale}
                </li>
              );
            })}
            {detailLinks.length === 0 && <li className="text-xs text-slate-500">표시 중인 연결 없음</li>}
          </ul>
        </div>
      )}
    </section>
  );
}
