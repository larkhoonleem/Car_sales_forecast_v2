#!/usr/bin/env python3
"""Write the persona's knowledge file from the ontology map.

Input:  data/ontology/map.yaml                              nodes, edges, actions (the ontology)
        data/ontology/mechanisms.json                       which report patterns each absorbed mechanism holds
        data/evidence/report_reasoning/causal_patterns.json patterns, old rule chains, chain index (evidence)
Output: agents/hyundai_analyst/knowledge.md

Everything in the file is the map: each edge with its statement, sign, method, condition, falsification,
exposure and the report evidence assigned to it. There is no separate list of rules, mechanisms or patterns.
Rerun after editing map.yaml or rebuilding the patterns.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "data/ontology/map.yaml"
PATTERNS = ROOT / "data/evidence/report_reasoning/causal_patterns.json"
MECHANISMS = ROOT / "data/ontology/mechanisms.json"
OUTPUT = ROOT / "agents/hyundai_analyst/knowledge.md"
KIND = {"event": "사건 E", "variable": "변수 V", "component": "구성요소 C", "target": "대상 T"}
EDGE_KIND = {"effect": "효과 (크기가 판매에 전달됨)", "attribution": "귀속 (변수 변화의 원인 설명, 크기 없음)", "compose": "합성 (항등식)"}
GRADE = {"official": "공식 통계", "industry": "업계 집계", "synthetic": "합성 데이터", "facts": "시장 정보 사실(MI)"}
METHOD = {
    "elasticity": "변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성",
    "policy_timing": "정책 일정 구간과 예측 기간의 겹침 × 과거 같은 구간의 실측 변화",
    "supply_disruption": "생산지 차질 구간 × 차질 전후 실적(정상화 반등)",
    "tariff_exposure": "생산국과 관세 대상 여부",
    "launch_ramp": "출시 후 경과 개월",
    "launch_maturity": "같은 시장 신차들의 출시 후 성장 곡선 중앙값",
    "segment_launch": "같은 세그먼트 경쟁 신차의 판매 점유",
    "supply_signal": "재고일수·인센티브·백오더 시계열 (합성 데이터)",
    "selling_days": "예측 월 판매일 vs 전년 같은 달 × 판매일 탄력성",
    "mi_evidence": "향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)",
    "event_change": "사건 시작 전 대비 변수 변화",
    "event_list": "시장의 정책 사건 목록",
    "variable_link": "두 변수의 과거 관계(회귀)",
    "component_link": "구성요소와 변수의 과거 관계(회귀)",
    "launch_age": "첫 판매월과 생산지",
    "compose": "T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한)",
}


def method_text(method: dict) -> str:
    if method["name"] == "combined":
        return " + ".join(METHOD.get(p["name"], p["name"]) for p in method["parts"])
    return METHOD.get(method["name"], method["name"])


def cite(c: dict) -> str:
    quote = (c.get("quote") or "").replace("\n", " ").strip()
    quote = quote[:157] + "…" if len(quote) > 160 else quote
    return f"- `{c['id']}` {c['date']} {c['brokerage']}: {c['claim']}" + (f"  \n  > {quote}" if quote else "")


def main() -> None:
    m = yaml.safe_load(MAP.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in m["nodes"]}
    p = json.loads(PATTERNS.read_text(encoding="utf-8"))
    onto = json.loads(MECHANISMS.read_text(encoding="utf-8"))
    index = p["chain_index"]
    patterns = {x["id"]: x for x in p["patterns"]}
    mech = {x["id"]: x for x in onto["mechanisms"]}
    old = {h["id"]: h for h in p["heuristics"]}
    assigned: set[str] = set()
    lines = [
        "# Knowledge — 온톨로지 지도",
        "",
        "> 자동 생성 파일이다. `scripts/build_persona_knowledge.py`가 `data/ontology/map.yaml`(노드·edge·action)과 보고서 근거에서 만든다. "
        "직접 고치지 말고 map.yaml을 고친 뒤 다시 실행한다.",
        "",
        f"- 지도 {m.get('version')} · 노드 {len(m['nodes'])}개 · edge {len(m['edges'])}개 · action {len(m['actions'])}개",
        f"- 근거: 보고서 {p['reports']}건의 인과 chain {p['chains']}건 (한국 증권사·미국 데이터 기관)",
        "",
        "## 쓰는 법",
        "",
        "- 2차 지식은 이 지도의 edge로만 만든다. 원인을 말할 때는 edge id(예: `V_FUEL>C_EVSHARE`)를 인용한다.",
        "- 차종 판매 = 시장 신차 수요(C_MARKET) × EV 비중(C_EVSHARE) × EV 안 점유율(C_SHARE), 공급(C_SUPPLY)이 상한, 판매일(V_DAYS)로 보정한다.",
        "- **효과 edge**만 크기를 판매에 전달한다. **귀속 edge**는 변수 변화가 어디서 왔는지 설명할 뿐 크기를 더하지 않는다(이중 계산 방지).",
        "- 각 edge의 근거 chain은 주로 현대차·기아 보고서에서 왔지만 edge 자체는 모든 자동차 판매에 적용되는 일반 관계다. 다른 차종에는 edge의 노출 조건으로 적용한다.",
        "- 개별 chain 원문: `data/evidence/report_reasoning/causal_chains.csv` (chain id에서 마지막 `-번호`를 뺀 것이 문서 id).",
        "",
        "## 노드",
        "",
        "| ID | 종류 | 이름 | 데이터 | 등급 |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {n['id']} | {KIND[n['kind']]} | {n['name']} | {n.get('data') or n.get('measure', '')} | {GRADE.get(n.get('grade', ''), '')} |" for n in m["nodes"]]
    lines += ["", "## Edge", ""]
    for kind in ("effect", "attribution", "compose"):
        lines += [f"### {EDGE_KIND[kind]}", ""]
        for e in [x for x in m["edges"] if x["kind"] == kind]:
            sign = "+" if e["sign"] > 0 else "−"
            lines += [f"#### `{e['id']}` {nodes[e['source']]['name']} → {nodes[e['target']]['name']} ({sign}{', 시차 ' + str(e['lag']) + '개월' if e.get('lag') else ''})", "",
                      e["statement"], "",
                      f"- 계산: {method_text(e['method'])}"]
            if e.get("condition"):
                lines.append(f"- 발동 조건: {e['condition']}")
            if e.get("exposure"):
                lines.append(f"- 노출 조건: {e['exposure']}")
            if e.get("falsify"):
                lines.append(f"- 반증 조건: {e['falsify']}")
            ev = e.get("evidence") or {}
            ids: list[str] = []
            absorbed = []
            for mid in ev.get("mechanisms", []):
                for pid in mech.get(mid, {}).get("pattern_ids", []):
                    if pid in patterns:
                        ids += patterns[pid]["chain_ids"]
                        absorbed.append(f"{patterns[pid]['name']}")
            for hid in ev.get("heuristics", []):
                ids += old.get(hid, {}).get("chain_ids", [])
            direct = []
            if ev.get("topics"):
                rx = re.compile(ev["topics"], re.I)
                direct = [cid for cid, c in index.items() if rx.search(c["claim"])]
            ids = [i for i in dict.fromkeys(direct + ids) if i in index]
            assigned.update(ids)
            if ev.get("mi_categories"):
                lines.append(f"- 시장 정보(MI) 분류: {', '.join(str(x) for x in ev['mi_categories'])}")
            if absorbed:
                lines.append(f"- 흡수한 보고서 패턴: {', '.join(dict.fromkeys(absorbed))}")
            if ids:
                dates = sorted(index[i]["date"] for i in ids)
                lines += [f"- 근거 chain {len(ids)}건 · {dates[0]} ~ {dates[-1]}", ""]
                newest = sorted((index[i] for i in ids), key=lambda c: (c["id"] in direct, c["date"]), reverse=True)
                lines += [cite(c) for c in newest[:3]]
            lines.append("")
    lines += ["## Action (지도 위에서 하는 일, 순서대로)", "", "| action | 하는 일 |", "|---|---|"]
    lines += [f"| `{a['id']}` | {a['does']} |" for a in m["actions"]]
    lines += ["", "## 3단계 종합 점검 (모든 답에 적용)", "",
              "1. **DLinear 최근 적합도**: 정책 왜곡 달을 뺀 최근 3개월마다 최종 모델의 적합값과 실적을 비교해 편향(Σ적합값/Σ실적 − 1)을 구한다(1단계는 백테스트 없음). "
              "±15%를 넘고 연속 같은 방향이면 과대/과소 예측으로 판정하고, 최근 3개월에 가장 잘 맞는 비율로 최근 실적 수준 가중을 올린다(최근성 보정). "
              "보정 후 기준이 최신 달 실적과 15% 넘게 다르면 그 차이를 같은 방향의 edge와 종합 판단에서 다루고 답에 밝힌다.",
              "2. **EV 수요 흡수 (`C_EVSHARE>C_SHARE`)**: EV 수요 충격(최근 전쟁·분쟁 시작) 직전 3개월 대비 최근 3개월의 지역 BEV 판매 증가분 중 "
              "이 차종과 경쟁차의 몫을 계산한다. 이 차종 몫이 자기 점유율보다 작으면 경쟁차가 수요를 가져간 것이다.",
              "3. **신차 수요 추세 (`C_MARKET`)**: 실제 신차 등록 전년 대비(최근 3개월)와 거시 edge(물가·심리·실업·금리·가격)의 전년 대비 기여를 나란히 본다. "
              "거시 edge는 5년 평균 ±0.5σ를 벗어나거나 전년 대비 기여가 ±1% 이상이면 작동한다."]
    lines += ["", f"_보고서 chain {len(index)}건 중 {len(assigned)}건이 edge에 배정됐다. 배정되지 않은 chain은 지도 밖 논리(매출·이익·주가 등)다._", ""]
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(m['nodes'])} nodes, {len(m['edges'])} edges, {len(assigned)}/{len(index)} chains on edges")


if __name__ == "__main__":
    main()
